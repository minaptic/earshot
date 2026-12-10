#!/usr/bin/env python3
"""
Generate zero-dependency, self-contained interactive 3D HTML viewers for:
  1. hardware/housing/earshot-usbc-puck-3d.html  (USB-C Command-strip Puck)
  2. hardware/housing/earshot-usba-hat-3d.html   (USB-A Wall-Brick Hat)

Features: drag-to-rotate, scroll-to-zoom, Explode slider, X-ray shell toggle,
part visibility toggles, and preset camera views.
"""

import json
import math
import os

OUT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "housing"))
os.makedirs(OUT_DIR, exist_ok=True)


def box_tris(x0, x1, y0, y1, z0, z1):
    p = [
        (x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
        (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1),
    ]
    faces = [
        (0, 2, 1), (0, 3, 2),
        (4, 5, 6), (4, 6, 7),
        (0, 1, 5), (0, 5, 4),
        (2, 3, 7), (2, 7, 6),
        (0, 4, 7), (0, 7, 3),
        (1, 2, 6), (1, 6, 5),
    ]
    return [[round(p[a][0], 2), round(p[a][1], 2), round(p[a][2], 2),
             round(p[b][0], 2), round(p[b][1], 2), round(p[b][2], 2),
             round(p[c][0], 2), round(p[c][1], 2), round(p[c][2], 2)] for a, b, c in faces]


def cyl_tris(cx, cy, z0, z1, r_bot, r_top, n=24):
    out = []
    for i in range(n):
        a0 = 2.0 * math.pi * i / n
        a1 = 2.0 * math.pi * (i + 1) / n
        bx0, by0 = cx + r_bot * math.cos(a0), cy + r_bot * math.sin(a0)
        bx1, by1 = cx + r_bot * math.cos(a1), cy + r_bot * math.sin(a1)
        tx0, ty0 = cx + r_top * math.cos(a0), cy + r_top * math.sin(a0)
        tx1, ty1 = cx + r_top * math.cos(a1), cy + r_top * math.sin(a1)
        out.append([round(bx0, 2), round(by0, 2), round(z0, 2), round(bx1, 2), round(by1, 2), round(z0, 2), round(tx1, 2), round(ty1, 2), round(z1, 2)])
        out.append([round(bx0, 2), round(by0, 2), round(z0, 2), round(tx1, 2), round(ty1, 2), round(z1, 2), round(tx0, 2), round(ty0, 2), round(z1, 2)])
        out.append([round(cx, 2), round(cy, 2), round(z0, 2), round(bx1, 2), round(by1, 2), round(z0, 2), round(bx0, 2), round(by0, 2), round(z0, 2)])
        out.append([round(cx, 2), round(cy, 2), round(z1, 2), round(tx0, 2), round(ty0, 2), round(z1, 2), round(tx1, 2), round(ty1, 2), round(z1, 2)])
    return out


def hollow_box_tris(x0, x1, y0, y1, z0, z1, wall=1.8, open_top=True):
    tris = []
    # Bottom floor
    tris += box_tris(x0, x1, y0, y1, z0, z0 + wall)
    # 4 walls
    tris += box_tris(x0, x1, y0, y0 + wall, z0 + wall, z1)
    tris += box_tris(x0, x1, y1 - wall, y1, z0 + wall, z1)
    tris += box_tris(x0, x0 + wall, y0 + wall, y1 - wall, z0 + wall, z1)
    tris += box_tris(x1 - wall, x1, y0 + wall, y1 - wall, z0 + wall, z1)
    if not open_top:
        tris += box_tris(x0, x1, y0, y1, z1 - wall, z1)
    return tris


def build_usbc_puck_parts():
    """52 x 52 x 16 mm Command-strip USB-C Puck (exploded along Z)."""
    parts = []
    # 1. 3M Command Strip (back)
    parts.append({
        "name": "3M Command Strip",
        "color": "#e2e8f0",
        "alpha": 0.95,
        "explode": [0, 0, -28],
        "isShell": False,
        "tris": box_tris(-18, 18, -22, 22, -1.2, 0),
    })
    # 2. Rear Mounting Plate (52x52x3 mm)
    parts.append({
        "name": "Backplate (Wall Mount)",
        "color": "#334155",
        "alpha": 0.96,
        "explode": [0, 0, -14],
        "isShell": True,
        "tris": box_tris(-26, 26, -26, 26, 0, 2.5),
    })
    # 3. Custom PCBA (44x44x1.6 mm) + ESP32-C6 + ICS-43434 + USB-C + LED + Btn
    pcb = []
    pcb += box_tris(-22, 22, -22, 22, 3.0, 4.6)
    # ESP32-C6 module
    pcb += box_tris(-10, 10, -14, 4, 4.6, 7.6)
    # USB-C port at bottom edge
    pcb += box_tris(-4.5, 4.5, -24.5, -17, 4.6, 7.8)
    # ICS-43434 mic near top
    pcb += box_tris(-2.0, 2.0, 11.0, 15.0, 4.6, 5.8)
    # SK6812 RGBW LED center
    pcb += box_tris(-2.5, 2.5, -2.5, 2.5, 4.6, 6.2)
    # Tactile Learn button
    pcb += box_tris(-3.0, 3.0, -11.0, -5.0, 4.6, 7.1)
    parts.append({
        "name": "EarShot PCBA (ESP32-C6 + ICS-43434)",
        "color": "#16a34a",
        "alpha": 1.0,
        "explode": [0, 0, 0],
        "isShell": False,
        "tris": pcb,
    })
    # 4. Acoustic ePTFE Mesh Gasket
    parts.append({
        "name": "Acoustic ePTFE Mesh Gasket",
        "color": "#f59e0b",
        "alpha": 0.95,
        "explode": [0, 0, 14],
        "isShell": False,
        "tris": cyl_tris(0, 13, 12.2, 13.0, 4.2, 4.2, 24),
    })
    # 5. Front Sculpted Shell (52x52x13 mm)
    shell = []
    shell += hollow_box_tris(-26, 26, -26, 26, 2.5, 14.5, wall=2.0, open_top=False)
    # Omni acoustic port rim
    shell += cyl_tris(0, 13, 14.5, 15.6, 5.0, 4.2, 24)
    parts.append({
        "name": "Front Sculpted Enclosure",
        "color": "#94a3b8",
        "alpha": 0.92,
        "explode": [0, 0, 28],
        "isShell": True,
        "tris": shell,
    })
    # 6. Diffuser Ring & Captive Learn Button
    ui = []
    ui += cyl_tris(0, 0, 14.5, 15.3, 4.5, 4.5, 24)
    ui += cyl_tris(0, -8, 14.5, 16.0, 3.6, 3.4, 24)
    parts.append({
        "name": "LED Diffuser & Learn Button Cap",
        "color": "#38bdf8",
        "alpha": 0.95,
        "explode": [0, 0, 42],
        "isShell": False,
        "tris": ui,
    })
    return parts


def build_usba_hat_parts():
    """USB-A Wall-Brick 'Hat' (~36 x 36 x 54 mm including AILKIN-style brick)."""
    parts = []
    # 1. Bulk UL USB-A Wall Brick (28 x 28 x 30 mm + AC prongs)
    brick = []
    brick += box_tris(-14, 14, -14, 14, -30, 0)  # Cube body
    brick += box_tris(-7, -5.5, -6, 6, -46, -30)  # Left AC prong
    brick += box_tris(5.5, 7, -6, 6, -46, -30)    # Right AC prong
    brick += box_tris(-7, 7, -3.5, 3.5, 0, 3)     # USB-A female shroud
    parts.append({
        "name": "Bulk UL USB-A Wall Brick",
        "color": "#f8fafc",
        "alpha": 0.95,
        "explode": [0, 0, -26],
        "isShell": False,
        "tris": brick,
    })
    # 2. Slide-On Collar / Bracket
    parts.append({
        "name": "Brick Slide-On Collar",
        "color": "#475569",
        "alpha": 0.95,
        "explode": [0, 0, -10],
        "isShell": True,
        "tris": hollow_box_tris(-16.5, 16.5, -16.5, 16.5, -10, 4, wall=2.0, open_top=True),
    })
    # 3. EarShot Hat PCBA (30x30x1.6 mm + downward USB-A male plug)
    pcb = []
    pcb += box_tris(-15, 15, -15, 15, 6.0, 7.6)
    pcb += box_tris(-6, 6, -2.5, 2.5, -4.0, 6.0)  # Male USB-A plug
    pcb += box_tris(-9, 9, -9, 5, 7.6, 10.6)      # ESP32-C6 module
    pcb += box_tris(-2.0, 2.0, 8.0, 12.0, 7.6, 8.8)  # ICS-43434 mic
    pcb += box_tris(-2.5, 2.5, -12, -7, 7.6, 10.1)   # Learn button
    parts.append({
        "name": "EarShot Hat PCBA (USB-A Plug + C6)",
        "color": "#16a34a",
        "alpha": 1.0,
        "explode": [0, 0, 4],
        "isShell": False,
        "tris": pcb,
    })
    # 4. Acoustic ePTFE Mesh
    parts.append({
        "name": "Acoustic ePTFE Mesh",
        "color": "#f59e0b",
        "alpha": 0.95,
        "explode": [0, 0, 18],
        "isShell": False,
        "tris": cyl_tris(0, 10, 18.0, 18.8, 4.0, 4.0, 24),
    })
    # 5. Top Hat Shell (35x35x18 mm)
    hat = []
    hat += hollow_box_tris(-17.5, 17.5, -17.5, 17.5, 4.0, 20.0, wall=2.0, open_top=False)
    hat += cyl_tris(0, 10, 20.0, 21.2, 4.8, 4.0, 24)
    parts.append({
        "name": "Top Hat Acoustic Shell",
        "color": "#94a3b8",
        "alpha": 0.92,
        "explode": [0, 0, 32],
        "isShell": True,
        "tris": hat,
    })
    # 6. Top LED Ring & Learn Button
    ui = []
    ui += cyl_tris(0, 0, 20.0, 20.8, 4.2, 4.2, 24)
    ui += cyl_tris(0, -9.5, 20.0, 21.5, 3.5, 3.2, 24)
    parts.append({
        "name": "Status Diffuser & Learn Button",
        "color": "#38bdf8",
        "alpha": 0.95,
        "explode": [0, 0, 46],
        "isShell": False,
        "tris": ui,
    })
    return parts


def build_modular_puck_hat_parts():
    """
    Seamless 28 x 42 x 28 mm Vertical Puck + Top-Mount USB-A Wall Brick Dock.
    Matches the 28 x 28 mm wall-wart footprint (X: -14..14, Z: -14..14) and grows
    vertically (+Y) for a flush column silhouette.
    """
    parts = []
    # 1. Bulk UL Top-Mount USB-A Wall Brick (28x28x28 mm, prongs -Z, USB-A +Y)
    brick = []
    brick += box_tris(-14, 14, -46, -18, -14, 14)      # 28x28x28 mm cube body
    brick += box_tris(-7, -5.5, -38, -26, -30, -14)   # Left AC prong (-Z)
    brick += box_tris(5.5, 7, -38, -26, -30, -14)     # Right AC prong (-Z)
    brick += box_tris(-7, 7, -18, -15, -3.5, 3.5)     # Top-mount USB-A port (+Y)
    parts.append({
        "name": "Top-Mount UL USB-A Wall Brick (28x28 mm)",
        "color": "#f8fafc",
        "alpha": 0.95,
        "explode": [0, -28, 0],
        "isShell": False,
        "tris": brick,
    })
    # 2. Flush Snap-On Seam Collar (28x28 mm outer match, thin 1.2mm wrap at brick top)
    collar = []
    collar += box_tris(-14.6, 14.6, -24, -17, -14.6, -13.4)  # Back
    collar += box_tris(-14.6, 14.6, -24, -17, 13.4, 14.6)    # Front
    collar += box_tris(-14.6, -13.4, -24, -17, -13.4, 13.4)  # Left
    collar += box_tris(13.4, 14.6, -24, -17, -13.4, 13.4)    # Right
    collar += box_tris(-14.6, 14.6, -17, -15.2, -14.6, 14.6) # Top deck plate w/ stub slot
    parts.append({
        "name": "Flush Seam Collar (Optional Dock)",
        "color": "#475569",
        "alpha": 0.92,
        "explode": [0, -16, 0],
        "isShell": True,
        "tris": collar,
    })
    # 3. Straight Inline USB-A Male -> USB-C Male Stub (vertical along Y)
    interposer = []
    interposer += box_tris(-6, 6, -20, -12, -2.5, 2.5)   # Downward Male USB-A plug
    interposer += box_tris(-7.5, 7.5, -12, -9.5, -3.5, 3.5) # Collar flange
    interposer += box_tris(-4.2, 4.2, -9.5, -3, -1.5, 1.5)  # Upward Male USB-C tongue
    parts.append({
        "name": "Inline USB-A -> USB-C Stub",
        "color": "#eab308",
        "alpha": 1.0,
        "explode": [0, -8, 0],
        "isShell": False,
        "tris": interposer,
    })
    # 4. Seamless Rear Backplate (28x42x2.2 mm, matches brick -Z=-14 plane)
    parts.append({
        "name": "Rear Backplate (28x42 mm, 3M Strip Ready)",
        "color": "#334155",
        "alpha": 0.95,
        "explode": [0, 0, -14],
        "isShell": True,
        "tris": box_tris(-14, 14, -8, 34, -14, -11.8),
    })
    # 5. Tall Narrow USB-C PCBA (23x36x1.6 mm, grows vertically)
    pcb = []
    pcb += box_tris(-11.5, 11.5, -5, 31, -3.0, -1.4)    # 23x36 mm PCB
    pcb += box_tris(-4.5, 4.5, -8.5, -1.5, -1.4, 1.6)   # Bottom USB-C port (-Y)
    pcb += box_tris(-8.5, 8.5, 2, 16, -1.4, 1.6)        # ESP32-C6 module
    pcb += box_tris(-2.0, 2.0, 25, 29, -1.4, -0.2)      # ICS-43434 mic (high, away from brick)
    pcb += box_tris(-2.5, 2.5, 18, 23, -1.4, 0.2)       # SK6812 LED
    pcb += box_tris(-2.5, 2.5, -1, 4, -1.4, 1.1)        # Learn button
    parts.append({
        "name": "Shared Vertical PCBA (23x36 mm, USB-C)",
        "color": "#16a34a",
        "alpha": 1.0,
        "explode": [0, 0, 0],
        "isShell": False,
        "tris": pcb,
    })
    # 6. Acoustic ePTFE Mesh (top of column)
    parts.append({
        "name": "Acoustic ePTFE Mesh Gasket",
        "color": "#f59e0b",
        "alpha": 0.95,
        "explode": [0, 0, 14],
        "isShell": False,
        "tris": cyl_tris(0, 27, 11.0, 11.8, 3.6, 3.6, 24),
    })
    # 7. Seamless Front Shell (28x42x26 mm, flush with brick 28x28 mm)
    shell = []
    shell += hollow_box_tris(-14, 14, -8, 34, -11.8, 14.0, wall=1.8, open_top=False)
    shell += cyl_tris(0, 27, 14.0, 15.0, 4.4, 3.6, 24)  # Top omni mic port
    parts.append({
        "name": "Front Acoustic Shell (28x42x28 mm)",
        "color": "#94a3b8",
        "alpha": 0.92,
        "explode": [0, 0, 26],
        "isShell": True,
        "tris": shell,
    })
    # 8. Diffuser & Learn Button
    ui = []
    ui += cyl_tris(0, 20.5, 14.0, 14.8, 3.8, 3.8, 24)
    ui += cyl_tris(0, 1.5, 14.0, 15.5, 3.0, 2.8, 24)
    parts.append({
        "name": "LED Diffuser & Learn Button",
        "color": "#38bdf8",
        "alpha": 0.95,
        "explode": [0, 0, 38],
        "isShell": False,
        "tris": ui,
    })
    return parts


HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>__TITLE__</title>
<style>
  body { margin: 0; background: #0f172a; color: #e2e8f0; font-family: system-ui, -apple-system, sans-serif; overflow: hidden; }
  #ui { position: fixed; top: 14px; left: 14px; width: 280px; background: rgba(15, 23, 42, 0.88); border: 1px solid #334155; border-radius: 10px; padding: 14px; backdrop-filter: blur(8px); }
  h1 { margin: 0 0 4px; font-size: 16px; color: #38bdf8; }
  .sub { font-size: 12px; color: #94a3b8; margin-bottom: 12px; }
  label { display: flex; justify-content: space-between; font-size: 12px; margin: 8px 0 4px; }
  input[type=range] { width: 100%; }
  .btns { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 10px; }
  button { background: #1e293b; color: #e2e8f0; border: 1px solid #475569; border-radius: 6px; padding: 5px 9px; font-size: 11px; cursor: pointer; }
  button:hover { background: #334155; }
  .parts { margin-top: 12px; border-top: 1px solid #334155; padding-top: 8px; font-size: 12px; }
  .part-row { display: flex; align-items: center; gap: 6px; margin: 4px 0; cursor: pointer; }
  .swatch { width: 10px; height: 10px; border-radius: 2px; display: inline-block; }
  canvas { display: block; width: 100vw; height: 100vh; cursor: grab; }
  canvas:active { cursor: grabbing; }
</style>
</head>
<body>
<canvas id="c"></canvas>
<div id="ui">
  <h1>__TITLE__</h1>
  <div class="sub">__SUBTITLE__</div>
  <label><span>Explode</span><span id="expVal">35%</span></label>
  <input id="explode" type="range" min="0" max="100" value="35" />
  <div class="btns">
    <button onclick="setView(0.55, -0.65)">Iso</button>
    <button onclick="setView(0.0, 0.0)">Front</button>
    <button onclick="setView(0.0, -1.57)">Side</button>
    <button onclick="setView(1.57, 0.0)">Top</button>
    <button onclick="toggleXray()">X-Ray Shells</button>
  </div>
  <div class="parts" id="partsList"></div>
</div>
<script>
const PARTS = __PARTS_JSON__;
const canvas = document.getElementById('c');
const ctx = canvas.getContext('2d');
let rotX = 0.55, rotY = -0.65, zoom = 6.2, explode = 0.35, xray = false;
const visible = PARTS.map(() => true);

const partsList = document.getElementById('partsList');
PARTS.forEach((p, idx) => {
  const row = document.createElement('label');
  row.className = 'part-row';
  row.innerHTML = `<input type="checkbox" checked onchange="visible[${idx}]=this.checked;draw()" />
    <span class="swatch" style="background:${p.color}"></span><span>${p.name}</span>`;
  partsList.appendChild(row);
});

document.getElementById('explode').addEventListener('input', e => {
  explode = e.target.value / 100;
  document.getElementById('expVal').textContent = e.target.value + '%';
  draw();
});

function setView(rx, ry) { rotX = rx; rotY = ry; draw(); }
function toggleXray() { xray = !xray; draw(); }

let dragging = false, lx = 0, ly = 0;
canvas.addEventListener('mousedown', e => { dragging = true; lx = e.clientX; ly = e.clientY; });
window.addEventListener('mouseup', () => dragging = false);
window.addEventListener('mousemove', e => {
  if (!dragging) return;
  rotY += (e.clientX - lx) * 0.008;
  rotX += (e.clientY - ly) * 0.008;
  lx = e.clientX; ly = e.clientY;
  draw();
});
canvas.addEventListener('wheel', e => {
  e.preventDefault();
  zoom = Math.max(2.5, Math.min(14, zoom - e.deltaY * 0.004));
  draw();
}, { passive: false });

function resize() { canvas.width = window.innerWidth; canvas.height = window.innerHeight; draw(); }
window.addEventListener('resize', resize);

function hexToRgb(hex) {
  const v = parseInt(hex.slice(1), 16);
  return [(v >> 16) & 255, (v >> 8) & 255, v & 255];
}

function proj(x, y, z) {
  const cy = Math.cos(rotY), sy = Math.sin(rotY);
  const cx = Math.cos(rotX), sx = Math.sin(rotX);
  const x1 = x * cy - z * sy;
  const z1 = x * sy + z * cy;
  const y2 = y * cx - z1 * sx;
  const z2 = y * sx + z1 * cx;
  const scale = zoom * (520 / (520 + z2));
  return [canvas.width * 0.55 + x1 * scale, canvas.height * 0.5 - y2 * scale, z2];
}

function draw() {
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  const polys = [];
  PARTS.forEach((p, idx) => {
    if (!visible[idx]) return;
    const [ex, ey, ez] = p.explode.map(v => v * explode);
    const [r, g, b] = hexToRgb(p.color);
    const alpha = (xray && p.isShell) ? 0.24 : p.alpha;
    for (const t of p.tris) {
      const p0 = proj(t[0]+ex, t[1]+ey, t[2]+ez);
      const p1 = proj(t[3]+ex, t[4]+ey, t[5]+ez);
      const p2 = proj(t[6]+ex, t[7]+ey, t[8]+ez);
      const ux = p1[0]-p0[0], uy = p1[1]-p0[1];
      const vx = p2[0]-p0[0], vy = p2[1]-p0[1];
      const nz = ux*vy - uy*vx;
      const shade = 0.55 + 0.45 * Math.min(1, Math.abs(nz) / 600);
      polys.push({
        z: (p0[2] + p1[2] + p2[2]) / 3,
        pts: [p0, p1, p2],
        fill: `rgba(${Math.round(r*shade)},${Math.round(g*shade)},${Math.round(b*shade)},${alpha})`,
        stroke: `rgba(15,23,42,${alpha * 0.35})`
      });
    }
  });
  polys.sort((a, b) => a.z - b.z);
  for (const poly of polys) {
    ctx.beginPath();
    ctx.moveTo(poly.pts[0][0], poly.pts[0][1]);
    ctx.lineTo(poly.pts[1][0], poly.pts[1][1]);
    ctx.lineTo(poly.pts[2][0], poly.pts[2][1]);
    ctx.closePath();
    ctx.fillStyle = poly.fill;
    ctx.fill();
    ctx.strokeStyle = poly.stroke;
    ctx.lineWidth = 0.6;
    ctx.stroke();
  }
}
resize();
</script>
</body>
</html>
"""


def write_viewer(filename, title, subtitle, parts):
    html = (
        HTML_TEMPLATE.replace("__TITLE__", title)
        .replace("__SUBTITLE__", subtitle)
        .replace("__PARTS_JSON__", json.dumps(parts))
    )
    out_path = os.path.join(OUT_DIR, filename)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Wrote {out_path}")


if __name__ == "__main__":
    write_viewer(
        "earshot-usbc-puck-3d.html",
        "EarShot USB-C Puck (52x52x16 mm)",
        "Command-strip wall/table puck with omni mic port & USB-C",
        build_usbc_puck_parts(),
    )
    write_viewer(
        "earshot-usba-hat-3d.html",
        "EarShot USB-A Brick Hat (35x35x52 mm)",
        "Slide-on acoustic hat over bulk UL USB-A wall brick",
        build_usba_hat_parts(),
    )
    write_viewer(
        "earshot-modular-puck-hat-3d.html",
        "EarShot Seamless Modular Column (28x42x28 mm)",
        "Matches 28x28 mm top-mount USB-A brick footprint; grows vertically for seamless dock or 3M wall mount",
        build_modular_puck_hat_parts(),
    )
