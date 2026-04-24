from app.ml.feature_engineering import extract_features
from app.ml.model_loader import get_model
from app.models.product import Product
from app.models.score import ProductScore


def predict_priority(product: Product, score: ProductScore) -> float:
    """Return priority_score in [0, 1]. Higher → fix first."""
    try:
        model = get_model()
        features = extract_features(product, score).reshape(1, -1)
        raw = float(model.predict(features)[0])
        return round(max(0.0, min(1.0, raw)), 4)
    except FileNotFoundError:
        return _heuristic_priority(score)


def impact_level(priority_score: float) -> str:
    if priority_score >= 0.7:
        return "High"
    if priority_score >= 0.4:
        return "Medium"
    return "Low"


def _heuristic_priority(score: ProductScore) -> float:
    critical = sum(1 for i in score.issues if i.severity == "critical")
    raw = (100 - score.score) * 0.4 + len(score.issues) * 0.2 + critical * 0.3
    # theoretical max ≈ 40 + 14*0.2 + 5*0.3 = 43.3
    return round(min(1.0, raw / 44.0), 4)
