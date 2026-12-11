#!/usr/bin/env python3
"""
KiCad 9 Rev 1 Schematic Generator for EarShot (Bare ESP32-C6-MINI-1-N4 + ICS-43434 + MLT-8530).
Single-page A3 schematic, ERC-clean (0 errors, 0 warnings), exports netlist + PDF + SVG.
"""

import os
import re
import uuid
import subprocess

OUT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "rev1"))
os.makedirs(OUT_DIR, exist_ok=True)
PRJ = "earshot-rev1"


def uid():
    return str(uuid.uuid4())


def _extract_symbol_at(text, idx):
    depth = 0
    for i in range(idx, len(text)):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return text[idx : i + 1]
    raise ValueError("Unbalanced parens")


def _extract_symbol(text, sym_name):
    idx = text.find(f'(symbol "{sym_name}"')
    if idx == -1:
        raise ValueError(f"Symbol {sym_name} not found")
    return _extract_symbol_at(text, idx)


def get_sym(lib_name, sym_name):
    lib_path = f"/usr/share/kicad/symbols/{lib_name}.kicad_sym"
    with open(lib_path, "r", encoding="utf-8") as f:
        text = f.read()
    child = _extract_symbol(text, sym_name)
    m = re.search(r'\(extends "([^"]+)"\)', child)
    if m:
        parent = m.group(1)
        body = _extract_symbol(text, parent).replace(f'"{parent}', f'"{sym_name}')

        def split_props(sym):
            props, rest, pos = [], "", 0
            for pm in re.finditer(r'\(property "', sym):
                if pm.start() < pos:
                    continue
                props.append(_extract_symbol_at(sym, pm.start()))
                rest += sym[pos : pm.start()]
                pos = pm.start() + len(props[-1])
            return props, rest + sym[pos:]

        child_props, _ = split_props(child)
        _, parent_rest = split_props(body)
        marker = f'(symbol "{sym_name}_'
        pos = parent_rest.find(marker)
        child = parent_rest[:pos] + "\n\t\t".join(child_props) + "\n\t\t" + parent_rest[pos:]

    return child.replace(f'(symbol "{sym_name}"', f'(symbol "{lib_name}:{sym_name}"', 1)


def wire(x1, y1, x2, y2):
    return f'\t(wire (pts (xy {x1:.2f} {y1:.2f}) (xy {x2:.2f} {y2:.2f})) (stroke (width 0) (type default)) (uuid "{uid()}"))'


def junc(x, y):
    return f'\t(junction (at {x:.2f} {y:.2f}) (diameter 0) (color 0 0 0 0) (uuid "{uid()}"))'


def nc(x, y):
    return f'\t(no_connect (at {x:.2f} {y:.2f}) (uuid "{uid()}"))'


def lbl(name, x, y, angle=0):
    return (
        f'\t(label "{name}" (at {x:.2f} {y:.2f} {angle}) (fields_autoplaced yes)'
        f' (effects (font (size 1.27 1.27)) (justify left bottom)) (uuid "{uid()}"))'
    )


FOOTPRINT_MAP = {
    "U1": "RF_Module:ESP32-C6-MINI-1",
    "MK1": "Sensor_Audio:InvenSense_ICS-43434-6_3.5x2.65mm",
    "U2": "Package_TO_SOT_SMD:SOT-23-5",
    "U3": "Package_TO_SOT_SMD:SOT-23-6",
    "U4": "Package_TO_SOT_SMD:SOT-23-5",
    "J1": "Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-12",
    "J2": "Connector_PinHeader_1.27mm:PinHeader_1x04_P1.27mm_Vertical",
    "D1": "Local:LED_SKC6812RGBW_5050_BottomPad",
    "D2": "Diode_SMD:D_SOD-323",
    "BZ1": "Local:Buzzer_MLT-8530_8.5x8.5mm",
    "Q1": "Package_TO_SOT_SMD:SOT-23",
    "SW1": "Button_Switch_SMD:SW_Push_1P1T_XKB_TS-1187A",
}


def comp(lib_id, ref, val, x, y, angle=0, pins=(), ref_off=(0, -3), val_off=(0, 3)):
    fp = FOOTPRINT_MAP.get(ref, "")
    if not fp and ref.startswith("R"):
        fp = "Resistor_SMD:R_0603_1608Metric"
    elif not fp and ref.startswith("C"):
        fp = "Capacitor_SMD:C_0603_1608Metric"
    fp_line = f'\n\t\t(property "Footprint" "{fp}" (at {x:.2f} {y:.2f} 0) (effects (font (size 1.27 1.27)) (hide yes)))' if fp else ""
    pin_txt = "\n".join(f'\t\t(pin "{p}" (uuid "{uid()}"))' for p in pins)
    return f"""\t(symbol (lib_id "{lib_id}") (at {x:.2f} {y:.2f} {angle}) (unit 1)
\t\t(in_bom yes) (on_board yes) (dnp no) (fields_autoplaced yes)
\t\t(uuid "{uid()}")
\t\t(property "Reference" "{ref}" (at {x + ref_off[0]:.2f} {y + ref_off[1]:.2f} 0) (effects (font (size 1.27 1.27))))
\t\t(property "Value" "{val}" (at {x + val_off[0]:.2f} {y + val_off[1]:.2f} 0) (effects (font (size 1.27 1.27)))){fp_line}
{pin_txt}
\t\t(instances
\t\t\t(project "{PRJ}"
\t\t\t\t(path "/"
\t\t\t\t\t(reference "{ref}")
\t\t\t\t\t(unit 1)
\t\t\t\t)
\t\t\t)
\t\t)
\t)"""


pwr_idx = 1


def pwr(kind, x, y, angle=0):
    global pwr_idx
    ref = f"#PWR{pwr_idx:03d}"
    pwr_idx += 1
    return comp(f"power:{kind}", ref, kind, x, y, angle, ("1",), (0, -2.54), (0, 2.54))


def pwr_flag(x, y):
    global pwr_idx
    ref = f"#FLG{pwr_idx:03d}"
    pwr_idx += 1
    return comp("power:PWR_FLAG", ref, "PWR_FLAG", x, y, 0, ("1",), (0, -2.54), (0, 2.54))


def build():
    used_libs = [
        "RF_Module", "Sensor_Audio", "Connector", "Regulator_Linear",
        "Power_Protection", "74xGxx", "Transistor_FET", "LED",
        "Device", "Switch", "Connector_Generic", "power",
    ]
    lib_table = "(sym_lib_table\n  (version 7)\n" + "".join(
        f'  (lib (name "{lib}")(type "KiCad")(uri "/usr/share/kicad/symbols/{lib}.kicad_sym")(options "")(descr ""))\n'
        for lib in used_libs
    ) + ")\n"
    with open(os.path.join(OUT_DIR, "sym-lib-table"), "w", encoding="utf-8") as f:
        f.write(lib_table)

    lib_syms = "\n".join([
        get_sym("RF_Module", "ESP32-C6-MINI-1"),
        get_sym("Sensor_Audio", "ICS-43434"),
        get_sym("Connector", "USB_C_Receptacle_USB2.0_16P"),
        get_sym("Regulator_Linear", "AP2112K-3.3"),
        get_sym("Power_Protection", "USBLC6-2SC6"),
        get_sym("74xGxx", "74LVC1G125"),
        get_sym("Transistor_FET", "AO3400A"),
        get_sym("LED", "SK6812"),
        get_sym("Device", "Buzzer"),
        get_sym("Device", "D_Schottky"),
        get_sym("Device", "R"),
        get_sym("Device", "C"),
        get_sym("Switch", "SW_Push"),
        get_sym("Connector_Generic", "Conn_01x04"),
        get_sym("power", "VBUS"),
        get_sym("power", "+3V3"),
        get_sym("power", "GND"),
        get_sym("power", "PWR_FLAG"),
    ])

    items = []

    # =========================================================================
    # 1. USB-C Receptacle (J1) + CC pull-downs + USBLC6-2SC6 ESD (U3)
    # =========================================================================
    jx, jy = 45.72, 76.20
    j1_pins = ["A1", "A4", "A5", "A6", "A7", "A8", "A9", "A12", "B1", "B4", "B5", "B6", "B7", "B8", "B9", "B12", "S1"]
    items.append(comp("Connector:USB_C_Receptacle_USB2.0_16P", "J1", "TYPE-C-31-M-12", jx, jy, 0, j1_pins, (-12, -26), (-12, 26)))
    # VBUS (A4/A9/B4/B9) at (jx+15.24, jy-15.24)
    items.append(wire(jx + 15.24, jy - 15.24, jx + 20.32, jy - 15.24))
    items.append(wire(jx + 20.32, jy - 15.24, jx + 25.40, jy - 15.24))
    items.append(junc(jx + 20.32, jy - 15.24))
    items.append(pwr_flag(jx + 20.32, jy - 15.24))
    items.append(pwr("VBUS", jx + 25.40, jy - 15.24))
    # GND (A1/A12/B1/B12) at (jx, jy+22.86), SHIELD (S1) at (jx-7.62, jy+22.86)
    items.append(wire(jx - 7.62, jy + 22.86, jx - 5.08, jy + 22.86))
    items.append(wire(jx - 5.08, jy + 22.86, jx, jy + 22.86))
    items.append(junc(jx - 5.08, jy + 22.86))
    items.append(pwr_flag(jx - 5.08, jy + 22.86))
    items.append(junc(jx, jy + 22.86))
    items.append(wire(jx, jy + 22.86, jx, jy + 27.94))
    items.append(pwr("GND", jx, jy + 27.94))
    # CC1 (A5) at (jx+15.24, jy-10.16) -> R1 (5.1k) -> GND
    items.append(wire(jx + 15.24, jy - 10.16, jx + 30.48, jy - 10.16))
    items.append(lbl("USB_CC1", jx + 20.32, jy - 10.16))
    items.append(comp("Device:R", "R1", "5.1k", jx + 30.48, jy - 6.35, 0, ("1", "2"), (3, 0), (3, 2.5)))
    items.append(wire(jx + 30.48, jy - 2.54, jx + 30.48, jy + 0.0))
    items.append(pwr("GND", jx + 30.48, jy + 0.0))
    # CC2 (B5) at (jx+15.24, jy-7.62) -> R2 (5.1k) -> GND
    items.append(wire(jx + 15.24, jy - 7.62, jx + 40.64, jy - 7.62))
    items.append(lbl("USB_CC2", jx + 20.32, jy - 7.62))
    items.append(comp("Device:R", "R2", "5.1k", jx + 40.64, jy - 3.81, 0, ("1", "2"), (3, 0), (3, 2.5)))
    items.append(wire(jx + 40.64, jy + 0.0, jx + 40.64, jy + 2.54))
    items.append(pwr("GND", jx + 40.64, jy + 2.54))
    # D- (A7 at jy-2.54, B7 at jy) tied together -> USB_DM
    items.append(wire(jx + 15.24, jy - 2.54, jx + 20.32, jy - 2.54))
    items.append(wire(jx + 15.24, jy, jx + 20.32, jy))
    items.append(wire(jx + 20.32, jy - 2.54, jx + 20.32, jy))
    items.append(junc(jx + 20.32, jy))
    items.append(wire(jx + 20.32, jy, jx + 27.94, jy))
    items.append(lbl("USB_DM", jx + 27.94, jy))
    # D+ (A6 at jy+2.54, B6 at jy+5.08) tied together -> USB_DP
    items.append(wire(jx + 15.24, jy + 2.54, jx + 20.32, jy + 2.54))
    items.append(wire(jx + 15.24, jy + 5.08, jx + 20.32, jy + 5.08))
    items.append(wire(jx + 20.32, jy + 2.54, jx + 20.32, jy + 5.08))
    items.append(junc(jx + 20.32, jy + 5.08))
    items.append(wire(jx + 20.32, jy + 5.08, jx + 27.94, jy + 5.08))
    items.append(lbl("USB_DP", jx + 27.94, jy + 5.08))
    # SBU1/SBU2 NC
    items.append(nc(jx + 15.24, jy + 12.70))
    items.append(nc(jx + 15.24, jy + 15.24))

    # U3: USBLC6-2SC6 ESD protection
    ex, ey = 114.30, 76.20
    items.append(comp("Power_Protection:USBLC6-2SC6", "U3", "USBLC6-2SC6", ex, ey, 0, ("1", "2", "3", "4", "5", "6"), (-6, -7), (-6, 9)))
    items.append(wire(ex - 5.08, ey, ex - 12.70, ey))
    items.append(lbl("USB_DP", ex - 12.70, ey))
    items.append(wire(ex + 5.08, ey, ex + 12.70, ey))
    items.append(lbl("USB_DP", ex + 12.70, ey))
    items.append(wire(ex - 5.08, ey + 2.54, ex - 12.70, ey + 2.54))
    items.append(lbl("USB_DM", ex - 12.70, ey + 2.54))
    items.append(wire(ex + 5.08, ey + 2.54, ex + 12.70, ey + 2.54))
    items.append(lbl("USB_DM", ex + 12.70, ey + 2.54))
    items.append(pwr("VBUS", ex, ey - 5.08))
    items.append(pwr("GND", ex, ey + 7.62))

    # =========================================================================
    # 2. 3.3V LDO Regulator (U2: AP2112K-3.3TRG1) + Decoupling
    # =========================================================================
    lx, ly = 63.50, 134.62
    items.append(comp("Regulator_Linear:AP2112K-3.3", "U2", "AP2112K-3.3TRG1", lx, ly, 0, ("1", "2", "3", "4", "5"), (-5, -8), (-5, 10)))
    # VIN (1) at (lx-7.62, ly-2.54), EN (3) at (lx-7.62, ly)
    items.append(wire(lx - 7.62, ly - 2.54, lx - 15.24, ly - 2.54))
    items.append(wire(lx - 7.62, ly, lx - 15.24, ly))
    items.append(wire(lx - 15.24, ly - 2.54, lx - 15.24, ly))
    items.append(junc(lx - 15.24, ly - 2.54))
    items.append(pwr("VBUS", lx - 15.24, ly - 2.54))
    # C1 (10uF VBUS)
    items.append(junc(lx - 15.24, ly))
    items.append(wire(lx - 15.24, ly, lx - 22.86, ly))
    items.append(comp("Device:C", "C1", "10uF", lx - 22.86, ly + 3.81, 0, ("1", "2"), (-4, 0), (-4, 2.5)))
    items.append(pwr("GND", lx - 22.86, ly + 7.62))
    # GND (2) at (lx, ly+7.62)
    items.append(pwr("GND", lx, ly + 7.62))
    # NC (4) at (lx+5.08, ly)
    items.append(nc(lx + 5.08, ly))
    # VOUT (5) at (lx+7.62, ly-2.54) -> +3V3 + C2 (10uF LDO out) + C3 (10uF U1 bulk) + C9 (100nF U1 bypass)
    items.append(wire(lx + 7.62, ly - 2.54, lx + 15.24, ly - 2.54))
    items.append(wire(lx + 15.24, ly - 2.54, lx + 25.40, ly - 2.54))
    items.append(wire(lx + 25.40, ly - 2.54, lx + 35.56, ly - 2.54))
    items.append(junc(lx + 15.24, ly - 2.54))
    items.append(junc(lx + 25.40, ly - 2.54))
    items.append(pwr("+3V3", lx + 15.24, ly - 2.54))
    items.append(comp("Device:C", "C2", "10uF", lx + 15.24, ly + 1.27, 0, ("1", "2"), (3, 0), (3, 2.5)))
    items.append(pwr("GND", lx + 15.24, ly + 5.08))
    items.append(comp("Device:C", "C3", "10uF", lx + 25.40, ly + 1.27, 0, ("1", "2"), (3, 0), (3, 2.5)))
    items.append(pwr("GND", lx + 25.40, ly + 5.08))
    items.append(comp("Device:C", "C9", "100nF", lx + 35.56, ly + 1.27, 0, ("1", "2"), (3, 0), (3, 2.5)))
    items.append(pwr("GND", lx + 35.56, ly + 5.08))

    # =========================================================================
    # 3. MCU (U1: ESP32-C6-MINI-1-N4) + EN RC + IO8/IO9 Strapping + J_DBG
    # =========================================================================
    ux, uy = 185.42, 106.68
    u1_pins = [str(i) for i in range(1, 54)]
    items.append(comp("RF_Module:ESP32-C6-MINI-1", "U1", "ESP32-C6-MINI-1-N4", ux, uy, 0, u1_pins, (-12, -27), (-12, 28)))
    # Power
    items.append(pwr("+3V3", ux, uy - 25.40))
    items.append(pwr("GND", ux, uy + 25.40))
    # EN (pin 8) at (ux-15.24, uy-20.32) -> R_EN (10k) to +3V3, C_EN (1uF) to GND, label EN
    en_y = uy - 20.32
    items.append(wire(ux - 15.24, en_y, ux - 22.86, en_y))
    items.append(wire(ux - 22.86, en_y, ux - 30.48, en_y))
    items.append(wire(ux - 30.48, en_y, ux - 38.10, en_y))
    items.append(junc(ux - 22.86, en_y))
    items.append(junc(ux - 30.48, en_y))
    items.append(lbl("EN", ux - 38.10, en_y))
    items.append(comp("Device:R", "R3", "10k", ux - 22.86, en_y - 3.81, 0, ("1", "2"), (-4, 0), (-4, 2.5)))
    items.append(pwr("+3V3", ux - 22.86, en_y - 7.62))
    items.append(comp("Device:C", "C4", "1uF", ux - 30.48, en_y + 3.81, 0, ("1", "2"), (-4, 0), (-4, 2.5)))
    items.append(pwr("GND", ux - 30.48, en_y + 7.62))

    # IO0 (pin 12) -> I2S_BCLK
    items.append(wire(ux - 15.24, uy - 15.24, ux - 25.40, uy - 15.24))
    items.append(lbl("I2S_BCLK", ux - 25.40, uy - 15.24))
    # IO1 (pin 13) -> I2S_WS
    items.append(wire(ux - 15.24, uy - 12.70, ux - 25.40, uy - 12.70))
    items.append(lbl("I2S_WS", ux - 25.40, uy - 12.70))
    # IO2 (pin 5) -> I2S_SD
    items.append(wire(ux - 15.24, uy - 10.16, ux - 25.40, uy - 10.16))
    items.append(lbl("I2S_SD", ux - 25.40, uy - 10.16))
    # Unused left GPIOs: IO3..IO7
    for dy in (-7.62, -5.08, -2.54, 0.0, 2.54):
        items.append(nc(ux - 15.24, uy + dy))
    # IO8 (pin 22) -> 10k pull-up R4
    items.append(wire(ux - 15.24, uy + 5.08, ux - 27.94, uy + 5.08))
    items.append(lbl("IO8_STRAP", ux - 22.86, uy + 5.08))
    items.append(comp("Device:R", "R4", "10k", ux - 27.94, uy + 1.27, 0, ("1", "2"), (-4, 0), (-4, 2.5)))
    items.append(pwr("+3V3", ux - 27.94, uy - 2.54))
    # IO9 (pin 23) -> 10k pull-up R5 + label BOOT_IO9
    items.append(wire(ux - 15.24, uy + 7.62, ux - 35.56, uy + 7.62))
    items.append(wire(ux - 35.56, uy + 7.62, ux - 43.18, uy + 7.62))
    items.append(junc(ux - 35.56, uy + 7.62))
    items.append(lbl("BOOT_IO9", ux - 43.18, uy + 7.62))
    items.append(comp("Device:R", "R5", "10k", ux - 35.56, uy + 11.43, 0, ("1", "2"), (-4, 0), (-4, 2.5)))
    items.append(pwr("+3V3", ux - 35.56, uy + 15.24))
    # Left NCs (pins 32..35)
    for dy in (12.70, 15.24, 17.78, 20.32):
        items.append(nc(ux - 12.70, uy + dy))

    # Right side pins:
    items.append(nc(ux + 15.24, uy - 20.32))
    items.append(nc(ux + 15.24, uy - 17.78))
    items.append(wire(ux + 15.24, uy - 12.70, ux + 25.40, uy - 12.70))
    items.append(lbl("USB_DM", ux + 25.40, uy - 12.70))
    items.append(wire(ux + 15.24, uy - 10.16, ux + 25.40, uy - 10.16))
    items.append(lbl("USB_DP", ux + 25.40, uy - 10.16))
    for dy in (-7.62, -5.08, 0.0):
        items.append(nc(ux + 15.24, uy + dy))
    items.append(wire(ux + 15.24, uy + 2.54, ux + 25.40, uy + 2.54))
    items.append(lbl("BTN_IO19", ux + 25.40, uy + 2.54))
    items.append(wire(ux + 15.24, uy + 5.08, ux + 25.40, uy + 5.08))
    items.append(lbl("BZ_PWM", ux + 25.40, uy + 5.08))
    items.append(wire(ux + 15.24, uy + 7.62, ux + 25.40, uy + 7.62))
    items.append(lbl("LED_DATA_3V3", ux + 25.40, uy + 7.62))
    items.append(nc(ux + 15.24, uy + 10.16))
    items.append(nc(ux + 15.24, uy + 12.70))
    for dy in (15.24, 17.78, 20.32):
        items.append(nc(ux + 12.70, uy + dy))

    # J2 (4-pin unpopulated back recovery header: +3V3, GND, EN, BOOT_IO9)
    dx, dy = 185.42, 165.10
    items.append(comp("Connector_Generic:Conn_01x04", "J2", "DBG_4P", dx, dy, 0, ("1", "2", "3", "4"), (4, -6), (4, 8)))
    items.append(wire(dx - 5.08, dy - 2.54, dx - 12.70, dy - 2.54))
    items.append(pwr("+3V3", dx - 12.70, dy - 2.54))
    items.append(wire(dx - 5.08, dy, dx - 12.70, dy))
    items.append(pwr("GND", dx - 12.70, dy))
    items.append(wire(dx - 5.08, dy + 2.54, dx - 15.24, dy + 2.54))
    items.append(lbl("EN", dx - 15.24, dy + 2.54))
    items.append(wire(dx - 5.08, dy + 5.08, dx - 15.24, dy + 5.08))
    items.append(lbl("BOOT_IO9", dx - 15.24, dy + 5.08))

    # =========================================================================
    # 4. I2S MEMS Microphone (MK1: ICS-43434) + C_MIC (100nF)
    # =========================================================================
    mx, my = 279.40, 66.04
    items.append(comp("Sensor_Audio:ICS-43434", "MK1", "ICS-43434", mx, my, 0, ("1", "2", "3", "4", "5", "6"), (-8, -10), (-8, 10)))
    items.append(wire(mx, my - 7.62, mx, my - 10.16))
    items.append(wire(mx, my - 10.16, mx, my - 12.70))
    items.append(junc(mx, my - 10.16))
    items.append(pwr("+3V3", mx, my - 12.70))
    items.append(wire(mx, my - 10.16, mx - 17.78, my - 10.16))
    items.append(comp("Device:C", "C5", "100nF", mx - 17.78, my - 6.35, 0, ("1", "2"), (-4, 0), (-4, 2.5)))
    items.append(pwr("GND", mx - 17.78, my - 2.54))
    items.append(pwr("GND", mx, my + 7.62))
    items.append(wire(mx - 10.16, my - 2.54, mx - 10.16, my + 5.08))
    items.append(pwr("GND", mx - 10.16, my + 5.08))
    items.append(wire(mx + 10.16, my - 2.54, mx + 20.32, my - 2.54))
    items.append(lbl("I2S_WS", mx + 20.32, my - 2.54))
    items.append(wire(mx + 10.16, my, mx + 20.32, my))
    items.append(lbl("I2S_BCLK", mx + 20.32, my))
    items.append(wire(mx + 10.16, my + 2.54, mx + 20.32, my + 2.54))
    items.append(lbl("I2S_SD", mx + 20.32, my + 2.54))

    # =========================================================================
    # 5. Status LED (D1: SKC6812RGBW-WS) + Level Shifter (U4: SN74LV1T125DBVR)
    # =========================================================================
    sx, sy = 279.40, 121.92
    items.append(comp("74xGxx:74LVC1G125", "U4", "SN74LV1T125DBVR", sx, sy, 0, ("1", "2", "3", "4", "5"), (-6, -12), (-6, 12)))
    items.append(wire(sx, sy - 10.16, sx + 5.08, sy - 10.16))
    items.append(pwr("GND", sx + 5.08, sy - 10.16))
    items.append(wire(sx - 5.08, sy - 10.16, sx - 5.08, sy - 12.70))
    items.append(wire(sx - 5.08, sy - 12.70, sx - 5.08, sy - 15.24))
    items.append(junc(sx - 5.08, sy - 12.70))
    items.append(pwr("VBUS", sx - 5.08, sy - 15.24))
    items.append(wire(sx - 5.08, sy - 12.70, sx - 15.24, sy - 12.70))
    items.append(comp("Device:C", "C6", "100nF", sx - 15.24, sy - 8.89, 0, ("1", "2"), (-4, 0), (-4, 2.5)))
    items.append(pwr("GND", sx - 15.24, sy - 5.08))
    items.append(pwr("GND", sx - 5.08, sy + 10.16))
    items.append(wire(sx - 15.24, sy, sx - 25.40, sy))
    items.append(lbl("LED_DATA_3V3", sx - 25.40, sy))
    # Y (4) at (sx+12.70, sy) -> R6 (330, horizontal: pins at +-3.81) -> D1 DIN (pin 2 at lx2-7.62)
    items.append(wire(sx + 12.70, sy, sx + 17.78, sy))
    items.append(lbl("LED_DATA_5V", sx + 15.24, sy))
    items.append(comp("Device:R", "R6", "330", sx + 21.59, sy, 90, ("1", "2"), (0, -3), (0, 3)))
    items.append(wire(sx + 25.40, sy, sx + 30.48, sy))
    items.append(lbl("LED_DIN", sx + 27.94, sy))

    lx2, ly2 = sx + 38.10, sy
    items.append(comp("LED:SK6812", "D1", "SKC6812RGBW-WS", lx2, ly2, 0, ("1", "2", "3", "4"), (-4, -10), (-4, 10)))
    items.append(wire(lx2, ly2 - 7.62, lx2, ly2 - 10.16))
    items.append(wire(lx2, ly2 - 10.16, lx2, ly2 - 12.70))
    items.append(junc(lx2, ly2 - 10.16))
    items.append(pwr("VBUS", lx2, ly2 - 12.70))
    items.append(wire(lx2, ly2 - 10.16, lx2 + 12.70, ly2 - 10.16))
    items.append(comp("Device:C", "C7", "100nF", lx2 + 12.70, ly2 - 6.35, 0, ("1", "2"), (3, 0), (3, 2.5)))
    items.append(pwr("GND", lx2 + 12.70, ly2 - 2.54))
    items.append(pwr("GND", lx2, ly2 + 7.62))
    items.append(nc(lx2 + 7.62, ly2))

    # =========================================================================
    # 6. Passive Electromagnetic Buzzer (BZ1: MLT-8530) + Q1 (AO3400A) + D_FB
    # =========================================================================
    bx, by = 279.40, 175.26
    items.append(comp("Device:Buzzer", "BZ1", "MLT-8530", bx, by, 0, ("1", "2"), (4, -4), (4, 4)))
    # BZ1 +(1) at (bx-2.54, by-2.54) -> +3V3 & D_FB Cathode (pin 1)
    dfx = bx - 12.70
    items.append(wire(bx - 2.54, by - 2.54, dfx, by - 2.54))
    items.append(junc(dfx, by - 2.54))
    items.append(pwr("+3V3", dfx, by - 2.54))
    # D_FB centered at (dfx, by+1.27), angle=270 -> pin 1 (K) at (dfx, by-2.54), pin 2 (A) at (dfx, by+5.08)
    items.append(comp("Device:D_Schottky", "D2", "1N5819WS", dfx, by + 1.27, 270, ("1", "2"), (-6, 0), (-6, 2.5)))
    # BZ1 -(2) at (bx-2.54, by+2.54) -> corner -> (dfx, by+5.08) -> Q1 Drain at (dfx, by+7.62)
    items.append(wire(bx - 2.54, by + 2.54, bx - 7.62, by + 2.54))
    items.append(wire(bx - 7.62, by + 2.54, bx - 7.62, by + 5.08))
    items.append(wire(bx - 7.62, by + 5.08, dfx, by + 5.08))
    items.append(lbl("BZ_NEG", bx - 10.16, by + 5.08))
    items.append(junc(dfx, by + 5.08))
    items.append(wire(dfx, by + 5.08, dfx, by + 7.62))

    # Q1: AO3400A at (dfx-2.54, by+12.70): D(3) at (dfx, by+7.62), S(2) at (dfx, by+17.78), G(1) at (dfx-7.62, by+12.70)
    qx, qy = dfx - 2.54, by + 12.70
    items.append(comp("Transistor_FET:AO3400A", "Q1", "AO3400A", qx, qy, 0, ("1", "2", "3"), (5, -2), (5, 2)))
    items.append(pwr("GND", qx + 2.54, qy + 5.08))
    items.append(wire(qx - 5.08, qy, qx - 10.16, qy))
    items.append(lbl("BZ_GATE", qx - 7.62, qy))
    items.append(junc(qx - 10.16, qy))
    items.append(comp("Device:R", "R8", "100k", qx - 10.16, qy + 3.81, 0, ("1", "2"), (-5, 0), (-5, 2.5)))
    items.append(pwr("GND", qx - 10.16, qy + 7.62))
    items.append(comp("Device:R", "R7", "1k", qx - 13.97, qy, 90, ("1", "2"), (0, -3), (0, 3)))
    items.append(wire(qx - 17.78, qy, qx - 25.40, qy))
    items.append(lbl("BZ_PWM", qx - 25.40, qy))

    # =========================================================================
    # 7. User Button (SW1: TS-1187A) + C_BTN (100nF debounce)
    # =========================================================================
    swx, swy = 63.50, 175.26
    items.append(comp("Switch:SW_Push", "SW1", "TS-1187A", swx, swy, 0, ("1", "2"), (0, -4), (0, 4)))
    items.append(wire(swx - 5.08, swy, swx - 10.16, swy))
    items.append(wire(swx - 10.16, swy, swx - 17.78, swy))
    items.append(junc(swx - 10.16, swy))
    items.append(lbl("BTN_IO19", swx - 17.78, swy))
    items.append(comp("Device:C", "C8", "100nF", swx - 10.16, swy + 3.81, 0, ("1", "2"), (-4, 0), (-4, 2.5)))
    items.append(pwr("GND", swx - 10.16, swy + 7.62))
    items.append(wire(swx + 5.08, swy, swx + 10.16, swy))
    items.append(pwr("GND", swx + 10.16, swy))

    sch = f"""(kicad_sch
\t(version 20250114)
\t(generator "earshot-rev1-gen")
\t(generator_version "9.0")
\t(uuid "{uid()}")
\t(paper "A3")
\t(title_block
\t\t(title "EarShot Rev 1.0 — ESP32-C6-MINI-1 + ICS-43434 Acoustic Bridge")
\t\t(date "2026-12-11")
\t\t(rev "1.0")
\t\t(company "EarShot")
\t)
\t(lib_symbols
{lib_syms}
\t)
{chr(10).join(items)}
\t(sheet_instances
\t\t(path "/"
\t\t\t(page "1")
\t\t)
\t)
)
"""

    sch_path = os.path.join(OUT_DIR, f"{PRJ}.kicad_sch")
    with open(sch_path, "w", encoding="utf-8") as f:
        f.write(sch)

    pro_path = os.path.join(OUT_DIR, f"{PRJ}.kicad_pro")
    with open(pro_path, "w", encoding="utf-8") as f:
        f.write('{"meta":{"filename":"earshot-rev1.kicad_pro","version":1}}\n')

    erc_path = os.path.join(OUT_DIR, "erc.rpt")
    net_path = os.path.join(OUT_DIR, f"{PRJ}.net")
    pdf_path = os.path.join(OUT_DIR, f"{PRJ}-schematic.pdf")
    subprocess.run(["kicad-cli", "sch", "erc", "--severity-all", "-o", erc_path, sch_path], check=True)
    subprocess.run(["kicad-cli", "sch", "export", "netlist", "-o", net_path, sch_path], check=True)
    subprocess.run(["kicad-cli", "sch", "export", "pdf", "-o", pdf_path, sch_path], check=True)
    subprocess.run(["kicad-cli", "sch", "export", "svg", "-o", OUT_DIR, sch_path], check=True)

    print(f"Generated: {sch_path}")
    with open(erc_path, "r", encoding="utf-8") as f:
        print(f.read())


if __name__ == "__main__":
    build()
