"""Real-time 16 kHz mono PCM microphone capture for Raspberry Pi 4 (sounddevice + NumPy)."""

from __future__ import annotations

import queue
from typing import Callable

import numpy as np


def compute_rms_and_peak(pcm_int16: np.ndarray) -> tuple[float, float]:
    if pcm_int16.size == 0:
        return 0.0, 0.0
    norm = pcm_int16.astype(np.float32) / 32768.0
    rms = float(np.sqrt(np.mean(norm * norm)))
    peak = float(np.max(np.abs(norm)))
    return min(rms, 1.0), min(peak, 1.0)


class MicrophoneStream:
    def __init__(self, sample_rate: int = 16000, channels: int = 1, block_size: int = 1600) -> None:
        self.sample_rate = sample_rate
        self.channels = channels
        self.block_size = block_size
        self.audio_queue: queue.Queue[bytes] = queue.Queue(maxsize=64)
        self._stream = None

    def _callback(self, indata: np.ndarray, frames: int, time_info, status) -> None:
        try:
            self.audio_queue.put_nowait(indata.tobytes())
        except queue.Full:
            pass

    def start(self) -> None:
        import sounddevice as sd

        candidates = [self.sample_rate, 48000, 44100]
        seen = set()
        last_exc = None
        for sr in candidates:
            if sr in seen:
                continue
            seen.add(sr)
            try:
                block = int(round(sr * 0.1))  # 100 ms chunks
                self._stream = sd.InputStream(
                    samplerate=sr,
                    channels=self.channels,
                    dtype="int16",
                    blocksize=block,
                    callback=self._callback,
                )
                self._stream.start()
                self.sample_rate = sr
                self.block_size = block
                return
            except Exception as exc:
                last_exc = exc
                self._stream = None
        raise last_exc if last_exc else RuntimeError("Could not open microphone stream")

    def stop(self) -> None:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None

    def read_chunk(self, timeout: float = 0.25) -> bytes | None:
        try:
            return self.audio_queue.get(timeout=timeout)
        except queue.Empty:
            return None
