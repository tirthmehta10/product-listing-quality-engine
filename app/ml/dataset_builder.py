from typing import List

import pandas as pd

from app.models.product import Product
from app.models.score import ProductScore
from app.utils.text import clean_text, word_count


def build_training_dataset(
    products: List[Product],
    scores: List[ProductScore],
) -> pd.DataFrame:
    rows = [_extract_row(p, s) for p, s in zip(products, scores)]
    return pd.DataFrame(rows)


def _extract_row(product: Product, score: ProductScore) -> dict:
    critical = sum(1 for i in score.issues if i.severity == "critical")
    major = sum(1 for i in score.issues if i.severity == "major")
    minor = sum(1 for i in score.issues if i.severity == "minor")

    prices = [v.price for v in product.variants if v.price is not None]
    avg_price = sum(prices) / len(prices) if prices else 0.0

    inventories = [v.inventory_quantity for v in product.variants if v.inventory_quantity is not None]
    total_inventory = sum(inventories) if inventories else 0

    return {
        "product_id": product.id,
        "score_total": score.score,
        "issue_count": len(score.issues),
        "critical_issue_count": critical,
        "major_issue_count": major,
        "minor_issue_count": minor,
        "title_length": len(clean_text(product.title)),
        "description_word_count": word_count(product.description),
        "image_count": len(product.images),
        "has_vendor": int(bool(clean_text(product.vendor))),
        "has_seo_title": int(bool(clean_text(product.seo_title))),
        "has_seo_description": int(bool(clean_text(product.seo_description))),
        "has_category": int(bool(clean_text(product.category))),
        "has_structured_data": int(bool(product.structured_data)),
        "variant_count": len(product.variants),
        "has_price": int(bool(prices)),
        "has_inventory": int(bool(inventories)),
        "avg_price": avg_price,
        "total_inventory": total_inventory,
        "tag_count": len(product.tags),
        "status_active": int(product.status == "active") if product.status else 0,
    }
