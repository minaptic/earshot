# EarShot

Local, privacy-first acoustic beep & alarm bridge for dumb appliances and UL-listed smoke/CO detectors.

Built on the **Seeed Studio XIAO ESP32-C6** with dual-mode connectivity:
- **Zigbee 3.0** (`EarShot-C6` — SmartThings Edge / Zigbee2MQTT / Home Assistant)
- **Wi-Fi / Matter-ready HTTP + BLE** (standalone local REST + mDNS + mobile companion app)

## Key Capabilities
- **100% Local Audio DSP:** Samples an I2S MEMS microphone (`INMP441` / `ICS-43434`) at 16 kHz and runs Goertzel / spectral peak + temporal cadence matching in RAM. Zero audio is recorded or transmitted.
- **Built-in UL 217 (T3 Smoke) & UL 2034 (T4 CO) Detection:** Recognizes standard 3-kHz-band Temporal-3 and Temporal-4 alarm cadences.
- **Learn-a-Beep Appliance Profiles:** Up to 4 user-learned appliance beep signatures (e.g., *Dryer*, *Washer*, *Dishwasher*, *Sump Alarm*) triggered via the physical button or the mobile app.
- **Dual-Mode Radio:** Switch between Zigbee 3.0 and Wi-Fi mode via BLE or the local HTTP API, reusing the PilotLight provisioning and app stack.

## Pinout (Seeed Studio XIAO ESP32-C6)
| XIAO Pin | GPIO | Function |
| :--- | :--- | :--- |
| `D0` | `GPIO0` | `I2S_BCLK` (INMP441 `SCK`) |
| `D1` | `GPIO1` | `I2S_WS` (INMP441 `WS`) |
| `D2` | `GPIO2` | `I2S_SD` (INMP441 `SD`) |
| `D3` | `GPIO21` | `STATUS_RGB` (WS2812B / SK6812RGBW) |
| `D8` | `GPIO19` | `BUTTON` (Learn Beep / 5s Factory Reset) |
| `D9` | `GPIO20` | `BUZZER_PWM` (Optional local confirmation chime) |

## Documentation
- [Breadboard Wiring Guide](docs/breadboard-wiring-guide.md)
- [KiCad Schematic Generator](hardware/scripts/build_schematic.py) & [Schematic](hardware/schematic/earshot.pdf)
- [SmartThings Edge Driver](smartthings-driver/)

## Building & Flashing (ESP-IDF)
```bash
source ~/git/esp-idf/export.sh
idf.py set-target esp32c6
idf.py build
idf.py -p /dev/ttyACM0 flash monitor
```
