import json
from datetime import datetime, timezone
from pathlib import Path

from app.models.product import Product
from app.models.score import ProductScore
from app.utils.text import word_count


class ScoringAuditLog:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def record(self, product: Product, score: ProductScore) -> None:
        event = {
            "event_type": "product_scored",
            "occurred_at": datetime.now(timezone.utc).isoformat(),
            "product_id": product.id,
            "score": score.score,
            "raw_score": score.raw_score,
            "grade": score.grade,
            "deduction_total": score.deduction_total,
            "issue_rule_ids": [issue.rule_id for issue in score.issues],
            "hard_fail_flags": score.hard_fail_flags,
            "features": {
                "title_length": len(product.title or ""),
                "description_word_count": word_count(product.description),
                "image_count": len(product.images),
                "variant_count": len(product.variants),
                "tag_count": len(product.tags),
                "has_structured_data": product.structured_data is not None,
            },
        }
        with self.path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(event, ensure_ascii=True) + "\n")

