"""
Bootstrap the priority model with synthetic data.

Run:  python -m app.ml.train_model
"""

from __future__ import annotations

import pickle
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingRegressor
from sklearn.metrics import mean_squared_error
from sklearn.model_selection import train_test_split

from app.ml.feature_engineering import FEATURE_COLUMNS

MODELS_DIR = Path("models")
MODEL_PATH = MODELS_DIR / "priority_model.pkl"


def _compute_priority_label(row: dict) -> float:
    raw = (
        (100 - row["score_total"]) * 0.4
        + row["issue_count"] * 0.2
        + row["critical_issue_count"] * 0.3
        + (0.1 if row["avg_price"] > 100 else 0.0)
    )
    return raw


def generate_synthetic_data(n: int = 2000, seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    for _ in range(n):
        score = int(rng.integers(0, 101))
        issues = int(rng.integers(0, 15))
        critical = int(rng.integers(0, min(issues + 1, 5)))
        major = int(rng.integers(0, max(issues - critical + 1, 1)))
        minor = max(0, issues - critical - major)
        row = {
            "score_total": score,
            "issue_count": issues,
            "critical_issue_count": critical,
            "major_issue_count": major,
            "minor_issue_count": minor,
            "title_length": int(rng.integers(5, 120)),
            "description_word_count": int(rng.integers(0, 500)),
            "image_count": int(rng.integers(0, 10)),
            "has_vendor": int(rng.random() > 0.3),
            "has_seo_title": int(rng.random() > 0.4),
            "has_seo_description": int(rng.random() > 0.4),
            "has_category": int(rng.random() > 0.3),
            "has_structured_data": int(rng.random() > 0.5),
            "variant_count": int(rng.integers(0, 8)),
            "has_price": int(rng.random() > 0.15),
            "has_inventory": int(rng.random() > 0.2),
            "avg_price": float(rng.uniform(0, 500)),
            "total_inventory": int(rng.integers(0, 1000)),
            "tag_count": int(rng.integers(0, 20)),
            "status_active": int(rng.random() > 0.2),
        }
        row["priority_label"] = _compute_priority_label(row)
        rows.append(row)

    df = pd.DataFrame(rows)
    lo, hi = df["priority_label"].min(), df["priority_label"].max()
    df["priority_label"] = (df["priority_label"] - lo) / (hi - lo)
    return df


def train_and_save() -> GradientBoostingRegressor:
    df = generate_synthetic_data()
    X = df[FEATURE_COLUMNS].values
    y = df["priority_label"].values

    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)

    model = GradientBoostingRegressor(
        n_estimators=200,
        max_depth=4,
        learning_rate=0.05,
        subsample=0.8,
        random_state=42,
    )
    model.fit(X_train, y_train)

    preds = model.predict(X_test)
    rmse = float(np.sqrt(mean_squared_error(y_test, preds)))
    print(f"Test RMSE: {rmse:.4f}")

    importances = sorted(
        zip(FEATURE_COLUMNS, model.feature_importances_),
        key=lambda x: x[1],
        reverse=True,
    )
    print("\nTop feature importances:")
    for feat, imp in importances[:10]:
        bar = "#" * int(imp * 100)
        print(f"  {feat:<30} {imp:.4f}  {bar}")

    MODELS_DIR.mkdir(exist_ok=True)
    with open(MODEL_PATH, "wb") as fh:
        pickle.dump(model, fh)
    print(f"\nModel saved -> {MODEL_PATH}")
    return model


if __name__ == "__main__":
    train_and_save()
