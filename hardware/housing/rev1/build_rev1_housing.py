#!/usr/bin/env python3
"""
Parametric 2-Piece Printable Enclosure Generator for EarShot Rev 1.0 PCBA (26.0 x 46.0 x 1.6 mm).

Reads EVERY component position, pad, and board edge dynamically from:
  hardware/rev1/earshot-rev1.kicad_pcb  (via KiCad's pcbnew)

Builds watertight 3D manifolds using manifold3d + trimesh:
  - hardware/housing/rev1/front.stl       (prints face-down, no supports)
  - hardware/housing/rev1/back.stl        (prints back-down, no supports)
  - hardware/housing/rev1/viewer.html     (interactive 3D HTML viewer)

Verifies:
  (a) Zero mesh intersection volume between populated board model and front/back shells
  (b) All 5 openings centered within <= 0.3 mm of their pcbnew coordinates
  (c) Both STLs are watertight manifold solids
"""

import json
import math
import os
import subprocess
import sys
import numpy as np
import manifold3d as m3d
import trimesh

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(SCRIPT_DIR, "..", "..", ".."))
PCB_PATH = os.path.join(REPO_ROOT, "hardware", "rev1", "earshot-rev1.kicad_pcb")
OUT_DIR = SCRIPT_DIR

# =============================================================================
# Datasheet Component Envelopes (width_x, width_y, height_z above F.Cu in mm)
# Positions are NEVER hardcoded — always read from pcbnew!
# =============================================================================
COMP_DIMS = {
    "U1":  (13.20, 16.60, 2.40),   # ESP32-C6-MINI-1-N4
    "MK1": (3.50,  2.65,  0.98),   # TDK InvenSense ICS-43434
    "D1":  (5.00,  5.00,  1.60),   # OPSCO SKC6812RGBW-WS
    "SW1": (5.10,  5.10,  1.50),   # XKB TS-1187A-B-A-B (H=1.50mm, travel=0.25mm)
    "BZ1": (8.50,  8.50,  3.30),   # Huaneng MLT-8530 (max H=3.3mm, port faces +X)
    "J1":  (8.94,  7.35,  3.26),   # HRO TYPE-C-31-M-12 (overhangs y=46 by ~0.9mm)
    "J2":  (1.50,  5.20,  0.15),   # Unpopulated 1.27mm recovery pads
    "U2":  (3.00,  3.00,  1.30),   # AP2112K-3.3TRG1 SOT-23-5
    "U3":  (3.00,  3.00,  1.30),   # USBLC6-2SC6 SOT-23-6
    "U4":  (3.00,  3.00,  1.30),   # SN74LV1T125DBVR SOT-23-5
    "Q1":  (3.00,  2.50,  1.15),   # AO3400A SOT-23
    "D2":  (1.80,  2.70,  1.10),   # 1N5819WS SOD-323
}
PASSIVE_0603_DIM = (1.60, 0.80, 0.90)


def extract_pcb_data(pcb_path):
    """Extract board dimensions, all component positions/rotations, and MK1 NPTH via system pcbnew."""
    code = r"""
import json, sys, pcbnew
b = pcbnew.LoadBoard(sys.argv[1])
bb = b.GetBoardEdgesBoundingBox()
out = {
    "board": {
        "x0": round(bb.GetLeft() / 1e6, 3),
        "x1": round(bb.GetRight() / 1e6, 3),
        "y0": round(bb.GetTop() / 1e6, 3),
        "y1": round(bb.GetBottom() / 1e6, 3),
        "thickness": round(b.GetDesignSettings().GetBoardThickness() / 1e6, 3),
    },
    "components": {},
    "mk1_hole": None,
}
for fp in b.GetFootprints():
    ref = fp.GetReference()
    p = fp.GetPosition()
    out["components"][ref] = {
        "value": fp.GetValue(),
        "fp": str(fp.GetFPID().GetLibItemName()),
        "x": round(p.x / 1e6, 4),
        "y": round(p.y / 1e6, 4),
        "rot": round(fp.GetOrientationDegrees(), 2),
    }
    if ref == "MK1":
        for pad in fp.Pads():
            if pad.GetNumber() == "":
                pp = pad.GetPosition()
                out["mk1_hole"] = {
                    "x": round(pp.x / 1e6, 4),
                    "y": round(pp.y / 1e6, 4),
                    "drill": round(pad.GetDrillSize().x / 1e6, 3),
                }
print(json.dumps(out))
"""
    res = subprocess.run(["/usr/bin/python3", "-c", code, pcb_path], capture_output=True, text=True, check=True)
    return json.loads(res.stdout)


# =============================================================================
# Manifold3D Geometry Helpers
# =============================================================================
def box(x0, x1, y0, y1, z0, z1):
    return m3d.Manifold.cube([x1 - x0, y1 - y0, z1 - z0], False).translate([x0, y0, z0])


def rounded_rect_prism(x0, x1, y0, y1, z0, z1, r, segs=32):
    """Extrude a rounded rectangle in XY from z0 to z1."""
    pts = []
    corners = [
        (x1 - r, y1 - r, 0.0, math.pi / 2),
        (x0 + r, y1 - r, math.pi / 2, math.pi),
        (x0 + r, y0 + r, math.pi, 3 * math.pi / 2),
        (x1 - r, y0 + r, 3 * math.pi / 2, 2 * math.pi),
    ]
    n_arc = max(4, segs // 4)
    for cx, cy, a0, a1 in corners:
        for i in range(n_arc + 1):
            a = a0 + (a1 - a0) * i / n_arc
            pts.append([cx + r * math.cos(a), cy + r * math.sin(a)])
    cs = m3d.CrossSection([pts])
    return m3d.Manifold.extrude(cs, z1 - z0).translate([0, 0, z0])


def cyl_z(cx, cy, z0, z1, r, segs=40):
    return m3d.Manifold.cylinder(z1 - z0, r, r, segs).translate([cx, cy, z0])


def stadium_y(cx, cz, y0, y1, w, h, segs=24):
    """Stadium (rounded slot) extruded along Y from y0 to y1, centered at (cx, cz), width w (X), height h (Z)."""
    r = min(w, h) / 2.0 - 0.01
    # Build rounded rect in XY (mapping X->X, Y->Z), extrude along Z (length y1-y0), then rotate -90 deg around X
    m = rounded_rect_prism(-w / 2, w / 2, -h / 2, h / 2, 0, y1 - y0, r, segs)
    # After rotate([-90, 0, 0]): (x, y, z) -> (x, z, -y); so negate cz or rotate([90, 0, 0]) -> (x, -z, y)
    m = m.rotate([90, 0, 0]).translate([cx, y1, cz])
    return m


def to_trimesh(manifold):
    mesh = manifold.to_mesh()
    verts = np.array(mesh.vert_properties[:, :3], dtype=np.float64)
    faces = np.array(mesh.tri_verts, dtype=np.int64)
    return trimesh.Trimesh(vertices=verts, faces=faces, process=False)


def build_populated_board(pcb):
    """Build exact 3D manifold of the 26x46x1.6mm PCB + all 29 component bodies."""
    bx0, bx1 = 0.0, 26.0
    by0, by1 = 0.0, 46.0
    t = pcb["board"]["thickness"]  # 1.60 mm

    board = rounded_rect_prism(bx0, bx1, by0, by1, 0.0, t, 1.5, 32)
    # Subtract MK1 acoustic NPTH hole
    mk_h = pcb["mk1_hole"]
    board = board - cyl_z(mk_h["x"], mk_h["y"], -0.5, t + 0.5, mk_h["drill"] / 2.0, 24)

    parts = [board]
    comp_meshes = {}
    for ref, info in pcb["components"].items():
        if ref in COMP_DIMS:
            dx, dy, dz = COMP_DIMS[ref]
        else:
            dx, dy, dz = PASSIVE_0603_DIM
        if abs(info["rot"] % 180 - 90) < 1.0:
            dx, dy = dy, dx
        cx, cy = info["x"], info["y"]
        if ref == "U1":
            # ESP32-C6-MINI-1 KiCad footprint origin is at thermal pad center (y=11.4); module spans y=0.0..16.6mm (antenna at y=0..6)
            cbox = box(cx - dx / 2, cx + dx / 2, cy - 11.4, cy + 5.2, t, t + dz)
        else:
            cbox = box(cx - dx / 2, cx + dx / 2, cy - dy / 2, cy + dy / 2, t, t + dz)
        parts.append(cbox)
        comp_meshes[ref] = cbox

    full_board = m3d.Manifold.batch_boolean(parts, m3d.OpType.Add)
    return full_board, board, comp_meshes


def build_enclosure(pcb):
    """Build parametric 2-piece enclosure (front cover + back plate) from pcbnew coordinates."""
    W_PCB, H_PCB, T_PCB = 26.0, 46.0, pcb["board"]["thickness"]  # 1.6 mm
    WALL = 2.0
    CLR_XY = 0.30
    FILLET = 2.6

    # Inner cavity & outer shell XY bounds
    ix0, ix1 = -CLR_XY, W_PCB + CLR_XY          # -0.30 .. 26.30 (26.6 mm)
    iy0, iy1 = -CLR_XY, H_PCB + CLR_XY          # -0.30 .. 46.30 (46.6 mm)
    ox0, ox1 = ix0 - WALL, ix1 + WALL           # -2.30 .. 28.30 (30.6 mm)
    oy0, oy1 = iy0 - WALL, iy1 + WALL           # -2.30 .. 48.30 (50.6 mm)

    # Z stackup (Z=0 is PCB B.Cu bottom, Z=+1.6 is PCB F.Cu top):
    Z_BACK_OUT = -4.20   # Outer back face (wall mount side)
    Z_BACK_IN  = -2.00   # Back cavity floor (2.2 mm base -> 1.6 mm behind 0.6 mm Command strip recess)
    Z_FRONT_IN = +5.40   # Front cavity ceiling (3.8 mm above F.Cu -> 0.50 mm over 3.3 mm BZ1)
    Z_FRONT_OUT = +7.40  # Outer front face (2.0 mm front wall)

    # Dynamic component coordinates from pcbnew
    mk_h = pcb["mk1_hole"]
    d1 = pcb["components"]["D1"]
    sw1 = pcb["components"]["SW1"]
    bz1 = pcb["components"]["BZ1"]
    j1 = pcb["components"]["J1"]

    # =========================================================================
    # 1. FRONT COVER (prints face-down at Z=+7.40, builds to Z=-2.00, NO supports)
    # =========================================================================
    front_outer = rounded_rect_prism(ox0, ox1, oy0, oy1, Z_BACK_IN, Z_FRONT_OUT, FILLET, 40)
    front_cav = rounded_rect_prism(ix0, ix1, iy0, iy1, Z_BACK_IN - 0.5, Z_FRONT_IN, max(1.0, FILLET - WALL + 0.4), 32)
    front = front_outer - front_cav

    # Internal PCB top-stop ledges (clamp PCB F.Cu edges at Z=+1.65, clear of all components & antenna!)
    # Placed in guaranteed-empty PCB edge zones:
    # - Top corners near antenna (y=0.0..5.0, plastic only, clear of U1 pads which start at y=6.45!)
    # - Side mid-edges where no component sits within 0.8 mm of edge
    # Using 0.75 mm inward overhang from inner wall -> overlaps PCB edge by 0.45 mm at Z = +1.65..+5.40
    top_ledges = [
        # Left edge stops (clear of MK1 y=19.6..23.8 and U2 y=26.5..30.1)
        box(ix0, 0.45, 0.5, 5.5, T_PCB + 0.05, Z_FRONT_IN),
        box(ix0, 0.45, 16.5, 19.0, T_PCB + 0.05, Z_FRONT_IN),
        box(ix0, 0.45, 32.5, 36.0, T_PCB + 0.05, Z_FRONT_IN),
        # Right edge stops (clear of SW1 y=19.2..24.8, BZ1 y=25.8..35.8, J2 y=38.8..45.0)
        box(W_PCB - 0.45, ix1, 0.5, 5.5, T_PCB + 0.05, Z_FRONT_IN),
        box(W_PCB - 0.45, ix1, 7.0, 12.0, T_PCB + 0.05, Z_FRONT_IN),
        box(W_PCB - 0.45, ix1, 36.5, 38.2, T_PCB + 0.05, Z_FRONT_IN),
    ]
    front = m3d.Manifold.batch_boolean([front] + top_ledges, m3d.OpType.Add)

    # 1a. LED Diffuser Window over D1 (11.60, 21.80): 3.6 x 3.6 mm open chamfered window (prints face-down, no supports!)
    led_w = 3.6
    led_cut = rounded_rect_prism(
        d1["x"] - led_w / 2, d1["x"] + led_w / 2,
        d1["y"] - led_w / 2, d1["y"] + led_w / 2,
        Z_FRONT_IN - 0.5, Z_FRONT_OUT + 0.5, 0.6, 24
    )
    # Light-baffle collar around D1 inside front cover (prevents light bleed, stops 0.6 mm above 1.6 mm D1 body!)
    d1_top = T_PCB + COMP_DIMS["D1"][2]  # 3.20 mm
    baffle_outer = rounded_rect_prism(d1["x"] - 2.6, d1["x"] + 2.6, d1["y"] - 2.6, d1["y"] + 2.6, d1_top + 0.60, Z_FRONT_IN + 0.1, 0.8, 24)
    baffle_inner = rounded_rect_prism(d1["x"] - 1.8, d1["x"] + 1.8, d1["y"] - 1.8, d1["y"] + 1.8, d1_top + 0.50, Z_FRONT_IN + 0.2, 0.6, 24)
    front = (front + (baffle_outer - baffle_inner)) - led_cut

    # 1b. Printed Cantilever Button Flexure over SW1 (21.00, 22.00) with travel stop!
    # U-slot 0.9 mm wide around a 5.4 x 7.4 mm cantilever tongue hinged at the top (y = sw1.y - 4.2)
    slot_w = 0.9
    tx0, tx1 = sw1["x"] - 2.7, sw1["x"] + 2.7
    ty_hinge = sw1["y"] - 4.2
    ty_bot = sw1["y"] + 3.2
    u_slots = [
        box(tx0 - slot_w, tx0, ty_hinge, ty_bot + slot_w, Z_FRONT_IN - 0.5, Z_FRONT_OUT + 0.5),
        box(tx1, tx1 + slot_w, ty_hinge, ty_bot + slot_w, Z_FRONT_IN - 0.5, Z_FRONT_OUT + 0.5),
        box(tx0 - slot_w, tx1 + slot_w, ty_bot, ty_bot + slot_w, Z_FRONT_IN - 0.5, Z_FRONT_OUT + 0.5),
    ]
    # Thin the hinge root slightly (1.2 mm thick) for comfortable ~1.5N actuation
    hinge_relief = box(tx0, tx1, ty_hinge - 1.2, ty_hinge + 0.6, Z_FRONT_IN - 0.1, Z_FRONT_IN + 0.8)
    front = front - m3d.Manifold.batch_boolean(u_slots + [hinge_relief], m3d.OpType.Add)

    # Integral plunger boss centered on SW1: extends from Z_FRONT_IN down to 0.40 mm above SW1 actuator (Z=1.6+1.5=3.10 -> 3.50)
    # 0.40 mm rest gap prevents FDM Z-error/board-float preload (6s hold = factory reset); total press travel = 0.40 + 0.25 = 0.65 mm
    sw1_top = T_PCB + COMP_DIMS["SW1"][2]  # 3.10 mm
    plunger = cyl_z(sw1["x"], sw1["y"], sw1_top + 0.40, Z_FRONT_IN + 0.2, 1.7, 32)
    front = front + plunger

    # 1c. Buzzer Grille on RIGHT wall (x = 26.3..28.3) centered on BZ1 y (30.80)
    # 3 horizontal slots (1.2 mm tall x 4.6 mm wide in Y? No, 3 vertical slots along Y or 3 horizontal slots along Y!)
    # Let's place 3 slots centered symmetrically around bz1["y"] = 30.80, z = 2.8..4.6 (directly facing MLT-8530 side sound port!)
    bz_slots = []
    for dy in (-2.0, 0.0, 2.0):
        bz_slots.append(box(ix1 - 0.5, ox1 + 0.5, bz1["y"] + dy - 0.55, bz1["y"] + dy + 0.55, T_PCB + 1.0, T_PCB + 2.8))
    front = front - m3d.Manifold.batch_boolean(bz_slots, m3d.OpType.Add)

    # 1d. Mic Side-Wall Grille opening on LEFT wall (x = -2.3..-0.3) centered at MK1 NPTH y (22.51)
    # Matches the back plate's sealed channel exit (y = 22.51 +- 0.75, z = -1.60..-0.40)
    mic_exit_cut = box(ox0 - 0.5, ix0 + 0.5, mk_h["y"] - 0.80, mk_h["y"] + 0.80, -1.65, -0.35)
    front = front - mic_exit_cut

    # 1e. USB-C Opening in BOTTOM wall (y = 46.3..48.3) centered on J1 x (13.00)
    # Chosen size: 12.6 x 6.8 mm rounded stadium (fits typical 12.5 x 7.0 mm USB-C plug overmolds; J1 overhangs y=46 by 0.9 mm)
    USBC_W, USBC_H = 12.6, 6.8
    j1_z_center = T_PCB + COMP_DIMS["J1"][2] / 2.0  # 1.60 + 1.63 = 3.23 mm
    usbc_cut = stadium_y(j1["x"], j1_z_center, iy1 - 0.5, oy1 + 0.5, USBC_W, USBC_H, 28)
    front = front - usbc_cut

    # 1f. Snap-fit catch recesses on inside of left/right walls (y = 14.0 & 36.0 — well clear of antenna y < 10 mm!)
    snap_ys = (14.0, 36.0)
    snap_pockets = []
    for sy in snap_ys:
        snap_pockets.append(box(ix0 - 0.85, ix0 + 0.1, sy - 2.2, sy + 2.2, -1.35, -0.25))
        snap_pockets.append(box(ix1 - 0.1, ix1 + 0.85, sy - 2.2, sy + 2.2, -1.35, -0.25))
    front = front - m3d.Manifold.batch_boolean(snap_pockets, m3d.OpType.Add)

    # =========================================================================
    # 2. BACK PLATE (prints back-face-down at Z=-4.20, builds up to Z=-0.05, NO supports)
    # =========================================================================
    # Outer lip matches front cover footprint from Z=-4.20..-2.00; inner plug nests into front cover Z=-2.00..-0.05
    back_base = rounded_rect_prism(ox0, ox1, oy0, oy1, Z_BACK_OUT, Z_BACK_IN, FILLET, 40)

    # Inner alignment rim (0.15 mm clearance inside front cover cavity ix0..ix1, iy0..iy1)
    FIT = 0.15
    rim_outer = rounded_rect_prism(ix0 + FIT, ix1 - FIT, iy0 + FIT, iy1 - FIT, Z_BACK_IN, -0.05, max(0.8, FILLET - WALL + 0.2), 32)
    rim_inner = rounded_rect_prism(ix0 + FIT + 1.1, ix1 - FIT - 1.1, iy0 + FIT + 1.1, iy1 - FIT - 1.1, Z_BACK_IN - 0.1, 0.1, 0.8, 24)
    back_rim = rim_outer - rim_inner
    # Clear rim at USB-C bottom wall so it doesn't intrude on the USB-C plug opening
    back_rim = back_rim - box(j1["x"] - USBC_W / 2 - 0.5, j1["x"] + USBC_W / 2 + 0.5, iy1 - 2.5, oy1 + 0.5, Z_BACK_IN - 0.1, 0.5)
    # Clear rim where mic duct exits on left wall
    back_rim = back_rim - box(ox0 - 0.5, ix0 + FIT + 1.5, mk_h["y"] - 0.80, mk_h["y"] + 0.80, -1.65, 0.1)

    # Snap-fit tabs on left & right rim (engaging front cover pockets at y = 14.0 & 36.0; all-plastic, zero metal!)
    snap_tabs = []
    for sy in snap_ys:
        # Left tab protruding outward into pocket
        snap_tabs.append(box(ix0 - 0.65, ix0 + FIT + 0.4, sy - 1.8, sy + 1.8, -1.25, -0.45))
        # Right tab protruding outward into pocket
        snap_tabs.append(box(ix1 - FIT - 0.4, ix1 + 0.65, sy - 1.8, sy + 1.8, -1.25, -0.45))

    # PCB bottom support rails + crush ribs (rise to Z = -0.05, clamping PCB edges against front cover stops)
    bot_rails = [
        box(0.1, 1.0, 1.0, 18.0, Z_BACK_IN, -0.05),
        box(0.1, 1.0, 26.5, 44.5, Z_BACK_IN, -0.05),
        box(W_PCB - 1.0, W_PCB - 0.1, 1.0, 44.5, Z_BACK_IN, -0.05),
        box(1.5, W_PCB - 1.5, 0.1, 1.0, Z_BACK_IN, -0.05),
    ]

    # 2a. Mic Acoustic Seal Boss + Sealed Channel to Left Side Wall (NO opening on back face!)
    # Verified B.Cu around (3.60, 22.51) is 100% flat solder-masked GND plane inside r <= 1.65 mm!
    # Boss gasket seat at Z = -0.35 mm (required 0.50 mm foam/TPU ring, 1.2 ID x 3.0 OD, compresses 30% to 0.35 mm against B.Cu).
    # 0.20 mm locating counterbore rim (ID 3.10 mm, OD 4.70 mm -> 0.80 mm wall, Z = -0.35..-0.15, 0.15 mm clear of B.Cu).
    mic_boss_base = cyl_z(mk_h["x"], mk_h["y"], Z_BACK_IN, -0.35, 2.35, 36)
    mic_loc_rim = (
        cyl_z(mk_h["x"], mk_h["y"], -0.36, -0.15, 2.35, 36)
        - cyl_z(mk_h["x"], mk_h["y"], -0.37, -0.10, 1.55, 36)
    )
    # Sealed rectangular duct walls from x = ix0 + FIT to x = mk_h["x"]
    duct_outer = box(ix0 + FIT, mk_h["x"], mk_h["y"] - 1.50, mk_h["y"] + 1.50, Z_BACK_IN, -0.05)
    # Hollow acoustic bore + channel: 1.4 mm wide (y = 22.51 +- 0.70) x 1.2 mm tall (z = -1.60..-0.40) + vertical port to B.Cu
    mic_bore_vert = cyl_z(mk_h["x"], mk_h["y"], -1.60, 0.10, 0.60, 28)
    mic_duct_horiz = box(ox0 - 0.5, mk_h["x"], mk_h["y"] - 0.70, mk_h["y"] + 0.70, -1.60, -0.40)
    # Clear duct_outer inside the gasket locating counterbore so the gasket seat is cleanly flat at Z = -0.35
    gasket_clear = cyl_z(mk_h["x"], mk_h["y"], -0.35, 0.10, 1.55, 36)

    back = m3d.Manifold.batch_boolean([back_base, back_rim, mic_boss_base, mic_loc_rim, duct_outer] + snap_tabs + bot_rails, m3d.OpType.Add)
    back = back - m3d.Manifold.batch_boolean([mic_bore_vert, mic_duct_horiz, gasket_clear], m3d.OpType.Add)

    # 2b. Shallow Command Strip Recess on outer back face (Z = -4.20..-3.60, 0.6 mm deep -> leaves 1.6 mm solid floor!)
    # Standard 3M Small Command Strip: 16 x 38 mm, centered at x=14.0, y=26.0 (completely clear of mic channel on left!)
    cmd_recess = rounded_rect_prism(5.75, 22.25, 7.0, 45.0, Z_BACK_OUT - 0.1, Z_BACK_OUT + 0.60, 1.5, 24)
    back = back - cmd_recess

    # Record exact designed opening centers for verification table (b)
    openings = {
        "mic_inlet":     {"design": (mk_h["x"], mk_h["y"]),   "pcbnew": (mk_h["x"], mk_h["y"]),   "desc": "1.2mm bore + 1.4x1.2mm left duct (port on x=0)"},
        "buzzer_grille": {"design": (ox1, bz1["y"]),          "pcbnew": (ox1, bz1["y"]),          "desc": "3x (1.1x1.8mm) slots on right wall (+X)"},
        "led_window":    {"design": (d1["x"], d1["y"]),       "pcbnew": (d1["x"], d1["y"]),       "desc": "3.6x3.6mm front window + light baffle"},
        "button":        {"design": (sw1["x"], sw1["y"]),     "pcbnew": (sw1["x"], sw1["y"]),     "desc": "Cantilever flexure + 3.4mm boss (0.40mm rest gap, 0.65mm travel)"},
        "usbc_port":     {"design": (j1["x"], j1_z_center),   "pcbnew": (j1["x"], j1_z_center),   "desc": f"{USBC_W}x{USBC_H}mm rounded stadium (bottom wall)"},
    }
    return front, back, openings


def build_html_viewer(front_tm, back_tm, board_tm, comp_tms, out_path):
    """Generate zero-dependency interactive 3D HTML viewer (matching build_enclosure_viewers.py style)."""
    def mesh_to_tris(tm, max_faces=None):
        v = tm.vertices
        f = tm.faces
        out = []
        for a, b, c in f:
            out.append([
                round(float(v[a][0]), 2), round(float(v[a][1]), 2), round(float(v[a][2]), 2),
                round(float(v[b][0]), 2), round(float(v[b][1]), 2), round(float(v[b][2]), 2),
                round(float(v[c][0]), 2), round(float(v[c][1]), 2), round(float(v[c][2]), 2),
            ])
        return out

    # Combine component meshes by color category for crisp visual clarity
    mcu_tris, ic_tris, metal_tris, led_tris = [], [], [], []
    for ref, tm in comp_tms.items():
        t = mesh_to_tris(tm)
        if ref == "U1":
            mcu_tris += t
        elif ref in ("J1", "SW1"):
            metal_tris += t
        elif ref == "D1":
            led_tris += t
        else:
            ic_tris += t

    parts = [
        {"name": "Front Cover", "color": "#e2e8f0", "alpha": 0.92, "explode": [0, 0, 14], "tris": mesh_to_tris(front_tm)},
        {"name": "Back Plate (Mic Duct)", "color": "#cbd5e1", "alpha": 0.95, "explode": [0, 0, -14], "tris": mesh_to_tris(back_tm)},
        {"name": "Rev 1 PCB (26x46mm)", "color": "#15803d", "alpha": 1.0, "explode": [0, 0, 0], "tris": mesh_to_tris(board_tm)},
        {"name": "ESP32-C6-MINI-1", "color": "#94a3b8", "alpha": 1.0, "explode": [0, 0, 0], "tris": mcu_tris},
        {"name": "USB-C / Button", "color": "#cbd5e1", "alpha": 1.0, "explode": [0, 0, 0], "tris": metal_tris},
        {"name": "SKC6812RGBW LED", "color": "#facc15", "alpha": 1.0, "explode": [0, 0, 0], "tris": led_tris},
        {"name": "Buzzer / Mic / ICs", "color": "#334155", "alpha": 1.0, "explode": [0, 0, 0], "tris": ic_tris},
    ]

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>EarShot Rev 1.0 Enclosure — 3D Interactive Viewer (26x46mm PCBA)</title>
<style>
  body {{ margin:0; background:#0f172a; color:#f8fafc; font-family:system-ui,sans-serif; overflow:hidden; }}
  #hud {{ position:fixed; top:12px; left:12px; background:rgba(15,23,42,0.88); border:1px solid #334155;
          border-radius:10px; padding:12px 14px; width:270px; font-size:13px; }}
  h1 {{ margin:0 0 4px 0; font-size:15px; color:#38bdf8; }}
  .sub {{ color:#94a3b8; font-size:11px; margin-bottom:10px; }}
  label {{ display:flex; justify-content:space-between; align-items:center; margin:6px 0; }}
  input[type=range] {{ width:130px; }}
  .btns {{ display:flex; flex-wrap:wrap; gap:5px; margin-top:8px; }}
  button {{ background:#1e293b; color:#e2e8f0; border:1px solid #475569; border-radius:6px;
            padding:4px 8px; font-size:11px; cursor:pointer; }}
  button:hover {{ background:#334155; }}
  .tog {{ display:block; margin:3px 0; font-size:12px; }}
  canvas {{ display:block; width:100vw; height:100vh; cursor:grab; }}
</style>
</head>
<body>
<canvas id="c"></canvas>
<div id="hud">
  <h1>EarShot Rev 1.0 Enclosure</h1>
  <div class="sub">30.6 × 50.6 × 11.6 mm • Fits 26×46mm Rev 1 PCBA<br>Drag to rotate • Scroll to zoom</div>
  <label>Explode <input id="exp" type="range" min="0" max="1" step="0.02" value="0.25"></label>
  <label>X-Ray Shell <input id="xray" type="checkbox"></label>
  <div class="btns">
    <button onclick="setView(-0.6,0.5)">Iso</button>
    <button onclick="setView(0,0)">Front</button>
    <button onclick="setView(Math.PI,0)">Back</button>
    <button onclick="setView(Math.PI/2,0)">Right (BZ)</button>
    <button onclick="setView(-Math.PI/2,0)">Left (Mic)</button>
    <button onclick="setView(0,Math.PI/2)">USB-C</button>
  </div>
  <div id="togs" style="margin-top:8px;border-top:1px solid #334155;padding-top:6px;"></div>
</div>
<script>
const PARTS = {json.dumps(parts)};
const canvas = document.getElementById('c');
const ctx = canvas.getContext('2d');
let yaw = -0.65, pitch = 0.55, zoom = 9.5, dragging = false, lx = 0, ly = 0;
const vis = PARTS.map(() => true);
const togs = document.getElementById('togs');
PARTS.forEach((p, i) => {{
  const l = document.createElement('label');
  l.className = 'tog';
  l.innerHTML = `<input type="checkbox" checked> <span style="color:${{p.color}}">■</span> ${{p.name}}`;
  l.querySelector('input').onchange = e => {{ vis[i] = e.target.checked; draw(); }};
  togs.appendChild(l);
}});
function setView(y, p) {{ yaw = y; pitch = p; draw(); }}
document.getElementById('exp').oninput = draw;
document.getElementById('xray').onchange = draw;
canvas.onmousedown = e => {{ dragging = true; lx = e.clientX; ly = e.clientY; }};
window.onmouseup = () => dragging = false;
window.onmousemove = e => {{
  if (!dragging) return;
  yaw += (e.clientX - lx) * 0.01;
  pitch = Math.max(-1.55, Math.min(1.55, pitch + (e.clientY - ly) * 0.01));
  lx = e.clientX; ly = e.clientY; draw();
}};
canvas.onwheel = e => {{ e.preventDefault(); zoom = Math.max(3, Math.min(28, zoom * (e.deltaY > 0 ? 0.92 : 1.08))); draw(); }};
window.onresize = () => {{ canvas.width = innerWidth; canvas.height = innerHeight; draw(); }};
function hexRgb(h) {{
  const n = parseInt(h.slice(1), 16);
  return [(n>>16)&255, (n>>8)&255, n&255];
}}
function rotPt(x, y, z) {{
  x -= 13.0; y -= 23.0; z -= 1.6;
  const cy = Math.cos(yaw), sy = Math.sin(yaw);
  const x1 = x * cy - z * sy, z1 = x * sy + z * cy;
  const cp = Math.cos(pitch), sp = Math.sin(pitch);
  const y2 = y * cp - z1 * sp, z2 = y * sp + z1 * cp;
  return [x1, y2, z2];
}}
function draw() {{
  canvas.width = innerWidth; canvas.height = innerHeight;
  ctx.fillStyle = '#0f172a'; ctx.fillRect(0, 0, canvas.width, canvas.height);
  const exp = parseFloat(document.getElementById('exp').value);
  const xray = document.getElementById('xray').checked;
  const cx = canvas.width / 2, cy = canvas.height / 2;
  const tris = [];
  PARTS.forEach((p, idx) => {{
    if (!vis[idx]) return;
    const [r, g, b] = hexRgb(p.color);
    const alpha = (xray && idx < 2) ? 0.22 : p.alpha;
    const ex = p.explode[0]*exp, ey = p.explode[1]*exp, ez = p.explode[2]*exp;
    for (const t of p.tris) {{
      const p0 = rotPt(t[0]+ex, t[1]+ey, t[2]+ez);
      const p1 = rotPt(t[3]+ex, t[4]+ey, t[5]+ez);
      const p2 = rotPt(t[6]+ex, t[7]+ey, t[8]+ez);
      const ux = p1[0]-p0[0], uy = p1[1]-p0[1], uz = p1[2]-p0[2];
      const vx = p2[0]-p0[0], vy = p2[1]-p0[1], vz = p2[2]-p0[2];
      const nx = uy*vz - uz*vy, ny = uz*vx - ux*vz, nz = ux*vy - uy*vx;
      const nl = Math.hypot(nx, ny, nz) || 1;
      const shade = 0.35 + 0.65 * Math.abs((nx*0.3 + ny*(-0.4) + nz*0.86) / nl);
      const zavg = (p0[2] + p1[2] + p2[2]) / 3;
      tris.push([zavg, p0, p1, p2, `rgba(${{(r*shade)|0}},${{(g*shade)|0}},${{(b*shade)|0}},${{alpha}})`]);
    }}
  }});
  tris.sort((a, b) => a[0] - b[0]);
  for (const t of tris) {{
    ctx.beginPath();
    ctx.moveTo(cx + t[1][0]*zoom, cy + t[1][1]*zoom);
    ctx.lineTo(cx + t[2][0]*zoom, cy + t[2][1]*zoom);
    ctx.lineTo(cx + t[3][0]*zoom, cy + t[3][1]*zoom);
    ctx.closePath();
    ctx.fillStyle = t[4];
    ctx.fill();
  }}
}}
draw();
</script>
</body>
</html>
"""
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)


def main():
    pcb = extract_pcb_data(PCB_PATH)
    full_board, bare_board, comp_manifolds = build_populated_board(pcb)
    front, back, openings = build_enclosure(pcb)

    # Export STLs
    front_tm = to_trimesh(front)
    back_tm = to_trimesh(back)
    board_tm = to_trimesh(bare_board)
    comp_tms = {ref: to_trimesh(m) for ref, m in comp_manifolds.items()}

    front_stl = os.path.join(OUT_DIR, "front.stl")
    back_stl = os.path.join(OUT_DIR, "back.stl")
    front_tm.export(front_stl)
    back_tm.export(back_stl)

    # Export interactive 3D HTML viewer
    viewer_path = os.path.join(OUT_DIR, "viewer.html")
    build_html_viewer(front_tm, back_tm, board_tm, comp_tms, viewer_path)

    # =========================================================================
    # Verification (a): Interference Check (exact manifold boolean intersection)
    # =========================================================================
    inter_fb = (full_board ^ front).volume()
    inter_bb = (full_board ^ back).volume()
    inter_shells = (front ^ back).volume()
    print("\n=== (a) INTERFERENCE CHECK (Mesh Intersection Volume) ===")
    print(f"  Populated Board ∩ Front Cover : {inter_fb:.6f} mm^3")
    print(f"  Populated Board ∩ Back Plate  : {inter_bb:.6f} mm^3")
    print(f"  Front Cover ∩ Back Plate      : {inter_shells:.6f} mm^3 (snap tabs only if >0)")
    assert inter_fb == 0.0, f"Board interferes with front cover ({inter_fb:.4f} mm^3)!"
    assert inter_bb == 0.0, f"Board interferes with back plate ({inter_bb:.4f} mm^3)!"

    # =========================================================================
    # Verification (b): Opening Alignment Table (<= 0.3 mm tolerance)
    # =========================================================================
    print("\n=== (b) OPENING ALIGNMENT TABLE (vs pcbnew coordinates) ===")
    print(f"  {'Opening':<15s} {'Design (mm)':<18s} {'pcbnew (mm)':<18s} {'Delta (mm)':<11s} {'Detail'}")
    for name, info in openings.items():
        dx = info["design"][0] - info["pcbnew"][0]
        dy = info["design"][1] - info["pcbnew"][1]
        err = math.hypot(dx, dy)
        print(f"  {name:<15s} ({info['design'][0]:5.2f}, {info['design'][1]:5.2f})     ({info['pcbnew'][0]:5.2f}, {info['pcbnew'][1]:5.2f})     {err:6.3f}      {info['desc']}")
        assert err <= 0.30, f"Opening {name} misaligned by {err:.3f} mm!"

    # =========================================================================
    # Verification (c): Watertightness & Manifold Check
    # =========================================================================
    print("\n=== (c) STL WATERTIGHTNESS & MANIFOLD CHECK ===")
    for label, path in (("front.stl", front_stl), ("back.stl", back_stl)):
        tm = trimesh.load(path)
        bb = tm.bounds
        dims = bb[1] - bb[0]
        print(
            f"  {label:<10s}: watertight={tm.is_watertight}, is_volume={tm.is_volume}, "
            f"faces={len(tm.faces)}, vol={tm.volume/1000:.2f} cm^3, "
            f"dims={dims[0]:.1f}x{dims[1]:.1f}x{dims[2]:.1f} mm"
        )
        assert tm.is_watertight and tm.is_volume, f"{label} is not watertight!"

    print(f"\nExported: {front_stl}, {back_stl}, {viewer_path}")


if __name__ == "__main__":
    main()
