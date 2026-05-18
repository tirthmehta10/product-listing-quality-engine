"""Export download access control.

Exports (CSV/XLSX) live in data/exports/ and are reachable at /exports/<filename>.
Without this, anyone who knows or guesses a filename can download anyone else's
audit results. We bind each generated export to the IP that created it.
"""

from pathlib import Path

from app.db import DEFAULT_DB_PATH, get_conn, init_db


class ExportOwnerLog:
    def __init__(self, db_path: Path = DEFAULT_DB_PATH) -> None:
        self.db_path = db_path
        init_db(db_path)

    def claim(self, filename: str, owner_ip: str) -> None:
        with get_conn(self.db_path) as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO export_owners (filename, owner_ip)
                VALUES (?, ?)
                """,
                (filename, owner_ip),
            )

    def is_owner(self, filename: str, requester_ip: str) -> bool:
        with get_conn(self.db_path) as conn:
            row = conn.execute(
                "SELECT owner_ip FROM export_owners WHERE filename = ?",
                (filename,),
            ).fetchone()
        if row is None:
            # Unowned files (e.g. legacy exports) stay accessible to avoid breaking old links.
            return True
        return row["owner_ip"] == requester_ip


_default_log: ExportOwnerLog | None = None


def get_export_owner_log() -> ExportOwnerLog:
    global _default_log
    if _default_log is None:
        _default_log = ExportOwnerLog()
    return _default_log
