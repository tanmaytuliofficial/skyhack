"""WebSocketManager — tracks authenticated Pi & HUD connections, heartbeats, and broadcasts."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from aiohttp import web

from shared.protocol import MessageType, SystemState
from shared.schemas import make_message


@dataclass
class ConnectedDevice:
    device_id: str
    device_type: str  # "pi" | "hud"
    ws: web.WebSocketResponse
    connected_at: float = field(default_factory=time.time)
    last_heartbeat: float = field(default_factory=time.time)
    sample_rate: int = 16000
    channels: int = 1


class WebSocketManager:
    def __init__(self) -> None:
        self.pi_device: ConnectedDevice | None = None
        self.hud_clients: set[web.WebSocketResponse] = set()
        self.state: SystemState = SystemState.STANDBY
        self.activity_log: list[dict[str, Any]] = []
        self.current_command: str = ""
        self.last_transcript: str = ""
        self.last_mic_rms: float = 0.0

    @property
    def pi_online(self) -> bool:
        return self.pi_device is not None and not self.pi_device.ws.closed

    def register_pi(self, dev: ConnectedDevice) -> None:
        self.pi_device = dev
        self.add_log("info", f"Pi connected: {dev.device_id}")

    def unregister_pi(self, ws: web.WebSocketResponse) -> None:
        if self.pi_device and self.pi_device.ws is ws:
            dev_id = self.pi_device.device_id
            self.pi_device = None
            self.add_log("warn", f"Pi disconnected: {dev_id}")

    def register_hud(self, ws: web.WebSocketResponse) -> None:
        self.hud_clients.add(ws)

    def unregister_hud(self, ws: web.WebSocketResponse) -> None:
        self.hud_clients.discard(ws)

    def touch_pi_heartbeat(self) -> None:
        if self.pi_device:
            self.pi_device.last_heartbeat = time.time()

    def add_log(self, level: str, message: str) -> dict[str, Any]:
        entry = {"ts": round(time.time(), 2), "level": level, "message": message}
        self.activity_log.append(entry)
        if len(self.activity_log) > 100:
            self.activity_log = self.activity_log[-100:]
        return entry

    def clear_logs(self) -> None:
        self.activity_log.clear()

    async def broadcast_hud(self, msg_type: MessageType, payload: dict[str, Any]) -> None:
        data = make_message(msg_type, payload, source="pc")
        dead: list[web.WebSocketResponse] = []
        for ws in list(self.hud_clients):
            if ws.closed:
                dead.append(ws)
                continue
            try:
                await ws.send_json(data)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.hud_clients.discard(ws)

    async def send_to_pi(self, msg_type: MessageType, payload: dict[str, Any]) -> bool:
        if not self.pi_online or self.pi_device is None:
            return False
        try:
            await self.pi_device.ws.send_json(make_message(msg_type, payload, source="pc"))
            return True
        except Exception:
            return False

    async def set_state(self, new_state: SystemState, detail: str = "") -> None:
        self.state = new_state
        await self.broadcast_hud(
            MessageType.STATE_CHANGE,
            {"state": new_state.value, "detail": detail, "command": self.current_command},
        )
