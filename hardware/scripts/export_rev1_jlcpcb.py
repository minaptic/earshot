#!/usr/bin/env python3
"""
Export JLCPCB fabrication & SMD assembly package for EarShot Rev 1.0 PCB:
  - hardware/rev1/jlcpcb/earshot-rev1-gerbers.zip (Gerbers + Excellon Drill)
  - hardware/rev1/jlcpcb/earshot-rev1-bom.csv     (JLCPCB BOM, generated from netlist + PCB)
  - hardware/rev1/jlcpcb/earshot-rev1-cpl.csv     (JLCPCB Pick-and-Place)

Strictly asserts 1:1 (ref, value, footprint) parity across netlist <-> PCB <-> CPL <-> BOM.
"""

import os
import re
import csv
import zipfile
import subprocess
from collections import defaultdict
import pcbnew

# Unpopulated 1.27 mm recovery header excluded from JLCPCB PCBA
EXCLUDE_FROM_PCBA = {"J2"}

# Verified LCSC Part Numbers keyed strictly by (Value, Footprint) — BOM is built from PCB/netlist!
LCSC_MAP = {
    ("ESP32-C6-MINI-1-N4", "ESP32-C6-MINI-1"): "C5736265",
    ("ICS-43434", "InvenSense_ICS-43434-6_3.5x2.65mm"): "C5656610",
    ("AP2112K-3.3TRG1", "SOT-23-5"): "C51118",
    ("USBLC6-2SC6", "SOT-23-6"): "C7519",
    ("SN74LV1T125DBVR", "SOT-23-5"): "C473338",
    ("TYPE-C-31-M-12", "USB_C_Receptacle_HRO_TYPE-C-31-M-12"): "C165948",
    ("SKC6812RGBW-WS", "LED_SKC6812RGBW_5050_BottomPad"): "C5378724",
    ("1N5819WS", "D_SOD-323"): "C191023",
    ("MLT-8530", "Buzzer_MLT-8530_8.5x8.5mm"): "C94599",
    ("AO3400A", "SOT-23"): "C20917",
    ("TS-1187A", "SW_Push_1P1T_XKB_TS-1187A"): "C318884",
    ("100nF", "C_0603_1608Metric"): "C14663",
    ("1uF", "C_0603_1608Metric"): "C15849",
    ("10uF", "C_0603_1608Metric"): "C19702",
    ("330", "R_0603_1608Metric"): "C23138",
    ("1k", "R_0603_1608Metric"): "C21190",
    ("5.1k", "R_0603_1608Metric"): "C23186",
    ("10k", "R_0603_1608Metric"): "C25804",
    ("100k", "R_0603_1608Metric"): "C25803",
}

# PilotLight-verified JLCPCB CPL rotation offsets (always confirm polarized parts in JLCPCB 2D/3D preview!)
# Note: Buzzer_MLT-8530_8.5x8.5mm matches Huaneng MLT-8530 datasheet p.4 (pads 1/2 left, sound port right) at 0 deg.
ROT_FIX = {
    "SOT-23": 180,
    "SOT-23-5": -90,
    "SOT-23-6": -90,
    "LED_SKC6812RGBW_5050_BottomPad": 180,
}


def parse_netlist_components(net_path):
    with open(net_path, "r", encoding="utf-8") as f:
        text = f.read()
    comps = {}
    for m in re.finditer(
        r'\(comp \(ref "([^"]+)"\)\s*\(value "([^"]+)"\)\s*\(footprint "([^"]+)"\)',
        text,
    ):
        ref, val, fp_full = m.group(1), m.group(2), m.group(3)
        fp_name = fp_full.split(":", 1)[-1]
        comps[ref] = (val, fp_name)
    return comps


def ref_sort_key(ref):
    m = re.match(r'^([A-Za-z]+)(\d+)$', ref)
    return (m.group(1), int(m.group(2))) if m else (ref, 0)


def main():
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    rev1_dir = os.path.join(base_dir, "rev1")
    prj = "earshot-rev1"
    pcb_path = os.path.join(rev1_dir, f"{prj}.kicad_pcb")
    net_path = os.path.join(rev1_dir, f"{prj}.net")
    out_dir = os.path.join(rev1_dir, "jlcpcb")
    gerb_dir = os.path.join(out_dir, "gerbers")
    os.makedirs(gerb_dir, exist_ok=True)

    # 1. Export Gerbers + Excellon Drill
    subprocess.run(
        [
            "kicad-cli", "pcb", "export", "gerbers",
            "-l", "F.Cu,B.Cu,F.Paste,B.Paste,F.SilkS,B.SilkS,F.Mask,B.Mask,Edge.Cuts",
            "-o", gerb_dir + "/",
            pcb_path,
        ],
        check=True,
    )
    subprocess.run(
        [
            "kicad-cli", "pcb", "export", "drill",
            "--format", "excellon",
            "--drill-origin", "absolute",
            "-o", gerb_dir + "/",
            pcb_path,
        ],
        check=True,
    )

    zip_path = os.path.join(out_dir, f"{prj}-gerbers.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for fn in sorted(os.listdir(gerb_dir)):
            zf.write(os.path.join(gerb_dir, fn), arcname=fn)
    print(f"Exported Gerbers ZIP: {zip_path} ({len(os.listdir(gerb_dir))} files)")

    # 2. Export CPL (Pick-and-Place)
    raw_pos = os.path.join(out_dir, f"{prj}-raw-pos.csv")
    subprocess.run(
        [
            "kicad-cli", "pcb", "export", "pos",
            "--format", "csv",
            "--units", "mm",
            "--side", "front",
            "-o", raw_pos,
            pcb_path,
        ],
        check=True,
    )

    cpl_map = {}
    cpl_path = os.path.join(out_dir, f"{prj}-cpl.csv")
    with open(raw_pos, "r", encoding="utf-8") as fin, open(cpl_path, "w", newline="", encoding="utf-8") as fout:
        reader = csv.DictReader(fin)
        writer = csv.writer(fout)
        writer.writerow(["Designator", "Val", "Package", "Mid X", "Mid Y", "Rotation", "Layer"])
        for row in reader:
            ref = row["Ref"]
            if ref in EXCLUDE_FROM_PCBA:
                continue
            cpl_map[ref] = (row["Val"], row["Package"])
            rot = (float(row["Rot"]) + ROT_FIX.get(row["Package"], 0)) % 360
            writer.writerow([
                ref,
                row["Val"],
                row["Package"],
                f'{float(row["PosX"]):.4f}mm',
                f'{float(row["PosY"]):.4f}mm',
                f"{rot:.6f}",
                "Top",
            ])
    print(f"Exported JLCPCB CPL: {cpl_path} ({len(cpl_map)} parts)")

    # 3. Build BOM directly from Netlist + PCB (never hardcoded designators!)
    net_comps = parse_netlist_components(net_path)
    board = pcbnew.LoadBoard(pcb_path)
    pcb_map = {}
    for fp in board.GetFootprints():
        ref = fp.GetReference()
        if ref in EXCLUDE_FROM_PCBA:
            continue
        pcb_map[ref] = (fp.GetValue(), str(fp.GetFPID().GetLibItemName()))

    net_pop = {r: v for r, v in net_comps.items() if r not in EXCLUDE_FROM_PCBA}
    assert net_pop == pcb_map == cpl_map, (
        f"Parity mismatch!\n  net-pcb={set(net_pop.items()) ^ set(pcb_map.items())}\n"
        f"  pcb-cpl={set(pcb_map.items()) ^ set(cpl_map.items())}"
    )

    grouped = defaultdict(list)
    for ref in sorted(pcb_map.keys(), key=ref_sort_key):
        val, fp_name = pcb_map[ref]
        if (val, fp_name) not in LCSC_MAP:
            raise KeyError(f"Missing LCSC_MAP entry for {ref}: ({val!r}, {fp_name!r})")
        grouped[(val, fp_name, LCSC_MAP[(val, fp_name)])].append(ref)

    bom_map = {}
    bom_path = os.path.join(out_dir, f"{prj}-bom.csv")
    with open(bom_path, "w", newline="", encoding="utf-8") as fout:
        writer = csv.writer(fout)
        writer.writerow(["Comment", "Designator", "Footprint", "LCSC Part #"])
        for (val, fp_name, lcsc), refs in sorted(grouped.items(), key=lambda kv: ref_sort_key(kv[1][0])):
            for r in refs:
                bom_map[r] = (val, fp_name)
            writer.writerow([val, ",".join(refs), fp_name, lcsc])
    print(f"Exported JLCPCB BOM: {bom_path} ({len(grouped)} line items, {len(bom_map)} parts)")

    assert bom_map == pcb_map == net_pop == cpl_map, "BOM value/footprint parity failed!"
    print(f"STRICT PARITY OK: Netlist == PCB == CPL == BOM ({len(bom_map)} populated SMT parts, exact (ref, value, footprint) match; excluded={sorted(EXCLUDE_FROM_PCBA)})")


if __name__ == "__main__":
    main()
