from functools import lru_cache
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse

from app.core.config import Settings, get_settings
from app.services.export_owners import get_export_owner_log
from app.integrations.shopify.client import ShopifyBulkClient
from app.integrations.shopify.normalizer import ShopifyProductNormalizer
from app.models.product import Product
from app.models.score import BulkScoreRequest, BulkScoreResponse, ProductScore
from app.models.shopify import (
    ShopifyBulkImportRequest,
    ShopifyBulkImportResponse,
    ShopifyBulkRunRequest,
    ShopifyBulkStartResponse,
    ShopifyBulkStatusResponse,
)
from app.models.suggestions import SuggestionReviewExportRequest, SuggestionReviewExportResponse
from app.scoring.engine import ScoreEngine
from app.scoring.priority import impact_level, predict_priority
from app.services.audit_log import ScoringAuditLog
from app.services.exporter import maybe_export_scores
from app.services.suggestion_review import (
    SuggestionReviewExporter,
    latest_normalized_products_path,
    load_products_from_normalized_json,
)

router = APIRouter()


@lru_cache
def get_score_engine() -> ScoreEngine:
    return ScoreEngine()


def get_shopify_client(settings: Settings) -> ShopifyBulkClient:
    if not settings.shopify_shop_domain or not settings.shopify_admin_access_token:
        raise HTTPException(
            status_code=400,
            detail="Set SHOPIFY_SHOP_DOMAIN and SHOPIFY_ADMIN_ACCESS_TOKEN in .env first.",
        )
    return ShopifyBulkClient(
        shop_domain=settings.shopify_shop_domain,
        access_token=settings.shopify_admin_access_token,
        api_version=settings.shopify_api_version,
    )


@router.get("/health")
def health(settings: Settings = Depends(get_settings)) -> dict[str, str]:
    return {"status": "ok", "app": settings.app_name, "env": settings.app_env}


@router.get("/exports")
def list_exports(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> dict[str, list[dict]]:
    export_dir = settings.export_dir
    export_dir.mkdir(parents=True, exist_ok=True)
    requester_ip = request.client.host if request.client else "unknown"
    owner_log = get_export_owner_log()
    files = []
    for path in sorted(export_dir.iterdir(), key=lambda item: item.stat().st_mtime, reverse=True):
        if not path.is_file() or path.name.startswith("."):
            continue
        if not owner_log.is_owner(path.name, requester_ip):
            continue
        files.append(
            {
                "filename": path.name,
                "size_bytes": path.stat().st_size,
                "modified_at": datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat(),
                "download_url": f"/exports/{path.name}",
            }
        )
    return {"exports": files}


@router.get("/exports/{filename}")
def download_export(
    filename: str,
    request: Request,
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    if "/" in filename or "\\" in filename or filename.startswith("."):
        raise HTTPException(status_code=400, detail="Invalid export filename.")

    requester_ip = request.client.host if request.client else "unknown"
    if not get_export_owner_log().is_owner(filename, requester_ip):
        raise HTTPException(status_code=404, detail="Export not found.")

    path = (settings.export_dir / filename).resolve()
    export_dir = settings.export_dir.resolve()
    if export_dir not in path.parents or not path.exists() or not path.is_file():
        raise HTTPException(status_code=404, detail="Export not found.")

    suffix = path.suffix.lower()
    media_type = {
        ".csv": "text/csv",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".json": "application/json",
    }.get(suffix, "application/octet-stream")
    return FileResponse(path, media_type=media_type, filename=path.name)


@router.post("/score-product", response_model=ProductScore)
def score_product(
    product: Product,
    settings: Settings = Depends(get_settings),
    engine: ScoreEngine = Depends(get_score_engine),
) -> ProductScore:
    score = engine.score_product(product)
    priority = predict_priority(product, score)
    score.priority_score = priority
    score.impact_level = impact_level(priority)
    ScoringAuditLog(settings.audit_log_path).record(product, score)
    return score


@router.post("/score-products", response_model=BulkScoreResponse)
def score_products(
    payload: BulkScoreRequest,
    settings: Settings = Depends(get_settings),
    engine: ScoreEngine = Depends(get_score_engine),
) -> BulkScoreResponse:
    scores = [engine.score_product(product) for product in payload.products]
    audit_log = ScoringAuditLog(settings.audit_log_path)
    for product, score in zip(payload.products, scores):
        priority = predict_priority(product, score)
        score.priority_score = priority
        score.impact_level = impact_level(priority)
        audit_log.record(product, score)

    export_path = maybe_export_scores(scores, payload.export_format, settings.export_dir)
    return BulkScoreResponse(
        count=len(scores),
        scores=scores,
        export_path=str(export_path) if export_path else None,
    )


@router.post("/shopify/products/bulk/start", response_model=ShopifyBulkStartResponse)
async def start_shopify_product_bulk(
    settings: Settings = Depends(get_settings),
) -> ShopifyBulkStartResponse:
    client = get_shopify_client(settings)
    response = await client.start_product_bulk_query()
    payload = response.get("data", {}).get("bulkOperationRunQuery", {})
    operation = payload.get("bulkOperation") or {}
    return ShopifyBulkStartResponse(
        operation_id=operation.get("id"),
        status=operation.get("status"),
        user_errors=payload.get("userErrors") or [],
        raw_response=response,
    )


@router.get("/shopify/products/bulk/status", response_model=ShopifyBulkStatusResponse)
async def get_shopify_product_bulk_status(
    operation_id: str,
    settings: Settings = Depends(get_settings),
) -> ShopifyBulkStatusResponse:
    client = get_shopify_client(settings)
    response = await client.bulk_operation(operation_id)
    operation = response.get("data", {}).get("bulkOperation") or {}
    return _shopify_status_response(operation, response)


@router.post("/shopify/products/bulk/import", response_model=ShopifyBulkImportResponse)
async def import_shopify_product_bulk(
    payload: ShopifyBulkImportRequest,
    settings: Settings = Depends(get_settings),
    engine: ScoreEngine = Depends(get_score_engine),
) -> ShopifyBulkImportResponse:
    client = get_shopify_client(settings)
    if payload.operation_id:
        status_response = await client.bulk_operation(payload.operation_id)
        operation = status_response.get("data", {}).get("bulkOperation") or {}
    elif payload.result_url:
        operation = {
            "id": "manual_result_url",
            "status": "COMPLETED",
            "url": payload.result_url,
            "partialDataUrl": None,
        }
    else:
        raise HTTPException(
            status_code=400,
            detail="Provide either operation_id or result_url.",
        )
    return await _download_normalize_and_score(
        client=client,
        operation=operation,
        settings=settings,
        engine=engine,
        include_scores=payload.include_scores,
        export_format=payload.export_format,
        use_partial_data=payload.use_partial_data,
    )


@router.post("/suggestions/review-export", response_model=SuggestionReviewExportResponse)
async def export_suggestions_for_review(
    payload: SuggestionReviewExportRequest,
    settings: Settings = Depends(get_settings),
    engine: ScoreEngine = Depends(get_score_engine),
) -> SuggestionReviewExportResponse:
    normalized_path = Path(payload.normalized_json_path) if payload.normalized_json_path else latest_normalized_products_path()
    if not normalized_path.exists():
        raise HTTPException(status_code=404, detail=f"Normalized product file not found: {normalized_path}")

    products = load_products_from_normalized_json(normalized_path, payload.max_products)
    exporter = SuggestionReviewExporter(settings.export_dir)
    path, scored_count, suggestion_count, openai_count, deterministic_count = await exporter.export(
        products=products,
        engine=engine,
        export_format=payload.export_format,
        use_openai=payload.use_openai,
        openai_api_key=settings.openai_api_key,
        openai_model=settings.openai_model,
        max_openai_products=payload.max_openai_products,
        max_score=payload.max_score,
    )

    return SuggestionReviewExportResponse(
        product_count=len(products),
        scored_product_count=scored_count,
        suggestion_count=suggestion_count,
        openai_suggestion_count=openai_count,
        deterministic_suggestion_count=deterministic_count,
        review_export_path=str(path),
        normalized_json_path=str(normalized_path),
        openai_enabled=bool(payload.use_openai and settings.openai_api_key),
    )


@router.post("/shopify/products/bulk/run", response_model=ShopifyBulkImportResponse)
async def run_shopify_product_bulk_and_score(
    payload: ShopifyBulkRunRequest,
    settings: Settings = Depends(get_settings),
    engine: ScoreEngine = Depends(get_score_engine),
) -> ShopifyBulkImportResponse:
    client = get_shopify_client(settings)
    start_response = await client.start_product_bulk_query()
    start_payload = start_response.get("data", {}).get("bulkOperationRunQuery", {})
    user_errors = start_payload.get("userErrors") or []
    if user_errors:
        raise HTTPException(status_code=400, detail={"shopify_user_errors": user_errors})

    operation = start_payload.get("bulkOperation") or {}
    operation_id = operation.get("id")
    if not operation_id:
        raise HTTPException(status_code=502, detail={"shopify_response": start_response})

    status_response = await client.poll_until_complete(
        operation_id=operation_id,
        poll_seconds=payload.poll_seconds,
        max_wait_seconds=payload.max_wait_seconds,
    )
    completed_operation = status_response.get("data", {}).get("bulkOperation") or {}
    return await _download_normalize_and_score(
        client=client,
        operation=completed_operation,
        settings=settings,
        engine=engine,
        include_scores=payload.include_scores,
        export_format=payload.export_format,
        use_partial_data=False,
    )


def _shopify_status_response(
    operation: dict,
    raw_response: dict,
) -> ShopifyBulkStatusResponse:
    return ShopifyBulkStatusResponse(
        operation_id=operation.get("id"),
        status=operation.get("status"),
        error_code=operation.get("errorCode"),
        object_count=operation.get("objectCount"),
        file_size=operation.get("fileSize"),
        url=operation.get("url"),
        partial_data_url=operation.get("partialDataUrl"),
        raw_response=raw_response,
    )


async def _download_normalize_and_score(
    client: ShopifyBulkClient,
    operation: dict,
    settings: Settings,
    engine: ScoreEngine,
    include_scores: bool,
    export_format: str | None,
    use_partial_data: bool,
) -> ShopifyBulkImportResponse:
    status = operation.get("status")
    if status != "COMPLETED" and not use_partial_data:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Bulk operation is not completed yet.",
                "status": status,
                "operation": operation,
            },
        )

    result_url = operation.get("url") or (operation.get("partialDataUrl") if use_partial_data else None)
    if not result_url:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Bulk operation does not have a downloadable result URL.",
                "status": status,
                "operation": operation,
            },
        )

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    operation_slug = _slugify_operation_id(operation.get("id") or "shopify_bulk")
    raw_path = Path("data/raw") / f"{operation_slug}_{stamp}.jsonl"
    normalized_path = Path("data/normalized") / f"{operation_slug}_{stamp}_products.json"

    await client.download_jsonl_to_path(result_url, raw_path)
    products = ShopifyProductNormalizer().normalize_jsonl_file(raw_path)
    normalized_path.parent.mkdir(parents=True, exist_ok=True)
    normalized_path.write_text(
        json.dumps([product.model_dump(mode="json") for product in products], indent=2),
        encoding="utf-8",
    )

    scores: list[ProductScore] = []
    score_export_path = None
    if include_scores:
        scores = [engine.score_product(product) for product in products]
        audit_log = ScoringAuditLog(settings.audit_log_path)
        for product, score in zip(products, scores):
            audit_log.record(product, score)
        exported = maybe_export_scores(scores, export_format, settings.export_dir)
        score_export_path = str(exported) if exported else None

    return ShopifyBulkImportResponse(
        product_count=len(products),
        raw_jsonl_path=str(raw_path),
        normalized_json_path=str(normalized_path),
        operation=operation,
        score_count=len(scores),
        score_export_path=score_export_path,
    )


def _slugify_operation_id(operation_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", operation_id).strip("_")
