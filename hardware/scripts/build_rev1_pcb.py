#!/usr/bin/env python3
"""
KiCad 9 Rev 1 PCB Generator for EarShot (26.0 x 46.0 mm, 2-layer, JLCPCB SMT).
- Parses netlist from hardware/rev1/earshot-rev1.net
- Places bare ESP32-C6-MINI-1-N4 (top antenna keepout), ICS-43434 (0.5mm NPTH acoustic hole),
  SKC6812RGBW-WS (PilotLight OPSCO p.7 land pattern), TS-1187A button, MLT-8530 (EasyEDA C94599
  verified 8.5x8.5mm footprint) passive electromagnetic buzzer + AO3400A/1N5819WS driver,
  AP2112K-3.3 LDO (+ F.Cu GND thermal pour), USBLC6-2SC6 ESD, and bottom-edge USB-C (TYPE-C-31-M-12).
- Uses JLCPCB 2-layer standard 0.60mm pad / 0.30mm drill vias (0.15mm annular ring).
- Routes all nets on F.Cu / B.Cu via 2-layer A* grid router + B.Cu GND plane.
- Exports SVG/PDF and runs KiCad DRC with --schematic-parity.
"""

import os
import re
import math
import uuid
import heapq
import shutil
import subprocess

REV1_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "rev1"))
LOCAL_PRETTY = os.path.join(REV1_DIR, "Local.pretty")
os.makedirs(LOCAL_PRETTY, exist_ok=True)
PRJ = "earshot-rev1"

PILOTLIGHT_LED_FP = "/home/dholigan/git/smart-nightlight/hardware/layout/Local.pretty/LED_SKC6812RGBW_5050_BottomPad.kicad_mod"
shutil.copy2(PILOTLIGHT_LED_FP, os.path.join(LOCAL_PRETTY, "LED_SKC6812RGBW_5050_BottomPad.kicad_mod"))

# Jiangsu Huaneng MLT-8530 datasheet p.4 "Soldering pattern" (KiCad Y-down):
# 4x 2.3x2.3 mm pads, 4.8 mm gap (7.1 mm center-to-center):
#   PAD 1 (+): (-3.55, -3.55), PAD 2 (-): (-3.55, +3.55),
#   PAD 3 (dummy): (+3.55, +3.55), PAD 4 (dummy): (+3.55, -3.55); sound port faces right (+X).
MLT_8530_FP = """(footprint "Buzzer_MLT-8530_8.5x8.5mm"
\t(version 20241229)
\t(generator "earshot-rev1-pcb")
\t(generator_version "9.0")
\t(layer "F.Cu")
\t(descr "Jiangsu Huaneng MLT-8530 SMD magnetic buzzer 8.5x8.5mm, datasheet p.4 (7.1mm pitch, 2.3mm pads, port right)")
\t(tags "MLT-8530 C94599 buzzer")
\t(property "Reference" "REF**" (at 0 -5.6 0) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))
\t(property "Value" "MLT-8530" (at 0 5.6 0) (layer "F.Fab") (effects (font (size 1 1) (thickness 0.15))))
\t(attr smd)
\t(fp_line (start -4.25 -2.0) (end -4.25 2.0) (stroke (width 0.12) (type solid)) (layer "F.SilkS"))
\t(fp_line (start 4.25 -2.0) (end 4.25 2.0) (stroke (width 0.12) (type solid)) (layer "F.SilkS"))
\t(fp_line (start -2.0 -4.25) (end 2.0 -4.25) (stroke (width 0.12) (type solid)) (layer "F.SilkS"))
\t(fp_line (start -2.0 4.25) (end 2.0 4.25) (stroke (width 0.12) (type solid)) (layer "F.SilkS"))
\t(fp_text user "+" (at -5.1 -3.55 0) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))
\t(fp_line (start 2.6 0.0) (end 4.0 0.0) (stroke (width 0.15) (type solid)) (layer "F.SilkS"))
\t(fp_line (start 3.4 -0.6) (end 4.0 0.0) (stroke (width 0.15) (type solid)) (layer "F.SilkS"))
\t(fp_line (start 3.4 0.6) (end 4.0 0.0) (stroke (width 0.15) (type solid)) (layer "F.SilkS"))
\t(fp_rect (start -4.25 -4.25) (end 4.25 4.25) (stroke (width 0.1) (type solid)) (fill none) (layer "F.Fab"))
\t(fp_circle (center 0 0) (end 1.0 0) (stroke (width 0.1) (type solid)) (fill none) (layer "F.Fab"))
\t(fp_rect (start -5.0 -5.0) (end 5.0 5.0) (stroke (width 0.05) (type solid)) (fill none) (layer "F.CrtYd"))
\t(pad "1" smd rect (at -3.55 -3.55) (size 2.3 2.3) (layers "F.Cu" "F.Mask" "F.Paste"))
\t(pad "2" smd rect (at -3.55 3.55) (size 2.3 2.3) (layers "F.Cu" "F.Mask" "F.Paste"))
\t(pad "3" smd rect (at 3.55 3.55) (size 2.3 2.3) (layers "F.Cu" "F.Mask" "F.Paste"))
\t(pad "4" smd rect (at 3.55 -3.55) (size 2.3 2.3) (layers "F.Cu" "F.Mask" "F.Paste"))
)
"""
with open(os.path.join(LOCAL_PRETTY, "Buzzer_MLT-8530_8.5x8.5mm.kicad_mod"), "w", encoding="utf-8") as _f:
    _f.write(MLT_8530_FP)

BOARD_W = 26.0
BOARD_H = 46.0


def uid():
    return str(uuid.uuid4())


def parse_netlist(net_path):
    with open(net_path, "r", encoding="utf-8") as f:
        text = f.read()

    comps = {}
    for m in re.finditer(r'\(comp \(ref "([^"]+)"\)\s*\(value "([^"]+)"\)', text):
        comps[m.group(1)] = m.group(2)

    nets = []
    pad_net = {}
    for m in re.finditer(
        r'\(net \(code "(\d+)"\) \(name "([^"]+)"\) \(class "[^"]+"\)(.*?)(?=\n    \(net |\Z)',
        text,
        re.S,
    ):
        code = int(m.group(1))
        name = m.group(2)
        if name.startswith("unconnected-"):
            continue
        nodes = re.findall(r'\(node \(ref "([^"]+)"\) \(pin "([^"]+)"\)', m.group(3))
        nets.append((code, name, nodes))
        for ref, pin in nodes:
            pad_net[(ref, pin)] = (code, name)

    return comps, nets, pad_net


def load_fp_text(lib, name):
    if lib == "Local":
        p = os.path.join(LOCAL_PRETTY, f"{name}.kicad_mod")
    else:
        p = f"/usr/share/kicad/footprints/{lib}.pretty/{name}.kicad_mod"
    with open(p, "r", encoding="utf-8") as f:
        return f.read()


def extract_pads(fp_text, cx, cy, rot_deg):
    rad = math.radians(-rot_deg)
    ca, sa = math.cos(rad), math.sin(rad)
    pads = []
    for m in re.finditer(
        r'\(pad\s+"([^"]*)"\s+(\S+)\s+\S+\s+\(at\s+([-\d.]+)\s+([-\d.]+)(?:\s+[-\d.]+)?\)\s+\(size\s+([-\d.]+)\s+([-\d.]+)\)',
        fp_text,
    ):
        pnum, ptype = m.group(1), m.group(2)
        lx, ly = float(m.group(3)), float(m.group(4))
        sx, sy = float(m.group(5)), float(m.group(6))
        wx = cx + lx * ca - ly * sa
        wy = cy + lx * sa + ly * ca
        if rot_deg in (90, 270, -90):
            sx, sy = sy, sx
        is_th = ptype in ("thru_hole", "np_thru_hole")
        pads.append((pnum, wx, wy, sx, sy, is_th))
    return pads


def instantiate_fp(lib, name, ref, val, x, y, rot, pad_net, side="F.Cu"):
    txt = load_fp_text(lib, name)
    txt = re.sub(r'^\(footprint\s+"[^"]+"', f'(footprint "{lib}:{name}"', txt, count=1)
    txt = re.sub(r'\n\t\(version [^)]+\)', '', txt)
    txt = re.sub(r'\n\t\(generator [^)]+\)', '', txt)
    txt = re.sub(r'\n\t\(generator_version [^)]+\)', '', txt)
    txt = txt.replace('(layer "F.Cu")', f'(layer "{side}")\n\t(uuid "{uid()}")\n\t(at {x:.3f} {y:.3f} {rot})', 1)
    txt = re.sub(r'\(property "Reference" "[^"]*"', f'(property "Reference" "{ref}"', txt, count=1)
    txt = re.sub(r'\(property "Value" "[^"]*"', f'(property "Value" "{val}"', txt, count=1)

    out = []
    pos = 0
    for m in re.finditer(r'\(pad\s+"([^"]*)"', txt):
        if m.start() < pos:
            continue
        out.append(txt[pos : m.start()])
        depth = 0
        end = m.start()
        for i in range(m.start(), len(txt)):
            if txt[i] == "(":
                depth += 1
            elif txt[i] == ")":
                depth -= 1
                if depth == 0:
                    end = i + 1
                    break
        blk = txt[m.start() : end]
        pnum = m.group(1)
        if (ref, pnum) in pad_net:
            code, nname = pad_net[(ref, pnum)]
            blk = blk[:-1] + f' (net {code} "{nname}"))'
        out.append(blk)
        pos = end
    out.append(txt[pos:])
    return "".join(out)


def build_pcb():
    net_path = os.path.join(REV1_DIR, f"{PRJ}.net")
    comps, nets, pad_net = parse_netlist(net_path)

    # JLCPCB 2-layer standard design rules (.kicad_dru): 0.60mm via pad / 0.30mm drill (0.15mm annular ring)
    dru = """(version 1)
(rule "JLCPCB_2L_Clearance"
  (constraint clearance (min 0.14mm))
)
(rule "JLCPCB_2L_Track"
  (constraint track_width (min 0.14mm))
)
(rule "JLCPCB_2L_Via"
  (constraint via_diameter (min 0.60mm))
  (constraint hole_size (min 0.30mm))
  (constraint hole_clearance (min 0.20mm))
  (constraint hole_to_hole (min 0.20mm))
)
"""
    with open(os.path.join(REV1_DIR, f"{PRJ}.kicad_dru"), "w", encoding="utf-8") as f:
        f.write(dru)

    fp_libs = [
        ("Local", "${KIPRJMOD}/Local.pretty"),
        ("RF_Module", "/usr/share/kicad/footprints/RF_Module.pretty"),
        ("Sensor_Audio", "/usr/share/kicad/footprints/Sensor_Audio.pretty"),
        ("Connector_USB", "/usr/share/kicad/footprints/Connector_USB.pretty"),
        ("Package_TO_SOT_SMD", "/usr/share/kicad/footprints/Package_TO_SOT_SMD.pretty"),
        ("Diode_SMD", "/usr/share/kicad/footprints/Diode_SMD.pretty"),
        ("Buzzer_Beeper", "/usr/share/kicad/footprints/Buzzer_Beeper.pretty"),
        ("Button_Switch_SMD", "/usr/share/kicad/footprints/Button_Switch_SMD.pretty"),
        ("Resistor_SMD", "/usr/share/kicad/footprints/Resistor_SMD.pretty"),
        ("Capacitor_SMD", "/usr/share/kicad/footprints/Capacitor_SMD.pretty"),
        ("Connector_PinHeader_1.27mm", "/usr/share/kicad/footprints/Connector_PinHeader_1.27mm.pretty"),
    ]
    with open(os.path.join(REV1_DIR, "fp-lib-table"), "w", encoding="utf-8") as f:
        f.write("(fp_lib_table\n  (version 7)\n")
        for name, uri in fp_libs:
            f.write(f'  (lib (name "{name}")(type "KiCad")(uri "{uri}")(options "")(descr ""))\n')
        f.write(")\n")

    # Strictly non-overlapping placements on 26.0 x 46.0 mm board
    PLACEMENTS = [
        # Row 1 (y = 0..17.3): ESP32-C6-MINI-1-N4 centered, antenna at y=0..6.0
        ("U1",  "RF_Module", "ESP32-C6-MINI-1", 13.0, 11.4, 0),
        # Left of U1: U1 pin 3 (+3V3 at 7.1, 9.0) local decoupling C3 (10uF) + C9 (100nF), plus EN RC & IO8 pull-up
        ("C3",  "Capacitor_SMD", "C_0603_1608Metric", 4.4, 8.6, 90),
        ("C9",  "Capacitor_SMD", "C_0603_1608Metric", 2.4, 8.6, 90),
        ("C4",  "Capacitor_SMD", "C_0603_1608Metric", 4.4, 12.2, 90),
        ("R3",  "Resistor_SMD", "R_0603_1608Metric", 2.4, 12.2, 90),
        ("R4",  "Resistor_SMD", "R_0603_1608Metric", 2.4, 15.8, 90),
        # Right of U1 (x = 23.4..23.8)
        ("R5",  "Resistor_SMD", "R_0603_1608Metric", 23.4, 14.4, 90),
        ("C8",  "Capacitor_SMD", "C_0603_1608Metric", 23.8, 17.4, 90),

        # Row 2 (y = 18.6..25.4): Front-facing acoustic + local MK1 cap + LED + local D1 cap + tactile button
        ("MK1", "Sensor_Audio", "InvenSense_ICS-43434-6_3.5x2.65mm", 3.6, 21.8, 0),
        ("C5",  "Capacitor_SMD", "C_0603_1608Metric", 6.6, 20.8, 90),
        ("D1",  "Local", "LED_SKC6812RGBW_5050_BottomPad", 11.6, 21.8, 0),
        ("C7",  "Capacitor_SMD", "C_0603_1608Metric", 16.4, 22.2, 90),
        ("SW1", "Button_Switch_SMD", "SW_Push_1P1T_XKB_TS-1187A", 21.0, 22.0, 0),

        # Row 3 (y = 25.8..36.2): LDO + Level Shifter (left) | Buzzer + Driver (right)
        ("U2",  "Package_TO_SOT_SMD", "SOT-23-5", 3.4, 28.4, 0),
        ("C1",  "Capacitor_SMD", "C_0603_1608Metric", 3.4, 32.0, 0),
        ("C2",  "Capacitor_SMD", "C_0603_1608Metric", 7.2, 28.6, 90),

        ("R6",  "Resistor_SMD", "R_0603_1608Metric", 7.4, 26.0, 0),
        ("U4",  "Package_TO_SOT_SMD", "SOT-23-5", 11.0, 28.0, 0),
        ("C6",  "Capacitor_SMD", "C_0603_1608Metric", 11.0, 31.2, 0),

        ("BZ1", "Local", "Buzzer_MLT-8530_8.5x8.5mm", 20.4, 30.8, 0),
        ("Q1",  "Package_TO_SOT_SMD", "SOT-23", 11.2, 34.4, 0),
        ("D2",  "Diode_SMD", "D_SOD-323", 14.0, 31.0, 90),
        ("R7",  "Resistor_SMD", "R_0603_1608Metric", 7.4, 33.8, 90),
        ("R8",  "Resistor_SMD", "R_0603_1608Metric", 4.0, 34.4, 90),

        # Row 4 (y = 38.0..46.0): USB-C + ESD + CC pull-downs + DBG header
        ("J1",  "Connector_USB", "USB_C_Receptacle_HRO_TYPE-C-31-M-12", 13.0, 43.25, 0),
        ("U3",  "Package_TO_SOT_SMD", "SOT-23-6", 4.4, 41.2, 0),
        ("R1",  "Resistor_SMD", "R_0603_1608Metric", 3.4, 37.0, 0),
        ("R2",  "Resistor_SMD", "R_0603_1608Metric", 20.2, 38.2, 0),
        ("J2",  "Connector_PinHeader_1.27mm", "PinHeader_1x04_P1.27mm_Vertical", 23.4, 40.0, 0),
    ]

    all_pads = []
    fp_blocks = []
    for ref, lib, fp_name, x, y, rot in PLACEMENTS:
        val = comps.get(ref, fp_name)
        fp_blocks.append(instantiate_fp(lib, fp_name, ref, val, x, y, rot, pad_net))
        fp_txt = load_fp_text(lib, fp_name)
        for pnum, wx, wy, sx, sy, is_th in extract_pads(fp_txt, x, y, rot):
            nc_code, nc_name = pad_net.get((ref, pnum), (0, ""))
            all_pads.append((ref, pnum, wx, wy, sx, sy, is_th, nc_code, nc_name))

    # =========================================================================
    # 2-Layer Grid A* Router (0.15 mm grid, 0.16 mm signal / 0.24 mm power)
    # =========================================================================
    GRID = 0.20
    NX = int(round(BOARD_W / GRID)) + 1
    NY = int(round(BOARD_H / GRID)) + 1
    CLEAR = 0.24

    def to_g(x, y):
        return (int(round(x / GRID)), int(round(y / GRID)))

    def from_g(gx, gy):
        return (gx * GRID, gy * GRID)

    # occ[layer][gy][gx]: 0=free, >0=net_code, -1=forbidden/edge/multi-pad conflict
    occ = [[[0] * NX for _ in range(NY)] for _ in range(2)]
    # hole_pts: list of (x, y) for all drilled holes (PTH/NPTH + vias) to enforce >= 0.70 mm spacing
    hole_pts = []

    for gy in range(NY):
        for gx in range(NX):
            if gx < 4 or gx >= NX - 4 or gy < 4 or gy >= NY - 4:
                occ[0][gy][gx] = -1
                occ[1][gy][gx] = -1
    for gy in range(int(6.4 / GRID)):
        for gx in range(NX):
            occ[0][gy][gx] = -1
            occ[1][gy][gx] = -1

    for ref, pnum, wx, wy, sx, sy, is_th, ncode, nname in all_pads:
        if is_th:
            hole_pts.append((wx, wy))
        gx, gy = to_g(wx, wy)
        if ref == "MK1" and pnum == "":
            clr = 1.25  # ICS-43434 annular GND ring centered at acoustic hole (3.6, 22.51), outer R ~ 0.95 mm!
        elif ref == "MK1" and pnum == "3":
            clr = 0.45
        elif ref == "J1":
            clr = 0.16
        else:
            clr = CLEAR
        rx = int(math.ceil((sx / 2.0 + clr) / GRID))
        ry = int(math.ceil((sy / 2.0 + clr) / GRID))
        code_mark = -2 if (ref == "MK1" and pnum in ("", "3")) else (ncode if ncode > 0 else -1)
        layers = (0, 1) if is_th else (0,)
        for ly in layers:
            for dy in range(-ry, ry + 1):
                for dx in range(-rx, rx + 1):
                    nx_, ny_ = gx + dx, gy + dy
                    if 0 <= nx_ < NX and 0 <= ny_ < NY:
                        cur = occ[ly][ny_][nx_]
                        if cur == 0:
                            occ[ly][ny_][nx_] = code_mark
                        elif code_mark == -2:
                            occ[ly][ny_][nx_] = -2  # Hard keepout (MK1 acoustic ring): never downgrade to -1!
                        elif cur != code_mark and cur != -2:
                            occ[ly][ny_][nx_] = -1  # contested clearance zone -> NO net may pass!

    tracks = []
    vias = []

    def can_place_via(vx, vy, ncode):
        if vx < 0.9 or vx > BOARD_W - 0.9 or vy < 6.9 or vy > BOARD_H - 0.9:
            return False
        for hx, hy in hole_pts:
            if math.hypot(vx - hx, vy - hy) < 0.85:
                return False
        gx, gy = to_g(vx, vy)
        for ly in (0, 1):
            for ddy in range(-3, 4):
                for ddx in range(-3, 4):
                    if ddx * ddx + ddy * ddy > 8:
                        continue  # Circular 0.56mm radius for 0.60mm via pad + clearance
                    nx_, ny_ = gx + ddx, gy + ddy
                    if not (0 <= nx_ < NX and 0 <= ny_ < NY):
                        return False
                    if occ[ly][ny_][nx_] not in (0, ncode):
                        return False
        return True

    def add_via(vx, vy, ncode):
        vias.append((vx, vy, ncode))
        hole_pts.append((vx, vy))
        gx, gy = to_g(vx, vy)
        for ly in (0, 1):
            for ddy in range(-3, 4):
                for ddx in range(-3, 4):
                    if ddx * ddx + ddy * ddy > 8:
                        continue
                    if 0 <= gx + ddx < NX and 0 <= gy + ddy < NY:
                        if occ[ly][gy + ddy][gx + ddx] in (0, ncode):
                            occ[ly][gy + ddy][gx + ddx] = ncode
                        else:
                            occ[ly][gy + ddy][gx + ddx] = -1

    def mark_track(x1, y1, x2, y2, ncode, ly_idx, w=0.16):
        steps = max(1, int(math.ceil(math.hypot(x2 - x1, y2 - y1) / (GRID * 0.5))))
        offsets = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 0), (0, 1), (1, -1), (1, 0), (1, 1)]
        if w >= 0.20:
            offsets += [(-2, 0), (2, 0), (0, -2), (0, 2)]
        for s in range(steps + 1):
            t = s / steps
            gx, gy = to_g(x1 + (x2 - x1) * t, y1 + (y2 - y1) * t)
            for ddx, ddy in offsets:
                nx_, ny_ = gx + ddx, gy + ddy
                if 0 <= nx_ < NX and 0 <= ny_ < NY:
                    cur = occ[ly_idx][ny_][nx_]
                    if cur == 0:
                        occ[ly_idx][ny_][nx_] = ncode
                    elif cur != ncode:
                        occ[ly_idx][ny_][nx_] = -2  # track-occupied cell (never let another net intrude!)

    # Group net codes
    gnd_code = 0
    for code, name, nodes in nets:
        if name == "GND":
            gnd_code = code

    # 1) Connect ALL 28 U1 GND pads cleanly (3x3 thermal pad 49, top bar 53/48..36/50 + 1,2, bottom corners 52+11 & 51, pin 14)
    u1_gnd_pads = [(pnum, wx, wy) for ref, pnum, wx, wy, sx, sy, is_th, nc, nn in all_pads if ref == "U1" and nc == gnd_code]
    u1_therm = [(wx, wy) for pnum, wx, wy in u1_gnd_pads if pnum == "49"]
    if u1_therm:
        # Connect 3x3 thermal grid on F.Cu + 3 thermal vias to B.Cu GND plane
        xs = sorted({round(x, 3) for x, _ in u1_therm})
        ys = sorted({round(y, 3) for _, y in u1_therm})
        for yv in ys:
            tracks.append((xs[0], yv, xs[-1], yv, 0.25, "F.Cu", gnd_code))
            mark_track(xs[0], yv, xs[-1], yv, gnd_code, 0, 0.25)
        for xv in xs:
            tracks.append((xv, ys[0], xv, ys[-1], 0.25, "F.Cu", gnd_code))
            mark_track(xv, ys[0], xv, ys[-1], gnd_code, 0, 0.25)
        for xv in xs:
            add_via(xv, ys[1], gnd_code)
    # Top GND bar: pins 53, 48..36, 50 (all at y = 6.45..6.50) + left-top pins 1, 2 -> tie into thermal grid!
    tracks.append((7.05, 6.45, 8.20, 6.50, 0.25, "F.Cu", gnd_code))
    tracks.append((8.20, 6.50, 17.80, 6.50, 0.25, "F.Cu", gnd_code))
    tracks.append((17.80, 6.50, 18.95, 6.45, 0.25, "F.Cu", gnd_code))
    tracks.append((13.00, 6.50, 13.00, 9.425, 0.25, "F.Cu", gnd_code))
    tracks.append((7.10, 8.20, 7.10, 7.40, 0.22, "F.Cu", gnd_code))
    tracks.append((7.10, 7.40, 7.05, 6.45, 0.22, "F.Cu", gnd_code))
    for seg in (
        (7.05, 6.45, 8.20, 6.50), (8.20, 6.50, 17.80, 6.50), (17.80, 6.50, 18.95, 6.45),
        (13.00, 6.50, 13.00, 9.425), (7.10, 8.20, 7.10, 7.40), (7.10, 7.40, 7.05, 6.45),
    ):
        mark_track(*seg, gnd_code, 0, 0.25)
    # Pin 14 (9.8, 16.3) -> route inward under U1 belly straight into thermal pad (11.025, 13.375) + extra belly via
    tracks.append((9.80, 16.30, 9.80, 13.375, 0.22, "F.Cu", gnd_code))
    tracks.append((9.80, 13.375, 11.025, 13.375, 0.22, "F.Cu", gnd_code))
    tracks.append((13.00, 13.375, 13.00, 14.80, 0.22, "F.Cu", gnd_code))
    mark_track(9.80, 16.30, 9.80, 13.375, gnd_code, 0, 0.22)
    mark_track(9.80, 13.375, 11.025, 13.375, gnd_code, 0, 0.22)
    mark_track(13.00, 13.375, 13.00, 14.80, gnd_code, 0, 0.22)
    add_via(13.00, 14.80, gnd_code)
    # MK1 pad 2 (2.70, 21.258, L/R GND) & pad 3 (4.2625, 22.51, acoustic ring GND) -> clean GND vias
    tracks.append((2.70, 21.258, 1.60, 21.20, 0.16, "F.Cu", gnd_code))
    mark_track(2.70, 21.258, 1.60, 21.20, gnd_code, 0, 0.16)
    add_via(1.60, 21.20, gnd_code)
    tracks.append((4.2625, 22.51, 5.40, 23.60, 0.20, "F.Cu", gnd_code))
    mark_track(4.2625, 22.51, 5.40, 23.60, gnd_code, 0, 0.20)
    add_via(5.40, 23.60, gnd_code)
    # U4 pad 3 (9.8625, 28.95, GND), U3 pad 2 (3.2625, 41.2, GND), R8 pad 2 (14.0, 34.175, GND) -> clean GND vias
    tracks.append((9.8625, 28.95, 9.80, 30.00, 0.16, "F.Cu", gnd_code))
    mark_track(9.8625, 28.95, 9.80, 30.00, gnd_code, 0, 0.16)
    add_via(9.80, 30.00, gnd_code)
    tracks.append((3.2625, 41.20, 2.00, 41.20, 0.16, "F.Cu", gnd_code))
    mark_track(3.2625, 41.20, 2.00, 41.20, gnd_code, 0, 0.16)
    add_via(2.00, 41.20, gnd_code)
    tracks.append((16.40, 21.425, 16.40, 18.60, 0.16, "F.Cu", gnd_code))
    tracks.append((16.40, 18.60, 14.80, 18.60, 0.16, "F.Cu", gnd_code))
    mark_track(16.40, 21.425, 16.40, 18.60, gnd_code, 0, 0.16)
    mark_track(16.40, 18.60, 14.80, 18.60, gnd_code, 0, 0.16)
    add_via(14.80, 18.60, gnd_code)
    tracks.append((4.175, 32.00, 4.00, 33.575, 0.20, "F.Cu", gnd_code))
    tracks.append((4.00, 33.575, 2.40, 33.60, 0.20, "F.Cu", gnd_code))
    mark_track(4.175, 32.00, 4.00, 33.575, gnd_code, 0, 0.20)
    mark_track(4.00, 33.575, 2.40, 33.60, gnd_code, 0, 0.20)
    add_via(2.40, 33.60, gnd_code)
    tracks.append((10.2625, 35.35, 5.40, 36.20, 0.16, "F.Cu", gnd_code))
    mark_track(10.2625, 35.35, 5.40, 36.20, gnd_code, 0, 0.16)
    add_via(5.40, 36.20, gnd_code)
    tracks.append((4.40, 11.425, 5.40, 11.40, 0.16, "F.Cu", gnd_code))
    mark_track(4.40, 11.425, 5.40, 11.40, gnd_code, 0, 0.16)
    add_via(5.40, 11.40, gnd_code)
    tracks.append((23.80, 16.625, 22.60, 16.60, 0.16, "F.Cu", gnd_code))
    mark_track(23.80, 16.625, 22.60, 16.60, gnd_code, 0, 0.16)
    add_via(22.60, 16.60, gnd_code)
    # J1 GND pads (A1/B12 at 9.75, 39.205; A12/B1 at 16.25, 39.205) -> tie straight into J1 S1 PTH shield legs + bridge bottom!
    tracks.append((9.75, 39.205, 8.68, 40.12, 0.25, "F.Cu", gnd_code))
    tracks.append((16.25, 39.205, 17.32, 40.12, 0.25, "F.Cu", gnd_code))
    tracks.append((8.68, 44.30, 17.32, 44.30, 0.30, "F.Cu", gnd_code))
    for seg in ((9.75, 39.205, 8.68, 40.12), (16.25, 39.205, 17.32, 40.12), (8.68, 44.30, 17.32, 44.30)):
        mark_track(*seg, gnd_code, 0, 0.25)
    # Pin 11 (7.1, 15.4) -> bottom-left corner 52 (7.05, 16.35) -> via at (6.0, 16.4)
    tracks.append((7.10, 15.40, 7.05, 16.35, 0.20, "F.Cu", gnd_code))
    tracks.append((7.05, 16.35, 6.00, 16.40, 0.20, "F.Cu", gnd_code))
    mark_track(7.10, 15.40, 7.05, 16.35, gnd_code, 0, 0.20)
    mark_track(7.05, 16.35, 6.00, 16.40, gnd_code, 0, 0.20)
    add_via(6.00, 16.40, gnd_code)
    # Bottom-right corner 51 (18.95, 16.35) -> marked 0.16mm inward tie into thermal pad (14.975, 13.375), leaving x=19.6..22.2 highway open!
    for seg in (
        (18.95, 16.35, 18.20, 15.65),
        (18.20, 15.65, 17.50, 15.00),
        (17.50, 15.00, 17.50, 13.375),
        (17.50, 13.375, 14.975, 13.375),
    ):
        tracks.append((*seg, 0.16, "F.Cu", gnd_code))
        mark_track(*seg, gnd_code, 0, 0.16)

    # 1b) Pre-fanout U1 perimeter signal pads + MK1 signal pads + SOT-23-5/6 middle pins cleanly!
    fanout_map = {}  # (ref, pnum) -> (fx, fy, layer_idx)
    for ref, pnum, wx, wy, sx, sy, is_th, nc, nn in all_pads:
        if ref == "U4" and pnum == "2" and nc > 0:
            fx, fy = wx - 1.0, wy
            tracks.append((wx, wy, fx, fy, 0.16, "F.Cu", nc))
            mark_track(wx, wy, fx, fy, nc, 0, 0.16)
            fanout_map[("U4", "2")] = (fx, fy, 0)
            continue
        if ref == "U3" and pnum == "5" and nc > 0:
            fx, fy = 7.2, wy
            tracks.append((wx, wy, fx, fy, 0.20, "F.Cu", nc))
            mark_track(wx, wy, fx, fy, nc, 0, 0.20)
            add_via(fx, fy, nc)
            fanout_map[("U3", "5")] = (fx, fy, 1)
            continue
        if ref == "MK1" and nc > 0 and nc != gnd_code:
            if pnum == "1":      # WS -> left
                fx, fy = wx - 1.0, wy
            elif pnum == "4":    # SCK -> right
                fx, fy = wx + 1.0, wy
            elif pnum == "6":    # SD -> up
                fx, fy = wx, wy - 1.2
            elif pnum == "5":    # VDD -> right
                fx, fy = wx + 1.0, wy
            else:
                continue
            tracks.append((wx, wy, fx, fy, 0.16, "F.Cu", nc))
            mark_track(wx, wy, fx, fy, nc, 0, 0.16)
            fanout_map[("MK1", pnum)] = (fx, fy, 0)
            continue
        if ref != "U1" or nc == 0 or nc == gnd_code:
            continue
        if abs(wx - 7.1) < 0.2:       # Left side of U1 -> fan left to x=5.8
            fx, fy = 5.8, wy
        elif abs(wx - 18.9) < 0.2:    # Right side of U1 -> staggered lengths so upper pins route outside lower pins!
            if abs(wy - 13.8) < 0.2:
                fx, fy = 21.4, wy
            elif abs(wy - 14.6) < 0.2:
                fx, fy = 20.8, wy
            else:
                fx, fy = 20.2, wy
        elif abs(wy - 16.3) < 0.2:    # Bottom side of U1 -> stagger + drop B.Cu vias for USB_DP (13.0) & BOOT_IO9 (17.0)
            if abs(wx - 13.0) < 0.2 or abs(wx - 17.0) < 0.2:
                fx, fy = wx, 18.6
                tracks.append((wx, wy, fx, fy, 0.16, "F.Cu", nc))
                mark_track(wx, wy, fx, fy, nc, 0, 0.16)
                add_via(fx, fy, nc)
                fanout_map[("U1", pnum)] = (fx, fy, 1)
                continue
            else:
                fx, fy = wx, 17.6
        else:
            continue
        w_f = 0.24 if nn in ("+3V3", "VBUS") else 0.16
        tracks.append((wx, wy, fx, fy, w_f, "F.Cu", nc))
        mark_track(wx, wy, fx, fy, nc, 0, w_f)
        fanout_map[("U1", pnum)] = (fx, fy, 0)

    # 2) Pre-fanout USB-C J1 SMD pads cleanly (nested outward: VBUS y=37.6, CC y=36.6, DM y=35.8, DP via B.Cu y=37.8)
    j1_pads = {pnum: (wx, wy, nc) for ref, pnum, wx, wy, sx, sy, is_th, nc, nn in all_pads if ref == "J1"}
    vbus_left_via = False
    for p in ("A4", "B9"):
        if p in j1_pads:
            wx, wy, nc = j1_pads[p]
            tracks.append((wx, wy, wx, 37.6, 0.20, "F.Cu", nc))
            tracks.append((wx, 37.6, 7.6, 37.6, 0.20, "F.Cu", nc))
            mark_track(wx, wy, wx, 37.6, nc, 0, 0.20)
            mark_track(wx, 37.6, 7.6, 37.6, nc, 0, 0.20)
            if not vbus_left_via:
                add_via(7.6, 37.6, nc)
                vbus_left_via = True
            fanout_map[("J1", p)] = (7.6, 37.6, 1)
    for p in ("B4", "A9"):
        if p in j1_pads:
            wx, wy, nc = j1_pads[p]
            tracks.append((wx, wy, wx, 37.6, 0.20, "F.Cu", nc))
            tracks.append((wx, 37.6, 17.6, 37.6, 0.20, "F.Cu", nc))
            mark_track(wx, wy, wx, 37.6, nc, 0, 0.20)
            mark_track(wx, 37.6, 17.6, 37.6, nc, 0, 0.20)
            fanout_map[("J1", p)] = (17.6, 37.6, 0)
    if "A5" in j1_pads:
        wx, wy, nc = j1_pads["A5"]
        tracks.append((wx, wy, wx, 37.0, 0.16, "F.Cu", nc))
        tracks.append((wx, 37.0, 8.6, 37.0, 0.16, "F.Cu", nc))
        mark_track(wx, wy, wx, 37.0, nc, 0, 0.16)
        mark_track(wx, 37.0, 8.6, 37.0, nc, 0, 0.16)
        fanout_map[("J1", "A5")] = (8.6, 37.0, 0)
    if "B5" in j1_pads:
        wx, wy, nc = j1_pads["B5"]
        tracks.append((wx, wy, wx, 37.0, 0.16, "F.Cu", nc))
        tracks.append((wx, 37.0, 17.4, 37.0, 0.16, "F.Cu", nc))
        mark_track(wx, wy, wx, 37.0, nc, 0, 0.16)
        mark_track(wx, 37.0, 17.4, 37.0, nc, 0, 0.16)
        fanout_map[("J1", "B5")] = (17.4, 37.0, 0)
    if "A7" in j1_pads and "B7" in j1_pads:
        # Above CC1/CC2 (y=37.0), spread USB_DP (A6=12.75, B6=13.75) & USB_DM (B7=12.25, A7=13.25) for 0.60mm vias!
        dp_x1, dp_y1, dp_nc = j1_pads["A6"]
        dp_x2, dp_y2, _ = j1_pads["B6"]
        for seg in (
            (dp_x1, dp_y1, dp_x1, 36.6), (dp_x1, 36.6, 12.60, 36.2),
            (dp_x2, dp_y2, dp_x2, 36.6), (dp_x2, 36.6, 14.20, 36.2),
        ):
            tracks.append((*seg, 0.15, "F.Cu", dp_nc))
            mark_track(*seg, dp_nc, 0, 0.15)
        add_via(12.60, 36.2, dp_nc)
        add_via(14.20, 36.2, dp_nc)
        tracks.append((12.60, 36.2, 14.20, 36.2, 0.16, "B.Cu", dp_nc))
        mark_track(12.60, 36.2, 14.20, 36.2, dp_nc, 1, 0.16)
        fanout_map[("J1", "A6")] = (12.60, 36.2, 1)
        fanout_map[("J1", "B6")] = (12.60, 36.2, 1)

        dm_x1, dm_y1, dm_nc = j1_pads["B7"]
        dm_x2, dm_y2, _ = j1_pads["A7"]
        for seg in (
            (dm_x1, dm_y1, dm_x1, 36.6), (dm_x1, 36.6, 11.40, 36.0),
            (11.40, 36.0, 11.40, 35.2), (dm_x2, dm_y2, dm_x2, 35.2), (11.40, 35.2, dm_x2, 35.2),
        ):
            tracks.append((*seg, 0.15, "F.Cu", dm_nc))
            mark_track(*seg, dm_nc, 0, 0.15)
        fanout_map[("J1", "B7")] = (11.40, 35.2, 0)
        fanout_map[("J1", "A7")] = (11.40, 35.2, 0)

    # Group non-GND nets
    net_pads = {}
    for code, name, nodes in nets:
        if name == "GND":
            continue
        pts = []
        seen = set()
        for ref, pin in nodes:
            for p_ref, p_num, wx, wy, sx, sy, is_th, nc, nn in all_pads:
                if p_ref == ref and p_num == pin:
                    if (ref, pin) in fanout_map:
                        px, py, ply = fanout_map[(ref, pin)]
                    elif ref == "J2" and pin == "1":
                        px, py, ply = wx, wy, 1  # J2 is PTH -> connect +3V3 on B.Cu!
                    else:
                        px, py, ply = wx, wy, 0
                    key = (round(px, 3), round(py, 3), ply)
                    if key not in seen:
                        seen.add(key)
                        pts.append((px, py, ply))
        if len(pts) >= 2:
            net_pads[code] = (name, pts)

    def astar_route(x1, y1, l1, x2, y2, l2, ncode, allow_bcu=True):
        sx, sy = to_g(x1, y1)
        tx, ty = to_g(x2, y2)
        pq = [(abs(tx - sx) + abs(ty - sy), 0.0, sx, sy, l1)]
        best = {(sx, sy, l1): 0.0}
        parent = {}
        while pq:
            f, g, cx, cy, cl = heapq.heappop(pq)
            if (cx, cy) == (tx, ty) and cl == l2:
                path = []
                cur = (cx, cy, cl)
                while cur in parent:
                    path.append(cur)
                    cur = parent[cur]
                path.append(cur)
                path.reverse()
                return path
            if g > best.get((cx, cy, cl), 1e9):
                continue
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx_, ny_ = cx + dx, cy + dy
                if 0 <= nx_ < NX and 0 <= ny_ < NY:
                    cell = occ[cl][ny_][nx_]
                    near_end = (abs(nx_ - sx) <= 2 and abs(ny_ - sy) <= 2) or (abs(nx_ - tx) <= 2 and abs(ny_ - ty) <= 2)
                    if cell == 0 or cell == ncode or (near_end and cell == -1):
                        ng = g + (1.0 if cl == 0 else 1.4)
                        if ng < best.get((nx_, ny_, cl), 1e9):
                            best[(nx_, ny_, cl)] = ng
                            parent[(nx_, ny_, cl)] = (cx, cy, cl)
                            heapq.heappush(pq, (ng + abs(tx - nx_) + abs(ty - ny_), ng, nx_, ny_, cl))
            if allow_bcu:
                nl = 1 - cl
                vx, vy = from_g(cx, cy)
                if can_place_via(vx, vy, ncode):
                    ng = g + 10.0
                    if ng < best.get((cx, cy, nl), 1e9):
                        best[(cx, cy, nl)] = ng
                        parent[(cx, cy, nl)] = (cx, cy, cl)
                        heapq.heappush(pq, (ng + abs(tx - cx) + abs(ty - cy), ng, cx, cy, nl))
        return None

    def net_priority(item):
        code, (name, pts) = item
        if name == "/BTN_IO19":
            return (0, 0)
        if name == "/BZ_PWM":
            return (0, 1)
        if name == "/BZ_NEG":
            return (0, 2)
        if name in ("/LED_DIN", "/LED_DATA_5V", "/LED_DATA_3V3", "/BOOT_IO9", "/IO8_STRAP") or "I2S" in name:
            return (1, len(pts))
        if "USB" in name:
            return (2, len(pts))
        if name not in ("+3V3", "VBUS"):
            return (3, len(pts))
        if name == "VBUS":
            return (4, len(pts))
        return (5, len(pts))

    unrouted = []
    for ncode, (name, pts) in sorted(net_pads.items(), key=net_priority):
        w = 0.24 if name in ("+3V3", "VBUS") else 0.16
        connected = [pts[0]]
        remaining = list(pts[1:])
        while remaining:
            best_pair = min(((a, b) for a in connected for b in remaining), key=lambda ab: math.hypot(ab[0][0] - ab[1][0], ab[0][1] - ab[1][1]))
            p1, p2 = best_pair
            remaining.remove(p2)
            connected.append(p2)
            path = astar_route(p1[0], p1[1], p1[2], p2[0], p2[1], p2[2], ncode)
            if not path:
                unrouted.append((name, p1, p2))
                continue
            fx, fy = from_g(path[0][0], path[0][1])
            l_start = "F.Cu" if p1[2] == 0 else "B.Cu"
            if math.hypot(fx - p1[0], fy - p1[1]) > 0.01:
                tracks.append((p1[0], p1[1], fx, fy, w, l_start, ncode))
                mark_track(p1[0], p1[1], fx, fy, ncode, p1[2], w)
            seg_start = path[0]
            for idx in range(1, len(path)):
                prev = path[idx - 1]
                cur = path[idx]
                if cur[2] != prev[2]:
                    if (prev[0], prev[1]) != (seg_start[0], seg_start[1]):
                        x0, y0 = from_g(seg_start[0], seg_start[1])
                        x1_, y1_ = from_g(prev[0], prev[1])
                        tracks.append((x0, y0, x1_, y1_, w, "F.Cu" if prev[2] == 0 else "B.Cu", ncode))
                        mark_track(x0, y0, x1_, y1_, ncode, prev[2], w)
                    vx, vy = from_g(cur[0], cur[1])
                    add_via(vx, vy, ncode)
                    seg_start = cur
                else:
                    if idx + 1 < len(path) and path[idx + 1][2] == cur[2]:
                        d1 = (cur[0] - prev[0], cur[1] - prev[1])
                        d2 = (path[idx + 1][0] - cur[0], path[idx + 1][1] - cur[1])
                        if d1 != d2:
                            x0, y0 = from_g(seg_start[0], seg_start[1])
                            x1_, y1_ = from_g(cur[0], cur[1])
                            tracks.append((x0, y0, x1_, y1_, w, "F.Cu" if cur[2] == 0 else "B.Cu", ncode))
                            mark_track(x0, y0, x1_, y1_, ncode, cur[2], w)
                            seg_start = cur
            last = path[-1]
            if (last[0], last[1]) != (seg_start[0], seg_start[1]):
                x0, y0 = from_g(seg_start[0], seg_start[1])
                x1_, y1_ = from_g(last[0], last[1])
                tracks.append((x0, y0, x1_, y1_, w, "F.Cu" if last[2] == 0 else "B.Cu", ncode))
                mark_track(x0, y0, x1_, y1_, ncode, last[2], w)
            lx_, ly_ = from_g(last[0], last[1])
            l_end = "F.Cu" if p2[2] == 0 else "B.Cu"
            if math.hypot(lx_ - p2[0], ly_ - p2[1]) > 0.01:
                tracks.append((lx_, ly_, p2[0], p2[1], w, l_end, ncode))
                mark_track(lx_, ly_, p2[0], p2[1], ncode, p2[2], w)

    # 3) Drop GND stitching vias AFTER signal/power routing (full spiral search + fallback to nearest GND via!)
    spiral_offsets = sorted(
        [(dx, dy) for dx in range(-22, 23) for dy in range(-22, 23) if 2 <= math.hypot(dx, dy) <= 22],
        key=lambda d: d[0] * d[0] + d[1] * d[1],
    )
    for ref, pnum, wx, wy, sx, sy, is_th, ncode, nname in all_pads:
        if ncode != gnd_code or is_th or wy < 6.8:
            continue
        if ref in ("U1", "J1") or (ref, pnum) in (("MK1", "2"), ("MK1", "3"), ("U4", "3"), ("U3", "2"), ("Q1", "2"), ("C8", "2"), ("C4", "2"), ("C1", "2"), ("R8", "2"), ("C7", "2")):
            continue  # Already connected with dedicated GND vias/PTH in step 1!
        gx0, gy0 = to_g(wx, wy)
        placed = False
        for dx, dy in spiral_offsets:
            vx, vy = from_g(gx0 + dx, gy0 + dy)
            if can_place_via(vx, vy, gnd_code):
                p_gnd = astar_route(wx, wy, 0, vx, vy, 0, gnd_code, allow_bcu=False)
                if p_gnd:
                    add_via(vx, vy, gnd_code)
                    fx, fy = from_g(p_gnd[0][0], p_gnd[0][1])
                    if math.hypot(fx - wx, fy - wy) > 0.01:
                        tracks.append((wx, wy, fx, fy, 0.16, "F.Cu", gnd_code))
                    for k in range(1, len(p_gnd)):
                        a, b = p_gnd[k - 1], p_gnd[k]
                        ax, ay = from_g(a[0], a[1])
                        bx_, by_ = from_g(b[0], b[1])
                        tracks.append((ax, ay, bx_, by_, 0.16, "F.Cu", gnd_code))
                        mark_track(ax, ay, bx_, by_, gnd_code, 0, 0.16)
                    placed = True
                    break
        if not placed:
            # Fallback: route (allowing B.Cu hop) to nearest existing GND via!
            gnd_vias = [(vx, vy) for vx, vy, nc in vias if nc == gnd_code]
            gnd_vias.sort(key=lambda pt: math.hypot(pt[0] - wx, pt[1] - wy))
            for vx, vy in gnd_vias[:12]:
                p_gnd = astar_route(wx, wy, 0, vx, vy, 0, gnd_code, allow_bcu=True)
                if p_gnd:
                    fx, fy = from_g(p_gnd[0][0], p_gnd[0][1])
                    if math.hypot(fx - wx, fy - wy) > 0.01:
                        tracks.append((wx, wy, fx, fy, 0.16, "F.Cu", gnd_code))
                    for k in range(1, len(p_gnd)):
                        a, b = p_gnd[k - 1], p_gnd[k]
                        if b[2] != a[2]:
                            add_via(*from_g(b[0], b[1]), gnd_code)
                        else:
                            ax, ay = from_g(a[0], a[1])
                            bx_, by_ = from_g(b[0], b[1])
                            ly_s = "F.Cu" if b[2] == 0 else "B.Cu"
                            tracks.append((ax, ay, bx_, by_, 0.16, ly_s, gnd_code))
                            mark_track(ax, ay, bx_, by_, gnd_code, b[2], 0.16)
                    break

    net_defs = '\t(net 0 "")\n' + "".join(f'\t(net {c} "{n}")\n' for c, n, _ in nets)
    r = 1.5
    edges = [
        f'\t(gr_line (start {r} 0) (end {BOARD_W - r} 0) (stroke (width 0.1) (type default)) (layer "Edge.Cuts") (uuid "{uid()}"))',
        f'\t(gr_arc (start {BOARD_W - r} 0) (mid {BOARD_W - r + r*0.7071:.4f} {r - r*0.7071:.4f}) (end {BOARD_W} {r}) (stroke (width 0.1) (type default)) (layer "Edge.Cuts") (uuid "{uid()}"))',
        f'\t(gr_line (start {BOARD_W} {r}) (end {BOARD_W} {BOARD_H - r}) (stroke (width 0.1) (type default)) (layer "Edge.Cuts") (uuid "{uid()}"))',
        f'\t(gr_arc (start {BOARD_W} {BOARD_H - r}) (mid {BOARD_W - r + r*0.7071:.4f} {BOARD_H - r + r*0.7071:.4f}) (end {BOARD_W - r} {BOARD_H}) (stroke (width 0.1) (type default)) (layer "Edge.Cuts") (uuid "{uid()}"))',
        f'\t(gr_line (start {BOARD_W - r} {BOARD_H}) (end {r} {BOARD_H}) (stroke (width 0.1) (type default)) (layer "Edge.Cuts") (uuid "{uid()}"))',
        f'\t(gr_arc (start {r} {BOARD_H}) (mid {r - r*0.7071:.4f} {BOARD_H - r + r*0.7071:.4f}) (end 0 {BOARD_H - r}) (stroke (width 0.1) (type default)) (layer "Edge.Cuts") (uuid "{uid()}"))',
        f'\t(gr_line (start 0 {BOARD_H - r}) (end 0 {r}) (stroke (width 0.1) (type default)) (layer "Edge.Cuts") (uuid "{uid()}"))',
        f'\t(gr_arc (start 0 {r}) (mid {r - r*0.7071:.4f} {r - r*0.7071:.4f}) (end {r} 0) (stroke (width 0.1) (type default)) (layer "Edge.Cuts") (uuid "{uid()}"))',
    ]

    silk_txt = [
        f'\t(gr_text "EarShot Rev 1.0" (at 13.0 18.0 0) (layer "B.SilkS") (uuid "{uid()}") (effects (font (size 1.2 1.2) (thickness 0.2)) (justify mirror)))',
        f'\t(gr_text "ANTENNA KEEPOUT" (at 13.0 3.0 0) (layer "B.SilkS") (uuid "{uid()}") (effects (font (size 0.8 0.8) (thickness 0.15)) (justify mirror)))',
    ]

    seg_txt = "\n".join(
        f'\t(segment (start {x1:.3f} {y1:.3f}) (end {x2:.3f} {y2:.3f}) (width {w:.2f}) (layer "{ly}") (net {nc}) (uuid "{uid()}"))'
        for x1, y1, x2, y2, w, ly, nc in tracks
    )
    via_txt = "\n".join(
        f'\t(via (at {vx:.3f} {vy:.3f}) (size 0.60) (drill 0.30) (layers "F.Cu" "B.Cu") (net {nc}) (uuid "{uid()}"))'
        for vx, vy, nc in vias
    )

    gnd_zone = f"""\t(zone (net {gnd_code}) (net_name "GND") (layer "B.Cu") (uuid "{uid()}")
\t\t(hatch edge 0.5)
\t\t(connect_pads (clearance 0.2))
\t\t(min_thickness 0.2)
\t\t(fill yes (thermal_gap 0.22) (thermal_bridge_width 0.25))
\t\t(polygon (pts (xy 0.5 6.4) (xy {BOARD_W - 0.5:.1f} 6.4) (xy {BOARD_W - 0.5:.1f} {BOARD_H - 0.5:.1f}) (xy 0.5 {BOARD_H - 0.5:.1f})))
\t)
\t(zone (net {gnd_code}) (net_name "GND") (layer "F.Cu") (uuid "{uid()}")
\t\t(hatch edge 0.5)
\t\t(connect_pads yes (clearance 0.2))
\t\t(min_thickness 0.2)
\t\t(fill yes (thermal_gap 0.22) (thermal_bridge_width 0.25))
\t\t(polygon (pts (xy 0.8 26.2) (xy 5.4 26.2) (xy 5.4 31.2) (xy 0.8 31.2)))
\t)"""

    pcb = f"""(kicad_pcb
\t(version 20241229)
\t(generator "earshot-rev1-pcb")
\t(generator_version "9.0")
\t(general (thickness 1.6) (legacy_teardrops no))
\t(paper "A4")
\t(layers
\t\t(0 "F.Cu" signal)
\t\t(31 "B.Cu" signal)
\t\t(32 "B.Adhes" user "B.Adhesive")
\t\t(33 "F.Adhes" user "F.Adhesive")
\t\t(34 "B.Paste" user)
\t\t(35 "F.Paste" user)
\t\t(36 "B.SilkS" user "B.Silkscreen")
\t\t(37 "F.SilkS" user "F.Silkscreen")
\t\t(38 "B.Mask" user)
\t\t(39 "F.Mask" user)
\t\t(44 "Edge.Cuts" user)
\t\t(46 "B.CrtYd" user "B.Courtyard")
\t\t(47 "F.CrtYd" user "F.Courtyard")
\t\t(48 "B.Fab" user)
\t\t(49 "F.Fab" user)
\t)
\t(setup
\t\t(pad_to_mask_clearance 0.05)
\t\t(allow_soldermask_bridges_in_footprints no)
\t)
{net_defs}
{chr(10).join(edges)}
{chr(10).join(silk_txt)}
{chr(10).join(fp_blocks)}
{seg_txt}
{via_txt}
{gnd_zone}
)
"""
    pcb_path = os.path.join(REV1_DIR, f"{PRJ}.kicad_pcb")
    with open(pcb_path, "w", encoding="utf-8") as f:
        f.write(pcb)

    subprocess.run([
        "python3", "-c",
        f"import pcbnew; b = pcbnew.LoadBoard('{pcb_path}'); f = pcbnew.ZONE_FILLER(b); f.Fill(b.Zones()); b.Save('{pcb_path}')"
    ], check=True)

    print(f"Generated PCB: {pcb_path} ({len(PLACEMENTS)} footprints, {len(tracks)} track segs, {len(vias)} vias, {len(unrouted)} unrouted)")
    if unrouted:
        for u in unrouted:
            print("  UNROUTED:", u)

    drc_path = os.path.join(REV1_DIR, "drc.rpt")
    subprocess.run([
        "kicad-cli", "pcb", "drc", "--schematic-parity", "--severity-all",
        "-o", drc_path, pcb_path
    ], check=False)

    svg_path = os.path.join(REV1_DIR, f"{PRJ}-pcb.svg")
    subprocess.run([
        "kicad-cli", "pcb", "export", "svg",
        "--page-size-mode", "2", "--exclude-drawing-sheet",
        "-l", "F.Cu,B.Cu,F.SilkS,Edge.Cuts",
        "-o", svg_path, pcb_path
    ], check=True)
    _crop_pcb_svg(svg_path)

    with open(drc_path, "r", encoding="utf-8") as f:
        drc_txt = f.read()
    counts = {}
    for m in re.finditer(r'^\[([a-z_]+)\]', drc_txt, re.M):
        counts[m.group(1)] = counts.get(m.group(1), 0) + 1
    print("DRC summary:", counts)


def _crop_pcb_svg(svg_path, margin_mm=2.0, target_height_px=1000):
    with open(svg_path, "r", encoding="utf-8") as f:
        txt = f.read()
    xs, ys = [], []
    for m in re.finditer(r'[ML]\s*([0-9.\-]+)[,\s]+([0-9.\-]+)', txt):
        xs.append(float(m.group(1)))
        ys.append(float(m.group(2)))
    for m in re.finditer(r'cx="([0-9.\-]+)"\s+cy="([0-9.\-]+)"', txt):
        xs.append(float(m.group(1)))
        ys.append(float(m.group(2)))
    if not xs or not ys:
        return
    min_x, max_x = min(xs) - margin_mm, max(xs) + margin_mm
    min_y, max_y = min(ys) - margin_mm, max(ys) + margin_mm
    w_mm, h_mm = max_x - min_x, max_y - min_y
    w_px = round(target_height_px * w_mm / h_mm)
    txt = re.sub(
        r'width="[^"]+"\s+height="[^"]+"\s+viewBox="[^"]+"',
        f'width="{w_px}" height="{target_height_px}" viewBox="{min_x:.2f} {min_y:.2f} {w_mm:.2f} {h_mm:.2f}"',
        txt,
        count=1,
    )
    with open(svg_path, "w", encoding="utf-8") as f:
        f.write(txt)


if __name__ == "__main__":
    build_pcb()
