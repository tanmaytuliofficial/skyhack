"""Fast free-tier Gemini Flash native audio transcription with 429 cooldown."""

from __future__ import annotations

import base64
import logging
import ssl
import time

import httpx
import truststore

log = logging.getLogger("skydive.gemini_audio")


class GeminiAudioSTT:
    """Uses Gemini Flash native inlineData audio transcription (Indian English & Hinglish accurate)."""

    def __init__(self, api_key: str, primary_model: str = "gemini-flash-lite-latest") -> None:
        self.api_key = (api_key or "").strip()
        self.models = []
        for _m in (
            primary_model or "gemini-flash-lite-latest",
            "gemini-flash-lite-latest",
            "gemini-3.5-flash-lite",
            "gemini-3.1-flash-lite",
            "gemini-flash-latest",
        ):
            if _m and _m not in self.models:
                self.models.append(_m)
        self._cooldown_until: dict[str, float] = {}
        self._ssl_ctx = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self._http = httpx.Client(
            verify=self._ssl_ctx,
            timeout=9.0,
            limits=httpx.Limits(max_keepalive_connections=4, max_connections=6),
        )

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def _is_ready(self, model: str) -> bool:
        return time.time() >= self._cooldown_until.get(model, 0.0)

    def _trip_cooldown(self, model: str, err_text: str) -> None:
        low = err_text.lower()
        secs = 900.0 if ("per day" in low or "quota" in low or "rpd" in low) else 120.0
        self._cooldown_until[model] = time.time() + secs
        log.warning("Gemini model %s cooled down for %.0fs due to 429.", model, secs)

    def transcribe_audio_bytes(self, audio_bytes: bytes, mime_type: str = "audio/wav") -> str:
        if not self.configured or not audio_bytes or len(audio_bytes) < 1200:
            return ""
        b64 = base64.b64encode(bytes(audio_bytes)).decode("ascii")
        prompt = (
            "Transcribe the spoken command in English exactly as said. "
            "Context vocabulary: Buddy, Skyhack, HackLab, Antigravity, "
            "ChatGPT, YouTube, GitHub, Instagram, Gmail, PowerShell, Chrome, close tab, new tab, "
            "scroll down, scroll up, play first video, take screenshot, be angry, look sad, show love, "
            "wink, be cool, go to sleep, what is the time, capital of Haryana. "
            "Return ONLY the spoken words with no quotes or explanation. "
            "If the audio is silent, static, breathing, or unintelligible noise, return exactly: EMPTY"
        )
        body = {
            "contents": [
                {
                    "parts": [
                        {"text": prompt},
                        {"inlineData": {"mimeType": mime_type, "data": b64}},
                    ]
                }
            ],
            "generationConfig": {"temperature": 0.0, "maxOutputTokens": 120},
        }
        last_err = ""
        for model in self.models:
            if not self._is_ready(model):
                continue
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={self.api_key}"
            try:
                resp = self._http.post(url, json=body)
                if resp.status_code == 200:
                    data = resp.json()
                    parts = (
                        data.get("candidates", [{}])[0]
                        .get("content", {})
                        .get("parts", [])
                    )
                    txt = "".join(p.get("text", "") for p in parts).strip()
                    if not txt or txt.upper().strip(" .!\"'") == "EMPTY":
                        return ""
                    return txt.strip(" \"'")
                if resp.status_code == 429:
                    self._trip_cooldown(model, resp.text)
                last_err = f"HTTP {resp.status_code}: {resp.text[:160]}"
            except Exception as exc:
                last_err = str(exc)
        if last_err:
            raise RuntimeError(f"Gemini audio failed: {last_err}")
        raise RuntimeError("All Gemini audio models are currently on cooldown.")
