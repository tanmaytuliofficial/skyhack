"""Pure-black Dynamic Island overlay for BUDDY by HackLab.
- 100% 4x-supersampled PIL anti-aliased graphics (capsule, avatar, glowing ring, arc, rounded bars — zero jagged Tk GDI!)
- Crisp zero-fringe transparent edges on Windows (-transparentcolor)
- Tiny subtle close (×) button on right to stop continuous listening & dismiss
- Drag anywhere on screen to reposition (remembers custom X/Y position)
- Never steals keyboard focus (Win32 WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
"""

from __future__ import annotations

import ctypes
import math
import queue
import threading
import time
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageDraw, ImageTk

_TRANS_RGB = (1, 2, 3)
_TRANS_KEY = "#010203"
_ACCENTS = {
    "idle": (53, 224, 255),
    "info": (53, 224, 255),
    "listening": (66, 230, 149),
    "thinking": (255, 181, 71),
    "ok": (66, 230, 149),
    "error": (255, 92, 114),
    "timer": (255, 181, 71),
}
_BAR_WEIGHTS = (0.45, 0.72, 0.96, 1.0, 0.92, 0.68, 0.42)


def _make_avatar_rgba(logo_path: Path, size: int = 34) -> Image.Image:
    scale = 4
    ss = size * scale
    out = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    if logo_path.exists():
        try:
            src = Image.open(logo_path).convert("RGBA")
            w, h = src.size
            crop = int(min(w, h) * 0.04)
            src = src.crop((crop, crop, w - crop, h - crop)).resize((ss, ss), Image.Resampling.LANCZOS)
            mask = Image.new("L", (ss, ss), 0)
            ImageDraw.Draw(mask).ellipse((0, 0, ss - 1, ss - 1), fill=255)
            out.paste(src, (0, 0), mask)
            return out
        except Exception:
            pass
    d = ImageDraw.Draw(out, "RGBA")
    d.ellipse((0, 0, ss - 1, ss - 1), fill=(12, 30, 48, 255))
    return out


def _compose_island(
    width: int,
    height: int,
    accent: tuple[int, int, int],
    kind: str,
    phase: float,
    smooth_level: float,
    avatar_hi: Image.Image,
    hover_close: bool,
) -> Image.Image:
    """Render entire Dynamic Island frame with 4x supersampled anti-aliasing + clean fringe-free edge."""
    s = 4
    sw, sh = width * s, height * s
    # Start pure transparent RGBA, composite onto _TRANS_RGB with sharp alpha threshold ONLY outside capsule
    layer = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer, "RGBA")

    pad = 2 * s
    radius = (sh - pad * 2) // 2
    rim_alpha = 145 if kind in ("listening", "thinking", "timer", "error") else 80
    r, g, b = accent

    # Pure jet-black capsule body + crisp subtle rim
    d.rounded_rectangle(
        (pad, pad, sw - pad - 1, sh - pad - 1),
        radius=radius,
        fill=(0, 0, 0, 255),
        outline=(r, g, b, rim_alpha),
        width=int(1.4 * s),
    )

    # Subtle glass specular highlight strictly inside straight flat top segment
    hl1, hl2 = pad + radius, sw - pad - radius
    if hl2 > hl1:
        d.rounded_rectangle((hl1, pad + 2 * s, hl2, pad + 3 * s), radius=s, fill=(255, 255, 255, 20))

    # Smooth circular Buddy avatar + breathing halo / spinning arc
    av_sz = 34 * s
    cx, cy = 28 * s, (sh // 2)
    bob = 0
    if kind == "listening":
        bob = int(math.sin(phase * 0.9) * (1.2 + min(2.6, smooth_level * 18.0)) * s)
        halo_r = int((19.5 + min(3.2, smooth_level * 22.0)) * s)
        d.ellipse(
            (cx - halo_r, cy - halo_r + bob, cx + halo_r, cy + halo_r + bob),
            outline=(r, g, b, 190),
            width=int(1.7 * s),
        )
    elif kind == "thinking":
        arc_r = 20 * s
        start_deg = (phase * 48) % 360
        d.arc(
            (cx - arc_r, cy - arc_r, cx + arc_r, cy + arc_r),
            start=start_deg,
            end=start_deg + 115,
            fill=(r, g, b, 235),
            width=int(2.2 * s),
        )
    else:
        ring_r = 19 * s
        d.ellipse((cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r), outline=(r, g, b, 130), width=int(1.3 * s))

    layer.alpha_composite(avatar_hi, (cx - av_sz // 2, cy - av_sz // 2 + bob))

    # Smooth anti-aliased rounded voice-reactive waveform bars (positioned left of the × button)
    close_cx = sw - 20 * s
    close_cy = sh // 2
    bars_right = close_cx - 22 * s
    n = len(_BAR_WEIGHTS)
    bar_gap = 5 * s
    bar_w = int(2.4 * s)
    bar_color = (r, g, b, 255) if kind in ("listening", "thinking", "error", "timer") else (112, 134, 152, 220)
    for i in range(n):
        bx = bars_right - (n - 1 - i) * bar_gap
        if kind == "listening":
            voice_boost = min(1.0, smooth_level * 13.0)
            wave = 0.52 + 0.48 * math.sin(phase * 1.45 + i * 0.85)
            amp = (4.5 + (voice_boost * 21.0 + 4.5) * _BAR_WEIGHTS[i] * wave) * s
            amp = max(4.5 * s, min(26.0 * s, amp))
        elif kind == "thinking":
            wave = 0.45 + 0.55 * math.sin(phase * 1.9 + i * 0.7)
            amp = (4.5 + 13.0 * wave * _BAR_WEIGHTS[i]) * s
        else:
            amp = (4.5 + 6.0 * _BAR_WEIGHTS[i]) * s
        half = amp / 2.0
        d.rounded_rectangle(
            (bx - bar_w // 2, int(cy - half), bx + bar_w // 2, int(cy + half)),
            radius=max(1, bar_w // 2),
            fill=bar_color,
        )

    # Tiny clean close (×) button inside right end of island
    cr = 9 * s
    btn_fill = (255, 92, 114, 175) if hover_close else (28, 34, 44, 210)
    x_color = (255, 255, 255, 255) if hover_close else (165, 178, 194, 220)
    d.ellipse((close_cx - cr, close_cy - cr, close_cx + cr, close_cy + cr), fill=btn_fill)
    xr = int(3.4 * s)
    d.line((close_cx - xr, close_cy - xr, close_cx + xr, close_cy + xr), fill=x_color, width=int(1.6 * s))
    d.line((close_cx + xr, close_cy - xr, close_cx - xr, close_cy + xr), fill=x_color, width=int(1.6 * s))

    # Downsample with LANCZOS, then composite cleanly onto transparent key (hard threshold prevents dark rim fringe!)
    small = layer.resize((width, height), Image.Resampling.LANCZOS)
    sp = small.load()
    out = Image.new("RGB", (width, height), _TRANS_RGB)
    op = out.load()
    for y in range(height):
        for x in range(width):
            rr, gg, bb, aa = sp[x, y]
            if aa >= 96:
                op[x, y] = (rr, gg, bb)
    return out


class FloatingPillOverlay:
    """Smooth, draggable, closeable pure-black Dynamic Island overlay."""

    def __init__(self, logo_path: Path | None = None, on_close: Callable[[], None] | None = None) -> None:
        self._logo_path = logo_path or (Path(__file__).resolve().parent / "static" / "buddy_logo.png")
        self._on_close = on_close
        self._q: queue.Queue[tuple[str, str, int]] = queue.Queue()
        self._level: float = 0.0
        self._smooth_level: float = 0.0
        self._running = False
        self._thread: threading.Thread | None = None
        # Persisted user-dragged position (None = auto top-center!)
        self._custom_pos: tuple[int, int] | None = None

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run_tk, name="buddy-island", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        self._q.put(("__quit__", "idle", 0))

    def set_audio_level(self, rms: float) -> None:
        self._level = max(0.0, min(1.0, float(rms)))

    def show(self, text: str, kind: str = "info", duration_ms: int = 2800) -> None:
        if not self._running:
            return
        clean = (text or "").strip().replace("\n", " ")
        if len(clean) > 46:
            clean = clean[:43] + "..."
        self._q.put((clean, kind, max(0, int(duration_ms))))

    def _run_tk(self) -> None:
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

        H = 54
        MIN_W = 290
        MAX_W = 470
        canvas = tk.Canvas(root, width=MIN_W, height=H, bg=_TRANS_KEY, highlightthickness=0, bd=0, cursor="fleur")
        canvas.pack()

        avatar_hi = _make_avatar_rgba(self._logo_path, size=34)

        root.update_idletasks()
        try:
            hwnd = ctypes.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()
            GWL_EXSTYLE = -20
            WS_EX_NOACTIVATE = 0x08000000
            WS_EX_TOOLWINDOW = 0x00000080
            style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
        except Exception:
            pass

        root.withdraw()
        visible = False
        hide_at = 0.0
        cur_text = "Listening..."
        cur_kind = "listening"
        cur_w = 310
        phase = 0.0
        hover_close = False
        dragging = False
        drag_dx = 0
        drag_dy = 0
        frame_tk_ref: dict[str, Any] = {"img": None}

        def _is_close_hit(mx: int, my: int) -> bool:
            close_cx = cur_w - 20
            return math.hypot(mx - close_cx, my - H / 2) <= 13

        def _on_press(ev) -> None:
            nonlocal dragging, drag_dx, drag_dy, visible, hide_at
            if _is_close_hit(ev.x, ev.y):
                visible = False
                hide_at = 0.0
                root.withdraw()
                if self._on_close:
                    try:
                        self._on_close()
                    except Exception:
                        pass
                return
            dragging = True
            drag_dx = ev.x_root - root.winfo_x()
            drag_dy = ev.y_root - root.winfo_y()

        def _on_drag(ev) -> None:
            if not dragging:
                return
            nx = ev.x_root - drag_dx
            ny = ev.y_root - drag_dy
            self._custom_pos = (nx, ny)
            root.geometry(f"{cur_w}x{H}+{nx}+{ny}")

        def _on_release(_ev) -> None:
            nonlocal dragging
            dragging = False

        def _on_motion(ev) -> None:
            nonlocal hover_close
            hit = _is_close_hit(ev.x, ev.y)
            if hit != hover_close:
                hover_close = hit
                canvas.configure(cursor="hand2" if hit else "fleur")

        def _on_leave(_ev) -> None:
            nonlocal hover_close
            hover_close = False

        canvas.bind("<ButtonPress-1>", _on_press)
        canvas.bind("<B1-Motion>", _on_drag)
        canvas.bind("<ButtonRelease-1>", _on_release)
        canvas.bind("<Motion>", _on_motion)
        canvas.bind("<Leave>", _on_leave)

        def _place(w: int) -> None:
            canvas.configure(width=w, height=H)
            if self._custom_pos is not None:
                x, y = self._custom_pos
                sw = root.winfo_screenwidth()
                sh = root.winfo_screenheight()
                x = max(4, min(sw - w - 4, x))
                y = max(4, min(sh - H - 4, y))
                self._custom_pos = (x, y)
            else:
                sw = root.winfo_screenwidth()
                x = max(8, (sw - w) // 2)
                y = 12
            root.geometry(f"{w}x{H}+{x}+{y}")

        def _draw_frame() -> None:
            nonlocal phase
            phase += 0.24
            target = self._level
            if target > self._smooth_level:
                self._smooth_level += (target - self._smooth_level) * 0.65
            else:
                self._smooth_level += (target - self._smooth_level) * 0.25
            self._level *= 0.88

            accent = _ACCENTS.get(cur_kind, (53, 224, 255))
            pil_frame = _compose_island(
                width=cur_w,
                height=H,
                accent=accent,
                kind=cur_kind,
                phase=phase,
                smooth_level=self._smooth_level,
                avatar_hi=avatar_hi,
                hover_close=hover_close,
            )
            tk_img = ImageTk.PhotoImage(pil_frame, master=root)
            frame_tk_ref["img"] = tk_img
            canvas.delete("all")
            canvas.create_image(0, 0, anchor="nw", image=tk_img)
            canvas.create_text(
                58, H // 2,
                anchor="w",
                text=cur_text,
                fill="#f5f8fc",
                font=("Segoe UI Semibold", 10),
            )

        def _tick() -> None:
            nonlocal visible, hide_at, cur_text, cur_kind, cur_w
            try:
                while True:
                    msg, kind, dur = self._q.get_nowait()
                    if msg == "__quit__":
                        root.destroy()
                        return
                    cur_text = msg
                    cur_kind = kind
                    est_w = 166 + int(len(cur_text) * 7.2)
                    cur_w = max(MIN_W, min(MAX_W, est_w))
                    _place(cur_w)
                    if not visible:
                        root.deiconify()
                        root.lift()
                        visible = True
                    hide_at = (time.monotonic() + dur / 1000.0) if dur > 0 else 0.0
            except queue.Empty:
                pass

            if visible:
                if hide_at > 0 and time.monotonic() >= hide_at:
                    root.withdraw()
                    visible = False
                    hide_at = 0.0
                else:
                    _draw_frame()

            if self._running:
                root.after(42 if visible else 90, _tick)
            else:
                root.destroy()

        root.after(60, _tick)
        try:
            root.mainloop()
        except Exception:
            pass
        finally:
            self._running = False
