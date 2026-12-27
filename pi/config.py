"""Raspberry Pi 4 Edge configuration — loads token from environment / .env (never hardcoded)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _read_env(path: Path) -> dict[str, str]:
    vals: dict[str, str] = {}
    if not path.exists():
        return vals
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        vals[k.strip()] = v.strip()
    return vals


@dataclass
class PiSettings:
    pc_ws_url: str
    auth_token: str
    device_id: str
    sample_rate: int
    channels: int
    block_size: int
    vad_threshold: float
    silence_timeout_sec: float
    wake_word_enabled: bool
    reconnect_delay_sec: float


def load_pi_settings() -> PiSettings:
    env_vals = _read_env(Path(__file__).resolve().parent.parent / ".env")

    def get(key: str, default: str = "") -> str:
        return os.getenv(key, env_vals.get(key, default)).strip()

    pc_ip = get("SKYDIVE_PC_IP", "127.0.0.1")
    port = get("SKYDIVE_PORT", "9000")
    return PiSettings(
        pc_ws_url=get("SKYDIVE_PC_WS_URL", f"ws://{pc_ip}:{port}/ws/pi"),
        auth_token=get("SKYDIVE_AUTH_TOKEN", ""),
        device_id=get("SKYDIVE_PI_DEVICE_ID", "pi-4"),
        sample_rate=int(get("SKYDIVE_SAMPLE_RATE", "16000")),
        channels=int(get("SKYDIVE_CHANNELS", "1")),
        block_size=int(get("SKYDIVE_BLOCK_SIZE", "1600")),  # 100 ms @ 16 kHz
        vad_threshold=float(get("SKYDIVE_VAD_THRESHOLD", "0.02")),
        silence_timeout_sec=float(get("SKYDIVE_SILENCE_TIMEOUT", "0.65")),
        wake_word_enabled=get("SKYDIVE_WAKE_WORD", "false").lower() == "true",
        reconnect_delay_sec=float(get("SKYDIVE_RECONNECT_DELAY", "3.0")),
    )
