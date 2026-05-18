import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from app.models.product import Product, ProductImage, ProductVariant
from app.utils.text import clean_text


class ShopifyProductNormalizer:
    def normalize_jsonl(self, jsonl_text: str) -> List[Product]:
        records = [json.loads(line) for line in jsonl_text.splitlines() if line.strip()]
        return self.normalize_records(records)

    def normalize_jsonl_file(self, path: Path) -> List[Product]:
        with path.open("r", encoding="utf-8") as file:
            records = [json.loads(line) for line in file if line.strip()]
        return self.normalize_records(records)

    def normalize_records(self, records: Iterable[Dict[str, Any]]) -> List[Product]:
        record_list = list(records)
        if any("__parentId" in record for record in record_list):
            return self._normalize_flattened_bulk_records(record_list)
        return [self.normalize_product(record) for record in record_list if self._looks_like_product(record)]

    def normalize_product(self, record: Dict[str, Any]) -> Product:
        images = self._images(record)
        variants = self._variants(record)
        seo = record.get("seo") or {}
        return Product(
            id=str(record["id"]),
            title=record.get("title") or "",
            description=clean_text(record.get("descriptionHtml") or record.get("description")),
            vendor=record.get("vendor"),
            brand=record.get("vendor"),
            product_type=record.get("productType"),
            category=record.get("category") or record.get("productCategory"),
            tags=record.get("tags") or [],
            seo_title=seo.get("title") or record.get("seo_title"),
            seo_description=seo.get("description") or record.get("seo_description"),
            images=images,
            variants=variants,
            handle=record.get("handle"),
            url=record.get("onlineStoreUrl") or record.get("url"),
            status=record.get("status"),
            structured_data=record.get("structured_data"),
            metafields=record.get("metafields") or {},
        )

    def _normalize_flattened_bulk_records(self, records: List[Dict[str, Any]]) -> List[Product]:
        product_records: List[Dict[str, Any]] = []
        child_records_by_parent: dict[str, list[Dict[str, Any]]] = defaultdict(list)

        for record in records:
            parent_id = record.get("__parentId")
            if parent_id:
                child_records_by_parent[parent_id].append(record)
            elif self._looks_like_product(record):
                product_records.append(record)

        products: List[Product] = []
        for product_record in product_records:
            product_id = str(product_record["id"])
            children = child_records_by_parent.get(product_id, [])
            record_with_children = dict(product_record)
            record_with_children["images"] = [child for child in children if self._looks_like_image(child)]
            record_with_children["variants"] = [child for child in children if self._looks_like_variant(child)]
            products.append(self.normalize_product(record_with_children))
        return products

    def _looks_like_product(self, record: Dict[str, Any]) -> bool:
        typename = record.get("__typename")
        if typename:
            return typename == "Product"
        record_id = str(record.get("id", ""))
        return record_id.startswith("gid://shopify/Product/") and (
            "title" in record or "descriptionHtml" in record
        )

    def _looks_like_image(self, record: Dict[str, Any]) -> bool:
        typename = record.get("__typename")
        if typename:
            return typename in {"Image", "MediaImage"}
        return bool(record.get("url") or record.get("src"))

    def _looks_like_variant(self, record: Dict[str, Any]) -> bool:
        typename = record.get("__typename")
        if typename:
            return typename == "ProductVariant"
        record_id = str(record.get("id", ""))
        return record_id.startswith("gid://shopify/ProductVariant/")

    def _images(self, record: Dict[str, Any]) -> List[ProductImage]:
        image_records: List[Dict[str, Any]] = []
        featured = record.get("featuredImage")
        if isinstance(featured, dict):
            image_records.append(featured)

        images = record.get("images") or []
        if isinstance(images, dict):
            image_records.extend(edge.get("node", {}) for edge in images.get("edges", []))
        elif isinstance(images, list):
            image_records.extend(images)

        seen_urls: set[str] = set()
        normalized: List[ProductImage] = []
        for image in image_records:
            url = image.get("url") or image.get("src")
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)
            normalized.append(
                ProductImage(
                    url=url,
                    alt_text=image.get("altText") or image.get("alt_text"),
                    width=image.get("width"),
                    height=image.get("height"),
                )
            )
        return normalized

    def _variants(self, record: Dict[str, Any]) -> List[ProductVariant]:
        variants = record.get("variants") or []
        if isinstance(variants, dict):
            variant_records = [edge.get("node", {}) for edge in variants.get("edges", [])]
        else:
            variant_records = variants

        normalized: List[ProductVariant] = []
        for variant in variant_records:
            variant_id = variant.get("id")
            if not variant_id:
                continue
            normalized.append(
                ProductVariant(
                    id=str(variant_id),
                    sku=variant.get("sku"),
                    barcode=variant.get("barcode"),
                    gtin=variant.get("barcode"),
                    price=self._float_or_none(variant.get("price")),
                    inventory_quantity=self._int_or_none(
                        variant.get("inventoryQuantity")
                        if variant.get("inventoryQuantity") is not None
                        else variant.get("inventory_quantity")
                    ),
                    option_values=self._option_values(variant),
                )
            )
        return normalized

    def _float_or_none(self, value: Any) -> Optional[float]:
        if value is None or value == "":
            return None
        return float(value)

    def _int_or_none(self, value: Any) -> Optional[int]:
        if value is None or value == "":
            return None
        return int(value)

    def _option_values(self, variant: Dict[str, Any]) -> List[str]:
        selected_options = variant.get("selectedOptions") or []
        return [str(option.get("value")) for option in selected_options if option.get("value")]
