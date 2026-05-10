import hashlib
import json
import re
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
You are a product data extraction expert. Analyze this ecommerce webpage and extract every piece of product information you can find.

URL: {url}

HTML CONTENT:
{html}

Extract ALL available product data and return ONLY a valid JSON object with these exact keys (use null for missing fields):

{{
  "title": "full product title",
  "vendor": "brand or seller name",
  "description": "full product description text (no HTML tags)",
  "price": 29.99,
  "sku": "SKU or product code if visible",
  "category": "product category or type",
  "tags": ["relevant", "tags", "from", "page"],
  "seo_title": "page <title> tag content or null",
  "seo_description": "meta description content or null",
  "image_url": "main product image URL (absolute)",
  "image_alt_text": "alt text of main image or null",
  "image_width": 1200,
  "image_height": 1200,
  "has_multiple_images": true,
  "has_multiple_variants": false,
  "inventory_visible": false
}}

Rules:
- description: extract ALL body text describing the product, strip HTML tags, keep it complete
- tags: infer from category, materials, use-case, audience visible on the page
- price: numeric only (no currency symbol)
- image_url: must be absolute URL starting with http
- image_width/image_height: use image HTML attributes, srcset hints, or null if unknown
- seo_title: extract from <title> tag
- seo_description: extract from <meta name="description">
- has_multiple_images: true if you see multiple product images or image gallery
- has_multiple_variants: true if you see size/color/option selectors
- inventory_visible: true if stock count or availability is shown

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
    # Strip script/style blocks first
    html = re.sub(r"<script[^>]*>.*?</script>", " ", html, flags=re.DOTALL | re.IGNORECASE)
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


async def _extract_fields_with_openai(url: str, html: str, api_key: str, model: str) -> dict:
    schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "title": {"type": ["string", "null"]},
            "vendor": {"type": ["string", "null"]},
            "description": {"type": ["string", "null"]},
            "price": {"type": ["number", "null"]},
            "sku": {"type": ["string", "null"]},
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
        },
        "required": [
            "title",
            "vendor",
            "description",
            "price",
            "sku",
            "category",
            "tags",
            "seo_title",
            "seo_description",
            "image_url",
            "image_alt_text",
            "image_width",
            "image_height",
            "has_multiple_images",
            "has_multiple_variants",
            "inventory_visible",
        ],
    }
    payload = {
        "model": model,
        "instructions": (
            "You extract normalized ecommerce product data from public product page text. "
            "Use only visible page evidence. Do not invent product facts. Return JSON only."
        ),
        "input": EXTRACT_PROMPT.format(url=url, html=html),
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


async def _extract_fields_with_anthropic(url: str, html: str, api_key: str, model: str) -> dict:
    client = anthropic.AsyncAnthropic(api_key=api_key)

    supports_thinking = "opus" in model or "sonnet" in model
    extra = {"thinking": {"type": "enabled", "budget_tokens": 5000}} if supports_thinking else {}

    response = await client.messages.create(
        model=model,
        max_tokens=4096,
        messages=[{
            "role": "user",
            "content": EXTRACT_PROMPT.format(url=url, html=html),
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


async def extract_product_from_url(
    url: str,
    api_key: str,
    model: str = "gpt-5-mini",
    provider: str = "openai",
    config: CrawlerConfig | None = None,
    limiter: RateLimiter | None = None,
) -> tuple[Product, dict]:
    """
    Fetches a URL and uses the configured backend AI provider to extract product data.
    Returns (Product, raw_fields_dict).
    """
    html = await fetch_html(url, config=config, limiter=limiter)
    meta = _extract_meta_tags(html)
    cleaned = _clean_html(html)

    if provider == "anthropic":
        fields = await _extract_fields_with_anthropic(url, cleaned, api_key, model)
    else:
        fields = await _extract_fields_with_openai(url, cleaned, api_key, model)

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
            price=float(price) if price else None,
            inventory_quantity=1 if fields.get("inventory_visible") else None,
            option_values=[],
        ))
        if fields.get("has_multiple_variants"):
            variants.append(ProductVariant(
                id=f"{product_id}-v2",
                sku=f"{sku}-2" if sku else None,
                price=float(price) if price else None,
                inventory_quantity=1 if fields.get("inventory_visible") else None,
                option_values=[],
            ))

    tags = fields.get("tags") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",") if t.strip()]

    product = Product(
        id=product_id,
        title=fields.get("title") or domain,
        vendor=fields.get("vendor"),
        description=fields.get("description"),
        product_type=fields.get("category"),
        category=fields.get("category"),
        tags=tags,
        seo_title=fields.get("seo_title"),
        seo_description=fields.get("seo_description"),
        images=images,
        variants=variants,
        url=url,
        handle=product_id,
    )

    return product, fields
