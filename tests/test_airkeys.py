"""Automated test suite for AirKeys Parts 1-4 (markerless, ArUco, typing, piezo buffer, Pi HID)."""

from __future__ import annotations

import json
import secrets
import socketserver
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from pc.airkeys.hid_client import PiHidClient
from pc.airkeys.piezo_serial import FrameRingBuffer, PiezoSerialReader, parse_piezo_line
from pc.airkeys.typing_controller import AirKeysTypingController
from pi.hid.hid_key_server import HID_MOD_LSHIFT, HidWriter, encode_hid_report, make_handler


class RecordingSink:
    def __init__(self) -> None:
        self.taps: list[tuple[str, str, bool]] = []
        self.released = 0

    def tap_key(self, key_token: str, shifted_char: str = "", shift_active: bool = False) -> None:
        self.taps.append((key_token, shifted_char, shift_active))

    def release_all(self) -> None:
        self.released += 1


class TestAirKeysTyping(unittest.TestCase):
    def test_off_by_default_and_instant_kill(self) -> None:
        sink = RecordingSink()
        ctrl = AirKeysTypingController(sink=sink, debounce_ms=200)
        self.assertFalse(ctrl.typing_enabled)
        key_a = {"id": "A", "label": "A", "key": "a", "shifted": "A"}
        self.assertIsNone(ctrl.update_hand_pinch(0, 0.15, key_a, now=1.0))
        self.assertEqual(sink.taps, [])

        ctrl.set_enabled(True)
        # Held pinch from before typing turned ON must NOT fire accidentally
        self.assertIsNone(ctrl.update_hand_pinch(0, 0.18, key_a, now=1.5))
        # Release (> 0.40) then fresh pinch (< 0.25) -> fires!
        self.assertIsNone(ctrl.update_hand_pinch(0, 0.45, key_a, now=1.8))
        self.assertEqual(ctrl.update_hand_pinch(0, 0.18, key_a, now=2.0), "a")
        # Hysteresis: 0.32 is between 0.25 and 0.40 -> stays pinched, no duplicate press
        self.assertIsNone(ctrl.update_hand_pinch(0, 0.32, key_a, now=2.5))
        # Release (> 0.40) then re-pinch inside debounce (< 200 ms) -> blocked
        self.assertIsNone(ctrl.update_hand_pinch(0, 0.45, key_a, now=2.05))
        self.assertIsNone(ctrl.update_hand_pinch(0, 0.15, key_a, now=2.10))
        # After debounce -> fires
        self.assertIsNone(ctrl.update_hand_pinch(0, 0.45, key_a, now=2.30))
        self.assertEqual(ctrl.update_hand_pinch(0, 0.15, key_a, now=2.35), "a")

        # Instant kill switch clears everything and releases modifiers
        ctrl.emergency_stop()
        self.assertFalse(ctrl.typing_enabled)
        self.assertGreaterEqual(sink.released, 1)
        self.assertIsNone(ctrl.emit_key(key_a, now=5.0))

    def test_shift_space_backspace_enter(self) -> None:
        sink = RecordingSink()
        ctrl = AirKeysTypingController(sink=sink, debounce_ms=100)
        ctrl.set_enabled(True)
        shift_k = {"id": "LSHIFT", "label": "SHIFT", "key": "shift", "shifted": ""}
        key_1 = {"id": "1", "label": "1", "key": "1", "shifted": "!"}
        key_a = {"id": "A", "label": "A", "key": "a", "shifted": "A"}
        space_k = {"id": "SPACE", "label": "SPACE", "key": "space", "shifted": " "}
        bksp_k = {"id": "BACKSPACE", "label": "BKSP", "key": "backspace", "shifted": ""}
        enter_k = {"id": "ENTER", "label": "ENTER", "key": "enter", "shifted": ""}

        self.assertEqual(ctrl.emit_key(shift_k, now=1.0), "SHIFT ON")
        self.assertEqual(ctrl.emit_key(key_1, now=1.2), "!")
        # Sticky shift auto-clears after 1 char
        self.assertFalse(ctrl.shift_sticky)
        self.assertEqual(ctrl.emit_key(key_a, now=1.4), "a")
        self.assertEqual(ctrl.emit_key(space_k, now=1.6), " ")
        self.assertEqual(ctrl.emit_key(bksp_k, now=1.8), "<BACKSPACE>")
        self.assertEqual(ctrl.emit_key(enter_k, now=2.0), "<ENTER>")
        self.assertEqual([t[0] for t in sink.taps], ["1", "a", "space", "backspace", "enter"])
        self.assertTrue(sink.taps[0][2])


class TestAirKeysPiezo(unittest.TestCase):
    def test_parse_and_ring_buffer_timestamp_lookup(self) -> None:
        self.assertEqual(parse_piezo_line("TAP,12345,780"), {"type": "tap", "esp_ms": 12345, "peak": 780})
        self.assertEqual(parse_piezo_line("CAL_DONE,120,360"), {"type": "cal_done", "noise_max": 120, "threshold": 360})
        self.assertIsNone(parse_piezo_line("GARBAGE"))

        buf = FrameRingBuffer(max_age_sec=1.5, max_frames=90)
        key_a = {"id": "A", "label": "A", "key": "a"}
        key_b = {"id": "B", "label": "B", "key": "b"}
        key_c = {"id": "C", "label": "C", "key": "c"}
        buf.push(10.00, [{"hand_idx": 0, "pinch_ratio": 0.4, "key": key_a}])
        buf.push(10.05, [{"hand_idx": 0, "pinch_ratio": 0.2, "key": key_b}])
        buf.push(10.15, [{"hand_idx": 0, "pinch_ratio": 0.5, "key": key_c}])

        tapped: list[tuple[str, int]] = []
        reader = PiezoSerialReader(
            port="SIM",
            frame_buffer=buf,
            on_tap=lambda k, p: tapped.append((k["id"] if k else "NONE", p)),
            latency_offset_ms=0.0,
        )
        # First packet establishes ESP->host offset right at t=10.05 (key B)
        reader._handle_line("TAP,5000,910", rx_ts=10.05)
        # Delayed packet 100ms later with esp_ms still at 5000 -> resolves B, NOT C!
        reader._handle_line("CAL_DONE,105,322", rx_ts=10.10)
        self.assertEqual(reader.last_threshold, 322)
        self.assertEqual(tapped, [("B", 910)])


class TestAirKeysPiHid(unittest.TestCase):
    def test_hid_encoding(self) -> None:
        p, r = encode_hid_report("a", shift=False)
        self.assertEqual(p, bytes([0x00, 0x00, 0x04, 0, 0, 0, 0, 0]))
        self.assertEqual(r, bytes(8))
        p_up, _ = encode_hid_report("A", shift=False)
        self.assertEqual(p_up[0], HID_MOD_LSHIFT)
        self.assertEqual(p_up[2], 0x04)
        p_sp, _ = encode_hid_report("space")
        self.assertEqual(p_sp[2], 0x2C)
        p_bk, _ = encode_hid_report("backspace")
        self.assertEqual(p_bk[2], 0x2A)
        p_en, _ = encode_hid_report("enter")
        self.assertEqual(p_en[2], 0x28)

    def test_token_authenticated_tcp_roundtrip(self) -> None:
        token = secrets.token_hex(16)
        writer = HidWriter(device_path="/dev/hidg0", dry_run=True)
        server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), make_handler(token, writer))
        port = server.server_address[1]
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
        try:
            bad_client = PiHidClient("127.0.0.1", token="wrong-token", port=port)
            ok_bad, resp_bad = bad_client.send_key("a", action="tap")
            self.assertFalse(ok_bad)
            self.assertEqual(resp_bad.get("error"), "unauthorized")
            bad_client.close()

            good_client = PiHidClient("127.0.0.1", token=token, port=port)
            ok1, _ = good_client.send_key("a", action="tap", shift=True)
            ok2, _ = good_client.send_key("space", action="tap")
            good_client.release_all()
            good_client.close()
            self.assertTrue(ok1 and ok2)
            # tap a (2 reports) + tap space (2 reports) + release_all (1 report) = 5 reports
            self.assertEqual(len(writer.reports_written), 5)
            self.assertEqual(writer.reports_written[0][0], HID_MOD_LSHIFT)
            self.assertEqual(writer.reports_written[0][2], 0x04)
            self.assertEqual(writer.reports_written[2][2], 0x2C)
            self.assertEqual(writer.reports_written[4], bytes(8))
        finally:
            server.shutdown()
            server.server_close()


class TestAirKeysMarkerlessMapper(unittest.TestCase):
    def test_markerless_4_corner_save_reload_and_lookup(self) -> None:
        from pc.airkeys.airkeys_engine import DEFAULT_LAYOUT_PATH, BoardMapper

        with tempfile.TemporaryDirectory() as td:
            cpath = Path(td) / "corners.json"
            m = BoardMapper(layout_path=DEFAULT_LAYOUT_PATH, corners_path=cpath)
            # Simulate a tilted hand-drawn keyboard rectangle clicked in camera frame
            pts = [[180, 120], [1080, 100], [1160, 560], [120, 580]]
            self.assertTrue(m.set_manual_corners(pts, save=True))
            self.assertTrue(cpath.exists())

            m2 = BoardMapper(layout_path=DEFAULT_LAYOUT_PATH, corners_path=cpath)
            locked, n = m2.update_homography(np.zeros((720, 1280), dtype=np.uint8), mode="markerless")
            self.assertTrue(locked and n == 4)
            self.assertEqual(m2.lock_source, "markerless")

            # Verify keyboard center projects near middle keys (G/H/Y/U/SPACE)
            cx = (180 + 1080 + 1160 + 120) / 4.0
            cy = (120 + 100 + 560 + 580) / 4.0
            mm = m2.map_px_to_mm(cx, cy)
            self.assertIsNotNone(mm)
            ka = m2.kb_area
            self.assertAlmostEqual(mm[0], ka["x_mm"] + ka["w_mm"] * 0.5, delta=8.0)
            self.assertAlmostEqual(mm[1], ka["y_mm"] + ka["h_mm"] * 0.5, delta=8.0)

            # Verify every key's projected center maps cleanly back to itself
            for kid in ("Q", "A", "H", "M", "SPACE", "ENTER", "BACKSPACE", "LSHIFT"):
                k = next(x for x in m2.keys if x["id"] == kid)
                px = m2.map_mm_to_px(k["x_mm"] + k["w_mm"] * 0.5, k["y_mm"] + k["h_mm"] * 0.5)
                self.assertIsNotNone(px)
                back = m2.map_px_to_mm(px[0], px[1])
                hit = m2.lookup_key(back[0], back[1])
                self.assertIsNotNone(hit)
                self.assertEqual(hit["id"], kid)


if __name__ == "__main__":
    unittest.main()
