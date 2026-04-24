import numpy as np

from app.ml.dataset_builder import _extract_row
from app.models.product import Product
from app.models.score import ProductScore

FEATURE_COLUMNS = [
    "score_total",
    "issue_count",
    "critical_issue_count",
    "major_issue_count",
    "minor_issue_count",
    "title_length",
    "description_word_count",
    "image_count",
    "has_vendor",
    "has_seo_title",
    "has_seo_description",
    "has_category",
    "has_structured_data",
    "variant_count",
    "has_price",
    "has_inventory",
    "avg_price",
    "total_inventory",
    "tag_count",
    "status_active",
]


def extract_features(product: Product, score: ProductScore) -> np.ndarray:
    row = _extract_row(product, score)
    return np.array([row[col] for col in FEATURE_COLUMNS], dtype=float)
