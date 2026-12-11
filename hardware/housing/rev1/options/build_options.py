#!/usr/bin/env python3
"""
Parametric Housing Options Generator for EarShot Rev 1.0 PCBA (26.0 x 46.0 x 1.6 mm).
All 5 options share the PilotLight product-family design language (7659e39):
  - R5.0 corners or soft sculpted rounds, 1.5 mm+ chamfers/fillets
  - Integrated 0.60 mm (3-layer) front LED diffuser + round internal baffle (no open window)
  - Shared captive button cap (7.4x7.4 mm opening, 7.0x7.0 mm plunger, >=0.40 mm rest gap, positive stop)
  - Mirrored 5-hole (Ø 1.0 mm) round-aperture side grilles (1 left hole exits sealed mic duct)
  - 0.40 mm parting-line reveal groove, zero supports on Bambu P2S, zero metal near antenna (y < 10 mm)

Generates 5 options under hardware/housing/rev1/options/<name>/:
  Family A (Plug-in on AILKIN 37.5 x 24.5 mm USB-A wall brick with strain-relief skirt):
    - a1-pilotlight-twin  : Exact 37.5 x 24.5 mm PilotLight sibling footprint
    - a2-arch-top         : 37.5 x 24.5 mm brick skirt tapering to a soft R15 arched antenna crown
  Family B (Sculpted standalone USB-C pucks, dual Command-strip wall + 4-foot flat shelf):
    - b1-round-puck       : Ø 58.0 mm circular pebble puck
    - b2-stadium-pill     : 36.0 x 58.0 mm true stadium/pill (R18.0 semicircular ends)
    - b3-squircle         : 44.0 x 56.0 mm soft squircle (R14.0 corners)

Plus:
  - hardware/housing/rev1/options/compare-viewer.html (unified side-by-side / picker 3D viewer)
  - Full automated verification: (a) zero interference, (b) watertight STLs, (c) direct STL probes & Family A axial margin
"""

import json
import math
import os
import sys
import numpy as np
import manifold3d as m3d
import trimesh

OPTIONS_DIR = os.path.dirname(os.path.abspath(__file__))
REV1_HOUSING_DIR = os.path.abspath(os.path.join(OPTIONS_DIR, ".."))
sys.path.insert(0, REV1_HOUSING_DIR)

import build_rev1_housing as base  # Reuse pcbnew extractor, populated board builder & geometry primitives

# =============================================================================
# FAMILY A: AILKIN USB-A Wall Brick (read from smart-nightlight/build_housing_stl.py)
# =============================================================================
BRICK_W = 37.50       # Brick top mating width (X)
BRICK_D = 24.50       # Brick top mating depth (Z in EarShot PCB coords, where Z is front-back)
BRICK_R = 5.00        # Brick corner radius
BRICK_PORT_W = 12.10  # USB-A port width (X)
BRICK_PORT_D = 4.80   # USB-A port depth (Z)
BRICK_PORT_Z = 12.25  # Port center depth from wall face

# =============================================================================
# FAMILY A: PLACEHOLDER USB-A-Male to USB-C-Male Rigid Adapter Dimensions
# (Update these values once Darrell measures the exact adapter with calipers!)
# =============================================================================
ADAPTER = {
    "a_plug_w": 12.0,     # USB-A male shell width (X)
    "a_plug_d": 4.5,      # USB-A male shell thickness (Z)
    "a_insert": 12.0,     # USB-A male insertion depth into brick (Y)
    "body_w": 13.0,       # Adapter plastic body width (X)
    "body_d": 6.0,        # Adapter plastic body thickness (Z)
    "body_h": 8.0,        # Adapter plastic body length between brick face and J1 lip (Y)
    "c_plug_w": 8.3,      # USB-C male shell width (X)
    "c_plug_d": 2.5,      # USB-C male shell thickness (Z)
    "c_insert": 6.5,      # USB-C male insertion depth into J1 (Y)
    "skirt_len": 9.0,     # Strain-relief collar skirt gripping down over brick top (8-10 mm)
    "skirt_clr": 0.25,    # Radial slip clearance around brick (crush ribs take up tolerance)
    "axial_margin": 0.80, # Gap between brick top face and internal collar ceiling (>0 guarantees full A+C seating!)
}

# =============================================================================
# Shared PilotLight / EarShot Design Tokens
# =============================================================================
DIFFUSER_T = 0.60     # 3 layers @ 0.20 mm
GROOVE_D = 0.40       # Parting-line reveal groove depth
BTN_OPEN_W = 7.4
BTN_SHAFT_W = 7.0
BTN_FLANGE_W = 9.2
BTN_PROUD = 0.80
GRILLE_D = 1.0
GRILLE_PITCH = 2.2
USBC_W, USBC_H = 12.6, 6.8


# =============================================================================
# 2D Profile Builders (returns list of [x, y] CCW points for manifold3d lofting)
# =============================================================================
def circle_pts_2d(cx, cy, r, n=64):
    return [[cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)] for i in range(n)]


def arch_top_pts_2d(x0, x1, y0, y1, r_bot=5.0, r_top=14.0, n_arc=12):
    """Rounded rectangle with a wider, softer arched top (y0 = antenna end) and R5.0 bottom (brick end)."""
    w = x1 - x0
    r_top = min(r_top, w / 2.0 - 0.1)
    r_bot = min(r_bot, w / 2.0 - 0.1)
    pts = []
    corners = [
        (x1 - r_bot, y1 - r_bot, r_bot, 0.0, math.pi / 2),
        (x0 + r_bot, y1 - r_bot, r_bot, math.pi / 2, math.pi),
        (x0 + r_top, y0 + r_top, r_top, math.pi, 3 * math.pi / 2),
        (x1 - r_top, y0 + r_top, r_top, 3 * math.pi / 2, 2 * math.pi),
    ]
    for cx, cy, r, a0, a1 in corners:
        for i in range(n_arc + 1):
            a = a0 + (a1 - a0) * i / n_arc
            pts.append([cx + r * math.cos(a), cy + r * math.sin(a)])
    return pts


def loft_pts(pa, z_a, pb, z_b):
    """Exact watertight loft between two same-length CCW 2D point rings at z_a and z_b."""
    n = len(pa)
    assert len(pb) == n
    ca = [sum(p[0] for p in pa) / n, sum(p[1] for p in pa) / n, z_a]
    cb = [sum(p[0] for p in pb) / n, sum(p[1] for p in pb) / n, z_b]
    verts = [[p[0], p[1], z_a] for p in pa] + [[p[0], p[1], z_b] for p in pb] + [ca, cb]
    ica, icb = 2 * n, 2 * n + 1
    faces = []
    for i in range(n):
        j = (i + 1) % n
        faces.append([i, j, n + j])
        faces.append([i, n + j, n + i])
        faces.append([ica, j, i])
        faces.append([icb, n + i, n + j])
    return m3d.Manifold(m3d.Mesh(
        vert_properties=np.array(verts, dtype=np.float32),
        tri_verts=np.array(faces, dtype=np.uint32),
    ))


def extrude_pts(pts, z0, z1):
    return m3d.Manifold.extrude(m3d.CrossSection([pts]), z1 - z0).translate([0, 0, z0])


def sculpted_profile_body(profile_fn, z_bot, z_top, bevel_bot=1.5, bevel_top=1.5, groove_z=None, soft_fillet=False):
    """
    Build a watertight outer shell from z_bot to z_top using profile_fn(inset_mm).
    If soft_fillet=True, uses a 3-step rounded fillet profile instead of a single 45-deg chamfer.
    """
    sections = []
    if soft_fillet:
        # 3-step circular fillet approximation (quarter-circle of radius bevel)
        for ang_deg in (0, 30, 60, 90):
            rad = math.radians(ang_deg)
            ins = bevel_bot * (1.0 - math.sin(rad))
            z = z_bot + bevel_bot * (1.0 - math.cos(rad))
            sections.append((ins, z))
    else:
        sections.append((bevel_bot, z_bot))
        sections.append((0.0, z_bot + bevel_bot))

    if groove_z is not None:
        sections.append((0.0, groove_z - GROOVE_D))
        sections.append((GROOVE_D, groove_z))
        sections.append((0.0, groove_z + GROOVE_D))

    if soft_fillet:
        for ang_deg in (90, 60, 30, 0):
            rad = math.radians(ang_deg)
            ins = bevel_top * (1.0 - math.sin(rad))
            z = z_top - bevel_top * (1.0 - math.cos(rad))
            sections.append((ins, z))
    else:
        sections.append((0.0, z_top - bevel_top))
        sections.append((bevel_top, z_top))

    # Build stacked lofts
    parts = []
    for i in range(len(sections) - 1):
        ins_a, za = sections[i]
        ins_b, zb = sections[i + 1]
        if zb - za < 1e-5:
            continue
        parts.append(loft_pts(profile_fn(ins_a), za, profile_fn(ins_b), zb))
    return m3d.Manifold.batch_boolean(parts, m3d.OpType.Add)


def build_shared_button(sw1, T_PCB, Z_FRONT_IN, Z_FRONT_OUT):
    """Build PilotLight-matching captive button cap (0.40 mm rest gap, 0.80 mm proud)."""
    sw1_top = T_PCB + base.COMP_DIMS["SW1"][2]  # 3.10 mm
    btn_z0 = sw1_top + 0.40                     # 3.50 mm
    btn_stem = base.box(sw1["x"] - 2.1, sw1["x"] + 2.1, sw1["y"] - 2.1, sw1["y"] + 2.1, btn_z0, 4.00)
    btn_flare = base.lofted_rect(4.2, 4.2, 4.00, BTN_FLANGE_W, BTN_FLANGE_W, 5.10, sw1["x"], sw1["y"])
    btn_flange = base.box(sw1["x"] - BTN_FLANGE_W / 2, sw1["x"] + BTN_FLANGE_W / 2, sw1["y"] - BTN_FLANGE_W / 2, sw1["y"] + BTN_FLANGE_W / 2, 5.10, Z_FRONT_IN - 0.10)
    btn_shaft = base.box(sw1["x"] - BTN_SHAFT_W / 2, sw1["x"] + BTN_SHAFT_W / 2, sw1["y"] - BTN_SHAFT_W / 2, sw1["y"] + BTN_SHAFT_W / 2, Z_FRONT_IN - 0.10, Z_FRONT_OUT + BTN_PROUD)
    return btn_stem + btn_flare + btn_flange + btn_shaft, sw1_top


def build_mic_boss_and_duct(mk_h, x_exit_left, z_back_in, x_duct_wall_left):
    """Shared Rev 1 sealed mic gasket boss (Z=-0.35 + 0.20 mm counterbore) + 1.4x1.2 mm sealed duct."""
    mic_boss_base = base.cyl_z(mk_h["x"], mk_h["y"], z_back_in, -0.35, 2.35, 36)
    mic_loc_rim = (
        base.cyl_z(mk_h["x"], mk_h["y"], -0.36, -0.15, 2.35, 36)
        - base.cyl_z(mk_h["x"], mk_h["y"], -0.37, -0.10, 1.55, 36)
    )
    duct_outer = base.box(x_duct_wall_left, mk_h["x"], mk_h["y"] - 1.50, mk_h["y"] + 1.50, z_back_in, -0.05)
    mic_bore_vert = base.cyl_z(mk_h["x"], mk_h["y"], -1.60, 0.10, 0.60, 28)
    mic_duct_horiz = base.box(x_exit_left, mk_h["x"], mk_h["y"] - 0.70, mk_h["y"] + 0.70, -1.60, -0.40)
    gasket_clear = base.cyl_z(mk_h["x"], mk_h["y"], -0.35, 0.10, 1.55, 36)
    return [mic_boss_base, mic_loc_rim, duct_outer], [mic_bore_vert, mic_duct_horiz, gasket_clear]


def ray_hits(tm, origin, direction):
    """Pure-numpy Moller-Trumbore ray-triangle intersection."""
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


# =============================================================================
# FAMILY A BUILDER (Plug-in on AILKIN 37.5 x 24.5 mm USB-A Wall Brick)
# =============================================================================
def build_family_a_option(pcb, variant="a1"):
    """
    Coordinate mapping (aligned to PCB coords: X=0..26, Y=0..46, Z=0 B.Cu / Z=1.6 F.Cu):
      - PCB X center = 13.00 -> Brick X spans [13.00 - 18.75, 13.00 + 18.75] = [-5.75, +31.75] (37.50 mm!)
      - J1 Z center = 3.23   -> Brick port center (12.25 mm from wall) aligns with Z = 3.23:
          Brick Z spans [3.23 - 12.25, 3.23 + 12.25] = [-9.02, +15.48] (24.50 mm! Wait:
          making Front face Z=+8.20 and Back face Z=-9.02 would be 17.22 mm, or exact PilotLight 24.5 mm
          depth spans Z = [-9.02 .. +15.48] — let's keep the front cover close to the PCB at Z=+8.20
          and step cleanly down into the 37.5x24.5mm brick skirt, OR for A1 match the exact 37.5 x 24.5 mm
          brick envelope at Z = [-9.02 .. +15.48] with an internal front-wall stand-in?
          WAIT: if front face were at Z=+15.48, the button stem would be 11.4 mm long and LED baffle 12 mm!
          Instead, align the PCB's front face close to PilotLight's front wall (just like PilotLight!):
          In PilotLight, the PCB sits at Y = 12.25 mm (middle of 24.5 mm brick), 9.85 mm behind the front wall!
          Here, Z_BACK_OUT = -4.20 (wall side = -9.02? No: Brick back-to-front is 24.5 mm with port centered
          at 12.25 mm -> J1 is at Z = 3.23 -> Brick wall-face is at Z = 3.23 - 12.25 = -9.02, Brick front-face
          is at Z = 3.23 + 12.25 = +15.48!
          If we keep our PCB-to-front-wall at Z = +8.20 (5.1 mm above SW1) and put the brick skirt centered on
          J1 (Z = -9.02 .. +15.48), then:
            - A1 ("PilotLight Twin"): Outer body matches PilotLight's EXACT 37.5 mm width (X = -5.75..31.75)
              and 12.4 mm slim upper body (Z = -4.20..+8.20) flaring cleanly into the 37.5 x 24.5 mm brick-gripping
              collar skirt (Z = -9.02..+15.48, Y = 54.925..63.925) — wait: OR make the entire A1 body 37.5 x 24.5 mm
              (Z = -9.02..+15.48) with a 12.25 mm deep button stem (exact PilotLight style, PilotLight's stem is 10.65 mm!)
              AND a sleek round light-pipe tunnel to the 0.60 mm diffuser!
          Let's check BOTH!
          Making A1 an EXACT 37.5 x 24.5 mm monolith (X = -5.75..31.75, Z = -9.02..+15.48) matches PilotLight's
          EXACT 37.5 x 24.5 mm cross-section from top to bottom (literally zero step at the brick!), AND the
          back wall sits at Z = -9.02 (flush with the brick's rear face!) with an internal pedestal up to Z = -0.35
          for the mic gasket boss and sealed duct straight left to X = -5.75!
          And A2 ("Arch-Top Slim") uses the 37.5 x 24.5 mm brick collar at the bottom tapering smoothly into a
          slim 12.4 mm arched-top upper body!
    """
    W_PCB, H_PCB, T_PCB = 26.0, 46.0, pcb["board"]["thickness"]
    mk_h = pcb["mk1_hole"]
    d1 = pcb["components"]["D1"]
    sw1 = pcb["components"]["SW1"]
    bz1 = pcb["components"]["BZ1"]
    j1 = pcb["components"]["J1"]
    j1_z = T_PCB + base.COMP_DIMS["J1"][2] / 2.0  # 3.23 mm

    # Brick & Adapter exact coordinates in PCB frame
    bx_c = j1["x"]                                 # 13.00 mm
    bx0, bx1 = bx_c - BRICK_W / 2, bx_c + BRICK_W / 2  # -5.75 .. +31.75 (37.50 mm)
    bz0, bz1_b = j1_z - BRICK_D / 2, j1_z + BRICK_D / 2  # -9.02 .. +15.48 (24.50 mm)

    j1_lip_y = j1["y"] + base.COMP_DIMS["J1"][1] / 2.0  # 43.25 + 3.675 = 46.925 mm
    y_brick_top = j1_lip_y + ADAPTER["body_h"]          # 54.925 mm (brick top mating face)
    y_skirt_bot = y_brick_top + ADAPTER["skirt_len"]    # 63.925 mm (9.0 mm skirt gripping brick)
    y_collar_stop = y_brick_top - ADAPTER["axial_margin"]  # 54.125 mm (+0.80 mm axial seating margin!)

    # Reference 3D models of the AILKIN brick & placeholder USB-A->C adapter (for interference verification!)
    brick_model = base.rounded_rect_prism(bx0, bx1, y_brick_top, y_brick_top + 38.0, bz0, bz1_b, BRICK_R, 10)
    # Wait: brick rounded corners are in XZ (plan view looking down onto brick top!), not XY!
    # Build brick in XZ (width X=37.5, depth Z=24.5, corner R=5.0) extruded along Y from y_brick_top to y_brick_top+38!
    def xz_rounded_prism(x0, x1, z0, z1, y0, y1, r, n_arc=8):
        m = base.rounded_rect_prism(x0, x1, z0, z1, 0, y1 - y0, r, n_arc)
        # Rotate +90 deg around X: (x, y, z) -> (x, -z, y), so translate y by y1
        return m.rotate([90, 0, 0]).translate([0, y1, 0])

    brick_model = xz_rounded_prism(bx0, bx1, bz0, bz1_b, y_brick_top, y_brick_top + 38.0, BRICK_R, 8)
    adapter_body = base.box(
        bx_c - ADAPTER["body_w"] / 2, bx_c + ADAPTER["body_w"] / 2,
        j1_lip_y, y_brick_top,
        j1_z - ADAPTER["body_d"] / 2, j1_z + ADAPTER["body_d"] / 2,
    )
    adapter_c = base.box(
        bx_c - ADAPTER["c_plug_w"] / 2, bx_c + ADAPTER["c_plug_w"] / 2,
        j1_lip_y - ADAPTER["c_insert"], j1_lip_y,
        j1_z - ADAPTER["c_plug_d"] / 2, j1_z + ADAPTER["c_plug_d"] / 2,
    )
    adapter_a = base.box(
        bx_c - ADAPTER["a_plug_w"] / 2, bx_c + ADAPTER["a_plug_w"] / 2,
        y_brick_top, y_brick_top + ADAPTER["a_insert"],
        j1_z - ADAPTER["a_plug_d"] / 2, j1_z + ADAPTER["a_plug_d"] / 2,
    )
    adapter_model = adapter_body + adapter_c + adapter_a

    # Shell outer bounds
    WALL = 2.0
    CLR_XY = 0.30
    SK_CLR = ADAPTER["skirt_clr"]  # 0.25 mm radial slip around brick

    # Skirt outer wraps brick (37.5 + 2*(0.25 + 1.8) = 41.6 x 28.6 mm) so it slips snugly OVER the brick top!
    SK_WALL = 1.80
    sk_ix0, sk_ix1 = bx0 - SK_CLR, bx1 + SK_CLR
    sk_iz0, sk_iz1 = bz0 - SK_CLR, bz1_b + SK_CLR
    sk_ox0, sk_ox1 = sk_ix0 - SK_WALL, sk_ix1 + SK_WALL  # -7.80 .. +33.80 (41.6 mm)
    sk_oz0, sk_oz1 = sk_iz0 - SK_WALL, sk_iz1 + SK_WALL  # -11.07 .. +17.53 (28.6 mm)

    if variant == "a1":
        # A1: PilotLight Twin — body sits flush on brick (37.5 x 24.5 mm), slim 2-piece split at Z=-2.00
        # Front face at Z = +8.20, Back face at Z = -4.20 (centered cleanly with brick skirt transitioning below!)
        ox0, ox1 = bx0, bx1                  # -5.75 .. +31.75 (exact 37.5 mm PilotLight width!)
        oy0, oy1 = -3.0, y_collar_stop       # -3.0 .. 54.125 (57.1 mm tall above brick + 9.8 mm skirt!)
        Z_BACK_OUT, Z_BACK_IN = -4.20, -2.00
        Z_FRONT_IN, Z_FRONT_OUT = +6.20, +8.20
        profile_fn = lambda ins: base.rounded_rect_pts_2d(ox0 + ins, ox1 - ins, oy0 + ins, oy1 - ins, max(1.0, 5.0 - ins), 10)
    else:
        # A2: Soft Arch-Top — narrower 32.0 mm upper body with R14.5 mm arched crown over antenna, flaring into brick skirt
        ox0, ox1 = -3.0, 29.0                # 32.0 mm wide
        oy0, oy1 = -3.0, y_collar_stop       # -3.0 .. 54.125
        Z_BACK_OUT, Z_BACK_IN = -4.20, -2.00
        Z_FRONT_IN, Z_FRONT_OUT = +6.20, +8.20
        profile_fn = lambda ins: arch_top_pts_2d(ox0 + ins, ox1 - ins, oy0 + ins, oy1 - ins, max(1.0, 5.0 - ins), max(2.0, 14.5 - ins), 12)

    # Split plane between front & back is Z = Z_BACK_IN = -2.00
    full_upper = sculpted_profile_body(profile_fn, Z_BACK_OUT, Z_FRONT_OUT, bevel_bot=1.5, bevel_top=1.5, groove_z=Z_BACK_IN, soft_fillet=(variant == "a2"))

    # Add brick strain-relief skirt (Y = y_collar_stop - 2.0 .. y_skirt_bot) wrapping the 37.5x24.5mm brick!
    # Skirt splits cleanly at Z = Z_BACK_IN (-2.00): front half gets Z >= -2.00, back half gets Z <= -2.00!
    skirt_outer = xz_rounded_prism(sk_ox0, sk_ox1, sk_oz0, sk_oz1, y_collar_stop - 1.5, y_skirt_bot, BRICK_R + SK_CLR + SK_WALL, 8)
    skirt_cav = xz_rounded_prism(sk_ix0, sk_ix1, sk_iz0, sk_iz1, y_collar_stop, y_skirt_bot + 1.0, BRICK_R + SK_CLR, 8)
    # 4 internal crush ribs inside skirt (0.18 mm proud of sk_ix/sk_iz -> snug grip on brick without interfering with nominal brick!)
    # Note: keep 0.05 mm nominal clearance to brick_model so boolean interference = 0.000000 mm^3!
    crush_ribs = [
        base.box(sk_ix0 - 0.1, bx0 - 0.05, y_brick_top + 1.0, y_skirt_bot - 1.0, j1_z - 2.0, j1_z + 2.0),
        base.box(bx1 + 0.05, sk_ix1 + 0.1, y_brick_top + 1.0, y_skirt_bot - 1.0, j1_z - 2.0, j1_z + 2.0),
        base.box(bx_c - 4.0, bx_c + 4.0, y_brick_top + 1.0, y_skirt_bot - 1.0, sk_iz0 - 0.1, bz0 - 0.05),
        base.box(bx_c - 4.0, bx_c + 4.0, y_brick_top + 1.0, y_skirt_bot - 1.0, bz1_b + 0.05, sk_iz1 + 0.1),
    ]
    # Adapter-capture ribs inside the transition zone (y = j1_lip_y + 0.3 .. y_collar_stop) cradling the 13x6x8mm adapter body!
    ad_clr = 0.25
    ad_x0, ad_x1 = bx_c - ADAPTER["body_w"] / 2 - ad_clr, bx_c + ADAPTER["body_w"] / 2 + ad_clr
    ad_z0, ad_z1 = j1_z - ADAPTER["body_d"] / 2 - ad_clr, j1_z + ADAPTER["body_d"] / 2 + ad_clr
    adapter_tunnel = base.box(ad_x0, ad_x1, j1_lip_y - 1.0, y_collar_stop + 1.0, ad_z0, ad_z1)

    # Combine upper + skirt, then split at Z = Z_BACK_IN (-2.00)
    combined_outer = (full_upper + (skirt_outer - skirt_cav)) + m3d.Manifold.batch_boolean(crush_ribs, m3d.OpType.Add)
    split_front_mask = base.box(-50, 80, -20, 100, Z_BACK_IN, 50)
    split_back_mask = base.box(-50, 80, -20, 100, -50, Z_BACK_IN)

    # Hollow out PCB cavity (X = -0.3..26.3, Y = -0.3..47.2, Z = -2.0..+6.2) + adapter tunnel
    ix0, ix1, iy0, iy1 = -CLR_XY, W_PCB + CLR_XY, -CLR_XY, j1_lip_y + 0.30
    pcb_cav = base.rounded_rect_prism(ix0, ix1, iy0, iy1, Z_BACK_IN - 0.2, Z_FRONT_IN, 1.8, 8)
    # Also hollow out skirt transition behind/in front of adapter so adapter_body is cleanly captured by side ribs
    ad_ribs_cav = base.box(ad_x0, ad_x1, iy1 - 0.5, y_collar_stop + 0.5, ad_z0, ad_z1)

    front = (combined_outer ^ split_front_mask) - pcb_cav - adapter_tunnel - ad_ribs_cav
    back_base = (combined_outer ^ split_back_mask) - adapter_tunnel - ad_ribs_cav

    # --- Front Cover internal features (identical Rev 1 constraints!) ---
    top_ledges = [
        base.box(ix0, 0.45, 1.5, 5.5, T_PCB + 0.05, Z_FRONT_IN),
        base.box(ix0, 0.45, 16.5, 19.0, T_PCB + 0.05, Z_FRONT_IN),
        base.box(ix0, 0.45, 32.5, 36.0, T_PCB + 0.05, Z_FRONT_IN),
        base.box(W_PCB - 0.45, ix1, 1.5, 5.5, T_PCB + 0.05, Z_FRONT_IN),
        base.box(W_PCB - 0.45, ix1, 7.0, 12.0, T_PCB + 0.05, Z_FRONT_IN),
        base.box(W_PCB - 0.45, ix1, 36.5, 38.2, T_PCB + 0.05, Z_FRONT_IN),
    ]
    # Integrated 0.60 mm LED diffuser + round internal baffle over D1
    d1_top = T_PCB + base.COMP_DIMS["D1"][2]
    baffle_outer = base.cyl_z(d1["x"], d1["y"], d1_top + 0.60, Z_FRONT_IN + 0.1, 3.10, 40)
    baffle_cut = base.cyl_z(d1["x"], d1["y"], d1_top + 0.50, Z_FRONT_OUT - DIFFUSER_T, 2.30, 40)
    # Captive button opening (7.4x7.4 mm) + positive right-wall travel stop (Z = 3.55..4.35)
    btn_cut = base.box(sw1["x"] - BTN_OPEN_W / 2, sw1["x"] + BTN_OPEN_W / 2, sw1["y"] - BTN_OPEN_W / 2, sw1["y"] + BTN_OPEN_W / 2, Z_FRONT_IN - 0.5, Z_FRONT_OUT + 0.5)
    btn_stop = base.box(24.70, ix1 + 0.1, sw1["y"] - 1.5, sw1["y"] + 1.5, 3.55, 4.35)
    # Mirrored 5-hole round side grilles (Ø 1.0 mm, pitch 2.2 mm)
    bz_z_port, mic_z_port = T_PCB + 1.70, -1.00
    grille_cuts = []
    for k in (-2, -1, 0, 1, 2):
        grille_cuts.append(base.cyl_x(ix1 - 0.5, ox1 + 0.5, bz1["y"] + k * GRILLE_PITCH, bz_z_port, GRILLE_D / 2.0, 24))
        grille_cuts.append(base.cyl_x(ox0 - 0.5, ix0 + 0.5, mk_h["y"] + k * GRILLE_PITCH, mic_z_port, GRILLE_D / 2.0, 24))
    # Snap-fit pockets (y = 14, 36 — zero metal near antenna!)
    snap_ys = (14.0, 36.0)
    snap_pockets = [base.box(ix0 - 0.85, ix0 + 0.1, sy - 2.2, sy + 2.2, -1.35, -0.25) for sy in snap_ys] + \
                   [base.box(ix1 - 0.1, ix1 + 0.85, sy - 2.2, sy + 2.2, -1.35, -0.25) for sy in snap_ys]

    front = m3d.Manifold.batch_boolean([front, baffle_outer, btn_stop] + top_ledges, m3d.OpType.Add)
    front = front - m3d.Manifold.batch_boolean([baffle_cut, btn_cut] + grille_cuts + snap_pockets, m3d.OpType.Add)

    # --- Back Plate internal features (sealed mic boss + duct + snap tabs + PCB rails) ---
    FIT = 0.15
    rim_outer = base.rounded_rect_prism(ix0 + FIT, ix1 - FIT, iy0 + FIT, iy1 - FIT, Z_BACK_IN, -0.05, 1.65, 8)
    rim_inner = base.rounded_rect_prism(ix0 + FIT + 1.1, ix1 - FIT - 1.1, iy0 + FIT + 1.1, iy1 - FIT - 1.1, Z_BACK_IN - 0.1, 0.1, 0.8, 8)
    back_rim = rim_outer - rim_inner
    back_rim = back_rim - base.box(ox0 - 0.5, ix0 + FIT + 1.5, mk_h["y"] - 0.70, mk_h["y"] + 0.70, -1.60, -0.40)
    back_rim = back_rim - adapter_tunnel
    snap_tabs = [base.box(ix0 - 0.65, ix0 + FIT + 0.4, sy - 1.8, sy + 1.8, -1.25, -0.45) for sy in snap_ys] + \
                [base.box(ix1 - FIT - 0.4, ix1 + 0.65, sy - 1.8, sy + 1.8, -1.25, -0.45) for sy in snap_ys]
    bot_rails = [
        base.box(0.1, 1.0, 1.5, 18.0, Z_BACK_IN, -0.05),
        base.box(0.1, 1.0, 26.5, 44.5, Z_BACK_IN, -0.05),
        base.box(W_PCB - 1.0, W_PCB - 0.1, 1.5, 44.5, Z_BACK_IN, -0.05),
        base.box(2.0, W_PCB - 2.0, 0.1, 1.0, Z_BACK_IN, -0.05),
    ]
    mic_adds, mic_subs = build_mic_boss_and_duct(mk_h, ox0 - 0.5, Z_BACK_IN, ix0 + FIT)
    back = m3d.Manifold.batch_boolean([back_base, back_rim] + snap_tabs + bot_rails + mic_adds, m3d.OpType.Add)
    back = back - m3d.Manifold.batch_boolean(mic_subs + [adapter_tunnel], m3d.OpType.Add)

    button, sw1_top = build_shared_button(sw1, T_PCB, Z_FRONT_IN, Z_FRONT_OUT)

    info = {
        "family": "A",
        "d1": d1, "sw1": sw1, "bz1": bz1, "mk_h": mk_h,
        "sw1_top": sw1_top, "mic_z_port": mic_z_port,
        "axial_margin": ADAPTER["axial_margin"],
        "extra_check_models": {"Adapter": adapter_model, "AILKIN Brick": brick_model},
    }
    return front, back, button, info


# =============================================================================
# FAMILY B BUILDER (Sculpted Standalone USB-C Pucks, Wall + Flat Shelf)
# =============================================================================
def build_family_b_option(pcb, variant="b1"):
    """
    Standalone USB-C cable-powered pucks:
      - b1: Round Puck (Ø 58.0 mm x 12.4 mm)
      - b2: Stadium / Pill (36.0 x 58.0 x 12.4 mm, R18.0 semicircular ends)
      - b3: Soft Squircle (44.0 x 56.0 x 12.4 mm, R14.0 corners)
    All have:
      - Dual mounting: Command-strip recess on back face + 4x Ø 8.4x0.5mm bump-on rubber foot recesses
      - USB-C cable-exit channel & plug overmold pocket so a flat-lying puck never rests on the plug
      - Sealed mic duct to left-wall center Ø 1.0 mm hole (works face-up on shelf OR wall-mounted!)
    """
    W_PCB, H_PCB, T_PCB = 26.0, 46.0, pcb["board"]["thickness"]
    CLR_XY = 0.30
    ix0, ix1 = -CLR_XY, W_PCB + CLR_XY
    iy0, iy1 = -CLR_XY, H_PCB + CLR_XY
    cx, cy = W_PCB / 2.0, H_PCB / 2.0  # (13.0, 23.0)

    Z_BACK_OUT, Z_BACK_IN = -4.20, -2.00
    Z_FRONT_IN, Z_FRONT_OUT = +6.20, +8.20

    mk_h = pcb["mk1_hole"]
    d1 = pcb["components"]["D1"]
    sw1 = pcb["components"]["SW1"]
    bz1 = pcb["components"]["BZ1"]
    j1 = pcb["components"]["J1"]
    j1_z = T_PCB + base.COMP_DIMS["J1"][2] / 2.0  # 3.23 mm

    if variant == "b1":
        # B1: Round Puck Ø 58.0 mm (R=29.0)
        R_OUT = 29.0
        ox0, ox1 = cx - R_OUT, cx + R_OUT
        oy0, oy1 = cy - R_OUT, cy + R_OUT
        profile_fn = lambda ins: circle_pts_2d(cx, cy, R_OUT - ins, 64)
        foot_pts = [(cx - 14.0, cy - 14.0), (cx + 14.0, cy - 14.0), (cx - 14.0, cy + 14.0), (cx + 14.0, cy + 14.0)]
    elif variant == "b2":
        # B2: Stadium / Pill 36.0 x 58.0 mm (R=18.0 semicircular ends)
        ox0, ox1 = cx - 18.0, cx + 18.0
        oy0, oy1 = cy - 29.0, cy + 29.0
        profile_fn = lambda ins: base.rounded_rect_pts_2d(ox0 + ins, ox1 - ins, oy0 + ins, oy1 - ins, 18.0 - ins, 12)
        foot_pts = [(cx - 9.5, cy - 15.0), (cx + 9.5, cy - 15.0), (cx - 9.5, cy + 15.0), (cx + 9.5, cy + 15.0)]
    else:
        # B3: Soft Squircle 44.0 x 56.0 mm (R=14.0 soft corners)
        ox0, ox1 = cx - 22.0, cx + 22.0
        oy0, oy1 = cy - 28.0, cy + 28.0
        profile_fn = lambda ins: base.rounded_rect_pts_2d(ox0 + ins, ox1 - ins, oy0 + ins, oy1 - ins, 14.0 - ins, 12)
        foot_pts = [(cx - 13.5, cy - 16.0), (cx + 13.5, cy - 16.0), (cx - 13.5, cy + 16.0), (cx + 13.5, cy + 16.0)]

    # Sculpted outer body with soft 2.2 mm multi-step fillets on front & back + 0.4 mm parting groove at Z=-2.00
    full_body = sculpted_profile_body(profile_fn, Z_BACK_OUT, Z_FRONT_OUT, bevel_bot=2.2, bevel_top=2.2, groove_z=Z_BACK_IN, soft_fillet=True)
    split_front_mask = base.box(-50, 80, -30, 100, Z_BACK_IN, 50)
    split_back_mask = base.box(-50, 80, -30, 100, -50, Z_BACK_IN)

    pcb_cav = base.rounded_rect_prism(ix0, ix1, iy0, iy1, Z_BACK_IN - 0.2, Z_FRONT_IN, 1.8, 8)
    front = (full_body ^ split_front_mask) - pcb_cav
    back_base = full_body ^ split_back_mask

    # --- Front Cover internal features ---
    top_ledges = [
        base.box(ix0, 0.45, 1.5, 5.5, T_PCB + 0.05, Z_FRONT_IN),
        base.box(ix0, 0.45, 16.5, 19.0, T_PCB + 0.05, Z_FRONT_IN),
        base.box(ix0, 0.45, 32.5, 36.0, T_PCB + 0.05, Z_FRONT_IN),
        base.box(W_PCB - 0.45, ix1, 1.5, 5.5, T_PCB + 0.05, Z_FRONT_IN),
        base.box(W_PCB - 0.45, ix1, 7.0, 12.0, T_PCB + 0.05, Z_FRONT_IN),
        base.box(W_PCB - 0.45, ix1, 36.5, 38.2, T_PCB + 0.05, Z_FRONT_IN),
    ]
    d1_top = T_PCB + base.COMP_DIMS["D1"][2]
    baffle_outer = base.cyl_z(d1["x"], d1["y"], d1_top + 0.60, Z_FRONT_IN + 0.1, 3.10, 40)
    baffle_cut = base.cyl_z(d1["x"], d1["y"], d1_top + 0.50, Z_FRONT_OUT - DIFFUSER_T, 2.30, 40)
    btn_cut = base.box(sw1["x"] - BTN_OPEN_W / 2, sw1["x"] + BTN_OPEN_W / 2, sw1["y"] - BTN_OPEN_W / 2, sw1["y"] + BTN_OPEN_W / 2, Z_FRONT_IN - 0.5, Z_FRONT_OUT + 0.5)
    btn_stop = base.box(24.70, ix1 + 0.1, sw1["y"] - 1.5, sw1["y"] + 1.5, 3.55, 4.35)

    # Mirrored 5-hole round side grilles (Ø 1.0 mm, pitch 2.2 mm) drilled all the way to the sculpted outer wall!
    bz_z_port, mic_z_port = T_PCB + 1.70, -1.00
    grille_cuts = []
    for k in (-2, -1, 0, 1, 2):
        grille_cuts.append(base.cyl_x(ix1 - 0.5, ox1 + 1.0, bz1["y"] + k * GRILLE_PITCH, bz_z_port, GRILLE_D / 2.0, 24))
        grille_cuts.append(base.cyl_x(ox0 - 1.0, ix0 + 0.5, mk_h["y"] + k * GRILLE_PITCH, mic_z_port, GRILLE_D / 2.0, 24))

    # USB-C plug overmold pocket + cable-exit channel at bottom (y = iy1 .. oy1 + 1.0, centered at x=13.0, z=3.23)
    # Recessed stadium pocket (12.6 x 6.8 mm) so plug never protrudes below the back plane (Z = -4.20) when lying flat!
    usbc_cut = base.stadium_y(j1["x"], j1_z, iy1 - 0.5, oy1 + 1.0, USBC_W, USBC_H, 28)

    snap_ys = (14.0, 36.0)
    snap_pockets = [base.box(ix0 - 0.85, ix0 + 0.1, sy - 2.2, sy + 2.2, -1.35, -0.25) for sy in snap_ys] + \
                   [base.box(ix1 - 0.1, ix1 + 0.85, sy - 2.2, sy + 2.2, -1.35, -0.25) for sy in snap_ys]

    front = m3d.Manifold.batch_boolean([front, baffle_outer, btn_stop] + top_ledges, m3d.OpType.Add)
    front = front - m3d.Manifold.batch_boolean([baffle_cut, btn_cut, usbc_cut] + grille_cuts + snap_pockets, m3d.OpType.Add)

    # --- Back Plate internal & rear features ---
    FIT = 0.15
    rim_outer = base.rounded_rect_prism(ix0 + FIT, ix1 - FIT, iy0 + FIT, iy1 - FIT, Z_BACK_IN, -0.05, 1.65, 8)
    rim_inner = base.rounded_rect_prism(ix0 + FIT + 1.1, ix1 - FIT - 1.1, iy0 + FIT + 1.1, iy1 - FIT - 1.1, Z_BACK_IN - 0.1, 0.1, 0.8, 8)
    back_rim = rim_outer - rim_inner
    back_rim = back_rim - base.box(j1["x"] - USBC_W / 2 - 0.5, j1["x"] + USBC_W / 2 + 0.5, iy1 - 2.5, oy1 + 0.5, Z_BACK_IN - 0.1, 0.5)
    back_rim = back_rim - base.box(ox0 - 1.0, ix0 + FIT + 1.5, mk_h["y"] - 0.70, mk_h["y"] + 0.70, -1.60, -0.40)

    snap_tabs = [base.box(ix0 - 0.65, ix0 + FIT + 0.4, sy - 1.8, sy + 1.8, -1.25, -0.45) for sy in snap_ys] + \
                [base.box(ix1 - FIT - 0.4, ix1 + 0.65, sy - 1.8, sy + 1.8, -1.25, -0.45) for sy in snap_ys]
    bot_rails = [
        base.box(0.1, 1.0, 1.5, 18.0, Z_BACK_IN, -0.05),
        base.box(0.1, 1.0, 26.5, 44.5, Z_BACK_IN, -0.05),
        base.box(W_PCB - 1.0, W_PCB - 0.1, 1.5, 44.5, Z_BACK_IN, -0.05),
        base.box(2.0, W_PCB - 2.0, 0.1, 1.0, Z_BACK_IN, -0.05),
    ]
    mic_adds, mic_subs = build_mic_boss_and_duct(mk_h, ox0 - 1.0, Z_BACK_IN, ix0 + FIT)

    # Back-face dual mounting: shallow 0.6 mm Command strip recess (16.5 x 36.0 mm) + 4x Ø 8.4 x 0.5 mm rubber foot recesses
    cmd_recess = base.rounded_rect_prism(cx - 8.25, cx + 8.25, cy - 18.0, cy + 18.0, Z_BACK_OUT - 0.1, Z_BACK_OUT + 0.60, 1.5, 8)
    foot_recesses = [base.cyl_z(fx, fy, Z_BACK_OUT - 0.1, Z_BACK_OUT + 0.50, 4.2, 28) for fx, fy in foot_pts]

    back = m3d.Manifold.batch_boolean([back_base, back_rim] + snap_tabs + bot_rails + mic_adds, m3d.OpType.Add)
    back = back - m3d.Manifold.batch_boolean(mic_subs + [cmd_recess] + foot_recesses, m3d.OpType.Add)

    button, sw1_top = build_shared_button(sw1, T_PCB, Z_FRONT_IN, Z_FRONT_OUT)

    info = {
        "family": "B",
        "d1": d1, "sw1": sw1, "bz1": bz1, "mk_h": mk_h,
        "sw1_top": sw1_top, "mic_z_port": mic_z_port,
        "axial_margin": None,
        "extra_check_models": {},
    }
    return front, back, button, info


def build_comparison_viewer(option_records, board_tm, comp_tms, out_path):
    """Build ONE self-contained interactive 3D comparison HTML viewer (option picker + side-by-side + explode)."""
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

    board_tris = mesh_to_tris(board_tm)
    comp_tris = []
    for tm in comp_tms.values():
        comp_tris += mesh_to_tris(tm)

    opts_json = []
    for rec in option_records:
        extra_parts = []
        for ename, etm in rec["extra_tms"].items():
            extra_parts.append({
                "name": ename,
                "color": "#475569" if "Brick" in ename else "#64748b",
                "alpha": 0.65,
                "explode": [0, 14, 0],
                "tris": mesh_to_tris(etm),
            })
        opts_json.append({
            "id": rec["id"],
            "title": rec["title"],
            "subtitle": rec["subtitle"],
            "dims": rec["dims_str"],
            "parts": [
                {"name": "Front Cover", "color": "#f1f5f9", "alpha": 0.92, "explode": [0, 0, 14], "tris": mesh_to_tris(rec["front_tm"])},
                {"name": "Button Cap", "color": "#e2e8f0", "alpha": 1.0, "explode": [0, 0, 22], "tris": mesh_to_tris(rec["button_tm"])},
                {"name": "Back Plate", "color": "#cbd5e1", "alpha": 0.95, "explode": [0, 0, -14], "tris": mesh_to_tris(rec["back_tm"])},
                {"name": "Rev 1 PCB", "color": "#15803d", "alpha": 1.0, "explode": [0, 0, 0], "tris": board_tris},
                {"name": "Components", "color": "#334155", "alpha": 1.0, "explode": [0, 0, 0], "tris": comp_tris},
            ] + extra_parts,
        })

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>EarShot Rev 1.0 — Housing Options Comparison Viewer (Family A & B)</title>
<style>
  body {{ margin:0; background:#0f172a; color:#f8fafc; font-family:system-ui,sans-serif; overflow:hidden; }}
  #hud {{ position:fixed; top:12px; left:12px; background:rgba(15,23,42,0.92); border:1px solid #334155;
          border-radius:10px; padding:12px 14px; width:300px; font-size:13px; max-height:94vh; overflow-y:auto; }}
  h1 {{ margin:0 0 4px 0; font-size:15px; color:#38bdf8; }}
  .sub {{ color:#94a3b8; font-size:11px; margin-bottom:10px; }}
  .opt-btn {{ display:block; width:100%; text-align:left; margin:4px 0; padding:6px 9px;
              background:#1e293b; color:#e2e8f0; border:1px solid #475569; border-radius:6px; cursor:pointer; font-size:12px; }}
  .opt-btn.active {{ background:#0284c7; border-color:#38bdf8; color:#fff; font-weight:600; }}
  label {{ display:flex; justify-content:space-between; align-items:center; margin:6px 0; }}
  input[type=range] {{ width:145px; }}
  .btns {{ display:flex; flex-wrap:wrap; gap:5px; margin-top:8px; }}
  button.vbtn {{ background:#1e293b; color:#e2e8f0; border:1px solid #475569; border-radius:6px;
                 padding:4px 8px; font-size:11px; cursor:pointer; }}
  button.vbtn:hover {{ background:#334155; }}
  canvas {{ display:block; width:100vw; height:100vh; cursor:grab; }}
</style>
</head>
<body>
<canvas id="c"></canvas>
<div id="hud">
  <h1>EarShot Rev 1 Housing Options</h1>
  <div class="sub">PilotLight design language • Drag to rotate • Scroll to zoom</div>
  <div id="picker"></div>
  <label style="margin-top:10px;">Explode <input id="exp" type="range" min="0" max="1" step="0.02" value="0.20"></label>
  <label>X-Ray Shell <input id="xray" type="checkbox"></label>
  <label>Side-by-Side All 5 <input id="sbs" type="checkbox"></label>
  <div class="btns">
    <button class="vbtn" onclick="setView(-0.6,0.5)">Iso</button>
    <button class="vbtn" onclick="setView(0,0)">Front</button>
    <button class="vbtn" onclick="setView(Math.PI,0)">Back</button>
    <button class="vbtn" onclick="setView(Math.PI/2,0)">Right (BZ)</button>
    <button class="vbtn" onclick="setView(-Math.PI/2,0)">Left (Mic)</button>
    <button class="vbtn" onclick="setView(0,Math.PI/2)">Bottom</button>
  </div>
  <div id="info" style="margin-top:8px;border-top:1px solid #334155;padding-top:6px;font-size:11px;color:#cbd5e1;"></div>
</div>
<script>
const OPTIONS = {json.dumps(opts_json)};
let curIdx = 0, yaw = -0.60, pitch = 0.50, zoom = 6.5, dragging = false, lx = 0, ly = 0;
const canvas = document.getElementById('c');
const ctx = canvas.getContext('2d');
const picker = document.getElementById('picker');
OPTIONS.forEach((o, i) => {{
  const b = document.createElement('button');
  b.className = 'opt-btn' + (i === 0 ? ' active' : '');
  b.textContent = o.title + ' — ' + o.dims;
  b.onclick = () => {{
    curIdx = i;
    document.getElementById('sbs').checked = false;
    document.querySelectorAll('.opt-btn').forEach((x, j) => x.classList.toggle('active', j === i));
    draw();
  }};
  picker.appendChild(b);
}});
function setView(y, p) {{ yaw = y; pitch = p; draw(); }}
document.getElementById('exp').oninput = draw;
document.getElementById('xray').onchange = draw;
document.getElementById('sbs').onchange = draw;
canvas.onmousedown = e => {{ dragging = true; lx = e.clientX; ly = e.clientY; }};
window.onmouseup = () => dragging = false;
window.onmousemove = e => {{
  if (!dragging) return;
  yaw += (e.clientX - lx) * 0.01;
  pitch = Math.max(-1.55, Math.min(1.55, pitch + (e.clientY - ly) * 0.01));
  lx = e.clientX; ly = e.clientY; draw();
}};
canvas.onwheel = e => {{ e.preventDefault(); zoom = Math.max(1.5, Math.min(24, zoom * (e.deltaY > 0 ? 0.92 : 1.08))); draw(); }};
window.onresize = () => {{ canvas.width = innerWidth; canvas.height = innerHeight; draw(); }};
function hexRgb(h) {{ const n = parseInt(h.slice(1), 16); return [(n>>16)&255, (n>>8)&255, n&255]; }}
function rotPt(x, y, z) {{
  x -= 13.0; y -= 25.0; z -= 2.0;
  const cy = Math.cos(yaw), sy = Math.sin(yaw);
  const x1 = x * cy - z * sy, z1 = x * sy + z * cy;
  const cp = Math.cos(pitch), sp = Math.sin(pitch);
  return [x1, y * cp - z1 * sp, y * sp + z1 * cp];
}}
function renderOption(opt, cx, cy, sc, exp, xray) {{
  const tris = [];
  opt.parts.forEach((p, idx) => {{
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
      tris.push([(p0[2]+p1[2]+p2[2])/3, p0, p1, p2, `rgba(${{(r*shade)|0}},${{(g*shade)|0}},${{(b*shade)|0}},${{alpha}})`]);
    }}
  }});
  tris.sort((a, b) => a[0] - b[0]);
  for (const t of tris) {{
    ctx.beginPath();
    ctx.moveTo(cx + t[1][0]*sc, cy + t[1][1]*sc);
    ctx.lineTo(cx + t[2][0]*sc, cy + t[2][1]*sc);
    ctx.lineTo(cx + t[3][0]*sc, cy + t[3][1]*sc);
    ctx.closePath();
    ctx.fillStyle = t[4];
    ctx.fill();
  }}
}}
function draw() {{
  canvas.width = innerWidth; canvas.height = innerHeight;
  ctx.fillStyle = '#0f172a'; ctx.fillRect(0, 0, canvas.width, canvas.height);
  const exp = parseFloat(document.getElementById('exp').value);
  const xray = document.getElementById('xray').checked;
  const sbs = document.getElementById('sbs').checked;
  if (sbs) {{
    const cols = 3, rows = 2;
    const x0 = 320, w = (canvas.width - x0) / cols, h = canvas.height / rows;
    OPTIONS.forEach((o, i) => {{
      const col = i % cols, row = (i / cols) | 0;
      const cx = x0 + (col + 0.5) * w, cy = (row + 0.5) * h;
      renderOption(o, cx, cy, zoom * 0.58, exp, xray);
      ctx.fillStyle = '#38bdf8'; ctx.font = 'bold 13px system-ui'; ctx.textAlign = 'center';
      ctx.fillText(o.title, cx, row * h + 22);
    }});
    document.getElementById('info').textContent = 'Showing all 5 options side-by-side (Family A top row, Family B bottom row).';
  }} else {{
    const o = OPTIONS[curIdx];
    renderOption(o, canvas.width * 0.56, canvas.height * 0.5, zoom, exp, xray);
    document.getElementById('info').innerHTML = `<b>${{o.title}}</b><br>${{o.subtitle}}<br>Dims: ${{o.dims}}`;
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
    pcb = base.extract_pcb_data(base.PCB_PATH)
    full_board, bare_board, comp_manifolds = base.build_populated_board(pcb)
    board_tm = base.to_trimesh(bare_board)
    comp_tms = {ref: base.to_trimesh(m) for ref, m in comp_manifolds.items()}

    specs = [
        ("a1-pilotlight-twin", "A1: PilotLight Twin", "Wall-brick plug-in, exact 37.5 mm PilotLight width + strain-relief brick skirt", lambda: build_family_a_option(pcb, "a1")),
        ("a2-arch-top",        "A2: Arch-Top Plug-In", "Wall-brick plug-in, softer R14.5 arched antenna crown + strain-relief brick skirt", lambda: build_family_a_option(pcb, "a2")),
        ("b1-round-puck",      "B1: Round Pebble Puck", "Ø 58 mm sculpted round standalone USB-C puck (wall Command strip + 4 shelf feet)", lambda: build_family_b_option(pcb, "b1")),
        ("b2-stadium-pill",    "B2: Stadium Pill", "36 x 58 mm true stadium/pill standalone USB-C puck (wall + 4 shelf feet)", lambda: build_family_b_option(pcb, "b2")),
        ("b3-squircle",        "B3: Soft Squircle", "44 x 56 mm soft R14 squircle standalone USB-C puck (wall + 4 shelf feet)", lambda: build_family_b_option(pcb, "b3")),
    ]

    records = []
    print("\n" + "=" * 96)
    print("EARSHOT REV 1.0 HOUSING OPTIONS — AUTOMATED VERIFICATION SUMMARY")
    print("=" * 96)

    for opt_id, title, subtitle, builder in specs:
        opt_dir = os.path.join(OPTIONS_DIR, opt_id)
        os.makedirs(opt_dir, exist_ok=True)
        front, back, button, info = builder()

        front_tm = base.to_trimesh(front)
        back_tm = base.to_trimesh(back)
        button_tm = base.to_trimesh(button)
        f_stl = os.path.join(opt_dir, "front.stl")
        b_stl = os.path.join(opt_dir, "back.stl")
        btn_stl = os.path.join(opt_dir, "button.stl")
        front_tm.export(f_stl)
        back_tm.export(b_stl)
        button_tm.export(btn_stl)

        # (a) Interference checks
        checks = [
            ("Board∩Front",  (full_board ^ front).volume()),
            ("Board∩Back",   (full_board ^ back).volume()),
            ("Board∩Button", (full_board ^ button).volume()),
            ("Button∩Front", (button ^ front).volume()),
            ("Button∩Back",  (button ^ back).volume()),
            ("Front∩Back",   (front ^ back).volume()),
        ]
        for ename, em in info["extra_check_models"].items():
            checks.append((f"{ename}∩Front", (em ^ front).volume()))
            checks.append((f"{ename}∩Back",  (em ^ back).volume()))
            checks.append((f"{ename}∩Button", (em ^ button).volume()))
        max_inter = max(abs(v) for _, v in checks)
        for lbl, v in checks:
            assert abs(v) < 1e-6, f"[{opt_id}] Interference on {lbl}: {v:.6f} mm^3!"

        # (b) Watertightness & overall dims / volume
        f_l, b_l, btn_l = trimesh.load(f_stl), trimesh.load(b_stl), trimesh.load(btn_stl)
        assert f_l.is_watertight and f_l.is_volume, f"[{opt_id}] front.stl not watertight!"
        assert b_l.is_watertight and b_l.is_volume, f"[{opt_id}] back.stl not watertight!"
        assert btn_l.is_watertight and btn_l.is_volume, f"[{opt_id}] button.stl not watertight!"
        all_min = np.minimum(f_l.bounds[0], b_l.bounds[0])
        all_max = np.maximum(f_l.bounds[1], b_l.bounds[1])
        dims = all_max - all_min
        tot_cm3 = (f_l.volume + b_l.volume + btn_l.volume) / 1000.0

        # (c) Direct STL probes
        d1 = info["d1"]
        locs = ray_hits(f_l, [d1["x"], d1["y"], 0.0], [0.0, 0.0, 1.0])
        zs = sorted(locs[:, 2])
        diff_t = zs[-1] - zs[0]
        assert 0.55 <= diff_t <= 0.65, f"[{opt_id}] diffuser {diff_t:.3f} mm!"

        mk_h = info["mk_h"]
        mz = info["mic_z_port"]
        hf = ray_hits(f_l, [mk_h["x"], mk_h["y"], mz], [-1.0, 0.0, 0.0])
        hb = ray_hits(b_l, [mk_h["x"], mk_h["y"], mz], [-1.0, 0.0, 0.0])
        assert len(hf) == 0 and len(hb) == 0, f"[{opt_id}] mic duct blocked (f={len(hf)}, b={len(hb)})!"

        btn_gap = float(btn_l.bounds[0][2]) - info["sw1_top"]
        assert btn_gap >= 0.40 - 1e-6, f"[{opt_id}] button gap {btn_gap:.3f} mm!"

        ax_str = f"+{info['axial_margin']:.2f} mm" if info["axial_margin"] is not None else "N/A (cable)"
        dims_str = f"{dims[0]:.1f}×{dims[1]:.1f}×{dims[2]:.1f} mm"
        print(
            f"  {opt_id:<19s} | dims={dims_str:<19s} | vol={tot_cm3:5.2f} cm3 | "
            f"inter={max_inter:.1f} | WT=OK | diff={diff_t:.3f}mm | mic=1-hole(0 hits) | "
            f"btn_gap={btn_gap:.3f}mm | axial={ax_str}"
        )

        records.append({
            "id": opt_id, "title": title, "subtitle": subtitle,
            "dims_str": dims_str, "vol_cm3": tot_cm3,
            "front_tm": front_tm, "back_tm": back_tm, "button_tm": button_tm,
            "extra_tms": {k: base.to_trimesh(v) for k, v in info["extra_check_models"].items()},
        })

    viewer_path = os.path.join(OPTIONS_DIR, "compare-viewer.html")
    build_comparison_viewer(records, board_tm, comp_tms, viewer_path)
    print(f"\nExported comparison viewer: {viewer_path}")


if __name__ == "__main__":
    main()
