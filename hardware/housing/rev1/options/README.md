# EarShot Rev 1.0 Housing Options (Family A & Family B)

All 5 options fit the unchanged **Rev 1.0 PCBA (`26.0 × 46.0 × 1.6 mm`)**, share the **PilotLight design language** (`7659e39`), and print **without supports** on a Bambu Lab P2S (`0.20 mm` layers, matte white or natural PLA/PETG).

- **Interactive 3D Comparison Viewer (all 5 options + side-by-side + explode):** [`compare-viewer.html`](compare-viewer.html)
- **Parametric Generator & Verifier:** [`build_options.py`](build_options.py)
- **Baseline Compact Shell (unchanged):** [`../front.stl`](../front.stl), [`../back.stl`](../back.stl), [`../button.stl`](../button.stl)

## Comparison Table

| Option | Family | Outer Dims (W × H × D) | Volume / Filament | Est. P2S Print Time | Pros | Cons |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **[`a1-pilotlight-twin/`](a1-pilotlight-twin/)** | **A** (Wall Brick Plug-In) | `41.6 × 66.9 × 28.6 mm` *(upper body `37.5 × 12.4 mm`, skirt `41.6 × 28.6 mm`)* | `18.85 cm³` (~`23 g`) | ~`55 min` | Exact `37.5 mm` PilotLight width; zero wall cable; rock-solid brick skirt strain relief (`+0.80 mm` axial seating margin) | Tallest/deepest profile; depends on AILKIN brick + rigid USB-A→C adapter |
| **[`a2-arch-top/`](a2-arch-top/)** | **A** (Wall Brick Plug-In) | `41.6 × 66.9 × 28.6 mm` *(upper body `32.0 × 12.4 mm`, `R14.5` arch)* | `14.34 cm³` (~`18 g`) | ~`45 min` | Softer, friendlier silhouette on the wall; 24% less filament than A1; same strain-relief brick skirt | Less visually identical to PilotLight's boxy top |
| **[`b1-round-puck/`](b1-round-puck/)** | **B** (Standalone USB-C) | `58.0 × 58.0 × 12.4 mm` (`Ø 58 mm`) | `21.68 cm³` (~`27 g`) | ~`60 min` | Classic smart-home pebble silhouette; super stable on a shelf; works wall or shelf | Largest footprint (`Ø 58 mm` needed to clear `52.8 mm` PCB diagonal) |
| **[`b2-stadium-pill/`](b2-stadium-pill/)** | **B** (Standalone USB-C) | `36.0 × 58.0 × 12.4 mm` (`R18.0` ends) | `11.57 cm³` (~`14 g`) | ~`38 min` | Most compact sculpted shape; least filament; sleek vertical pill on wall or horizontal on shelf | Narrower foot spacing (`19 mm` apart) than B1/B3 |
| **[`b3-squircle/`](b3-squircle/)** | **B** (Standalone USB-C) | `44.0 × 56.0 × 12.4 mm` (`R14.0` corners) | `17.54 cm³` (~`22 g`) | ~`50 min` | Best visual bridge between PilotLight's rounded-rect and a sculpted pebble; wide stable shelf base | Slightly wider than B2 |

*Print estimates assume Bambu Lab P2S, `0.4 mm` nozzle, `0.20 mm` layer height, `3` perimeters, `20%` gyroid infill, matte white PLA (`1.24 g/cm³`).*

## Recommendation
- **For the PilotLight paired wall-outlet kit (Family A):** **`a1-pilotlight-twin`** — matching PilotLight's exact `37.5 mm` width makes EarShot and PilotLight immediately read as a matched sibling pair, while the `9.0 mm` crush-rib skirt + adapter-capture ribs protect `J1` from button presses and bumps.
- **For standalone laundry-room / shelf placement (Family B):** **`b2-stadium-pill`** (if compactness on a wall next to a washer/dryer is priority) or **`b3-squircle`** (if shelf presence and family resemblance to PilotLight is priority).

## Family A Placeholder Adapter Dimensions
Before printing Family A for a real AILKIN brick, measure your rigid USB-A-male → USB-C-male adapter with calipers and update the single `ADAPTER = { ... }` block at the top of [`build_options.py`](build_options.py) (currently set to placeholder `12.0×4.5×12.0` A-plug, `13.0×6.0×8.0` body, `8.3×2.5×6.5` C-plug, `9.0 mm` skirt, `+0.80 mm` axial seating margin), then re-run `build_options.py`.

## Verification Summary (All 5 Options)
Every option passed automated verification in [`build_options.py`](build_options.py):
- **(a) Interference:** `0.000000 mm³` across Board, Front, Back, Button (and Brick + Adapter for Family A).
- **(b) Watertightness:** All 15 STLs (`front.stl`, `back.stl`, `button.stl` × 5) verified `watertight=True, is_volume=True`.
- **(c) Direct STL Probes:** `D1` diffuser skin = **`0.600 mm`**, sealed mic duct exits unobstructed through **1** left-wall `Ø 1.0 mm` grille hole (`0` ray hits), button rest gap = **`0.400 mm`** with positive travel stop at `Z = 4.35 mm`, Family A axial seating margin = **`+0.80 mm`**.
