"""SystemAgent — real telemetry, window management, and approved app launching."""

from __future__ import annotations

from pc.automation.action_verifier import ActionVerifier
from pc.automation.windows_controller import WindowsController
from pc.telemetry import TelemetryCollector
from shared.schemas import IntentSchema


class SystemAgent:
    name = "system_agent"

    def __init__(self, win: WindowsController, verifier: ActionVerifier, telemetry: TelemetryCollector) -> None:
        self.win = win
        self.verifier = verifier
        self.telemetry = telemetry

    async def execute(self, intent: IntentSchema, pi_online: bool = False) -> tuple[bool, str]:
        if intent.intent == "system_status":
            snap = self.telemetry.snapshot(pi_online=pi_online)
            return True, (
                f"CPU {snap.cpu_percent}%, RAM {snap.ram_percent}% "
                f"({snap.ram_used_gb}/{snap.ram_total_gb} GB), "
                f"Disk C: {snap.disk_c_free_gb} GB free, G: {snap.disk_g_free_gb} GB free."
            )

        if intent.intent == "list_windows":
            wins = self.win.list_windows()
            titles = [w["title"] for w in wins[:10]]
            return True, ("Open windows: " + "; ".join(titles)) if titles else "No visible windows."

        if intent.intent == "focus_window":
            ok, msg = self.win.focus_window(intent.target)
            if ok:
                return ok, msg
            # Smart fuzzy synonym matching before giving up
            low_t = intent.target.lower().strip()
            synonyms = {
                "email": ["gmail", "inbox", "mail", "outlook"],
                "mail": ["gmail", "inbox", "mail", "outlook"],
                "inbox": ["gmail", "inbox", "mail"],
                "browser": ["google chrome", "microsoft edge", "firefox"],
                "chrome": ["google chrome"],
                "code": ["visual studio code", "antigravity"],
                "editor": ["antigravity", "visual studio code", "notepad"],
                "music": ["spotify", "youtube"],
                "chat": ["whatsapp", "telegram", "discord"],
                "video": ["youtube", "obs"],
            }
            for syn in synonyms.get(low_t, []):
                ok_s, msg_s = self.win.focus_window(syn)
                if ok_s:
                    return True, msg_s
            return ok, msg

        if intent.intent == "open_application":
            ok, msg = self.win.open_application(intent.target)
            if ok:
                verified = self.verifier.verify_window_present(intent.target, timeout_sec=1.5)
                if verified:
                    msg += " (Verified visible)"
            return ok, msg

        if intent.intent == "minimize_window":
            return self.win.minimize_active_window()

        if intent.intent == "maximize_window":
            return self.win.maximize_active_window()

        if intent.intent == "media_control":
            return self.win.press_media_key(intent.target)

        if intent.intent == "edit_key":
            import time
            t = intent.target.lower().strip()
            if t == "clear_all":
                self.win.press_hotkey("ctrl+a")
                time.sleep(0.05)
                self.win.press_hotkey("backspace")
                return True, "Cleared all text."
            if t == "replace_paste":
                self.win.press_hotkey("ctrl+a")
                time.sleep(0.04)
                self.win.press_hotkey("ctrl+v")
                return True, "Replaced text with clipboard."
            if t == "smart_send":
                title = self.win.get_foreground_title()
                low_title = title.lower()
                short_title = (title[:32] + "…") if len(title) > 33 else (title or "active app")
                if any(k in low_title for k in ("gmail", "compose", "outlook", "mail.google")):
                    self.win.press_hotkey("ctrl+enter")
                    return True, f"Sent (Ctrl+Enter) in {short_title}."
                self.win.press_hotkey("enter")
                return True, f"Sent (Enter) in {short_title}."
            if t == "paste_send":
                title = self.win.get_foreground_title()
                low_title = title.lower()
                short_title = (title[:32] + "…") if len(title) > 33 else (title or "active app")
                self.win.press_hotkey("ctrl+v")
                time.sleep(0.08)
                if any(k in low_title for k in ("gmail", "compose", "outlook", "mail.google")):
                    self.win.press_hotkey("ctrl+enter")
                    return True, f"Pasted & sent (Ctrl+Enter) in {short_title}."
                self.win.press_hotkey("enter")
                return True, f"Pasted & sent in {short_title}."
            if t.startswith("backspace:"):
                try:
                    count = max(1, min(int(t.split(":", 1)[1]), 30))
                except ValueError:
                    count = 1
                for _ in range(count):
                    self.win.press_hotkey("backspace")
                    time.sleep(0.03)
                return True, f"Pressed backspace x{count}."
            self.win.press_hotkey(t)
            return True, f"Pressed {t}."

        if intent.intent == "capture_screenshot":
            import datetime
            import time
            from pathlib import Path
            from PIL import Image, ImageGrab

            import os
            shots_dir = Path(os.getenv("SKYDIVE_ROOT", ".")) / "data" / "screenshots"
            shots_dir.mkdir(parents=True, exist_ok=True)
            if intent.target == "paste":
                recent = sorted(shots_dir.glob("screenshot_*.png"), key=lambda p: p.stat().st_mtime, reverse=True)
                if recent and (time.time() - recent[0].stat().st_mtime) <= 120.0:
                    img = Image.open(recent[0])
                    fname = recent[0].name
                else:
                    fname = f"screenshot_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
                    img = ImageGrab.grab()
                    img.save(str(shots_dir / fname))
                if not self.win.write_clipboard_image(img):
                    return False, "Could not copy screenshot to clipboard."
                time.sleep(0.06)
                self.win.press_hotkey("ctrl+v")
                return True, f"Pasted screenshot: {fname}"

            fname = f"screenshot_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
            out = shots_dir / fname
            img = ImageGrab.grab()
            img.save(str(out))
            self.win.write_clipboard_image(img)
            return True, f"Screenshot saved & copied: {fname}"

        if intent.intent == "set_mode":
            mode = intent.target.lower().strip()
            import subprocess
            from pathlib import Path
            chrome_exe = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")

            def _launch_chrome() -> None:
                if chrome_exe.exists():
                    subprocess.Popen([str(chrome_exe)], shell=False)

            if mode == "developer":
                self.win.minimize_other_windows(["chrome", "antigravity", "terminal", "powershell"])
                _launch_chrome()
                self.win.open_application("antigravity")
                self.win.open_application("terminal")
                return True, "Developer Mode ON: Chrome + Antigravity + Terminal"

            if mode == "recording":
                self.win.minimize_other_windows(["obs", "chrome"])
                _launch_chrome()
                self.win.open_application("obs")
                return True, "Recording Mode ON: OBS Studio + Chrome"

            if mode == "focus":
                self.win.minimize_other_windows(["chrome"])
                _launch_chrome()
                return True, "Focus Mode ON: Chrome + Desk Clock"

            if mode == "clock":
                return True, "Desk Clock ON"

            if mode == "normal":
                return True, "Normal Buddy Mode ON"

            return False, f"Unknown mode: {mode}"

        if intent.intent == "latest_download":
            import os
            from pathlib import Path
            dl = Path(os.path.expandvars(r"%USERPROFILE%\Downloads"))
            if not dl.exists():
                return False, "Downloads folder not found."
            files = [p for p in dl.iterdir() if p.is_file()]
            if not files:
                return False, "Downloads folder is empty."
            newest = max(files, key=lambda p: p.stat().st_mtime)
            os.startfile(str(newest))
            return True, f"Opened latest download: {newest.name}"

        return False, f"SystemAgent does not handle intent '{intent.intent}'."
