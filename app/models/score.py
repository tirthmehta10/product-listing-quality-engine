from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


IssueSeverity = Literal["critical", "major", "minor"]
ScoreDimension = Literal[
    "integrity_compliance",
    "attribute_completeness",
    "decision_support_content",
    "visual_quality",
    "discoverability_readiness",
]


class ScoreIssue(BaseModel):
    rule_id: str
    dimension: ScoreDimension
    severity: IssueSeverity
    title: str
    description: str
    deduction: int
    evidence: Dict[str, Any] = Field(default_factory=dict)
    recommendation: str
    hard_fail_cap: Optional[int] = None


class ProductScore(BaseModel):
    product_id: str
    score: int
    raw_score: int
    grade: str
    deduction_total: int
    bucket_scores: Dict[ScoreDimension, int]
    issues: List[ScoreIssue]
    hard_fail_flags: List[str] = Field(default_factory=list)
    evaluated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    priority_score: Optional[float] = None
    impact_level: Optional[str] = None


class BulkScoreRequest(BaseModel):
    products: List["Product"]
    export_format: Optional[Literal["csv", "json", "xlsx"]] = None


class BulkScoreResponse(BaseModel):
    count: int
    scores: List[ProductScore]
    export_path: Optional[str] = None


from app.models.product import Product  # noqa: E402

BulkScoreRequest.model_rebuild()

