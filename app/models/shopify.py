from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class ShopifyBulkStartResponse(BaseModel):
    operation_id: Optional[str] = None
    status: Optional[str] = None
    user_errors: List[Dict[str, Any]] = Field(default_factory=list)
    raw_response: Dict[str, Any]


class ShopifyBulkStatusResponse(BaseModel):
    operation_id: Optional[str] = None
    status: Optional[str] = None
    error_code: Optional[str] = None
    object_count: Optional[str] = None
    file_size: Optional[str] = None
    url: Optional[str] = None
    partial_data_url: Optional[str] = None
    raw_response: Dict[str, Any]


class ShopifyBulkImportRequest(BaseModel):
    operation_id: Optional[str] = None
    result_url: Optional[str] = None
    export_format: Optional[Literal["csv", "json", "xlsx"]] = None
    use_partial_data: bool = False
    include_scores: bool = True


class ShopifyBulkRunRequest(BaseModel):
    poll_seconds: int = 10
    max_wait_seconds: int = 600
    export_format: Optional[Literal["csv", "json", "xlsx"]] = None
    include_scores: bool = True


class ShopifyBulkImportResponse(BaseModel):
    product_count: int
    raw_jsonl_path: str
    normalized_json_path: str
    operation: Dict[str, Any]
    score_count: int = 0
    score_export_path: Optional[str] = None
