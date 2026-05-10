"""SQLite-backed product cache. Replaces the in-memory _demo_cache dict.

Survives server restart, dedups across sessions, and tracks where each
cached product came from (demo / url-crawl / shopify).
"""

from pathlib import Path
from typing import Iterator

from app.db import DEFAULT_DB_PATH, get_conn, init_db
from app.models.product import Product
from app.models.score import ProductScore


class ProductCache:
    def __init__(self, db_path: Path = DEFAULT_DB_PATH) -> None:
        self.db_path = db_path
        init_db(db_path)

    def has_any(self, source: str | None = None) -> bool:
        with get_conn(self.db_path) as conn:
            if source:
                row = conn.execute(
                    "SELECT 1 FROM product_cache WHERE source = ? LIMIT 1", (source,)
                ).fetchone()
            else:
                row = conn.execute("SELECT 1 FROM product_cache LIMIT 1").fetchone()
            return row is not None

    def get(self, product_id: str) -> tuple[Product, ProductScore] | None:
        with get_conn(self.db_path) as conn:
            row = conn.execute(
                "SELECT product_json, score_json FROM product_cache WHERE product_id = ?",
                (product_id,),
            ).fetchone()
        if row is None:
            return None
        return (
            Product.model_validate_json(row["product_json"]),
            ProductScore.model_validate_json(row["score_json"]),
        )

    def put(self, product: Product, score: ProductScore, source: str = "demo") -> None:
        with get_conn(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO product_cache (product_id, product_json, score_json, source)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(product_id) DO UPDATE SET
                    product_json = excluded.product_json,
                    score_json = excluded.score_json,
                    source = excluded.source,
                    updated_at = datetime('now')
                """,
                (product.id, product.model_dump_json(), score.model_dump_json(), source),
            )

    def items(self) -> Iterator[tuple[str, tuple[Product, ProductScore]]]:
        with get_conn(self.db_path) as conn:
            rows = conn.execute(
                "SELECT product_id, product_json, score_json FROM product_cache"
            ).fetchall()
        for row in rows:
            yield row["product_id"], (
                Product.model_validate_json(row["product_json"]),
                ProductScore.model_validate_json(row["score_json"]),
            )

    def all(self) -> dict[str, tuple[Product, ProductScore]]:
        return dict(self.items())

    def __contains__(self, product_id: str) -> bool:
        return self.get(product_id) is not None

    def stats(self) -> dict:
        with get_conn(self.db_path) as conn:
            total = conn.execute("SELECT COUNT(*) AS n FROM product_cache").fetchone()["n"]
            by_source = conn.execute(
                "SELECT source, COUNT(*) AS n FROM product_cache GROUP BY source"
            ).fetchall()
        return {
            "total": total,
            "by_source": {r["source"]: r["n"] for r in by_source},
        }


_default_cache: ProductCache | None = None


def get_product_cache() -> ProductCache:
    global _default_cache
    if _default_cache is None:
        _default_cache = ProductCache()
    return _default_cache
