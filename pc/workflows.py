"""Workflow Recorder ("Watch Me Once, Do It Forever") backed by SQLite."""

from __future__ import annotations

import json
import re
import sqlite3
import time
from typing import Any

MAX_WORKFLOW_STEPS = 12
_IGNORED_INTENTS = {
    "workflow_record",
    "workflow_stop",
    "workflow_cancel",
    "workflow_run",
    "workflow_list",
    "workflow_delete",
    "spotlight",
    "empty",
    "incomplete",
    "stop_all",
}


def normalize_workflow_name(name: str) -> str:
    """Lowercase alphanumeric + single-space slug for reliable voice matching."""
    cleaned = re.sub(r"[^a-zA-Z0-9\s_-]+", "", (name or "").strip().lower())
    cleaned = re.sub(r"[\s_-]+", " ", cleaned).strip()
    return cleaned[:48]


def is_recordable_step(cmd_text: str, intent: str = "") -> bool:
    """Skip empty, meta, and stop commands while recording a workflow."""
    txt = (cmd_text or "").strip()
    if not txt or len(txt) < 2:
        return False
    if intent in _IGNORED_INTENTS:
        return False
    low = re.sub(r"[^\w\s]", "", txt.lower()).strip()
    if low in ("stop", "ruk", "ruk ja", "stop recording", "save workflow", "cancel recording", "list workflows", "my workflows"):
        return False
    if re.match(r"^(?:record|start|learn|save|run|replay|execute|delete|remove|cancel|discard)\s+workflow\b", low):
        return False
    return True


class WorkflowRecorder:
    """Records voice/HUD commands into reusable named workflows stored in SQLite."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.recording_name: str = ""
        self.recording_steps: list[dict[str, str]] = []

    @property
    def is_recording(self) -> bool:
        return bool(self.recording_name)

    def start_recording(self, raw_name: str) -> tuple[bool, str]:
        name = normalize_workflow_name(raw_name)
        if not name or len(name) < 2:
            return False, "Say a workflow name, e.g. 'record workflow morning setup'."
        self.recording_name = name
        self.recording_steps = []
        return True, f"Recording workflow '{name}'. Perform steps, then say 'save workflow'."

    def record_step(self, cmd_text: str, intent: str = "", target: str = "") -> tuple[bool, int]:
        if not self.is_recording:
            return False, 0
        if not is_recordable_step(cmd_text, intent=intent):
            return False, len(self.recording_steps)
        if len(self.recording_steps) >= MAX_WORKFLOW_STEPS:
            return False, len(self.recording_steps)
        self.recording_steps.append(
            {
                "cmd": cmd_text.strip()[:220],
                "intent": (intent or "").strip()[:48],
                "target": (target or "").strip()[:120],
            }
        )
        return True, len(self.recording_steps)

    def cancel_recording(self) -> tuple[bool, str]:
        if not self.is_recording:
            return False, "No workflow recording is active."
        old = self.recording_name
        self.recording_name = ""
        self.recording_steps = []
        return True, f"Discarded recording '{old}'."

    def stop_and_save(self) -> tuple[bool, str, dict[str, Any] | None]:
        if not self.is_recording:
            return False, "No workflow recording is active.", None
        name = self.recording_name
        steps = list(self.recording_steps)
        self.recording_name = ""
        self.recording_steps = []
        if not steps:
            return False, f"Workflow '{name}' had 0 steps — nothing saved.", None
        now = time.time()
        self.conn.execute(
            """
            INSERT INTO workflows (name, steps_json, created_at, updated_at, run_count)
            VALUES (?, ?, ?, ?, 0)
            ON CONFLICT(name) DO UPDATE SET
                steps_json = excluded.steps_json,
                updated_at = excluded.updated_at
            """,
            (name, json.dumps(steps), now, now),
        )
        self.conn.commit()
        wf = {"name": name, "steps": steps, "count": len(steps), "updated_at": now}
        preview = ", ".join(s["cmd"][:24] for s in steps[:3])
        extra = f" (+{len(steps) - 3} more)" if len(steps) > 3 else ""
        return True, f"Saved workflow '{name}' ({len(steps)} steps): {preview}{extra}", wf

    def get_workflow(self, raw_name: str) -> dict[str, Any] | None:
        name = normalize_workflow_name(raw_name)
        if not name:
            return None
        row = self.conn.execute(
            "SELECT name, steps_json, created_at, updated_at, run_count FROM workflows WHERE name = ?",
            (name,),
        ).fetchone()
        if row is None:
            # Soft substring fallback only if uniquely matched
            rows = self.conn.execute(
                "SELECT name, steps_json, created_at, updated_at, run_count FROM workflows WHERE name LIKE ?",
                (f"%{name}%",),
            ).fetchall()
            if len(rows) != 1:
                return None
            row = rows[0]
        try:
            steps = json.loads(row["steps_json"])
        except Exception:
            steps = []
        return {
            "name": row["name"],
            "steps": steps if isinstance(steps, list) else [],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "run_count": int(row["run_count"] or 0),
        }

    def list_workflows(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT name, steps_json, created_at, updated_at, run_count FROM workflows ORDER BY updated_at DESC"
        ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            try:
                steps = json.loads(r["steps_json"])
            except Exception:
                steps = []
            out.append(
                {
                    "name": r["name"],
                    "steps": steps if isinstance(steps, list) else [],
                    "step_count": len(steps) if isinstance(steps, list) else 0,
                    "run_count": int(r["run_count"] or 0),
                    "updated_at": r["updated_at"],
                }
            )
        return out

    def delete_workflow(self, raw_name: str) -> bool:
        name = normalize_workflow_name(raw_name)
        if not name:
            return False
        cur = self.conn.execute("DELETE FROM workflows WHERE name = ?", (name,))
        self.conn.commit()
        return cur.rowcount > 0

    def bump_run_count(self, name: str) -> None:
        self.conn.execute(
            "UPDATE workflows SET run_count = run_count + 1, updated_at = ? WHERE name = ?",
            (time.time(), name),
        )
        self.conn.commit()
