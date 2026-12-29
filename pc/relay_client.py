"""Outbound global Cloud Relay client — lets your phone control this PC from ANY country!
Connects via outbound encrypted wss:// to Cloudflare Durable Object RelayRoom (zero port forwarding,
zero Tailscale, zero inbound firewall rules). Smart screenshots taken from phone are returned straight
to the phone instead of only saving on PC.
"""

from __future__ import annotations

import asyncio
import base64
import datetime
import io
import json
import logging
import os
import ssl
import time
from typing import Any, Awaitable, Callable

import truststore
import websockets
from PIL import Image, ImageGrab

log = logging.getLogger("skydive.relay")


def capture_screen_jpeg_b64(max_width: int = 960, quality: int = 58) -> tuple[str, int, int]:
    """Capture PC screen in memory as compact JPEG base64 for live phone view or phone screenshot save."""
    img = ImageGrab.grab()
    orig_w, orig_h = img.size
    if orig_w > max_width:
        ratio = max_width / float(orig_w)
        img = img.resize((max_width, int(orig_h * ratio)), Image.Resampling.BILINEAR)
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=quality, optimize=False)
    return base64.b64encode(buf.getvalue()).decode("ascii"), orig_w, orig_h


class CloudRelayClient:
    def __init__(
        self,
        relay_url: str,
        device_code: str,
        pc_secret: str,
        pin: str,
        device_name: str,
        on_command: Callable[[str], Awaitable[dict[str, Any]]],
        on_action: Callable[[dict[str, Any]], Awaitable[None]],
        on_click_norm: Callable[[float, float], tuple[bool, str]],
        get_telemetry: Callable[[], dict[str, Any]],
    ) -> None:
        self.relay_url = relay_url.rstrip("/")
        self.device_code = device_code.strip().upper()
        self.pc_secret = pc_secret.strip()
        self.pin = pin.strip()
        self.device_name = (device_name or os.environ.get("COMPUTERNAME") or "Windows PC").strip()[:40]
        self._on_command = on_command
        self._on_action = on_action
        self._on_click_norm = on_click_norm
        self._get_telemetry = get_telemetry
        self._running = False
        self._task: asyncio.Task | None = None
        self._ws = None
        self.connected = False
        self.phones_connected = 0
        self.last_error = ""

    def start(self) -> None:
        if self._running or not self.relay_url or not self.device_code or not self.pc_secret:
            return
        self._running = True
        self._task = asyncio.create_task(self._run_loop())

    def stop(self) -> None:
        self._running = False
        if self._task and not self._task.done():
            self._task.cancel()

    async def update_pin(self, new_pin: str) -> None:
        self.pin = new_pin.strip()
        if self._ws and self.connected:
            try:
                await self._ws.send(json.dumps({"type": "update_pin", "pin": self.pin}))
            except Exception:
                pass

    def status_dict(self) -> dict[str, Any]:
        return {
            "enabled": bool(self.relay_url and self.device_code),
            "connected": self.connected,
            "device_code": self.device_code,
            "device_name": self.device_name,
            "phones_connected": self.phones_connected,
            "last_error": self.last_error,
        }

    async def _send_json(self, ws, payload: dict[str, Any]) -> None:
        try:
            await ws.send(json.dumps(payload))
        except Exception:
            pass

    async def _telemetry_pump(self, ws) -> None:
        while self._running and self.connected:
            if self.phones_connected > 0:
                await self._send_json(ws, {"type": "telemetry", **self._get_telemetry()})
            await asyncio.sleep(2.0)

    async def _run_loop(self) -> None:
        ssl_ctx = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        backoff = 3.0
        url = f"{self.relay_url}/relay/pc?code={self.device_code}"
        while self._running:
            tel_task: asyncio.Task | None = None
            try:
                async with websockets.connect(url, ssl=ssl_ctx, max_size=4 * 1024 * 1024, ping_interval=25) as ws:
                    self._ws = ws
                    await ws.send(
                        json.dumps(
                            {
                                "type": "auth_pc",
                                "pc_secret": self.pc_secret,
                                "pin": self.pin,
                                "device_name": self.device_name,
                            }
                        )
                    )
                    raw_ok = await asyncio.wait_for(ws.recv(), timeout=10.0)
                    auth_msg = json.loads(raw_ok)
                    if auth_msg.get("type") != "auth_ok":
                        self.last_error = str(auth_msg.get("message", "Relay auth rejected"))
                        log.warning("Cloud relay rejected: %s", self.last_error)
                        self.connected = False
                        await asyncio.sleep(15.0)
                        continue

                    self.connected = True
                    self.last_error = ""
                    self.phones_connected = int(auth_msg.get("phones", 0))
                    backoff = 3.0
                    log.info("Global Cloud Relay connected (%s)", self.device_code)
                    tel_task = asyncio.create_task(self._telemetry_pump(ws))

                    async for raw in ws:
                        try:
                            msg = json.loads(raw)
                        except Exception:
                            continue
                        mtype = str(msg.get("type", ""))
                        if mtype == "phone_connected":
                            self.phones_connected = int(msg.get("count", 1))
                            log.info("Remote phone connected: %s", msg.get("phone_name", "Phone"))
                            await self._send_json(ws, {"type": "telemetry", **self._get_telemetry()})
                        elif mtype == "phone_disconnected":
                            self.phones_connected = int(msg.get("count", 0))
                        elif mtype == "screen_request":
                            b64, _, _ = await asyncio.to_thread(capture_screen_jpeg_b64, 960, 56)
                            await self._send_json(ws, {"type": "screen_frame", "mime": "image/jpeg", "data_b64": b64})
                        elif mtype == "screen_click":
                            try:
                                nx = float(msg.get("x", 0.5))
                                ny = float(msg.get("y", 0.5))
                            except (TypeError, ValueError):
                                continue
                            ok, detail = await asyncio.to_thread(self._on_click_norm, nx, ny)
                            if not ok:
                                await self._send_json(ws, {"type": "action_result", "ok": False, "message": detail})
                        elif mtype == "action":
                            act = str(msg.get("action", "")).strip().lower()
                            if act == "screenshot_phone":
                                b64, _, _ = await asyncio.to_thread(capture_screen_jpeg_b64, 1440, 82)
                                fname = f"buddy_ss_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.jpg"
                                await self._send_json(
                                    ws,
                                    {
                                        "type": "screenshot_file",
                                        "mime": "image/jpeg",
                                        "filename": fname,
                                        "data_b64": b64,
                                    },
                                )
                            else:
                                await self._on_action(msg)
                                await self._send_json(
                                    ws,
                                    {"type": "action_result", "ok": True, "message": f"Done: {act.replace('_', ' ')}"},
                                )
                        elif mtype == "command":
                            text = str(msg.get("text", "")).strip()
                            if text:
                                res = await self._on_command(text)
                                await self._send_json(
                                    ws,
                                    {
                                        "type": "action_result",
                                        "ok": bool(res.get("ok")),
                                        "message": str(res.get("message", "Done.")),
                                    },
                                )
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self.last_error = str(exc)[:120]
                self.connected = False
                self._ws = None
                await asyncio.sleep(backoff)
                backoff = min(15.0, backoff * 1.4)
            finally:
                self.connected = False
                self._ws = None
                if tel_task:
                    tel_task.cancel()
