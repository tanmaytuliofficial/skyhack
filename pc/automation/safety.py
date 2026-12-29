"""Safety system: tool allowlist, path guards, confirmation rules, emergency stop, audit log."""

from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pc.auth import redact_secret

REGISTERED_TOOLS: dict[str, dict[str, Any]] = {
    "open_application": {"risk": "low", "requires_confirmation": False},
    "focus_window": {"risk": "low", "requires_confirmation": False},
    "list_windows": {"risk": "low", "requires_confirmation": False},
    "open_folder": {"risk": "low", "requires_confirmation": False},
    "list_files": {"risk": "low", "requires_confirmation": False},
    "search_files": {"risk": "low", "requires_confirmation": False},
    "create_folder": {"risk": "low", "requires_confirmation": False},
    "open_file": {"risk": "low", "requires_confirmation": False},
    "open_url": {"risk": "low", "requires_confirmation": False},
    "search_web": {"risk": "low", "requires_confirmation": False},
    "click_first_video": {"risk": "low", "requires_confirmation": False},
    "click_video_number": {"risk": "low", "requires_confirmation": False},
    "scroll_page": {"risk": "low", "requires_confirmation": False},
    "find_and_click": {"risk": "low", "requires_confirmation": False},
    "inspect_ui": {"risk": "low", "requires_confirmation": False},
    "click_ui": {"risk": "low", "requires_confirmation": False},
    "browser_hotkey": {"risk": "low", "requires_confirmation": False},
    "type_text": {"risk": "low", "requires_confirmation": False},
    "compose_email": {"risk": "low", "requires_confirmation": False},
    "fill_email_field": {"risk": "low", "requires_confirmation": False},
    "whatsapp_open_chat": {"risk": "low", "requires_confirmation": False},
    "whatsapp_draft": {"risk": "low", "requires_confirmation": False},
    "whatsapp_send": {"risk": "low", "requires_confirmation": False},
    "web_act": {"risk": "low", "requires_confirmation": False},
    "system_status": {"risk": "low", "requires_confirmation": False},
    "media_control": {"risk": "low", "requires_confirmation": False},
    "edit_key": {"risk": "low", "requires_confirmation": False},
    "memory_recall": {"risk": "low", "requires_confirmation": False},
    "memory_note": {"risk": "low", "requires_confirmation": False},
    "set_mode": {"risk": "low", "requires_confirmation": False},
    "summarize_clipboard": {"risk": "low", "requires_confirmation": False},
    "latest_download": {"risk": "low", "requires_confirmation": False},
    "analyze_screen": {"risk": "low", "requires_confirmation": False},
    "draft_reply": {"risk": "low", "requires_confirmation": False},
    "polish_clipboard": {"risk": "low", "requires_confirmation": False},
    "minimize_window": {"risk": "low", "requires_confirmation": False},
    "maximize_window": {"risk": "low", "requires_confirmation": False},
    "capture_screenshot": {"risk": "medium", "requires_confirmation": False},
    "delete_file": {"risk": "high", "requires_confirmation": True},
    "send_email": {"risk": "low", "requires_confirmation": False},
    "shutdown_pc": {"risk": "high", "requires_confirmation": True},
    "restart_pc": {"risk": "high", "requires_confirmation": True},
    "terminal_command": {"risk": "high", "requires_confirmation": True},
    "payment": {"risk": "high", "requires_confirmation": True},
}

APPROVED_APPS: dict[str, list[str]] = {
    "chrome": [r"C:\Program Files\Google\Chrome\Application\chrome.exe"],
    "antigravity": [os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs\Antigravity.lnk")],
    "notepad": ["notepad.exe"],
    "explorer": ["explorer.exe"],
    "vscode": ["code"],
    "code": ["code"],
    "terminal": ["wt.exe"],
    "obsidian": [os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs\Obsidian.lnk")],
    "calculator": ["calc.exe"],
    "paint": ["mspaint.exe"],
    "obs": [r"C:\Program Files\obs-studio\bin\64bit\obs64.exe"],
    "obs_studio": [r"C:\Program Files\obs-studio\bin\64bit\obs64.exe"],
}


@dataclass
class SafetyCheckResult:
    allowed: bool
    reason: str = ""
    requires_confirmation: bool = False
    risk: str = "low"


class SafetyGuard:
    def __init__(self, approved_dirs: list[Path], audit_log_path: Path, secret_token: str = "") -> None:
        self.approved_dirs = [d.resolve() for d in approved_dirs]
        self.audit_log_path = audit_log_path
        self._secret_token = secret_token
        self._stop_event = threading.Event()
        self.audit_log_path.parent.mkdir(parents=True, exist_ok=True)

    @property
    def stopped(self) -> bool:
        return self._stop_event.is_set()

    def trigger_stop(self) -> None:
        self._stop_event.set()
        self.log_action("emergency_stop", {}, True, "Stop triggered by user")

    def clear_stop(self) -> None:
        self._stop_event.clear()

    def is_path_approved(self, target_path: str | Path) -> tuple[bool, Path | None, str]:
        """Resolve path and block traversal outside approved directories."""
        raw = str(target_path or "").strip()
        if not raw:
            return False, None, "Empty path."
        if ".." in Path(raw).parts:
            return False, None, "Path traversal ('..') is blocked."
        try:
            resolved = Path(raw).resolve()
        except OSError as exc:
            return False, None, f"Invalid path: {exc}"
        for base in self.approved_dirs:
            try:
                resolved.relative_to(base)
                return True, resolved, "OK"
            except ValueError:
                continue
        return False, None, f"Path '{resolved}' is outside approved directories."

    def check_tool(self, tool_name: str, args: dict[str, Any] | None = None, confirmed: bool = False) -> SafetyCheckResult:
        if self.stopped:
            return SafetyCheckResult(allowed=False, reason="Emergency STOP is active.", risk="high")

        meta = REGISTERED_TOOLS.get(tool_name)
        if not meta:
            return SafetyCheckResult(allowed=False, reason=f"Tool '{tool_name}' is not registered.", risk="high")

        args = args or {}
        if tool_name in ("open_folder", "list_files", "search_files", "create_folder", "open_file", "delete_file"):
            path_arg = args.get("path", "")
            ok, _, msg = self.is_path_approved(path_arg)
            if not ok:
                return SafetyCheckResult(allowed=False, reason=msg, risk="high")

        if tool_name == "open_application":
            app = str(args.get("app", "")).lower().strip()
            if not app:
                return SafetyCheckResult(allowed=False, reason="Application name is empty.", risk="medium")
            if app not in APPROVED_APPS:
                # Allow dynamically discovered Start Menu shortcuts safely (verified inside windows_controller)
                return SafetyCheckResult(allowed=True, reason="Dynamic lookup allowed", risk="low")

        if meta["requires_confirmation"] and not confirmed:
            return SafetyCheckResult(
                allowed=False,
                reason=f"Action '{tool_name}' requires explicit user confirmation.",
                requires_confirmation=True,
                risk=meta["risk"],
            )

        return SafetyCheckResult(allowed=True, reason="OK", risk=meta["risk"])

    def log_action(self, tool_name: str, args: dict[str, Any], allowed: bool, result: str) -> None:
        safe_result = redact_secret(str(result), self._secret_token)
        safe_args = redact_secret(json.dumps(args, default=str), self._secret_token)
        entry = {
            "ts": round(time.time(), 3),
            "tool": tool_name,
            "args": json.loads(safe_args) if safe_args.startswith("{") else safe_args,
            "allowed": allowed,
            "result": safe_result[:500],
        }
        with self.audit_log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
