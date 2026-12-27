"""User-defined preferences stored locally in SQLite (no passwords stored)."""

from __future__ import annotations

import sqlite3
import time

BLOCKED_KEYS = {"password", "token", "secret", "api_key", "credential"}


class PreferencesStore:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def set(self, key: str, value: str) -> None:
        k = key.strip().lower()
        if any(b in k for b in BLOCKED_KEYS):
            raise ValueError(f"Refusing to store sensitive key '{key}' in SQLite.")
        self.conn.execute(
            "INSERT INTO preferences (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            (k, value, time.time()),
        )
        self.conn.commit()

    def get(self, key: str, default: str = "") -> str:
        row = self.conn.execute("SELECT value FROM preferences WHERE key = ?", (key.strip().lower(),)).fetchone()
        return str(row["value"]) if row else default

    def all(self) -> dict[str, str]:
        rows = self.conn.execute("SELECT key, value FROM preferences").fetchall()
        return {str(r["key"]): str(r["value"]) for r in rows}

    def delete(self, key: str) -> bool:
        cur = self.conn.execute("DELETE FROM preferences WHERE key = ?", (key.strip().lower(),))
        self.conn.commit()
        return cur.rowcount > 0
