"""Action verification helpers — confirm real state changes after execution."""

from __future__ import annotations

import time
from pathlib import Path

from pc.automation.windows_controller import WindowsController


class ActionVerifier:
    def __init__(self, win: WindowsController) -> None:
        self.win = win

    def verify_window_present(self, title_substr: str, timeout_sec: float = 2.5) -> bool:
        deadline = time.time() + timeout_sec
        needle = title_substr.lower()
        while time.time() < deadline:
            for w in self.win.list_windows():
                if needle in w["title"].lower():
                    return True
            time.sleep(0.25)
        return False

    def verify_path_exists(self, path: Path) -> bool:
        return path.exists()
