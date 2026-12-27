"""FileAgent — approved-directory file listing, search, folder creation, and opening."""

from __future__ import annotations

from pathlib import Path

from pc.automation.safety import SafetyGuard
from pc.automation.windows_controller import WindowsController
from shared.schemas import IntentSchema


class FileAgent:
    name = "file_agent"

    def __init__(self, safety: SafetyGuard, win: WindowsController, default_root: Path) -> None:
        self.safety = safety
        self.win = win
        self.default_root = default_root

    async def execute(self, intent: IntentSchema) -> tuple[bool, str]:
        if intent.intent == "open_folder":
            ok, resolved, msg = self.safety.is_path_approved(intent.target or self.default_root)
            if not ok or resolved is None:
                return False, msg
            return self.win.open_folder(resolved)

        if intent.intent == "list_files":
            ok, resolved, msg = self.safety.is_path_approved(intent.target or self.default_root)
            if not ok or resolved is None or not resolved.exists():
                return False, msg if not ok else f"Directory not found: {resolved}"
            entries = sorted(p.name for p in resolved.iterdir())[:25]
            return True, f"Files in {resolved}: " + (", ".join(entries) if entries else "(empty)")

        if intent.intent == "create_folder":
            name = intent.target.strip().strip("/\\")
            if not name or ".." in Path(name).parts:
                return False, "Invalid folder name."
            target = self.default_root / "data" / name
            ok, resolved, msg = self.safety.is_path_approved(target)
            if not ok or resolved is None:
                return False, msg
            resolved.mkdir(parents=True, exist_ok=True)
            return True, f"Created folder: {resolved}"

        if intent.intent == "search_files":
            needle = intent.target.lower().strip()
            matches: list[str] = []
            for base in self.safety.approved_dirs:
                if not base.exists():
                    continue
                for p in base.rglob("*"):
                    if p.is_file() and (not needle or needle in p.name.lower()):
                        matches.append(str(p))
                        if len(matches) >= 10:
                            break
            return True, ("Found: " + "; ".join(matches)) if matches else f"No files matching '{intent.target}'."

        return False, f"FileAgent does not handle intent '{intent.intent}'."
