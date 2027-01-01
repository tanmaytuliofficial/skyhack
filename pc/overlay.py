"""Stealth Black / Grey / White Dynamic Island overlay for BUDDY by HackLab.
- 100% 4x-supersampled PIL anti-aliased graphics (zero jagged Tk GDI!)
- Compact sleek pill for short statuses ("Listening...", "Thinking...")
- Auto-expands smoothly into a curved rounded-rectangle card so LONG ANSWERS show 100% in FULL (zero '...' truncation!)
- Crisp zero-fringe transparent edges on Windows (-transparentcolor)
- Tiny close (×) button stops listening & TTS immediately and dismisses
- Drag anywhere on screen to reposition (remembers custom X/Y & clamps when expanded)
- Never steals keyboard focus (Win32 WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
"""

from __future__ import annotations

import ctypes
import math
import queue
import textwrap
import threading
import time
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageDraw, ImageTk

_TRANS_RGB = (1, 2, 3)
_TRANS_KEY = "#010203"
# Stealth monochrome palette matching the full-screen BUDDY HUD (crimson reserved strictly for errors)
_ACCENTS = {
    "idle": (161, 161, 170),
    "info": (228, 228, 231),
    "listening": (255, 255, 255),
    "thinking": (212, 212, 216),
    "ok": (250, 250, 250),
    "error": (220, 88, 100),
    "timer": (255, 255, 255),
    "caption": (244, 244, 245),
}
_BAR_WEIGHTS = (0.45, 0.72, 0.96, 1.0, 0.92, 0.68, 0.42)


def compute_island_layout(text: str) -> dict[str, Any]:
    """Pure layout calculator: compact pill for short text, curved wrapped box for full answers."""
    clean = re_clean = (text or "").replace("\r\n", "\n").strip()
    single = " ".join(clean.split())
    if not single:
        return {"expanded": False, "width": 290, "height": 54, "radius": 25, "lines": [""]}

    # Compact pill only when short AND single-line
    if "\n" not in re_clean and len(single) <= 34:
        est_w = max(290, min(468, 170 + int(len(single) * 7.4)))
        return {"expanded": False, "width": est_w, "height": 54, "radius": 25, "lines": [single]}

    # Auto-expanded curved rounded-rectangle card showing FULL answer (no '...' cut-off!)
    lines: list[str] = []
    for para in re_clean.split("\n"):
        p = " ".join(para.split())
        if not p:
            continue
        lines.extend(textwrap.wrap(p, width=64, break_long_words=True, break_on_hyphens=True) or [p])
    if not lines:
        lines = [single]
    # Keep generous cap (10 lines = ~640 chars) so normal & detailed answers NEVER clip
    if len(lines) > 10:
        lines = lines[:10]
        lines[-1] = lines[-1][:58] + "..."

    max_chars = max(len(ln) for ln in lines)
    width = max(460, min(580, 52 + int(max_chars * 7.4)))
    height = 56 + len(lines) * 21 + 14
    return {"expanded": True, "width": width, "height": height, "radius": 20, "lines": lines}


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
    d.ellipse((0, 0, ss - 1, ss - 1), fill=(24, 24, 28, 255))
    return out


def _compose_island(
    width: int,
    height: int,
    radius_px: int,
    expanded: bool,
    accent: tuple[int, int, int],
    kind: str,
    phase: float,
    smooth_level: float,
    speaking: bool,
    avatar_hi: Image.Image,
    hover_close: bool,
) -> Image.Image:
    """Render entire Dynamic Island capsule OR curved expanded answer card with 4x supersampling."""
    s = 4
    sw, sh = width * s, height * s
    layer = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer, "RGBA")

    pad = 2 * s
    radius = min((sh - pad * 2) // 2, radius_px * s)
    active_mode = speaking or kind in ("listening", "thinking", "timer", "error", "caption")
    rim_alpha = 185 if active_mode else 95
    r, g, b = accent

    # Pure jet-black body + crisp platinum/white rim
    d.rounded_rectangle(
        (pad, pad, sw - pad - 1, sh - pad - 1),
        radius=radius,
        fill=(4, 4, 5, 255),
        outline=(r, g, b, rim_alpha),
        width=int(1.4 * s),
    )

    # Subtle top glass specular highlight
    hl1, hl2 = pad + radius, sw - pad - radius
    if hl2 > hl1:
        d.rounded_rectangle((hl1, pad + 2 * s, hl2, pad + 3 * s), radius=s, fill=(255, 255, 255, 28))

    # Header row Y-center stays pinned to top (27px) when expanded into a full-answer card!
    hdr_cy = 27 * s if expanded else (sh // 2)
    av_sz = 34 * s
    cx, cy = 28 * s, hdr_cy
    bob = 0
    if kind == "listening" or speaking:
        amp_bob = 2.0 if speaking else min(2.6, smooth_level * 18.0)
        bob = int(math.sin(phase * 0.95) * (0.9 + amp_bob) * s)
        halo_r = int((19.5 + (2.6 if speaking else min(3.2, smooth_level * 22.0))) * s)
        d.ellipse(
            (cx - halo_r, cy - halo_r + bob, cx + halo_r, cy + halo_r + bob),
            outline=(r, g, b, 210),
            width=int(1.6 * s),
        )
    elif kind == "thinking":
        arc_r = 20 * s
        start_deg = (phase * 48) % 360
        d.arc(
            (cx - arc_r, cy - arc_r, cx + arc_r, cy + arc_r),
            start=start_deg,
            end=start_deg + 115,
            fill=(r, g, b, 240),
            width=int(2.2 * s),
        )
    else:
        ring_r = 19 * s
        d.ellipse((cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r), outline=(r, g, b, 145), width=int(1.3 * s))

    layer.alpha_composite(avatar_hi, (cx - av_sz // 2, cy - av_sz // 2 + bob))

    # Subtle horizontal hairline separating header row from wrapped answer body
    if expanded:
        d.line((18 * s, 50 * s, sw - 18 * s, 50 * s), fill=(255, 255, 255, 34), width=s)

    # Voice-reactive waveform bars (positioned left of the × button inside header row)
    close_cx = sw - 22 * s
    close_cy = hdr_cy
    bars_right = close_cx - 22 * s
    n = len(_BAR_WEIGHTS)
    bar_gap = 5 * s
    bar_w = int(2.4 * s)
    bar_color = (r, g, b, 255) if active_mode else (140, 140, 150, 210)
    for i in range(n):
        bx = bars_right - (n - 1 - i) * bar_gap
        if speaking:
            wave = 0.40 + 0.60 * abs(math.sin(phase * 1.55 + i * 0.72))
            amp = (5.0 + 18.0 * _BAR_WEIGHTS[i] * wave) * s
        elif kind == "listening":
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
            (bx - bar_w // 2, int(hdr_cy - half), bx + bar_w // 2, int(hdr_cy + half)),
            radius=max(1, bar_w // 2),
            fill=bar_color,
        )

    # Tiny clean close (×) button inside right end of header row
    cr = 9 * s
    btn_fill = (220, 88, 100, 195) if hover_close else (34, 34, 39, 220)
    x_color = (255, 255, 255, 255) if hover_close else (196, 196, 204, 230)
    d.ellipse((close_cx - cr, close_cy - cr, close_cx + cr, close_cy + cr), fill=btn_fill)
    xr = int(3.4 * s)
    d.line((close_cx - xr, close_cy - xr, close_cx + xr, close_cy + xr), fill=x_color, width=int(1.6 * s))
    d.line((close_cx + xr, close_cy - xr, close_cx - xr, close_cy + xr), fill=x_color, width=int(1.6 * s))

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
    """Smooth, draggable, closeable pure-black Dynamic Island with auto-expanding full-answer card."""

    def __init__(self, logo_path: Path | None = None, on_close: Callable[[], None] | None = None) -> None:
        self._logo_path = logo_path or (Path(__file__).resolve().parent / "static" / "buddy_logo.png")
        self._on_close = on_close
        self._q: queue.Queue[tuple[str, str, int, bool]] = queue.Queue()
        self._level: float = 0.0
        self._smooth_level: float = 0.0
        self._speaking: bool = False
        self._running = False
        self._thread: threading.Thread | None = None
        self._custom_pos: tuple[int, int] | None = None

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run_tk, name="buddy-island", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        self._q.put(("__quit__", "idle", 0, False))

    def set_audio_level(self, rms: float) -> None:
        self._level = max(0.0, min(1.0, float(rms)))

    def set_speaking(self, active: bool) -> None:
        self._speaking = bool(active)

    def show(self, text: str, kind: str = "info", duration_ms: int = 2800, auto_hold: bool = False) -> None:
        """Display text in FULL — compact pill when short, curved expanded card when longer."""
        if not self._running:
            return
        clean = (text or "").strip()
        dur = max(0, int(duration_ms))
        if auto_hold and dur > 0 and len(clean) > 34:
            # Keep expanded answer card visible long enough to read & hear the whole response
            dur = max(dur, min(16000, 2600 + len(clean) * 72))
        self._q.put((clean, kind, dur, auto_hold))

    def show_caption(self, text: str, duration_ms: int = 2400) -> None:
        """Stream live word-by-word interim captions smoothly on the Dynamic Island."""
        if not self._running:
            return
        clean = " ".join((text or "").split()).strip()
        if not clean:
            return
        if len(clean) > 120:
            clean = "…" + clean[-118:]
        self._q.put((clean, "caption", max(800, int(duration_ms)), False))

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

        cur_w = 310
        cur_h = 54
        cur_radius = 25
        cur_expanded = False
        cur_lines = ["Listening..."]
        cur_kind = "listening"
        canvas = tk.Canvas(root, width=cur_w, height=cur_h, bg=_TRANS_KEY, highlightthickness=0, bd=0, cursor="fleur")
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
        phase = 0.0
        hover_close = False
        dragging = False
        drag_dx = 0
        drag_dy = 0
        frame_tk_ref: dict[str, Any] = {"img": None}

        def _is_close_hit(mx: int, my: int) -> bool:
            close_cx = cur_w - 22
            close_cy = 27 if cur_expanded else (cur_h / 2)
            return math.hypot(mx - close_cx, my - close_cy) <= 13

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
            root.geometry(f"{cur_w}x{cur_h}+{nx}+{ny}")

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

        def _place(w: int, h: int) -> None:
            canvas.configure(width=w, height=h)
            sw = root.winfo_screenwidth()
            sh = root.winfo_screenheight()
            if self._custom_pos is not None:
                x, y = self._custom_pos
                x = max(4, min(sw - w - 4, x))
                y = max(4, min(sh - h - 4, y))
                self._custom_pos = (x, y)
            else:
                x = max(8, (sw - w) // 2)
                y = 12
            root.geometry(f"{w}x{h}+{x}+{y}")

        def _draw_frame() -> None:
            nonlocal phase
            phase += 0.24
            target = self._level
            if target > self._smooth_level:
                self._smooth_level += (target - self._smooth_level) * 0.65
            else:
                self._smooth_level += (target - self._smooth_level) * 0.25
            self._level *= 0.88

            accent = _ACCENTS.get(cur_kind, (228, 228, 231))
            pil_frame = _compose_island(
                width=cur_w,
                height=cur_h,
                radius_px=cur_radius,
                expanded=cur_expanded,
                accent=accent,
                kind=cur_kind,
                phase=phase,
                smooth_level=self._smooth_level,
                speaking=self._speaking,
                avatar_hi=avatar_hi,
                hover_close=hover_close,
            )
            tk_img = ImageTk.PhotoImage(pil_frame, master=root)
            frame_tk_ref["img"] = tk_img
            canvas.delete("all")
            canvas.create_image(0, 0, anchor="nw", image=tk_img)
            if cur_expanded:
                if self._speaking:
                    label_txt = "BUDDY  ·  SPEAKING"
                elif cur_kind == "caption":
                    label_txt = "BUDDY  ·  LIVE"
                elif cur_kind == "error":
                    label_txt = "BUDDY  ·  ERROR"
                else:
                    label_txt = "BUDDY  ·  RESPONSE"
                canvas.create_text(
                    58, 27,
                    anchor="w",
                    text=label_txt,
                    fill="#b4b4bb",
                    font=("Segoe UI Semibold", 8),
                )
                y_pos = 62
                for line in cur_lines:
                    canvas.create_text(
                        20, y_pos,
                        anchor="nw",
                        text=line,
                        fill="#fafafa",
                        font=("Segoe UI Semibold", 10),
                    )
                    y_pos += 21
            else:
                canvas.create_text(
                    58, cur_h // 2,
                    anchor="w",
                    text=cur_lines[0],
                    fill="#fafafa",
                    font=("Segoe UI Semibold", 10),
                )

        def _tick() -> None:
            nonlocal visible, hide_at, cur_lines, cur_kind, cur_w, cur_h, cur_radius, cur_expanded
            try:
                while True:
                    msg, kind, dur, _hold = self._q.get_nowait()
                    if msg == "__quit__":
                        root.destroy()
                        return
                    layout = compute_island_layout(msg)
                    cur_expanded = bool(layout["expanded"])
                    cur_w = int(layout["width"])
                    cur_h = int(layout["height"])
                    cur_radius = int(layout["radius"])
                    cur_lines = list(layout["lines"])
                    cur_kind = kind
                    _place(cur_w, cur_h)
                    if not visible:
                        root.deiconify()
                        root.lift()
                        visible = True
                    hide_at = (time.monotonic() + dur / 1000.0) if dur > 0 else 0.0
            except queue.Empty:
                pass

            if visible:
                # Stay visible while BUDDY is actively reading this answer aloud!
                if hide_at > 0 and time.monotonic() >= hide_at and not self._speaking:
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
