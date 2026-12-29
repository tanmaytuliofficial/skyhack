"""Generate printable A3 landscape AirKeys keyboard PDF with 4 ArUco markers + matching JSON layout.

Coordinate convention in keyboard_layout.json:
  Origin (0, 0) = TOP-LEFT corner of the A3 sheet (420 x 297 mm).
  +X goes RIGHT, +Y goes DOWN — matches OpenCV image coordinates 1:1.
  Print the generated PDF at 100% / "Actual Size" (NO "Fit to page").
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from reportlab.lib.colors import HexColor, black, white
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

PAGE_W_MM = 420.0
PAGE_H_MM = 297.0
MARKER_SIZE_MM = 32.0
MARKER_MARGIN_MM = 14.0
QUIET_ZONE_MM = 3.5
ARUCO_DICT_NAME = "DICT_4X4_50"

# Canonical ArUco markers (top-left origin mm): IDs 0=TL, 1=TR, 2=BR, 3=BL
def _build_markers() -> list[dict[str, Any]]:
    s = MARKER_SIZE_MM
    m = MARKER_MARGIN_MM
    specs = [
        (0, "TL", m, m),
        (1, "TR", PAGE_W_MM - m - s, m),
        (2, "BR", PAGE_W_MM - m - s, PAGE_H_MM - m - s),
        (3, "BL", m, PAGE_H_MM - m - s),
    ]
    markers: list[dict[str, Any]] = []
    for mid, corner_name, x, y in specs:
        markers.append(
            {
                "id": mid,
                "position": corner_name,
                "x_mm": round(x, 3),
                "y_mm": round(y, 3),
                "size_mm": s,
                "center_mm": [round(x + s * 0.5, 3), round(y + s * 0.5, 3)],
                # Exact clockwise order matching cv2.aruco output: [TL, TR, BR, BL]
                "corners_mm": [
                    [round(x, 3), round(y, 3)],
                    [round(x + s, 3), round(y, 3)],
                    [round(x + s, 3), round(y + s, 3)],
                    [round(x, 3), round(y + s, 3)],
                ],
            }
        )
    return markers


# ANSI-inspired 60% layout rows: tuple = (id, label, key_token, shifted_char, width_units)
_ROWS: list[list[tuple[str, str, str, str, float]]] = [
    [
        ("GRAVE", "`", "`", "~", 1.0),
        ("1", "1", "1", "!", 1.0),
        ("2", "2", "2", "@", 1.0),
        ("3", "3", "3", "#", 1.0),
        ("4", "4", "4", "$", 1.0),
        ("5", "5", "5", "%", 1.0),
        ("6", "6", "6", "^", 1.0),
        ("7", "7", "7", "&", 1.0),
        ("8", "8", "8", "*", 1.0),
        ("9", "9", "9", "(", 1.0),
        ("0", "0", "0", ")", 1.0),
        ("MINUS", "-", "-", "_", 1.0),
        ("EQUAL", "=", "=", "+", 1.0),
        ("BACKSPACE", "BKSP", "backspace", "", 2.0),
    ],
    [
        ("TAB", "TAB", "tab", "", 1.5),
        ("Q", "Q", "q", "Q", 1.0),
        ("W", "W", "w", "W", 1.0),
        ("E", "E", "e", "E", 1.0),
        ("R", "R", "r", "R", 1.0),
        ("T", "T", "t", "T", 1.0),
        ("Y", "Y", "y", "Y", 1.0),
        ("U", "U", "u", "U", 1.0),
        ("I", "I", "i", "I", 1.0),
        ("O", "O", "o", "O", 1.0),
        ("P", "P", "p", "P", 1.0),
        ("LBRACKET", "[", "[", "{", 1.0),
        ("RBRACKET", "]", "]", "}", 1.0),
        ("BACKSLASH", "\\", "\\", "|", 1.5),
    ],
    [
        ("CAPS", "CAPS", "caps_lock", "", 1.75),
        ("A", "A", "a", "A", 1.0),
        ("S", "S", "s", "S", 1.0),
        ("D", "D", "d", "D", 1.0),
        ("F", "F", "f", "F", 1.0),
        ("G", "G", "g", "G", 1.0),
        ("H", "H", "h", "H", 1.0),
        ("J", "J", "j", "J", 1.0),
        ("K", "K", "k", "K", 1.0),
        ("L", "L", "l", "L", 1.0),
        ("SEMICOLON", ";", ";", ":", 1.0),
        ("QUOTE", "'", "'", '"', 1.0),
        ("ENTER", "ENTER", "enter", "", 2.25),
    ],
    [
        ("LSHIFT", "SHIFT", "shift", "", 2.25),
        ("Z", "Z", "z", "Z", 1.0),
        ("X", "X", "x", "X", 1.0),
        ("C", "C", "c", "C", 1.0),
        ("V", "V", "v", "V", 1.0),
        ("B", "B", "b", "B", 1.0),
        ("N", "N", "n", "N", 1.0),
        ("M", "M", "m", "M", 1.0),
        ("COMMA", ",", ",", "<", 1.0),
        ("PERIOD", ".", ".", ">", 1.0),
        ("SLASH", "/", "/", "?", 1.0),
        ("RSHIFT", "SHIFT", "shift", "", 2.75),
    ],
    [
        ("SPACER_L", "", "", "", 3.75),
        ("SPACE", "SPACE", "space", " ", 7.5),
        ("SPACER_R", "", "", "", 3.75),
    ],
]


def build_layout_data() -> dict[str, Any]:
    """Compute exact mm geometry for markers and every keycap."""
    total_units = 15.0
    gap_mm = 2.6
    row_h_mm = 26.0
    row_gap_mm = 3.6
    kb_width_mm = 342.0  # Generous, comfortable full-size-feeling pitch (~22.8 mm/key) centered on A3
    kb_left_mm = (PAGE_W_MM - kb_width_mm) * 0.5
    kb_height_mm = len(_ROWS) * row_h_mm + (len(_ROWS) - 1) * row_gap_mm
    kb_top_mm = (PAGE_H_MM - kb_height_mm) * 0.5 + 4.0
    unit_w_mm = kb_width_mm / total_units

    keys: list[dict[str, Any]] = []
    for r_idx, row in enumerate(_ROWS):
        x_cursor = kb_left_mm
        y_mm = kb_top_mm + r_idx * (row_h_mm + row_gap_mm)
        for kid, label, key_tok, shifted, units in row:
            raw_w = units * unit_w_mm
            if not key_tok:
                x_cursor += raw_w
                continue
            kx = x_cursor + gap_mm * 0.5
            kw = raw_w - gap_mm
            keys.append(
                {
                    "id": kid,
                    "label": label,
                    "key": key_tok,
                    "shifted": shifted,
                    "row": r_idx,
                    "x_mm": round(kx, 3),
                    "y_mm": round(y_mm, 3),
                    "w_mm": round(kw, 3),
                    "h_mm": round(row_h_mm, 3),
                }
            )
            x_cursor += raw_w

    return {
        "schema": "buddy.airkeys.layout.v1",
        "page": {"format": "A3_LANDSCAPE", "width_mm": PAGE_W_MM, "height_mm": PAGE_H_MM},
        "aruco": {"dictionary": ARUCO_DICT_NAME, "marker_size_mm": MARKER_SIZE_MM, "markers": _build_markers()},
        "keyboard_area_mm": {
            "x_mm": round(kb_left_mm, 3),
            "y_mm": round(kb_top_mm, 3),
            "w_mm": round(kb_width_mm, 3),
            "h_mm": round(kb_height_mm, 3),
        },
        "keys": keys,
    }


def _rl_y(top_y_mm: float, h_mm: float) -> float:
    return (PAGE_H_MM - top_y_mm - h_mm) * mm


def generate_assets(out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    layout = build_layout_data()
    json_path = out_dir / "keyboard_layout.json"
    pdf_path = out_dir / "airkeys_a3_keyboard.pdf"

    json_path.write_text(json.dumps(layout, indent=2), encoding="utf-8")

    c = canvas.Canvas(str(pdf_path), pagesize=(PAGE_W_MM * mm, PAGE_H_MM * mm))
    c.setTitle("BUDDY AirKeys — Printable A3 Keyboard")

    # White background & crisp hairline outer registration frame
    c.setFillColor(white)
    c.rect(0, 0, PAGE_W_MM * mm, PAGE_H_MM * mm, stroke=0, fill=1)
    c.setStrokeColor(HexColor("#d0d0d4"))
    c.setLineWidth(0.5)
    c.rect(5 * mm, 5 * mm, (PAGE_W_MM - 10) * mm, (PAGE_H_MM - 10) * mm, stroke=1, fill=0)

    # Header instructions between top ArUco markers
    c.setFillColor(black)
    c.setFont("Helvetica-Bold", 15)
    c.drawCentredString((PAGE_W_MM * 0.5) * mm, (PAGE_H_MM - 25) * mm, "BUDDY  //  AIRKEYS  A3")
    c.setFillColor(HexColor("#55555a"))
    c.setFont("Helvetica", 8.5)
    c.drawCentredString(
        (PAGE_W_MM * 0.5) * mm,
        (PAGE_H_MM - 31.5) * mm,
        "PRINT AT 100% (ACTUAL SIZE)  ·  KEEP ALL 4 CORNER MARKERS FLAT, UNCOVERED & WELL LIT  ·  DO NOT FOLD",
    )

    # Draw 4 high-contrast ArUco markers (DICT_4X4_50, IDs 0..3) with clean white quiet zone
    aruco_dict = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    tmp_dir = out_dir / "_tmp_markers"
    tmp_dir.mkdir(exist_ok=True)
    for mk in layout["aruco"]["markers"]:
        mid = int(mk["id"])
        img_gray = cv2.aruco.generateImageMarker(aruco_dict, mid, 480)
        mp = tmp_dir / f"aruco_{mid}.png"
        cv2.imwrite(str(mp), img_gray)

        # Quiet zone frame
        qx = (mk["x_mm"] - QUIET_ZONE_MM) * mm
        qy = _rl_y(mk["y_mm"] - QUIET_ZONE_MM, mk["size_mm"] + 2 * QUIET_ZONE_MM)
        qs = (mk["size_mm"] + 2 * QUIET_ZONE_MM) * mm
        c.setFillColor(white)
        c.setStrokeColor(HexColor("#cccccc"))
        c.setLineWidth(0.4)
        c.rect(qx, qy, qs, qs, stroke=1, fill=1)

        # Exact marker image
        c.drawImage(
            ImageReader(str(mp)),
            mk["x_mm"] * mm,
            _rl_y(mk["y_mm"], mk["size_mm"]),
            width=mk["size_mm"] * mm,
            height=mk["size_mm"] * mm,
            mask="auto",
        )
        c.setFillColor(HexColor("#66666b"))
        c.setFont("Helvetica", 6.5)
        label_y = (PAGE_H_MM - mk["y_mm"] - mk["size_mm"] - 6.0) if mk["position"] in ("TL", "TR") else (PAGE_H_MM - mk["y_mm"] + 4.2)
        c.drawCentredString((mk["x_mm"] + mk["size_mm"] * 0.5) * mm, label_y * mm, f"ID {mid} · {mk['position']}")

    # Subtle outer keyboard mat frame
    ka = layout["keyboard_area_mm"]
    c.setStrokeColor(HexColor("#8e8e96"))
    c.setLineWidth(1.0)
    c.roundRect(
        (ka["x_mm"] - 4) * mm,
        _rl_y(ka["y_mm"] - 4, ka["h_mm"] + 8),
        (ka["w_mm"] + 8) * mm,
        (ka["h_mm"] + 8) * mm,
        3.5 * mm,
        stroke=1,
        fill=0,
    )

    # Render every keycap cleanly (monochrome ink-friendly bold outlines)
    for k in layout["keys"]:
        kx = k["x_mm"] * mm
        ky = _rl_y(k["y_mm"], k["h_mm"])
        kw = k["w_mm"] * mm
        kh = k["h_mm"] * mm

        is_mod = len(k["label"]) > 1
        c.setFillColor(HexColor("#f4f4f6") if is_mod else white)
        c.setStrokeColor(black)
        c.setLineWidth(1.1)
        c.roundRect(kx, ky, kw, kh, 2.2 * mm, stroke=1, fill=1)

        # Inner recessed bezel accent
        c.setStrokeColor(HexColor("#d8d8de"))
        c.setLineWidth(0.35)
        c.roundRect(kx + 1.2 * mm, ky + 1.2 * mm, kw - 2.4 * mm, kh - 2.4 * mm, 1.4 * mm, stroke=1, fill=0)

        # Primary key legend
        c.setFillColor(black)
        if is_mod:
            c.setFont("Helvetica-Bold", 8.5)
            c.drawCentredString(kx + kw * 0.5, ky + kh * 0.42, k["label"])
        else:
            c.setFont("Helvetica-Bold", 13)
            c.drawCentredString(kx + kw * 0.5, ky + kh * 0.36, k["label"])
            # Top-left secondary shifted symbol for non-alpha keys
            sh = k.get("shifted", "")
            if sh and sh != k["label"]:
                c.setFillColor(HexColor("#66666d"))
                c.setFont("Helvetica", 7.5)
                c.drawString(kx + 2.4 * mm, ky + kh - 5.2 * mm, sh)

        # Tactile homing bars on F and J
        if k["id"] in ("F", "J"):
            c.setStrokeColor(black)
            c.setLineWidth(1.3)
            c.line(kx + kw * 0.32, ky + 3.6 * mm, kx + kw * 0.68, ky + 3.6 * mm)

    # Bottom 50 mm scale check ruler (to verify 100% actual-size printing!)
    rx1 = (PAGE_W_MM * 0.5 - 25.0) * mm
    ry = 20.0 * mm
    c.setStrokeColor(black)
    c.setLineWidth(0.9)
    c.line(rx1, ry, rx1 + 50.0 * mm, ry)
    for tick_mm in range(0, 51, 5):
        tx = rx1 + tick_mm * mm
        th = (3.5 if tick_mm % 10 == 0 else 2.0) * mm
        c.line(tx, ry, tx, ry + th)
    c.setFillColor(HexColor("#444448"))
    c.setFont("Helvetica", 7.5)
    c.drawCentredString((PAGE_W_MM * 0.5) * mm, (ry - 4.0 * mm), "SCALE CHECK: MEASURE EXACTLY 50 mm (5.0 cm)  ·  BUDDY AIRKEYS LAYOUT v1")

    c.showPage()
    c.save()

    # Clean up temp marker PNGs
    for f in tmp_dir.glob("*.png"):
        f.unlink(missing_ok=True)
    tmp_dir.rmdir()
    return pdf_path, json_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate AirKeys A3 keyboard PDF + JSON layout")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path(__file__).resolve().parent / "assets",
        help="Output directory for airkeys_a3_keyboard.pdf and keyboard_layout.json",
    )
    args = parser.parse_args()
    pdf_path, json_path = generate_assets(args.out_dir)
    print(f"PDF  : {pdf_path} ({pdf_path.stat().st_size:,} bytes)")
    print(f"JSON : {json_path} ({json_path.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
