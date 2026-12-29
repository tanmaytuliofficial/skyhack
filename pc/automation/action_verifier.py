"""Action verification helpers (NOCA-pattern Observe -> Act -> Verify Assessor).

Confirms real OS/screen state changes after execution using window presence checks,
file checks, foreground title diffs, and fast in-memory frame luminance diffs.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from PIL import Image, ImageGrab

from pc.automation.windows_controller import WindowsController


def compare_luma_bytes(before: bytes, after: bytes) -> float:
    """Return normalized mean pixel delta (0.0 = identical, 1.0 = total inversion)."""
    if not before or not after or len(before) != len(after):
        return 1.0
    total = 0
    for a, b in zip(before, after):
        total += abs(a - b)
    return round(total / (255.0 * len(before)), 4)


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

    def capture_fingerprint(self) -> dict[str, Any]:
        """Fast in-memory state fingerprint: foreground window title + 32x18 grayscale pixels."""
        title = ""
        try:
            title = self.win.get_foreground_title()
        except Exception:
            pass
        luma = b""
        try:
            img = ImageGrab.grab().convert("L").resize((32, 18), Image.Resampling.BILINEAR)
            luma = img.tobytes()
        except Exception:
            pass
        return {"title": title, "luma": luma, "ts": time.time()}

    def compare_fingerprints(self, before: dict[str, Any], after: dict[str, Any], min_diff: float = 0.012) -> dict[str, Any]:
        t_before = str(before.get("title", ""))
        t_after = str(after.get("title", ""))
        title_changed = t_before != t_after
        diff = compare_luma_bytes(before.get("luma", b""), after.get("luma", b""))
        return {
            "changed": bool(title_changed or diff >= min_diff),
            "title_changed": title_changed,
            "diff_ratio": diff,
            "after_title": t_after,
        }

    def wait_for_change(
        self,
        before: dict[str, Any],
        timeout_sec: float = 1.5,
        min_diff: float = 0.012,
    ) -> dict[str, Any]:
        """Poll screen state after an action to verify whether anything actually changed."""
        deadline = time.time() + timeout_sec
        last: dict[str, Any] = {"changed": False, "title_changed": False, "diff_ratio": 0.0, "after_title": before.get("title", "")}
        while time.time() < deadline:
            time.sleep(0.25)
            after = self.capture_fingerprint()
            last = self.compare_fingerprints(before, after, min_diff=min_diff)
            if last["changed"]:
                return last
        return last
