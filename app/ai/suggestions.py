import json
from typing import Any, Dict, List, Literal, Optional

import httpx
from pydantic import BaseModel, Field

from app.models.product import Product
from app.models.score import ProductScore
from app.utils.text import clean_text

SafeSuggestionField = Literal["seo_title", "seo_description", "image_alt_text", "tags", "category"]
SuggestionSource = Literal["deterministic", "openai"]


class Suggestion(BaseModel):
    field: SafeSuggestionField
    issue_rule_id: str
    current_value: str | list[str] | None = None
    suggested_value: str | list[str]
    rationale: str
    confidence: Literal["low", "medium", "high"] = "medium"
    source: SuggestionSource = "deterministic"
    requires_human_review: bool = True


class SafeSuggestionResponse(BaseModel):
    product_id: str
    suggestions: List[Suggestion] = Field(default_factory=list)


SAFE_SUGGESTION_FIELDS: set[str] = {"seo_title", "seo_description", "image_alt_text", "tags", "category"}
FIXABLE_RULES: set[str] = {
    "missing_seo_title",
    "missing_seo_description",
    "primary_image_alt_text_missing",
    "no_tags",
    "missing_category",
}


class SafeSuggestionService:
    """Keeps AI suggestions scoped to low-risk metadata; scoring remains rule-based."""

    def suggest(self, product: Product, score: Optional[ProductScore] = None) -> SafeSuggestionResponse:
        suggestions: List[Suggestion] = []
        failed_rules = {issue.rule_id for issue in score.issues} if score else set(FIXABLE_RULES)
        title = clean_text(product.title)
        vendor = clean_text(product.vendor)
        description = clean_text(product.description)

        if "missing_seo_title" in failed_rules and not clean_text(product.seo_title) and title:
            suggestions.append(
                Suggestion(
                    issue_rule_id="missing_seo_title",
                    field="seo_title",
                    current_value=product.seo_title,
                    suggested_value=self._seo_title(title, vendor),
                    rationale="SEO title is missing and can be derived from the normalized title and vendor.",
                    confidence="high",
                )
            )

        if "missing_seo_description" in failed_rules and not clean_text(product.seo_description) and description:
            suggestions.append(
                Suggestion(
                    issue_rule_id="missing_seo_description",
                    field="seo_description",
                    current_value=product.seo_description,
                    suggested_value=self._seo_description(description),
                    rationale="SEO description is missing and can be summarized from existing description copy.",
                    confidence="medium",
                )
            )

        if "primary_image_alt_text_missing" in failed_rules and product.images and not clean_text(product.images[0].alt_text) and title:
            suggestions.append(
                Suggestion(
                    issue_rule_id="primary_image_alt_text_missing",
                    field="image_alt_text",
                    current_value=product.images[0].alt_text,
                    suggested_value=title,
                    rationale="Primary image alt text is missing and can start from the product title.",
                    confidence="medium",
                )
            )

        if "no_tags" in failed_rules and not product.tags:
            tags = self._tags(product)
            if tags:
                suggestions.append(
                    Suggestion(
                        issue_rule_id="no_tags",
                        field="tags",
                        current_value=product.tags,
                        suggested_value=tags,
                        rationale="Tags are missing and can be seeded from category, product type, and vendor.",
                        confidence="medium",
                    )
                )

        if "missing_category" in failed_rules and not clean_text(product.category):
            category = clean_text(product.product_type)
            if category:
                suggestions.append(
                    Suggestion(
                        issue_rule_id="missing_category",
                        field="category",
                        current_value=product.category,
                        suggested_value=category,
                        rationale="Category is missing; product type is the safest available taxonomy fallback.",
                        confidence="medium",
                    )
                )

        return SafeSuggestionResponse(product_id=product.id, suggestions=suggestions)

    def _seo_title(self, title: str, vendor: str) -> str:
        value = f"{title} | {vendor}" if vendor and vendor.lower() not in title.lower() else title
        return value[:70].rstrip()

    def _seo_description(self, description: str) -> str:
        return description[:157].rstrip() + "..." if len(description) > 160 else description

    def _tags(self, product: Product) -> List[str]:
        candidates = [product.category, product.product_type, product.vendor]
        return [clean_text(candidate).lower() for candidate in candidates if clean_text(candidate)]


def allowed_suggestion_fields() -> Dict[str, bool]:
    return {field: True for field in sorted(SAFE_SUGGESTION_FIELDS)}


class OpenAISuggestionService:
    def __init__(self, api_key: str, model: str) -> None:
        self.api_key = api_key
        self.model = model

    async def suggest(self, product: Product, score: ProductScore) -> SafeSuggestionResponse:
        if not self.api_key:
            return SafeSuggestionResponse(product_id=product.id, suggestions=[])

        fixable_issues = [issue for issue in score.issues if issue.rule_id in FIXABLE_RULES]
        if not fixable_issues:
            return SafeSuggestionResponse(product_id=product.id, suggestions=[])

        payload = {
            "model": self.model,
            "instructions": (
                "You generate safe ecommerce listing suggestions for human review. "
                "Rules are the source of truth; do not invent product facts. "
                "Only suggest fields from the provided enum. Never suggest price, SKU, inventory, or compliance claims. "
                "Return concise, review-ready JSON only."
            ),
            "input": json.dumps(
                {
                    "product": {
                        "id": product.id,
                        "title": product.title,
                        "description": product.description,
                        "vendor": product.vendor,
                        "product_type": product.product_type,
                        "category": product.category,
                        "tags": product.tags,
                        "seo_title": product.seo_title,
                        "seo_description": product.seo_description,
                        "primary_image_alt_text": product.images[0].alt_text if product.images else None,
                        "variant_option_values": [
                            value for variant in product.variants for value in variant.option_values
                        ][:20],
                    },
                    "issues": [
                        {
                            "rule_id": issue.rule_id,
                            "title": issue.title,
                            "evidence": issue.evidence,
                            "recommendation": issue.recommendation,
                        }
                        for issue in fixable_issues
                    ],
                },
                ensure_ascii=True,
            ),
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "product_listing_suggestions",
                    "strict": True,
                    "schema": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            "suggestions": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "additionalProperties": False,
                                    "properties": {
                                        "issue_rule_id": {"type": "string"},
                                        "field": {
                                            "type": "string",
                                            "enum": ["seo_title", "seo_description", "image_alt_text", "tags", "category"],
                                        },
                                        "current_value": {
                                            "anyOf": [
                                                {"type": "string"},
                                                {"type": "array", "items": {"type": "string"}},
                                                {"type": "null"},
                                            ]
                                        },
                                        "suggested_value": {
                                            "anyOf": [
                                                {"type": "string"},
                                                {"type": "array", "items": {"type": "string"}},
                                            ]
                                        },
                                        "rationale": {"type": "string"},
                                        "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
                                    },
                                    "required": [
                                        "issue_rule_id",
                                        "field",
                                        "current_value",
                                        "suggested_value",
                                        "rationale",
                                        "confidence",
                                    ],
                                },
                            }
                        },
                        "required": ["suggestions"],
                    },
                }
            },
        }
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post("https://api.openai.com/v1/responses", json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()

        parsed = json.loads(self._extract_output_text(data))
        suggestions = [
            Suggestion(
                issue_rule_id=item["issue_rule_id"],
                field=item["field"],
                current_value=item.get("current_value"),
                suggested_value=item["suggested_value"],
                rationale=item["rationale"],
                confidence=item["confidence"],
                source="openai",
            )
            for item in parsed.get("suggestions", [])
            if item.get("issue_rule_id") in FIXABLE_RULES and item.get("field") in SAFE_SUGGESTION_FIELDS
        ]
        return SafeSuggestionResponse(product_id=product.id, suggestions=suggestions)

    def _extract_output_text(self, data: Dict[str, Any]) -> str:
        if data.get("output_text"):
            return data["output_text"]
        for item in data.get("output", []):
            for content in item.get("content", []):
                if content.get("type") in {"output_text", "text"} and content.get("text"):
                    return content["text"]
        raise ValueError("OpenAI response did not include output text.")
