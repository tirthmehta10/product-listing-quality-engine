from typing import Literal, Optional

from pydantic import BaseModel, Field


class SuggestionReviewExportRequest(BaseModel):
    normalized_json_path: Optional[str] = None
    export_format: Literal["csv", "json", "xlsx"] = "csv"
    use_openai: bool = False
    max_products: Optional[int] = None
    max_openai_products: int = 25
    max_score: Optional[int] = None


class SuggestionReviewExportResponse(BaseModel):
    product_count: int
    scored_product_count: int
    suggestion_count: int
    openai_suggestion_count: int = 0
    deterministic_suggestion_count: int = 0
    review_export_path: str
    normalized_json_path: str
    openai_enabled: bool = False
    review_status: str = "pending_review"
