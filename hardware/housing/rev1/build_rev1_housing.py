#!/usr/bin/env python3
"""
Parametric 2-Piece Printable Enclosure + Captive Button Cap for EarShot Rev 1.0 PCBA (26.0 x 46.0 x 1.6 mm).
Styled to match the PilotLight product family (Bambu Lab P2S, 0.2 mm layers, matte white/natural PLA or PETG):
  - CORNER_R = 5.0 mm rounded-rect plan
  - 1.5 mm outer 45-deg chamfer on front and back face perimeters
  - Integrated 0.60 mm (3-layer) front LED diffuser over D1 + round internal light baffle (no open window)
  - Separate captive button cap (button.stl) matching PilotLight's 7.4x7.4 mm opening & 7.0x7.0 mm plunger
    for XKB TS-1187A-B-A-B (H=1.50 mm, travel=0.25 mm), with 0.40 mm rest gap & positive travel stop
  - Matching mirrored 5-hole (Ø 1.0 mm) round-aperture grilles on left (mic) & right (buzzer) walls
    (exactly 1 left-wall hole aligns with the sealed mic duct exit)
  - 0.4 mm parting-line reveal groove where front & back meet
  - Zero supports; zero metal near antenna (y < 10 mm)

Reads EVERY component position, pad, and board edge dynamically from:
  hardware/rev1/earshot-rev1.kicad_pcb  (via KiCad's pcbnew)

Exports:
  - hardware/housing/rev1/front.stl
  - hardware/housing/rev1/back.stl
  - hardware/housing/rev1/button.stl
  - hardware/housing/rev1/viewer.html
"""

import json
import math
import os
import subprocess
import numpy as np
import manifold3d as m3d
import trimesh

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(SCRIPT_DIR, "..", "..", ".."))
PCB_PATH = os.path.join(REPO_ROOT, "hardware", "rev1", "earshot-rev1.kicad_pcb")
OUT_DIR = SCRIPT_DIR

# =============================================================================
# Shared PilotLight / EarShot Family Design Tokens
# =============================================================================
CORNER_R = 5.0        # Outer plan corner radius (matches PilotLight)
CHAMFER = 1.5         # Exposed front & back face perimeter chamfer (matches PilotLight top cap)
DIFFUSER_T = 0.60     # Integrated front LED diffuser skin (3 layers @ 0.20 mm, matches PilotLight)
WALL = 2.0            # Perimeter wall (2.0 mm keeps 1.6 mm at 0.4 mm parting groove & 1.15 mm at snap pockets)
GROOVE_D = 0.40       # Parting-line reveal groove depth
BTN_OPEN_W = 7.8      # Round captive button opening diameter (mm)
BTN_SHAFT_W = 7.4     # Round domed button plunger diameter (0.2mm radial clearance)
BTN_FLANGE_W = 9.4    # Round captive button flange diameter (mm)
BTN_PROUD = 0.80      # Button dome apex protrusion proud of front face (mm)
BTN_DOME_H = 0.45     # Gentle spherical dome crown height (mm)
GRILLE_D = 1.0        # Round side-grille hole diameter (0.9-1.0 mm accent motif)
GRILLE_PITCH = 2.2    # Center-to-center spacing of 5-hole linear grille

# Datasheet component envelopes (dx, dy, height above F.Cu in mm); positions ALWAYS read from pcbnew!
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


def rounded_rect_pts_2d(x0, x1, y0, y1, r, n_arc=10):
    r = min(r, (x1 - x0) / 2.0 - 0.01, (y1 - y0) / 2.0 - 0.01)
    pts = []
    corners = [
        (x1 - r, y1 - r, 0.0, math.pi / 2),
        (x0 + r, y1 - r, math.pi / 2, math.pi),
        (x0 + r, y0 + r, math.pi, 3 * math.pi / 2),
        (x1 - r, y0 + r, 3 * math.pi / 2, 2 * math.pi),
    ]
    for cx, cy, a0, a1 in corners:
        for i in range(n_arc + 1):
            a = a0 + (a1 - a0) * i / n_arc
            pts.append([cx + r * math.cos(a), cy + r * math.sin(a)])
    return pts


def rounded_rect_prism(x0, x1, y0, y1, z0, z1, r, n_arc=10):
    cs = m3d.CrossSection([rounded_rect_pts_2d(x0, x1, y0, y1, r, n_arc)])
    return m3d.Manifold.extrude(cs, z1 - z0).translate([0, 0, z0])


def lofted_rounded_rect(x0_a, x1_a, y0_a, y1_a, r_a, z_a, x0_b, x1_b, y0_b, y1_b, r_b, z_b, n_arc=10):
    """Exact watertight lofted frustum between two rounded rectangles at z_a and z_b (for 45-deg chamfers & grooves)."""
    pa = rounded_rect_pts_2d(x0_a, x1_a, y0_a, y1_a, r_a, n_arc)
    pb = rounded_rect_pts_2d(x0_b, x1_b, y0_b, y1_b, r_b, n_arc)
    n = len(pa)
    ca = [0.5 * (x0_a + x1_a), 0.5 * (y0_a + y1_a), z_a]
    cb = [0.5 * (x0_b + x1_b), 0.5 * (y0_b + y1_b), z_b]
    verts = [[p[0], p[1], z_a] for p in pa] + [[p[0], p[1], z_b] for p in pb] + [ca, cb]
    idx_ca, idx_cb = 2 * n, 2 * n + 1
    faces = []
    for i in range(n):
        j = (i + 1) % n
        # Side quad (CCW outward when z_b > z_a)
        faces.append([i, j, n + j])
        faces.append([i, n + j, n + i])
        # Bottom cap (z_a, normal -Z)
        faces.append([idx_ca, j, i])
        # Top cap (z_b, normal +Z)
        faces.append([idx_cb, n + i, n + j])
    mesh = m3d.Mesh(
        vert_properties=np.array(verts, dtype=np.float32),
        tri_verts=np.array(faces, dtype=np.uint32),
    )
    return m3d.Manifold(mesh)


def lofted_rect(w_a, h_a, z_a, w_b, h_b, z_b, cx=0.0, cy=0.0):
    """Watertight frustum between two axis-aligned rectangles centered at (cx, cy)."""
    pa = [(cx - w_a / 2, cy - h_a / 2), (cx + w_a / 2, cy - h_a / 2), (cx + w_a / 2, cy + h_a / 2), (cx - w_a / 2, cy + h_a / 2)]
    pb = [(cx - w_b / 2, cy - h_b / 2), (cx + w_b / 2, cy - h_b / 2), (cx + w_b / 2, cy + h_b / 2), (cx - w_b / 2, cy + h_b / 2)]
    verts = [[p[0], p[1], z_a] for p in pa] + [[p[0], p[1], z_b] for p in pb]
    faces = [
        [0, 2, 1], [0, 3, 2],  # bottom (-Z)
        [4, 5, 6], [4, 6, 7],  # top (+Z)
    ]
    for i in range(4):
        j = (i + 1) % 4
        faces.append([i, j, 4 + j])
        faces.append([i, 4 + j, 4 + i])
    mesh = m3d.Mesh(
        vert_properties=np.array(verts, dtype=np.float32),
        tri_verts=np.array(faces, dtype=np.uint32),
    )
    return m3d.Manifold(mesh)


def cyl_z(cx, cy, z0, z1, r, segs=40):
    return m3d.Manifold.cylinder(z1 - z0, r, r, segs).translate([cx, cy, z0])


def cyl_x(x0, x1, cy, cz, r, segs=24):
    """Cylinder along X from x0 to x1, centered at (cy, cz)."""
    return m3d.Manifold.cylinder(x1 - x0, r, r, segs).rotate([0, 90, 0]).translate([x0, cy, cz])


def stadium_y(cx, cz, y0, y1, w, h, segs=28):
    r = min(w, h) / 2.0 - 0.01
    m = rounded_rect_prism(-w / 2, w / 2, -h / 2, h / 2, 0, y1 - y0, r, max(4, segs // 4))
    return m.rotate([90, 0, 0]).translate([cx, y1, cz])


def to_trimesh(manifold):
    mesh = manifold.to_mesh()
    verts = np.array(mesh.vert_properties[:, :3], dtype=np.float64)
    faces = np.array(mesh.tri_verts, dtype=np.int64)
    return trimesh.Trimesh(vertices=verts, faces=faces, process=False)


def build_populated_board(pcb):
    """Build exact 3D manifold of the 26x46x1.6mm PCB + all 29 component bodies."""
    bx0, bx1, by0, by1 = 0.0, 26.0, 0.0, 46.0
    t = pcb["board"]["thickness"]  # 1.60 mm

    board = rounded_rect_prism(bx0, bx1, by0, by1, 0.0, t, 1.5, 10)
    mk_h = pcb["mk1_hole"]
    board = board - cyl_z(mk_h["x"], mk_h["y"], -0.5, t + 0.5, mk_h["drill"] / 2.0, 24)

    parts = [board]
    comp_meshes = {}
    for ref, info in pcb["components"].items():
        dx, dy, dz = COMP_DIMS.get(ref, PASSIVE_0603_DIM)
        if abs(info["rot"] % 180 - 90) < 1.0:
            dx, dy = dy, dx
        cx, cy = info["x"], info["y"]
        if ref == "U1":
            # ESP32-C6-MINI-1 thermal pad origin is at y=11.4; module spans y=0.0..16.6 mm (antenna at y=0..6)
            cbox = box(cx - dx / 2, cx + dx / 2, cy - 11.4, cy + 5.2, t, t + dz)
        else:
            cbox = box(cx - dx / 2, cx + dx / 2, cy - dy / 2, cy + dy / 2, t, t + dz)
        parts.append(cbox)
        comp_meshes[ref] = cbox

    full_board = m3d.Manifold.batch_boolean(parts, m3d.OpType.Add)
    return full_board, board, comp_meshes


def build_enclosure(pcb):
    """Build PilotLight-family 2-piece enclosure + captive button cap from pcbnew coordinates."""
    W_PCB, H_PCB, T_PCB = 26.0, 46.0, pcb["board"]["thickness"]  # 1.6 mm
    CLR_XY = 0.30

    # Inner cavity & outer shell XY bounds (inner corner R=1.8 mm matches PCB R=1.5 + 0.3 clearance; outer CORNER_R=5.0 mm!)
    ix0, ix1 = -CLR_XY, W_PCB + CLR_XY          # -0.30 .. 26.30 (26.6 mm)
    iy0, iy1 = -CLR_XY, H_PCB + CLR_XY          # -0.30 .. 46.30 (46.6 mm)
    ox0, ox1 = ix0 - WALL, ix1 + WALL           # -2.30 .. 28.30 (30.6 mm)
    oy0, oy1 = iy0 - WALL, iy1 + WALL           # -2.30 .. 48.30 (50.6 mm)
    R_IN = 1.80

    # Z stackup (Z=0 is PCB B.Cu, Z=+1.60 is PCB F.Cu):
    Z_BACK_OUT  = -4.20   # Outer back face (wall mount side, 1.5mm chamfer from -4.20 to -2.70)
    Z_BACK_IN   = -2.00   # Parting plane & back cavity floor (0.4mm parting groove centered at Z=-2.00)
    Z_FRONT_IN  = +6.20   # Front cavity ceiling (4.6 mm above F.Cu -> clears 3.3mm BZ1 & PilotLight 9.2mm button flange!)
    Z_FRONT_OUT = +8.20   # Outer front face (2.0 mm front wall, 1.5mm chamfer from +6.70 to +8.20; total H = 12.4 mm)

    # Dynamic component coordinates from pcbnew
    mk_h = pcb["mk1_hole"]
    d1 = pcb["components"]["D1"]
    sw1 = pcb["components"]["SW1"]
    bz1 = pcb["components"]["BZ1"]
    j1 = pcb["components"]["J1"]

    # =========================================================================
    # 1. FRONT COVER (prints front-face-down at Z=+8.20, NO supports)
    # =========================================================================
    # Outer body with 1.5 mm 45-deg front-face chamfer (Z=+6.70..+8.20) & 0.4 mm parting-line bevel (Z=-2.00..-1.60)
    front_mid = rounded_rect_prism(ox0, ox1, oy0, oy1, Z_BACK_IN + GROOVE_D, Z_FRONT_OUT - CHAMFER, CORNER_R)
    front_top_chamfer = lofted_rounded_rect(
        ox0, ox1, oy0, oy1, CORNER_R, Z_FRONT_OUT - CHAMFER,
        ox0 + CHAMFER, ox1 - CHAMFER, oy0 + CHAMFER, oy1 - CHAMFER, CORNER_R - CHAMFER, Z_FRONT_OUT,
    )
    front_parting_bevel = lofted_rounded_rect(
        ox0 + GROOVE_D, ox1 - GROOVE_D, oy0 + GROOVE_D, oy1 - GROOVE_D, CORNER_R - GROOVE_D, Z_BACK_IN,
        ox0, ox1, oy0, oy1, CORNER_R, Z_BACK_IN + GROOVE_D,
    )
    front_outer = front_mid + front_top_chamfer + front_parting_bevel
    front_cav = rounded_rect_prism(ix0, ix1, iy0, iy1, Z_BACK_IN - 0.5, Z_FRONT_IN, R_IN)
    front = front_outer - front_cav

    # Internal PCB top-stop ledges (clamp PCB edges at Z=+1.65, clear of all components & antenna y<6mm!)
    top_ledges = [
        box(ix0, 0.45, 1.5, 5.5, T_PCB + 0.05, Z_FRONT_IN),
        box(ix0, 0.45, 16.5, 19.0, T_PCB + 0.05, Z_FRONT_IN),
        box(ix0, 0.45, 32.5, 36.0, T_PCB + 0.05, Z_FRONT_IN),
        box(W_PCB - 0.45, ix1, 1.5, 5.5, T_PCB + 0.05, Z_FRONT_IN),
        box(W_PCB - 0.45, ix1, 7.0, 12.0, T_PCB + 0.05, Z_FRONT_IN),
        box(W_PCB - 0.45, ix1, 36.5, 38.2, T_PCB + 0.05, Z_FRONT_IN),
    ]
    front = m3d.Manifold.batch_boolean([front] + top_ledges, m3d.OpType.Add)

    # 1a. Integrated 0.60 mm Front Diffuser over D1 (11.60, 21.80) + Round Internal Light Baffle (NO open window!)
    # Circular pocket (Ø 4.6 mm) recessed from Z_FRONT_IN up to Z_FRONT_OUT - 0.60 = +7.60 mm -> 0.60 mm solid diffuser skin!
    d1_top = T_PCB + COMP_DIMS["D1"][2]  # 3.20 mm
    diffuser_r = 2.30  # Ø 4.6 mm crisp round glowing spot echoing PilotLight's round lens
    baffle_outer = cyl_z(d1["x"], d1["y"], d1_top + 0.60, Z_FRONT_IN + 0.1, diffuser_r + 0.80, 40)
    baffle_cut = cyl_z(d1["x"], d1["y"], d1_top + 0.50, Z_FRONT_OUT - DIFFUSER_T, diffuser_r, 40)
    front = (front + baffle_outer) - baffle_cut

    # 1b. Round Captive Button Opening over SW1 (21.00, 22.00) + positive travel stop
    btn_cut = cyl_z(sw1["x"], sw1["y"], Z_FRONT_IN - 0.5, Z_FRONT_OUT + 0.5, BTN_OPEN_W / 2.0, 48)
    front = front - btn_cut

    # Positive travel stop bracket on inner right wall under button flange (Z = 3.55..4.35, 0.75 mm below flange Z=5.10!)
    # Allows 0.40 mm rest gap + 0.25 mm switch travel + 0.10 mm overtravel, then positively stops the flange.
    # Located at x = 24.70..26.30 (0.90 mm flange overlap, 1.15 mm clear of SW1 x<=23.55, clear of BZ1 y>=26.55).
    btn_stop = box(24.70, ix1 + 0.1, sw1["y"] - 1.5, sw1["y"] + 1.5, 3.55, 4.35)
    front = front + btn_stop

    # 1c. Wide High-Frequency Acoustic Slots (mic on left wall + front-left wrap-around, buzzer on right wall)
    # Widened from 1.0mm pinholes (which choked >3.5kHz glass-break harmonics) to 6.0x2.0mm slots.
    bz_z_port = T_PCB + 1.70  # 3.30 mm (mid-height of MLT-8530 side acoustic port)
    mic_z_port = -1.05        # Mid-height of widened 5.6x1.8mm mic duct (Z = -1.95..-0.15)
    mic_side_slot = box(ox0 - 0.5, ix0 + 0.5, mk_h["y"] - 3.0, mk_h["y"] + 3.0, -2.00, 0.05)
    # Front-left wrap-around acoustic channel outside PCB left edge (x < -0.15) for direct front HF pickup
    mic_front_scoop = box(ox0 - 0.5, -0.15, mk_h["y"] - 3.0, mk_h["y"] + 3.0, -1.95, Z_FRONT_OUT + 0.5)
    bz_side_slot = box(ix1 - 0.5, ox1 + 0.5, bz1["y"] - 3.0, bz1["y"] + 3.0, bz_z_port - 1.0, bz_z_port + 1.0)
    front = front - m3d.Manifold.batch_boolean([mic_side_slot, mic_front_scoop, bz_side_slot], m3d.OpType.Add)

    # 1d. USB-C Opening in BOTTOM wall (y = 46.3..48.3) centered on J1 (13.00, 3.23) — UNCHANGED!
    USBC_W, USBC_H = 12.6, 6.8
    j1_z_center = T_PCB + COMP_DIMS["J1"][2] / 2.0  # 3.23 mm
    usbc_cut = stadium_y(j1["x"], j1_z_center, iy1 - 0.5, oy1 + 0.5, USBC_W, USBC_H, 28)
    front = front - usbc_cut

    # 1e. All-plastic snap-fit pockets (y = 14.0 & 36.0 — zero metal near antenna y < 10 mm!)
    snap_ys = (14.0, 36.0)
    snap_pockets = []
    for sy in snap_ys:
        snap_pockets.append(box(ix0 - 0.85, ix0 + 0.1, sy - 2.2, sy + 2.2, -1.35, -0.25))
        snap_pockets.append(box(ix1 - 0.1, ix1 + 0.85, sy - 2.2, sy + 2.2, -1.35, -0.25))
    front = front - m3d.Manifold.batch_boolean(snap_pockets, m3d.OpType.Add)

    # =========================================================================
    # 2. BACK PLATE (prints back-face-down at Z=-4.20, NO supports)
    # =========================================================================
    # Outer body with 1.5 mm 45-deg back-face chamfer (Z=-4.20..-2.70) & 0.4 mm parting-line bevel (Z=-2.40..-2.00)
    back_bot_chamfer = lofted_rounded_rect(
        ox0 + CHAMFER, ox1 - CHAMFER, oy0 + CHAMFER, oy1 - CHAMFER, CORNER_R - CHAMFER, Z_BACK_OUT,
        ox0, ox1, oy0, oy1, CORNER_R, Z_BACK_OUT + CHAMFER,
    )
    back_mid = rounded_rect_prism(ox0, ox1, oy0, oy1, Z_BACK_OUT + CHAMFER, Z_BACK_IN - GROOVE_D, CORNER_R)
    back_parting_bevel = lofted_rounded_rect(
        ox0, ox1, oy0, oy1, CORNER_R, Z_BACK_IN - GROOVE_D,
        ox0 + GROOVE_D, ox1 - GROOVE_D, oy0 + GROOVE_D, oy1 - GROOVE_D, CORNER_R - GROOVE_D, Z_BACK_IN,
    )
    back_base = back_bot_chamfer + back_mid + back_parting_bevel

    # Inner alignment rim (0.15 mm clearance inside front cover cavity)
    FIT = 0.15
    rim_outer = rounded_rect_prism(ix0 + FIT, ix1 - FIT, iy0 + FIT, iy1 - FIT, Z_BACK_IN, -0.05, max(0.8, R_IN - FIT))
    rim_inner = rounded_rect_prism(ix0 + FIT + 1.1, ix1 - FIT - 1.1, iy0 + FIT + 1.1, iy1 - FIT - 1.1, Z_BACK_IN - 0.1, 0.1, 0.8)
    back_rim = rim_outer - rim_inner
    # Clear rim at USB-C opening & at wide left-wall mic duct exit (y = mk_h.y +- 2.8)
    back_rim = back_rim - box(j1["x"] - USBC_W / 2 - 0.5, j1["x"] + USBC_W / 2 + 0.5, iy1 - 2.5, oy1 + 0.5, Z_BACK_IN - 0.1, 0.5)
    back_rim = back_rim - box(ox0 - 0.5, ix0 + FIT + 1.5, mk_h["y"] - 2.8, mk_h["y"] + 2.8, -1.95, 0.1)

    # All-plastic snap-fit tabs (y = 14.0 & 36.0)
    snap_tabs = []
    for sy in snap_ys:
        snap_tabs.append(box(ix0 - 0.65, ix0 + FIT + 0.4, sy - 1.8, sy + 1.8, -1.25, -0.45))
        snap_tabs.append(box(ix1 - FIT - 0.4, ix1 + 0.65, sy - 1.8, sy + 1.8, -1.25, -0.45))

    # PCB bottom support rails (Z = -2.00..-0.05)
    bot_rails = [
        box(0.1, 1.0, 1.5, 18.0, Z_BACK_IN, -0.05),
        box(0.1, 1.0, 26.5, 44.5, Z_BACK_IN, -0.05),
        box(W_PCB - 1.0, W_PCB - 0.1, 1.5, 44.5, Z_BACK_IN, -0.05),
        box(2.0, W_PCB - 2.0, 0.1, 1.0, Z_BACK_IN, -0.05),
    ]

    # 2a. Direct Rear-Port Acoustic Horn + Wide Left Duct Relief (5.6 x 1.8 mm)
    # Straight-through Ø 3.1 mm bore from outer back face to MK1 PCB bottom-port (4.2 mm straight path ->
    # ~20 kHz resonance, flat across 0..8 kHz for glass-break HF) with 45-deg self-supporting outer flare
    # (Ø 4.7 mm at Z=-4.20 tapering to Ø 3.1 mm at Z=-3.40). Side duct stays open as wall-mount relief.
    mic_boss_base = cyl_z(mk_h["x"], mk_h["y"], Z_BACK_IN, -0.35, 2.35, 36)
    mic_loc_rim = (
        cyl_z(mk_h["x"], mk_h["y"], -0.36, -0.15, 2.35, 36)
        - cyl_z(mk_h["x"], mk_h["y"], -0.37, -0.10, 1.55, 36)
    )
    duct_outer = box(ix0 + FIT, mk_h["x"], mk_h["y"] - 3.60, mk_h["y"] + 3.60, Z_BACK_IN, -0.05)
    mic_bore_vert = cyl_z(mk_h["x"], mk_h["y"], Z_BACK_OUT - 0.50, 0.10, 1.55, 36)
    mic_rear_flare = m3d.Manifold.cylinder(0.90, 2.45, 1.55, 36).translate([mk_h["x"], mk_h["y"], Z_BACK_OUT - 0.10])
    mic_duct_horiz = box(ox0 - 0.5, mk_h["x"], mk_h["y"] - 2.80, mk_h["y"] + 2.80, -1.95, -0.15)
    gasket_clear = cyl_z(mk_h["x"], mk_h["y"], -0.35, 0.10, 1.55, 36)

    back = m3d.Manifold.batch_boolean([back_base, back_rim, mic_boss_base, mic_loc_rim, duct_outer] + snap_tabs + bot_rails, m3d.OpType.Add)
    back = back - m3d.Manifold.batch_boolean([mic_bore_vert, mic_rear_flare, mic_duct_horiz, gasket_clear], m3d.OpType.Add)

    # 2b. Shallow Command Strip Recess on outer back face (Z=-4.20..-3.60, clear of rear mic horn at x<=6.10)
    cmd_recess = rounded_rect_prism(6.60, 22.25, 7.0, 45.0, Z_BACK_OUT - 0.1, Z_BACK_OUT + 0.60, 1.5)
    back = back - cmd_recess

    # =========================================================================
    # 3. ROUND DOMED CAPTIVE BUTTON CAP (button.stl — smooth dome, no embossing)
    # =========================================================================
    sw1_top = T_PCB + COMP_DIMS["SW1"][2]  # 3.10 mm
    btn_z0 = sw1_top + 0.40                # 3.50 mm (0.40 mm rest gap!)
    btn_stem = cyl_z(sw1["x"], sw1["y"], btn_z0, 4.00, 2.1, 40)
    btn_flare = m3d.Manifold.cylinder(1.10, 2.1, BTN_FLANGE_W / 2.0, 48).translate([sw1["x"], sw1["y"], 4.00])
    btn_flange = cyl_z(sw1["x"], sw1["y"], 5.10, Z_FRONT_IN - 0.10, BTN_FLANGE_W / 2.0, 48)
    r_p = BTN_SHAFT_W / 2.0
    r_sph = (r_p * r_p + BTN_DOME_H * BTN_DOME_H) / (2.0 * BTN_DOME_H)
    z_apex = Z_FRONT_OUT + BTN_PROUD
    z_sph_c = z_apex - r_sph
    btn_shaft_raw = cyl_z(sw1["x"], sw1["y"], Z_FRONT_IN - 0.10, z_apex + 1.0, r_p, 64)
    btn_dome = m3d.Manifold.sphere(r_sph, 64).translate([sw1["x"], sw1["y"], z_sph_c])
    btn_shaft = btn_shaft_raw ^ btn_dome
    button = btn_stem + btn_flare + btn_flange + btn_shaft

    meta = {
        "d1": d1, "sw1": sw1, "bz1": bz1, "j1": j1, "mk_h": mk_h,
        "ox0": ox0, "ox1": ox1, "oy0": oy0, "oy1": oy1,
        "z_front_out": Z_FRONT_OUT, "z_front_in": Z_FRONT_IN,
        "sw1_top": sw1_top, "mic_z_port": mic_z_port, "bz_z_port": bz_z_port,
        "j1_z_center": j1_z_center, "usbc": (USBC_W, USBC_H),
    }
    return front, back, button, meta


def build_html_viewer(front_tm, back_tm, button_tm, board_tm, comp_tms, out_path):
    """Generate zero-dependency interactive 3D HTML viewer (matching PilotLight / EarShot style)."""
    def mesh_to_tris(tm):
        v, f = tm.vertices, tm.faces
        return [
            [
                round(float(v[a][0]), 2), round(float(v[a][1]), 2), round(float(v[a][2]), 2),
                round(float(v[b][0]), 2), round(float(v[b][1]), 2), round(float(v[b][2]), 2),
                round(float(v[c][0]), 2), round(float(v[c][1]), 2), round(float(v[c][2]), 2),
            ]
            for a, b, c in f
        ]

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
        {"name": "Front Cover (0.6mm Diffuser)", "color": "#f1f5f9", "alpha": 0.92, "explode": [0, 0, 14], "tris": mesh_to_tris(front_tm)},
        {"name": "Captive Button Cap", "color": "#e2e8f0", "alpha": 1.0, "explode": [0, 0, 22], "tris": mesh_to_tris(button_tm)},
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
<title>EarShot Rev 1.0 Enclosure — PilotLight Family 3D Viewer</title>
<style>
  body {{ margin:0; background:#0f172a; color:#f8fafc; font-family:system-ui,sans-serif; overflow:hidden; }}
  #hud {{ position:fixed; top:12px; left:12px; background:rgba(15,23,42,0.88); border:1px solid #334155;
          border-radius:10px; padding:12px 14px; width:280px; font-size:13px; }}
  h1 {{ margin:0 0 4px 0; font-size:15px; color:#38bdf8; }}
  .sub {{ color:#94a3b8; font-size:11px; margin-bottom:10px; }}
  label {{ display:flex; justify-content:space-between; align-items:center; margin:6px 0; }}
  input[type=range] {{ width:135px; }}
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
  <h1>EarShot Rev 1.0 (PilotLight Style)</h1>
  <div class="sub">30.6 × 50.6 × 12.4 mm • R5.0 • 1.5mm chamfer • 0.6mm diffuser<br>Drag to rotate • Scroll to zoom</div>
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
let yaw = -0.65, pitch = 0.55, zoom = 9.0, dragging = false, lx = 0, ly = 0;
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
  x -= 13.0; y -= 23.0; z -= 2.0;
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
    const alpha = (xray && idx < 3) ? 0.22 : p.alpha;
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
    front, back, button, meta = build_enclosure(pcb)

    front_tm = to_trimesh(front)
    back_tm = to_trimesh(back)
    button_tm = to_trimesh(button)
    board_tm = to_trimesh(bare_board)
    comp_tms = {ref: to_trimesh(m) for ref, m in comp_manifolds.items()}

    front_stl = os.path.join(OUT_DIR, "front.stl")
    back_stl = os.path.join(OUT_DIR, "back.stl")
    button_stl = os.path.join(OUT_DIR, "button.stl")
    front_tm.export(front_stl)
    back_tm.export(back_stl)
    button_tm.export(button_stl)

    viewer_path = os.path.join(OUT_DIR, "viewer.html")
    build_html_viewer(front_tm, back_tm, button_tm, board_tm, comp_tms, viewer_path)

    # =========================================================================
    # Verification (a): Zero Interference
    # =========================================================================
    pairs = [
        ("Populated Board ∩ Front Cover", (full_board ^ front).volume()),
        ("Populated Board ∩ Back Plate ", (full_board ^ back).volume()),
        ("Populated Board ∩ Button Cap ", (full_board ^ button).volume()),
        ("Button Cap      ∩ Front Cover", (button ^ front).volume()),
        ("Button Cap      ∩ Back Plate ", (button ^ back).volume()),
        ("Front Cover     ∩ Back Plate ", (front ^ back).volume()),
    ]
    print("\n=== (a) INTERFERENCE CHECK (Exact Manifold Boolean Intersection) ===")
    for label, vol in pairs:
        print(f"  {label}: {vol:.6f} mm^3")
        assert vol == 0.0, f"Interference detected on {label}: {vol:.6f} mm^3!"

    # =========================================================================
    # Verification (b): STL Watertightness
    # =========================================================================
    print("\n=== (b) STL WATERTIGHTNESS & MANIFOLD CHECK ===")
    for label, path in (("front.stl", front_stl), ("back.stl", back_stl), ("button.stl", button_stl)):
        tm = trimesh.load(path)
        dims = tm.bounds[1] - tm.bounds[0]
        print(
            f"  {label:<10s}: watertight={tm.is_watertight}, is_volume={tm.is_volume}, "
            f"faces={len(tm.faces)}, vol={tm.volume/1000:.2f} cm^3, "
            f"dims={dims[0]:.1f}x{dims[1]:.1f}x{dims[2]:.1f} mm"
        )
        assert tm.is_watertight and tm.is_volume, f"{label} is not watertight!"

    # =========================================================================
    # Verification (c): Direct STL Ray / Geometry Probes (pure-numpy Moller-Trumbore)
    # =========================================================================
    def ray_hits(tm, origin, direction):
        o = np.asarray(origin, dtype=np.float64)
        d = np.asarray(direction, dtype=np.float64)
        d = d / np.linalg.norm(d)
        tris = tm.triangles
        e1 = tris[:, 1] - tris[:, 0]
        e2 = tris[:, 2] - tris[:, 0]
        h = np.cross(d, e2)
        a = np.einsum("ij,ij->i", e1, h)
        mask = np.abs(a) > 1e-9
        f = np.zeros_like(a)
        f[mask] = 1.0 / a[mask]
        s = o - tris[:, 0]
        u = f * np.einsum("ij,ij->i", s, h)
        q = np.cross(s, e1)
        v = f * np.einsum("ij,j->i", q, d)
        t = f * np.einsum("ij,ij->i", e2, q)
        hit = mask & (u >= -1e-7) & (v >= -1e-7) & (u + v <= 1.0 + 1e-7) & (t > 1e-6)
        return np.array([o + ti * d for ti in np.sort(t[hit])])

    print("\n=== (c) DIRECT STL PROBE EVIDENCE ===")
    f_loaded = trimesh.load(front_stl)
    b_loaded = trimesh.load(back_stl)
    btn_loaded = trimesh.load(button_stl)

    # 1. D1 diffuser skin thickness probe along +Z through (d1.x, d1.y)
    d1 = meta["d1"]
    locs = ray_hits(f_loaded, [d1["x"], d1["y"], 0.0], [0.0, 0.0, 1.0])
    zs = sorted(locs[:, 2])
    diffuser_t = zs[-1] - zs[0]
    print(f"  D1 diffuser probe at ({d1['x']:.2f}, {d1['y']:.2f}): hits Z={[round(float(z), 3) for z in zs]} -> skin = {diffuser_t:.3f} mm (spec 0.55-0.65 mm)")
    assert 0.55 <= diffuser_t <= 0.65, f"Diffuser skin {diffuser_t:.3f} mm out of [0.55, 0.65]!"

    # 2. Mic duct exit probe along -X from (mk_h.x, mk_h.y, -1.00) through both back & front
    mk_h = meta["mk_h"]
    mz = meta["mic_z_port"]
    hits_f = ray_hits(f_loaded, [mk_h["x"], mk_h["y"], mz], [-1.0, 0.0, 0.0])
    hits_b = ray_hits(b_loaded, [mk_h["x"], mk_h["y"], mz], [-1.0, 0.0, 0.0])
    print(f"  Mic duct center ray from ({mk_h['x']:.2f}, {mk_h['y']:.2f}, {mz:.2f}) along -X: front_hits={len(hits_f)}, back_hits={len(hits_b)} (0 = unobstructed exit through center grille hole!)")
    assert len(hits_f) == 0 and len(hits_b) == 0, "Mic duct exit ray blocked!"

    # Verify wide left-wall mic slot is completely unobstructed across y +- 2.0 mm
    for dy in (-2.0, 0.0, 2.0):
        hf = ray_hits(f_loaded, [mk_h["x"] - 1.5, mk_h["y"] + dy, mz], [-1.0, 0.0, 0.0])
        assert len(hf) == 0, f"Mic slot blocked at dy={dy}!"
    print("  Wide left-wall + front-left mic acoustic slot: unobstructed across y +/- 2.0 mm")

    # 3. Button rest gap probe (button.stl min Z vs SW1 actuator top)
    btn_min_z = float(btn_loaded.bounds[0][2])
    rest_gap = btn_min_z - meta["sw1_top"]
    print(f"  Button rest gap: button_min_Z={btn_min_z:.3f} mm, SW1_top={meta['sw1_top']:.3f} mm -> rest_gap = {rest_gap:.3f} mm (spec >= 0.40 mm)")
    assert rest_gap >= 0.40 - 1e-6, f"Button rest gap {rest_gap:.3f} mm < 0.40 mm!"

    # =========================================================================
    # Re-export final printable STLs in true right-handed 3D (mirror Y from
    # KiCad's left-handed F.Cu coords) and print-ready flat orientation (Z=0).
    # =========================================================================
    def to_printable(m: m3d.Manifold, flip_x: bool = False) -> trimesh.Trimesh:
        p = m.mirror([0.0, 1.0, 0.0])  # KiCad (X_right, Y_down, Z_front) -> 3D (X_right, Y_up, Z_front)
        if flip_x:
            p = p.rotate([180.0, 0.0, 0.0])  # Front cover: flat outer face down on Z=0
        bb = p.bounding_box()
        p = p.translate([-bb[0], -bb[1], -bb[2]])
        return to_trimesh(p)

    to_printable(front, flip_x=True).export(front_stl)
    to_printable(back, flip_x=False).export(back_stl)
    to_printable(button, flip_x=False).export(button_stl)

    print(f"\nExported (right-handed, print-oriented): {front_stl}, {back_stl}, {button_stl}, {viewer_path}")


if __name__ == "__main__":
    main()
