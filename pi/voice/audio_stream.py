"""PCM audio packet encoder with sequence numbers and timestamps."""

from __future__ import annotations

import base64
import time

import numpy as np

from pi.voice.microphone import compute_rms_and_peak


class AudioPacketizer:
    def __init__(self, sample_rate: int = 16000, channels: int = 1) -> None:
        self.sample_rate = sample_rate
        self.channels = channels
        self._seq = 0

    def build_chunk(self, pcm_bytes: bytes) -> dict:
        self._seq += 1
        samples = np.frombuffer(pcm_bytes, dtype=np.int16)
        rms, peak = compute_rms_and_peak(samples)
        return {
            "seq": self._seq,
            "timestamp": time.time(),
            "sample_rate": self.sample_rate,
            "channels": self.channels,
            "rms": round(rms, 4),
            "peak": round(peak, 4),
            "pcm_b64": base64.b64encode(pcm_bytes).decode("ascii"),
        }
