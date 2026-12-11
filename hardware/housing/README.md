# EarShot Enclosures

- **[`rev1/`](rev1/README.md)** — **Production / Prototype Rev 1.0 Enclosure** (`30.6 × 50.6 × 12.4 mm`, PilotLight product-family styling, printable STLs + captive button cap + interactive 3D viewer) matching the `26.0 × 46.0 mm` Rev 1 PCBA.
- `earshot-usbc-puck-3d.html` — **Concept, does not fit Rev 1** (legacy 44×44 mm XIAO puck concept)
- `earshot-usba-hat-3d.html` — **Concept, does not fit Rev 1** (legacy 30×30 mm USB-A hat concept)
- `earshot-modular-puck-hat-3d.html` — **Concept, does not fit Rev 1** (legacy modular concept)

## Design Language (Shared with PilotLight)

EarShot and PilotLight share a unified industrial design language so they can sell and mount as a matching pair:

| Token | Value | Notes |
| :--- | :--- | :--- |
| **Plan corner radius** | `CORNER_R = 5.0 mm` | Rounded-rect silhouette matching PilotLight's body plan |
| **Perimeter chamfer** | `1.5 mm` (`45°`) | Applied to exposed front-face and back-face outer edges (matches PilotLight's top cap) |
| **Integrated LED diffuser** | `DIFFUSER_T = 0.60 mm` | 3 layers @ `0.20 mm`, no open window; backed by an internal round light baffle (`Ø 4.6 mm`) echoing PilotLight's round lens |
| **Captive button cap** | `7.4 × 7.4 mm` opening, `7.0 × 7.0 mm` plunger, `9.2 × 9.2 mm` flange, `0.80 mm` proud | Shared `TS-1187A` tactile button look & feel across both products |
| **Accent apertures** | `Ø 1.0 mm` round holes (`2.2 mm` pitch) | Mirrored 5-hole linear grilles on left (mic) and right (buzzer) side walls |
| **Parting-line groove** | `0.40 mm` deep `45°` reveal | Intentional visual seam where front cover and back plate meet |
| **Printer & material** | Bambu Lab P2S, `0.20 mm` layers, **matte white or natural PLA / PETG** | Light/natural filament is required for the integrated `0.60 mm` diffuser to glow evenly |
