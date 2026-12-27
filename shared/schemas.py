"""Pydantic message schemas for authenticated PC <-> Pi <-> HUD WebSocket traffic."""

from __future__ import annotations

import time
from typing import Any, Literal

from pydantic import BaseModel, Field

from shared.protocol import MessageType, PROTOCOL_VERSION, SystemState


class Envelope(BaseModel):
    version: str = PROTOCOL_VERSION
    type: MessageType
    timestamp: float = Field(default_factory=time.time)
    seq: int = 0
    source: Literal["pc", "pi", "hud"] = "pc"
    payload: dict[str, Any] = Field(default_factory=dict)


class AuthPayload(BaseModel):
    token: str
    device_id: str = "pi-4"
    device_type: Literal["pi", "hud"] = "pi"
    sample_rate: int = 16000
    channels: int = 1


class AudioChunkPayload(BaseModel):
    seq: int
    timestamp: float = Field(default_factory=time.time)
    sample_rate: int = 16000
    channels: int = 1
    rms: float = 0.0
    pcm_b64: str  # base64-encoded 16-bit signed little-endian PCM


class AudioLevelPayload(BaseModel):
    rms: float = Field(ge=0.0, le=1.0)
    peak: float = Field(default=0.0, ge=0.0, le=1.0)
    is_speech: bool = False
    seq: int = 0


class IntentSchema(BaseModel):
    intent: str
    target: str = ""
    params: dict[str, Any] = Field(default_factory=dict)
    risk: Literal["low", "medium", "high"] = "low"
    requires_confirmation: bool = False
    agent: str = "system_agent"


class TelemetryPayload(BaseModel):
    cpu_percent: float
    ram_percent: float
    ram_used_gb: float
    ram_total_gb: float
    disk_c_free_gb: float
    disk_g_free_gb: float
    net_sent_kbps: float
    net_recv_kbps: float
    uptime_sec: float
    pc_online: bool = True
    pi_online: bool = False
    pi_device_id: str | None = None
    pi_last_seen: float | None = None


def make_message(
    msg_type: MessageType,
    payload: dict[str, Any] | None = None,
    source: Literal["pc", "pi", "hud"] = "pc",
    seq: int = 0,
) -> dict[str, Any]:
    return Envelope(
        type=msg_type,
        source=source,
        seq=seq,
        payload=payload or {},
    ).model_dump(mode="json")
