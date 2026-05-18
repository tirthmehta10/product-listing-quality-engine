"""Background crawl job tracking.

Crawls used to be tied to the SSE response generator — when the browser tab
got backgrounded or the user navigated away, the request was cancelled and
the crawl died mid-stream. This moves crawl execution into a detached
asyncio task and persists progress to SQLite, so the browser can disconnect,
close, or background the tab without killing the work.
"""

import json
import uuid
from pathlib import Path

from app.db import DEFAULT_DB_PATH, get_conn, init_db


class CrawlJobLog:
    def __init__(self, db_path: Path = DEFAULT_DB_PATH) -> None:
        self.db_path = db_path
        init_db(db_path)

    def create(self, store_url: str, total_products: int) -> str:
        job_id = uuid.uuid4().hex
        with get_conn(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO crawl_jobs (job_id, store_url, status, total_products)
                VALUES (?, ?, 'running', ?)
                """,
                (job_id, store_url, total_products),
            )
        return job_id

    def set_total(self, job_id: str, total: int) -> None:
        with get_conn(self.db_path) as conn:
            conn.execute(
                "UPDATE crawl_jobs SET total_products = ?, updated_at = datetime('now') WHERE job_id = ?",
                (total, job_id),
            )

    def add_product(self, job_id: str, product_id: str) -> None:
        with get_conn(self.db_path) as conn:
            row = conn.execute(
                "SELECT product_ids_json, processed_count FROM crawl_jobs WHERE job_id = ?",
                (job_id,),
            ).fetchone()
            if row is None:
                return
            ids = json.loads(row["product_ids_json"])
            if product_id not in ids:
                ids.append(product_id)
            conn.execute(
                """
                UPDATE crawl_jobs
                SET product_ids_json = ?, processed_count = ?, updated_at = datetime('now')
                WHERE job_id = ?
                """,
                (json.dumps(ids), len(ids), job_id),
            )

    def increment_skipped(self, job_id: str) -> None:
        with get_conn(self.db_path) as conn:
            conn.execute(
                """
                UPDATE crawl_jobs
                SET skipped_count = skipped_count + 1, updated_at = datetime('now')
                WHERE job_id = ?
                """,
                (job_id,),
            )

    def complete(self, job_id: str, error: str | None = None) -> None:
        status = "error" if error else "done"
        with get_conn(self.db_path) as conn:
            conn.execute(
                """
                UPDATE crawl_jobs
                SET status = ?, error_message = ?, completed_at = datetime('now'), updated_at = datetime('now')
                WHERE job_id = ?
                """,
                (status, error, job_id),
            )

    def get(self, job_id: str) -> dict | None:
        with get_conn(self.db_path) as conn:
            row = conn.execute(
                """
                SELECT job_id, store_url, status, total_products, processed_count,
                       skipped_count, product_ids_json, error_message,
                       started_at, updated_at, completed_at
                FROM crawl_jobs
                WHERE job_id = ?
                """,
                (job_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "job_id": row["job_id"],
            "store_url": row["store_url"],
            "status": row["status"],
            "total_products": row["total_products"],
            "processed_count": row["processed_count"],
            "skipped_count": row["skipped_count"],
            "product_ids": json.loads(row["product_ids_json"]),
            "error_message": row["error_message"],
            "started_at": row["started_at"],
            "updated_at": row["updated_at"],
            "completed_at": row["completed_at"],
        }


_default_log: CrawlJobLog | None = None


def get_crawl_job_log() -> CrawlJobLog:
    global _default_log
    if _default_log is None:
        _default_log = CrawlJobLog()
    return _default_log
