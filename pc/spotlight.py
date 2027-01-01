"""Click-through monochrome 'Show Me Where' screen spotlight overlay for Windows."""

from __future__ import annotations

import ctypes
import math
import queue
import threading
import time
from typing import Any

_TRANS_KEY = "#010203"


def compute_spotlight_geometry(
    x: int,
    y: int,
    w: int,
    h: int,
    screen_w: int = 1920,
    screen_h: int = 1080,
    pad: int = 12,
    tag_h: int = 26,
) -> dict[str, int]:
    """Pure geometry calculator clamping a spotlight box + floating label neatly on-screen."""
    sw = max(320, int(screen_w))
    sh = max(240, int(screen_h))
    bw = max(44, min(sw - 16, int(w) + pad * 2))
    bh = max(32, min(sh - tag_h - 16, int(h) + pad * 2))

    left = max(4, min(sw - bw - 4, int(x) - pad))
    top_box = max(tag_h + 4, min(sh - bh - 4, int(y) - pad))
    win_top = top_box - tag_h
    win_h = bh + tag_h
    return {
        "win_x": left,
        "win_y": win_top,
        "win_w": bw,
        "win_h": win_h,
        "box_x1": 6,
        "box_y1": tag_h + 2,
        "box_x2": bw - 6,
        "box_y2": win_h - 6,
    }


def compute_point_spotlight(cx: int, cy: int, box_w: int = 112, box_h: int = 48) -> tuple[int, int, int, int]:
    """Convert a Vision point coordinate (cx, cy) into a rectangle (x, y, w, h)."""
    return (int(cx) - box_w // 2, int(cy) - box_h // 2, box_w, box_h)


class ScreenSpotlightOverlay:
    """Always-on-top, click-through, non-focus-stealing white corner-bracket highlight overlay."""

    def __init__(self) -> None:
        self._q: queue.Queue[dict[str, Any]] = queue.Queue()
        self._running = False
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run_tk, name="buddy-spotlight", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        self._q.put({"cmd": "quit"})

    def hide(self) -> None:
        if self._running:
            self._q.put({"cmd": "hide"})

    def show_box(
        self,
        x: int,
        y: int,
        w: int,
        h: int,
        label: str = "TARGET",
        duration_ms: int = 6500,
    ) -> None:
        if not self._running:
            return
        self._q.put(
            {
                "cmd": "show",
                "x": int(x),
                "y": int(y),
                "w": int(w),
                "h": int(h),
                "label": (label or "TARGET").strip()[:36],
                "dur_ms": max(1200, int(duration_ms)),
            }
        )

    def show_point(self, cx: int, cy: int, label: str = "TARGET", duration_ms: int = 6500) -> None:
        bx, by, bw, bh = compute_point_spotlight(cx, cy)
        self.show_box(bx, by, bw, bh, label=label, duration_ms=duration_ms)

    def _run_tk(self) -> None:
        try:
            ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:
            pass
        try:
            import tkinter as tk
        except Exception:
            self._running = False
            return

        try:
            root = tk.Tk()
        except Exception:
            self._running = False
            return

        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.configure(bg=_TRANS_KEY)
        try:
            root.wm_attributes("-transparentcolor", _TRANS_KEY)
        except Exception:
            pass

        canvas = tk.Canvas(root, width=120, height=80, bg=_TRANS_KEY, highlightthickness=0, bd=0)
        canvas.pack()

        root.update_idletasks()
        try:
            hwnd = ctypes.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()
            GWL_EXSTYLE = -20
            WS_EX_LAYERED = 0x00080000
            WS_EX_TRANSPARENT = 0x00000020
            WS_EX_NOACTIVATE = 0x08000000
            WS_EX_TOOLWINDOW = 0x00000080
            style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            ctypes.windll.user32.SetWindowLongW(
                hwnd,
                GWL_EXSTYLE,
                style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW,
            )
        except Exception:
            pass

        root.withdraw()
        visible = False
        hide_at = 0.0
        show_ts = 0.0
        geo: dict[str, int] | None = None
        label = "TARGET"

        def _draw() -> None:
            if not geo:
                return
            now = time.monotonic()
            age = max(0.0, now - show_ts)
            pulse = 1.0 + 0.5 * math.sin(age * 7.0)
            # Crisp zoom-in lock-on settle during first 0.25s
            inset = max(0, int((1.0 - min(1.0, age / 0.22)) * 8))

            x1 = geo["box_x1"] - inset
            y1 = geo["box_y1"] - inset
            x2 = geo["box_x2"] + inset
            y2 = geo["box_y2"] + inset
            cl = max(12, min(26, min(x2 - x1, y2 - y1) // 3))
            width = 3 if pulse > 1.2 else 2

            canvas.delete("all")
            # Outer soft shadow line for visibility on both bright & dark apps
            for ox, oy, col, lw in ((1, 1, "#0b0b0e", width + 2), (0, 0, "#ffffff", width)):
                # Top-left bracket
                canvas.create_line(x1 + ox, y1 + cl + oy, x1 + ox, y1 + oy, x1 + cl + ox, y1 + oy, fill=col, width=lw)
                # Top-right bracket
                canvas.create_line(x2 - cl + ox, y1 + oy, x2 + ox, y1 + oy, x2 + ox, y1 + cl + oy, fill=col, width=lw)
                # Bottom-left bracket
                canvas.create_line(x1 + ox, y2 - cl + oy, x1 + ox, y2 + oy, x1 + cl + ox, y2 + oy, fill=col, width=lw)
                # Bottom-right bracket
                canvas.create_line(x2 - cl + ox, y2 + oy, x2 + ox, y2 + oy, x2 + ox, y2 - cl + oy, fill=col, width=lw)

            # Floating monochrome label pill above the box
            tag_text = label.upper()
            tw = max(72, min(geo["win_w"], len(tag_text) * 7 + 20))
            canvas.create_rectangle(x1, 2, x1 + tw, 22, fill="#060608", outline="#fafafa", width=1)
            canvas.create_text(
                x1 + 10,
                12,
                anchor="w",
                text=tag_text,
                fill="#ffffff",
                font=("Segoe UI Semibold", 8),
            )

        def _tick() -> None:
            nonlocal visible, hide_at, show_ts, geo, label
            try:
                while True:
                    msg = self._q.get_nowait()
                    cmd = msg.get("cmd")
                    if cmd == "quit":
                        root.destroy()
                        return
                    if cmd == "hide":
                        root.withdraw()
                        visible = False
                        hide_at = 0.0
                        continue
                    if cmd == "show":
                        sw = root.winfo_screenwidth()
                        sh = root.winfo_screenheight()
                        geo = compute_spotlight_geometry(
                            msg["x"],
                            msg["y"],
                            msg["w"],
                            msg["h"],
                            screen_w=sw,
                            screen_h=sh,
                        )
                        label = str(msg.get("label", "TARGET"))
                        canvas.configure(width=geo["win_w"], height=geo["win_h"])
                        root.geometry(f"{geo['win_w']}x{geo['win_h']}+{geo['win_x']}+{geo['win_y']}")
                        show_ts = time.monotonic()
                        hide_at = show_ts + (msg.get("dur_ms", 6500) / 1000.0)
                        if not visible:
                            root.deiconify()
                            root.lift()
                            visible = True
            except queue.Empty:
                pass

            if visible:
                if hide_at > 0 and time.monotonic() >= hide_at:
                    root.withdraw()
                    visible = False
                    hide_at = 0.0
                else:
                    _draw()

            if self._running:
                root.after(45 if visible else 120, _tick)
            else:
                root.destroy()

        root.after(60, _tick)
        try:
            root.mainloop()
        except Exception:
            pass
        finally:
            self._running = False
