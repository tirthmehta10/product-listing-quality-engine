import pickle
from pathlib import Path
from typing import Any, Optional

MODEL_PATH = Path("models/priority_model.pkl")

_model: Optional[Any] = None


def get_model() -> Any:
    global _model
    if _model is None:
        if not MODEL_PATH.exists():
            raise FileNotFoundError(
                f"Priority model not found at {MODEL_PATH}. "
                "Train it first:  python -m app.ml.train_model"
            )
        with open(MODEL_PATH, "rb") as fh:
            _model = pickle.load(fh)
    return _model
