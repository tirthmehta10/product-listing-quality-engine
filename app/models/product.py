from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ProductImage(BaseModel):
    model_config = ConfigDict(extra="allow")

    url: str
    alt_text: Optional[str] = None
    width: Optional[int] = None
    height: Optional[int] = None


class ProductVariant(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    sku: Optional[str] = None
    barcode: Optional[str] = None
    gtin: Optional[str] = None
    mpn: Optional[str] = None
    price: Optional[float] = None
    currency: Optional[str] = None
    inventory_quantity: Optional[int] = None
    availability: Optional[str] = None
    option_values: List[str] = Field(default_factory=list)


class Product(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    title: str
    description: Optional[str] = None
    vendor: Optional[str] = None
    brand: Optional[str] = None
    product_type: Optional[str] = None
    category: Optional[str] = None
    tags: List[str] = Field(default_factory=list)

    seo_title: Optional[str] = None
    seo_description: Optional[str] = None

    images: List[ProductImage] = Field(default_factory=list)
    variants: List[ProductVariant] = Field(default_factory=list)
    image_count: Optional[int] = None
    min_image_res: Optional[str] = None
    has_video: Optional[bool] = None
    video_links: List[str] = Field(default_factory=list)

    handle: Optional[str] = None
    url: Optional[str] = None
    status: Optional[str] = None
    availability: Optional[str] = None
    currency: Optional[str] = None
    gtin: Optional[str] = None
    mpn: Optional[str] = None

    average_rating: Optional[float] = None
    review_count: Optional[int] = None
    shipping_policy_text: Optional[str] = None
    returns_policy_text: Optional[str] = None
    faq_available: Optional[bool] = None
    size_guide_available: Optional[bool] = None

    material: Optional[str] = None
    care_instructions: Optional[str] = None
    ingredients: Optional[str] = None
    usage_instructions: Optional[str] = None
    warranty_text: Optional[str] = None
    compatibility_text: Optional[str] = None
    model_number: Optional[str] = None
    dimensions: Optional[str] = None
    certifications: List[str] = Field(default_factory=list)
    compliance_text: Optional[str] = None
    third_party_evidence_text: Optional[str] = None
    delivery_promise_text: Optional[str] = None

    description_word_count: Optional[int] = None
    first_sentence_clarity: Optional[str] = None
    answers_problem: Optional[bool] = None
    answers_usage_case: Optional[bool] = None
    answers_compatibility: Optional[bool] = None
    has_technical_specs_table: Optional[bool] = None
    is_marketing_fluff_heavy: Optional[bool] = None
    agent_constraint_coverage: Optional[str] = None
    agent_hard_constraints_covered: Optional[bool] = None
    has_real_time_inventory_signal: Optional[bool] = None
    checkout_available: Optional[bool] = None
    api_or_feed_available: Optional[bool] = None
    price_transparency: Optional[bool] = None

    structured_data: Optional[Dict[str, Any]] = None
    metafields: Dict[str, Any] = Field(default_factory=dict)

    @field_validator("title")
    @classmethod
    def normalize_title(cls, value: str) -> str:
        return value.strip()

    @field_validator("tags", mode="before")
    @classmethod
    def normalize_tags(cls, value: Any) -> List[str]:
        if value is None:
            return []
        if isinstance(value, str):
            return [tag.strip() for tag in value.split(",") if tag.strip()]
        return value
