"""Daily AI spend cap. Hard ceiling on backend-owned model usage.

Without this, a single bad actor calling /api/crawl-store can drain the
OpenAI/Anthropic budget in minutes. We track a rough per-call cost estimate
and refuse new AI calls once today's total exceeds the configured cap.

Cost estimates are deliberately rough — accurate accounting requires the
provider's usage API, which we'd add later. For a $20/day cap, a 10x miss
is still safer than no cap at all.
"""

from pathlib import Path

from app.db import DEFAULT_DB_PATH, get_conn, init_db

# Rough average cost per call by purpose. Calibrate after observing real usage.
# Values in USD cents.
_DEFAULT_COST_CENTS = {
    ("openai", "extract"): 0.5,    # gpt-5-mini, ~3-5K tokens in, ~500 out
    ("openai", "rewrite"): 2.0,
    ("openai", "suggest"): 1.0,
    ("anthropic", "extract"): 0.5,
    ("anthropic", "rewrite"): 3.0,  # opus thinking budget
    ("anthropic", "suggest"): 1.0,
}


class SpendCap:
    def __init__(self, daily_budget_usd: float, db_path: Path = DEFAULT_DB_PATH) -> None:
        self.daily_budget_cents = daily_budget_usd * 100
        self.db_path = db_path
        init_db(db_path)

    def today_spend_cents(self) -> float:
        with get_conn(self.db_path) as conn:
            row = conn.execute(
                """
                SELECT COALESCE(SUM(est_cost_cents), 0) AS total
                FROM ai_calls
                WHERE date(created_at) = date('now')
                """
            ).fetchone()
        return float(row["total"])

    def remaining_cents(self) -> float:
        return max(0.0, self.daily_budget_cents - self.today_spend_cents())

    def would_exceed(self, est_cost_cents: float | None = None) -> bool:
        cost = est_cost_cents if est_cost_cents is not None else 1.0
        return (self.today_spend_cents() + cost) > self.daily_budget_cents

    def record(self, provider: str, model: str, purpose: str, est_cost_cents: float | None = None) -> None:
        cost = est_cost_cents if est_cost_cents is not None else _DEFAULT_COST_CENTS.get(
            (provider, purpose), 1.0
        )
        with get_conn(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO ai_calls (provider, model, purpose, est_cost_cents)
                VALUES (?, ?, ?, ?)
                """,
                (provider, model, purpose, cost),
            )

    def stats(self) -> dict:
        return {
            "daily_budget_usd": round(self.daily_budget_cents / 100, 2),
            "spent_today_usd": round(self.today_spend_cents() / 100, 4),
            "remaining_usd": round(self.remaining_cents() / 100, 4),
        }


_default_cap: SpendCap | None = None


def get_spend_cap() -> SpendCap:
    """Lazily build the default cap from settings."""
    global _default_cap
    if _default_cap is None:
        from app.core.config import get_settings
        _default_cap = SpendCap(get_settings().ai_daily_budget_usd)
    return _default_cap
