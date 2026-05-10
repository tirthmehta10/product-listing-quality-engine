"""Tracks merchant decisions on AI suggestions (accept / reject / edit).

This is the foundation for measuring AI quality. Without it, we have no idea
whether the suggestions we generate are actually good. Acceptance rate over time
becomes the headline quality metric.
"""

from pathlib import Path
from typing import Literal

from app.db import DEFAULT_DB_PATH, get_conn, init_db

Decision = Literal["accepted", "rejected", "edited"]


class SuggestionDecisionLog:
    def __init__(self, db_path: Path = DEFAULT_DB_PATH) -> None:
        self.db_path = db_path
        init_db(db_path)

    def record(
        self,
        product_id: str,
        field: str,
        suggestion_text: str | None,
        decision: Decision,
        source: str | None = None,
        edited_text: str | None = None,
    ) -> int:
        with get_conn(self.db_path) as conn:
            cur = conn.execute(
                """
                INSERT INTO suggestion_decisions
                  (product_id, field, suggestion_text, decision, edited_text, source)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (product_id, field, suggestion_text, decision, edited_text, source),
            )
            return cur.lastrowid

    def acceptance_stats(self) -> dict:
        with get_conn(self.db_path) as conn:
            rows = conn.execute(
                "SELECT decision, COUNT(*) AS n FROM suggestion_decisions GROUP BY decision"
            ).fetchall()
        counts = {r["decision"]: r["n"] for r in rows}
        total = sum(counts.values())
        accepted = counts.get("accepted", 0) + counts.get("edited", 0)
        return {
            "total": total,
            "accepted": counts.get("accepted", 0),
            "rejected": counts.get("rejected", 0),
            "edited": counts.get("edited", 0),
            "acceptance_rate": round(accepted / total, 3) if total else None,
        }

    def by_source(self) -> dict:
        with get_conn(self.db_path) as conn:
            rows = conn.execute(
                """
                SELECT source, decision, COUNT(*) AS n
                FROM suggestion_decisions
                WHERE source IS NOT NULL
                GROUP BY source, decision
                """
            ).fetchall()
        out: dict[str, dict] = {}
        for r in rows:
            src = r["source"]
            out.setdefault(src, {"accepted": 0, "rejected": 0, "edited": 0})
            out[src][r["decision"]] = r["n"]
        for src, c in out.items():
            total = c["accepted"] + c["rejected"] + c["edited"]
            c["total"] = total
            c["acceptance_rate"] = round((c["accepted"] + c["edited"]) / total, 3) if total else None
        return out


_default_log: SuggestionDecisionLog | None = None


def get_decision_log() -> SuggestionDecisionLog:
    global _default_log
    if _default_log is None:
        _default_log = SuggestionDecisionLog()
    return _default_log
