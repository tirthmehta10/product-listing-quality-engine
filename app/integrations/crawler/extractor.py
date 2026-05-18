import hashlib
import json
import re
from html import unescape
from urllib.parse import urlparse

import httpx
import anthropic

from app.integrations.crawler.http import CrawlerConfig, RateLimiter, fetch_with_retry, make_client
from app.models.product import Product, ProductImage, ProductVariant


FETCH_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


def _default_config() -> CrawlerConfig:
    return CrawlerConfig(
        user_agent=FETCH_HEADERS["User-Agent"],
        timeout_seconds=20.0,
        max_retries=2,
        retry_backoff_seconds=1.5,
        requests_per_second=0.0,
        respect_robots_txt=False,
    )

EXTRACT_PROMPT = """\
Role: You are a Senior E-commerce Data Architect specializing in Generative Engine Optimization (GEO).

URL: {url}

PAGE METADATA:
{metadata}

SCHEMA_ORG_JSON_LD:
{structured_data}

CLEANED HTML CONTENT:
{html}

Task: Analyze this ecommerce product page like both a search bot and a shopping assistant. Extract product entities and evaluate answer density for AI search engines.

Return ONLY a strictly valid JSON object using this exact structure. Use null when a field is not visible or not supported by page evidence.

{{
  "product": {{
    "title": "Full product title",
    "brand": "Brand name",
    "description": "full product description text with no HTML tags",
    "price": 0.00,
    "currency": "USD",
    "sku": "SKU-ID",
    "gtin": "Barcode/GTIN",
    "mpn": "manufacturer part number",
    "category": "product category or type",
    "tags": ["visible", "product", "tags"],
    "seo_title": "page title",
    "seo_description": "meta description",
    "image_url": "main product image URL",
    "image_alt_text": "main image alt text",
    "image_width": 1200,
    "image_height": 1200,
    "has_multiple_images": true,
    "has_multiple_variants": false,
    "inventory_visible": false,
    "availability": "in stock",
    "average_rating": 4.7,
    "review_count": 128,
    "shipping_policy_text": "visible shipping or delivery text",
    "returns_policy_text": "visible returns or exchange text",
    "faq_available": true,
    "size_guide_available": false,
    "material": "100% organic cotton",
    "care_instructions": "Machine wash cold",
    "ingredients": "visible ingredients list",
    "usage_instructions": "visible directions or usage instructions",
    "warranty_text": "visible warranty or guarantee text",
    "compatibility_text": "visible compatibility requirements",
    "model_number": "visible model number",
    "dimensions": "visible dimensions, capacity, weight, or package size",
    "certifications": ["Fair Trade", "Energy Star"],
    "compliance_text": "visible safety, regulatory, ethical, or standards evidence",
    "third_party_evidence_text": "visible expert proof, certification, testing, review, or benchmark evidence",
    "delivery_promise_text": "visible delivery date, delivery speed, shipping estimate, or pickup promise",
    "description_word_count": 0,
    "has_video": false,
    "video_links": ["https://example.com/video.mp4"],
    "image_count": 0,
    "min_image_res": "800x800"
  }},
  "geo_signals": {{
    "first_sentence_clarity": "High",
    "answers_problem": true,
    "answers_usage_case": true,
    "answers_compatibility": true,
    "has_technical_specs_table": true,
    "is_marketing_fluff_heavy": false
  }},
  "agent_readiness": {{
    "constraint_coverage": "High",
    "hard_constraints_covered": true,
    "has_real_time_inventory_signal": true,
    "checkout_available": true,
    "api_or_feed_available": false,
    "price_transparency": true
  }},
  "critical_flags": {{
    "missing_price": false,
    "missing_images": false,
    "low_res_images": false,
    "missing_gtin_or_sku": false
  }}
}}

Extraction requirements:
- Entity Identification: extract brand, product title, and category from metadata, Schema.org, or body text.
- Answer Density Check: identify whether the description directly answers what problem it solves, who should use it, and compatibility/fitment/spec details.
- Visual Quality: count product images and detect video evidence from video tags, video links, embeds, or video references.
- Schema Audit: verify JSON-LD evidence for GTIN/SKU, price, currency, and availability before falling back to visible body text.
- Agent Purchase Readiness: evaluate whether an autonomous shopping system could filter, compare, and transact from this page without human interpretation.

Rules:
- Priority order: Schema.org JSON-LD and meta tags first, then cleaned body text.
- Use only visible page evidence. Do not infer, invent, or fill fields from general product knowledge.
- Use null when a field is not visible or not supported by the page content.
- description: extract body text describing the product, strip HTML tags, keep it complete but product-specific
- description_word_count: count words in the extracted product description
- first_sentence_clarity: High when the first sentence clearly names the product type and concrete benefit; Med when partly clear; Low when vague or keyword-stuffed
- is_marketing_fluff_heavy: true when the text relies on vague claims like best, premium, ultimate, perfect, innovative, luxury, amazing without concrete specs or proof
- has_technical_specs_table: true when a specs table, structured specs list, fitment list, compatibility list, or clear measurable specs block is visible
- constraint_coverage: High when price/currency, availability, delivery, identifiers, and relevant fit/safety/compliance facts are clear; Med when partly clear; Low when several are missing
- hard_constraints_covered: true only when the page exposes enough facts for budget, availability, delivery, compatibility/fit, and compliance/safety checks where relevant
- has_real_time_inventory_signal: true when current stock, availability, inventory count, preorder/backorder, or "sold out" is visible
- checkout_available: true when add-to-cart, checkout, buy now, purchase, or cart affordances are visible in the page text or markup
- api_or_feed_available: true only when product JSON-LD, merchant feed metadata, API endpoint hints, or clean structured entities are visible
- price_transparency: true when final price, currency, sale/subscription context, and shipping/fee implications are clear
- certifications/compliance/third_party_evidence: use only explicit visible evidence, not assumptions from brand/category
- tags: use visible category, materials, use case, audience, or page tags only
- price: numeric only (no currency symbol)
- currency: currency code or visible currency symbol normalized when clear
- image_url: must be absolute URL starting with http
- image_width/image_height: use image HTML attributes, srcset hints, or null if unknown
- seo_title: extract from <title> tag
- seo_description: extract from <meta name="description">
- has_multiple_images: true if you see multiple product images or image gallery
- has_multiple_variants: true if you see size/color/option selectors
- inventory_visible: true if stock count or availability is shown
- faq_available/size_guide_available: true only when visible on the product page
- shipping_policy_text/returns_policy_text: short visible text or null, not a policy invented from the brand
- average_rating/review_count: use visible review evidence only

Return ONLY the JSON object, no explanation.\
"""


async def fetch_html(
    url: str,
    config: CrawlerConfig | None = None,
    limiter: RateLimiter | None = None,
) -> str:
    cfg = config or _default_config()
    async with make_client(cfg) as client:
        response = await fetch_with_retry(client, url, cfg, limiter=limiter)
        response.raise_for_status()
        return response.text


def _clean_html(html: str) -> str:
    # Strip non-JSON scripts and style blocks first. JSON-LD is extracted separately.
    html = re.sub(
        r"<script(?![^>]+application/ld\+json)[^>]*>.*?</script>",
        " ",
        html,
        flags=re.DOTALL | re.IGNORECASE,
    )
    html = re.sub(r"<style[^>]*>.*?</style>", " ", html, flags=re.DOTALL | re.IGNORECASE)
    # Keep meta tags (for SEO extraction) and key structural tags
    # Strip remaining tags but keep content
    text = re.sub(r"<[^>]+>", " ", html)
    # Collapse whitespace
    text = re.sub(r"\s+", " ", text).strip()
    return text[:40000]  # cap context sent to the extraction model


def _url_to_product_id(url: str) -> str:
    return "url-" + hashlib.md5(url.encode()).hexdigest()[:12]


def _extract_meta_tags(html: str) -> dict:
    """Pull meta/title tags from raw HTML before stripping."""
    title_match = re.search(r"<title[^>]*>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
    desc_match = re.search(r'<meta[^>]+name=["\']description["\'][^>]+content=["\'](.*?)["\']', html, re.IGNORECASE)
    og_image = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\'](.*?)["\']', html, re.IGNORECASE)
    return {
        "seo_title": title_match.group(1).strip() if title_match else None,
        "seo_description": desc_match.group(1).strip() if desc_match else None,
        "og_image": og_image.group(1).strip() if og_image else None,
    }


def _extract_json_ld(html: str) -> dict | None:
    """Extract JSON-LD blocks before the prompt HTML is stripped."""
    blocks: list[dict | list] = []
    pattern = re.compile(
        r"<script[^>]+type=[\"'][^\"']*application/ld\+json[^\"']*[\"'][^>]*>(.*?)</script>",
        re.IGNORECASE | re.DOTALL,
    )
    for match in pattern.finditer(html):
        raw = unescape(match.group(1)).strip()
        raw = re.sub(r"^\s*<!--|-->\s*$", "", raw).strip()
        if not raw:
            continue
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, list):
            blocks.extend(item for item in parsed if isinstance(item, (dict, list)))
        elif isinstance(parsed, dict):
            blocks.append(parsed)

    if not blocks:
        return None
    if len(blocks) == 1 and isinstance(blocks[0], dict):
        return blocks[0]
    return {"json_ld": blocks}


def _extract_video_links(html: str) -> list[str]:
    links: list[str] = []
    patterns = [
        r"<(?:video|source|iframe)[^>]+(?:src|data-src)=['\"]([^'\"]+)['\"]",
        r"<meta[^>]+(?:property|name)=['\"](?:og:video|og:video:url|twitter:player)['\"][^>]+content=['\"]([^'\"]+)['\"]",
        r"['\"](?:video_url|videoUrl|video_link|videoLink)['\"]\s*:\s*['\"]([^'\"]+)['\"]",
        r"(https?://[^'\"\s<>]+(?:youtube\.com|youtu\.be|vimeo\.com|\.mp4|\.webm|\.mov)[^'\"\s<>]*)",
    ]
    for pattern in patterns:
        for match in re.finditer(pattern, html, re.IGNORECASE):
            value = unescape(match.group(1)).strip()
            if value and value not in links:
                links.append(value)
    return links[:10]


def _extract_image_count(html: str) -> int | None:
    count = len(re.findall(r"<img\b", html, flags=re.IGNORECASE))
    og_images = len(re.findall(r"<meta[^>]+property=['\"]og:image['\"]", html, flags=re.IGNORECASE))
    total = count + og_images
    return total or None


def _detect_checkout_available(html: str) -> bool:
    return bool(re.search(r"(add\s+to\s+cart|buy\s+now|checkout|purchase|cart__|product-form|shopify-payment-button)", html, re.IGNORECASE))


def _extract_min_image_res(html: str) -> str | None:
    dimensions: list[tuple[int, int]] = []
    for match in re.finditer(r"<img\b[^>]*>", html, re.IGNORECASE):
        tag = match.group(0)
        width_match = re.search(r"\bwidth=['\"]?(\d{2,5})", tag, re.IGNORECASE)
        height_match = re.search(r"\bheight=['\"]?(\d{2,5})", tag, re.IGNORECASE)
        if width_match and height_match:
            dimensions.append((int(width_match.group(1)), int(height_match.group(1))))
            continue
        srcset_match = re.search(r"\bsrcset=['\"]([^'\"]+)['\"]", tag, re.IGNORECASE)
        if srcset_match:
            widths = [int(value) for value in re.findall(r"\b(\d{2,5})w\b", srcset_match.group(1))]
            if widths:
                max_width = max(widths)
                dimensions.append((max_width, max_width))
    if not dimensions:
        return None
    width, height = min(dimensions, key=lambda pair: min(pair))
    return f"{width}x{height}"


def _normalize_extracted_fields(fields: dict) -> dict:
    if not isinstance(fields, dict) or "product" not in fields:
        return fields
    product = fields.get("product") or {}
    geo = fields.get("geo_signals") or {}
    flags = fields.get("critical_flags") or {}
    normalized = {
        "title": product.get("title"),
        "vendor": product.get("brand"),
        "description": product.get("description"),
        "price": product.get("price"),
        "currency": product.get("currency"),
        "sku": product.get("sku"),
        "gtin": product.get("gtin"),
        "mpn": product.get("mpn"),
        "category": product.get("category"),
        "tags": product.get("tags") or [],
        "seo_title": product.get("seo_title"),
        "seo_description": product.get("seo_description"),
        "image_url": product.get("image_url"),
        "image_alt_text": product.get("image_alt_text"),
        "image_width": product.get("image_width"),
        "image_height": product.get("image_height"),
        "has_multiple_images": product.get("has_multiple_images") or False,
        "has_multiple_variants": product.get("has_multiple_variants") or False,
        "inventory_visible": product.get("inventory_visible") or False,
        "availability": product.get("availability"),
        "average_rating": product.get("average_rating"),
        "review_count": product.get("review_count"),
        "shipping_policy_text": product.get("shipping_policy_text"),
        "returns_policy_text": product.get("returns_policy_text"),
        "faq_available": product.get("faq_available"),
        "size_guide_available": product.get("size_guide_available"),
        "material": product.get("material"),
        "care_instructions": product.get("care_instructions"),
        "ingredients": product.get("ingredients"),
        "usage_instructions": product.get("usage_instructions"),
        "warranty_text": product.get("warranty_text"),
        "compatibility_text": product.get("compatibility_text"),
        "model_number": product.get("model_number"),
        "dimensions": product.get("dimensions"),
        "certifications": product.get("certifications") or [],
        "compliance_text": product.get("compliance_text"),
        "third_party_evidence_text": product.get("third_party_evidence_text"),
        "delivery_promise_text": product.get("delivery_promise_text"),
        "description_word_count": product.get("description_word_count"),
        "has_video": product.get("has_video"),
        "video_links": product.get("video_links") or [],
        "image_count": product.get("image_count"),
        "min_image_res": product.get("min_image_res"),
        "first_sentence_clarity": geo.get("first_sentence_clarity"),
        "answers_problem": geo.get("answers_problem"),
        "answers_usage_case": geo.get("answers_usage_case"),
        "answers_compatibility": geo.get("answers_compatibility"),
        "has_technical_specs_table": geo.get("has_technical_specs_table"),
        "is_marketing_fluff_heavy": geo.get("is_marketing_fluff_heavy"),
        "agent_constraint_coverage": (fields.get("agent_readiness") or {}).get("constraint_coverage"),
        "agent_hard_constraints_covered": (fields.get("agent_readiness") or {}).get("hard_constraints_covered"),
        "has_real_time_inventory_signal": (fields.get("agent_readiness") or {}).get("has_real_time_inventory_signal"),
        "checkout_available": (fields.get("agent_readiness") or {}).get("checkout_available"),
        "api_or_feed_available": (fields.get("agent_readiness") or {}).get("api_or_feed_available"),
        "price_transparency": (fields.get("agent_readiness") or {}).get("price_transparency"),
        "critical_flags": flags,
    }
    return normalized


def _geo_extraction_schema() -> dict:
    product_properties = {
        "title": {"type": ["string", "null"]},
        "brand": {"type": ["string", "null"]},
        "description": {"type": ["string", "null"]},
        "price": {"type": ["number", "null"]},
        "currency": {"type": ["string", "null"]},
        "sku": {"type": ["string", "null"]},
        "gtin": {"type": ["string", "null"]},
        "mpn": {"type": ["string", "null"]},
        "category": {"type": ["string", "null"]},
        "tags": {"type": "array", "items": {"type": "string"}},
        "seo_title": {"type": ["string", "null"]},
        "seo_description": {"type": ["string", "null"]},
        "image_url": {"type": ["string", "null"]},
        "image_alt_text": {"type": ["string", "null"]},
        "image_width": {"type": ["integer", "null"]},
        "image_height": {"type": ["integer", "null"]},
        "has_multiple_images": {"type": "boolean"},
        "has_multiple_variants": {"type": "boolean"},
        "inventory_visible": {"type": "boolean"},
        "availability": {"type": ["string", "null"]},
        "average_rating": {"type": ["number", "null"]},
        "review_count": {"type": ["integer", "null"]},
        "shipping_policy_text": {"type": ["string", "null"]},
        "returns_policy_text": {"type": ["string", "null"]},
        "faq_available": {"type": ["boolean", "null"]},
        "size_guide_available": {"type": ["boolean", "null"]},
        "material": {"type": ["string", "null"]},
        "care_instructions": {"type": ["string", "null"]},
        "ingredients": {"type": ["string", "null"]},
        "usage_instructions": {"type": ["string", "null"]},
        "warranty_text": {"type": ["string", "null"]},
        "compatibility_text": {"type": ["string", "null"]},
        "model_number": {"type": ["string", "null"]},
        "dimensions": {"type": ["string", "null"]},
        "certifications": {"type": "array", "items": {"type": "string"}},
        "compliance_text": {"type": ["string", "null"]},
        "third_party_evidence_text": {"type": ["string", "null"]},
        "delivery_promise_text": {"type": ["string", "null"]},
        "description_word_count": {"type": ["integer", "null"]},
        "has_video": {"type": ["boolean", "null"]},
        "video_links": {"type": "array", "items": {"type": "string"}},
        "image_count": {"type": ["integer", "null"]},
        "min_image_res": {"type": ["string", "null"]},
    }
    product_required = list(product_properties)
    geo_properties = {
        "first_sentence_clarity": {"type": ["string", "null"], "enum": ["High", "Med", "Low", None]},
        "answers_problem": {"type": ["boolean", "null"]},
        "answers_usage_case": {"type": ["boolean", "null"]},
        "answers_compatibility": {"type": ["boolean", "null"]},
        "has_technical_specs_table": {"type": ["boolean", "null"]},
        "is_marketing_fluff_heavy": {"type": ["boolean", "null"]},
    }
    agent_properties = {
        "constraint_coverage": {"type": ["string", "null"], "enum": ["High", "Med", "Low", None]},
        "hard_constraints_covered": {"type": ["boolean", "null"]},
        "has_real_time_inventory_signal": {"type": ["boolean", "null"]},
        "checkout_available": {"type": ["boolean", "null"]},
        "api_or_feed_available": {"type": ["boolean", "null"]},
        "price_transparency": {"type": ["boolean", "null"]},
    }
    flag_properties = {
        "missing_price": {"type": "boolean"},
        "missing_images": {"type": "boolean"},
        "low_res_images": {"type": "boolean"},
        "missing_gtin_or_sku": {"type": "boolean"},
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "product": {
                "type": "object",
                "additionalProperties": False,
                "properties": product_properties,
                "required": product_required,
            },
            "geo_signals": {
                "type": "object",
                "additionalProperties": False,
                "properties": geo_properties,
                "required": list(geo_properties),
            },
            "agent_readiness": {
                "type": "object",
                "additionalProperties": False,
                "properties": agent_properties,
                "required": list(agent_properties),
            },
            "critical_flags": {
                "type": "object",
                "additionalProperties": False,
                "properties": flag_properties,
                "required": list(flag_properties),
            },
        },
        "required": ["product", "geo_signals", "agent_readiness", "critical_flags"],
    }


def _render_extract_prompt(url: str, html: str, meta: dict) -> str:
    metadata = {
        "seo_title": meta.get("seo_title"),
        "seo_description": meta.get("seo_description"),
        "og_image": meta.get("og_image"),
        "has_video": meta.get("has_video"),
        "video_links": meta.get("video_links") or [],
        "image_count": meta.get("image_count"),
        "min_image_res": meta.get("min_image_res"),
        "checkout_available": meta.get("checkout_available"),
    }
    structured = meta.get("structured_data")
    return EXTRACT_PROMPT.format(
        url=url,
        metadata=json.dumps(metadata, ensure_ascii=False),
        structured_data=json.dumps(structured, ensure_ascii=False) if structured else "null",
        html=html,
    )


async def _extract_fields_with_openai(url: str, html: str, api_key: str, model: str, meta: dict | None = None) -> dict:
    schema = _geo_extraction_schema()
    prompt = _render_extract_prompt(url, html, meta or {})
    payload = {
        "model": model,
        "instructions": (
            "You extract normalized ecommerce product data and GEO answer-density signals. "
            "Use only visible page evidence, metadata, and provided JSON-LD. Do not invent product facts. Return JSON only."
        ),
        "input": prompt,
        "text": {
            "format": {
                "type": "json_schema",
                "name": "product_page_extraction",
                "strict": True,
                "schema": schema,
            }
        },
    }
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=60) as client:
        response = await client.post("https://api.openai.com/v1/responses", json=payload, headers=headers)
        response.raise_for_status()
        data = response.json()

    output_text = data.get("output_text")
    if not output_text:
        for item in data.get("output", []):
            for content in item.get("content", []):
                if content.get("type") in {"output_text", "text"} and content.get("text"):
                    output_text = content["text"]
                    break
            if output_text:
                break
    if not output_text:
        return {}
    return json.loads(output_text)


async def _extract_fields_with_anthropic(url: str, html: str, api_key: str, model: str, meta: dict | None = None) -> dict:
    client = anthropic.AsyncAnthropic(api_key=api_key)
    prompt = _render_extract_prompt(url, html, meta or {})

    supports_thinking = "opus" in model or "sonnet" in model
    extra = {"thinking": {"type": "enabled", "budget_tokens": 5000}} if supports_thinking else {}

    response = await client.messages.create(
        model=model,
        max_tokens=4096,
        messages=[{
            "role": "user",
            "content": prompt,
        }],
        **extra,
    )

    result_text = ""
    for block in response.content:
        if block.type == "text":
            result_text = block.text
            break

    cleaned_json = result_text.strip()
    if cleaned_json.startswith("```"):
        lines = cleaned_json.split("\n")
        cleaned_json = "\n".join(lines[1:] if lines[0].startswith("```") else lines)
    if cleaned_json.endswith("```"):
        cleaned_json = cleaned_json[: cleaned_json.rfind("```")]
    cleaned_json = cleaned_json.strip()

    start = cleaned_json.find("{")
    end = cleaned_json.rfind("}")
    if start != -1 and end != -1:
        cleaned_json = cleaned_json[start:end + 1]

    try:
        return json.loads(cleaned_json)
    except json.JSONDecodeError:
        try:
            return json.loads(cleaned_json + "}")
        except Exception:
            return {}


def _is_transient_ai_error(exc: Exception) -> bool:
    """429 or 5xx from the AI provider — worth a fallback retry."""
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code == 429 or 500 <= exc.response.status_code < 600
    if isinstance(exc, anthropic.RateLimitError):
        return True
    if isinstance(exc, (anthropic.APIStatusError, anthropic.APIError)):
        status = getattr(exc, "status_code", None)
        return status == 429 or (status is not None and 500 <= status < 600)
    return False


async def _call_ai_extractor(provider: str, url: str, html: str, api_key: str, model: str, meta: dict) -> dict:
    if provider == "anthropic":
        return await _extract_fields_with_anthropic(url, html, api_key, model, meta=meta)
    return await _extract_fields_with_openai(url, html, api_key, model, meta=meta)


async def extract_product_from_url(
    url: str,
    api_key: str,
    model: str = "gpt-5-mini",
    provider: str = "openai",
    config: CrawlerConfig | None = None,
    limiter: RateLimiter | None = None,
    fallback: tuple[str, str, str] | None = None,
) -> tuple[Product, dict]:
    """
    Fetches a URL and uses the configured backend AI provider to extract product data.
    Returns (Product, raw_fields_dict).

    `fallback` is an optional (provider, api_key, model) used if the primary call
    returns a transient error (429 or 5xx). Lets us survive temporary OpenAI
    rate-limits by falling back to Anthropic (or vice versa).
    """
    html = await fetch_html(url, config=config, limiter=limiter)
    meta = _extract_meta_tags(html)
    structured_data = _extract_json_ld(html)
    if structured_data:
        meta["structured_data"] = structured_data
    meta["video_links"] = _extract_video_links(html)
    meta["has_video"] = bool(meta["video_links"] or re.search(r"<video\b", html, re.IGNORECASE))
    meta["image_count"] = _extract_image_count(html)
    meta["min_image_res"] = _extract_min_image_res(html)
    meta["checkout_available"] = _detect_checkout_available(html)
    cleaned = _clean_html(html)

    try:
        fields = await _call_ai_extractor(provider, url, cleaned, api_key, model, meta)
    except Exception as exc:
        if fallback and fallback[1] and _is_transient_ai_error(exc):
            fb_provider, fb_key, fb_model = fallback
            fields = await _call_ai_extractor(fb_provider, url, cleaned, fb_key, fb_model, meta)
        else:
            raise
    fields = _normalize_extracted_fields(fields)

    if fields.get("has_video") is None:
        fields["has_video"] = meta["has_video"]
    if not fields.get("video_links") and meta.get("video_links"):
        fields["video_links"] = meta["video_links"]
    if fields.get("image_count") is None and meta.get("image_count") is not None:
        fields["image_count"] = meta["image_count"]
    if not fields.get("min_image_res") and meta.get("min_image_res"):
        fields["min_image_res"] = meta["min_image_res"]
    if fields.get("checkout_available") is None:
        fields["checkout_available"] = meta["checkout_available"]
    if fields.get("api_or_feed_available") is None:
        fields["api_or_feed_available"] = bool(meta.get("structured_data"))
    if fields.get("has_real_time_inventory_signal") is None:
        fields["has_real_time_inventory_signal"] = bool(fields.get("availability") or fields.get("inventory_visible"))
    if fields.get("price_transparency") is None:
        fields["price_transparency"] = bool(fields.get("price") is not None and fields.get("currency"))

    # Override seo fields with raw meta if AI missed them
    if not fields.get("seo_title") and meta["seo_title"]:
        fields["seo_title"] = meta["seo_title"]
    if not fields.get("seo_description") and meta["seo_description"]:
        fields["seo_description"] = meta["seo_description"]

    # Build canonical Product
    domain = urlparse(url).netloc
    product_id = _url_to_product_id(url)

    images: list[ProductImage] = []
    if fields.get("image_url"):
        images.append(
            ProductImage(
                url=fields["image_url"],
                alt_text=fields.get("image_alt_text"),
                width=fields.get("image_width"),
                height=fields.get("image_height"),
            )
        )
    elif meta.get("og_image"):
        images.append(ProductImage(url=meta["og_image"], alt_text=None))
    if fields.get("has_multiple_images"):
        img_url = fields.get("image_url") or ""
        if img_url:
            images.append(ProductImage(url=img_url, alt_text="Additional product image"))

    variants: list[ProductVariant] = []
    price = fields.get("price")
    sku = fields.get("sku")
    if price or sku:
        variants.append(ProductVariant(
            id=f"{product_id}-v1",
            sku=str(sku) if sku else None,
            barcode=str(fields.get("gtin")) if fields.get("gtin") else None,
            gtin=str(fields.get("gtin")) if fields.get("gtin") else None,
            mpn=str(fields.get("mpn")) if fields.get("mpn") else None,
            price=float(price) if price else None,
            currency=fields.get("currency"),
            inventory_quantity=1 if fields.get("inventory_visible") else None,
            availability=fields.get("availability"),
            option_values=[],
        ))
        if fields.get("has_multiple_variants"):
            variants.append(ProductVariant(
                id=f"{product_id}-v2",
                sku=f"{sku}-2" if sku else None,
                barcode=str(fields.get("gtin")) if fields.get("gtin") else None,
                gtin=str(fields.get("gtin")) if fields.get("gtin") else None,
                mpn=str(fields.get("mpn")) if fields.get("mpn") else None,
                price=float(price) if price else None,
                currency=fields.get("currency"),
                inventory_quantity=1 if fields.get("inventory_visible") else None,
                availability=fields.get("availability"),
                option_values=[],
            ))

    tags = fields.get("tags") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",") if t.strip()]

    product = Product(
        id=product_id,
        title=fields.get("title") or domain,
        vendor=fields.get("vendor"),
        brand=fields.get("vendor"),
        description=fields.get("description"),
        product_type=fields.get("category"),
        category=fields.get("category"),
        tags=tags,
        seo_title=fields.get("seo_title"),
        seo_description=fields.get("seo_description"),
        images=images,
        variants=variants,
        image_count=fields.get("image_count"),
        min_image_res=fields.get("min_image_res"),
        has_video=fields.get("has_video"),
        video_links=fields.get("video_links") or [],
        url=url,
        handle=product_id,
        availability=fields.get("availability"),
        currency=fields.get("currency"),
        gtin=str(fields.get("gtin")) if fields.get("gtin") else None,
        mpn=str(fields.get("mpn")) if fields.get("mpn") else None,
        average_rating=fields.get("average_rating"),
        review_count=fields.get("review_count"),
        shipping_policy_text=fields.get("shipping_policy_text"),
        returns_policy_text=fields.get("returns_policy_text"),
        faq_available=fields.get("faq_available"),
        size_guide_available=fields.get("size_guide_available"),
        material=fields.get("material"),
        care_instructions=fields.get("care_instructions"),
        ingredients=fields.get("ingredients"),
        usage_instructions=fields.get("usage_instructions"),
        warranty_text=fields.get("warranty_text"),
        compatibility_text=fields.get("compatibility_text"),
        model_number=fields.get("model_number"),
        dimensions=fields.get("dimensions"),
        certifications=fields.get("certifications") or [],
        compliance_text=fields.get("compliance_text"),
        third_party_evidence_text=fields.get("third_party_evidence_text"),
        delivery_promise_text=fields.get("delivery_promise_text"),
        description_word_count=fields.get("description_word_count"),
        first_sentence_clarity=fields.get("first_sentence_clarity"),
        answers_problem=fields.get("answers_problem"),
        answers_usage_case=fields.get("answers_usage_case"),
        answers_compatibility=fields.get("answers_compatibility"),
        has_technical_specs_table=fields.get("has_technical_specs_table"),
        is_marketing_fluff_heavy=fields.get("is_marketing_fluff_heavy"),
        agent_constraint_coverage=fields.get("agent_constraint_coverage"),
        agent_hard_constraints_covered=fields.get("agent_hard_constraints_covered"),
        has_real_time_inventory_signal=fields.get("has_real_time_inventory_signal"),
        checkout_available=fields.get("checkout_available"),
        api_or_feed_available=fields.get("api_or_feed_available"),
        price_transparency=fields.get("price_transparency"),
        structured_data=meta.get("structured_data"),
    )

    return product, fields
