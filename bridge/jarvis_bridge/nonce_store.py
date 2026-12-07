"""SQLite-backed persisted nonce replay protection store (S-26)."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path


class SqliteNonceStore:
    """Persists seen envelope nonces across bridge restarts to block replay attacks."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS seen_nonces ("
            "nonce TEXT PRIMARY KEY, "
            "expires_at INTEGER NOT NULL)"
        )
        self._conn.commit()

    def check_and_record(self, nonce: str, *, ttl_seconds: int = 3600) -> bool:
        """Return True and persist if nonce is fresh; False if empty or already seen."""
        cleaned = nonce.strip()
        if not cleaned or len(cleaned) < 8 or len(cleaned) > 128:
            return False
        now = int(time.time())
        expires_at = now + ttl_seconds
        with self._conn:
            self._conn.execute("DELETE FROM seen_nonces WHERE expires_at < ?", (now - 86400,))
            cur = self._conn.execute(
                "INSERT OR IGNORE INTO seen_nonces (nonce, expires_at) VALUES (?, ?)",
                (cleaned, expires_at),
            )
            return cur.rowcount == 1

    def close(self) -> None:
        self._conn.close()
