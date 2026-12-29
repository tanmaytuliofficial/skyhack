"""BUDDY Studio-Quality Natural Voice Engine + Instant Stop.

3-tier natural voice waterfall:
1. Google Gemini 3.8 Flash Lite TTS (`Charon` — warm, crisp JARVIS-style human neural voice, WAV).
2. Google Translate `en-IN` MP3 (~275ms fast natural human voice, zero API key required).
3. Offline Windows SAPI fallback (only if internet is completely down).

Audio plays natively via Windows `winmm.dll` `mciSendStringW` (zero extra audio libs, instant cancel!).
"""

from __future__ import annotations

import atexit
import base64
import ctypes
import io
import re
import ssl
import subprocess
import threading
import time
import wave
from pathlib import Path
from typing import Callable

import httpx
import truststore

_GEMINI_TTS_MODEL = "gemini-3.8-flash-lite-tts"
_GEMINI_VOICE = "Charon"
_TAG_RE = re.compile(r"\[(?:MOOD:[A-Z]+|\d+ms)\]", re.I)
_PAREN_MS_RE = re.compile(r"\(\d+\s*ms\)", re.I)
_URL_RE = re.compile(r"https?://\S+", re.I)
_MULTI_WS_RE = re.compile(r"\s+")


def clean_speech_text(text: str) -> str:
    """Strip timing tags/URLs/markdown symbols so TTS reads the exact displayed words cleanly."""
    s = (text or "").strip()
    if not s:
        return ""
    s = _TAG_RE.sub("", s)
    s = _PAREN_MS_RE.sub("", s)
    s = _URL_RE.sub("link", s)
    s = s.replace("**", "").replace("`", "").replace("_", " ")
    s = _MULTI_WS_RE.sub(" ", s).strip()
    if len(s) > 420:
        s = s[:417].rsplit(" ", 1)[0] + "."
    return s


def ensure_wav_bytes(raw: bytes, sample_rate: int = 24000) -> bytes:
    """Wrap raw 16-bit mono PCM bytes in a valid RIFF WAV header if header is absent."""
    if raw[:4] == b"RIFF":
        return raw
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(raw)
    return buf.getvalue()


def _split_tts_chunks(text: str, max_chars: int = 180) -> list[str]:
    """Split text on sentence/clause boundaries for fast Google Translate TTS fallback."""
    if len(text) <= max_chars:
        return [text]
    parts = re.split(r"(?<=[.!?])\s+", text)
    chunks: list[str] = []
    cur = ""
    for p in parts:
        if not p:
            continue
        if len(cur) + len(p) + 1 <= max_chars:
            cur = f"{cur} {p}".strip()
        else:
            if cur:
                chunks.append(cur)
            cur = p[:max_chars]
    if cur:
        chunks.append(cur)
    return chunks or [text[:max_chars]]


class BuddySpeaker:
    def __init__(
        self,
        cache_dir: Path | None = None,
        gemini_api_key: str = "",
        gemini_voice: str = _GEMINI_VOICE,
        on_speaking: Callable[[bool], None] | None = None,
    ) -> None:
        self.cache_dir = Path(cache_dir) if cache_dir else Path("cache/temp")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.gemini_api_key = (gemini_api_key or "").strip()
        self.gemini_voice = gemini_voice or _GEMINI_VOICE
        self._on_speaking = on_speaking
        self._lock = threading.Lock()
        self._gen = 0
        self._alias_seq = 0
        self._active_alias = ""
        self._speaking = False
        self._sapi_proc: subprocess.Popen[str] | None = None
        self._gemini_cooldown_until = 0.0
        self._http: httpx.Client | None = None
        self.last_spoken_text = ""
        self.last_spoken_end = 0.0
        atexit.register(self.shutdown)

    @property
    def is_speaking(self) -> bool:
        return self._speaking

    def _client(self) -> httpx.Client:
        if self._http is None:
            ctx = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            self._http = httpx.Client(verify=ctx, timeout=9.0)
        return self._http

    def _set_speaking(self, val: bool) -> None:
        if self._speaking != val:
            self._speaking = val
            if not val:
                self.last_spoken_end = time.monotonic()
            if self._on_speaking:
                try:
                    self._on_speaking(val)
                except Exception:
                    pass

    def _mci(self, cmd: str) -> tuple[int, str]:
        try:
            buf = ctypes.create_unicode_buffer(256)
            rc = ctypes.windll.winmm.mciSendStringW(cmd, buf, 255, 0)
            return int(rc), buf.value
        except Exception:
            return -1, ""

    def _stop_playback_locked(self) -> None:
        if self._active_alias:
            alias = self._active_alias
            self._active_alias = ""
            self._mci(f"stop {alias}")
            self._mci(f"close {alias}")
        proc = self._sapi_proc
        self._sapi_proc = None
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except Exception:
                pass

    def warm(self) -> None:
        """Warm TLS HTTP client silently in background for fast first TTS call."""
        def _w() -> None:
            try:
                self._client()
            except Exception:
                pass
        threading.Thread(target=_w, name="buddy-tts-warm", daemon=True).start()

    def stop(self) -> None:
        with self._lock:
            self._gen += 1
            self._stop_playback_locked()
        self._set_speaking(False)

    def shutdown(self) -> None:
        self.stop()
        if self._http is not None:
            try:
                self._http.close()
            except Exception:
                pass
            self._http = None

    def wait_until_done(self, timeout_sec: float = 25.0, cancel_check: Callable[[], bool] | None = None) -> None:
        deadline = time.monotonic() + max(0.2, timeout_sec)
        while self._speaking and time.monotonic() < deadline:
            if cancel_check and cancel_check():
                self.stop()
                return
            time.sleep(0.08)

    def _play_file(self, path: Path, my_gen: int, media_type: str = "mpegvideo") -> bool:
        with self._lock:
            if my_gen != self._gen:
                return False
            self._alias_seq += 1
            alias = f"buddy_tts_{self._alias_seq}"
            self._active_alias = alias

        rc_open, _ = self._mci(f'open "{path}" type {media_type} alias {alias}')
        if rc_open != 0:
            with self._lock:
                if self._active_alias == alias:
                    self._active_alias = ""
            return False

        rc_play, _ = self._mci(f"play {alias}")
        if rc_play != 0:
            self._mci(f"close {alias}")
            with self._lock:
                if self._active_alias == alias:
                    self._active_alias = ""
            return False

        deadline = time.monotonic() + 35.0
        while time.monotonic() < deadline:
            with self._lock:
                if my_gen != self._gen:
                    break
            _, mode = self._mci(f"status {alias} mode")
            if mode.strip().lower() not in ("playing", "seeking"):
                break
            time.sleep(0.09)

        with self._lock:
            if self._active_alias == alias:
                self._active_alias = ""
            self._mci(f"stop {alias}")
            self._mci(f"close {alias}")
        return True

    def _try_gemini_tts(self, text: str, my_gen: int) -> bool:
        if not self.gemini_api_key or time.time() < self._gemini_cooldown_until:
            return False
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{_GEMINI_TTS_MODEL}:generateContent?key={self.gemini_api_key}"
        payload = {
            "contents": [{"parts": [{"text": f"Say naturally and clearly: {text}"}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": self.gemini_voice}}
                },
            },
        }
        wav_path = self.cache_dir / f"buddy_gem_{my_gen}.wav"
        try:
            resp = self._client().post(url, json=payload)
            if resp.status_code == 429:
                self._gemini_cooldown_until = time.time() + 180.0
                return False
            if resp.status_code == 404:
                self._gemini_cooldown_until = time.time() + 3600.0
                return False
            if resp.status_code != 200:
                return False
            parts = resp.json().get("candidates", [{}])[0].get("content", {}).get("parts", [])
            idata = (parts[0] if parts else {}).get("inlineData", {})
            raw_b64 = idata.get("data", "")
            if not raw_b64:
                return False
            wav_bytes = ensure_wav_bytes(base64.b64decode(raw_b64))
            wav_path.write_bytes(wav_bytes)
            with self._lock:
                if my_gen != self._gen:
                    return True
            return self._play_file(wav_path, my_gen, media_type="waveaudio")
        except Exception:
            return False
        finally:
            try:
                wav_path.unlink(missing_ok=True)
            except Exception:
                pass

    def _try_google_translate_tts(self, text: str, my_gen: int) -> bool:
        """Ultra-fast (~275ms) free natural Indian-English voice fallback (zero API key)."""
        chunks = _split_tts_chunks(text, max_chars=180)
        played_any = False
        for idx, chunk in enumerate(chunks):
            with self._lock:
                if my_gen != self._gen:
                    return True
            mp3_path = self.cache_dir / f"buddy_gtts_{my_gen}_{idx}.mp3"
            try:
                resp = self._client().get(
                    "https://translate.google.com/translate_tts",
                    params={"ie": "UTF-8", "q": chunk, "tl": "en-IN", "client": "tw-ob"},
                    headers={"User-Agent": "Mozilla/5.0"},
                )
                if resp.status_code != 200 or len(resp.content) < 512:
                    return played_any
                mp3_path.write_bytes(resp.content)
                ok = self._play_file(mp3_path, my_gen, media_type="mpegvideo")
                if ok:
                    played_any = True
            except Exception:
                return played_any
            finally:
                try:
                    mp3_path.unlink(missing_ok=True)
                except Exception:
                    pass
        return played_any

    def _sapi_fallback(self, text: str, my_gen: int) -> None:
        safe_txt = text.replace("'", "''")
        ps_cmd = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$s.Rate = 1; "
            f"$s.Speak('{safe_txt}');"
        )
        try:
            proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            with self._lock:
                if my_gen != self._gen:
                    proc.kill()
                    return
                self._sapi_proc = proc
            proc.wait(timeout=30)
        except Exception:
            pass
        finally:
            with self._lock:
                if self._sapi_proc is not None and self._sapi_proc.poll() is not None:
                    self._sapi_proc = None

    def speak(self, text: str) -> None:
        """Speak exact text asynchronously using studio neural voice, interrupting prior utterance."""
        clean = clean_speech_text(text)
        if not clean:
            return
        with self._lock:
            self._gen += 1
            my_gen = self._gen
            self._stop_playback_locked()
            self.last_spoken_text = clean
        self._set_speaking(True)
        threading.Thread(target=self._run, args=(clean, my_gen), name="buddy-tts", daemon=True).start()

    def _run(self, text: str, my_gen: int) -> None:
        try:
            # 1) Studio-grade Gemini 3.8 Charon neural voice (warm, human, Hinglish-friendly)
            if self._try_gemini_tts(text, my_gen):
                return
            with self._lock:
                if my_gen != self._gen:
                    return
            # 2) Fast free natural Indian-English Google Translate voice (~275ms)
            if self._try_google_translate_tts(text, my_gen):
                return
            with self._lock:
                if my_gen != self._gen:
                    return
            # 3) Last-resort offline SAPI
            self._sapi_fallback(text, my_gen)
        finally:
            with self._lock:
                if my_gen == self._gen:
                    self._set_speaking(False)
