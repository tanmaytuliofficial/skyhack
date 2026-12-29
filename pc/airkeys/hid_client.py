"""AirKeys Phase 4 — PC client forwarding authenticated key events to Raspberry Pi USB HID server."""

from __future__ import annotations

import json
import socket
import threading
from typing import Any


class PiHidClient:
    """Thread-safe newline-JSON sender using SKYDIVE_AUTH_TOKEN over local network."""

    def __init__(self, host: str, token: str, port: int = 9005, timeout_sec: float = 0.8) -> None:
        self.host = (host or "").strip()
        self.port = int(port)
        self.token = (token or "").strip()
        self.timeout_sec = float(timeout_sec)
        self._sock: socket.socket | None = None
        self._lock = threading.Lock()
        self.connected = False

    def _connect_locked(self) -> socket.socket | None:
        if self._sock is not None:
            return self._sock
        if not self.host or not self.token:
            return None
        try:
            s = socket.create_connection((self.host, self.port), timeout=self.timeout_sec)
            s.settimeout(self.timeout_sec)
            self._sock = s
            self.connected = True
            return s
        except Exception:
            self._sock = None
            self.connected = False
            return None

    def close(self) -> None:
        with self._lock:
            if self._sock is not None:
                try:
                    self._sock.close()
                except Exception:
                    pass
                self._sock = None
            self.connected = False

    def send_key(self, key: str, action: str = "tap", shift: bool = False) -> tuple[bool, dict[str, Any]]:
        payload = json.dumps(
            {"token": self.token, "action": action, "key": key, "shift": bool(shift)}
        ).encode("utf-8") + b"\n"
        with self._lock:
            sock = self._connect_locked()
            if sock is None:
                return False, {"ok": False, "error": "pi_hid_offline"}
            try:
                sock.sendall(payload)
                raw = sock.recv(1024)
                if not raw:
                    raise ConnectionError("closed")
                resp = json.loads(raw.decode("utf-8").splitlines()[0])
                return bool(resp.get("ok")), resp
            except Exception as exc:
                self.close()
                return False, {"ok": False, "error": str(exc)[:80]}

    def release_all(self) -> None:
        self.send_key("", action="release_all", shift=False)
