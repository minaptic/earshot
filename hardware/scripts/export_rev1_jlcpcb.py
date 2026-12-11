#!/usr/bin/env python3
"""
Export JLCPCB fabrication & SMD assembly package for EarShot Rev 1.0 PCB:
  - hardware/rev1/jlcpcb/earshot-rev1-gerbers.zip (Gerbers + Excellon Drill)
  - hardware/rev1/jlcpcb/earshot-rev1-bom.csv     (JLCPCB BOM)
  - hardware/rev1/jlcpcb/earshot-rev1-cpl.csv     (JLCPCB Pick-and-Place)
"""

import os
import csv
import zipfile
import subprocess
import pcbnew

# Unpopulated 1.27 mm recovery header excluded from JLCPCB PCBA
EXCLUDE_FROM_PCBA = {"J2"}

# Verified LCSC Part Numbers (all matched against LCSC/JLCPCB & PilotLight BOM)
BOM_SPEC = [
    ("ESP32-C6-MINI-1-N4", "U1", "ESP32-C6-MINI-1", "C5736265"),
    ("ICS-43434", "MK1", "InvenSense_ICS-43434-6_3.5x2.65mm", "C5656610"),
    ("AP2112K-3.3TRG1", "U2", "SOT-23-5", "C51118"),
    ("USBLC6-2SC6", "U3", "SOT-23-6", "C7519"),
    ("SN74LV1T125DBVR", "U4", "SOT-23-5", "C473338"),
    ("TYPE-C-31-M-12", "J1", "USB_C_Receptacle_HRO_TYPE-C-31-M-12", "C165948"),
    ("SKC6812RGBW-WS", "D1", "LED_SKC6812RGBW_5050_BottomPad", "C5378724"),
    ("1N5819WS", "D2", "D_SOD-323", "C191023"),
    ("MLT-8530", "BZ1", "MagneticBuzzer_CUI_CMT-8504-100-SMT", "C94599"),
    ("AO3400A", "Q1", "SOT-23", "C20917"),
    ("TS-1187A", "SW1", "SW_Push_1P1T_XKB_TS-1187A", "C318884"),
    ("100nF", "C5,C6,C7,C8", "C_0603_1608Metric", "C14663"),
    ("1uF", "C4", "C_0603_1608Metric", "C15849"),
    ("10uF", "C1,C2,C3", "C_0603_1608Metric", "C19702"),
    ("330", "R6", "R_0603_1608Metric", "C23138"),
    ("1k", "R7", "R_0603_1608Metric", "C21190"),
    ("5.1k", "R1,R2", "R_0603_1608Metric", "C23186"),
    ("10k", "R3,R4,R5", "R_0603_1608Metric", "C25804"),
    ("100k", "R8", "R_0603_1608Metric", "C25803"),
]

# PilotLight-verified JLCPCB CPL rotation offsets (always confirm polarized parts in JLCPCB 2D/3D preview!)
ROT_FIX = {
    "SOT-23": 180,
    "SOT-23-5": -90,
    "SOT-23-6": -90,
    "LED_SKC6812RGBW_5050_BottomPad": 180,
}


def main():
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    rev1_dir = os.path.join(base_dir, "rev1")
    prj = "earshot-rev1"
    pcb_path = os.path.join(rev1_dir, f"{prj}.kicad_pcb")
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

    cpl_refs = set()
    cpl_path = os.path.join(out_dir, f"{prj}-cpl.csv")
    with open(raw_pos, "r", encoding="utf-8") as fin, open(cpl_path, "w", newline="", encoding="utf-8") as fout:
        reader = csv.DictReader(fin)
        writer = csv.writer(fout)
        writer.writerow(["Designator", "Val", "Package", "Mid X", "Mid Y", "Rotation", "Layer"])
        for row in reader:
            ref = row["Ref"]
            if ref in EXCLUDE_FROM_PCBA:
                continue
            cpl_refs.add(ref)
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
    print(f"Exported JLCPCB CPL: {cpl_path} ({len(cpl_refs)} parts)")

    # 3. Export BOM
    bom_refs = set()
    bom_path = os.path.join(out_dir, f"{prj}-bom.csv")
    with open(bom_path, "w", newline="", encoding="utf-8") as fout:
        writer = csv.writer(fout)
        writer.writerow(["Comment", "Designator", "Footprint", "LCSC Part #"])
        for comment, desig, fp, lcsc in BOM_SPEC:
            for r in desig.split(","):
                bom_refs.add(r.strip())
            writer.writerow([comment, desig, fp, lcsc])
    print(f"Exported JLCPCB BOM: {bom_path} ({len(BOM_SPEC)} line items, {len(bom_refs)} parts)")

    # 4. Strict 1:1 BOM <-> CPL <-> PCB Parity Verification
    board = pcbnew.LoadBoard(pcb_path)
    pcb_refs = {fp.GetReference() for fp in board.GetFootprints()} - EXCLUDE_FROM_PCBA
    assert bom_refs == cpl_refs == pcb_refs, (
        f"Parity mismatch! BOM-CPL={bom_refs - cpl_refs}, CPL-BOM={cpl_refs - bom_refs}, "
        f"PCB-BOM={pcb_refs - bom_refs}, BOM-PCB={bom_refs - pcb_refs}"
    )
    print(f"PARITY OK: BOM == CPL == PCB ({len(pcb_refs)} populated SMT parts, excluded={sorted(EXCLUDE_FROM_PCBA)})")


if __name__ == "__main__":
    main()
