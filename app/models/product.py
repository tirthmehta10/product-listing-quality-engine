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
    price: Optional[float] = None
    inventory_quantity: Optional[int] = None
    option_values: List[str] = Field(default_factory=list)


class Product(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    title: str
    description: Optional[str] = None
    vendor: Optional[str] = None
    product_type: Optional[str] = None
    category: Optional[str] = None
    tags: List[str] = Field(default_factory=list)

    seo_title: Optional[str] = None
    seo_description: Optional[str] = None

    images: List[ProductImage] = Field(default_factory=list)
    variants: List[ProductVariant] = Field(default_factory=list)

    handle: Optional[str] = None
    url: Optional[str] = None
    status: Optional[str] = None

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
