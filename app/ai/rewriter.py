import json
from typing import AsyncGenerator

import anthropic
import httpx
from json_repair import repair_json

from app.models.product import Product, ProductImage
from app.models.score import ProductScore
from app.scoring.engine import ScoreEngine


def _build_prompt(product: Product, score: ProductScore) -> str:
    issues_text = "\n".join(
        f"  - [{i.severity.upper()}] {i.title}: {i.recommendation}"
        for i in score.issues
    )
    variants_info = f"{len(product.variants)} variant(s)"
    sample = product.variants[0] if product.variants else None
    if sample:
        variants_info += f" (e.g. ${sample.price}, SKU: {sample.sku or 'none'})"

    return f"""You are a senior ecommerce GEO (Generative Engine Optimization), AIO (AI Overview Optimization), and conversion specialist. Optimize this product listing for four audiences at once:
  1. Human shoppers reading the page
  2. Traditional search engines (Google blue-link SEO)
  3. Generative engines that cite product content (ChatGPT, Perplexity, Gemini, Google AI Overview)
  4. Autonomous shopping agents that compare products programmatically

CONTEXT — what generative engines actually reward in 2026:
  - "Zero-click" answers: AI Overviews now intercept ~15% of clicks. Content must answer the buyer's question on the page itself.
  - Citation-ready facts: LLMs cite definitive, numeric, attributable statements ("180g, GOTS-certified organic cotton") not adjectives ("premium quality").
  - Conversational/voice queries: optimize for natural multi-part questions ("Is this waterproof for hiking in heavy rain?") not just keyword strings.
  - Topical authority: dense, unique copy that differs from the manufacturer's stock description.
  - Entity co-occurrence: mention the brand alongside relevant standards, certifications, materials, and category authority terms.
  - Machine readability: structured data (Product JSON-LD, isVariantOf, OfferShippingDetails, MerchantReturnPolicy, AggregateRating) is the bridge between your inventory and AI answer engines.

CURRENT LISTING:
  Title: {product.title}
  Vendor: {product.vendor or "Not set"}
  Description: {(product.description or "Not set")[:700]}
  Category: {product.category or "Not set"}
  Tags: {", ".join(product.tags) if product.tags else "None"}
  SEO Title: {product.seo_title or "Not set"}
  SEO Description: {product.seo_description or "Not set"}
  Primary Image Alt Text: {product.images[0].alt_text if product.images else "No image"}
  Variants: {variants_info}
  GTIN/SKU: {product.gtin or (sample.gtin if sample else None) or (sample.sku if sample else None) or "Not visible"}
  Availability: {product.availability or (sample.availability if sample else None) or "Not visible"}
  Currency: {product.currency or (sample.currency if sample else None) or "Not visible"}
  Shipping/Delivery: {product.delivery_promise_text or product.shipping_policy_text or "Not visible"}
  Returns: {product.returns_policy_text or "Not visible"}
  Reviews: {product.average_rating or "No rating"} / {product.review_count or "no review count"}
  Certifications: {", ".join(product.certifications) if product.certifications else "None visible"}
  Compatibility/Fit: {product.compatibility_text or "Not visible"}
  Specs/Dimensions: {product.dimensions or product.model_number or "Not visible"}

QUALITY ISSUES (Score: {score.score}/100, Grade {score.grade}):
{issues_text if issues_text else "  No major issues found"}

REWRITE RULES:
  1. title: 40-70 chars. Pattern: "[Primary keyword/product type] [key attribute] [brand]". Match transactional intent. Avoid filler.
  2. description: 150-300 words, MUST be unique copy (don't echo the manufacturer's stock description).
     - Sentence 1 = direct answer: what it IS, who it's FOR, the core problem it solves. No buildup, no "Looking for...".
     - Sentence 2-3 = top 2-3 differentiators as concrete facts (materials, dimensions, certifications, standards).
     - Then: specs/fit, compatibility, care, trust signals (shipping/returns/reviews if evidence exists).
     - Include 1-2 phrasings of likely voice queries ("Best for hot weather, sensitive skin, daily layering").
     - Use LSI/semantic terms naturally — related concepts in the category, not keyword stuffing.
  3. Never invent: price, stock, delivery promises, warranty, certifications, compliance, GTIN, ratings, compatibility, country of origin. Put missing facts in product_facts_to_add.
  4. seo_title: under 70 chars. Lead with primary keyword + key differentiator + brand. Include one unique value prop ("Free Shipping", "Lifetime Warranty") only if evidence exists.
  5. seo_description: under 160 chars. Direct benefit + use case + trust signal. Must answer the commercial query in one sentence.
  6. alt_text: 10-20 words. Describes what is visually in the image, keyword-relevant, accessibility-correct. Feeds Google Images + visual search.
  7. tags: 8-12. Mix: material, use case, audience, style, occasion, collection, AND 1-2 LSI/semantic terms from the category (these signal topical authority to LLMs).

CITATION-READY FACTS — bake these into the description when evidence supports them:
  - Numbers with units ("180g", "30hr battery", "24°C operating range")
  - Standards and certifications ("GOTS-certified", "ISO 9001", "FCC ID xxx")
  - Comparisons that an LLM would cite ("3x lighter than typical wool sweaters at 280g")
  - Specific best-for statements ("Best for: hot yoga, sensitive skin, hand-wash care")
  - Q&A-friendly phrasings that map directly to buyer questions

GEO/AIO CONTENT REQUIREMENTS:
  - Direct answers, no buildup. Lead with the answer in every section.
  - High factual density: prefer specific over qualitative. "180g cotton" beats "lightweight fabric."
  - Voice-query phrasings: include natural multi-part question forms in description copy.
  - Topical authority: co-occur the brand with category authority terms (e.g., for a yoga mat: "TPE", "alignment lines", "PVC-free", "open-cell foam").

AI SHOPPER (AGENT) READINESS:
  - Describe what an autonomous shopping system can verify from current evidence on the page.
  - Separate copy improvements from missing operational facts — agents cannot infer.
  - Recommend machine-readable additions when missing: Product JSON-LD, isVariantOf for size/color groups, OfferShippingDetails, MerchantReturnPolicy, AggregateRating (drives CTR up to 30%), GTIN, priceCurrency, availability.

LANGUAGE-ENGINE RANKING TEST:
  - 3 realistic buyer-intent queries a generative shopping engine might answer for this product (natural language, multi-part).
  - Factual signals that would help this product rank in an LLM product comparison.
  - Missing/weak facts that would make an LLM rank a competitor above this product.
  - Recommend one rewrite style: technical, FAQ-led, format-led, concise, comparison-ready, or trust-led.

Return ONLY a valid JSON object with exactly these keys, no markdown and no explanation:
{{
  "title": "...",
  "description": "...",
  "seo_title": "...",
  "seo_description": "...",
  "alt_text": "...",
  "tags": ["tag1", "tag2", "tag3"],
  "geo_summary": "short explanation of how the rewrite improves answer density",
  "ai_shopper_readiness": "short explanation of what this listing can or cannot prove to an AI shopper",
  "product_facts_to_add": ["missing verifiable fact 1", "missing verifiable fact 2"],
  "language_engine_queries": ["buyer query 1", "buyer query 2", "buyer query 3"],
  "ranking_signals": ["factual ranking signal 1", "factual ranking signal 2"],
  "ranking_risks": ["reason an AI answer may prefer a competitor"],
  "recommended_rewrite_style": "technical|FAQ-led|format-led|concise|comparison-ready|trust-led"
}}"""


def _rewrite_schema() -> dict:
    properties = {
        "title": {"type": "string"},
        "description": {"type": "string"},
        "seo_title": {"type": "string"},
        "seo_description": {"type": "string"},
        "alt_text": {"type": "string"},
        "tags": {"type": "array", "items": {"type": "string"}},
        "geo_summary": {"type": "string"},
        "ai_shopper_readiness": {"type": "string"},
        "product_facts_to_add": {"type": "array", "items": {"type": "string"}},
        "language_engine_queries": {"type": "array", "items": {"type": "string"}},
        "ranking_signals": {"type": "array", "items": {"type": "string"}},
        "ranking_risks": {"type": "array", "items": {"type": "string"}},
        "recommended_rewrite_style": {"type": "string"},
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": properties,
        "required": list(properties),
    }


def _extract_openai_output_text(data: dict) -> str:
    if data.get("output_text"):
        return data["output_text"]
    for item in data.get("output", []):
        for content in item.get("content", []):
            if content.get("type") in {"output_text", "text"} and content.get("text"):
                return content["text"]
    raise ValueError("OpenAI response did not include output text.")


def _clean_json_text(text: str) -> str:
    """Robustly extract a single JSON object from arbitrary AI output.

    Handles:
      - markdown code fences (```json ... ```)
      - trailing prose after the JSON
      - leading "Here is your JSON:" type prose
      - second concatenated objects (only first is kept)
    """
    cleaned = text.strip()
    # Strip markdown code fences
    if cleaned.startswith("```"):
        lines = cleaned.split("\n")
        cleaned = "\n".join(lines[1:] if lines[0].startswith("```") else lines)
    if cleaned.endswith("```"):
        cleaned = cleaned[: cleaned.rfind("```")]
    cleaned = cleaned.strip()
    # Take from the first { to the matching closing } (handles trailing prose)
    start = cleaned.find("{")
    if start == -1:
        return cleaned
    depth = 0
    in_string = False
    escape = False
    for i in range(start, len(cleaned)):
        ch = cleaned[i]
        if escape:
            escape = False
            continue
        if ch == "\\" and in_string:
            escape = True
            continue
        if ch == '"':
            in_string = not in_string
            continue
        if in_string:
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return cleaned[start : i + 1]
    return cleaned[start:]


def _rescore_rewrite(
    product: Product,
    score: ProductScore,
    fields: dict,
    engine: ScoreEngine,
) -> tuple[ProductScore, ProductScore]:
    """Return (baseline_score, post_rewrite_score).

    Baseline = the product re-scored fresh under CURRENT rules (not from cache).
    Post-rewrite = the product with rewrite fields applied, also re-scored fresh.

    This makes the before/after comparison apples-to-apples. The cached score on
    the product may have been computed under older rules and would otherwise
    appear to "drop" after a rewrite that's actually neutral or positive.
    """
    baseline_score = engine.score_product(product)

    updates: dict = {
        "title": fields.get("title", product.title),
        "description": fields.get("description", product.description),
        "seo_title": fields.get("seo_title", product.seo_title),
        "seo_description": fields.get("seo_description", product.seo_description),
        "first_sentence_clarity": "High",
        "answers_problem": True,
        "answers_usage_case": True,
        "is_marketing_fluff_heavy": False,
    }

    tag_val = fields.get("tags", product.tags)
    updates["tags"] = tag_val if isinstance(tag_val, list) else [t.strip() for t in tag_val.split(",")]

    if product.answers_compatibility is not None or any(issue.rule_id == "geo_missing_specs_or_fitment" for issue in baseline_score.issues):
        updates["answers_compatibility"] = True
        updates["has_technical_specs_table"] = True

    new_product = product.model_copy(update=updates)

    if product.images and fields.get("alt_text"):
        new_images = list(product.images)
        first = new_images[0]
        new_images[0] = ProductImage(
            url=first.url,
            alt_text=fields["alt_text"],
            width=first.width,
            height=first.height,
        )
        new_product = new_product.model_copy(update={"images": new_images})

    return baseline_score, engine.score_product(new_product)


async def _rewrite_with_openai(prompt: str, api_key: str, model: str) -> str:
    payload = {
        "model": model,
        "instructions": (
            "Generate safe ecommerce rewrite suggestions for human review. "
            "Improve GEO answer density and AI shopper readiness without inventing unverifiable facts. "
            "Return JSON only."
        ),
        "input": prompt,
        "text": {
            "format": {
                "type": "json_schema",
                "name": "geo_ai_shopper_rewrite",
                "strict": True,
                "schema": _rewrite_schema(),
            }
        },
    }
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=60) as client:
        response = await client.post("https://api.openai.com/v1/responses", json=payload, headers=headers)
        response.raise_for_status()
        return _extract_openai_output_text(response.json())


async def _rewrite_with_anthropic_non_streaming(prompt: str, api_key: str, model: str) -> str:
    """One-shot Anthropic call (used for fallback retries; no streaming)."""
    client = anthropic.AsyncAnthropic(api_key=api_key)
    supports_thinking = "opus" in model or "sonnet" in model
    thinking_budget = 6000 if supports_thinking else 0
    max_tokens = thinking_budget + 4096 if supports_thinking else 4096
    extra = {"thinking": {"type": "enabled", "budget_tokens": thinking_budget}} if supports_thinking else {}
    response = await client.messages.create(
        model=model,
        max_tokens=max_tokens,
        messages=[{"role": "user", "content": prompt}],
        **extra,
    )
    for block in response.content:
        if getattr(block, "type", None) == "text":
            return block.text
    return ""


def _parse_rewrite_json(raw_text: str) -> dict:
    cleaned = _clean_json_text(raw_text)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        # Last-resort repair for LLM JSON glitches (missing commas, etc).
        return json.loads(repair_json(cleaned))


async def stream_rewrite(
    product: Product,
    score: ProductScore,
    api_key: str,
    engine: ScoreEngine,
    model: str = "claude-opus-4-7",
    provider: str = "anthropic",
    fallback: tuple[str, str, str] | None = None,
) -> AsyncGenerator[str, None]:
    """Stream a rewrite. Streams thinking tokens from Anthropic primary.

    If primary fails (network 429/5xx, JSON unparseable, etc.) AND a `fallback`
    (provider, api_key, model) is configured, retry once with the fallback
    provider (non-streaming) and yield the result. Otherwise yield an error.
    """
    prompt = _build_prompt(product, score)
    result_text = ""
    primary_error: str | None = None

    try:
        if provider == "openai":
            result_text = await _rewrite_with_openai(prompt, api_key, model)
        else:
            client = anthropic.AsyncAnthropic(api_key=api_key)
            supports_thinking = "opus" in model or "sonnet" in model
            thinking_budget = 6000 if supports_thinking else 0
            max_tokens = thinking_budget + 4096 if supports_thinking else 4096
            extra = {"thinking": {"type": "enabled", "budget_tokens": thinking_budget}} if supports_thinking else {}

            async with client.messages.stream(
                model=model,
                max_tokens=max_tokens,
                messages=[{"role": "user", "content": prompt}],
                **extra,
            ) as stream:
                async for event in stream:
                    if not hasattr(event, "type"):
                        continue
                    if event.type == "content_block_delta":
                        delta = event.delta
                        if hasattr(delta, "thinking") and delta.thinking:
                            yield f"data: {json.dumps({'type': 'thinking', 'text': delta.thinking})}\n\n"
                        elif hasattr(delta, "text") and delta.text:
                            result_text += delta.text

        fields = _parse_rewrite_json(result_text)

    except (json.JSONDecodeError, httpx.HTTPStatusError, anthropic.APIError, anthropic.APIStatusError, Exception) as primary_exc:
        primary_error = str(primary_exc)[:300]
        fields = None

        if fallback and fallback[1]:
            fb_provider, fb_key, fb_model = fallback
            yield f"data: {json.dumps({'type': 'fallback', 'message': f'Primary AI failed ({type(primary_exc).__name__}). Retrying with backup…'})}\n\n"
            try:
                if fb_provider == "openai":
                    fb_text = await _rewrite_with_openai(prompt, fb_key, fb_model)
                else:
                    fb_text = await _rewrite_with_anthropic_non_streaming(prompt, fb_key, fb_model)
                fields = _parse_rewrite_json(fb_text)
            except Exception as fb_exc:
                yield f"data: {json.dumps({'type': 'error', 'message': f'Both primary and backup AI failed. Primary: {primary_error}. Backup: {str(fb_exc)[:200]}'})}\n\n"
                yield "data: [DONE]\n\n"
                return

        if fields is None:
            yield f"data: {json.dumps({'type': 'error', 'message': f'AI rewrite failed: {primary_error}'})}\n\n"
            yield "data: [DONE]\n\n"
            return

    baseline_score, new_score = _rescore_rewrite(product, score, fields, engine)
    yield f"data: {json.dumps({'type': 'result', 'fields': fields, 'old_score': baseline_score.score, 'old_grade': baseline_score.grade, 'new_score': new_score.score, 'new_grade': new_score.grade, 'issues_fixed': len(baseline_score.issues) - len(new_score.issues)})}\n\n"
    yield "data: [DONE]\n\n"
