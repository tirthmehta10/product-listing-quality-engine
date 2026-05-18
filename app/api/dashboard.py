import asyncio
import json
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from app.core.config import Settings, get_settings
from app.core.rate_limit import limiter
from app.integrations.crawler.http import CrawlerConfig, CrawlerError, RateLimiter
from app.scoring.priority import impact_level as ml_impact, predict_priority
from app.models.product import Product, ProductImage, ProductVariant
from app.models.score import ProductScore
from app.scoring.engine import ScoreEngine
from app.services.crawl_jobs import get_crawl_job_log
from app.services.export_owners import get_export_owner_log
from app.services.exporter import ScoreExportService
from app.services.fix_plan import build_fix_plan
from app.services.product_cache import get_product_cache
from app.services.spend_cap import get_spend_cap
from app.services.suggestion_review import load_products_from_normalized_json, latest_normalized_products_path

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")

# SQLite-backed cache: product_id -> (Product, ProductScore)
# Survives server restart, dedups across sessions.
_product_cache = get_product_cache()

DEMO_PRODUCT_DATA = [
    {
        "id": "demo-001",
        "title": "Premium Wireless Noise-Cancelling Headphones",
        "vendor": "SoundWave Pro",
        "description": "Experience studio-quality audio anywhere with our Premium Wireless Noise-Cancelling Headphones. Featuring 40mm dynamic drivers and up to 30 hours of battery life, adaptive active noise cancellation automatically adjusts to your environment. The ergonomic over-ear design with memory foam cushions ensures all-day comfort. Compatible with all Bluetooth 5.0 devices. Includes a premium carrying case, detachable 3.5mm audio cable, and USB-C charging cable. Perfect for travel, work-from-home, and studio sessions.",
        "product_type": "Electronics",
        "category": "Electronics > Audio > Headphones",
        "tags": ["wireless", "noise-cancelling", "headphones", "bluetooth", "premium", "audio", "travel"],
        "seo_title": "Premium Wireless Noise-Cancelling Headphones | SoundWave Pro",
        "seo_description": "SoundWave Pro wireless headphones — 30hr battery, adaptive ANC, Bluetooth 5.0. Free shipping over $50.",
        "images": [
            {"url": "https://images.unsplash.com/photo-1505740420928-5e560c06d30e?w=600&q=80", "alt_text": "SoundWave Pro premium wireless noise-cancelling headphones in matte black"},
            {"url": "https://images.unsplash.com/photo-1583394838336-acd977736f90?w=600&q=80", "alt_text": "SoundWave Pro headphones side profile view showing cushioned ear cups"},
            {"url": "https://images.unsplash.com/photo-1487215078519-e21cc028cb29?w=600&q=80", "alt_text": "SoundWave Pro headphones in included premium carrying case"},
        ],
        "variants": [
            {"id": "v-001-1", "sku": "SWP-HEAD-BLK", "price": 149.99, "inventory_quantity": 45, "option_values": ["Matte Black"]},
            {"id": "v-001-2", "sku": "SWP-HEAD-WHT", "price": 149.99, "inventory_quantity": 32, "option_values": ["Pearl White"]},
            {"id": "v-001-3", "sku": "SWP-HEAD-NVY", "price": 149.99, "inventory_quantity": 18, "option_values": ["Navy Blue"]},
        ],
        # Deliberately no structured_data to create 1 issue
        "handle": "premium-wireless-headphones",
    },
    {
        "id": "demo-002",
        "title": "Organic Cotton Unisex Crew Neck T-Shirt",
        "vendor": "EcoThreads",
        "description": "Made from 100% GOTS-certified organic cotton, this everyday crew neck tee is breathable and built to last. Preshrunk fabric keeps its shape wash after wash. Available in 8 colors and sizes XS–3XL. Ethically manufactured in Portugal with fair-trade labor standards. Perfect for casual wear, layering, or screen printing. Each purchase plants one tree through our reforestation program.",
        "product_type": "Apparel",
        "category": "Clothing > Tops > T-Shirts",
        "tags": ["organic", "cotton", "t-shirt", "unisex", "sustainable", "everyday"],
        "seo_title": "Organic Cotton Unisex T-Shirt | EcoThreads",
        # Missing seo_description → issue
        "images": [
            {"url": "https://images.unsplash.com/photo-1521572163474-6864f9cf17ab?w=600&q=80", "alt_text": None},  # missing alt → issue
            {"url": "https://images.unsplash.com/photo-1583743814966-8936f5b7be1a?w=600&q=80", "alt_text": "EcoThreads organic cotton t-shirt in forest green on model"},
        ],
        "variants": [
            {"id": "v-002-1", "sku": "ET-TEE-WHT-M", "price": 32.00, "inventory_quantity": 120, "option_values": ["White", "M"]},
            {"id": "v-002-2", "sku": "ET-TEE-BLK-M", "price": 32.00, "inventory_quantity": 95, "option_values": ["Black", "M"]},
        ],
        # No structured_data → issue
        "handle": "organic-cotton-tshirt",
    },
    {
        "id": "demo-003",
        "title": "Stainless Steel Insulated Water Bottle",
        "vendor": "HydroForge",
        "description": "Keeps drinks cold 24hrs, hot 12hrs.",
        # Short description → issue
        "product_type": "Kitchen",
        "category": None,  # missing category → issue
        "tags": [],  # no tags → issue
        # No seo_title → issue
        # No seo_description → issue
        "images": [
            {"url": "https://images.unsplash.com/photo-1602143407151-7111542de6e8?w=600&q=80", "alt_text": None},  # missing alt → issue
        ],
        # only 1 image → issue
        "variants": [
            {"id": "v-003-1", "sku": None, "price": 34.99, "inventory_quantity": 75, "option_values": ["32oz"]},  # no SKU → issue
        ],
        # No structured_data → issue
        "handle": "stainless-steel-water-bottle",
    },
    {
        "id": "demo-004",
        "title": "Professional Non-Slip Yoga Mat with Alignment Lines",
        "vendor": "ZenFlow",
        "description": "Elevate your practice with our Professional Yoga Mat, featuring a unique alignment line system to perfect your positioning. The dual-layer TPE construction offers superior grip on both sides, while the 6mm cushioning protects joints during intense sessions. Eco-friendly, free from PVC, latex, and heavy metals. Includes a carry strap. Suitable for hot yoga, pilates, and all floor-based workouts. Size: 72\" x 24\", weight: 2.5 lbs.",
        "product_type": "Fitness",
        "category": None,  # missing category → issue
        "tags": ["yoga", "mat", "fitness", "non-slip", "alignment", "pilates", "eco-friendly"],
        "seo_title": "Professional Non-Slip Yoga Mat | ZenFlow",
        "seo_description": "ZenFlow professional yoga mat with alignment lines, 6mm TPE cushioning, dual-layer grip. Perfect for hot yoga and pilates.",
        "images": [
            {"url": "https://images.unsplash.com/photo-1544367567-0f2fcb009e0b?w=600&q=80", "alt_text": "ZenFlow professional yoga mat with blue alignment lines on hardwood floor"},
            {"url": "https://images.unsplash.com/photo-1506126613408-eca07ce68773?w=600&q=80", "alt_text": "Person practicing yoga on ZenFlow mat showing alignment lines"},
        ],
        "variants": [
            {"id": "v-004-1", "sku": "ZF-MAT-PRP", "price": 64.99, "inventory_quantity": 38, "option_values": ["Purple"]},
            {"id": "v-004-2", "sku": "ZF-MAT-BLK", "price": 64.99, "inventory_quantity": 52, "option_values": ["Black"]},
        ],
        # No structured_data → issue
        "handle": "professional-yoga-mat",
    },
    {
        "id": "demo-005",
        "title": "Blue Light Blocking Gaming Glasses",
        "vendor": None,  # missing vendor → issue
        # Missing description → critical issue
        "product_type": "Eyewear",
        "category": None,  # missing category → issue
        "tags": [],  # no tags → issue
        # No seo_title → issue
        # No seo_description → issue
        "images": [
            {"url": "https://images.unsplash.com/photo-1572635196237-14b3f281503f?w=600&q=80", "alt_text": None},  # missing alt → issue
        ],
        # only 1 image → issue
        # No variants → critical issue
        "variants": [],
        # No structured_data → issue
        "handle": "blue-light-gaming-glasses",
    },
    {
        "id": "demo-006",
        "title": "Artisan Bamboo Cutting Board Set",
        "vendor": "KitchenCraft Co.",
        "description": "Handcrafted bamboo boards.",
        # Short description → issue
        "product_type": "Kitchen",
        "category": None,  # missing category → issue
        "tags": [],  # no tags → issue
        # No seo_title → issue
        # No seo_description → issue
        "images": [
            {"url": "https://images.unsplash.com/photo-1556909114-f6e7ad7d3136?w=600&q=80", "alt_text": None},  # missing alt → issue
        ],
        # only 1 image → issue
        "variants": [
            {"id": "v-006-1", "sku": "KCC-BAMB-SM", "price": 28.99, "inventory_quantity": 64, "option_values": ["Small"]},
            {"id": "v-006-2", "sku": "KCC-BAMB-LG", "price": 44.99, "inventory_quantity": 41, "option_values": ["Large"]},
        ],
        # No structured_data → issue
        "handle": "bamboo-cutting-board-set",
    },
    {
        "id": "demo-007",
        "title": "Smart Watch Series 5 Pro with Health Monitoring",
        "vendor": "TechPulse",
        "description": "Stay connected and healthy with the TechPulse Smart Watch Series 5 Pro. Features continuous heart rate monitoring, SpO2 blood oxygen tracking, sleep analysis, and 80+ workout modes. The 1.4\" AMOLED always-on display offers crisp visibility in any light. 7-day battery life, 5ATM water resistance, and built-in GPS. Compatible with iOS 13+ and Android 8+. Includes interchangeable sport band.",
        "product_type": "Electronics",
        "category": "Electronics > Wearables > Smartwatches",
        "tags": ["smartwatch", "health", "fitness", "gps", "heart-rate"],
        # No tags is fine, but missing seo_description
        "seo_title": "Smart Watch Series 5 Pro | TechPulse Health Monitor",
        # No seo_description → issue
        "images": [
            {"url": "https://images.unsplash.com/photo-1523275335684-37898b6baf30?w=600&q=80", "alt_text": None},  # missing alt → issue
            {"url": "https://images.unsplash.com/photo-1544117519-31a4b719223d?w=600&q=80", "alt_text": "TechPulse Smart Watch Series 5 Pro showing health dashboard"},
        ],
        "variants": [
            {"id": "v-007-1", "sku": "TP-SW5-BLK-42", "price": 199.99, "inventory_quantity": 28, "option_values": ["Black", "42mm"]},
            {"id": "v-007-2", "sku": "TP-SW5-SLV-42", "price": 199.99, "inventory_quantity": 19, "option_values": ["Silver", "42mm"]},
        ],
        # No structured_data → issue
        "handle": "smart-watch-series-5-pro",
    },
    {
        "id": "demo-008",
        "title": "Ultrasonic Aromatherapy Essential Oil Diffuser",
        "vendor": "SerenityHome",
        "description": "Relaxing diffuser for home.",
        # Short description → issue
        "product_type": "Home & Living",
        "category": None,  # missing category → issue
        "tags": [],  # no tags → issue
        # No seo_title → issue
        # No seo_description → issue
        "images": [
            {"url": "https://images.unsplash.com/photo-1608571423902-eed4a5ad8108?w=600&q=80", "alt_text": None},  # missing alt → issue
        ],
        "variants": [
            {"id": "v-008-1", "sku": None, "price": 42.99, "inventory_quantity": None, "option_values": ["300ml"]},  # no SKU, no inventory → issues
        ],
        # only 1 image → issue
        # No structured_data → issue
        "handle": "aromatherapy-essential-oil-diffuser",
    },
    {
        "id": "demo-009",
        "title": "Genuine Full-Grain Leather Bifold Wallet",
        "vendor": "CraftHide",
        "description": "Handcrafted from full-grain vegetable-tanned leather, this slim bifold wallet develops a unique patina over time. Features 4 card slots, 2 hidden pockets, and a full-length cash compartment — holds up to 8 cards without the bulk. Triple-stitched seams and brass rivets ensure decades of durability. Arrives in a kraft gift box, ready to give. Backed by our lifetime craftsmanship guarantee.",
        "product_type": "Accessories",
        "category": "Accessories > Wallets & Card Holders",
        "tags": ["leather", "wallet", "bifold", "handmade", "gift", "mens-accessories", "slim"],
        "seo_title": "Full-Grain Leather Bifold Wallet | CraftHide",
        "seo_description": "Handcrafted full-grain leather bifold wallet. 8-card capacity, lifetime guarantee. Ships in kraft gift box.",
        "images": [
            {"url": "https://images.unsplash.com/photo-1627123424574-724758594e93?w=600&q=80", "alt_text": None},  # missing alt → 1 minor issue
            {"url": "https://images.unsplash.com/photo-1548036328-c9fa89d128fa?w=600&q=80", "alt_text": "CraftHide bifold wallet open showing card slots and cash compartment"},
            {"url": "https://images.unsplash.com/photo-1553062407-98eeb64c6a62?w=600&q=80", "alt_text": "CraftHide wallet in kraft gift packaging"},
        ],
        "variants": [
            {"id": "v-009-1", "sku": "CH-BFLD-TAN", "price": 89.99, "inventory_quantity": 24, "option_values": ["Tan"]},
            {"id": "v-009-2", "sku": "CH-BFLD-BRN", "price": 89.99, "inventory_quantity": 31, "option_values": ["Dark Brown"]},
            {"id": "v-009-3", "sku": "CH-BFLD-BLK", "price": 89.99, "inventory_quantity": 15, "option_values": ["Jet Black"]},
        ],
        # No structured_data → 1 issue
        "handle": "genuine-leather-bifold-wallet",
    },
    {
        "id": "demo-010",
        "title": "Mug",
        # Title too short → issue
        "vendor": None,  # missing vendor → issue
        # Missing description → critical issue
        "product_type": "Kitchen",
        "category": None,  # missing category → issue
        "tags": [],  # no tags → issue
        # No seo_title → issue
        # No seo_description → issue
        # No images → critical issue
        "images": [],
        "variants": [],  # no variants → critical issue
        # No structured_data → issue
        "handle": "ceramic-mug",
    },
]

IMAGE_FALLBACKS = {
    "demo-001": "https://images.unsplash.com/photo-1505740420928-5e560c06d30e?w=600&q=80",
    "demo-002": "https://images.unsplash.com/photo-1521572163474-6864f9cf17ab?w=600&q=80",
    "demo-003": "https://images.unsplash.com/photo-1602143407151-7111542de6e8?w=600&q=80",
    "demo-004": "https://images.unsplash.com/photo-1544367567-0f2fcb009e0b?w=600&q=80",
    "demo-005": "https://images.unsplash.com/photo-1572635196237-14b3f281503f?w=600&q=80",
    "demo-006": "https://images.unsplash.com/photo-1556909114-f6e7ad7d3136?w=600&q=80",
    "demo-007": "https://images.unsplash.com/photo-1523275335684-37898b6baf30?w=600&q=80",
    "demo-008": "https://images.unsplash.com/photo-1608571423902-eed4a5ad8108?w=600&q=80",
    "demo-009": "https://images.unsplash.com/photo-1627123424574-724758594e93?w=600&q=80",
    "demo-010": "https://images.unsplash.com/photo-1514228742587-6b1558fcca3d?w=600&q=80",
}

GRADE_COLORS = {"A": "#22c55e", "B": "#38bdf8", "C": "#facc15", "D": "#fb7185", "F": "#dc2626"}
SEVERITY_COLORS = {"critical": "#ef4444", "major": "#f97316", "minor": "#f59e0b"}
BUCKET_LABELS = {
    "integrity_compliance": "Integrity & Compliance",
    "attribute_completeness": "Attribute Completeness",
    "decision_support_content": "Decision Support Content",
    "visual_quality": "Visual Quality",
    "discoverability_readiness": "Discoverability & SEO",
}
BUCKET_MAX = {
    "integrity_compliance": 30,
    "attribute_completeness": 25,
    "decision_support_content": 20,
    "visual_quality": 15,
    "discoverability_readiness": 10,
}

NON_STORE_DOMAINS = {
    "github.com",
    "gitlab.com",
    "bitbucket.org",
    "raw.githubusercontent.com",
    "gist.github.com",
    "docs.github.com",
    "linkedin.com",
    "x.com",
    "twitter.com",
    "facebook.com",
    "instagram.com",
    "youtube.com",
    "medium.com",
    "ssrn.com",
    "arxiv.org",
}


@lru_cache
def get_score_engine() -> ScoreEngine:
    return ScoreEngine()


def _load_demo_scores() -> dict[str, tuple[Product, ProductScore]]:
    if _product_cache.has_any(source="demo"):
        return {pid: pair for pid, pair in _product_cache.items() if pair[0].id.startswith("demo-")}

    engine = get_score_engine()
    for data in DEMO_PRODUCT_DATA:
        images = [ProductImage(**img) for img in data.get("images", [])]
        variants = [ProductVariant(**v) for v in data.get("variants", [])]

        product = Product(
            id=data["id"],
            title=data["title"],
            vendor=data.get("vendor"),
            description=data.get("description"),
            product_type=data.get("product_type"),
            category=data.get("category"),
            tags=data.get("tags", []),
            seo_title=data.get("seo_title"),
            seo_description=data.get("seo_description"),
            images=images,
            variants=variants,
            structured_data=data.get("structured_data"),
            handle=data.get("handle"),
        )
        score = engine.score_product(product)
        _product_cache.put(product, score, source="demo")

    return {pid: pair for pid, pair in _product_cache.items() if pair[0].id.startswith("demo-")}


def _catalog_stats(scores: list[ProductScore]) -> dict:
    if not scores:
        return {}
    avg = round(sum(s.score for s in scores) / len(scores))
    at_risk = sum(1 for s in scores if s.score < 70)
    grade_dist = {"A": 0, "B": 0, "C": 0, "D": 0, "F": 0}
    for s in scores:
        grade_dist[s.grade] = grade_dist.get(s.grade, 0) + 1
    top_issue_counts: dict[str, int] = {}
    for s in scores:
        for issue in s.issues:
            top_issue_counts[issue.title] = top_issue_counts.get(issue.title, 0) + 1
    top_issue = max(top_issue_counts, key=top_issue_counts.get) if top_issue_counts else "None"
    return {
        "total": len(scores),
        "avg_score": avg,
        "at_risk": at_risk,
        "top_issue": top_issue,
        "grade_dist": grade_dist,
    }


def _url_safe_id(product: Product) -> str:
    """Return a URL-safe ID — use handle if available, else extract numeric GID part."""
    if product.handle:
        return product.handle
    parts = product.id.rstrip("/").split("/")
    last = parts[-1]
    return f"p-{last}" if last.isdigit() else product.id.replace("/", "-").replace(":", "")


def _normalize_public_url(value: str) -> str:
    url = value.strip()
    if not url.startswith("http"):
        url = "https://" + url
    return url


def _non_store_url_reason(url: str) -> str | None:
    parsed = urlparse(url)
    host = parsed.netloc.lower().split(":")[0]
    if not host:
        return "Please enter a public product page URL or ecommerce store homepage."
    if host.startswith("www."):
        host = host[4:]

    is_non_store_domain = any(host == domain or host.endswith(f".{domain}") for domain in NON_STORE_DOMAINS)
    if is_non_store_domain:
        return (
            "That looks like a code, document, research, or social URL rather than an ecommerce store. "
            "Paste a Shopify/WooCommerce/Magento product page or store homepage instead."
        )

    if parsed.path.lower().endswith((".pdf", ".zip", ".json", ".jsonl", ".csv", ".txt")):
        return "That URL points to a file, not a product page or store homepage."

    return None


def _load_shopify_scores(engine: ScoreEngine) -> dict[str, tuple[Product, ProductScore]] | None:
    """Load and score the latest normalized Shopify products if available (max 100)."""
    try:
        normalized_path = latest_normalized_products_path()
        products = load_products_from_normalized_json(normalized_path, max_products=100)
        if not products:
            return None
        result = {}
        for product in products:
            score = engine.score_product(product)
            result[_url_safe_id(product)] = (product, score)
        return result
    except FileNotFoundError:
        return None


def _build_products_data(cache: dict, use_image_fallbacks: bool = False, source: str = "store") -> list[dict]:
    products_data = []
    for pid, (product, score) in cache.items():
        image_url = ""
        if product.images:
            image_url = product.images[0].url or ""
        if not image_url and use_image_fallbacks:
            image_url = IMAGE_FALLBACKS.get(pid, "")
        products_data.append({
            "id": pid,
            "title": product.title,
            "vendor": product.vendor or "Unknown",
            "image_url": image_url,
            "score": score.score,
            "grade": score.grade,
            "grade_color": GRADE_COLORS.get(score.grade, "#94a3b8"),
            "issue_count": len(score.issues),
            "critical_count": sum(1 for i in score.issues if i.severity == "critical"),
            "top_issue": score.issues[0].title if score.issues else None,
            "category": product.category or "Uncategorized",
            "source": source,
        })
    return products_data


def _latest_export_url(prefix: str, ext: str = "csv") -> str | None:
    export_dir = Path("data/exports")
    if not export_dir.exists():
        return None
    candidates = [
        path
        for path in export_dir.glob(f"{prefix}*.{ext}")
        if path.is_file()
    ]
    if not candidates:
        return None
    latest = max(candidates, key=lambda path: path.stat().st_mtime)
    return f"/exports/{latest.name}"


def _ai_extraction_credentials(settings: Settings, anthropic_override: str = "") -> tuple[str, str, str]:
    """Return provider, key, model for public URL/store extraction."""
    if settings.ai_provider == "openai" and settings.openai_api_key:
        return "openai", settings.openai_api_key, settings.openai_model
    api_key = anthropic_override or settings.anthropic_api_key
    if api_key:
        return "anthropic", api_key, settings.anthropic_model
    if settings.openai_api_key:
        return "openai", settings.openai_api_key, settings.openai_model
    raise HTTPException(
        status_code=400,
        detail="Set OPENAI_API_KEY in .env for v2 audits, or set ANTHROPIC_API_KEY as a fallback.",
    )


def _ai_fallback_credentials(settings: Settings, primary_provider: str) -> tuple[str, str, str] | None:
    """Pick the *other* provider as fallback. None if not configured."""
    if primary_provider == "openai" and settings.anthropic_api_key:
        return "anthropic", settings.anthropic_api_key, settings.anthropic_model
    if primary_provider == "anthropic" and settings.openai_api_key:
        return "openai", settings.openai_api_key, settings.openai_model
    return None


@router.get("/", response_class=HTMLResponse)
async def dashboard(request: Request, settings: Settings = Depends(get_settings)):
    # Clean slate — products load dynamically via URL analyzer
    empty_stats = {"total": 0, "avg_score": 0, "at_risk": 0, "top_issue": "—", "grade_dist": {"A": 0, "B": 0, "C": 0, "D": 0, "F": 0}}
    return templates.TemplateResponse(request, "dashboard.html", {
        "grade_colors": GRADE_COLORS,
        "has_ai_key": bool(settings.openai_api_key or settings.anthropic_api_key),
        "has_anthropic_key": bool(settings.anthropic_api_key),
        "ai_provider": "OpenAI" if settings.openai_api_key else ("Anthropic" if settings.anthropic_api_key else "AI"),
        "is_demo": True,
        "has_shopify": bool(settings.shopify_shop_domain and settings.shopify_admin_access_token),
        "shop_domain": settings.shopify_shop_domain,
        "enable_api_docs": settings.enable_api_docs,
        "stats": empty_stats,
        "latest_score_export_url": _latest_export_url("product_scores_"),
        "latest_review_export_url": _latest_export_url("product_suggestion_review_"),
    })


@router.post("/api/shopify/sync")
async def shopify_sync(settings: Settings = Depends(get_settings)):
    """Trigger a full Shopify bulk import and score. Returns when complete."""
    from app.integrations.shopify.client import ShopifyBulkClient
    from app.integrations.shopify.normalizer import ShopifyProductNormalizer
    from app.services.audit_log import ScoringAuditLog
    from datetime import datetime, timezone
    import re

    if not settings.shopify_shop_domain or not settings.shopify_admin_access_token:
        raise HTTPException(status_code=400, detail="Shopify credentials not configured in .env")

    client = ShopifyBulkClient(
        shop_domain=settings.shopify_shop_domain,
        access_token=settings.shopify_admin_access_token,
        api_version=settings.shopify_api_version,
    )

    start = await client.start_product_bulk_query()
    start_payload = start.get("data", {}).get("bulkOperationRunQuery", {})
    user_errors = start_payload.get("userErrors") or []
    if user_errors:
        raise HTTPException(status_code=400, detail={"shopify_errors": user_errors})

    operation_id = (start_payload.get("bulkOperation") or {}).get("id")
    if not operation_id:
        raise HTTPException(status_code=502, detail="Shopify did not return an operation ID")

    status_response = await client.poll_until_complete(operation_id=operation_id, poll_seconds=5, max_wait_seconds=300)
    operation = status_response.get("data", {}).get("bulkOperation") or {}

    result_url = operation.get("url")
    if not result_url:
        raise HTTPException(status_code=409, detail="Bulk operation completed but no result URL returned")

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", operation_id).strip("_")
    raw_path = Path("data/raw") / f"{slug}_{stamp}.jsonl"
    normalized_path = Path("data/normalized") / f"{slug}_{stamp}_products.json"

    await client.download_jsonl_to_path(result_url, raw_path)
    all_products = ShopifyProductNormalizer().normalize_jsonl_file(raw_path)
    products = all_products[:100]  # cap at 100 for dashboard performance

    normalized_path.parent.mkdir(parents=True, exist_ok=True)
    normalized_path.write_text(
        json.dumps([p.model_dump(mode="json") for p in products], indent=2),
        encoding="utf-8",
    )

    engine = get_score_engine()
    audit = ScoringAuditLog(settings.audit_log_path)
    scores = []
    for product in products:
        score = engine.score_product(product)
        audit.record(product, score)
        scores.append(score)

    avg = round(sum(s.score for s in scores) / len(scores)) if scores else 0
    at_risk = sum(1 for s in scores if s.score < 70)

    return {
        "product_count": len(products),
        "total_in_store": len(all_products),
        "avg_score": avg,
        "at_risk": at_risk,
        "normalized_path": str(normalized_path),
    }


def _get_full_cache() -> dict[str, tuple[Product, ProductScore]]:
    """Return merged cache: Shopify products (if synced) + demo/URL-analyzed products."""
    engine = get_score_engine()
    shopify = _load_shopify_scores(engine)
    persisted = _product_cache.all()
    if shopify:
        merged = dict(shopify)
        for k, v in persisted.items():
            if k not in merged:
                merged[k] = v
        return merged
    if not persisted:
        return _load_demo_scores()
    return persisted


@router.get("/product/{product_id}", response_class=HTMLResponse)
async def product_detail(
    request: Request,
    product_id: str,
    settings: Settings = Depends(get_settings),
):
    cache = _get_full_cache()
    if product_id not in cache:
        raise HTTPException(status_code=404, detail="Product not found")

    product, score = cache[product_id]

    bucket_data = []
    for dim, label in BUCKET_LABELS.items():
        max_pts = BUCKET_MAX[dim]
        current = score.bucket_scores.get(dim, max_pts)
        pct = round((current / max_pts) * 100) if max_pts else 0
        color = "#10b981" if pct >= 80 else ("#f59e0b" if pct >= 50 else "#ef4444")
        bucket_data.append({
            "label": label,
            "current": current,
            "max": max_pts,
            "pct": pct,
            "color": color,
        })

    issues_data = []
    for issue in score.issues:
        issues_data.append({
            "rule_id": issue.rule_id,
            "severity": issue.severity,
            "severity_color": SEVERITY_COLORS.get(issue.severity, "#94a3b8"),
            "title": issue.title,
            "description": issue.description,
            "deduction": issue.deduction,
            "recommendation": issue.recommendation,
            "hard_fail_cap": issue.hard_fail_cap,
        })

    return templates.TemplateResponse(request, "product.html", {
        "product": product,
        "score": score,
        "grade_color": GRADE_COLORS.get(score.grade, "#94a3b8"),
        "bucket_data": bucket_data,
        "issues": issues_data,
        "image_url": (product.images[0].url if product.images else None) or IMAGE_FALLBACKS.get(product_id, ""),
        "has_anthropic_key": bool(settings.anthropic_api_key),
        "has_rewrite_key": bool(settings.openai_api_key or settings.anthropic_api_key),
        "rewrite_provider": "OpenAI" if settings.openai_api_key else ("Anthropic" if settings.anthropic_api_key else "AI"),
        "enable_api_docs": settings.enable_api_docs,
        "product_json": product.model_dump_json(),
    })


class RewriteRequest(BaseModel):
    anthropic_api_key: str = ""


class AnalyzeUrlRequest(BaseModel):
    url: str
    anthropic_api_key: str = ""


@router.post("/api/rewrite/{product_id}")
async def rewrite_product(
    product_id: str,
    body: RewriteRequest,
    settings: Settings = Depends(get_settings),
):
    from app.ai.rewriter import stream_rewrite

    cache = _get_full_cache()
    if product_id not in cache:
        raise HTTPException(status_code=404, detail="Product not found")

    product, score = cache[product_id]
    provider, api_key, model = _ai_extraction_credentials(settings, body.anthropic_api_key)
    if not api_key:
        raise HTTPException(status_code=400, detail="Set OPENAI_API_KEY or ANTHROPIC_API_KEY in .env to enable AI rewrite.")

    # Use the dedicated rewrite model (Sonnet by default) when on Anthropic — better copy than Haiku.
    if provider == "anthropic" and settings.anthropic_rewrite_model:
        model = settings.anthropic_rewrite_model

    # If primary fails (parse error / 429 / 5xx), retry with the other provider.
    fallback = _ai_fallback_credentials(settings, provider)

    engine = get_score_engine()

    return StreamingResponse(
        stream_rewrite(product, score, api_key, engine, model=model, provider=provider, fallback=fallback),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/api/analyze-url")
@limiter.limit("5/hour")
async def analyze_url(
    request: Request,
    body: AnalyzeUrlRequest,
    settings: Settings = Depends(get_settings),
):
    from app.integrations.crawler.extractor import extract_product_from_url

    provider, api_key, model = _ai_extraction_credentials(settings, body.anthropic_api_key)

    spend_cap = get_spend_cap()
    if spend_cap.would_exceed():
        raise HTTPException(
            status_code=429,
            detail="Daily AI budget reached. Try again tomorrow — this beta is capped to keep the lights on."
        )

    url = _normalize_public_url(body.url)
    non_store_reason = _non_store_url_reason(url)
    if non_store_reason:
        raise HTTPException(status_code=422, detail=non_store_reason)

    # Reject collection/category pages — need a single product page
    bad_patterns = ["/collections/", "/categories/", "/category/", "/catalog/", "/search", "/shop?", "?page="]
    if any(p in url.lower() for p in bad_patterns):
        raise HTTPException(
            status_code=422,
            detail="Please paste a single product page URL, not a collection or category page. Example: https://yourstore.com/products/product-name"
        )

    try:
        engine = get_score_engine()
        crawler_cfg = CrawlerConfig.from_settings(settings)
        fallback = _ai_fallback_credentials(settings, provider)
        product, raw_fields = await extract_product_from_url(
            url, api_key, model=model, provider=provider, config=crawler_cfg, fallback=fallback,
        )
        spend_cap.record(provider, model, "extract")
        score = engine.score_product(product)

        # Cache so product detail page can load it (survives restart)
        url_id = _url_safe_id(product)
        cached_product = product.model_copy(update={"id": url_id})
        score.product_id = url_id
        _product_cache.put(cached_product, score, source="url")

        bucket_data = []
        for dim, label in BUCKET_LABELS.items():
            max_pts = BUCKET_MAX[dim]
            current = score.bucket_scores.get(dim, max_pts)
            pct = round((current / max_pts) * 100) if max_pts else 0
            color = "#10b981" if pct >= 80 else ("#f59e0b" if pct >= 50 else "#ef4444")
            bucket_data.append({"label": label, "current": current, "max": max_pts, "pct": pct, "color": color})

        issues_data = [
            {
                "rule_id": i.rule_id,
                "severity": i.severity,
                "severity_color": SEVERITY_COLORS.get(i.severity, "#94a3b8"),
                "title": i.title,
                "description": i.description,
                "deduction": i.deduction,
                "recommendation": i.recommendation,
                "hard_fail_cap": i.hard_fail_cap,
            }
            for i in score.issues
        ]

        priority = predict_priority(product, score)
        impact = ml_impact(priority)

        return {
            "product_id": url_id,
            "title": product.title,
            "vendor": product.vendor,
            "score": score.score,
            "grade": score.grade,
            "grade_color": GRADE_COLORS.get(score.grade, "#94a3b8"),
            "issue_count": len(score.issues),
            "critical_count": sum(1 for i in score.issues if i.severity == "critical"),
            "image_url": (product.images[0].url if product.images else None) or raw_fields.get("image_url") or "",
            "bucket_data": bucket_data,
            "issues": issues_data,
            "url": url,
            "priority_score": priority,
            "impact_level": impact,
        }

    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=422, detail=f"Could not fetch URL ({e.response.status_code}). Make sure the URL is a public product page.")
    except httpx.RequestError as e:
        raise HTTPException(status_code=422, detail=f"Network error fetching URL: {str(e)}")
    except CrawlerError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Extraction failed: {str(e)}")


class CrawlStoreRequest(BaseModel):
    url: str
    max_products: int = 5


class AuditFinalizeRequest(BaseModel):
    product_ids: list[str] | None = None
    store_url: str | None = None
    failures: list[dict] | None = None


@router.post("/api/audit/finalize")
async def audit_finalize(
    request: Request,
    body: AuditFinalizeRequest,
    settings: Settings = Depends(get_settings),
):
    """
    Materialize a Fix Plan + CSV/XLSX exports from products currently in the
    in-memory cache (populated by /api/analyze-url and /api/crawl-store).
    """
    cache = _get_full_cache()
    if not cache:
        raise HTTPException(status_code=400, detail="No products available — run a URL audit or store crawl first.")

    if body.product_ids:
        pairs = [cache[pid] for pid in body.product_ids if pid in cache]
    else:
        pairs = list(cache.values())

    if not pairs:
        raise HTTPException(status_code=404, detail="None of the requested products were found in the audit cache.")

    fix_plan = build_fix_plan(
        pairs,
        failures=body.failures or [],
        store_url=body.store_url,
    )

    export_service = ScoreExportService(settings.export_dir)
    scores_only = [score for _, score in pairs]
    csv_path = export_service.export(scores_only, "csv", filename_prefix="store_audit")
    xlsx_path = export_service.export(scores_only, "xlsx", filename_prefix="store_audit")

    owner_ip = request.client.host if request.client else "unknown"
    owner_log = get_export_owner_log()
    owner_log.claim(csv_path.name, owner_ip)
    owner_log.claim(xlsx_path.name, owner_ip)

    fix_plan["export_urls"] = {
        "csv": f"/exports/{csv_path.name}",
        "xlsx": f"/exports/{xlsx_path.name}",
    }
    return fix_plan


async def _run_crawl_background(
    job_id: str,
    url: str,
    max_products: int,
    settings: Settings,
) -> None:
    """Detached crawl: persists products + progress to SQLite. Survives client disconnect."""
    from app.integrations.crawler.extractor import extract_product_from_url
    from app.integrations.crawler.store_crawler import find_product_urls

    job_log = get_crawl_job_log()
    spend_cap = get_spend_cap()
    engine = get_score_engine()
    crawler_cfg = CrawlerConfig.from_settings(settings)
    crawl_rate_limiter = RateLimiter(crawler_cfg.requests_per_second)
    provider, api_key, model = _ai_extraction_credentials(settings)
    fallback = _ai_fallback_credentials(settings, provider)

    try:
        product_urls = await find_product_urls(
            url, max_products=max_products, config=crawler_cfg, limiter=crawl_rate_limiter
        )
        if not product_urls:
            job_log.complete(job_id, error="No product pages found. Try pasting a direct product URL instead.")
            return

        job_log.set_total(job_id, len(product_urls))

        processed_urls: set[str] = set()
        attempted = 0
        for product_url in product_urls:
            norm_url = product_url.split("?")[0].rstrip("/")
            if norm_url in processed_urls:
                continue
            processed_urls.add(norm_url)
            attempted += 1

            if spend_cap.would_exceed():
                job_log.complete(job_id, error="Daily AI budget reached mid-crawl. Try again tomorrow.")
                return

            try:
                product, _raw_fields = await extract_product_from_url(
                    product_url, api_key, model=model, provider=provider,
                    config=crawler_cfg, limiter=crawl_rate_limiter, fallback=fallback,
                )
                spend_cap.record(provider, model, "extract")
                score = engine.score_product(product)
                url_id = _url_safe_id(product)
                cached_product = product.model_copy(update={"id": url_id})
                score.product_id = url_id
                _product_cache.put(cached_product, score, source="url")
                job_log.add_product(job_id, url_id)
            except Exception:
                job_log.increment_skipped(job_id)

        job_state = job_log.get(job_id)
        if job_state and attempted > 0 and job_state["processed_count"] == 0:
            job_log.complete(
                job_id,
                error=(
                    "AI provider rejected every extraction (likely rate-limited or out of credit). "
                    "Try again later, or check the OPENAI_API_KEY / ANTHROPIC_API_KEY in settings."
                ),
            )
        else:
            job_log.complete(job_id)
    except CrawlerError as e:
        job_log.complete(job_id, error=str(e))
    except Exception as e:
        job_log.complete(job_id, error=f"Could not crawl store: {e}")


def _format_product_for_job(product_id: str) -> dict | None:
    pair = _product_cache.get(product_id)
    if pair is None:
        return None
    product, score = pair
    image_url = product.images[0].url if product.images else ""
    priority = predict_priority(product, score)
    impact = ml_impact(priority)
    return {
        "product_id": product_id,
        "title": product.title,
        "vendor": product.vendor or "",
        "score": score.score,
        "grade": score.grade,
        "grade_color": GRADE_COLORS.get(score.grade, "#94a3b8"),
        "issue_count": len(score.issues),
        "critical_count": sum(1 for x in score.issues if x.severity == "critical"),
        "image_url": image_url,
        "priority_score": priority,
        "impact_level": impact,
    }


@router.post("/api/crawl-store")
@limiter.limit("20/day")
async def crawl_store(
    request: Request,
    body: CrawlStoreRequest,
    settings: Settings = Depends(get_settings),
):
    """Kick off a background store crawl. Returns a job_id; poll /api/crawl-jobs/{id} for status."""
    spend_cap = get_spend_cap()
    if spend_cap.would_exceed():
        raise HTTPException(
            status_code=429,
            detail="Daily AI budget reached. Try again tomorrow — this beta is capped to keep the lights on."
        )

    url = _normalize_public_url(body.url)
    non_store_reason = _non_store_url_reason(url)
    if non_store_reason:
        raise HTTPException(status_code=422, detail=non_store_reason)

    max_products = max(1, min(body.max_products, 20))
    job_log = get_crawl_job_log()
    job_id = job_log.create(url, total_products=0)

    # Detach from the request: the crawl keeps running even if the client disconnects.
    asyncio.create_task(_run_crawl_background(job_id, url, max_products, settings))

    return {"job_id": job_id, "status": "started", "store_url": url, "max_products": max_products}


@router.get("/api/crawl-jobs/{job_id}")
async def get_crawl_job(job_id: str):
    """Poll a running crawl. Returns status + every product processed so far."""
    job = get_crawl_job_log().get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Crawl job not found")
    products = [p for p in (_format_product_for_job(pid) for pid in job["product_ids"]) if p]
    return {**job, "products": products}
