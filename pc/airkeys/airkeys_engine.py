"""AirKeys Engine — ArUco + Markerless 4-corner keyboard tracking, pinch typing, ESP32 piezo & Pi USB HID.

Modes:
  - AUTO (default): uses ArUco markers when visible; automatically uses saved 4-corner markerless calibration otherwise.
  - MARKERLESS: click 4 corners (TL -> TR -> BR -> BL) directly in the camera feed; press G to show the tracing grid!
  - ARUCO: locks onto printed A3 ArUco sheet (DICT_4X4_50, IDs 0..3).

Controls (inside debug window):
  F8 or T  : Toggle typing ON / OFF (ALWAYS starts OFF for safety!)
  F9 / Esc : INSTANT KILL SWITCH (halts typing & releases Shift immediately)
  C        : Start 4-corner markerless calibration (click TL, TR, BR, BL)
  G        : Toggle full key-grid tracing overlay (to draw/align keys on blank paper!)
  M        : Cycle mode (AUTO -> MARKERLESS -> ARUCO)
  K        : Trigger ESP32 piezo threshold calibration (CAL)
  R        : Reset homography lock
  S        : Save debug snapshot PNG
  Q        : Quit cleanly
"""

from __future__ import annotations

import argparse
from collections import deque
import json
import math
from pathlib import Path
import time
from typing import Any

import cv2
import numpy as np

from pc.airkeys.hid_client import PiHidClient
from pc.airkeys.piezo_serial import FrameRingBuffer, PiezoSerialReader
from pc.airkeys.typing_controller import AirKeysTypingController, KeyEventSink

DEFAULT_LAYOUT_PATH = Path(__file__).resolve().parent / "assets" / "keyboard_layout.json"
DEFAULT_MODEL_PATH = Path(__file__).resolve().parents[2] / "models" / "hand_landmarker.task"
DEFAULT_CORNERS_PATH = Path(__file__).resolve().parents[2] / "data" / "airkeys_corners.json"

EMA_ALPHA = 0.35
PINCH_ON_THRESHOLD = 0.25
HAND_CONNECTIONS = (
    (0, 1), (1, 2), (2, 3), (3, 4),
    (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12),
    (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (17, 18), (18, 19), (19, 20),
    (0, 17),
)


class BoardMapper:
    """Maps camera pixels -> sheet mm -> key dict using ArUco OR 4 clicked markerless corners."""

    def __init__(
        self,
        layout_path: Path = DEFAULT_LAYOUT_PATH,
        corners_path: Path = DEFAULT_CORNERS_PATH,
    ) -> None:
        self.layout_path = Path(layout_path)
        self.corners_path = Path(corners_path)
        self.layout: dict[str, Any] = json.loads(self.layout_path.read_text(encoding="utf-8"))
        self.page_w_mm = float(self.layout["page"]["width_mm"])
        self.page_h_mm = float(self.layout["page"]["height_mm"])
        self.kb_area = self.layout["keyboard_area_mm"]
        self.keys: list[dict[str, Any]] = list(self.layout["keys"])
        self.markers_by_id: dict[int, dict[str, Any]] = {
            int(m["id"]): m for m in self.layout["aruco"]["markers"]
        }

        dict_name = str(self.layout["aruco"].get("dictionary", "DICT_4X4_50"))
        dict_id = getattr(cv2.aruco, dict_name, cv2.aruco.DICT_4X4_50)
        self.aruco_dict = cv2.aruco.getPredefinedDictionary(dict_id)
        params = cv2.aruco.DetectorParameters()
        params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
        self.detector = cv2.aruco.ArucoDetector(self.aruco_dict, params)

        self.homography: np.ndarray | None = None
        self.inv_homography: np.ndarray | None = None
        self.lock_source: str = "none"  # "aruco" | "markerless" | "none"
        self.locked_marker_count = 0
        self.last_lock_frame = -999
        self.last_corners_px: list[tuple[int, np.ndarray]] = []
        self.frame_idx = 0

        self.manual_corners_px: list[list[float]] = []
        self.manual_H: np.ndarray | None = None
        self.manual_inv_H: np.ndarray | None = None
        self.load_manual_corners()

    def reset(self) -> None:
        self.homography = None
        self.inv_homography = None
        self.locked_marker_count = 0
        self.last_lock_frame = -999
        self.last_corners_px = []
        self.lock_source = "none"

    def set_manual_corners(self, pts_px: list[tuple[float, float] | list[float]], save: bool = True) -> bool:
        """Fit homography from 4 clicked corners (TL, TR, BR, BL) directly onto the keyboard area mm."""
        if len(pts_px) != 4:
            return False
        src = np.asarray(pts_px, dtype=np.float32)
        ka = self.kb_area
        x0, y0, kw, kh = float(ka["x_mm"]), float(ka["y_mm"]), float(ka["w_mm"]), float(ka["h_mm"])
        dst = np.asarray([[x0, y0], [x0 + kw, y0], [x0 + kw, y0 + kh], [x0, y0 + kh]], dtype=np.float32)
        H = cv2.getPerspectiveTransform(src, dst)
        if H is None or not np.isfinite(H).all():
            return False
        try:
            inv_H = np.linalg.inv(H)
        except np.linalg.LinAlgError:
            return False
        self.manual_corners_px = [[float(p[0]), float(p[1])] for p in pts_px]
        self.manual_H = H / (H[2, 2] or 1.0)
        self.manual_inv_H = inv_H / (inv_H[2, 2] or 1.0)
        if save:
            try:
                self.corners_path.parent.mkdir(parents=True, exist_ok=True)
                self.corners_path.write_text(
                    json.dumps({"corners_px": self.manual_corners_px}, indent=2),
                    encoding="utf-8",
                )
            except Exception:
                pass
        return True

    def load_manual_corners(self) -> bool:
        if not self.corners_path.exists():
            return False
        try:
            data = json.loads(self.corners_path.read_text(encoding="utf-8"))
            pts = data.get("corners_px", [])
            if isinstance(pts, list) and len(pts) == 4:
                return self.set_manual_corners(pts, save=False)
        except Exception:
            pass
        return False

    def _activate_markerless(self) -> tuple[bool, int]:
        if self.manual_H is not None and self.manual_inv_H is not None:
            self.homography = self.manual_H
            self.inv_homography = self.manual_inv_H
            self.lock_source = "markerless"
            self.locked_marker_count = 4
            return True, 4
        return False, 0

    def update_homography(self, gray: np.ndarray, mode: str = "auto", force: bool = False) -> tuple[bool, int]:
        """Update board homography using ArUco, markerless clicked corners, or auto fallback."""
        self.frame_idx += 1
        m = (mode or "auto").lower()
        if m == "markerless":
            self.last_corners_px = []
            return self._activate_markerless()

        # Skip redundant ArUco detection for 2 frames while stably locked (boosts FPS to 30!)
        if (
            not force
            and self.lock_source == "aruco"
            and self.homography is not None
            and self.locked_marker_count == 4
            and (self.frame_idx - self.last_lock_frame) < 3
        ):
            return True, 4

        corners, ids, _ = self.detector.detectMarkers(gray)
        found_items: list[tuple[int, np.ndarray]] = []
        src_pts: list[list[float]] = []
        dst_pts: list[list[float]] = []

        if ids is not None and len(ids) > 0:
            for c, raw_id in zip(corners, ids.flatten()):
                mid = int(raw_id)
                if mid not in self.markers_by_id:
                    continue
                img_quad = np.asarray(c[0], dtype=np.float32)
                dst_quad = self.markers_by_id[mid]["corners_mm"]
                found_items.append((mid, img_quad))
                for pt_px, pt_mm in zip(img_quad, dst_quad):
                    src_pts.append([float(pt_px[0]), float(pt_px[1])])
                    dst_pts.append([float(pt_mm[0]), float(pt_mm[1])])

        self.last_corners_px = found_items
        n_markers = len(found_items)
        self.locked_marker_count = n_markers

        if n_markers >= 3 and len(src_pts) >= 12:
            H, _ = cv2.findHomography(
                np.asarray(src_pts, dtype=np.float32),
                np.asarray(dst_pts, dtype=np.float32),
                cv2.RANSAC,
                4.0,
            )
            if H is not None and np.isfinite(H).all():
                try:
                    inv_H = np.linalg.inv(H)
                    if np.isfinite(inv_H).all():
                        if self.lock_source == "aruco" and self.homography is not None and n_markers == 4:
                            H_b = self.homography * 0.65 + H * 0.35
                            self.homography = H_b / (H_b[2, 2] or 1.0)
                            self.inv_homography = np.linalg.inv(self.homography)
                        else:
                            self.homography = H / (H[2, 2] or 1.0)
                            self.inv_homography = inv_H / (inv_H[2, 2] or 1.0)
                        self.lock_source = "aruco"
                        self.last_lock_frame = self.frame_idx
                        return True, n_markers
                except np.linalg.LinAlgError:
                    pass

        if self.lock_source == "aruco" and self.homography is not None and (self.frame_idx - self.last_lock_frame) <= 90:
            return True, n_markers
        if m == "auto" and self.manual_H is not None:
            return self._activate_markerless()
        self.lock_source = "none"
        return False, n_markers

    def map_px_to_mm(self, px: float, py: float) -> tuple[float, float] | None:
        if self.homography is None:
            return None
        out = cv2.perspectiveTransform(np.array([[[px, py]]], dtype=np.float32), self.homography)[0, 0]
        if not np.isfinite(out).all():
            return None
        return float(out[0]), float(out[1])

    def map_mm_to_px(self, x_mm: float, y_mm: float) -> tuple[int, int] | None:
        if self.inv_homography is None:
            return None
        out = cv2.perspectiveTransform(np.array([[[x_mm, y_mm]]], dtype=np.float32), self.inv_homography)[0, 0]
        if not np.isfinite(out).all():
            return None
        return int(round(out[0])), int(round(out[1]))

    def lookup_key(self, x_mm: float, y_mm: float) -> dict[str, Any] | None:
        for k in self.keys:
            if k["x_mm"] <= x_mm <= (k["x_mm"] + k["w_mm"]) and k["y_mm"] <= y_mm <= (k["y_mm"] + k["h_mm"]):
                return k
        return None


def compute_pinch_ratio_py(landmarks) -> float:
    palm = max(1e-4, math.hypot(landmarks[0].x - landmarks[9].x, landmarks[0].y - landmarks[9].y))
    return math.hypot(landmarks[4].x - landmarks[8].x, landmarks[4].y - landmarks[8].y) / palm


def render_topdown_map(
    mapper: BoardMapper,
    fingers: list[dict[str, Any]],
    width_px: int = 640,
    shift_on: bool = False,
) -> np.ndarray:
    scale = width_px / mapper.page_w_mm
    height_px = int(round(mapper.page_h_mm * scale))
    canvas = np.full((height_px, width_px, 3), 10, dtype=np.uint8)
    hovered_ids = {f["key"]["id"] for f in fingers if f.get("key") is not None}

    cv2.rectangle(canvas, (2, 2), (width_px - 3, height_px - 3), (65, 65, 72), 1)
    if mapper.lock_source == "aruco":
        for m in mapper.markers_by_id.values():
            x1 = int(round(m["x_mm"] * scale))
            y1 = int(round(m["y_mm"] * scale))
            x2 = int(round((m["x_mm"] + m["size_mm"]) * scale))
            y2 = int(round((m["y_mm"] + m["size_mm"]) * scale))
            det = any(mid == int(m["id"]) for mid, _ in mapper.last_corners_px)
            col = (240, 240, 245) if det else (70, 70, 78)
            cv2.rectangle(canvas, (x1, y1), (x2, y2), col, 2 if det else 1)
            cv2.putText(canvas, f"M{m['id']}", (x1 + 6, y2 - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.42, col, 1, cv2.LINE_AA)

    for k in mapper.keys:
        x1 = int(round(k["x_mm"] * scale))
        y1 = int(round(k["y_mm"] * scale))
        x2 = int(round((k["x_mm"] + k["w_mm"]) * scale))
        y2 = int(round((k["y_mm"] + k["h_mm"]) * scale))
        is_hov = k["id"] in hovered_ids
        is_shift_lit = shift_on and k["key"] == "shift"
        if is_hov or is_shift_lit:
            cv2.rectangle(canvas, (x1, y1), (x2, y2), (250, 250, 252), -1)
            fg, bcol = (8, 8, 10), (255, 255, 255)
        else:
            cv2.rectangle(canvas, (x1, y1), (x2, y2), (26, 26, 30), -1)
            fg, bcol = (225, 225, 232), (98, 98, 106)
        cv2.rectangle(canvas, (x1, y1), (x2, y2), bcol, 1)
        lbl = str(k["label"])
        fscale = 0.34 if len(lbl) > 2 else 0.48
        (tw, th), _ = cv2.getTextSize(lbl, cv2.FONT_HERSHEY_SIMPLEX, fscale, 1)
        cv2.putText(canvas, lbl, (x1 + max(2, (x2 - x1 - tw) // 2), y1 + (y2 - y1 + th) // 2), cv2.FONT_HERSHEY_SIMPLEX, fscale, fg, 1, cv2.LINE_AA)

    for idx, f in enumerate(fingers):
        mm_pt = f.get("mm")
        if mm_pt is None:
            continue
        fx, fy = int(round(mm_pt[0] * scale)), int(round(mm_pt[1] * scale))
        pinched = f.get("pinch_ratio", 1.0) < PINCH_ON_THRESHOLD
        dot_col = (80, 200, 255) if pinched else (255, 255, 255)
        cv2.circle(canvas, (fx, fy), 8, (0, 0, 0), -1, cv2.LINE_AA)
        cv2.circle(canvas, (fx, fy), 6, dot_col, 2, cv2.LINE_AA)
        cv2.putText(canvas, f"H{idx+1}", (fx + 9, fy - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.38, dot_col, 1, cv2.LINE_AA)
    return canvas


def draw_camera_debug(
    frame: np.ndarray,
    mapper: BoardMapper,
    raw_hands: list[Any],
    fingers: list[dict[str, Any]],
    show_grid: bool = False,
    pending_clicks: list[tuple[int, int]] | None = None,
    calibrating: bool = False,
) -> np.ndarray:
    vis = frame.copy()
    h, w = vis.shape[:2]

    if mapper.inv_homography is not None:
        # Frame keyboard area in markerless mode, full sheet in ArUco mode
        if mapper.lock_source == "markerless":
            ka = mapper.kb_area
            box = [
                (ka["x_mm"], ka["y_mm"]),
                (ka["x_mm"] + ka["w_mm"], ka["y_mm"]),
                (ka["x_mm"] + ka["w_mm"], ka["y_mm"] + ka["h_mm"]),
                (ka["x_mm"], ka["y_mm"] + ka["h_mm"]),
            ]
        else:
            box = [(0, 0), (mapper.page_w_mm, 0), (mapper.page_w_mm, mapper.page_h_mm), (0, mapper.page_h_mm)]
        proj = [mapper.map_mm_to_px(x, y) for x, y in box]
        if all(p is not None for p in proj):
            cv2.polylines(vis, [np.array(proj, dtype=np.int32)], True, (230, 230, 236), 2, cv2.LINE_AA)

        # Tracing Grid Overlay: draw every keycap & label right onto the camera feed!
        if show_grid:
            for k in mapper.keys:
                kp = [
                    mapper.map_mm_to_px(k["x_mm"], k["y_mm"]),
                    mapper.map_mm_to_px(k["x_mm"] + k["w_mm"], k["y_mm"]),
                    mapper.map_mm_to_px(k["x_mm"] + k["w_mm"], k["y_mm"] + k["h_mm"]),
                    mapper.map_mm_to_px(k["x_mm"], k["y_mm"] + k["h_mm"]),
                ]
                if all(p is not None for p in kp):
                    poly = np.array(kp, dtype=np.int32)
                    cv2.polylines(vis, [poly], True, (20, 220, 120), 1, cv2.LINE_AA)
                    cx = int(poly[:, 0].mean())
                    cy = int(poly[:, 1].mean())
                    lbl = str(k["label"])
                    cv2.putText(vis, lbl, (cx - len(lbl) * 4, cy + 4), cv2.FONT_HERSHEY_SIMPLEX, 0.36, (20, 220, 120), 1, cv2.LINE_AA)

        for f in fingers:
            k = f.get("key")
            if not k:
                continue
            kp = [
                mapper.map_mm_to_px(k["x_mm"], k["y_mm"]),
                mapper.map_mm_to_px(k["x_mm"] + k["w_mm"], k["y_mm"]),
                mapper.map_mm_to_px(k["x_mm"] + k["w_mm"], k["y_mm"] + k["h_mm"]),
                mapper.map_mm_to_px(k["x_mm"], k["y_mm"] + k["h_mm"]),
            ]
            if all(p is not None for p in kp):
                overlay = vis.copy()
                poly = np.array(kp, dtype=np.int32)
                cv2.fillPoly(overlay, [poly], (30, 30, 36))
                cv2.addWeighted(overlay, 0.30, vis, 0.70, 0, vis)
                cv2.polylines(vis, [poly], True, (20, 220, 120), 2, cv2.LINE_AA)

    for mid, quad in mapper.last_corners_px:
        pts = quad.astype(np.int32)
        cv2.polylines(vis, [pts], True, (20, 220, 120), 2, cv2.LINE_AA)
        lx, ly = int(pts[0, 0]), max(14, int(pts[0, 1]) - 6)
        cv2.putText(vis, f"ID{mid}", (lx, ly), cv2.FONT_HERSHEY_SIMPLEX, 0.50, (20, 220, 120), 2, cv2.LINE_AA)

    for lm in raw_hands:
        for a, b in HAND_CONNECTIONS:
            cv2.line(vis, (int(lm[a].x * w), int(lm[a].y * h)), (int(lm[b].x * w), int(lm[b].y * h)), (190, 190, 198), 1, cv2.LINE_AA)
        ix, iy = int(lm[8].x * w), int(lm[8].y * h)
        cv2.circle(vis, (ix, iy), 6, (255, 255, 255), -1, cv2.LINE_AA)
        cv2.circle(vis, (ix, iy), 9, (12, 12, 14), 1, cv2.LINE_AA)

    # Interactive 4-corner markerless click guide
    if calibrating:
        corner_names = ("TL (Top-Left)", "TR (Top-Right)", "BR (Bottom-Right)", "BL (Bottom-Left)")
        clicked = pending_clicks or []
        idx = len(clicked)
        prompt = f"CLICK CORNER {idx+1}/4: {corner_names[min(3, idx)]}"
        cv2.rectangle(vis, (12, 12), (430, 46), (12, 12, 16), -1)
        cv2.putText(vis, prompt, (22, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.58, (255, 255, 255), 1, cv2.LINE_AA)
        for ci, (px, py) in enumerate(clicked):
            cv2.circle(vis, (int(px), int(py)), 7, (20, 220, 120), -1, cv2.LINE_AA)
            cv2.putText(vis, str(ci + 1), (int(px) + 10, int(py) - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (20, 220, 120), 2, cv2.LINE_AA)
        if len(clicked) >= 2:
            cv2.polylines(vis, [np.array(clicked, dtype=np.int32)], False, (20, 220, 120), 2, cv2.LINE_AA)
    return vis


def compose_debug_panel(
    cam_vis: np.ndarray,
    map_vis: np.ndarray,
    fps: float,
    latency_ms: float,
    lock_src: str,
    n_markers: int,
    fingers: list[dict[str, Any]],
    typing_enabled: bool,
    shift_on: bool,
    last_typed: str,
    mode: str,
    piezo_connected: bool = False,
    hid_connected: bool = False,
) -> np.ndarray:
    target_h = 460
    cw = int(round(cam_vis.shape[1] * (target_h / cam_vis.shape[0])))
    mw = int(round(map_vis.shape[1] * (target_h / map_vis.shape[0])))
    body = np.hstack([cv2.resize(cam_vis, (cw, target_h)), cv2.resize(map_vis, (mw, target_h))])
    bar_h = 54
    out = np.full((target_h + bar_h, body.shape[1], 3), 8, dtype=np.uint8)
    out[bar_h:, :] = body
    cv2.line(out, (0, bar_h - 1), (out.shape[1], bar_h - 1), (75, 75, 82), 1)

    hov_str = " + ".join(f["key"]["label"] for f in fingers if f.get("key")) or "-"
    lock_txt = "MARK-LESS" if lock_src == "markerless" else (f"ARUCO {n_markers}/4" if lock_src == "aruco" else "UNLOCKED")
    typ_txt = ("ON" + (" [SHIFT]" if shift_on else "")) if typing_enabled else "OFF"
    typ_col = (120, 240, 160) if typing_enabled else (190, 190, 200)
    top_l = f"AIRKEYS [{mode.upper()}] | FPS:{fps:4.1f} | LAT:{latency_ms:4.1f}ms | {lock_txt} | HOVER:{hov_str} | LAST:{last_typed or '-'}"
    bot_l = f"TYPING: {typ_txt}  |  F8/T:Toggle  F9/Esc:KILL  C:4-Corner  G:Grid  M:Mode  K:PiezoCal  Q:Quit  |  PIEZO:{'ON' if piezo_connected else 'OFF'}  HID:{'ON' if hid_connected else 'LOCAL'}"
    cv2.putText(out, top_l, (12, 21), cv2.FONT_HERSHEY_SIMPLEX, 0.46, (248, 248, 250), 1, cv2.LINE_AA)
    cv2.putText(out, bot_l, (12, 43), cv2.FONT_HERSHEY_SIMPLEX, 0.41, typ_col, 1, cv2.LINE_AA)
    return out


def _create_hand_landmarker(model_path: Path, num_hands: int = 2):
    import mediapipe as mp
    from mediapipe.tasks import python as mp_py
    from mediapipe.tasks.python import vision

    if not model_path.exists():
        raise FileNotFoundError(f"Missing HandLandmarker model at {model_path}.")
    options = vision.HandLandmarkerOptions(
        base_options=mp_py.BaseOptions(model_asset_path=str(model_path)),
        running_mode=vision.RunningMode.VIDEO,
        num_hands=num_hands,
        min_hand_detection_confidence=0.5,
        min_hand_presence_confidence=0.5,
        min_tracking_confidence=0.5,
    )
    return mp, vision.HandLandmarker.create_from_options(options)


def _read_env_token() -> str:
    import os

    tok = os.getenv("SKYDIVE_AUTH_TOKEN", "").strip()
    if tok:
        return tok
    env_p = Path(__file__).resolve().parents[2] / ".env"
    if env_p.exists():
        for line in env_p.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("SKYDIVE_AUTH_TOKEN="):
                return line.split("=", 1)[1].strip()
    return ""


def run_camera_loop(
    camera_index: int = 0,
    width: int = 1280,
    height: int = 720,
    mode: str = "auto",
    serial_port: str = "",
    pi_hid_host: str = "",
    pi_hid_port: int = 9005,
    layout_path: Path = DEFAULT_LAYOUT_PATH,
    model_path: Path = DEFAULT_MODEL_PATH,
    show_grid: bool = False,
    no_window: bool = False,
    max_frames: int = 0,
) -> None:
    mapper = BoardMapper(layout_path)
    mp, landmarker = _create_hand_landmarker(model_path, num_hands=2)

    hid_client = None
    if pi_hid_host:
        hid_client = PiHidClient(host=pi_hid_host, token=_read_env_token(), port=pi_hid_port)
    sink = KeyEventSink(hid_client=hid_client, enable_local=(hid_client is None))
    typer = AirKeysTypingController(sink=sink)  # typing_enabled starts FALSE!
    typer.start_global_hotkeys()

    frame_buf = FrameRingBuffer(max_age_sec=1.5, max_frames=90)
    piezo: PiezoSerialReader | None = None
    if serial_port:
        piezo = PiezoSerialReader(
            port=serial_port,
            frame_buffer=frame_buf,
            on_tap=lambda key_dict, _peak: typer.emit_key(key_dict),
        )
        try:
            piezo.start()
        except Exception as exc:
            print(f"Warning: could not open ESP32 serial {serial_port}: {exc}")

    cap = None
    for attempt in range(4):
        c = cv2.VideoCapture(camera_index, cv2.CAP_DSHOW)
        if not c.isOpened():
            c.release()
            c = cv2.VideoCapture(camera_index)
        if c.isOpened():
            cap = c
            break
        c.release()
        time.sleep(0.45)
    if cap is None:
        typer.stop_global_hotkeys()
        if piezo:
            piezo.stop()
        landmarker.close()
        raise RuntimeError(f"Could not open camera index {camera_index} (close other apps using webcam and retry).")

    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    cap.set(cv2.CAP_PROP_FPS, 30)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

    win_name = "BUDDY AirKeys"
    calibrating = False
    pending_clicks: list[tuple[int, int]] = []
    cam_disp_scale = {"scale": 1.0, "cam_w": width}
    modes = ("auto", "markerless", "aruco")
    cur_mode = mode if mode in modes else "auto"

    def _on_mouse(event, mx, my, _flags, _param) -> None:
        nonlocal calibrating
        if not calibrating or event != cv2.EVENT_LBUTTONDOWN:
            return
        if mx >= int(round(cam_disp_scale["cam_w"])):
            return
        # Map display coordinates back to original camera frame coordinates
        inv_s = 1.0 / max(0.01, cam_disp_scale["scale"])
        px = int(round(mx * inv_s))
        py = max(0, int(round((my - 54) * inv_s)))
        pending_clicks.append((px, py))
        if len(pending_clicks) == 4:
            if mapper.set_manual_corners(pending_clicks, save=True):
                nonlocal cur_mode, show_grid
                cur_mode = "markerless"
                show_grid = True
                print("Saved 4-corner markerless calibration! Press G to hide grid, F8/T to enable typing.")
            pending_clicks.clear()
            calibrating = False

    if not no_window:
        cv2.namedWindow(win_name, cv2.WINDOW_NORMAL)
        cv2.setWindowProperty(win_name, cv2.WND_PROP_TOPMOST, 1)
        cv2.setMouseCallback(win_name, _on_mouse)
    brought_to_front = False

    smooth_mm: dict[int, tuple[float, float]] = {}
    frame_times: deque[float] = deque(maxlen=30)
    lat_ms_hist: deque[float] = deque(maxlen=20)
    t_start = time.monotonic()
    last_ts_ms = -1
    frames_done = 0
    shots_dir = Path(__file__).resolve().parents[2] / "data" / "screenshots"

    try:
        while True:
            t0 = time.perf_counter()
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            fh, fw = frame.shape[:2]

            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            locked, n_markers = mapper.update_homography(gray, mode=cur_mode)

            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
            ts_ms = max(last_ts_ms + 1, int((time.monotonic() - t_start) * 1000))
            last_ts_ms = ts_ms
            res = landmarker.detect_for_video(mp_img, ts_ms)
            raw_hands = list(res.hand_landmarks or [])

            fingers: list[dict[str, Any]] = []
            seen_ids: set[int] = set()
            now_m = time.monotonic()
            for idx, lm in enumerate(raw_hands):
                seen_ids.add(idx)
                ix, iy = lm[8].x * fw, lm[8].y * fh
                mm_raw = mapper.map_px_to_mm(ix, iy)
                key_hit = None
                mm_smooth = None
                pr = compute_pinch_ratio_py(lm)
                if mm_raw is not None:
                    prev = smooth_mm.get(idx)
                    mm_smooth = mm_raw if prev is None else (
                        prev[0] + (mm_raw[0] - prev[0]) * EMA_ALPHA,
                        prev[1] + (mm_raw[1] - prev[1]) * EMA_ALPHA,
                    )
                    smooth_mm[idx] = mm_smooth
                    key_hit = mapper.lookup_key(mm_smooth[0], mm_smooth[1])
                fingers.append({"hand_idx": idx, "px": (ix, iy), "mm": mm_smooth, "pinch_ratio": pr, "key": key_hit})
                # Pinch typing (disabled cleanly when piezo serial is active unless user toggles)
                if piezo is None or not piezo.connected:
                    typer.update_hand_pinch(idx, pr, key_hit, now=now_m)

            for stale in [k for k in smooth_mm if k not in seen_ids]:
                del smooth_mm[stale]
            typer.clear_missing_hands(seen_ids)
            frame_buf.push(now_m, fingers)

            lat_ms = (time.perf_counter() - t0) * 1000.0
            lat_ms_hist.append(lat_ms)
            frame_times.append(now_m)
            fps = ((len(frame_times) - 1) / (frame_times[-1] - frame_times[0])) if len(frame_times) >= 2 and frame_times[-1] > frame_times[0] else 0.0
            avg_lat = sum(lat_ms_hist) / len(lat_ms_hist)
            frames_done += 1

            if not no_window:
                target_h = 460
                cam_disp_scale["scale"] = target_h / float(fh)
                cam_disp_scale["cam_w"] = int(round(fw * cam_disp_scale["scale"]))
                cam_vis = draw_camera_debug(frame, mapper, raw_hands, fingers, show_grid=show_grid, pending_clicks=pending_clicks, calibrating=calibrating)
                map_vis = render_topdown_map(mapper, fingers, width_px=640, shift_on=typer.shift_sticky)
                panel = compose_debug_panel(
                    cam_vis, map_vis, fps, avg_lat, mapper.lock_source, n_markers, fingers,
                    typing_enabled=typer.typing_enabled, shift_on=typer.shift_sticky,
                    last_typed=typer.last_typed_label, mode=cur_mode,
                    piezo_connected=bool(piezo and piezo.connected),
                    hid_connected=bool(hid_client and hid_client.connected),
                )
                cv2.imshow(win_name, panel)
                if not brought_to_front:
                    brought_to_front = True
                    try:
                        import ctypes as _ct
                        _h = _ct.windll.user32.FindWindowW(None, win_name)
                        if _h:
                            _ct.windll.user32.ShowWindow(_h, 9)
                            _ct.windll.user32.SetForegroundWindow(_h)
                        # Drop topmost after popping up so user can switch to Notepad cleanly!
                        cv2.setWindowProperty(win_name, cv2.WND_PROP_TOPMOST, 0)
                    except Exception:
                        pass
                k = cv2.waitKey(1) & 0xFF
                if k == ord("q"):
                    break
                if k == 27:  # Esc = INSTANT KILL SWITCH (press Q to quit)
                    typer.emergency_stop()
                    calibrating = False
                    pending_clicks.clear()
                elif k == ord("t"):
                    typer.toggle_enabled()
                elif k == ord("c"):
                    calibrating = True
                    pending_clicks.clear()
                elif k == ord("g"):
                    show_grid = not show_grid
                elif k == ord("m"):
                    cur_mode = modes[(modes.index(cur_mode) + 1) % len(modes)]
                elif k == ord("k") and piezo and piezo.connected:
                    piezo.calibrate_threshold()
                    print("ESP32 piezo calibration requested (keep table still for 2s)...")
                elif k == ord("r"):
                    mapper.reset()
                elif k == ord("s"):
                    shots_dir.mkdir(parents=True, exist_ok=True)
                    sp = shots_dir / f"airkeys_debug_{int(time.time())}.png"
                    cv2.imwrite(str(sp), panel)
                    print(f"Saved snapshot: {sp}")
            elif frames_done % 30 == 0:
                print(f"frames={frames_done} fps={fps:.1f} lat={avg_lat:.1f}ms lock={mapper.lock_source}")

            if max_frames > 0 and frames_done >= max_frames:
                break
    finally:
        typer.emergency_stop()
        typer.stop_global_hotkeys()
        if piezo:
            piezo.stop()
        if hid_client:
            hid_client.close()
        cap.release()
        landmarker.close()
        if not no_window:
            cv2.destroyAllWindows()


def main() -> None:
    parser = argparse.ArgumentParser(description="BUDDY AirKeys — Paper Keyboard Engine")
    parser.add_argument("--camera", type=int, default=0)
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=720)
    parser.add_argument("--mode", choices=("auto", "markerless", "aruco"), default="auto")
    parser.add_argument("--grid", action="store_true", help="Show key-grid tracing overlay on camera feed")
    parser.add_argument("--serial", default="", help="ESP32 piezo COM port (e.g. COM3)")
    parser.add_argument("--pi-hid", default="", help="Raspberry Pi HID server IP (uses SKYDIVE_AUTH_TOKEN)")
    parser.add_argument("--pi-hid-port", type=int, default=9005)
    parser.add_argument("--layout", type=Path, default=DEFAULT_LAYOUT_PATH)
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL_PATH)
    parser.add_argument("--no-window", action="store_true")
    parser.add_argument("--max-frames", type=int, default=0)
    args = parser.parse_args()
    run_camera_loop(
        camera_index=args.camera,
        width=args.width,
        height=args.height,
        mode=args.mode,
        serial_port=args.serial,
        pi_hid_host=args.pi_hid,
        pi_hid_port=args.pi_hid_port,
        layout_path=args.layout,
        model_path=args.model,
        show_grid=args.grid,
        no_window=args.no_window,
        max_frames=args.max_frames,
    )


if __name__ == "__main__":
    main()
