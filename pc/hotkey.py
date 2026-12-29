"""Global Windows shortcut: Hold Caps Lock for 0.3s (300ms) -> Buddy Dynamic Island listening.
Normal quick taps (< 300ms) keep Caps Lock working normally! Uses GetAsyncKeyState polling
(zero low-level keyboard hooks, zero extra packages, zero input lag).
"""

from __future__ import annotations

import ctypes
import io
import logging
import threading
import time
import wave
from typing import Callable

log = logging.getLogger("skydive.hotkey")

VK_CAPITAL = 0x14
KEYEVENTF_KEYUP = 0x0002
CAPS_HOLD_SEC = 0.30


def record_one_shot_wav(
    max_sec: float = 6.5,
    silence_sec: float = 0.65,
    threshold: float = 0.013,
    on_level: Callable[[float], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    mute_check: Callable[[], bool] | None = None,
) -> bytes:
    """Record 1 utterance from default Windows mic into in-memory 16kHz mono WAV bytes with live RMS callback."""
    import numpy as np
    import sounddevice as sd

    sr = 16000
    block = 800  # 50ms chunks for silky 20 FPS live waveform animation!
    chunks: list[np.ndarray] = []
    started_speech = False
    loud_frames = 0
    peak_rms = 0.0
    last_voice_ts = time.monotonic()
    t0 = time.monotonic()

    try:
        with sd.InputStream(samplerate=sr, channels=1, dtype="int16", blocksize=block) as stream:
            while True:
                if should_stop and should_stop():
                    return b""
                if mute_check and mute_check():
                    # Discard any partial audio leaked from BUDDY's own speaker!
                    return b""
                data, _ = stream.read(block)
                now = time.monotonic()
                rms = float(np.sqrt(np.mean((data.astype(np.float32) / 32768.0) ** 2)))
                if on_level:
                    on_level(rms)
                chunks.append(data.copy())
                if rms >= threshold:
                    loud_frames += 1
                    if rms > peak_rms:
                        peak_rms = rms
                    if loud_frames >= 2:
                        started_speech = True
                        last_voice_ts = now
                if started_speech and (now - last_voice_ts) >= silence_sec:
                    break
                if (now - t0) >= max_sec:
                    break
                if not started_speech and (now - t0) >= 3.8:
                    return b""
    except Exception as exc:
        log.warning("One-shot native mic capture failed: %s", exc)
        return b""

    # Reject single keyclicks / fan hum that make Whisper hallucinate "Thank you."
    if not started_speech or not chunks or loud_frames < 2 or peak_rms < 0.020:
        return b""

    pcm = np.concatenate(chunks, axis=0)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


class GlobalHotkeyListener:
    """Triggers Buddy when Caps Lock is held for 0.30s (normal quick Caps taps stay untouched)."""

    def __init__(self, on_trigger: Callable[[], None], hold_sec: float = CAPS_HOLD_SEC) -> None:
        self._on_trigger = on_trigger
        self._hold_sec = max(0.15, float(hold_sec))
        self._running = False
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, name="buddy-capslock", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False

    def _restore_caps(self, u32) -> None:
        # Single clean tap restores original Caps Lock state so you aren't left stuck in ALL CAPS
        u32.keybd_event(VK_CAPITAL, 0, 0, 0)
        time.sleep(0.015)
        u32.keybd_event(VK_CAPITAL, 0, KEYEVENTF_KEYUP, 0)

    def _loop(self) -> None:
        u32 = ctypes.windll.user32
        log.info("Global shortcut active: Hold Caps Lock (%.2fs) to speak from ANY app!", self._hold_sec)
        was_down = False
        down_ts = 0.0
        fired = False
        idle_caps_on = bool(u32.GetKeyState(VK_CAPITAL) & 1)

        while self._running:
            is_down = bool(u32.GetAsyncKeyState(VK_CAPITAL) & 0x8000)
            now = time.monotonic()

            if not is_down:
                was_down = False
                fired = False
                down_ts = 0.0
                idle_caps_on = bool(u32.GetKeyState(VK_CAPITAL) & 1)
                time.sleep(0.03)
                continue

            if not was_down:
                was_down = True
                down_ts = now
                fired = False
            elif not fired and (now - down_ts) >= self._hold_sec:
                fired = True
                try:
                    cur_caps_on = bool(u32.GetKeyState(VK_CAPITAL) & 1)
                    if cur_caps_on != idle_caps_on:
                        self._restore_caps(u32)
                    self._on_trigger()
                except Exception as exc:
                    log.warning("Caps Lock trigger error: %s", exc)
            time.sleep(0.025)
