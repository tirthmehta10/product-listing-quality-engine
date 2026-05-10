import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

import polars as pl

from app.ai.suggestions import OpenAISuggestionService, SafeSuggestionResponse, SafeSuggestionService
from app.models.product import Product
from app.models.score import ProductScore
from app.scoring.engine import ScoreEngine
from app.services.exporter import _write_xlsx


REVIEW_COLUMNS = [
    "product_id",
    "handle",
    "title",
    "score",
    "grade",
    "issue_rule_id",
    "field",
    "current_value",
    "suggested_value",
    "rationale",
    "confidence",
    "source",
    "review_status",
    "reviewer_notes",
    "requires_human_review",
]


class SuggestionReviewExporter:
    def __init__(self, export_dir: Path) -> None:
        self.export_dir = export_dir
        self.export_dir.mkdir(parents=True, exist_ok=True)

    async def export(
        self,
        products: Iterable[Product],
        engine: ScoreEngine,
        export_format: str,
        use_openai: bool,
        openai_api_key: str,
        openai_model: str,
        max_openai_products: int,
        max_score: Optional[int],
    ) -> tuple[Path, int, int, int, int]:
        deterministic_service = SafeSuggestionService()
        openai_service = OpenAISuggestionService(openai_api_key, openai_model)
        rows: list[dict] = []
        product_count = 0
        scored_product_count = 0
        openai_product_count = 0
        openai_suggestion_count = 0
        deterministic_suggestion_count = 0

        for product in products:
            product_count += 1
            score = engine.score_product(product)
            if max_score is not None and score.score > max_score:
                continue
            scored_product_count += 1

            response: SafeSuggestionResponse
            if use_openai and openai_api_key and openai_product_count < max_openai_products:
                try:
                    response = await openai_service.suggest(product, score)
                    openai_product_count += 1
                except Exception:
                    response = SafeSuggestionResponse(product_id=product.id, suggestions=[])
            else:
                response = SafeSuggestionResponse(product_id=product.id, suggestions=[])

            if not response.suggestions:
                response = deterministic_service.suggest(product, score)

            for suggestion in response.suggestions:
                row = self._row(product, score, suggestion.model_dump())
                rows.append(row)
                if row["source"] == "openai":
                    openai_suggestion_count += 1
                else:
                    deterministic_suggestion_count += 1

        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        path = self.export_dir / f"product_suggestion_review_{timestamp}.{export_format}"
        if export_format == "json":
            path.write_text(json.dumps(rows, indent=2), encoding="utf-8")
        elif export_format == "xlsx":
            normalized_rows = [{col: row.get(col, "") for col in REVIEW_COLUMNS} for row in rows]
            _write_xlsx(normalized_rows, path, sheet_name="Suggestions Review", grade_col="grade")
        else:
            pl.DataFrame(rows, schema=REVIEW_COLUMNS).write_csv(path)
        return path, scored_product_count, len(rows), openai_suggestion_count, deterministic_suggestion_count

    def _row(self, product: Product, score: ProductScore, suggestion: dict) -> dict:
        return {
            "product_id": product.id,
            "handle": product.handle or "",
            "title": product.title,
            "score": score.score,
            "grade": score.grade,
            "issue_rule_id": suggestion["issue_rule_id"],
            "field": suggestion["field"],
            "current_value": self._cell(suggestion.get("current_value")),
            "suggested_value": self._cell(suggestion["suggested_value"]),
            "rationale": suggestion["rationale"],
            "confidence": suggestion["confidence"],
            "source": suggestion["source"],
            "review_status": "pending_review",
            "reviewer_notes": "",
            "requires_human_review": suggestion["requires_human_review"],
        }

    def _cell(self, value: object) -> str:
        if value is None:
            return ""
        if isinstance(value, list):
            return ", ".join(str(item) for item in value)
        return str(value)


def load_products_from_normalized_json(path: Path, max_products: Optional[int] = None) -> list[Product]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if max_products is not None:
        data = data[:max_products]
    return [Product.model_validate(item) for item in data]


def latest_normalized_products_path() -> Path:
    candidates = [
        path
        for path in Path("data/normalized").glob("*_products.json")
        if path.is_file()
    ]
    if not candidates:
        raise FileNotFoundError("No normalized product JSON files found in data/normalized.")
    return max(candidates, key=lambda path: path.stat().st_mtime)
