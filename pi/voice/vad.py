"""Energy-based Voice Activity Detection (VAD) for real microphone audio."""

from __future__ import annotations

import time


class EnergyVAD:
    def __init__(self, threshold: float = 0.02, silence_timeout_sec: float = 1.4) -> None:
        self.threshold = threshold
        self.silence_timeout_sec = silence_timeout_sec
        self._speech_active = False
        self._last_speech_ts = 0.0

    def update(self, rms: float) -> tuple[bool, bool]:
        """Return (is_speech_now, end_of_utterance_detected)."""
        now = time.time()
        if rms >= self.threshold:
            self._speech_active = True
            self._last_speech_ts = now
            return True, False

        if self._speech_active and (now - self._last_speech_ts) >= self.silence_timeout_sec:
            self._speech_active = False
            return False, True

        return False, False

    def reset(self) -> None:
        self._speech_active = False
        self._last_speech_ts = 0.0
