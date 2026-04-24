import json
from typing import AsyncGenerator

import anthropic

from app.models.product import Product, ProductImage
from app.models.score import ProductScore
from app.scoring.engine import ScoreEngine


def _build_prompt(product: Product, score: ProductScore) -> str:
    issues_text = "\n".join(
        f"  - [{i.severity.upper()}] {i.title}: {i.recommendation}"
        for i in score.issues
    )
    variants_info = f"{len(product.variants)} variant(s)"
    if product.variants:
        sample = product.variants[0]
        variants_info += f" (e.g. ${sample.price}, SKU: {sample.sku or 'none'})"

    return f"""You are a world-class ecommerce conversion specialist and SEO expert.

Analyze this product listing that scored {score.score}/100 (Grade {score.grade}) and rewrite it to maximize conversion, SEO visibility, and purchase confidence.

CURRENT LISTING:
  Title: {product.title}
  Vendor: {product.vendor or "Not set"}
  Description: {(product.description or "Not set")[:500]}
  Category: {product.category or "Not set"}
  Tags: {", ".join(product.tags) if product.tags else "None"}
  SEO Title: {product.seo_title or "Not set"}
  SEO Description: {product.seo_description or "Not set"}
  Primary Image Alt Text: {product.images[0].alt_text if product.images else "No image"}
  Variants: {variants_info}

QUALITY ISSUES (Score: {score.score}/100, Grade {score.grade}):
{issues_text if issues_text else "  No major issues found"}

REWRITE RULES:
  1. title — 40-70 chars, benefit/keyword first, avoid filler words
  2. description — 100-150 words, benefits-first, sensory language, specific materials/specs, trust signals
  3. seo_title — under 70 chars, brand + primary keyword + key differentiator
  4. seo_description — under 160 chars, action-oriented, key benefit + CTA
  5. alt_text — 10-20 words, describes what is visually in the image, keyword-relevant
  6. tags — 8-12 tags: material, use-case, audience, style, occasion, collection

Return ONLY a valid JSON object with exactly these keys — no markdown, no explanation:
{{
  "title": "...",
  "description": "...",
  "seo_title": "...",
  "seo_description": "...",
  "alt_text": "...",
  "tags": ["tag1", "tag2", "tag3"]
}}"""


async def stream_rewrite(
    product: Product,
    score: ProductScore,
    api_key: str,
    engine: ScoreEngine,
    model: str = "claude-opus-4-7",
) -> AsyncGenerator[str, None]:
    client = anthropic.AsyncAnthropic(api_key=api_key)
    result_text = ""

    supports_thinking = "opus" in model or "sonnet" in model
    extra = {"thinking": {"type": "enabled", "budget_tokens": 8000}} if supports_thinking else {}

    try:
        async with client.messages.stream(
            model=model,
            max_tokens=4096,
            messages=[{"role": "user", "content": _build_prompt(product, score)}],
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

        cleaned = result_text.strip()
        if cleaned.startswith("```"):
            lines = cleaned.split("\n")
            cleaned = "\n".join(lines[1:] if lines[0].startswith("```") else lines)
        if cleaned.endswith("```"):
            cleaned = cleaned[: cleaned.rfind("```")]

        fields = json.loads(cleaned)

        # Apply suggestions to product and rescore to simulate improvement
        updates: dict = {
            "title": fields.get("title", product.title),
            "description": fields.get("description", product.description),
            "seo_title": fields.get("seo_title", product.seo_title),
            "seo_description": fields.get("seo_description", product.seo_description),
        }
        tag_val = fields.get("tags", product.tags)
        updates["tags"] = tag_val if isinstance(tag_val, list) else [t.strip() for t in tag_val.split(",")]

        new_product = product.model_copy(update=updates)

        if product.images and fields.get("alt_text"):
            new_images = list(product.images)
            new_images[0] = ProductImage(url=new_images[0].url, alt_text=fields["alt_text"])
            new_product = new_product.model_copy(update={"images": new_images})

        new_score = engine.score_product(new_product)

        yield f"data: {json.dumps({'type': 'result', 'fields': fields, 'old_score': score.score, 'old_grade': score.grade, 'new_score': new_score.score, 'new_grade': new_score.grade, 'issues_fixed': len(score.issues) - len(new_score.issues)})}\n\n"

    except json.JSONDecodeError as e:
        yield f"data: {json.dumps({'type': 'error', 'message': f'Could not parse AI response as JSON: {e}'})}\n\n"
    except anthropic.AuthenticationError:
        yield f"data: {json.dumps({'type': 'error', 'message': 'Invalid Anthropic API key. Please check and try again.'})}\n\n"
    except Exception as e:
        yield f"data: {json.dumps({'type': 'error', 'message': str(e)})}\n\n"

    yield "data: [DONE]\n\n"
