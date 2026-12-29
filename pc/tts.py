"""BUDDY Verbatim Text-to-Speech Engine (Persistent Instant Offline Windows SAPI Worker).

- Reads aloud the exact text shown on the Dynamic Island card word-for-word.
- Loads System.Speech.Synthesis.SpeechSynthesizer ONCE inside a hidden persistent PowerShell worker
  -> instant ~100ms response, 100% offline, zero 403/1006 cloud stalls, zero extra pip packages!
- Instant interrupt via SpeakAsyncCancelAll() whenever Stop, ×, Caps Lock, or a new command arrives.
"""

from __future__ import annotations

import atexit
import json
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable

_TAG_RE = re.compile(r"\[(?:MOOD:[A-Z]+|\d+ms)\]", re.I)
_PAREN_MS_RE = re.compile(r"\(\d+\s*ms\)", re.I)
_URL_RE = re.compile(r"https?://\S+", re.I)
_MULTI_WS_RE = re.compile(r"\s+")

_PS_TTS_WORKER = r"""
$ErrorActionPreference = 'SilentlyContinue'
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Speech
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$synth.Volume = 100
$synth.Rate = 1
$picked = $null
foreach ($v in $synth.GetInstalledVoices()) {
  if ($v.VoiceInfo.Name -match 'Mark|David|Ravi|Andrew') { $picked = $v.VoiceInfo.Name; break }
}
if ($picked) { $synth.SelectVoice($picked) }
[Console]::Out.WriteLine('READY')
[Console]::Out.Flush()

while ($true) {
  $line = [Console]::In.ReadLine()
  if ($null -eq $line) { break }
  if (-not $line.Trim()) { continue }
  try {
    $msg = $line | ConvertFrom-Json
    if ($msg.cmd -eq 'quit') {
      $synth.SpeakAsyncCancelAll()
      break
    } elseif ($msg.cmd -eq 'stop') {
      $synth.SpeakAsyncCancelAll()
    } elseif ($msg.cmd -eq 'speak') {
      $synth.SpeakAsyncCancelAll()
      $txt = [string]$msg.text
      if ($txt.Trim()) {
        $synth.Speak($txt)
      }
      [Console]::Out.WriteLine((@{ ev = 'done'; gen = [int]$msg.gen } | ConvertTo-Json -Compress))
      [Console]::Out.Flush()
    }
  } catch {
    [Console]::Out.WriteLine((@{ ev = 'done'; gen = 0 } | ConvertTo-Json -Compress))
    [Console]::Out.Flush()
  }
}
"""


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
    if len(s) > 600:
        s = s[:597].rsplit(" ", 1)[0] + "."
    return s


class BuddySpeaker:
    def __init__(
        self,
        cache_dir: Path | None = None,
        on_speaking: Callable[[bool], None] | None = None,
    ) -> None:
        self.cache_dir = Path(cache_dir) if cache_dir else Path("cache/temp")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._on_speaking = on_speaking
        self._lock = threading.Lock()
        self._gen = 0
        self._speaking = False
        self._proc: subprocess.Popen[str] | None = None
        self._reader_thread: threading.Thread | None = None
        atexit.register(self.shutdown)

    @property
    def is_speaking(self) -> bool:
        return self._speaking

    def _set_speaking(self, val: bool) -> None:
        if self._speaking != val:
            self._speaking = val
            if self._on_speaking:
                try:
                    self._on_speaking(val)
                except Exception:
                    pass

    def _ensure_worker_locked(self) -> subprocess.Popen[str] | None:
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        try:
            proc = subprocess.Popen(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-Command",
                    _PS_TTS_WORKER,
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            ready = proc.stdout.readline().strip() if proc.stdout else ""
            if ready != "READY":
                proc.kill()
                return None
            self._proc = proc
            self._reader_thread = threading.Thread(target=self._read_events, args=(proc,), daemon=True)
            self._reader_thread.start()
            return proc
        except Exception:
            self._proc = None
            return None

    def _read_events(self, proc: subprocess.Popen[str]) -> None:
        try:
            assert proc.stdout is not None
            for raw in proc.stdout:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    ev = json.loads(raw)
                except Exception:
                    continue
                if ev.get("ev") == "done":
                    ev_gen = int(ev.get("gen", 0) or 0)
                    with self._lock:
                        if ev_gen == 0 or ev_gen == self._gen:
                            self._set_speaking(False)
        except Exception:
            pass
        finally:
            with self._lock:
                if self._proc is proc:
                    self._proc = None
                    self._set_speaking(False)

    def warm(self) -> None:
        """Pre-warm the hidden SAPI worker in background so first answer speaks instantaneously."""
        def _w() -> None:
            with self._lock:
                self._ensure_worker_locked()
        threading.Thread(target=_w, name="buddy-tts-warm", daemon=True).start()

    def stop(self) -> None:
        """Immediately halt active speech (Stop, × click, Caps Lock toggle, or new command)."""
        with self._lock:
            self._gen += 1
            proc = self._proc
            if proc is not None and proc.poll() is None and proc.stdin is not None:
                try:
                    # Kill + clear synchronous Speak queue immediately
                    proc.kill()
                except Exception:
                    pass
                self._proc = None
        self._set_speaking(False)

    def shutdown(self) -> None:
        self.stop()

    def wait_until_done(self, timeout_sec: float = 22.0, cancel_check: Callable[[], bool] | None = None) -> None:
        deadline = time.monotonic() + max(0.2, timeout_sec)
        while self._speaking and time.monotonic() < deadline:
            if cancel_check and cancel_check():
                self.stop()
                return
            time.sleep(0.08)

    def speak(self, text: str) -> None:
        """Speak exact text aloud on the persistent SAPI worker without blocking the Hub."""
        clean = clean_speech_text(text)
        if not clean:
            return
        with self._lock:
            # If currently speaking, interrupt prior speech instantly
            was_speaking = self._speaking
            self._gen += 1
            my_gen = self._gen
            if was_speaking and self._proc is not None and self._proc.poll() is None:
                try:
                    self._proc.kill()
                except Exception:
                    pass
                self._proc = None
        self._set_speaking(True)

        def _dispatch() -> None:
            with self._lock:
                if my_gen != self._gen:
                    return
                proc = self._ensure_worker_locked()
                if proc is None or proc.stdin is None:
                    self._set_speaking(False)
                    return
                try:
                    payload = json.dumps({"cmd": "speak", "text": clean, "gen": my_gen})
                    proc.stdin.write(payload + "\n")
                    proc.stdin.flush()
                except Exception:
                    self._set_speaking(False)

        threading.Thread(target=_dispatch, name="buddy-tts-send", daemon=True).start()
