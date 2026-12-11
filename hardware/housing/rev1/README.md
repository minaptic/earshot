# EarShot Rev 1.0 Enclosure (`30.6 × 50.6 × 11.6 mm`)

Printable 2-piece snap-fit enclosure for the **EarShot Rev 1.0 PCBA** (`26.0 × 46.0 × 1.6 mm`).
Every opening and clearance is generated dynamically from [earshot-rev1.kicad_pcb](../../rev1/earshot-rev1.kicad_pcb) via `pcbnew` in [build_rev1_housing.py](build_rev1_housing.py).

## Files
- [`front.stl`](front.stl) — Front cover (component side: LED window, cantilever button flexure, right-wall buzzer grille, bottom USB-C slot, left-wall mic exit)
- [`back.stl`](back.stl) — Back plate (sealed `MK1` acoustic boss & left-wall duct, PCB edge clamping rails, all-plastic snap tabs, rear Command-strip recess)
- [`viewer.html`](viewer.html) — Self-contained interactive 3D HTML viewer (explode slider, X-ray toggle, preset views)
- [`build_rev1_housing.py`](build_rev1_housing.py) — Parametric generator + automated interference, alignment, and watertightness verification

> **Note on legacy files in `hardware/housing/`:** `earshot-usbc-puck-3d.html` (44×44 mm), `earshot-usba-hat-3d.html` (30×30 mm), and `earshot-modular-puck-hat-3d.html` are **concept, does not fit Rev 1**.

## Print Settings (No Supports)
- **Material:** PLA or PETG (matte white or light gray recommended for LED diffusion)
- **Nozzle / Layer Height:** `0.4 mm` nozzle, `0.20 mm` layer height (`0.16 mm` optional for smoother snap tabs), `3` perimeters, `20%` infill
- **Supports:** **None**
- **Orientation:**
  - `front.stl`: Print **front-face-down** (`Z = +7.40` on build plate). The LED window, button flexure slots, and light baffle print cleanly flat on the bed.
  - `back.stl`: Print **back-face-down** (`Z = -4.20` on build plate). The `1.4 mm`-wide mic channel bridges cleanly without supports.
- **Features under `0.8 mm`:**
  - Mic acoustic duct ceiling (`0.40 mm` thick, `1.4 mm` bridge span between `Z = -0.40` and `Z = 0.00`)
  - PCB edge clamping shelf overhang (`0.45 mm` overlap onto PCB edge)
  - All outer walls (`2.0 mm`), inner rim (`1.1 mm`), LED baffle (`0.80 mm`), mic seal boss wall (`0.90 mm`), button flexure slot (`0.90 mm`), living hinge (`1.20 mm`), and snap tabs (`0.80 mm`) are `>= 0.80 mm`.

## Key Design Decisions
- **Zero metal near antenna (`y < 10 mm`):** All-plastic snap-fit latches at `y = 14.0 mm` and `y = 36.0 mm` (no screws, inserts, or magnets).
- **Bottom-port `ICS-43434` mic seal (gasket required):** `B.Cu` around `(3.60, 22.51)` is verified flat solder-masked GND plane out to `r = 1.65 mm` (nearest via is `2.10 mm` away). The back plate features a seal boss at `Z = -0.35 mm` with a `0.20 mm` locating counterbore (`ID = 3.10 mm`, `OD = 4.70 mm`, `0.80 mm` rim wall rising to `Z = -0.15 mm` clear of `B.Cu`). A **required `0.50 mm` foam or TPU gasket ring** (`1.2 mm ID × 3.0 mm OD`) compresses ~30% to `0.35 mm` against `B.Cu`, acoustically isolating the mic from the internal buzzer cavity and feeding a sealed `1.4 × 1.2 mm` duct straight left (`3.6 mm`) to the left side wall. No opening on the rear wall-mount face.
- **USB-C opening:** `12.6 × 6.8 mm` rounded stadium centered on `J1` (`x = 13.00`, `z = 3.23 mm`), clearing `J1`'s `0.9 mm` PCB overhang and fitting standard USB-C plug overmolds.
- **Button flexure (`SW1` `TS-1187A-B-A-B`):** Calibrated to `1.50 mm` switch height (`0.25 mm` travel) with **`0.40 mm` rest gap** (`Z = 3.50 mm` boss tip over `3.10 mm` actuator) to prevent FDM Z-tolerance or board-float preload (which could trigger a 6 s factory reset). Total actuation travel is `0.65 mm` (`2.30 mm` clear under the tongue — no early stop obstruction).
- **Wall mounting:** `16.5 × 38.0 × 0.6 mm` shallow recess on the back face for a standard 3M Small Command Strip, offset clear of the left-side mic duct.

## Assembly
1. **Required mic seal gasket:** Seat a `0.50 mm` thick foam or TPU gasket ring (`1.2 mm ID × 3.0 mm OD`) into the `0.20 mm` locating counterbore on `back.stl` (compresses ~30% to `0.35 mm` against `B.Cu` to seal the mic from the internal buzzer cavity).
2. Drop the Rev 1 PCBA component-side-down into `front.stl` (aligning `J1` into the bottom USB-C slot and `D1`/`SW1` into the front cover).
3. Press `back.stl` into `front.stl` until all four side snap-fits click home.
4. To access the unpopulated `J2` 1.27 mm recovery header, gently pry off `back.stl` with a fingernail at the USB-C cutout.
