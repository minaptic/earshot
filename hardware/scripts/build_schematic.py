#!/usr/bin/env python3
"""
KiCad 9 Schematic & Project Generator for EarShot (ESP32-C6 Acoustic Bridge).
Generates earshot.kicad_sch on a strict 1.27mm/2.54mm grid, runs ERC, and exports PDF/SVG.
"""

import os
import subprocess
import uuid

OUT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "schematic"))
os.makedirs(OUT_DIR, exist_ok=True)


def uid():
    return str(uuid.uuid4())


def get_sym(lib_name, sym_name):
    lib_path = f"/usr/share/kicad/symbols/{lib_name}.kicad_sym"
    with open(lib_path, "r", encoding="utf-8") as f:
        text = f.read()
    target = f'(symbol "{sym_name}"'
    idx = text.find(target)
    if idx == -1:
        raise ValueError(f"Symbol {sym_name} not found in {lib_name}")
    depth = 0
    for i in range(idx, len(text)):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return text[idx : i + 1].replace(
                    f'(symbol "{sym_name}"', f'(symbol "{lib_name}:{sym_name}"', 1
                )
    raise ValueError(f"Parse error for {sym_name}")


def make_xiao_sym():
    return """\
\t\t(symbol "earshot:XIAO_ESP32C6"
\t\t\t(pin_names (offset 1.016))
\t\t\t(in_bom yes)
\t\t\t(on_board yes)
\t\t\t(property "Reference" "U" (at 0 15.24 0) (effects (font (size 1.27 1.27))))
\t\t\t(property "Value" "XIAO_ESP32C6" (at 0 -15.24 0) (effects (font (size 1.27 1.27))))
\t\t\t(symbol "XIAO_ESP32C6_0_1"
\t\t\t\t(rectangle (start -15.24 12.7) (end 15.24 -12.7)
\t\t\t\t\t(stroke (width 0.254) (type solid))
\t\t\t\t\t(fill (type background))
\t\t\t\t)
\t\t\t)
\t\t\t(symbol "XIAO_ESP32C6_1_1"
\t\t\t\t(pin bidirectional line (at -17.78 10.16 0) (length 2.54) (name "D0/GPIO0_BCLK" (effects (font (size 1.016 1.016)))) (number "1" (effects (font (size 1.016 1.016)))))
\t\t\t\t(pin bidirectional line (at -17.78 5.08 0) (length 2.54) (name "D1/GPIO1_WS" (effects (font (size 1.016 1.016)))) (number "2" (effects (font (size 1.016 1.016)))))
\t\t\t\t(pin bidirectional line (at -17.78 0 0) (length 2.54) (name "D2/GPIO2_SD" (effects (font (size 1.016 1.016)))) (number "3" (effects (font (size 1.016 1.016)))))
\t\t\t\t(pin bidirectional line (at -17.78 -5.08 0) (length 2.54) (name "D3/GPIO21_RGB" (effects (font (size 1.016 1.016)))) (number "4" (effects (font (size 1.016 1.016)))))
\t\t\t\t(pin power_out line (at 17.78 10.16 180) (length 2.54) (name "3V3" (effects (font (size 1.016 1.016)))) (number "12" (effects (font (size 1.016 1.016)))))
\t\t\t\t(pin power_in line (at 17.78 5.08 180) (length 2.54) (name "GND" (effects (font (size 1.016 1.016)))) (number "13" (effects (font (size 1.016 1.016)))))
\t\t\t\t(pin bidirectional line (at 17.78 -5.08 180) (length 2.54) (name "D8/GPIO19_BTN" (effects (font (size 1.016 1.016)))) (number "9" (effects (font (size 1.016 1.016)))))
\t\t\t\t(pin bidirectional line (at 17.78 -10.16 180) (length 2.54) (name "D9/GPIO20_BZ" (effects (font (size 1.016 1.016)))) (number "10" (effects (font (size 1.016 1.016)))))
\t\t\t)
\t\t)"""


def make_inmp441_sym():
    return """\
\t\t(symbol "earshot:INMP441_MOD"
\t\t\t(pin_names (offset 1.016))
\t\t\t(in_bom yes)
\t\t\t(on_board yes)
\t\t\t(property "Reference" "MK" (at 0 12.7 0) (effects (font (size 1.27 1.27))))
\t\t\t(property "Value" "INMP441_I2S" (at 0 -12.7 0) (effects (font (size 1.27 1.27))))
\t\t\t(symbol "INMP441_MOD_0_1"
\t\t\t\t(rectangle (start -10.16 10.16) (end 10.16 -10.16)
\t\t\t\t\t(stroke (width 0.254) (type solid))
\t\t\t\t\t(fill (type background))
\t\t\t\t)
\t\t\t)
\t\t\t(symbol "INMP441_MOD_1_1"
\t\t\t\t(pin power_in line (at -12.7 7.62 0) (length 2.54) (name "VDD" (effects (font (size 1.016 1.016)))) (number "1" (effects (font (size 1.016 1.016)))))
\t\t\t\t(pin power_in line (at -12.7 2.54 0) (length 2.54) (name "GND" (effects (font (size 1.016 1.016)))) (number "2" (effects (font (size 1.016 1.016)))))
\t\t\t\t(pin input line (at -12.7 -2.54 0) (length 2.54) (name "L/R" (effects (font (size 1.016 1.016)))) (number "3" (effects (font (size 1.016 1.016)))))
\t\t\t\t(pin input line (at 12.7 7.62 180) (length 2.54) (name "SCK" (effects (font (size 1.016 1.016)))) (number "4" (effects (font (size 1.016 1.016)))))
\t\t\t\t(pin input line (at 12.7 2.54 180) (length 2.54) (name "WS" (effects (font (size 1.016 1.016)))) (number "5" (effects (font (size 1.016 1.016)))))
\t\t\t\t(pin output line (at 12.7 -2.54 180) (length 2.54) (name "SD" (effects (font (size 1.016 1.016)))) (number "6" (effects (font (size 1.016 1.016)))))
\t\t\t)
\t\t)"""


def wire(x1, y1, x2, y2):
    return f'\t(wire (pts (xy {x1:.2f} {y1:.2f}) (xy {x2:.2f} {y2:.2f})) (stroke (width 0) (type default)) (uuid "{uid()}"))'


def label(name, x, y, angle=0):
    return f'\t(label "{name}" (at {x:.2f} {y:.2f} {angle}) (fields_autoplaced yes) (effects (font (size 1.27 1.27)) (justify left bottom)) (uuid "{uid()}"))'


def comp(lib_id, ref, val, x, y, angle=0, pins=()):
    pin_txt = "\n".join(f'\t\t(pin "{p}" (uuid "{uid()}"))' for p in pins)
    return f"""\t(symbol (lib_id "{lib_id}") (at {x:.2f} {y:.2f} {angle}) (unit 1)
\t\t(in_bom yes) (on_board yes) (dnp no) (fields_autoplaced yes)
\t\t(uuid "{uid()}")
\t\t(property "Reference" "{ref}" (at {x:.2f} {y - 3:.2f} 0) (effects (font (size 1.27 1.27))))
\t\t(property "Value" "{val}" (at {x:.2f} {y + 3:.2f} 0) (effects (font (size 1.27 1.27))))
{pin_txt}
\t)"""


def pwr_sym(lib_id, ref, val, x, y):
    return comp(lib_id, ref, val, x, y, 0, ("1",))


def build():
    lib_syms = "\n".join([
        make_xiao_sym(),
        make_inmp441_sym(),
        get_sym("Device", "C"),
        get_sym("Switch", "SW_Push"),
        get_sym("Device", "Buzzer"),
        get_sym("Connector_Generic", "Conn_01x03"),
        get_sym("power", "+3V3"),
        get_sym("power", "GND"),
        get_sym("power", "PWR_FLAG"),
    ])

    items = []
    # U1: XIAO ESP32-C6 at (152.4, 101.6) — exact 2.54mm grid
    ux, uy = 152.4, 101.6
    items.append(comp("earshot:XIAO_ESP32C6", "U1", "XIAO_ESP32C6", ux, uy, 0,
                      ("1", "2", "3", "4", "9", "10", "12", "13")))
    # Power rails on U1 right (sym_y = 10.16 -> sch_y = 91.44; sym_y = 5.08 -> sch_y = 96.52)
    items.append(wire(ux + 17.78, uy - 10.16, ux + 27.94, uy - 10.16))
    items.append(pwr_sym("power:+3V3", "#PWR01", "+3V3", ux + 27.94, uy - 10.16))
    items.append(wire(ux + 17.78, uy - 5.08, ux + 27.94, uy - 5.08))
    items.append(pwr_sym("power:GND", "#PWR02", "GND", ux + 27.94, uy - 5.08))
    items.append(pwr_sym("power:PWR_FLAG", "#FLG02", "PWR_FLAG", ux + 27.94, uy - 5.08))

    # I2S + LED Labels on U1 left
    for dy, lbl in [(-10.16, "I2S_BCLK"), (-5.08, "I2S_WS"), (0.0, "I2S_SD"), (5.08, "LED_DATA")]:
        items.append(wire(ux - 17.78, uy + dy, ux - 27.94, uy + dy))
        items.append(label(lbl, ux - 27.94, uy + dy))

    # Button & Buzzer Labels on U1 right
    items.append(wire(ux + 17.78, uy + 5.08, ux + 27.94, uy + 5.08))
    items.append(label("BTN_LEARN", ux + 27.94, uy + 5.08))
    items.append(wire(ux + 17.78, uy + 10.16, ux + 27.94, uy + 10.16))
    items.append(label("BUZZER_PWM", ux + 27.94, uy + 10.16))

    # MK1: INMP441 I2S Mic at (71.12, 101.6)
    mx, my = 71.12, 101.6
    items.append(comp("earshot:INMP441_MOD", "MK1", "INMP441_I2S", mx, my, 0,
                      ("1", "2", "3", "4", "5", "6")))
    items.append(wire(mx - 12.7, my - 7.62, mx - 20.32, my - 7.62))
    items.append(pwr_sym("power:+3V3", "#PWR03", "+3V3", mx - 20.32, my - 7.62))
    items.append(wire(mx - 12.7, my - 2.54, mx - 20.32, my - 2.54))
    items.append(wire(mx - 12.7, my + 2.54, mx - 20.32, my + 2.54))
    items.append(wire(mx - 20.32, my - 2.54, mx - 20.32, my + 2.54))
    items.append(pwr_sym("power:GND", "#PWR04", "GND", mx - 20.32, my + 2.54))
    for dy, lbl in [(-7.62, "I2S_BCLK"), (-2.54, "I2S_WS"), (2.54, "I2S_SD")]:
        items.append(wire(mx + 12.7, my + dy, mx + 20.32, my + dy))
        items.append(label(lbl, mx + 20.32, my + dy))

    # J1: Status RGB Puck Header at (71.12, 144.78)
    jx, jy = 71.12, 144.78
    items.append(comp("Connector_Generic:Conn_01x03", "J1", "SK6812_RGBW", jx, jy, 0, ("1", "2", "3")))
    items.append(wire(jx - 5.08, jy - 2.54, jx - 12.7, jy - 2.54))
    items.append(pwr_sym("power:+3V3", "#PWR05", "+3V3", jx - 12.7, jy - 2.54))
    items.append(wire(jx - 5.08, jy, jx - 12.7, jy))
    items.append(label("LED_DATA", jx - 12.7, jy))
    items.append(wire(jx - 5.08, jy + 2.54, jx - 12.7, jy + 2.54))
    items.append(pwr_sym("power:GND", "#PWR06", "GND", jx - 12.7, jy + 2.54))

    # SW1: Tactile Learn/Reset Button at (215.9, 96.52)
    sx, sy = 215.9, 96.52
    items.append(comp("Switch:SW_Push", "SW1", "LEARN_BTN", sx, sy, 0, ("1", "2")))
    items.append(wire(sx - 5.08, sy, sx - 12.7, sy))
    items.append(label("BTN_LEARN", sx - 12.7, sy))
    items.append(wire(sx + 5.08, sy, sx + 12.7, sy))
    items.append(pwr_sym("power:GND", "#PWR07", "GND", sx + 12.7, sy))

    # BZ1: Optional Piezo Buzzer at (215.9, 119.38)
    bx, by = 215.9, 119.38
    items.append(comp("Device:Buzzer", "BZ1", "PIEZO_5V", bx, by, 0, ("1", "2")))
    items.append(wire(bx - 2.54, by - 2.54, bx - 10.16, by - 2.54))
    items.append(label("BUZZER_PWM", bx - 10.16, by - 2.54))
    items.append(wire(bx - 2.54, by + 2.54, bx - 10.16, by + 2.54))
    items.append(pwr_sym("power:GND", "#PWR08", "GND", bx - 10.16, by + 2.54))

    # C1: 10uF Bulk Decoupling at (215.9, 144.78)
    cx, cy = 215.9, 144.78
    items.append(comp("Device:C", "C1", "10uF", cx, cy, 0, ("1", "2")))
    items.append(wire(cx, cy - 3.81, cx, cy - 7.62))
    items.append(pwr_sym("power:+3V3", "#PWR09", "+3V3", cx, cy - 7.62))
    items.append(wire(cx, cy + 3.81, cx, cy + 7.62))
    items.append(pwr_sym("power:GND", "#PWR10", "GND", cx, cy + 7.62))

    sch = f"""(kicad_sch
\t(version 20250114)
\t(generator "earshot_build_schematic")
\t(generator_version "9.0")
\t(uuid "{uid()}")
\t(paper "A4")
\t(title_block
\t\t(title "EarShot Acoustic Bridge (Rev 0.1)")
\t\t(rev "0.1")
\t\t(company "DIY")
\t)
\t(lib_symbols
{lib_syms}
\t)
{chr(10).join(items)}
\t(sheet_instances
\t\t(path "/" (page "1"))
\t)
)
"""
    sch_path = os.path.join(OUT_DIR, "earshot.kicad_sch")
    with open(sch_path, "w", encoding="utf-8") as f:
        f.write(sch)

    subprocess.run(["kicad-cli", "sch", "export", "pdf", "-o", os.path.join(OUT_DIR, "earshot.pdf"), sch_path], check=True)
    subprocess.run(["kicad-cli", "sch", "export", "svg", "-o", OUT_DIR, sch_path], check=True)
    res = subprocess.run(["kicad-cli", "sch", "erc", "--exit-code-violations", "-o", os.path.join(OUT_DIR, "erc.rpt"), sch_path], check=False)
    print(f"ERC exit code: {res.returncode}")


if __name__ == "__main__":
    build()
