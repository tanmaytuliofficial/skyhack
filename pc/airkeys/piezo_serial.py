"""AirKeys Phase 3 — ESP32 Piezo Serial Reader + Timestamped Fingertip Frame Ring Buffer.

Matches incoming timestamped `TAP,<esp_ms>,<peak>` packets to the exact key that was
under the user's fingertip at that instant (compensating camera + serial latency).
"""

from __future__ import annotations

from collections import deque
import threading
import time
from typing import Any, Callable


def parse_piezo_line(line: str) -> dict[str, Any] | None:
    """Parse one newline-delimited packet from airkeys_piezo.ino."""
    s = (line or "").strip()
    if not s:
        return None
    parts = s.split(",")
    head = parts[0].upper()
    try:
        if head == "TAP" and len(parts) >= 3:
            return {"type": "tap", "esp_ms": int(parts[1]), "peak": int(parts[2])}
        if head == "CAL_DONE" and len(parts) >= 3:
            return {"type": "cal_done", "noise_max": int(parts[1]), "threshold": int(parts[2])}
        if head == "READY" and len(parts) >= 3:
            return {"type": "ready", "threshold": int(parts[1]), "debounce_ms": int(parts[2])}
        if head == "STATUS" and len(parts) >= 4:
            return {
                "type": "status",
                "threshold": int(parts[1]),
                "debounce_ms": int(parts[2]),
                "noise_max": int(parts[3]),
            }
        if head == "PONG" and len(parts) >= 2:
            return {"type": "pong", "esp_ms": int(parts[1])}
    except ValueError:
        return None
    return None


class FrameRingBuffer:
    """Thread-safe short ring buffer mapping host monotonic timestamps -> detected keys under fingertips."""

    def __init__(self, max_age_sec: float = 1.5, max_frames: int = 90) -> None:
        self._buf: deque[tuple[float, list[dict[str, Any]]]] = deque(maxlen=max_frames)
        self.max_age_sec = float(max_age_sec)
        self._lock = threading.Lock()

    def push(self, ts: float, fingers: list[dict[str, Any]]) -> None:
        # Store lightweight snapshot copy (id + key dict + pinch_ratio)
        snap = [
            {
                "hand_idx": int(f.get("hand_idx", i)),
                "pinch_ratio": float(f.get("pinch_ratio", 1.0)),
                "key": dict(f["key"]) if f.get("key") else None,
            }
            for i, f in enumerate(fingers or [])
        ]
        with self._lock:
            self._buf.append((float(ts), snap))
            cutoff = ts - self.max_age_sec
            while self._buf and self._buf[0][0] < cutoff:
                self._buf.popleft()

    def lookup_at(self, target_ts: float) -> dict[str, Any] | None:
        """Return the active key from the frame closest in time to `target_ts`."""
        with self._lock:
            if not self._buf:
                return None
            best_ts, best_fingers = min(self._buf, key=lambda item: abs(item[0] - target_ts))
            if abs(best_ts - target_ts) > self.max_age_sec:
                return None
            candidates = [f for f in best_fingers if f.get("key") is not None]
            if not candidates:
                return None
            # Prefer the hand closest to tapping/pinching (lowest pinch ratio)
            chosen = min(candidates, key=lambda f: f.get("pinch_ratio", 1.0))
            return chosen["key"]

    def __len__(self) -> int:
        with self._lock:
            return len(self._buf)


class PiezoSerialReader:
    """Reads ESP32 piezo taps on a daemon thread and aligns ESP32 millis() -> host monotonic time."""

    def __init__(
        self,
        port: str,
        baud: int = 115200,
        frame_buffer: FrameRingBuffer | None = None,
        on_tap: Callable[[dict[str, Any] | None, int], None] | None = None,
        latency_offset_ms: float = 18.0,
    ) -> None:
        self.port = port
        self.baud = int(baud)
        self.frame_buffer = frame_buffer or FrameRingBuffer()
        self.on_tap = on_tap
        self.latency_offset_sec = float(latency_offset_ms) / 1000.0
        self._esp_to_host_offset: float | None = None
        self._ser = None
        self._running = False
        self._thread: threading.Thread | None = None
        self.last_threshold: int = 420
        self.last_noise_max: int = 0
        self.connected: bool = False
        self.last_tap_peak: int = 0

    def _map_esp_ts(self, esp_ms: int, rx_host_ts: float) -> float:
        esp_sec = esp_ms / 1000.0
        est = rx_host_ts - esp_sec
        if self._esp_to_host_offset is None:
            self._esp_to_host_offset = est
        else:
            # Smooth drift compensation (keep minimum-delay packets dominant)
            if est < self._esp_to_host_offset:
                self._esp_to_host_offset = self._esp_to_host_offset * 0.6 + est * 0.4
            else:
                self._esp_to_host_offset = self._esp_to_host_offset * 0.96 + est * 0.04
        return esp_sec + self._esp_to_host_offset - self.latency_offset_sec

    def start(self) -> None:
        if self._running or not self.port:
            return
        import serial

        self._ser = serial.Serial(self.port, self.baud, timeout=0.25)
        self.connected = True
        self._running = True
        self._thread = threading.Thread(target=self._loop, name="airkeys-piezo", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        self.connected = False
        ser = self._ser
        self._ser = None
        if ser is not None:
            try:
                ser.close()
            except Exception:
                pass

    def send_command(self, cmd: str) -> bool:
        ser = self._ser
        if ser is None or not self.connected:
            return False
        try:
            ser.write((cmd.strip() + "\n").encode("ascii"))
            ser.flush()
            return True
        except Exception:
            return False

    def calibrate_threshold(self) -> bool:
        """Ask ESP32 firmware to sample 2s ambient vibration and auto-raise threshold."""
        return self.send_command("CAL")

    def set_threshold(self, value: int) -> bool:
        clamped = max(80, min(3800, int(value)))
        return self.send_command(f"TH={clamped}")

    def _handle_line(self, raw_line: str, rx_ts: float | None = None) -> dict[str, Any] | None:
        pkt = parse_piezo_line(raw_line)
        if not pkt:
            return None
        now = time.monotonic() if rx_ts is None else rx_ts
        ptype = pkt["type"]
        if ptype in ("ready", "status"):
            self.last_threshold = int(pkt["threshold"])
            if "noise_max" in pkt:
                self.last_noise_max = int(pkt["noise_max"])
        elif ptype == "cal_done":
            self.last_noise_max = int(pkt["noise_max"])
            self.last_threshold = int(pkt["threshold"])
        elif ptype == "tap":
            self.last_tap_peak = int(pkt["peak"])
            tap_host_ts = self._map_esp_ts(int(pkt["esp_ms"]), now)
            key_hit = self.frame_buffer.lookup_at(tap_host_ts)
            if self.on_tap:
                self.on_tap(key_hit, self.last_tap_peak)
            return {**pkt, "host_ts": tap_host_ts, "key": key_hit}
        return pkt

    def _loop(self) -> None:
        while self._running and self._ser is not None:
            try:
                raw = self._ser.readline()
                if not raw:
                    continue
                self._handle_line(raw.decode("ascii", errors="ignore"), time.monotonic())
            except Exception:
                if not self._running:
                    break
                time.sleep(0.05)
        self.connected = False
