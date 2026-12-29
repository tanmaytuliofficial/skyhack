"""AirKeys Phase 4 — Raspberry Pi USB HID Keyboard Server (/dev/hidg0) with shared-token auth.

Receives newline-delimited JSON key events from PC AirKeys over LAN:
  {"token": "...", "action": "tap"|"down"|"up"|"release_all", "key": "a", "shift": false}

- Constant-time token verification (`hmac.compare_digest` with `SKYDIVE_AUTH_TOKEN`).
- Refuses to start without a non-empty shared token (never hardcoded!).
- Supports `--dry-run` so encoding & authentication can be tested on Windows without `/dev/hidg0`.
"""

from __future__ import annotations

import argparse
import hmac
import json
import os
from pathlib import Path
import socketserver
import threading
from typing import Any

# Standard USB HID Usage IDs (Keyboard/Keypad Page 0x07)
HID_MOD_LSHIFT = 0x02

KEY_TO_HID: dict[str, tuple[int, bool]] = {
    **{chr(ord("a") + i): (0x04 + i, False) for i in range(26)},
    "1": (0x1E, False), "2": (0x1F, False), "3": (0x20, False), "4": (0x21, False), "5": (0x22, False),
    "6": (0x23, False), "7": (0x24, False), "8": (0x25, False), "9": (0x26, False), "0": (0x27, False),
    "enter": (0x28, False), "esc": (0x29, False), "backspace": (0x2A, False), "tab": (0x2B, False),
    "space": (0x2C, False), "-": (0x2D, False), "=": (0x2E, False), "[": (0x2F, False), "]": (0x30, False),
    "\\": (0x31, False), ";": (0x33, False), "'": (0x34, False), "`": (0x35, False),
    ",": (0x36, False), ".": (0x37, False), "/": (0x38, False), "caps_lock": (0x39, False),
    "!": (0x1E, True), "@": (0x1F, True), "#": (0x20, True), "$": (0x21, True), "%": (0x22, True),
    "^": (0x23, True), "&": (0x24, True), "*": (0x25, True), "(": (0x26, True), ")": (0x27, True),
    "_": (0x2D, True), "+": (0x2E, True), "{": (0x2F, True), "}": (0x30, True), "|": (0x31, True),
    ":": (0x33, True), '"': (0x34, True), "~": (0x35, True), "<": (0x36, True), ">": (0x37, True),
    "?": (0x38, True),
}


def encode_hid_report(key: str, shift: bool = False) -> tuple[bytes, bytes] | None:
    """Return (press_report_8b, release_report_8b) for an ANSI key token."""
    raw = str(key or "")
    if len(raw) == 1 and raw.isupper():
        entry = KEY_TO_HID.get(raw.lower())
        need_shift = True
    else:
        entry = KEY_TO_HID.get(raw.lower())
        need_shift = False
    if entry is None:
        return None
    usage_id, auto_shift = entry
    mod = HID_MOD_LSHIFT if (shift or auto_shift or need_shift) else 0x00
    press = bytes([mod, 0x00, usage_id, 0x00, 0x00, 0x00, 0x00, 0x00])
    release = bytes(8)
    return press, release


class HidWriter:
    def __init__(self, device_path: str = "/dev/hidg0", dry_run: bool = False) -> None:
        self.device_path = device_path
        self.dry_run = dry_run
        self._lock = threading.Lock()
        self.reports_written: list[bytes] = []

    def write_report(self, report: bytes) -> None:
        assert len(report) == 8
        with self._lock:
            self.reports_written.append(report)
            if len(self.reports_written) > 100:
                self.reports_written.pop(0)
            if self.dry_run:
                return
            with open(self.device_path, "wb", buffering=0) as dev:
                dev.write(report)

    def handle_action(self, action: str, key: str = "", shift: bool = False) -> tuple[bool, str]:
        act = (action or "").lower()
        if act == "release_all":
            self.write_report(bytes(8))
            return True, "released"
        pair = encode_hid_report(key, shift=shift)
        if pair is None:
            return False, f"unsupported_key:{key}"
        press, release = pair
        if act == "tap":
            self.write_report(press)
            self.write_report(release)
            return True, "tapped"
        if act == "down":
            self.write_report(press)
            return True, "down"
        if act == "up":
            self.write_report(release)
            return True, "up"
        return False, f"unknown_action:{act}"


def make_handler(shared_token: str, writer: HidWriter):
    class Handler(socketserver.StreamRequestHandler):
        def handle(self) -> None:
            while True:
                line = self.rfile.readline(4096)
                if not line:
                    break
                try:
                    msg: dict[str, Any] = json.loads(line.decode("utf-8"))
                except Exception:
                    self.wfile.write(b'{"ok":false,"error":"bad_json"}\n')
                    continue
                cand = str(msg.get("token", ""))
                if not cand or not hmac.compare_digest(cand, shared_token):
                    self.wfile.write(b'{"ok":false,"error":"unauthorized"}\n')
                    continue
                ok, status = writer.handle_action(
                    str(msg.get("action", "")),
                    str(msg.get("key", "")),
                    bool(msg.get("shift", False)),
                )
                resp = json.dumps({"ok": ok, "status": status}).encode("utf-8") + b"\n"
                self.wfile.write(resp)
    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="BUDDY AirKeys Pi USB HID Receiver")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=9005)
    parser.add_argument("--device", default="/dev/hidg0")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    token = os.getenv("SKYDIVE_AUTH_TOKEN", "").strip()
    if not token:
        raise SystemExit("SKYDIVE_AUTH_TOKEN is required (refusing to listen unauthenticated).")
    if not args.dry_run and not Path(args.device).exists():
        raise SystemExit(f"HID device {args.device} not found. Run setup_usb_hid.sh and reboot, or pass --dry-run.")

    writer = HidWriter(device_path=args.device, dry_run=args.dry_run)
    server = socketserver.ThreadingTCPServer((args.host, args.port), make_handler(token, writer))
    server.allow_reuse_address = True
    print(f"AirKeys Pi HID server listening on {args.host}:{args.port} (dry_run={args.dry_run})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        writer.write_report(bytes(8))
        server.server_close()


if __name__ == "__main__":
    main()
