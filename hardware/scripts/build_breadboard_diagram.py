#!/usr/bin/env python3
"""
Generate EarShot Breadboard Diagram (docs/breadboard-diagram.svg and .png)
matching PilotLight's clean visual breadboard style.
"""

import os
import subprocess

DOCS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "docs"))
os.makedirs(DOCS_DIR, exist_ok=True)
SVG_PATH = os.path.join(DOCS_DIR, "breadboard-diagram.svg")
PNG_PATH = os.path.join(DOCS_DIR, "breadboard-diagram.png")

COLS = 45
COL_X0 = 150
DX = 30
ROW_Y = {
    "top_gnd": 253,
    "top_vcc": 303,
    "a": 338, "b": 368, "c": 398, "d": 428, "e": 458,
    "f": 508, "g": 538, "h": 568, "i": 598, "j": 628,
    "bot_vcc": 648,
    "bot_gnd": 691,
}


def cx(col):
    return COL_X0 + (col - 1) * DX


def hole(x, y):
    return f'<rect x="{x - 3.3:.1f}" y="{y - 3.3:.1f}" width="6.6" height="6.6" rx="1.2" fill="#334155"/>'


def wire_path(pts, color, width=4.0):
    d = "M " + " L ".join(f"{x:.1f} {y:.1f}" for x, y in pts)
    return (
        f'<path d="{d}" fill="none" stroke="#0f172a" stroke-width="{width + 2:.1f}" stroke-linecap="round" stroke-linejoin="round" opacity="0.2"/>'
        f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width:.1f}" stroke-linecap="round" stroke-linejoin="round"/>'
    )


def build():
    els = []
    # Header
    els.append('<rect width="100%" height="100%" fill="#f8fafc"/>')
    els.append('<rect x="24" y="18" width="1512" height="68" rx="12" fill="#0f172a"/>')
    els.append('<text x="48" y="47" font-size="22" font-weight="800" fill="#f8fafc">EarShot — Bench Prototype Breadboard Diagram</text>')
    els.append('<text x="48" y="70" font-size="13" fill="#94a3b8">Seeed Studio XIAO ESP32-C6 (Top View, USB-C Left)  •  Top (+) = 3.3V Logic  •  Both (-) = GND  •  INMP441 I2S Mic + SK6812 + Button + Piezo</text>')

    # Breadboard base
    els.append('<rect x="115" y="230" width="1400" height="484" rx="12" fill="#f1f5f9" stroke="#cbd5e1" stroke-width="2.5"/>')
    els.append('<rect x="123" y="468" width="1384" height="28" rx="4" fill="#e2e8f0" stroke="#cbd5e1" stroke-width="1"/>')
    els.append('<line x1="135" y1="253" x2="1495" y2="253" stroke="#2563eb" stroke-width="2.5"/>')
    els.append('<line x1="135" y1="303" x2="1495" y2="303" stroke="#dc2626" stroke-width="2.5"/>')
    els.append('<line x1="135" y1="648" x2="1495" y2="648" stroke="#dc2626" stroke-width="2.5"/>')
    els.append('<line x1="135" y1="691" x2="1495" y2="691" stroke="#2563eb" stroke-width="2.5"/>')

    els.append('<text x="103" y="258" text-anchor="end" font-size="12" font-weight="800" fill="#2563eb">GND (-)</text>')
    els.append('<text x="103" y="308" text-anchor="end" font-size="12" font-weight="800" fill="#dc2626">3.3V (+)</text>')
    els.append('<text x="103" y="653" text-anchor="end" font-size="12" font-weight="800" fill="#dc2626">3.3V (+)</text>')
    els.append('<text x="103" y="696" text-anchor="end" font-size="12" font-weight="800" fill="#2563eb">GND (-)</text>')

    for r in ["a", "b", "c", "d", "e", "f", "g", "h", "i", "j"]:
        y = ROW_Y[r] + 4
        els.append(f'<text x="126" y="{y}" text-anchor="middle" font-size="10.5" font-weight="700" fill="#64748b">{r}</text>')
        els.append(f'<text x="1504" y="{y}" text-anchor="middle" font-size="10.5" font-weight="700" fill="#64748b">{r}</text>')

    for col in range(1, COLS + 1):
        x = cx(col)
        if col == 1 or col % 5 == 0:
            els.append(f'<text x="{x}" y="324" text-anchor="middle" font-size="10.5" font-weight="700" fill="#475569">{col}</text>')
            els.append(f'<text x="{x}" y="642" text-anchor="middle" font-size="10.5" font-weight="700" fill="#475569">{col}</text>')
        for r in ["top_gnd", "top_vcc", "a", "b", "c", "d", "e", "f", "g", "h", "i", "j", "bot_vcc", "bot_gnd"]:
            els.append(hole(x, ROW_Y[r]))

    # --- Wires (under components where clean) ---
    # Bridge GND & 3V3 rails at col 2 & col 3
    els.append(wire_path([(cx(2), ROW_Y["top_gnd"]), (cx(2), ROW_Y["bot_gnd"])], "#1e293b"))
    els.append(wire_path([(cx(3), ROW_Y["top_vcc"]), (cx(3), ROW_Y["bot_vcc"])], "#dc2626"))

    # XIAO 3V3 (col 17, row e) -> Top 3.3V rail, GND (col 16, row e) -> Top GND rail
    els.append(wire_path([(cx(17), ROW_Y["d"]), (cx(17), ROW_Y["top_vcc"])], "#dc2626"))
    els.append(wire_path([(cx(16), ROW_Y["d"]), (cx(16), ROW_Y["top_gnd"])], "#1e293b"))

    # INMP441 Mic (cols 5..10, row i)
    # col 5: VDD -> bot_vcc (3.3V), col 6: GND -> bot_gnd, col 7: L/R -> bot_gnd
    els.append(wire_path([(cx(5), ROW_Y["j"]), (cx(5), ROW_Y["bot_vcc"])], "#dc2626"))
    els.append(wire_path([(cx(6), ROW_Y["j"]), (cx(6), ROW_Y["bot_gnd"])], "#1e293b"))
    els.append(wire_path([(cx(7), ROW_Y["j"]), (cx(7), ROW_Y["bot_gnd"])], "#1e293b"))
    # col 8: SCK -> D0 (col 15, row g)
    els.append(wire_path([(cx(8), ROW_Y["h"]), (cx(8), ROW_Y["g"]), (cx(15), ROW_Y["g"])], "#f97316"))
    # col 9: WS -> D1 (col 16, row h)
    els.append(wire_path([(cx(9), ROW_Y["h"]), (cx(16), ROW_Y["h"])], "#eab308"))
    # col 10: SD -> D2 (col 17, row i)
    els.append(wire_path([(cx(10), ROW_Y["j"]), (cx(10), 613), (cx(17), 613), (cx(17), ROW_Y["i"])], "#16a34a"))

    # SK6812 RGBW Puck (cols 26..28, row g)
    els.append(wire_path([(cx(26), ROW_Y["h"]), (cx(26), ROW_Y["bot_vcc"])], "#dc2626"))
    els.append(wire_path([(cx(27), ROW_Y["h"]), (cx(27), ROW_Y["g"]), (cx(18), ROW_Y["g"])], "#9333ea"))
    els.append(wire_path([(cx(28), ROW_Y["h"]), (cx(28), ROW_Y["bot_gnd"])], "#1e293b"))

    # SW1 Learn Button (cols 32..34, top side row c..e -> D8 col 20 row c)
    els.append(wire_path([(cx(32), ROW_Y["c"]), (cx(20), ROW_Y["c"])], "#06b6d4"))
    els.append(wire_path([(cx(34), ROW_Y["c"]), (cx(34), ROW_Y["top_gnd"])], "#1e293b"))

    # BZ1 Piezo Buzzer (cols 38..40, top side row d -> D9 col 19 row b)
    els.append(wire_path([(cx(38), ROW_Y["b"]), (cx(19), ROW_Y["b"])], "#ec4899"))
    els.append(wire_path([(cx(40), ROW_Y["d"]), (cx(40), ROW_Y["top_gnd"])], "#1e293b"))

    # --- Components ---
    # Decoupling Caps at col 12 (10uF + 100nF)
    els.append(f'<circle cx="{cx(12)}" cy="{(ROW_Y["top_gnd"]+ROW_Y["top_vcc"])/2}" r="11" fill="#0f172a" stroke="#64748b" stroke-width="2"/>')
    els.append(f'<text x="{cx(12)}" y="220" text-anchor="middle" font-size="11" font-weight="700" fill="#334155">10µF + 100nF</text>')

    # XIAO ESP32-C6 (cols 15..21, rows e..f)
    ux0, ux1 = cx(15) - 14, cx(21) + 14
    uy0, uy1 = ROW_Y["e"] - 14, ROW_Y["f"] + 14
    els.append(f'<rect x="{ux0}" y="{uy0}" width="{ux1-ux0}" height="{uy1-uy0}" rx="8" fill="#1e293b" stroke="#0f172a" stroke-width="2"/>')
    els.append(f'<rect x="{ux0-12}" y="{(uy0+uy1)/2-14}" width="16" height="28" rx="3" fill="#94a3b8" stroke="#475569" stroke-width="1.5"/>')
    els.append(f'<text x="{(ux0+ux1)/2}" y="{(uy0+uy1)/2-2}" text-anchor="middle" font-size="13" font-weight="800" fill="#f8fafc">XIAO ESP32-C6</text>')
    els.append(f'<text x="{(ux0+ux1)/2}" y="{(uy0+uy1)/2+14}" text-anchor="middle" font-size="10" fill="#94a3b8">USB-C Left</text>')

    # Pin callouts on XIAO
    top_pins = [(15, "5V"), (16, "GND"), (17, "3V3"), (18, "D10"), (19, "D9"), (20, "D8"), (21, "D7")]
    bot_pins = [(15, "D0"), (16, "D1"), (17, "D2"), (18, "D3"), (19, "D4"), (20, "D5"), (21, "D6")]
    for c, lbl in top_pins:
        els.append(f'<text x="{cx(c)}" y="{uy0-6}" text-anchor="middle" font-size="9.5" font-weight="700" fill="#334155">{lbl}</text>')
    for c, lbl in bot_pins:
        els.append(f'<text x="{cx(c)}" y="{uy1+13}" text-anchor="middle" font-size="9.5" font-weight="700" fill="#334155">{lbl}</text>')

    # INMP441 Mic Module (cols 5..10, row i)
    mx0, mx1 = cx(5) - 14, cx(10) + 14
    els.append(f'<rect x="{mx0}" y="{ROW_Y["i"]-16}" width="{mx1-mx0}" height="34" rx="6" fill="#7c3aed" stroke="#4c1d95" stroke-width="2"/>')
    els.append(f'<circle cx="{(mx0+mx1)/2}" cy="{ROW_Y["i"]+1}" r="7" fill="#e2e8f0" stroke="#334155" stroke-width="1.5"/>')
    els.append(f'<text x="{(mx0+mx1)/2}" y="{ROW_Y["i"]-24}" text-anchor="middle" font-size="12" font-weight="800" fill="#5b21b6">INMP441 I2S Mic</text>')
    for c, lbl in [(5, "VDD"), (6, "GND"), (7, "L/R"), (8, "SCK"), (9, "WS"), (10, "SD")]:
        els.append(f'<text x="{cx(c)}" y="{ROW_Y["j"]+18}" text-anchor="middle" font-size="9" font-weight="700" fill="#4c1d95">{lbl}</text>')

    # SK6812 RGBW Puck (cols 26..28, row i)
    lx = cx(27)
    els.append(f'<circle cx="{lx}" cy="{ROW_Y["i"]}" r="22" fill="#f8fafc" stroke="#9333ea" stroke-width="2.5"/>')
    els.append(f'<rect x="{lx-7}" y="{ROW_Y["i"]-7}" width="14" height="14" rx="2" fill="#fde047" stroke="#ca8a04" stroke-width="1.5"/>')
    els.append(f'<text x="{lx}" y="{ROW_Y["i"]-30}" text-anchor="middle" font-size="11.5" font-weight="800" fill="#6b21a8">SK6812 RGBW</text>')

    # Tactile Button SW1 (cols 32..34, row d)
    bx0, bx1 = cx(32) - 8, cx(34) + 8
    els.append(f'<rect x="{bx0}" y="{ROW_Y["d"]-12}" width="{bx1-bx0}" height="24" rx="4" fill="#334155" stroke="#0f172a" stroke-width="1.5"/>')
    els.append(f'<circle cx="{cx(33)}" cy="{ROW_Y["d"]}" r="7" fill="#06b6d4"/>')
    els.append(f'<text x="{cx(33)}" y="{ROW_Y["d"]-20}" text-anchor="middle" font-size="11.5" font-weight="800" fill="#0e7490">SW1 Learn / Reset</text>')

    # Optional Piezo Buzzer BZ1 (cols 38..40, row d)
    els.append(f'<circle cx="{cx(39)}" cy="{ROW_Y["d"]}" r="18" fill="#1e293b" stroke="#ec4899" stroke-width="2"/>')
    els.append(f'<circle cx="{cx(39)}" cy="{ROW_Y["d"]}" r="5" fill="#94a3b8"/>')
    els.append(f'<text x="{cx(39)}" y="{ROW_Y["d"]-26}" text-anchor="middle" font-size="11.5" font-weight="800" fill="#be185d">BZ1 Piezo (Opt)</text>')

    # Legend Box at bottom
    els.append('<rect x="115" y="740" width="1400" height="185" rx="10" fill="#ffffff" stroke="#cbd5e1" stroke-width="1.8"/>')
    els.append('<text x="140" y="770" font-size="15" font-weight="800" fill="#0f172a">Pin Mapping &amp; Wiring Notes (Seeed Studio XIAO ESP32-C6)</text>')
    notes = [
        ("Orange", "#f97316", "D0 / GPIO0  →  INMP441 SCK (I2S BCLK)"),
        ("Yellow", "#eab308", "D1 / GPIO1  →  INMP441 WS (I2S LRCLK)"),
        ("Green",  "#16a34a", "D2 / GPIO2  →  INMP441 SD (I2S DOUT)"),
        ("Purple", "#9333ea", "D3 / GPIO21 →  SK6812 RGBW DIN (Status LED)"),
        ("Cyan",   "#06b6d4", "D8 / GPIO19 →  SW1 Tactile Button (to GND, internal pull-up)"),
        ("Pink",   "#ec4899", "D9 / GPIO20 →  BZ1 Optional Passive Piezo Chime (to GND)"),
    ]
    for idx, (cname, col, txt) in enumerate(notes):
        col_x = 140 if idx < 3 else 780
        row_y = 805 + (idx % 3) * 32
        els.append(f'<rect x="{col_x}" y="{row_y-12}" width="18" height="14" rx="3" fill="{col}"/>')
        els.append(f'<text x="{col_x+28}" y="{row_y}" font-size="13" font-weight="600" fill="#334155">{txt}</text>')
    els.append('<text x="140" y="905" font-size="12" fill="#64748b">Note: Tie INMP441 L/R to GND (Left channel). Power INMP441 from 3.3V only (never 5V). Add 10µF + 100nF across 3.3V/GND rails.</text>')

    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="1560" height="960" viewBox="0 0 1560 960" '
        'font-family="Inter, system-ui, -apple-system, Segoe UI, sans-serif">\n'
        + "\n".join(els)
        + "\n</svg>\n"
    )
    with open(SVG_PATH, "w", encoding="utf-8") as f:
        f.write(svg)
    print(f"Wrote {SVG_PATH}")

    subprocess.run([
        "google-chrome", "--headless", "--disable-gpu", "--no-sandbox",
        "--window-size=1560,960", f"--screenshot={PNG_PATH}", f"file://{SVG_PATH}"
    ], check=True)
    print(f"Rendered {PNG_PATH}")


if __name__ == "__main__":
    build()
