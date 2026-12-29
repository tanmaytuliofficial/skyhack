"""Zero-flash Windows controller using Win32 ctypes (no PowerShell/cmd flashes)."""

from __future__ import annotations

import ctypes
import os
import subprocess
import time
from pathlib import Path
from typing import Any

from pc.automation.safety import APPROVED_APPS

CREATE_NO_WINDOW = 0x08000000

_KEY_MAP = {
    "ctrl": 0x11,
    "alt": 0x12,
    "shift": 0x10,
    "win": 0x5B,
    "enter": 0x0D,
    "tab": 0x09,
    "esc": 0x1B,
    "space": 0x20,
    "backspace": 0x08,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "home": 0x24,
    "end": 0x23,
    "pgup": 0x21,
    "pgdn": 0x22,
    "/": 0xBF,
    ",": 0xBC,
    ".": 0xBE,
    "f11": 0x7A,
    "+": 0xBB,
    "-": 0xBD,
}


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("ki", _KEYBDINPUT), ("pad", ctypes.c_ubyte * 8)]


class WindowsController:
    def list_windows(self) -> list[dict[str, Any]]:
        """Enumerate visible top-level window titles using Win32 EnumWindows."""
        u32 = ctypes.windll.user32
        windows: list[dict[str, Any]] = []
        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def callback(hwnd, _lparam):
            if u32.IsWindowVisible(hwnd):
                length = u32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    u32.GetWindowTextW(hwnd, buf, length + 1)
                    title = buf.value.strip()
                    if title:
                        windows.append({"hwnd": int(hwnd), "title": title})
            return True

        u32.EnumWindows(WNDENUMPROC(callback), 0)
        return windows

    def get_foreground_title(self) -> str:
        u32 = ctypes.windll.user32
        hwnd = u32.GetForegroundWindow()
        if not hwnd:
            return ""
        length = u32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        u32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value.strip()

    def focus_window(self, title_substr: str) -> tuple[bool, str]:
        needle = title_substr.lower().strip()
        if not needle:
            return False, "Window title query is empty."
        u32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32
        for w in self.list_windows():
            if needle in w["title"].lower():
                hwnd = w["hwnd"]
                if u32.IsIconic(hwnd):
                    u32.ShowWindow(hwnd, 9)  # SW_RESTORE only if minimized
                # Standard Win32 AttachThreadInput so background Hub can legally bring target to front
                fg = u32.GetForegroundWindow()
                cur_tid = k32.GetCurrentThreadId()
                fg_tid = u32.GetWindowThreadProcessId(fg, None) if fg else 0
                tgt_tid = u32.GetWindowThreadProcessId(hwnd, None)
                try:
                    if fg_tid and fg_tid != cur_tid:
                        u32.AttachThreadInput(cur_tid, fg_tid, True)
                    if tgt_tid and tgt_tid != cur_tid:
                        u32.AttachThreadInput(cur_tid, tgt_tid, True)
                    u32.BringWindowToTop(hwnd)
                    u32.SetForegroundWindow(hwnd)
                finally:
                    if fg_tid and fg_tid != cur_tid:
                        u32.AttachThreadInput(cur_tid, fg_tid, False)
                    if tgt_tid and tgt_tid != cur_tid:
                        u32.AttachThreadInput(cur_tid, tgt_tid, False)
                # Verify it actually took foreground; fallback with harmless Alt tap if Windows 11 resisted
                for _ in range(4):
                    if needle in self.get_foreground_title().lower():
                        return True, f"Focused window: {w['title']}"
                    time.sleep(0.06)
                u32.keybd_event(0x12, 0, 0, 0)  # Alt down
                u32.keybd_event(0x12, 0, 2, 0)  # Alt up
                u32.SetForegroundWindow(hwnd)
                time.sleep(0.08)
                if needle in self.get_foreground_title().lower():
                    return True, f"Focused window: {w['title']}"
                return False, f"Window found but resisted focus: {w['title']}"
        return False, f"No visible window matching '{title_substr}'."

    def _find_start_menu_app(self, query: str) -> Path | None:
        norm = "".join(ch for ch in query.lower() if ch.isalnum())
        if not norm:
            return None
        roots = [
            Path(os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs")),
            Path(r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs"),
        ]
        for root in roots:
            if not root.exists():
                continue
            for item in root.rglob("*.lnk"):
                stem_norm = "".join(ch for ch in item.stem.lower() if ch.isalnum())
                if norm in stem_norm or stem_norm in norm:
                    return item
        return None

    def open_application(self, app_name: str) -> tuple[bool, str]:
        key = app_name.lower().strip()
        cmd = APPROVED_APPS.get(key)

        # Focus existing Chrome or Antigravity window if already running
        if key == "chrome":
            ok, msg = self.focus_window("Google Chrome")
            if ok:
                return True, msg
        if key == "antigravity":
            ok, msg = self.focus_window("Antigravity")
            if ok:
                return True, msg

        if cmd:
            try:
                exe = cmd[0]
                if exe.lower().endswith(".lnk") and Path(exe).exists():
                    os.startfile(exe)
                    return True, f"Launched {key}."
                if Path(exe).exists() or "\\" not in exe:
                    subprocess.Popen(cmd, shell=False, creationflags=CREATE_NO_WINDOW)
                    return True, f"Launched {key}."
            except OSError as exc:
                return False, f"Failed to launch '{key}': {exc}"

        # Dynamic Start Menu fallback
        shortcut = self._find_start_menu_app(key)
        if shortcut:
            os.startfile(str(shortcut))
            return True, f"Launched {shortcut.stem}."

        return False, f"Could not find installed application '{app_name}'."

    def minimize_other_windows(self, keep_keywords: list[str]) -> int:
        """Safely minimize all visible windows NOT matching keep_keywords (never loses unsaved work!)."""
        u32 = ctypes.windll.user32
        keeps = [k.lower() for k in keep_keywords if k]
        skip_exact = {"program manager", "windows input experience", "settings", "microsoft text input application"}
        minimized = 0
        for w in self.list_windows():
            title = w["title"].strip()
            low = title.lower()
            if not title or low in skip_exact or "buddy by hacklab" in low or "skyhack" in low:
                continue
            if any(k in low for k in keeps):
                continue
            if not u32.IsIconic(w["hwnd"]):
                u32.ShowWindow(w["hwnd"], 6)  # SW_MINIMIZE
                minimized += 1
        return minimized

    def read_clipboard_text(self) -> str:
        """Read Unicode text from Windows clipboard via pure Win32 (zero console flash)."""
        u32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32
        u32.OpenClipboard.argtypes = [ctypes.c_void_p]
        u32.GetClipboardData.restype = ctypes.c_void_p
        k32.GlobalLock.argtypes = [ctypes.c_void_p]
        k32.GlobalLock.restype = ctypes.c_void_p
        k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        if not u32.OpenClipboard(None):
            return ""
        try:
            handle = u32.GetClipboardData(13)  # CF_UNICODETEXT
            if not handle:
                return ""
            ptr = k32.GlobalLock(handle)
            if not ptr:
                return ""
            try:
                return ctypes.wstring_at(ptr) or ""
            finally:
                k32.GlobalUnlock(handle)
        finally:
            u32.CloseClipboard()

    def open_folder(self, path: Path) -> tuple[bool, str]:
        if not path.exists() or not path.is_dir():
            return False, f"Folder does not exist: {path}"
        subprocess.Popen(["explorer.exe", str(path)], shell=False)
        return True, f"Opened folder: {path}"

    def open_file(self, path: Path) -> tuple[bool, str]:
        if not path.exists() or not path.is_file():
            return False, f"File does not exist: {path}"
        os.startfile(str(path))
        return True, f"Opened file: {path.name}"

    def get_cursor_pos(self) -> tuple[int, int]:
        pt = _POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
        return int(pt.x), int(pt.y)

    def get_window_rect(self, title_substr: str) -> tuple[int, int, int, int] | None:
        u32 = ctypes.windll.user32
        needle = title_substr.lower().strip()
        for w in self.list_windows():
            if needle in w["title"].lower():
                rect = _RECT()
                if u32.GetWindowRect(w["hwnd"], ctypes.byref(rect)):
                    return int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)
        return None

    def smooth_move_to(self, target_x: int, target_y: int, duration: float = 0.20, steps: int = 18) -> bool:
        """Visibly glide the mouse cursor using cubic ease-in-out. Aborts if user takes manual control."""
        u32 = ctypes.windll.user32
        sx, sy = self.get_cursor_pos()
        dt = max(duration / max(steps, 1), 0.008)
        last_x, last_y = sx, sy

        for i in range(1, steps + 1):
            # Yield immediately if user manually moved the mouse > 35 px away
            cx, cy = self.get_cursor_pos()
            if i > 2 and (abs(cx - last_x) > 35 or abs(cy - last_y) > 35):
                return False

            t = i / steps
            # Smooth cubic ease-in-out
            eased = 4 * t * t * t if t < 0.5 else 1 - ((-2 * t + 2) ** 3) / 2
            nx = int(sx + (target_x - sx) * eased)
            ny = int(sy + (target_y - sy) * eased)
            u32.SetCursorPos(nx, ny)
            last_x, last_y = nx, ny
            time.sleep(dt)
        return True

    def smooth_click(self, x: int, y: int, duration: float = 0.45) -> bool:
        if not self.smooth_move_to(x, y, duration=duration):
            return False
        time.sleep(0.06)
        u32 = ctypes.windll.user32
        u32.mouse_event(0x0002, 0, 0, 0, 0)  # LEFTDOWN
        time.sleep(0.04)
        u32.mouse_event(0x0004, 0, 0, 0, 0)  # LEFTUP
        return True

    def write_clipboard_text(self, text: str) -> bool:
        """Write Unicode text directly to Windows clipboard via pure Win32 (zero flash, Hinglish/emoji safe)."""
        u32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32
        GMEM_MOVEABLE = 0x0002
        CF_UNICODETEXT = 13
        data = (text or "").encode("utf-16-le") + b"\x00\x00"
        u32.OpenClipboard.argtypes = [ctypes.c_void_p]
        k32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
        k32.GlobalAlloc.restype = ctypes.c_void_p
        k32.GlobalLock.argtypes = [ctypes.c_void_p]
        k32.GlobalLock.restype = ctypes.c_void_p
        k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        u32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
        u32.SetClipboardData.restype = ctypes.c_void_p
        if not u32.OpenClipboard(None):
            return False
        try:
            u32.EmptyClipboard()
            hmem = k32.GlobalAlloc(GMEM_MOVEABLE, len(data))
            if not hmem:
                return False
            ptr = k32.GlobalLock(hmem)
            if not ptr:
                k32.GlobalFree(hmem)
                return False
            ctypes.memmove(ptr, data, len(data))
            k32.GlobalUnlock(hmem)
            if not u32.SetClipboardData(CF_UNICODETEXT, hmem):
                k32.GlobalFree(hmem)
                return False
            return True
        finally:
            u32.CloseClipboard()

    def write_clipboard_image(self, img: Any) -> bool:
        """Write a PIL Image to Windows clipboard as CF_DIB (pasteable into WhatsApp, GitHub, Discord, etc.)."""
        import io
        u32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32
        GMEM_MOVEABLE = 0x0002
        CF_DIB = 8
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="BMP")
        dib_data = buf.getvalue()[14:]  # Strip 14-byte BITMAPFILEHEADER
        u32.OpenClipboard.argtypes = [ctypes.c_void_p]
        k32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
        k32.GlobalAlloc.restype = ctypes.c_void_p
        k32.GlobalLock.argtypes = [ctypes.c_void_p]
        k32.GlobalLock.restype = ctypes.c_void_p
        k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        u32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
        u32.SetClipboardData.restype = ctypes.c_void_p
        if not u32.OpenClipboard(None):
            return False
        try:
            u32.EmptyClipboard()
            hmem = k32.GlobalAlloc(GMEM_MOVEABLE, len(dib_data))
            if not hmem:
                return False
            ptr = k32.GlobalLock(hmem)
            if not ptr:
                k32.GlobalFree(hmem)
                return False
            ctypes.memmove(ptr, dib_data, len(dib_data))
            k32.GlobalUnlock(hmem)
            if not u32.SetClipboardData(CF_DIB, hmem):
                k32.GlobalFree(hmem)
                return False
            return True
        finally:
            u32.CloseClipboard()

    def smart_type(self, text: str, char_delay: float = 0.02, preserve_clipboard: bool = True) -> None:
        """Fast & 100% accurate typing: clipboard paste for long/non-ASCII text, restoring user's clipboard after!"""
        if not text:
            return
        if len(text) >= 35 or any(ord(ch) > 127 for ch in text):
            prev = self.read_clipboard_text() if preserve_clipboard else ""
            if self.write_clipboard_text(text):
                time.sleep(0.04)
                self.press_hotkey("ctrl+v")
                if preserve_clipboard and prev and prev != text:
                    time.sleep(0.08)
                    self.write_clipboard_text(prev)
                return
        self.human_type(text, char_delay=char_delay)

    def minimize_active_window(self) -> tuple[bool, str]:
        u32 = ctypes.windll.user32
        hwnd = u32.GetForegroundWindow()
        if not hwnd:
            return False, "No active window to minimize."
        u32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
        return True, "Minimized active window."

    def maximize_active_window(self) -> tuple[bool, str]:
        u32 = ctypes.windll.user32
        hwnd = u32.GetForegroundWindow()
        if not hwnd:
            return False, "No active window to maximize."
        u32.ShowWindow(hwnd, 3)  # SW_MAXIMIZE
        return True, "Maximized active window."

    def lock_pc(self) -> tuple[bool, str]:
        """Lock Windows workstation safely via Win32 LockWorkStation (no shell)."""
        if ctypes.windll.user32.LockWorkStation():
            return True, "PC locked."
        return False, "Could not lock PC."

    def human_type(self, text: str, char_delay: float = 0.028) -> None:
        """Type text visibly character-by-character via Win32 SendInput."""
        u32 = ctypes.windll.user32
        KEYEVENTF_UNICODE = 0x0004
        KEYEVENTF_KEYUP = 0x0002
        for ch in text:
            code = ord(ch)
            down = _INPUT(type=1, ki=_KEYBDINPUT(0, code, KEYEVENTF_UNICODE, 0, None))
            up = _INPUT(type=1, ki=_KEYBDINPUT(0, code, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, None))
            u32.SendInput(1, ctypes.byref(down), ctypes.sizeof(_INPUT))
            u32.SendInput(1, ctypes.byref(up), ctypes.sizeof(_INPUT))
            time.sleep(char_delay)

    def press_hotkey(self, combo: str) -> None:
        u32 = ctypes.windll.user32
        parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
        vks = [_KEY_MAP[p] if p in _KEY_MAP else ord(p.upper()) for p in parts]
        for vk in vks:
            u32.keybd_event(vk, 0, 0, 0)
        time.sleep(0.025)
        for vk in reversed(vks):
            u32.keybd_event(vk, 0, 2, 0)

    def mouse_scroll(self, direction: str = "down", amount: int = 6) -> None:
        """Scroll mouse wheel up or down (each unit = 120 delta)."""
        delta = 120 * max(1, min(int(amount), 25))
        if direction.lower() != "up":
            delta = -delta
        ctypes.windll.user32.mouse_event(0x0800, 0, 0, delta, 0)

    def set_brightness(self, percent: int) -> tuple[bool, str]:
        """Best-effort real monitor brightness via Win32 dxva2 (no console flash); reports clearly if unsupported."""
        val = max(0, min(100, int(percent)))
        try:
            dxva2 = ctypes.windll.dxva2
            user32 = ctypes.windll.user32

            class _PHYSICAL_MONITOR(ctypes.Structure):
                _fields_ = [("hPhysicalMonitor", ctypes.c_void_p), ("szPhysicalMonitorDescription", ctypes.c_wchar * 128)]

            hmon = user32.MonitorFromWindow(user32.GetDesktopWindow(), 1)
            if not hmon:
                return False, "No monitor handle found."
            count = ctypes.c_ulong(0)
            if not dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR(hmon, ctypes.byref(count)) or count.value == 0:
                return False, "Monitor does not expose DDC/CI brightness."
            arr = (_PHYSICAL_MONITOR * count.value)()
            if not dxva2.GetPhysicalMonitorsFromHMONITOR(hmon, count.value, arr):
                return False, "Could not access physical monitor handle."
            try:
                ok_any = False
                for i in range(count.value):
                    if dxva2.SetMonitorBrightness(arr[i].hPhysicalMonitor, ctypes.c_ulong(val)):
                        ok_any = True
                if ok_any:
                    return True, f"Brightness set to {val}%."
                return False, "Display does not support software DDC/CI brightness."
            finally:
                dxva2.DestroyPhysicalMonitors(count.value, arr)
        except Exception as exc:
            return False, f"Brightness control unavailable: {exc}"

    def press_media_key(self, action: str) -> tuple[bool, str]:
        """Send real Windows media/volume virtual keys (works even from background tabs!)."""
        codes = {
            "play_pause": (0xB3, 1, "Toggled play/pause."),
            "volume_up": (0xAF, 5, "Increased volume."),
            "volume_down": (0xAE, 5, "Decreased volume."),
            "mute": (0xAD, 1, "Toggled mute."),
            "next_track": (0xB0, 1, "Skipped to next track."),
            "prev_track": (0xB1, 1, "Went to previous track."),
        }
        entry = codes.get(action)
        if not entry:
            return False, f"Unknown media action: {action}"
        vk, repeat, label = entry
        u32 = ctypes.windll.user32
        for _ in range(repeat):
            u32.keybd_event(vk, 0, 0, 0)
            u32.keybd_event(vk, 0, 2, 0)
        return True, label
