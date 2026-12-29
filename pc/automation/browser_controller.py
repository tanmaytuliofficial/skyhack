"""Skydive-style BrowserController — visibly glides cursor to Chrome address bar, clicks, types, hits Enter."""

from __future__ import annotations

import re
import subprocess
import time
import urllib.parse
from pathlib import Path

from pc.automation.vision_grounding import VisionGrounder
from pc.automation.windows_controller import WindowsController

CHROME_PATH = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")


class BrowserController:
    def __init__(self, win: WindowsController | None = None, vision: VisionGrounder | None = None) -> None:
        self.win = win or WindowsController()
        self.vision = vision or VisionGrounder()

    def _focus_or_launch_chrome(self) -> tuple[int, int, int, int] | None:
        ok, _ = self.win.focus_window("Google Chrome")
        if not ok and CHROME_PATH.exists():
            subprocess.Popen([str(CHROME_PATH)], shell=False)
            for _ in range(12):
                time.sleep(0.25)
                if self.win.focus_window("Google Chrome")[0]:
                    break
        time.sleep(0.18)
        return self.win.get_window_rect("Google Chrome")

    def _is_chrome_foreground(self) -> bool:
        return "google chrome" in self.win.get_foreground_title().lower()

    def open_chrome_profile(self, profile_dir: str = "Default", url: str = "") -> tuple[bool, str]:
        """Launch or focus Chrome with the chosen profile."""
        if not CHROME_PATH.exists():
            return False, "Chrome executable not found."
        args = [str(CHROME_PATH), f"--profile-directory={profile_dir}"]
        if url:
            args.append(url)
        subprocess.Popen(args, shell=False)
        for _ in range(10):
            time.sleep(0.2)
            if self.win.focus_window("Google Chrome")[0]:
                break
        return True, f"Opened Chrome ({profile_dir})."

    def _type_and_go(self, text_to_type: str, new_tab: bool = False) -> tuple[bool, str]:
        rect = self._focus_or_launch_chrome()
        if rect is None or not self._is_chrome_foreground():
            # NEVER type into Antigravity / another app! Open directly in Chrome instead.
            if CHROME_PATH.exists():
                target = text_to_type
                if not target.startswith(("http://", "https://")):
                    if " " in target or "." not in target:
                        target = f"https://www.google.com/search?q={urllib.parse.quote_plus(target)}"
                    else:
                        target = f"https://{target}"
                subprocess.Popen([str(CHROME_PATH), target], shell=False)
                return True, f"Opened safely in Chrome: {text_to_type}"
            return False, "Could not focus Chrome window — aborted typing to protect other apps."

        left, top, right, bottom = rect
        if new_tab:
            self.win.press_hotkey("ctrl+t")
            time.sleep(0.08)

        if not self._is_chrome_foreground():
            return False, "Chrome lost focus — aborted typing to protect other apps."

        # Fast, DPI-proof & Unicode-safe Chrome navigation — preserves user's clipboard for 'paste'!
        self.win.press_hotkey("ctrl+l")
        time.sleep(0.04)
        prev_clip = self.win.read_clipboard_text()
        if self.win.write_clipboard_text(text_to_type):
            self.win.press_hotkey("ctrl+v")
            time.sleep(0.06)
            if prev_clip and prev_clip != text_to_type:
                self.win.write_clipboard_text(prev_clip)
        else:
            self.win.human_type(text_to_type, char_delay=0.008)
        time.sleep(0.03)
        self.win.press_hotkey("enter")
        mode_txt = "new tab" if new_tab else "same tab"
        return True, f"Navigated ({mode_txt}) in Chrome to: {text_to_type}"

    def _switch_to_existing_tab(self, keyword: str) -> bool:
        """Use Chrome's built-in Tab Search (Ctrl+Shift+A) to switch to an already-open tab without reloading or duplicating!"""
        rect = self._focus_or_launch_chrome()
        if rect is None or not self._is_chrome_foreground():
            return False
        kw = keyword.lower().strip()
        if kw in self.win.get_foreground_title().lower():
            return True
        # Check if any separate Chrome window already has the keyword active
        for w in self.win.list_windows():
            t = w["title"].lower()
            if "google chrome" in t and kw in t:
                ok, _ = self.win.focus_window(w["title"])
                if ok:
                    return True
        # Use Chrome's instant Tab Search popup (Ctrl+Shift+A)
        prev_clip = self.win.read_clipboard_text()
        self.win.press_hotkey("ctrl+shift+a")
        time.sleep(0.18)
        if self.win.write_clipboard_text(kw):
            self.win.press_hotkey("ctrl+v")
        else:
            self.win.human_type(kw, char_delay=0.01)
        time.sleep(0.22)
        self.win.press_hotkey("enter")
        time.sleep(0.20)
        if prev_clip and prev_clip != kw:
            self.win.write_clipboard_text(prev_clip)
        return kw in self.win.get_foreground_title().lower()

    def open_url(self, url: str, new_tab: bool = False) -> tuple[bool, str]:
        clean = url.strip()
        if not clean:
            return False, "Empty URL."
        # Smart tab reuse: switch to ALREADY-OPEN WhatsApp / Gmail / YouTube tab instead of opening a duplicate!
        low = clean.lower()
        if not new_tab:
            for domain_key, title_kw, label in (
                ("web.whatsapp.com", "whatsapp", "WhatsApp Web"),
                ("mail.google.com", "gmail", "Gmail"),
                ("youtube.com", "youtube", "YouTube"),
            ):
                if domain_key in low and self._switch_to_existing_tab(title_kw):
                    return True, f"Switched to existing {label} tab."
        return self._type_and_go(clean, new_tab=new_tab)

    def _whatsapp_active(self) -> tuple[tuple[int, int, int, int] | None, str]:
        """Focus Chrome and switch to an existing WhatsApp Web tab (never duplicate if already open!)."""
        rect = self._focus_or_launch_chrome()
        if rect is None:
            return None, "Could not locate Chrome window."
        if "whatsapp" not in self.win.get_foreground_title().lower():
            if not self._switch_to_existing_tab("whatsapp"):
                return None, self.win.get_foreground_title().lower()
        return self.win.get_window_rect("Google Chrome"), self.win.get_foreground_title().lower()

    def whatsapp_open_chat(self, chat_name: str) -> tuple[bool, str]:
        """Open WhatsApp Web if needed, search for chat/group name, and open the top match."""
        name = re.sub(r"[,;:.!?]+", " ", (chat_name or ""))
        name = re.sub(r"\s+", " ", name).strip()
        name = re.sub(r"\s+(?:wale|wala|ka|ki|ke)?\s*(?:group|chat)$", "", name, flags=re.I).strip()
        if not name:
            return False, "Tell me which WhatsApp chat or group to open."
        rect, title = self._whatsapp_active()
        if rect is None:
            # Auto-open WhatsApp Web and wait briefly for existing session to load
            ok, msg = self._type_and_go("https://web.whatsapp.com", new_tab=False)
            if not ok:
                return False, msg
            loaded = False
            for _ in range(12):
                time.sleep(0.5)
                if "whatsapp" in self.win.get_foreground_title().lower():
                    loaded = True
                    break
            if not loaded:
                return False, f"Opened WhatsApp Web — wait for it to finish loading, then say 'open {name} group'."
            rect = self.win.get_window_rect("Google Chrome")
            if rect is None:
                return False, "Could not locate WhatsApp Chrome window."

        left, top, right, bottom = rect
        width = max(right - left, 500)
        height = max(bottom - top, 500)
        # 1) Focus WhatsApp Web search bar: Vision FIRST (immune to bookmarks bar/DPI!), fallback to measured box center (NOT top+150!)
        self._focus_or_launch_chrome()
        if "whatsapp" not in self.win.get_foreground_title().lower():
            return False, "WhatsApp Web tab is not focused — switch to WhatsApp Web first."

        search_clicked = False
        if self.vision.enabled:
            res = self.vision.locate("WhatsApp Web 'Search or start a new chat' rounded search input box on the left sidebar")
            if res.get("found"):
                if "whatsapp" not in self.win.get_foreground_title().lower():
                    self._focus_or_launch_chrome()
                search_clicked = self.win.smooth_click(res["x"], res["y"], duration=0.14)
        if not search_clicked:
            # Verified geometry on Chrome with bookmarks bar (search pill sits ~26% down, NOT 150px!)
            self.win.press_hotkey("ctrl+alt+/")
            time.sleep(0.08)
            sx = left + int(width * 0.175)
            sy = top + int(height * 0.262)
            self.win.smooth_click(sx, sy, duration=0.14)

        time.sleep(0.06)
        if "whatsapp" not in self.win.get_foreground_title().lower():
            self._focus_or_launch_chrome()
        if "whatsapp" not in self.win.get_foreground_title().lower():
            return False, "WhatsApp lost focus — aborted search to protect other apps."

        # Safe clear: only Ctrl+A when we actually clicked the search box (never highlight the whole page!)
        if search_clicked:
            self.win.press_hotkey("ctrl+a")
            time.sleep(0.03)
            self.win.press_hotkey("backspace")
        self.win.smart_type(name, char_delay=0.01)
        time.sleep(0.65)  # Let WhatsApp filter contacts/groups

        # 2) Click the exact matching chat row (Vision first -> down+enter fallback)
        if self.vision.enabled:
            res = self.vision.locate(f"WhatsApp chat or group row matching '{name}' directly below the search bar in the left list")
            if res.get("found"):
                if "whatsapp" not in self.win.get_foreground_title().lower():
                    self._focus_or_launch_chrome()
                if "whatsapp" in self.win.get_foreground_title().lower() and self.win.smooth_click(res["x"], res["y"], duration=0.15):
                    return True, f"Opened WhatsApp chat '{name}' (Vision {res.get('ms')}ms)."
        if "whatsapp" not in self.win.get_foreground_title().lower():
            self._focus_or_launch_chrome()
        if "whatsapp" not in self.win.get_foreground_title().lower():
            return False, "WhatsApp lost focus before opening chat."
        self.win.press_hotkey("down")
        time.sleep(0.05)
        self.win.press_hotkey("enter")
        return True, f"Opened WhatsApp chat: {name}"

    def whatsapp_draft_message(self, message: str) -> tuple[bool, str]:
        """Type a message into the active WhatsApp Web chat box WITHOUT sending (waits for explicit 'bhej de' / 'send')."""
        txt = message.strip()
        if not txt:
            return False, "What message should I write?"
        rect, title = self._whatsapp_active()
        if rect is None:
            return False, "Open WhatsApp Web and a chat first — refused to type into another app."
        left, top, right, bottom = rect
        width = max(right - left, 500)
        clicked = False
        if self.vision.enabled:
            res = self.vision.locate("WhatsApp Web bottom message input box labeled 'Type a message'")
            if res.get("found"):
                clicked = self.win.smooth_click(res["x"], res["y"], duration=0.18)
        if not clicked:
            mx = left + int(width * 0.58)
            my = bottom - 46
            self.win.smooth_click(mx, my, duration=0.16)
        time.sleep(0.05)
        if "whatsapp" not in self.win.get_foreground_title().lower():
            return False, "WhatsApp lost focus — aborted typing to protect other apps."
        self.win.smart_type(txt, char_delay=0.01)
        return True, f"Drafted in WhatsApp (say 'bhej de' / 'send' to send): {txt}"

    def whatsapp_send(self) -> tuple[bool, str]:
        """Send the drafted message ONLY when explicitly commanded ('bhej de' / 'send')."""
        rect, _ = self._whatsapp_active()
        if rect is None:
            return False, "WhatsApp Web is not active — aborted send to protect other apps."
        self.win.press_hotkey("enter")
        return True, "Message sent on WhatsApp!"

    _RISKY_BTN_RE = re.compile(
        r"\b(pay|buy\s*now|purchase|checkout|place\s+order|confirm\s+order|transfer|send\s+money|delete\s+account|delete\s+forever|unsubscribe|submit\s+payment)\b",
        re.I,
    )
    _SEND_BTN_RE = re.compile(r"\b(send|post|publish|submit)\b", re.I)

    def execute_web_goal(
        self,
        goal: str,
        stop_check=None,
        max_steps: int = 5,
    ) -> tuple[bool, str]:
        """Universal Vision-driven web agent: understands ANY website UI and acts up to max_steps safely."""
        clean_goal = (goal or "").strip()
        if not clean_goal:
            return False, "Tell me what you want to do on this website."
        if not self.vision.enabled:
            return False, "Vision API key is required for universal website understanding."
        rect = self._focus_or_launch_chrome()
        if rect is None or not self._is_chrome_foreground():
            return False, "Could not focus Chrome — refused to click outside the browser."

        safe_keys = {"enter", "esc", "tab", "alt+left", "ctrl+f", "space", "down", "up", "backspace"}
        goal_low = clean_goal.lower()
        user_asked_send = bool(re.search(r"\b(send|bhej|post|publish|submit)\b", goal_low))
        user_asked_risky = bool(self._RISKY_BTN_RE.search(goal_low))

        history: list[str] = []
        trace_steps: list[dict[str, Any]] = []
        last_sig = ""
        no_change_streak = 0
        from pathlib import Path
        import json as _json
        from pc.automation.action_verifier import ActionVerifier
        from pc.automation.ui_tree import format_ui_digest, get_ui_snapshot, reconcile_ref

        trace_path = Path("logs") / "agent_traces.jsonl"
        trace_path.parent.mkdir(parents=True, exist_ok=True)

        def _flush_trace(ok_flag: bool, verdict: str) -> None:
            try:
                rec = {
                    "ts": round(time.time(), 3),
                    "goal": clean_goal[:160],
                    "ok": ok_flag,
                    "verdict": verdict[:220],
                    "steps": trace_steps,
                }
                with trace_path.open("a", encoding="utf-8") as tf:
                    tf.write(_json.dumps(rec) + "\n")
            except Exception:
                pass

        verifier = ActionVerifier(self.win)
        for step_idx in range(1, max(1, min(max_steps, 6)) + 1):
            if stop_check and stop_check():
                _flush_trace(False, "Stopped mid-task.")
                return False, "Stopped mid-task."
            if not self._is_chrome_foreground():
                _flush_trace(False, "Chrome lost focus.")
                return False, "Chrome lost focus — paused web agent to protect other apps."

            ui_snap = get_ui_snapshot(max_elements=80, timeout_sec=4.0)
            state_id = str(ui_snap.get("state_id", ""))
            ui_elems = ui_snap.get("elements", []) if ui_snap.get("ok") else []
            ui_digest = format_ui_digest(ui_elems, limit=42)
            before_fp = verifier.capture_fingerprint()

            plan = self.vision.plan_next_web_action(clean_goal, history=history, ui_digest=ui_digest)
            act = plan.get("action", "fail")
            ms = plan.get("ms", 0)
            label = plan.get("label", "")

            # NOCA state-bound preflight reconciliation: verify window STILL matches state_id before clicking uia_id!
            target_via = "vision"
            tx = plan.get("x")
            ty = plan.get("y")
            uid = plan.get("uia_id")
            if uid is not None and state_id and act in ("click", "type"):
                ok_ref, ref_el, ref_reason = reconcile_ref(state_id, uid)
                if ok_ref and ref_el is not None:
                    tx, ty = int(ref_el["cx"]), int(ref_el["cy"])
                    label = label or str(ref_el.get("name", ""))
                    target_via = f"UIA#{uid}"
                elif tx is None or ty is None:
                    history.append(f"Step {step_idx}: STALE_REF ({ref_reason})")
                    trace_steps.append({"step": step_idx, "act": act, "via": f"UIA#{uid}", "status": "stale_ref", "reason": ref_reason})
                    continue

            if act == "done":
                summary = plan.get("summary") or f"Done in {len(history)} step(s)."
                _flush_trace(True, summary)
                return True, summary

            if act == "confirm_required":
                msg = f"Paused before '{label or 'sensitive button'}' — say 'click {label}' to confirm."
                _flush_trace(False, msg)
                return False, msg

            if act == "fail":
                msg = plan.get("reason") or "Could not complete that on this page."
                _flush_trace(False, msg)
                return False, msg

            if act == "click":
                if tx is None or ty is None:
                    _flush_trace(False, "Could not resolve element coordinates.")
                    return False, "Could not resolve element coordinates."
                if self._RISKY_BTN_RE.search(label) and not user_asked_risky:
                    msg = f"Paused before '{label}' (sensitive action) — confirm explicitly if you want me to click it."
                    _flush_trace(False, msg)
                    return False, msg
                if self._SEND_BTN_RE.search(label) and not user_asked_send:
                    msg = f"Stopped before '{label}' — review it and say 'click {label}' / 'bhej de' to confirm."
                    _flush_trace(False, msg)
                    return False, msg
                sig = f"click:{tx // 18}:{ty // 18}"
                if sig == last_sig:
                    msg = f"Stopped to avoid repeating click on '{label}' — try a more specific instruction."
                    _flush_trace(False, msg)
                    return False, msg
                last_sig = sig
                if not self.win.smooth_click(tx, ty, duration=0.18):
                    _flush_trace(False, "Manual mouse movement detected.")
                    return False, "Aborted — manual mouse movement detected."
                check = verifier.wait_for_change(before_fp, timeout_sec=1.35)
                note = "CHANGED" if check["changed"] else "NO_VISIBLE_CHANGE"
                no_change_streak = 0 if check["changed"] else (no_change_streak + 1)
                history.append(f"Step {step_idx}: clicked '{label or 'element'}' via {target_via} ({ms}ms) -> {note}")
                trace_steps.append({"step": step_idx, "act": "click", "label": label[:40], "via": target_via, "state_id": state_id, "ms": ms, "changed": check["changed"], "diff": check["diff_ratio"]})
                if no_change_streak >= 2:
                    msg = f"Stopped after 2 clicks caused no visible change (last: '{label}')."
                    _flush_trace(False, msg)
                    return False, msg
                continue

            if act == "type":
                txt = plan.get("text", "")
                if not txt:
                    _flush_trace(False, "Empty text to type.")
                    return False, "Web agent returned empty text to type."
                if tx is None or ty is None:
                    _flush_trace(False, "Could not resolve input box coordinates.")
                    return False, "Could not resolve input box coordinates."
                if not self.win.smooth_click(tx, ty, duration=0.18):
                    _flush_trace(False, "Manual mouse movement detected.")
                    return False, "Aborted — manual mouse movement detected."
                time.sleep(0.06)
                self.win.press_hotkey("ctrl+a")
                time.sleep(0.03)
                self.win.smart_type(txt, char_delay=0.008)
                if plan.get("press_enter"):
                    time.sleep(0.05)
                    self.win.press_hotkey("enter")
                last_sig = ""
                check = verifier.wait_for_change(before_fp, timeout_sec=1.35)
                note = "CHANGED" if check["changed"] else "NO_VISIBLE_CHANGE"
                no_change_streak = 0 if check["changed"] else (no_change_streak + 1)
                history.append(f"Step {step_idx}: typed '{txt}' into '{label or 'input'}' via {target_via} ({ms}ms) -> {note}")
                trace_steps.append({"step": step_idx, "act": "type", "label": label[:40], "via": target_via, "state_id": state_id, "ms": ms, "changed": check["changed"], "diff": check["diff_ratio"]})
                continue

            if act == "scroll":
                direction = "up" if plan.get("direction") == "up" else "down"
                self.win.mouse_scroll(direction, amount=plan.get("amount", 6))
                last_sig = ""
                no_change_streak = 0
                check = verifier.wait_for_change(before_fp, timeout_sec=0.8)
                note = "CHANGED" if check["changed"] else "NO_VISIBLE_CHANGE"
                history.append(f"Step {step_idx}: scrolled {direction} -> {note}")
                trace_steps.append({"step": step_idx, "act": "scroll", "direction": direction, "changed": check["changed"], "diff": check["diff_ratio"]})
                continue

            if act == "hotkey":
                key = plan.get("key", "")
                if key not in safe_keys:
                    return False, f"Blocked unsupported key '{key}' in web agent."
                self.win.press_hotkey(key)
                last_sig = ""
                history.append(f"Step {step_idx}: pressed {key}")
                time.sleep(0.45)
                continue

            return False, f"Unsupported web-agent action: {act}"

        return True, f"Ran {len(history)} step(s): {history[-1] if history else clean_goal}"

    def search_web(self, query: str, new_tab: bool = False) -> tuple[bool, str]:
        q = query.strip()
        if not q:
            return False, "Empty search query."
        return self._type_and_go(q, new_tab=new_tab)

    def _resolve_youtube_watch_url(self, query: str) -> str | None:
        """Fetch YouTube search HTML and return the top real watch?v=... URL in ~300ms (zero blind pixel clicks!)."""
        import ssl
        import httpx
        import truststore
        url = f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(query)}"
        try:
            ctx = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            with httpx.Client(verify=ctx, timeout=4.0, follow_redirects=True) as client:
                r = client.get(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"})
            if r.status_code != 200:
                return None
            # Prefer real videoRenderer entries (skips ads & shelf headers)
            m = re.search(r'"videoRenderer"\s*:\s*\{\s*"videoId"\s*:\s*"([A-Za-z0-9_-]{11})"', r.text)
            if not m:
                m = re.search(r'"videoId"\s*:\s*"([A-Za-z0-9_-]{11})"', r.text)
            if m:
                return f"https://www.youtube.com/watch?v={m.group(1)}"
        except Exception:
            return None
        return None

    def search_youtube(self, query: str, new_tab: bool = False, autoplay: bool = False) -> tuple[bool, str]:
        q = query.strip(" .,!?;:")
        if not q:
            return self.open_url("https://www.youtube.com", new_tab=new_tab)

        target_url = f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(q)}"
        label = f"Searched YouTube: {q}"
        if autoplay:
            watch_url = self._resolve_youtube_watch_url(q)
            if watch_url:
                target_url = watch_url
                label = f"Playing on YouTube: {q}"

        # Reuse an ALREADY-OPEN YouTube tab cleanly via Tab Search, then navigate via address bar (never blind pixel clicks!)
        if not new_tab:
            self._switch_to_existing_tab("youtube")
        ok, msg = self._type_and_go(target_url, new_tab=new_tab)
        return (ok, label) if ok else (ok, msg)

    def click_first_video(self) -> tuple[bool, str]:
        return self.click_video_number(1)

    def click_video_number(self, index: int = 1) -> tuple[bool, str]:
        """Use Gemini Vision first to click the exact video thumbnail; fallback to 3-column grid."""
        rect = self._focus_or_launch_chrome()
        if rect is None:
            return False, "Could not locate Chrome window."
        idx = max(1, min(int(index), 3))
        if self.vision.enabled:
            res = self.vision.locate(f"YouTube video thumbnail #{idx} in the main grid (left to right)")
            if res.get("found"):
                if not self.win.smooth_click(res["x"], res["y"], duration=0.38):
                    return False, "Aborted — manual mouse movement detected."
                return True, f"Vision clicked video #{idx} ({res.get('ms')}ms)."
        left, top, right, bottom = rect
        width = max(right - left, 400)
        height = max(bottom - top, 400)
        x_ratios = {1: 0.22, 2: 0.52, 3: 0.81}
        vx = left + int(width * x_ratios[idx])
        vy = top + int(height * 0.48)
        if not self.win.smooth_click(vx, vy, duration=0.45):
            return False, "Aborted — manual mouse movement detected."
        return True, f"Clicked video #{idx} in Chrome."

    def scroll_page(self, direction: str = "down") -> tuple[bool, str]:
        rect = self._focus_or_launch_chrome()
        if rect is None:
            return False, "Could not locate Chrome window."
        left, top, right, bottom = rect
        cx = left + int((right - left) * 0.5)
        cy = top + int((bottom - top) * 0.55)
        self.win.smooth_move_to(cx, cy, duration=0.10, steps=8)
        self.win.mouse_scroll(direction, amount=7)
        return True, f"Scrolled {direction} in Chrome."

    def find_and_click(self, label: str) -> tuple[bool, str]:
        """NOCA-pattern hybrid click: Windows UI Automation tree FIRST (0 API cost, exact pixel center) -> Vision fallback -> Ctrl+F."""
        txt = label.strip(" .,!?;:")
        if not txt:
            return False, "Empty button text."
        if not self._focus_or_launch_chrome():
            return False, "Could not locate Chrome window."

        from pc.automation.action_verifier import ActionVerifier
        from pc.automation.ui_tree import find_element, get_ui_snapshot, reconcile_ref

        verifier = ActionVerifier(self.win)
        snap = get_ui_snapshot(max_elements=100)
        el, score = find_element(txt, elements=snap.get("elements", []) if snap.get("ok") else [], min_score=0.68)
        if el is not None and snap.get("state_id"):
            ok_ref, ref_el, _ = reconcile_ref(snap["state_id"], int(el["id"]))
            if ok_ref and ref_el is not None:
                before_fp = verifier.capture_fingerprint()
                if not self.win.smooth_click(int(ref_el["cx"]), int(ref_el["cy"]), duration=0.22):
                    return False, "Aborted — manual mouse movement detected."
                check = verifier.wait_for_change(before_fp, timeout_sec=0.9)
                vtag = "verified" if check["changed"] else "clicked"
                return True, f"UIA {vtag} '{ref_el['name']}' ({ref_el['role']}, match {int(score * 100)}%)."

        if self.vision.enabled:
            res = self.vision.locate(txt)
            if res.get("found"):
                before_fp = verifier.capture_fingerprint()
                if not self.win.smooth_click(res["x"], res["y"], duration=0.38):
                    return False, "Aborted — manual mouse movement detected."
                check = verifier.wait_for_change(before_fp, timeout_sec=0.9)
                vtag = "verified" if check["changed"] else "clicked"
                return True, f"Vision {vtag} '{res.get('label', txt)}' ({res.get('ms')}ms)."
        self.win.press_hotkey("ctrl+f")
        time.sleep(0.08)
        self.win.smart_type(txt, char_delay=0.008)
        time.sleep(0.14)
        self.win.press_hotkey("esc")
        time.sleep(0.06)
        self.win.press_hotkey("enter")
        return True, f"Clicked '{txt}' in Chrome."

    def compose_email(self) -> tuple[bool, str]:
        """Use existing Compose/Gmail tab with Gemini Vision; only open a new Compose tab if not open."""
        rect = self._focus_or_launch_chrome()
        if rect is None:
            return False, "Could not locate Chrome window."
        wins = self.win.list_windows()
        chrome_title = next((w["title"] for w in wins if "Google Chrome" in w["title"]), "")
        low_title = chrome_title.lower()
        if "compose" in low_title:
            if self.vision.enabled:
                res = self.vision.locate("Gmail Compose Recipients / To input field")
                if res.get("found"):
                    self.win.smooth_click(res["x"], res["y"], duration=0.3)
                    return True, f"Vision focused Recipients ({res.get('ms')}ms)."
            left, top, _, _ = rect
            self.win.smooth_click(left + 160, top + 205, duration=0.3)
            return True, "Already on Compose Mail — focused Recipients field."
        if any(k in low_title for k in ("gmail", "inbox")):
            if self.vision.enabled:
                res = self.vision.locate("blue Compose button in Gmail left sidebar")
                if res.get("found"):
                    if not self.win.smooth_click(res["x"], res["y"], duration=0.35):
                        return False, "Aborted — manual mouse movement detected."
                    return True, f"Vision clicked Compose ({res.get('ms')}ms)."
            left, top, _, _ = rect
            if self.win.smooth_click(left + 72, top + 208, duration=0.35):
                return True, "Clicked Compose in existing Gmail tab."
            return False, "Aborted — manual mouse movement detected."
        return self._type_and_go("https://mail.google.com/mail/?view=cm&fs=1", new_tab=False)

    def fill_email_field(self, spec: str) -> tuple[bool, str]:
        """Use Gemini Vision to glide cursor into Gmail Compose Recipients, Subject, or Body and type."""
        if ":" not in spec:
            return False, "Invalid email field format."
        field, value = spec.split(":", 1)
        field = field.strip().lower()
        value = value.strip()
        rect = self._focus_or_launch_chrome()
        if rect is None:
            return False, "Could not locate Chrome window."
        pos = None
        ms_note = ""
        if self.vision.enabled:
            desc_map = {
                "to": "Gmail Compose Recipients / To input field",
                "subject": "Gmail Compose Subject input field",
                "body": "Gmail Compose email message body area",
            }
            if field in desc_map:
                res = self.vision.locate(desc_map[field])
                if res.get("found"):
                    pos = (res["x"], res["y"])
                    ms_note = f" ({res.get('ms')}ms via Vision)"
        if pos is None:
            left, top, _, _ = rect
            coords = {
                "to": (left + 160, top + 205),
                "subject": (left + 160, top + 255),
                "body": (left + 160, top + 340),
            }
            pos = coords.get(field)
        if not pos:
            return False, f"Unknown email field: {field}"
        if not self.win.smooth_click(pos[0], pos[1], duration=0.32):
            return False, "Aborted — manual mouse movement detected."
        time.sleep(0.08)
        if field in ("subject", "body"):
            self.win.press_hotkey("ctrl+a")
            time.sleep(0.04)
            self.win.press_hotkey("backspace")
        self.win.smart_type(value, char_delay=0.018)
        if field == "to":
            time.sleep(0.08)
            self.win.press_hotkey("enter")  # Turns recipient address into a Gmail chip
        return True, f"Filled {field}: {value}{ms_note}"

    def type_text(self, text: str) -> tuple[bool, str]:
        if not text:
            return False, "Nothing to type."
        self.win.smart_type(text, char_delay=0.018)
        return True, f"Typed: {text}"

    def browser_hotkey(self, action: str) -> tuple[bool, str]:
        if not self._focus_or_launch_chrome():
            return False, "Could not locate Chrome window."
        act = action.lower().strip()
        if act == "close_other_tabs":
            return False, "Chrome has no built-in single shortcut for 'close other tabs' — say 'close tab' or right-click the tab -> Close other tabs."

        if act.startswith("find_text:"):
            q = action.split(":", 1)[1].strip()
            if not q:
                return False, "Tell me what word to find on this page."
            self.win.press_hotkey("ctrl+f")
            time.sleep(0.06)
            self.win.smart_type(q, char_delay=0.008)
            return True, f"Highlighted '{q}' on page."

        if act == "copy_url":
            self.win.press_hotkey("ctrl+l")
            time.sleep(0.04)
            self.win.press_hotkey("ctrl+c")
            time.sleep(0.06)
            url = self.win.read_clipboard_text().strip()
            return True, f"Copied URL: {url[:60]}" if url else "Copied URL to clipboard."

        mapping = {
            "new_tab": "ctrl+t",
            "close_tab": "ctrl+w",
            "reopen_tab": "ctrl+shift+t",
            "next_tab": "ctrl+tab",
            "prev_tab": "ctrl+shift+tab",
            "back": "alt+left",
            "forward": "alt+right",
            "refresh": "ctrl+r",
            "bookmark": "ctrl+d",
            "incognito": "ctrl+shift+n",
            "downloads": "ctrl+j",
            "history": "ctrl+h",
            "zoom_in": "ctrl++",
            "zoom_out": "ctrl+-",
            "reset_zoom": "ctrl+0",
            "scroll_top": "home",
            "scroll_bottom": "end",
            "fullscreen": "f11",
            "yt_forward": "l",
            "yt_rewind": "j",
            "yt_mute": "m",
            "yt_captions": "c",
            "yt_theater": "t",
            "yt_mini": "i",
            "yt_speed_up": "shift+.",
            "yt_slow_down": "shift+,",
            "enter": "enter",
        }
        combo = mapping.get(act)
        if not combo:
            if "+" in act or act in ("enter", "esc", "tab", "space", "backspace", "f11"):
                combo = act
            else:
                return False, f"Unsupported browser action: '{action}'."
        self.win.press_hotkey(combo)
        return True, f"Pressed {combo} in Chrome."
