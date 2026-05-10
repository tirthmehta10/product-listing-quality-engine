"""SQLite-backed persistence for product cache and AI suggestion decisions."""

import sqlite3
from contextlib import contextmanager
from pathlib import Path

DEFAULT_DB_PATH = Path("data/cache.db")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS product_cache (
    product_id TEXT PRIMARY KEY,
    product_json TEXT NOT NULL,
    score_json TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'demo',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_product_cache_source ON product_cache(source);
CREATE INDEX IF NOT EXISTS idx_product_cache_updated ON product_cache(updated_at);

CREATE TABLE IF NOT EXISTS suggestion_decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id TEXT NOT NULL,
    field TEXT NOT NULL,
    suggestion_text TEXT,
    decision TEXT NOT NULL CHECK (decision IN ('accepted', 'rejected', 'edited')),
    edited_text TEXT,
    source TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_suggestion_decisions_product ON suggestion_decisions(product_id);
CREATE INDEX IF NOT EXISTS idx_suggestion_decisions_decision ON suggestion_decisions(decision);
"""


def init_db(db_path: Path = DEFAULT_DB_PATH) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.executescript(_SCHEMA)
        conn.commit()


@contextmanager
def get_conn(db_path: Path = DEFAULT_DB_PATH):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()
