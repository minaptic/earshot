# EarShot

Local, privacy-first acoustic beep & alarm bridge for dumb appliances and UL-listed smoke/CO detectors.

Built on the **ESP32-C6** (Rev 1.0 custom PCBA with bare `ESP32-C6-MINI-1-N4`, plus breadboard prototype support on Seeed Studio XIAO ESP32-C6) with dual-mode connectivity:
- **Zigbee 3.0** (`EarShot-C6` — SmartThings Edge / Zigbee2MQTT / Home Assistant)
- **Wi-Fi / Matter-ready HTTP + BLE** (standalone local REST + mDNS + [Minaptic companion app](https://github.com/minaptic/minaptic-app))

## Key Capabilities
- **100% Local Audio DSP:** Samples an I2S MEMS microphone (`ICS-43434` on Rev 1 / `INMP441` on breadboard) at 16 kHz and runs parabolic-FFT spectral peak + multi-note melody/cadence matching in RAM. Zero audio is recorded or transmitted.
- **Single-Pattern Focus for Accuracy:** Listens for **one selected sound pattern at a time**, eliminating cross-talk and false positives from unrelated detectors.
- **Pre-Trained Pattern Library + Custom Learn:**
  - Built-in presets: **Smoke Alarm (UL 217 T3)**, **CO Alarm (UL 2034 T4)**, **Doorbell Chime**, **LG Appliance**, **Samsung Appliance**, **Glass Break**, and **Dog Bark**.
  - **Custom Pattern:** A single user-learned sound signature (up to 12 notes) trained via the physical button (1.5s press) or companion app, with local buzzer preview playback.
- **Dual-Mode Radio:** Switch between Zigbee 3.0 (single sensor endpoint + pattern selector attribute) and Wi-Fi HTTP + BLE mode.

## Pinout (Rev 1.0 `ESP32-C6-MINI-1-N4` & XIAO Breadboard)
The Rev 1.0 custom PCBA uses the exact same GPIO assignments as the XIAO breadboard prototype:

| GPIO | Rev 1.0 Module Pin (`U1`) | XIAO Pin | Function |
| :--- | :--- | :--- | :--- |
| `GPIO0` | Pin 12 | `D0` | `I2S_BCLK` (`ICS-43434` / `INMP441` `SCK`) |
| `GPIO1` | Pin 13 | `D1` | `I2S_WS` (`ICS-43434` / `INMP441` `WS`) |
| `GPIO2` | Pin 5 | `D2` | `I2S_SD` (`ICS-43434` / `INMP441` `SD`) |
| `GPIO8` | Pin 22 | — | Strapping (`10 kΩ` pull-up `R4`) |
| `GPIO9` | Pin 23 | — | `BOOT` (`10 kΩ` pull-up `R5` + `J2` recovery header) |
| `GPIO12` | Pin 17 | USB | Native `USB_D-` (`USBLC6-2SC6` ESD → `TYPE-C-31-M-12`) |
| `GPIO13` | Pin 18 | USB | Native `USB_D+` (`USBLC6-2SC6` ESD → `TYPE-C-31-M-12`) |
| `GPIO19` | Pin 25 | `D8` | `BUTTON` (`TS-1187A` + `100 nF` debounce: short=clear/preview, 1.5s=learn custom, 6s=reset) |
| `GPIO20` | Pin 26 | `D9` | `BUZZER_PWM` (`AO3400A` + `1N5819WS` → `MLT-8530` passive buzzer) |
| `GPIO21` | Pin 27 | `D3` | `STATUS_RGB` (`SN74LV1T125DBVR` 5V shifter + `330 Ω` → `SKC6812RGBW-WS`) |

> **Board Config:** Disable `CONFIG_EARSHOT_XIAO_RF_SWITCH` in `menuconfig` when building for Rev 1.0 bare `ESP32-C6-MINI-1-N4` (enabled by default for the Seeed XIAO RF switch on `GPIO3`/`GPIO14`).

## Hardware & Documentation
- **Rev 1.0 PCBA (`26 × 46 mm`, 2-layer JLCPCB SMT):**
  - [Rev 1.0 Schematic PDF](hardware/rev1/earshot-rev1-schematic.pdf) · [PCB SVG](hardware/rev1/earshot-rev1-pcb.svg)
  - [JLCPCB Gerbers ZIP](hardware/rev1/jlcpcb/earshot-rev1-gerbers.zip) · [BOM CSV](hardware/rev1/jlcpcb/earshot-rev1-bom.csv) · [CPL CSV](hardware/rev1/jlcpcb/earshot-rev1-cpl.csv)
  - Generators: [build_rev1_schematic.py](hardware/scripts/build_rev1_schematic.py) · [build_rev1_pcb.py](hardware/scripts/build_rev1_pcb.py) · [export_rev1_jlcpcb.py](hardware/scripts/export_rev1_jlcpcb.py)
- [Breadboard Wiring Guide](docs/breadboard-wiring-guide.md)
- [SmartThings Edge Driver](smartthings-driver/)

## Building & Flashing (ESP-IDF)
```bash
source ~/git/esp-idf/export.sh
idf.py set-target esp32c6
idf.py build && (cd recovery && idf.py build)
./flash_all.sh /dev/serial/by-id/usb-Espressif_USB_JTAG_serial_debug_unit_<MAC>-if00
idf.py -p <same port> monitor
```

Flash layout follows PilotLight: a small recovery loader in `factory` (896 KB; `EarShot-Recovery-XXXX` open AP, upload page at http://192.168.4.1/) and the main app in `ota_0` (3 MB). Don't use `idf.py flash`: it writes the main app over the recovery loader. A main image that doesn't stay up for 30 s after an update rolls back to recovery; `POST /api/recovery` or holding the button 3 s in recovery switches between them.
