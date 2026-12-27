"""Conversation history, action recall, and project notes stored in SQLite."""

from __future__ import annotations

import sqlite3
import time
from typing import Any


class ConversationStore:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def add_message(self, role: str, content: str, source: str = "local") -> int:
        cur = self.conn.execute(
            "INSERT INTO conversations (ts, role, content, source) VALUES (?, ?, ?, ?)",
            (time.time(), role, content, source),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def recent_messages(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT id, ts, role, content, source FROM conversations ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def add_action(self, intent: str, target: str, result: str, status: str = "ok") -> int:
        cur = self.conn.execute(
            "INSERT INTO actions (ts, intent, target, result, status) VALUES (?, ?, ?, ?, ?)",
            (time.time(), intent, target, result, status),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def recent_actions(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT id, ts, intent, target, result, status FROM actions ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    def add_note(self, project: str, note: str) -> int:
        cur = self.conn.execute(
            "INSERT INTO project_notes (ts, project, note) VALUES (?, ?, ?)",
            (time.time(), project, note),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def search_notes(self, query: str = "", limit: int = 10) -> list[dict[str, Any]]:
        if query.strip():
            like = f"%{query.strip()}%"
            rows = self.conn.execute(
                "SELECT id, ts, project, note FROM project_notes WHERE project LIKE ? OR note LIKE ? ORDER BY id DESC LIMIT ?",
                (like, like, limit),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT id, ts, project, note FROM project_notes ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def delete_note(self, note_id: int) -> bool:
        cur = self.conn.execute("DELETE FROM project_notes WHERE id = ?", (note_id,))
        self.conn.commit()
        return cur.rowcount > 0

    def clear_history(self) -> None:
        self.conn.execute("DELETE FROM conversations")
        self.conn.execute("DELETE FROM actions")
        self.conn.commit()
