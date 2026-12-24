# EarShot Rev 1.0 Enclosure (`30.6 × 50.6 × 12.4 mm`)

Printable 2-piece snap-fit enclosure + captive tactile button cap for the **EarShot Rev 1.0 PCBA** (`26.0 × 46.0 × 1.6 mm`), styled to match the **PilotLight** product family.
Every opening and clearance is generated dynamically from [earshot-rev1.kicad_pcb](../../rev1/earshot-rev1.kicad_pcb) via `pcbnew` in [build_rev1_housing.py](build_rev1_housing.py).

## Files
- [`front.stl`](front.stl) — Front cover (`R5.0`, `1.5 mm` chamfer, `0.60 mm` integrated LED diffuser + round baffle, `7.4 × 7.4 mm` captive button opening + positive stop, mirrored 5-hole `Ø 1.0 mm` side grilles, bottom USB-C stadium slot, `0.4 mm` parting bevel)
- [`back.stl`](back.stl) — Back plate (`R5.0`, `1.5 mm` chamfer, `0.4 mm` parting bevel, sealed `MK1` gasket boss at `Z = -0.35 mm` + `0.20 mm` locating counterbore + left-wall duct, PCB edge clamping rails, all-plastic snap tabs, rear Command-strip recess)
- [`button.stl`](button.stl) — Separate captive button cap (`7.0 × 7.0 mm` plunger, `9.2 × 9.2 mm` flange, `0.80 mm` proud, `0.40 mm` rest gap over `SW1`) matching PilotLight's tactile button
- [`viewer.html`](viewer.html) — Self-contained interactive 3D HTML viewer (explode slider, X-ray toggle, preset views)
- [`build_rev1_housing.py`](build_rev1_housing.py) — Parametric generator + automated interference, watertightness, and direct STL ray-probe verification

> **Note on legacy files in `hardware/housing/`:** `earshot-usbc-puck-3d.html` (44×44 mm), `earshot-usba-hat-3d.html` (30×30 mm), and `earshot-modular-puck-hat-3d.html` are **concept, does not fit Rev 1**.

## Print Settings (Bambu Lab P2S — No Supports)
- **Material:** **Matte white or natural PLA or PETG** (required so the integrated `0.60 mm` LED diffuser glows evenly; dark/opaque filaments will block the LED)
- **Nozzle / Layer Height:** `0.4 mm` nozzle, **`0.20 mm` layer height** (exact 3-layer `0.60 mm` diffuser skin), `3` perimeters, `20%` infill
- **Supports:** **None**
- **Orientation:**
  - `front.stl`: Print **front-face-down** (`Z = +8.20` on build plate). Front face is kept flat (no crown) so the `0.60 mm` diffuser prints cleanly on the bed with uniform 3-layer thickness, and the `1.5 mm` `45°` perimeter chamfer builds overhang-free.
  - `back.stl`: Print **back-face-down** (`Z = -4.20` on build plate). The `1.5 mm` `45°` back chamfer and `1.4 mm`-wide mic duct bridge cleanly without supports.
  - `button.stl`: Print **rear-stem-down** (`Z = 3.50` on build plate). The `45°` flare to the `9.2 × 9.2 mm` flange prints without supports.
- **Wall Thickness Choice (`2.0 mm`):** Kept at `2.0 mm` rather than dropping to PilotLight's `1.6 mm` so the `0.40 mm` parting-line reveal groove leaves `1.60 mm` solid wall at the seam and the `0.85 mm` side snap pockets leave `1.15 mm` outer wall.

## Key Design Decisions
- **Small side ports are the Rev 1 standard:** 5 `Ø 1.0 mm` holes per side, no rear mic port. The wide-slot and rear-port variant (`57c94ea`, `c16a4c0`) was tried for better glass-break pickup and dropped.
- **Zero metal near antenna (`y < 10 mm`):** All-plastic snap-fit latches at `y = 14.0 mm` and `y = 36.0 mm` (no screws, inserts, or magnets).
- **Bottom-port `ICS-43434` mic seal (gasket required):** `B.Cu` around `(3.60, 22.51)` is verified flat solder-masked GND plane out to `r = 1.65 mm`. The back plate has a seal boss at `Z = -0.35 mm` with a `0.20 mm` locating counterbore (`ID = 3.10 mm`, `OD = 4.70 mm`, `0.80 mm` rim stopping at `Z = -0.15 mm` clear of `B.Cu`). A **required `0.50 mm` foam or TPU gasket ring** (`1.2 mm ID × 3.0 mm OD`) compresses ~30% to `0.35 mm` against `B.Cu`, acoustically isolating the mic from the internal buzzer cavity and exiting straight left through the center hole of the 5-hole `Ø 1.0 mm` left grille (the 4 flanking holes are decorative and open into the outer cavity only). Zero opening on the back face.
- **Captive button cap (`SW1` `TS-1187A-B-A-B`):** Calibrated to `1.50 mm` switch height (`0.25 mm` travel) with **`0.40 mm` rest gap** (`Z = 3.50 mm` over `3.10 mm` actuator) to prevent preload/factory-reset, and a positive internal travel stop at `Z = 4.35 mm` (`0.75 mm` max travel).
- **USB-C opening:** `12.6 × 6.8 mm` rounded stadium centered on `J1` (`x = 13.00`, `z = 3.23 mm`), clearing `J1`'s `0.9 mm` PCB overhang.
- **Wall mounting:** `16.5 × 38.0 × 0.6 mm` shallow recess on the back face for a standard 3M Small Command Strip, offset clear of the left-side mic duct.

## Assembly
1. **Required mic seal gasket:** Seat a `0.50 mm` thick foam or TPU gasket ring (`1.2 mm ID × 3.0 mm OD`) into the `0.20 mm` locating counterbore on `back.stl`.
2. Drop `button.stl` plunger-first into the `7.4 × 7.4 mm` opening inside `front.stl`.
3. Drop the Rev 1 PCBA component-side-down into `front.stl` (aligning `J1` into the bottom USB-C slot).
4. Press `back.stl` into `front.stl` until all four side snap-fits click home (the `0.4 mm` reveal groove sits cleanly along the seam).
5. To access the unpopulated `J2` 1.27 mm recovery header, gently pry off `back.stl` with a fingernail at the USB-C cutout.
