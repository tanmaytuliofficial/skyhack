"""Automated Phase 1 verification: perspective-warped ArUco homography, 3/4-marker occlusion, & MediaPipe load."""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

from pc.airkeys.airkeys_engine import (
    DEFAULT_LAYOUT_PATH,
    DEFAULT_MODEL_PATH,
    BoardMapper,
    _create_hand_landmarker,
    compose_debug_panel,
    draw_camera_debug,
    render_topdown_map,
)


def _render_synthetic_sheet(layout: dict, scale: float = 3.0) -> np.ndarray:
    w = int(round(layout["page"]["width_mm"] * scale))
    h = int(round(layout["page"]["height_mm"] * scale))
    img = np.full((h, w, 3), 252, dtype=np.uint8)
    adict = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    for m in layout["aruco"]["markers"]:
        px = int(round(m["size_mm"] * scale))
        mk = cv2.aruco.generateImageMarker(adict, int(m["id"]), px)
        x1 = int(round(m["x_mm"] * scale))
        y1 = int(round(m["y_mm"] * scale))
        img[y1 : y1 + px, x1 : x1 + px] = cv2.cvtColor(mk, cv2.COLOR_GRAY2BGR)
    for k in layout["keys"]:
        x1 = int(round(k["x_mm"] * scale))
        y1 = int(round(k["y_mm"] * scale))
        x2 = int(round((k["x_mm"] + k["w_mm"]) * scale))
        y2 = int(round((k["y_mm"] + k["h_mm"]) * scale))
        cv2.rectangle(img, (x1, y1), (x2, y2), (30, 30, 34), 2)
    return img


def main() -> None:
    layout = json.loads(DEFAULT_LAYOUT_PATH.read_text(encoding="utf-8"))
    scale = 3.0
    sheet = _render_synthetic_sheet(layout, scale=scale)
    sh, sw = sheet.shape[:2]

    # Perspective warp simulating tilted overhead desk webcam (1280x720)
    src_quad = np.array([[0, 0], [sw, 0], [sw, sh], [0, sh]], dtype=np.float32)
    dst_quad = np.array([[185, 95], [1110, 72], [1195, 650], [95, 668]], dtype=np.float32)
    M_true = cv2.getPerspectiveTransform(src_quad, dst_quad)
    cam = cv2.warpPerspective(sheet, M_true, (1280, 720), borderValue=(28, 28, 32))

    # 1) Full 4-marker homography test
    mapper = BoardMapper(DEFAULT_LAYOUT_PATH)
    gray = cv2.cvtColor(cam, cv2.COLOR_BGR2GRAY)
    locked, n_mk = mapper.update_homography(gray, force=True)
    print(f"TEST_4_MARKERS locked={locked} n_markers={n_mk}")
    assert locked and n_mk == 4

    check_ids = ("A", "H", "Q", "P", "Z", "M", "SPACE", "ENTER", "BACKSPACE", "LSHIFT", "RSHIFT")
    max_err_mm = 0.0
    hovered_demo = []
    for kid in check_ids:
        k = next(x for x in layout["keys"] if x["id"] == kid)
        cx_mm = k["x_mm"] + k["w_mm"] * 0.5
        cy_mm = k["y_mm"] + k["h_mm"] * 0.5
        pt_cam = cv2.perspectiveTransform(np.array([[[cx_mm * scale, cy_mm * scale]]], dtype=np.float32), M_true)[0, 0]
        got_mm = mapper.map_px_to_mm(float(pt_cam[0]), float(pt_cam[1]))
        assert got_mm is not None
        err = float(np.hypot(got_mm[0] - cx_mm, got_mm[1] - cy_mm))
        max_err_mm = max(max_err_mm, err)
        hit = mapper.lookup_key(got_mm[0], got_mm[1])
        assert hit is not None and hit["id"] == kid, f"Expected {kid}, got {hit}"
        if kid in ("G", "H", "SPACE"):
            hovered_demo.append({"hand_idx": len(hovered_demo), "px": (pt_cam[0], pt_cam[1]), "mm": got_mm, "pinch_ratio": 0.45, "key": hit})
    print(f"ALL_{len(check_ids)}_KEYS_EXACT max_reproj_err_mm={max_err_mm:.3f}")
    assert max_err_mm < 1.0

    # Render debug dashboard preview image
    cam_vis = draw_camera_debug(cam, mapper, [], hovered_demo)
    map_vis = render_topdown_map(mapper, hovered_demo, width_px=640)
    panel = compose_debug_panel(cam_vis, map_vis, 30.0, 18.4, n_mk, locked, hovered_demo)
    out_png = Path(__file__).resolve().parents[2] / "cache" / "airkeys_phase1_demo.png"
    out_png.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_png), panel)
    print(f"DEBUG_PREVIEW_OK {out_png} ({out_png.stat().st_size:,} bytes)")

    # 2) Occluded 3-marker test (cover bottom-right marker ID 2)
    cam_occ = cam.copy()
    m2 = next(m for m in layout["aruco"]["markers"] if m["id"] == 2)
    p1 = cv2.perspectiveTransform(np.array([[[m2["x_mm"] * scale - 8, m2["y_mm"] * scale - 8]]], dtype=np.float32), M_true)[0, 0]
    p2 = cv2.perspectiveTransform(np.array([[[(m2["x_mm"] + m2["size_mm"]) * scale + 8, (m2["y_mm"] + m2["size_mm"]) * scale + 8]]], dtype=np.float32), M_true)[0, 0]
    cv2.rectangle(cam_occ, (int(p1[0]), int(p1[1])), (int(p2[0]), int(p2[1])), (60, 60, 64), -1)
    mapper2 = BoardMapper(DEFAULT_LAYOUT_PATH)
    locked3, n_mk3 = mapper2.update_homography(cv2.cvtColor(cam_occ, cv2.COLOR_BGR2GRAY), force=True)
    print(f"TEST_3_MARKERS_OCCLUDED locked={locked3} n_markers={n_mk3}")
    assert locked3 and n_mk3 == 3

    # 3) MediaPipe HandLandmarker Tasks API load check
    mp, lm = _create_hand_landmarker(DEFAULT_MODEL_PATH, num_hands=2)
    mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(cam, cv2.COLOR_BGR2RGB))
    res = lm.detect_for_video(mp_img, 10)
    lm.close()
    print(f"MEDIAPIPE_LOAD_AND_DETECT_OK hands={len(res.hand_landmarks or [])}")
    print("PHASE1_ALL_CHECKS_PASS")


if __name__ == "__main__":
    main()
