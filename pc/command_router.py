"""CommandRouter — parses intent, enforces SafetyGuard, dispatches to agents, logs to SQLite."""

from __future__ import annotations

import asyncio
from collections import deque
import json
import re
from typing import Any

from pc.agents.browser_agent import BrowserAgent
from pc.agents.file_agent import FileAgent
from pc.agents.memory_agent import MemoryAgent, answer_local_instant, detect_expression_command
from pc.agents.system_agent import SystemAgent
from pc.ai.base_provider import BaseAIProvider
from pc.automation.safety import SafetyGuard
from pc.memory.conversation_store import ConversationStore
from shared.schemas import IntentSchema


INTENT_AGENT_MAP: dict[str, str] = {
    "system_status": "system_agent",
    "list_windows": "system_agent",
    "focus_window": "system_agent",
    "open_application": "system_agent",
    "media_control": "system_agent",
    "edit_key": "system_agent",
    "capture_screenshot": "system_agent",
    "open_url": "browser_agent",
    "search_web": "browser_agent",
    "search_youtube": "browser_agent",
    "click_first_video": "browser_agent",
    "click_video_number": "browser_agent",
    "scroll_page": "browser_agent",
    "find_and_click": "browser_agent",
    "browser_hotkey": "browser_agent",
    "type_text": "browser_agent",
    "compose_email": "browser_agent",
    "fill_email_field": "browser_agent",
    "whatsapp_open_chat": "browser_agent",
    "whatsapp_draft": "browser_agent",
    "whatsapp_send": "browser_agent",
    "web_act": "browser_agent",
    "open_folder": "file_agent",
    "list_files": "file_agent",
    "search_files": "file_agent",
    "create_folder": "file_agent",
    "memory_recall": "memory_agent",
    "memory_note": "memory_agent",
    "general_query": "memory_agent",
    "set_mode": "system_agent",
    "summarize_clipboard": "system_agent",
    "polish_clipboard": "system_agent",
    "minimize_window": "system_agent",
    "maximize_window": "system_agent",
    "latest_download": "system_agent",
    "analyze_screen": "browser_agent",
    "draft_reply": "browser_agent",
}

_STEP_VERB_RE = re.compile(
    r"^(?:open|launch|start|search|find|play|click|press|tap|scroll|close|go|switch|focus|show|bring|type|write|compose|draft|send|read|summarize|check|take|be|look|wink|mute|unmute|pause|resume|volume|turn|developer|dev|coding|recording|record|obs|study|clock|normal|fullscreen|full\s+screen|make\s+it|set|refresh|reload|new|back|next|prev|copy|paste|undo|redo|clear|delete)\b",
    re.I,
)


def split_multistep_command(text: str) -> list[str]:
    """Split chained commands like 'Open YouTube, search lo-fi beats, play 2nd video and scroll down'."""
    raw = (text or "").strip()
    if not raw:
        return []
    # Don't split direct Q&A questions ("What is the capital of Haryana and Punjab?")
    low = raw.lower()
    if re.match(r"^(what|who|where|when|why|how|which|define|explain|tell me about)\b", low):
        return [raw]
    # Also don't split dictated text AFTER 'type' / 'write' ("go to antigravity and type hello, how are you")
    m_head_type = re.match(r"^(.+?)\s+(?:and|then)\s+(?:type|write|dictate)(?:\s+(?:there|here))?[,:\s]+(.+)$", raw, flags=re.I)
    if m_head_type:
        return [m_head_type.group(1).strip(" .,!"), f"type {m_head_type.group(2).strip()}"]
    # Pure dictation starting with type/write -> keep all commas/clauses intact!
    if re.match(r"^(?:type|write|dictate)(?:\s+(?:there|here))?[,:\s]+", raw, flags=re.I):
        return [raw]
    # Split on commas or explicit sequence connectors (Skydive-level multi-step chaining)
    _conn_verbs = (
        r"open|launch|start|search|find|play|click|press|tap|scroll|close|go|switch|focus|show|bring|"
        r"type|write|compose|draft|send|read|summarize|check|be|look|pause|resume|mute|unmute|"
        r"make|take|set|full\s*screen|turn|refresh|reload|new\s+tab|back|next|copy|paste|undo|redo|clear|delete"
    )
    parts = re.split(
        rf"\s*(?:,|;\s*|\bthen\b|\band\s+then\b|\buske\s+baad\b|\baur\s+(?=(?:{_conn_verbs})\b)|\band\s+(?=(?:{_conn_verbs})\b))\s*",
        raw,
        flags=re.I,
    )
    cleaned = [p.strip(" .,!") for p in parts if p and p.strip(" .,!")]
    if len(cleaned) <= 1:
        return [raw]
    # Only keep multi-step split if at least 2 parts look like real action steps
    action_hits = sum(1 for c in cleaned if _STEP_VERB_RE.search(c))
    if action_hits >= 2:
        return cleaned[:5]
    return [raw]


class CommandRouter:
    def __init__(
        self,
        ai: BaseAIProvider,
        safety: SafetyGuard,
        store: ConversationStore,
        system_agent: SystemAgent,
        browser_agent: BrowserAgent,
        file_agent: FileAgent,
        memory_agent: MemoryAgent,
        prefs: Any = None,
        timers: Any = None,
        workflows: Any = None,
        spotlight: Any = None,
    ) -> None:
        self.ai = ai
        self.safety = safety
        self.store = store
        self.prefs = prefs
        self.timers = timers
        self.workflows = workflows
        self.spotlight = spotlight
        self.agents = {
            "system_agent": system_agent,
            "browser_agent": browser_agent,
            "file_agent": file_agent,
            "memory_agent": memory_agent,
        }
        # Real rolling session context for "again", "it", "second one", and smart Undo on "no"
        self.last_command: str = ""
        self.last_intent: str = ""
        self.last_target: str = ""
        self.last_action_info: dict[str, Any] = {}
        self.awaiting_correction: dict[str, str] | None = None
        self.recent_steps: deque[dict[str, str]] = deque(maxlen=8)
        self.active_mode: str = "normal"
        self.active_chat: str = ""
        self.pending_whatsapp_draft: str = ""

    def _load_json_pref(self, key: str, default: Any) -> Any:
        if not self.prefs:
            return default
        raw = self.prefs.get(key, "")
        if not raw:
            return default
        try:
            return json.loads(raw)
        except Exception:
            return default

    def _save_correction(self, wrong: str, right: str) -> None:
        w = wrong.strip().lower()
        r = right.strip()
        if not w or not r or w == r.lower() or len(w) < 2:
            return
        if self.prefs:
            corrs = self._load_json_pref("learned_corrections", {})
            if isinstance(corrs, dict):
                corrs[w] = r
                self.prefs.set("learned_corrections", json.dumps(corrs))
            vocab = self._load_json_pref("learned_vocab", [])
            if isinstance(vocab, list) and r not in vocab:
                vocab.append(r)
                self.prefs.set("learned_vocab", json.dumps(vocab[-40:]))

    def _add_vocab(self, term: str) -> None:
        t = term.strip(" .,!?;:")
        if not t or not self.prefs:
            return
        vocab = self._load_json_pref("learned_vocab", [])
        if isinstance(vocab, list) and t not in vocab:
            vocab.append(t)
            self.prefs.set("learned_vocab", json.dumps(vocab[-40:]))

    def _undo_last_action(self) -> tuple[bool, str]:
        """Automatically reverse the last executed command when the user says 'no' / 'wrong' / 'nahi'."""
        info = self.last_action_info or {}
        li = info.get("intent", "")
        lt = info.get("target", "")
        win = self.agents["system_agent"].win
        if not li:
            return False, "Nothing to cancel yet."
        try:
            if li == "whatsapp_open_chat":
                # Focus WhatsApp Chrome tab and clear the search input cleanly
                self.agents["browser_agent"].browser._focus_or_launch_chrome()
                if "whatsapp" in win.get_foreground_title().lower():
                    win.press_hotkey("ctrl+a")
                    win.press_hotkey("backspace")
                    win.press_hotkey("esc")
                return True, f"Cancelled chat search '{lt}'."
            if li == "whatsapp_draft":
                self.agents["browser_agent"].browser._focus_or_launch_chrome()
                if "whatsapp" in win.get_foreground_title().lower():
                    win.press_hotkey("ctrl+a")
                    win.press_hotkey("backspace")
                self.pending_whatsapp_draft = ""
                return True, f"Cleared drafted message '{lt}'."
            if li in ("type_text", "fill_email_field"):
                win.press_hotkey("ctrl+z")
                return True, f"Undid last typing ('{lt[:30]}')."
            if li in ("open_url", "search_web", "search_youtube", "click_video_number", "find_and_click"):
                self.agents["browser_agent"].browser._focus_or_launch_chrome()
                if info.get("new_tab"):
                    win.press_hotkey("ctrl+w")
                    return True, f"Closed tab for '{lt}'."
                win.press_hotkey("alt+left")
                return True, f"Went back from '{lt}'."
            if li == "media_control":
                rev = {"volume_up": "volume_down", "volume_down": "volume_up", "mute": "mute", "play_pause": "play_pause"}.get(lt)
                if rev:
                    win.press_media_key(rev)
                    return True, f"Reversed {lt}."
            if li == "set_mode":
                self.active_mode = "normal"
                return True, "Reset back to normal mode."
        except Exception as exc:
            return False, f"Could not undo: {exc}"
        return True, f"Cancelled '{lt or li}'."

    def _remember_step(self, cmd: str, intent: str, target: str, message: str, new_tab: bool = False) -> None:
        if cmd and cmd.lower().strip(" .,!") not in ("again", "repeat", "do it again", "once more", "ek baar aur", "stop", "ruk", "no", "nahi", "wrong", "galat", "nope", "cancel"):
            self.last_command = cmd
            self.last_intent = intent
            self.last_target = target
            self.last_action_info = {"cmd": cmd, "intent": intent, "target": target, "new_tab": new_tab}
        self.recent_steps.append({"cmd": cmd, "intent": intent, "target": target, "msg": message[:80]})

    async def route(
        self,
        text: str,
        source: str = "hud",
        confirmed: bool = False,
        pi_online: bool = False,
        _is_repeat: bool = False,
    ) -> dict[str, Any]:
        self.store.add_message("user", text, source=source)

        # Apply learned user corrections (e.g. 'misheard' -> 'Correct Name') in 0ms!
        corrs = self._load_json_pref("learned_corrections", {})
        if isinstance(corrs, dict) and corrs:
            from pc.ai.intent_parser import apply_learned_corrections
            corrected = apply_learned_corrections(text, corrs)
            if corrected != text:
                text = corrected

        low_s = re.sub(r"[^\w\s]", "", text.lower()).strip()

        # Guard bare filler commands like "Open." or "Type." (real Whisper snippet)
        if low_s in ("open", "type", "write", "search", "click", "go to", "focus"):
            return {"ok": False, "agent": "memory_agent", "intent": {"intent": "incomplete", "target": low_s, "agent": "memory_agent", "risk": "low", "requires_confirmation": False}, "message": f"'{low_s.capitalize()}' what? Say the app, site, or text too.", "expression": "SURPRISED", "show_answer": True}

        # Contextual WhatsApp fix: Whisper sometimes hears "send" as "said" right after a draft!
        if self.pending_whatsapp_draft and low_s in ("said", "sent", "cent", "sand"):
            text = "send message"
            low_s = "send message"

        # 0ms offline Math & Unit Conversions ("15% of 2400", "45 * 18", "100 f to c", "5 kg in lbs")
        from pc.tools_local import parse_timer_command, safe_calc_or_convert
        calc_ans = safe_calc_or_convert(text)
        if calc_ans is not None:
            self.store.add_action("calculator", text, calc_ans, "ok")
            self.store.add_message("assistant", calc_ans, source="pc")
            return {"ok": True, "agent": "memory_agent", "intent": {"intent": "general_query", "target": text, "agent": "memory_agent", "risk": "low", "requires_confirmation": False}, "message": calc_ans, "expression": "COOL", "show_answer": True}

        # Real Async Timers & Reminders ("set timer for 5 minutes", "remind me in 2 min to stretch", "cancel timer")
        t_cmd = parse_timer_command(text)
        if t_cmd is not None and self.timers is not None:
            kind, secs, tlabel = t_cmd
            if kind == "cancel":
                n = self.timers.cancel_all()
                msg = f"Cancelled {n} active timer(s)." if n else "No active timers to cancel."
                return {"ok": True, "agent": "system_agent", "intent": {"intent": "timer", "target": "cancel", "agent": "system_agent", "risk": "low", "requires_confirmation": False}, "message": msg, "expression": "HAPPY", "show_answer": True}
            if kind == "status":
                msg = self.timers.status_summary()
                return {"ok": True, "agent": "system_agent", "intent": {"intent": "timer", "target": "status", "agent": "system_agent", "risk": "low", "requires_confirmation": False}, "message": msg, "expression": "COOL", "show_answer": True}
            if kind == "start":
                tm = self.timers.start_timer(secs, tlabel)
                m, s = divmod(secs, 60)
                h, m = divmod(m, 60)
                dur = f"{h}h {m}m" if h else (f"{m}m {s}s" if (m and s) else (f"{m}m" if m else f"{s}s"))
                msg = f"Timer set: {tm.label} ({dur})."
                return {"ok": True, "agent": "system_agent", "intent": {"intent": "timer", "target": dur, "agent": "system_agent", "risk": "low", "requires_confirmation": False}, "message": msg, "expression": "CLOCK", "show_answer": True}

        # Instant Daily Briefing ("my briefing", "daily briefing", "morning briefing")
        if any(k in low_s for k in ("my briefing", "daily briefing", "morning briefing", "evening briefing", "give me briefing")):
            import datetime
            now = datetime.datetime.now()
            snap = self.agents["system_agent"].telemetry.snapshot(pi_online=pi_online)
            t_info = self.timers.status_summary() if self.timers else "No active timers."
            notes = self.store.search_notes(limit=2)
            note_part = f" Latest note: {notes[0]['note'][:50]}." if notes else ""
            msg = (
                f"{now.strftime('%a %d %b, %I:%M %p')}. "
                f"PC CPU {snap.cpu_percent}%, RAM {snap.ram_percent}%, G: {snap.disk_g_free_gb}GB free. "
                f"{t_info}{note_part}"
            )
            return {"ok": True, "agent": "system_agent", "intent": {"intent": "system_status", "target": "briefing", "agent": "system_agent", "risk": "low", "requires_confirmation": False}, "message": msg, "expression": "COOL", "show_answer": True}

        # ---- Feature #4: Workflow Recorder ("Watch Me Once, Do It Forever") ----
        if self.workflows is not None:
            m_wf_rec = re.match(
                r"^(?:record|start\s+recording|start|learn|create)\s+(?:a\s+)?workflow(?:\s+called|\s+named)?\s+(.+)$",
                text.strip(" .,!"),
                flags=re.I,
            )
            if m_wf_rec:
                ok_w, msg_w = self.workflows.start_recording(m_wf_rec.group(1))
                return {"ok": ok_w, "agent": "workflow_recorder", "intent": {"intent": "workflow_record", "target": self.workflows.recording_name, "agent": "system_agent", "risk": "low", "requires_confirmation": False}, "message": msg_w, "expression": "COOL" if ok_w else "SURPRISED", "show_answer": True}

            if low_s in ("stop recording", "save workflow", "finish workflow", "done recording", "workflow save", "save this workflow", "recording save kar"):
                ok_w, msg_w, _wf = self.workflows.stop_and_save()
                return {"ok": ok_w, "agent": "workflow_recorder", "intent": {"intent": "workflow_stop", "target": "", "agent": "system_agent", "risk": "low", "requires_confirmation": False}, "message": msg_w, "expression": "HAPPY" if ok_w else "SURPRISED", "show_answer": True}

            if low_s in ("cancel recording", "discard workflow", "abort workflow", "discard recording"):
                ok_w, msg_w = self.workflows.cancel_recording()
                return {"ok": ok_w, "agent": "workflow_recorder", "intent": {"intent": "workflow_cancel", "target": "", "agent": "system_agent", "risk": "low", "requires_confirmation": False}, "message": msg_w, "expression": "IDLE", "show_answer": True}

            if low_s in ("list workflows", "my workflows", "show workflows", "saved workflows", "workflows list"):
                wfs = self.workflows.list_workflows()
                if not wfs:
                    msg_w = "No saved workflows yet. Say 'record workflow morning setup'."
                else:
                    msg_w = f"{len(wfs)} workflow(s): " + ", ".join(f"{w['name']} ({w['step_count']})" for w in wfs[:8])
                return {"ok": True, "agent": "workflow_recorder", "intent": {"intent": "workflow_list", "target": "", "agent": "system_agent", "risk": "low", "requires_confirmation": False}, "message": msg_w, "expression": "COOL", "show_answer": True}

            m_wf_del = re.match(r"^(?:delete|remove|forget)\s+workflow\s+(.+)$", text.strip(" .,!"), flags=re.I)
            if m_wf_del:
                wname = m_wf_del.group(1).strip(" .,!?")
                deleted = self.workflows.delete_workflow(wname)
                msg_w = f"Deleted workflow '{wname}'." if deleted else f"Workflow '{wname}' not found."
                return {"ok": deleted, "agent": "workflow_recorder", "intent": {"intent": "workflow_delete", "target": wname, "agent": "system_agent", "risk": "low", "requires_confirmation": False}, "message": msg_w, "expression": "HAPPY" if deleted else "SURPRISED", "show_answer": True}

            m_wf_run = re.match(r"^(?:run|replay|execute|play|do)\s+(?:my\s+)?workflow\s+(.+)$", text.strip(" .,!"), flags=re.I)
            matched_wf = self.workflows.get_workflow(m_wf_run.group(1)) if m_wf_run else None
            if not m_wf_run and not self.workflows.is_recording and len(low_s) >= 3:
                # Direct saved workflow trigger by exact name (e.g. "morning setup")
                exact_candidate = next((w for w in self.workflows.list_workflows() if w["name"] == low_s), None)
                if exact_candidate:
                    matched_wf = exact_candidate
            if m_wf_run and matched_wf is None:
                return {"ok": False, "agent": "workflow_recorder", "intent": {"intent": "workflow_run", "target": m_wf_run.group(1), "agent": "system_agent", "risk": "low", "requires_confirmation": False}, "message": f"Workflow '{m_wf_run.group(1)}' not found.", "expression": "SURPRISED", "show_answer": True}
            if matched_wf is not None and not self.workflows.is_recording:
                return {
                    "ok": True,
                    "agent": "workflow_recorder",
                    "intent": {"intent": "workflow_run", "target": matched_wf["name"], "agent": "system_agent", "risk": "low", "requires_confirmation": False},
                    "message": f"Replaying workflow '{matched_wf['name']}' ({len(matched_wf['steps'])} steps)...",
                    "workflow_name": matched_wf["name"],
                    "workflow_steps": matched_wf["steps"],
                    "expression": "COOL",
                    "show_answer": True,
                }

        # ---- Feature #5: "Show Me Where" Screen Spotlight ----
        if low_s in ("clear spotlight", "hide spotlight", "remove spotlight", "hide highlight", "clear highlight"):
            if self.spotlight is not None:
                self.spotlight.hide()
            return {"ok": True, "agent": "spotlight", "intent": {"intent": "spotlight", "target": "clear", "agent": "system_agent", "risk": "low", "requires_confirmation": False}, "message": "Spotlight cleared.", "expression": "IDLE", "show_answer": False}

        spot_explicit = False
        spot_target = ""
        m_sp_exp = re.match(
            r"^(?:show\s+me\s+where(?:\s+is|\s+the)?|highlight|point\s+(?:to|at)|spotlight|find\s+(?:the\s+)?(?:button|icon|tab|menu|link|box|field|setting))\s+(.+?)(?:\s+is)?$",
            text.strip(" .,!?"),
            flags=re.I,
        )
        m_sp_hi = re.match(r"^(.+?)\s+(?:button\s+|icon\s+|tab\s+|menu\s+)?kahan\s+hai$", text.strip(" .,!?"), flags=re.I)
        m_sp_where = re.match(r"^where(?:'s|\s+is)\s+(?:the\s+)?(.+?)(?:\s+on\s+(?:my\s+|this\s+)?(?:screen|page|window|app))?$", text.strip(" .,!?"), flags=re.I)
        if m_sp_exp:
            spot_target = m_sp_exp.group(1).strip(" .,!?")
            spot_explicit = True
        elif m_sp_hi:
            spot_target = m_sp_hi.group(1).strip(" .,!?")
            spot_explicit = True
        elif m_sp_where:
            cand = m_sp_where.group(1).strip(" .,!?")
            # Avoid stealing geography/general Q&A unless UI cue words are present
            if re.search(r"\b(button|icon|tab|menu|link|box|field|input|search|setting|settings|toggle|switch|option|bar|panel|dialog|submit|save|send|close|sign\s+in|log\s*in)\b", text.lower()):
                spot_target = cand
                spot_explicit = True
            else:
                spot_target = cand
                spot_explicit = False

        if spot_target and len(spot_target) <= 60:
            from pc.automation.ui_tree import find_element

            uia_min = 0.62 if spot_explicit else 0.72
            el, score = await asyncio.to_thread(find_element, spot_target, None, uia_min)
            if el is not None:
                lbl = f"{el['name'][:24]} · {int(score * 100)}%"
                if self.spotlight is not None:
                    self.spotlight.show_box(int(el["x"]), int(el["y"]), int(el["w"]), int(el["h"]), label=lbl, duration_ms=6500)
                msg_sp = f"Highlighted '{el['name']}' ({el['role']}, match {int(score * 100)}%)."
                self._remember_step(text, "spotlight", el["name"], msg_sp)
                return {"ok": True, "agent": "spotlight", "intent": {"intent": "spotlight", "target": el["name"], "agent": "system_agent", "risk": "low", "requires_confirmation": False}, "message": msg_sp, "expression": "COOL", "show_answer": True}
            if spot_explicit:
                # Fallback to Vision grounding for web canvas/icons not exposed in UIA
                vision = self.agents["browser_agent"].browser.vision
                loc = await asyncio.to_thread(vision.locate, spot_target)
                if loc.get("found"):
                    lbl = f"{str(loc.get('label', spot_target))[:24]} · VISION"
                    if self.spotlight is not None:
                        self.spotlight.show_point(int(loc["x"]), int(loc["y"]), label=lbl, duration_ms=6500)
                    msg_sp = f"Spotlight on '{loc.get('label', spot_target)}' ({loc.get('ms', 0)}ms)."
                    self._remember_step(text, "spotlight", spot_target, msg_sp)
                    return {"ok": True, "agent": "spotlight", "intent": {"intent": "spotlight", "target": spot_target, "agent": "system_agent", "risk": "low", "requires_confirmation": False}, "message": msg_sp, "expression": "COOL", "show_answer": True}
                return {"ok": False, "agent": "spotlight", "intent": {"intent": "spotlight", "target": spot_target, "agent": "system_agent", "risk": "low", "requires_confirmation": False}, "message": f"Could not spot '{spot_target}' on screen.", "expression": "SURPRISED", "show_answer": True}

        # Open Link in Clipboard
        if any(k in low_s for k in ("open link in clipboard", "open clipboard link", "open copied link", "open url in clipboard", "copied link khol")):
            clip = self.agents["system_agent"].win.read_clipboard_text().strip()
            m_u = re.search(r"(https?://\S+|[a-z0-9-]+(?:\.[a-z0-9-]+)+\S*)", clip, flags=re.I)
            if not m_u:
                return {"ok": False, "agent": "browser_agent", "intent": {"intent": "open_url", "target": "", "agent": "browser_agent", "risk": "low", "requires_confirmation": False}, "message": "No link found in clipboard.", "expression": "SAD", "show_answer": True}
            url = m_u.group(1)
            ok_u, msg_u = self.agents["browser_agent"].browser.open_url(url, new_tab=False)
            return {"ok": ok_u, "agent": "browser_agent", "intent": {"intent": "open_url", "target": url, "agent": "browser_agent", "risk": "low", "requires_confirmation": False}, "message": msg_u, "expression": "HAPPY" if ok_u else "ERROR", "show_answer": True}

        # Explain Clipboard (code / error / jargon -> 1 plain-English sentence!)
        if any(k in low_s for k in ("explain clipboard", "explain what i copied", "explain this code", "explain copied text")):
            clip = self.agents["system_agent"].win.read_clipboard_text().strip()
            if not clip:
                return {"ok": False, "agent": "system_agent", "intent": {"intent": "summarize_clipboard", "target": "", "agent": "system_agent", "risk": "low", "requires_confirmation": False}, "message": "Clipboard is empty — copy something first!", "expression": "SAD", "show_answer": True}
            ans = await self.ai.respond(clip[:2500], context="Explain this text, code, or error in 1 crisp plain-English sentence (max 18 words). No markdown.")
            return {"ok": True, "agent": "system_agent", "intent": {"intent": "summarize_clipboard", "target": "explain", "agent": "system_agent", "risk": "low", "requires_confirmation": False}, "message": ans, "expression": "SPEAKING", "show_answer": True}

        # Teach Buddy a contact/name permanently so Whisper hears it accurately ("remember contact Priya Sharma")
        m_learn = re.match(r"^(?:remember|add|learn|save)\s+(?:contact|name|person|group)\s+(.+)$", text.strip(" .,!"), flags=re.I)
        if m_learn:
            name_val = m_learn.group(1).strip(" .,!?;:")
            self._add_vocab(name_val)
            msg = f"Got it! I'll listen clearly for '{name_val}' from now on."
            return {"ok": True, "agent": "memory_agent", "intent": {"intent": "memory_note", "target": name_val, "agent": "memory_agent", "risk": "low", "requires_confirmation": False}, "message": msg, "expression": "HAPPY", "show_answer": True}

        # Smart Undo & Self-Correction: saying "no" / "nahi" / "wrong" / "galat" / "cancel" reverses the last command!
        if low_s in ("no", "nahi", "nahin", "nope", "wrong", "galat", "cancel", "cancel that", "undo last", "not that", "galat hai", "no cancel"):
            prev_info = dict(self.last_action_info) if self.last_action_info else {}
            ok_u, u_msg = self._undo_last_action()
            if prev_info.get("intent") in ("whatsapp_open_chat", "whatsapp_draft", "open_url", "search_web", "search_youtube"):
                self.awaiting_correction = {
                    "intent": prev_info.get("intent", ""),
                    "wrong_target": prev_info.get("target", ""),
                }
                u_msg = f"{u_msg} Say the right name or command!"
            self.store.add_action("undo_last", prev_info.get("target", ""), u_msg, "ok" if ok_u else "error")
            self.store.add_message("assistant", u_msg, source="pc")
            return {"ok": ok_u, "agent": "system_agent", "intent": {"intent": "undo_last", "target": prev_info.get("target", ""), "agent": "system_agent", "risk": "low", "requires_confirmation": False}, "message": u_msg, "expression": "SAD" if ok_u else "ERROR", "show_answer": True}

        # Follow-up correction right after "no" (e.g. user says the correct contact name -> learns correction & opens chat!)
        if self.awaiting_correction and low_s not in ("stop", "ruk", "yes", "ok", "okay", "cancel", "no"):
            pending = self.awaiting_correction
            self.awaiting_correction = None
            right_val = re.sub(r"^(?:i\s+mean|i\s+meant|no\s+|nahi\s+|actually\s+|it\s+is\s+|its\s+|open\s+chat\s+|chat\s+|search\s+)", "", text.strip(" .,!?;:"), flags=re.I).strip()
            p_intent = pending.get("intent", "")
            wrong_t = pending.get("wrong_target", "")
            if p_intent in ("whatsapp_open_chat", "whatsapp_draft") and right_val and len(right_val.split()) <= 6:
                if wrong_t:
                    self._save_correction(wrong_t, right_val)
                else:
                    self._add_vocab(right_val)
                fix_intent = IntentSchema(intent=p_intent, target=right_val, agent="browser_agent", risk="low")
                ok_f, msg_f = await self.agents["browser_agent"].execute(fix_intent)
                self._remember_step(right_val, p_intent, right_val, msg_f)
                return {
                    "ok": ok_f,
                    "agent": "browser_agent",
                    "intent": fix_intent.model_dump(),
                    "message": f"Learned '{wrong_t}' -> '{right_val}'. {msg_f}" if wrong_t else msg_f,
                    "expression": "HAPPY" if ok_f else "ERROR",
                    "show_answer": True,
                }

        # Context memory: "again" / "repeat" / "do it again" / "ek baar aur"
        if not _is_repeat and low_s in ("again", "repeat", "do it again", "once more", "one more time", "ek baar aur", "fir se", "phir se"):
            if self.last_command:
                return await self.route(self.last_command, source=source, confirmed=confirmed, pi_online=pi_online, _is_repeat=True)
            return {"ok": False, "agent": "memory_agent", "intent": {"intent": "repeat", "target": "", "agent": "memory_agent", "risk": "low", "requires_confirmation": False}, "message": "Nothing to repeat yet.", "expression": "SURPRISED", "show_answer": True}

        # Context memory: pronoun / shortcut commands ("close it", "pause it", "play it", "mute it", "fullscreen")
        if low_s in ("close it", "close this", "isko band kar"):
            text = "close tab"
            low_s = "close tab"
        elif low_s in ("pause it", "play it", "resume it", "stop it", "pause", "resume"):
            text = "pause video"
            low_s = "pause video"
        elif low_s in ("mute it", "unmute it"):
            text = "mute"
            low_s = "mute"
        elif low_s in ("louder", "make it louder"):
            text = "volume up"
            low_s = "volume up"
        elif low_s in ("quieter", "make it quieter", "lower it"):
            text = "volume down"
            low_s = "volume down"
        elif low_s in ("first one", "play first one", "1st one"):
            text = "play first video"
            low_s = "play first video"
        elif low_s in ("second one", "play second one", "2nd one"):
            text = "play second video"
            low_s = "play second video"
        elif low_s in ("third one", "play third one", "3rd one"):
            text = "play third video"
            low_s = "play third video"
        elif any(k in low_s for k in ("full screen", "fullscreen", "make it full")):
            active = ""
            try:
                wins = self.agents["system_agent"].win.list_windows()
                active = next((w["title"].lower() for w in wins if "google chrome" in w["title"].lower()), "")
            except Exception:
                pass
            key = "f" if "youtube" in active else "f11"
            fs_intent = IntentSchema(intent="browser_hotkey", target=key, agent="browser_agent", risk="low", requires_confirmation=False)
            ok, message = await self.agents["browser_agent"].execute(fs_intent)
            self._remember_step(text, "browser_hotkey", key, message)
            return {"ok": ok, "agent": "browser_agent", "intent": fs_intent.model_dump(), "message": message, "expression": "COOL" if ok else "ERROR"}

        # Stop / Ruk fast check
        if low_s in ("stop", "ruk", "ruk ja", "stop everything", "cancel", "abort"):
            self.safety.trigger_stop()
            msg = "STOP activated."
            self.store.add_action("stop_all", "", msg, "stopped")
            self.store.add_message("assistant", msg, source="pc")
            return {"ok": True, "intent": {"intent": "stop_all", "target": "", "agent": "system_agent", "risk": "low", "requires_confirmation": False}, "message": msg, "stopped": True, "expression": "ANGRY"}

        # Workspace Modes: Developer, Recording, Focus, Clock, Normal
        mode_map: list[tuple[tuple[str, ...], str, str, bool]] = [
            (("developer mode", "dev mode", "coding mode", "code mode", "developer on"), "developer", "COOL", True),
            (("recording mode", "record mode", "obs mode", "studio mode", "stream mode"), "recording", "EXECUTING", True),
            (("focus mode", "study mode", "deep work", "work mode"), "focus", "CLOCK", True),
            (("clock mode", "show clock", "desk clock", "watch mode"), "clock", "CLOCK", True),
            (("normal mode", "exit mode", "reset mode", "exit clock", "default mode"), "normal", "STANDBY", True),
        ]
        for triggers, mode_name, expr, hold in mode_map:
            if any(t in low_s for t in triggers):
                m_intent = IntentSchema(intent="set_mode", target=mode_name, agent="system_agent", risk="low", requires_confirmation=False)
                ok, message = await self.agents["system_agent"].execute(m_intent, pi_online=pi_online)
                self.active_mode = mode_name
                self._remember_step(text, "set_mode", mode_name, message)
                self.safety.log_action("set_mode", {"mode": mode_name}, ok, message)
                self.store.add_action("set_mode", mode_name, message, "ok" if ok else "error")
                self.store.add_message("assistant", message, source="pc")
                return {
                    "ok": ok,
                    "agent": "system_agent",
                    "intent": m_intent.model_dump(),
                    "message": message,
                    "expression": expr if ok else "ERROR",
                    "hold_expression": hold,
                    "mode": mode_name,
                    "show_answer": mode_name in ("developer", "recording") and ok,
                }

        # Smart Clipboard Summarizer
        if any(k in low_s for k in ("summarize clipboard", "summarise clipboard", "summarize what i copied", "read clipboard", "clipboard summary")):
            clip = self.agents["system_agent"].win.read_clipboard_text().strip()
            if not clip:
                return {"ok": False, "agent": "system_agent", "intent": {"intent": "summarize_clipboard", "target": "", "agent": "system_agent", "risk": "low", "requires_confirmation": False}, "message": "Clipboard is empty.", "expression": "SAD", "show_answer": True}
            summary = await self.ai.respond(
                clip[:2500],
                context="Summarize the copied text in 1 crisp sentence (max 16 words). Plain text, no markdown.",
            )
            self._remember_step(text, "summarize_clipboard", "", summary)
            self.store.add_action("summarize_clipboard", "", summary, "ok")
            return {"ok": True, "agent": "system_agent", "intent": {"intent": "summarize_clipboard", "target": "clipboard", "agent": "system_agent", "risk": "low", "requires_confirmation": False}, "message": summary, "expression": "SPEAKING", "show_answer": True}

        # Latest Download opener
        if any(k in low_s for k in ("latest download", "newest download", "open latest file", "last downloaded")):
            dl_intent = IntentSchema(intent="latest_download", target="", agent="system_agent", risk="low", requires_confirmation=False)
            ok, message = await self.agents["system_agent"].execute(dl_intent, pi_online=pi_online)
            self._remember_step(text, "latest_download", "", message)
            return {"ok": ok, "agent": "system_agent", "intent": dl_intent.model_dump(), "message": message, "expression": "HAPPY" if ok else "ERROR", "show_answer": True}

        # Smart Clipboard Polish / Rewrite / Translate (puts result straight back in clipboard!)
        if any(k in low_s for k in ("polish clipboard", "polish this", "fix grammar", "make this professional", "make it professional", "make it shorter", "rewrite this", "translate to hindi", "translate to english", "clipboard ko fix")):
            clip = self.agents["system_agent"].win.read_clipboard_text().strip()
            if not clip:
                return {"ok": False, "agent": "system_agent", "intent": {"intent": "polish_clipboard", "target": "", "agent": "system_agent", "risk": "low", "requires_confirmation": False}, "message": "Clipboard is empty — copy text first!", "expression": "SAD", "show_answer": True}
            if "hindi" in low_s:
                instruction = "Translate the text into natural conversational Hinglish/Hindi. Output ONLY the translation."
            elif "english" in low_s:
                instruction = "Translate the text into crisp natural English. Output ONLY the translation."
            elif "shorter" in low_s:
                instruction = "Shorten this text cleanly while keeping the meaning. Output ONLY the rewritten text."
            else:
                instruction = "Fix grammar and polish this text so it sounds clear, sharp, and natural. Output ONLY the rewritten text."
            polished = await self.ai.respond(clip[:2500], context=instruction)
            self.agents["system_agent"].win.write_clipboard_text(polished)
            self._remember_step(text, "polish_clipboard", "", polished)
            self.store.add_action("polish_clipboard", "", polished, "ok")
            return {"ok": True, "agent": "system_agent", "intent": {"intent": "polish_clipboard", "target": "clipboard", "agent": "system_agent", "risk": "low", "requires_confirmation": False}, "message": f"Copied polished text: {polished}", "expression": "COOL", "show_answer": True}

        # Smart Draft Reply from Live Screen (copies reply safely to clipboard — never auto-sends!)
        if any(k in low_s for k in ("draft a reply", "draft reply", "reply to this", "write a reply", "suggest a reply", "iska reply likh", "reply likh")):
            vision = self.agents["browser_agent"].browser.vision
            ok, reply = vision.describe_screen(
                "Read the latest incoming message or email on screen and draft 1 short natural human reply (max 18 words). Output ONLY the reply text, no quotes."
            )
            if ok and reply:
                self.agents["system_agent"].win.write_clipboard_text(reply)
                msg = f"Reply copied (say 'paste'): {reply}"
            else:
                msg = reply
            self._remember_step(text, "draft_reply", "", msg)
            self.store.add_action("draft_reply", "", msg, "ok" if ok else "error")
            self.store.add_message("assistant", msg, source="pc")
            return {
                "ok": ok,
                "agent": "vision_agent",
                "intent": {"intent": "draft_reply", "target": text, "agent": "browser_agent", "risk": "low", "requires_confirmation": False},
                "message": msg,
                "expression": "WINK" if ok else "ERROR",
                "show_answer": True,
            }

        # SkyDive-style Live Screen Reader ("what's on my screen", "read my screen", "explain this error")
        if any(
            k in low_s
            for k in (
                "whats on my screen",
                "what is on my screen",
                "read my screen",
                "see my screen",
                "summarize my screen",
                "summarise my screen",
                "explain my screen",
                "explain this screen",
                "explain this error",
                "fix this error",
                "ye error kya hai",
                "screen dekh",
                "look at my screen",
            )
        ):
            vision = self.agents["browser_agent"].browser.vision
            ok, msg = vision.describe_screen(text)
            self._remember_step(text, "analyze_screen", "", msg)
            self.store.add_action("analyze_screen", "", msg, "ok" if ok else "error")
            self.store.add_message("assistant", msg, source="pc")
            return {
                "ok": ok,
                "agent": "vision_agent",
                "intent": {"intent": "analyze_screen", "target": text, "agent": "browser_agent", "risk": "low", "requires_confirmation": False},
                "message": msg,
                "expression": "COOL" if ok else "ERROR",
                "show_answer": True,
            }

        # NOCA-style last autonomous task trace inspection ("last trace" / "why did that fail")
        if any(k in low_s for k in ("last trace", "last task trace", "agent trace", "why did that fail", "show trace")):
            from pathlib import Path

            tp = Path("logs") / "agent_traces.jsonl"
            if not tp.exists():
                return {
                    "ok": False,
                    "agent": "ui_tree",
                    "intent": {"intent": "inspect_ui", "target": "trace", "agent": "system_agent", "risk": "low", "requires_confirmation": False},
                    "message": "No autonomous task traces logged yet.",
                    "expression": "SURPRISED",
                    "show_answer": True,
                }
            lines = [ln for ln in tp.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
            if not lines:
                return {
                    "ok": False,
                    "agent": "ui_tree",
                    "intent": {"intent": "inspect_ui", "target": "trace", "agent": "system_agent", "risk": "low", "requires_confirmation": False},
                    "message": "Trace log is empty.",
                    "expression": "SURPRISED",
                    "show_answer": True,
                }
            rec = json.loads(lines[-1])
            msg = f"Last goal '{rec.get('goal', '')[:32]}': {'OK' if rec.get('ok') else 'STOP'} ({len(rec.get('steps', []))} step(s)) — {rec.get('verdict', '')[:60]}"
            return {
                "ok": True,
                "agent": "ui_tree",
                "intent": {"intent": "inspect_ui", "target": "trace", "agent": "system_agent", "risk": "low", "requires_confirmation": False},
                "message": msg,
                "expression": "COOL",
                "show_answer": True,
            }

        # NOCA-pattern Live OS Accessibility Inspector (0 API cost, reads real Windows controls!)
        if any(
            k in low_s
            for k in (
                "inspect ui",
                "list buttons",
                "what buttons",
                "show controls",
                "scan ui",
                "ui tree",
                "buttons on screen",
            )
        ):
            from pc.automation.ui_tree import get_ui_snapshot

            snap = await asyncio.to_thread(get_ui_snapshot, 50, 5.0)
            if not snap.get("ok") or not snap.get("elements"):
                msg = "No accessible controls detected in the active window."
                ok = False
            else:
                elems = snap["elements"]
                preview = ", ".join(f"{e['name']}" for e in elems[:8])
                msg = f"{len(elems)} controls in '{snap['title'][:28]}' ({snap['ms']}ms): {preview}"
                ok = True
            self._remember_step(text, "inspect_ui", snap.get("title", ""), msg)
            self.safety.log_action("inspect_ui", {"title": snap.get("title", "")}, ok, msg)
            return {
                "ok": ok,
                "agent": "ui_tree",
                "intent": {"intent": "inspect_ui", "target": snap.get("title", ""), "agent": "system_agent", "risk": "low", "requires_confirmation": False},
                "message": msg,
                "expression": "COOL" if ok else "SURPRISED",
                "show_answer": True,
            }

        # NOCA-pattern Desktop Accessibility Click inside ANY non-Chrome app ("click Save" / "click Settings")
        m_click_ui = re.match(r"^(?:click|tap|press\s+button)\s+(?:on\s+|the\s+)?(.+?)(?:\s+button)?$", text.strip(" .,!"), flags=re.I)
        if m_click_ui:
            target_lbl = m_click_ui.group(1).strip(" .,!?;:")
            fg_title = ""
            try:
                fg_title = self.agents["system_agent"].win.get_foreground_title()
            except Exception:
                pass
            if target_lbl and fg_title and "chrome" not in fg_title.lower() and not re.search(r"\b(video|youtube|tab|link)\b", target_lbl.lower()):
                from pc.automation.action_verifier import ActionVerifier
                from pc.automation.ui_tree import find_element

                el, score = await asyncio.to_thread(find_element, target_lbl, None, 0.65)
                if el is not None:
                    win = self.agents["system_agent"].win
                    verifier = ActionVerifier(win)
                    before_fp = await asyncio.to_thread(verifier.capture_fingerprint)
                    clicked = await asyncio.to_thread(win.smooth_click, int(el["cx"]), int(el["cy"]), 0.22)
                    if clicked:
                        chk = await asyncio.to_thread(verifier.wait_for_change, before_fp, 0.9)
                        vtag = "verified" if chk["changed"] else "clicked"
                        msg = f"UIA {vtag} '{el['name']}' in '{fg_title[:24]}' (match {int(score * 100)}%)."
                        self._remember_step(text, "click_ui", el["name"], msg)
                        self.safety.log_action("click_ui", {"label": el["name"], "window": fg_title[:40]}, True, msg)
                        return {
                            "ok": True,
                            "agent": "ui_tree",
                            "intent": {"intent": "click_ui", "target": el["name"], "agent": "system_agent", "risk": "low", "requires_confirmation": False},
                            "message": msg,
                            "expression": "HAPPY",
                            "show_answer": True,
                        }

        # Zero-latency screenshot & paste-screenshot commands
        low_s_raw = text.strip().lower()
        if any(k in low_s_raw for k in ("paste screenshot", "paste screen shot", "screenshot paste", "paste ss", "ss paste")):
            ss_intent = IntentSchema(intent="capture_screenshot", target="paste", agent="system_agent", risk="low", requires_confirmation=False)
            ok, message = await self.agents["system_agent"].execute(ss_intent, pi_online=pi_online)
            self.safety.log_action("capture_screenshot", {"target": "paste"}, ok, message)
            self.store.add_action("capture_screenshot", "paste", message, "ok" if ok else "error")
            self.store.add_message("assistant", message, source="pc")
            return {
                "ok": ok,
                "agent": "system_agent",
                "intent": ss_intent.model_dump(),
                "message": message,
                "expression": "COOL" if ok else "ERROR",
                "show_answer": True,
            }
        if any(k in low_s_raw for k in ("screenshot", "screen shot", "capture screen", "take ss", "ss le")):
            ss_intent = IntentSchema(intent="capture_screenshot", target="full", agent="system_agent", risk="medium", requires_confirmation=False)
            ok, message = await self.agents["system_agent"].execute(ss_intent, pi_online=pi_online)
            self.safety.log_action("capture_screenshot", {"target": "full"}, ok, message)
            self.store.add_action("capture_screenshot", "full", message, "ok" if ok else "error")
            self.store.add_message("assistant", message, source="pc")
            return {
                "ok": ok,
                "agent": "system_agent",
                "intent": ss_intent.model_dump(),
                "message": message,
                "expression": "SURPRISED" if ok else "ERROR",
                "show_answer": True,
            }

        # Zero-latency mood/expression commands (e.g. "be angry", "look sad", "wink", "show love")
        expr_cmd = detect_expression_command(text)
        if expr_cmd is not None:
            expr, msg = expr_cmd
            self.store.add_action("set_expression", expr, msg, "ok")
            self.store.add_message("assistant", msg, source="pc")
            return {
                "ok": True,
                "agent": "buddy_face",
                "intent": {"intent": "set_expression", "target": expr, "agent": "buddy_face", "risk": "low", "requires_confirmation": False},
                "message": msg,
                "expression": expr,
                "hold_expression": True,
            }

        # Zero-latency offline clock / date / greeting answers
        instant = answer_local_instant(text)
        if instant is not None:
            ans, expr = instant
            self.store.add_action("general_query", text, ans, "ok")
            self.store.add_message("assistant", ans, source="pc")
            return {
                "ok": True,
                "agent": "memory_agent",
                "intent": {"intent": "general_query", "target": text, "agent": "memory_agent", "risk": "low", "requires_confirmation": False},
                "message": ans,
                "expression": expr,
                "show_answer": True,
            }

        # Direct Q&A questions (e.g. "What is the capital of Haryana?") -> concise answer on Buddy visor!
        low_q = text.strip().lower()
        explicit_web = any(w in low_q for w in ("search ", "google ", "youtube", "open ", "browse ", "play "))
        is_direct_qa = (not explicit_web) and bool(
            re.match(r"^(what is|what's|whats|who is|who's|whos|where is|when is|when was|why is|how many|how much|how tall|how old|how far|which is|define |tell me about |explain |capital of )", low_q)
        )
        if is_direct_qa:
            qa_intent = IntentSchema(intent="general_query", target=text, agent="memory_agent", risk="low", requires_confirmation=False)
            ok, message = await self.agents["memory_agent"].execute(qa_intent)
            mood = getattr(self.agents["memory_agent"], "last_mood", "SPEAKING")
            self.safety.log_action("general_query", {"target": text}, ok, message)
            self.store.add_action("general_query", text, message, "ok" if ok else "error")
            self.store.add_message("assistant", message, source="pc")
            return {
                "ok": ok,
                "agent": "memory_agent",
                "intent": qa_intent.model_dump(),
                "message": message,
                "expression": mood if ok else "ERROR",
                "show_answer": True,
            }

        active_title = ""
        open_titles: list[str] = []
        try:
            wins = self.agents["system_agent"].win.list_windows()
            open_titles = [w["title"] for w in wins[:10]]
            active_title = open_titles[0] if open_titles else ""
        except Exception:
            pass
        try:
            intent: IntentSchema = await self.ai.parse_intent(text, active_window=active_title, open_windows=open_titles)
        except TypeError:
            try:
                intent = await self.ai.parse_intent(text, active_window=active_title)
            except TypeError:
                intent = await self.ai.parse_intent(text)

        if intent.intent == "stop_all":
            self.safety.trigger_stop()
            msg = "STOP activated. Autonomous actions halted."
            self.store.add_action("stop_all", "", msg, "stopped")
            self.store.add_message("assistant", msg, source="pc")
            return {"ok": True, "intent": intent.model_dump(), "message": msg, "stopped": True}

        if intent.intent == "empty":
            return {"ok": False, "intent": intent.model_dump(), "message": "Empty command ignored."}

        # Safety verification for registered tool intents
        if intent.intent not in ("general_query", "search_youtube"):
            check = self.safety.check_tool(
                intent.intent,
                {"app": intent.target, "path": intent.target},
                confirmed=confirmed,
            )
            if not check.allowed:
                self.safety.log_action(intent.intent, {"target": intent.target}, False, check.reason)
                return {
                    "ok": False,
                    "intent": intent.model_dump(),
                    "message": check.reason,
                    "requires_confirmation": check.requires_confirmation,
                }
        elif self.safety.stopped:
            return {"ok": False, "intent": intent.model_dump(), "message": "Emergency STOP is active."}

        # Detect explicit user request for a NEW tab; otherwise ALWAYS stay in SAME tab!
        want_new_tab = bool(re.search(r"\b(in a new tab|new tab me|in new tab|new tab)\b", text.lower()))
        if intent.intent in ("open_url", "search_web", "search_youtube"):
            intent.params = dict(intent.params or {})
            intent.params["new_tab"] = want_new_tab

        # Context-aware foreground routing (never steal focus to background WhatsApp tab!):
        is_wa_fg = "whatsapp" in active_title.lower()
        if intent.intent == "type_text" and is_wa_fg:
            intent = IntentSchema(
                intent="whatsapp_draft",
                target=intent.target,
                risk="low",
                agent="browser_agent",
            )
        elif intent.intent == "whatsapp_send" and not is_wa_fg and "whatsapp" not in text.lower():
            # LLM picked whatsapp_send while user is in Antigravity/Discord/ChatGPT/etc. -> send in active app!
            intent = IntentSchema(
                intent="edit_key",
                target="smart_send",
                risk="low",
                agent="system_agent",
            )
        elif intent.intent == "browser_hotkey" and intent.target.lower().strip() == "enter" and "chrome" not in active_title.lower() and "chrome" not in text.lower():
            # Never drag user out of Antigravity/VS Code/Terminal into Chrome just to hit Enter!
            intent = IntentSchema(
                intent="edit_key",
                target="enter",
                risk="low",
                agent="system_agent",
            )

        # Track active WhatsApp chat & pending draft (actual send safety-checks foreground inside browser_controller!)
        if intent.intent == "whatsapp_open_chat" and intent.target:
            self.active_chat = intent.target
        if intent.intent == "whatsapp_draft" and intent.target:
            self.pending_whatsapp_draft = intent.target

        # Context-aware YouTube chaining: "Open YouTube, search lo-fi beats" -> search INSIDE YouTube!
        if intent.intent == "search_web" and not re.search(r"\b(google|on google|web)\b", text.lower()):
            on_yt = (
                self.last_intent == "search_youtube"
                or "youtube" in self.last_target.lower()
                or "youtube" in active_title.lower()
            )
            if on_yt:
                intent = IntentSchema(
                    intent="search_youtube",
                    target=intent.target,
                    risk="low",
                    agent="browser_agent",
                    params=intent.params,
                )

        mapped_agent = INTENT_AGENT_MAP.get(intent.intent, intent.agent)
        agent = self.agents.get(mapped_agent, self.agents["memory_agent"])
        if agent.name == "system_agent":
            ok, message = await agent.execute(intent, pi_online=pi_online)
        elif intent.intent == "web_act" and hasattr(agent, "browser"):
            ok, message = await asyncio.to_thread(
                agent.browser.execute_web_goal,
                intent.target,
                lambda: self.safety.stopped,
                5,
            )
        else:
            ok, message = await agent.execute(intent)

        # Smart Skydive-style auto-recovery: if focus_window can't find a window, open matching site or app!
        if not ok and intent.intent == "focus_window":
            from pc.ai.intent_parser import _SITE_ALIASES
            from pc.automation.safety import APPROVED_APPS

            t_key = intent.target.lower().replace(" ", "").strip()
            if t_key in _SITE_ALIASES:
                alt = IntentSchema(intent="open_url", target=_SITE_ALIASES[t_key], agent="browser_agent", risk="low")
                ok, message = await self.agents["browser_agent"].execute(alt)
                if ok:
                    intent = alt
                    agent = self.agents["browser_agent"]
            elif t_key in APPROVED_APPS:
                alt = IntentSchema(intent="open_application", target=t_key, agent="system_agent", risk="low")
                ok, message = await self.agents["system_agent"].execute(alt, pi_online=pi_online)
                if ok:
                    intent = alt
                    agent = self.agents["system_agent"]
            else:
                # Last resort: ask AI brain (bypassing failed local regex!) to interpret what the user really meant
                try:
                    ai_alt = await self.ai.parse_intent(
                        text,
                        active_window=active_title,
                        open_windows=open_titles,
                        use_local_fastpath=False,
                    )
                    if ai_alt.intent != "focus_window" and ai_alt.intent not in ("empty", "stop_all"):
                        alt_check = self.safety.check_tool(ai_alt.intent, {"app": ai_alt.target, "path": ai_alt.target}, confirmed=confirmed)
                        if alt_check.allowed:
                            alt_agent = self.agents.get(INTENT_AGENT_MAP.get(ai_alt.intent, ai_alt.agent), self.agents["memory_agent"])
                            ok2, msg2 = (await alt_agent.execute(ai_alt, pi_online=pi_online)) if alt_agent.name == "system_agent" else (await alt_agent.execute(ai_alt))
                            if ok2:
                                ok, message, intent, agent = ok2, msg2, ai_alt, alt_agent
                except Exception:
                    pass

        if (intent.intent == "whatsapp_send" or (intent.intent == "edit_key" and intent.target == "smart_send" and is_wa_fg)) and ok:
            self.pending_whatsapp_draft = ""
        self._remember_step(
            text,
            intent.intent,
            intent.target,
            message,
            new_tab=bool((intent.params or {}).get("new_tab", False)),
        )
        self.safety.log_action(intent.intent, {"target": intent.target}, ok, message)
        self.store.add_action(intent.intent, intent.target, message, "ok" if ok else "error")
        self.store.add_message("assistant", message, source="pc")

        expr = "HAPPY" if ok else "ERROR"
        show_answer = False
        if ok and intent.intent == "general_query":
            expr = getattr(self.agents["memory_agent"], "last_mood", "HAPPY")
            show_answer = True
        elif ok and intent.intent == "system_status":
            expr = "COOL"
            show_answer = True

        return {
            "ok": ok,
            "agent": agent.name,
            "intent": intent.model_dump(),
            "message": message,
            "expression": expr,
            "show_answer": show_answer,
        }
