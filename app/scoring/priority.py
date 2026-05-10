"""Priority score for ranking which products to fix first.

This is a transparent formula, not a trained model. That keeps the v2 product
easy to explain: scores come from rules, and fix priority comes from score gap,
issue count, and critical issue count.
"""

from app.models.score import ProductScore


def predict_priority(_product, score: ProductScore) -> float:
    """Return priority_score in [0, 1]. Higher → fix first.

    Weights mirror what merchants care about:
      - score gap (how far from 100) — 40%
      - issue count (more issues = more work = higher priority) — 20%
      - critical issues (revenue-blocking) — 30%
    """
    critical = sum(1 for i in score.issues if i.severity == "critical")
    raw = (100 - score.score) * 0.4 + len(score.issues) * 0.2 + critical * 0.3
    return round(min(1.0, raw / 44.0), 4)


def impact_level(priority_score: float) -> str:
    if priority_score >= 0.7:
        return "High"
    if priority_score >= 0.4:
        return "Medium"
    return "Low"
