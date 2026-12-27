"""Optional wake-word detector wrapper (openWakeWord). Disabled cleanly if not installed."""

from __future__ import annotations

import numpy as np


class WakeWordDetector:
    def __init__(self, enabled: bool = False, model_name: str = "hey_jarvis") -> None:
        self.enabled = enabled
        self.model_name = model_name
        self._model = None

        if self.enabled:
            try:
                from openwakeword.model import Model

                self._model = Model(wakeword_models=[model_name])
            except Exception:
                self._model = None
                self.enabled = False

    def check(self, pcm_bytes: bytes, threshold: float = 0.5) -> bool:
        if not self.enabled or self._model is None:
            return False
        samples = np.frombuffer(pcm_bytes, dtype=np.int16)
        preds = self._model.predict(samples)
        return any(score >= threshold for score in preds.values())
