"""OPTIONAL cloud AI provider (supports free-quota Groq API when explicitly configured in .env)."""

from __future__ import annotations

import json
import re
import ssl
import time

import httpx
import truststore

from pc.ai.base_provider import BaseAIProvider
from pc.ai.intent_parser import parse_intent_local
from shared.schemas import IntentSchema


class OptionalCloudProvider(BaseAIProvider):
    """Triple-hybrid AI router: Groq -> NVIDIA NIM -> Gemini Flash (all with 429 cooldown)."""

    name = "optional_cloud"

    def __init__(
        self,
        provider: str = "none",
        api_key: str = "",
        model: str = "",
        gemini_api_key: str = "",
        nvidia_api_key: str = "",
        nvidia_model: str = "",
    ) -> None:
        self.provider = provider.lower().strip()
        self.api_key = api_key.strip()
        self.gemini_api_key = gemini_api_key.strip()
        self.nvidia_api_key = nvidia_api_key.strip()
        # Live-verified NIM order: qwen/qwen4-35b-a3b = 1131ms (2.6x faster than nemotron-3.5-lightning!)
        self.nvidia_models = [
            "qwen/qwen4-35b-a3b",
            nvidia_model.strip() or "nvidia/nemotron-3.5-lightning-30b-a3b",
        ]
        self._gemini_models = [
            "gemini-flash-lite-latest",
            "gemini-3.5-flash-lite",
            "gemini-3.1-flash-lite",
            "gemini-flash-latest",
        ]
        self.model = model.strip() or "qwen/qwen3.8-27b"
        # Measured live: qwen/qwen3.8-27b = 161ms (3x faster than gpt-oss-20b, 14x faster than Gemini!)
        self._fast_models = ["qwen/qwen3.8-27b", "openai/gpt-oss-20b", "openai/gpt-oss-120b"]
        self._fallback_models = []
        for _m in ("qwen/qwen3.8-27b", self.model, "openai/gpt-oss-20b", "openai/gpt-oss-120b"):
            if _m and _m not in self._fallback_models:
                self._fallback_models.append(_m)
        self._cooldown_until: dict[str, float] = {}
        self._ssl_ctx = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self._http = httpx.Client(
            verify=self._ssl_ctx,
            timeout=8.0,
            limits=httpx.Limits(max_keepalive_connections=6, max_connections=10),
        )
        self._nim_http = httpx.Client(
            verify=self._ssl_ctx,
            timeout=12.0,
            limits=httpx.Limits(max_keepalive_connections=4, max_connections=6),
        )
        self._client = None

    def _get_client(self):
        if self._client is None:
            from groq import Groq

            self._client = Groq(
                api_key=self.api_key,
                http_client=self._http,
                max_retries=0,
            )
        return self._client

    def _call_gemini(self, messages: list[dict], max_tokens: int = 350) -> str | None:
        if not self.gemini_api_key:
            return None
        sys_parts = [m["content"] for m in messages if m.get("role") == "system"]
        user_parts = [m["content"] for m in messages if m.get("role") != "system"]
        prompt = ("\n".join(sys_parts) + "\n\n" if sys_parts else "") + "\n".join(user_parts)
        for model in self._gemini_models:
            if time.time() < self._cooldown_until.get(model, 0.0):
                continue
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={self.gemini_api_key}"
            body = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.2, "maxOutputTokens": max_tokens},
            }
            try:
                resp = self._http.post(url, json=body)
                if resp.status_code == 200:
                    parts = resp.json().get("candidates", [{}])[0].get("content", {}).get("parts", [])
                    text = "".join(p.get("text", "") for p in parts).strip()
                    if text:
                        return text
                elif resp.status_code == 429:
                    low = resp.text.lower()
                    self._cooldown_until[model] = time.time() + (900.0 if ("per day" in low or "quota" in low) else 120.0)
            except Exception:
                continue
        return None

    def _call_nvidia(self, messages: list[dict], max_tokens: int = 450) -> str | None:
        if not self.nvidia_api_key:
            return None
        headers = {"Authorization": f"Bearer {self.nvidia_api_key}"}
        for model in self.nvidia_models:
            if not model or time.time() < self._cooldown_until.get(model, 0.0):
                continue
            try:
                resp = self._nim_http.post(
                    "https://integrate.api.nvidia.com/v1/chat/completions",
                    headers=headers,
                    json={"model": model, "messages": messages, "max_tokens": max(max_tokens, 600)},
                )
                if resp.status_code == 200:
                    text = (resp.json().get("choices", [{}])[0].get("message", {}).get("content") or "").strip()
                    if text:
                        return text
                elif resp.status_code == 429:
                    self._cooldown_until[model] = time.time() + 120.0
                elif resp.status_code in (404, 503):
                    self._cooldown_until[model] = time.time() + 180.0
            except Exception:
                continue
        return None

    def _call_groq(self, messages: list[dict], max_tokens: int = 350, temperature: float | None = None) -> str | None:
        if self.provider == "groq" and self.api_key:
            client = self._get_client()
            tried: set[str] = set()
            now = time.time()
            for m in self._fallback_models:
                if not m or m in tried or now < self._cooldown_until.get(m, 0.0):
                    continue
                tried.add(m)
                try:
                    kwargs: dict = {"model": m, "messages": messages, "max_tokens": max_tokens}
                    if temperature is not None:
                        kwargs["temperature"] = temperature
                    if m.startswith("openai/gpt-oss"):
                        kwargs["reasoning_effort"] = "low"
                    resp = client.chat.completions.create(**kwargs)
                    text = (resp.choices[0].message.content or "").strip()
                    if text:
                        return text
                except Exception as exc:
                    err = str(exc).lower()
                    if "429" in err or "rate limit" in err or "rate_limit" in err:
                        self._cooldown_until[m] = time.time() + (900.0 if ("per day" in err or "rpd" in err) else 120.0)
                    continue
        # Backup #1: NVIDIA NIM (steady free RPM, zero Groq daily cap!)
        nim = self._call_nvidia(messages, max_tokens=max_tokens)
        if nim:
            return nim
        # Backup #2: Gemini Flash
        return self._call_gemini(messages, max_tokens=max_tokens)

    @property
    def configured(self) -> bool:
        return (self.provider == "groq" and bool(self.api_key)) or bool(self.nvidia_api_key) or bool(self.gemini_api_key)

    async def parse_intent(
        self,
        text: str,
        active_window: str = "",
        open_windows: list[str] | None = None,
        use_local_fastpath: bool = True,
    ) -> IntentSchema:
        # Fast-path deterministic parser first for zero-latency obvious commands
        local = parse_intent_local(text)
        if use_local_fastpath and (local.intent != "general_query" or not self.configured):
            return local
        if not self.configured:
            return local

        # Use Triple-Hybrid AI (Groq -> NVIDIA NIM -> Gemini) with live desktop context
        screen_ctx = f"Active window: {active_window}\n" if active_window else ""
        if open_windows:
            screen_ctx += "Open windows: " + "; ".join(open_windows[:8]) + "\n"
        prompt = (
            "You are Buddy by HackLab's smart intent router.\n"
            f"{screen_ctx}"
            "Fix common speech mishearings ('empty gravity'->'antigravity', 'vs code'->'vscode', 'close dab'->'close tab').\n"
            "Known web apps: email/mail/inbox/gmail->mail.google.com, yt->youtube.com, insta->instagram.com, github->github.com, whatsapp->web.whatsapp.com.\n"
            "Classify this natural desktop request into ONLY valid JSON matching:\n"
            '{"intent":"open_application|focus_window|open_url|search_web|search_youtube|click_video_number|scroll_page|find_and_click|compose_email|fill_email_field|whatsapp_open_chat|whatsapp_draft|whatsapp_send|web_act|type_text|browser_hotkey|media_control|edit_key|set_mode|capture_screenshot|analyze_screen|latest_download|system_status|open_folder|list_files|create_folder|memory_recall|memory_note|stop_all|general_query",'
            '"target":"<exact url, app name, window title, chat/group name, draft message, web goal description, 1/2/3, down/up, button text, to:email / subject:text / body:text, media key, edit key, mode name, or query>",'
            '"risk":"low|medium|high","requires_confirmation":false,'
            '"agent":"system_agent|browser_agent|file_agent|memory_agent"}\n'
            "Rules: If user wants to go to a web app (like Email/Gmail/YouTube/GitHub/WhatsApp), use open_url (NOT focus_window!). "
            "If user wants to interact with buttons, menus, filters, settings, notifications, forms, DMs, cart, profile, likes, dark mode/light mode, or ANY UI element on the currently open website (Instagram, LinkedIn, GitHub, Amazon, Notion, X, Slack, Discord, ANY site), use web_act with the full goal description as target! "
            "set_mode is ONLY for PC workspace modes (developer, recording, focus, clock, normal) — never dark mode/light mode. "
            "If user wants to open a WhatsApp group/chat, use whatsapp_open_chat with the chat/group name. "
            "If user wants to write/draft a WhatsApp message, use whatsapp_draft (NEVER whatsapp_send!). "
            "Only use whatsapp_send if user explicitly says 'send' / 'bhej de' / 'send kar de'. "
            "If user asks to compose/draft a new email, use compose_email. "
            "NEVER return focus_window with a multi-action sentence. NEVER return open_url with an empty target. "
            "If it's a casual question or conversation, return general_query.\n"
            f"User command: {text}"
        )
        raw = self._call_groq([{"role": "user", "content": prompt}], max_tokens=180, temperature=0.0)
        if raw:
            m = re.search(r"\{.*\}", raw, re.DOTALL)
            if m:
                try:
                    return IntentSchema.model_validate(json.loads(m.group(0)))
                except Exception:
                    pass
        return local

    async def plan_steps(
        self,
        text: str,
        active_window: str = "",
        open_windows: list[str] | None = None,
    ) -> list[IntentSchema]:
        """Autonomous Skydive-beating planner: decompose any natural Hinglish/English goal into 1-4 safe IntentSchema steps."""
        if not self.configured:
            return []
        allowed = {
            "open_application", "focus_window", "open_url", "search_web", "search_youtube",
            "click_video_number", "scroll_page", "find_and_click", "compose_email",
            "fill_email_field", "whatsapp_open_chat", "whatsapp_draft", "whatsapp_send",
            "web_act", "type_text", "browser_hotkey", "media_control", "edit_key",
            "set_mode", "capture_screenshot", "latest_download", "system_status",
            "minimize_window", "maximize_window",
        }
        screen_ctx = f"Active window: {active_window}\n" if active_window else ""
        if open_windows:
            screen_ctx += "Open windows: " + "; ".join(open_windows[:8]) + "\n"
        prompt = (
            "You are Buddy by HackLab's autonomous multi-step planner.\n"
            f"{screen_ctx}"
            "Convert the user's natural English/Hinglish goal into a JSON array of 1 to 4 sequential safe desktop steps.\n"
            f"Allowed intents ONLY: {', '.join(sorted(allowed))}.\n"
            "Rules:\n"
            "- Output ONLY a JSON array, no prose, no markdown.\n"
            "- Web apps (email/gmail/inbox->mail.google.com, youtube/yt->youtube.com, insta->instagram.com, github->github.com, whatsapp->web.whatsapp.com) MUST use open_url.\n"
            "- For 'open YouTube and search X', use search_youtube with target=X (just 1 step!).\n"
            "- For 'go to email and compose', use open_url(mail.google.com) then compose_email.\n"
            "- For WhatsApp multi-step ('open whatsapp, go to HackLab group, write message hi'), use open_url(web.whatsapp.com), whatsapp_open_chat(HackLab), whatsapp_draft(hi). NEVER auto-add whatsapp_send unless user explicitly says send / bhej de.\n"
            "- For interacting with ANY other website's UI (settings, notifications, filters, cart, dark mode, buttons, forms), use open_url (if site isn't open) followed by web_act(goal).\n"
            "- Never invent shell commands. Never return empty target for open_url/search_web/search_youtube.\n"
            'Example: [{"intent":"open_url","target":"mail.google.com","risk":"low","requires_confirmation":false,"agent":"browser_agent"},{"intent":"compose_email","target":"","risk":"low","requires_confirmation":false,"agent":"browser_agent"}]\n'
            f"Goal: {text}"
        )
        raw = self._call_groq([{"role": "user", "content": prompt}], max_tokens=360, temperature=0.0)
        if not raw:
            return []
        m = re.search(r"\[.*\]", raw, re.DOTALL)
        if not m:
            return []
        try:
            items = json.loads(m.group(0))
            if not isinstance(items, list):
                return []
            steps: list[IntentSchema] = []
            for it in items[:4]:
                if not isinstance(it, dict):
                    continue
                sc = IntentSchema.model_validate(it)
                if sc.intent in allowed:
                    if sc.intent in ("open_url", "search_web", "search_youtube") and not sc.target.strip():
                        continue
                    steps.append(sc)
            return steps
        except Exception:
            return []

    async def respond(self, text: str, context: str = "", history: list[dict] | None = None) -> str:
        if not self.configured:
            return f"Offline mode: '{text}'."
        import datetime

        now_str = datetime.datetime.now().strftime("%A, %d %B %Y, %I:%M %p")
        sys_msg = (
            f"{context or 'You are Buddy by HackLab — a witty, warm human-like desk companion. Reply in 1 short sentence (max 15 words).'} "
            f"Current local date and time is {now_str}."
        )
        msgs: list[dict] = [{"role": "system", "content": sys_msg}]
        if history:
            for item in history[-6:]:
                role = item.get("role", "user")
                content = str(item.get("content", "")).strip()
                if role in ("user", "assistant") and content:
                    msgs.append({"role": role, "content": content})
        msgs.append({"role": "user", "content": text})
        ans = self._call_groq(msgs, max_tokens=450)
        return ans or "Could not reach AI right now."
