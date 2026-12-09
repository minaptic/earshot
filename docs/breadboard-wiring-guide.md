# EarShot: Breadboard Wiring Guide (Rev 0.1)

Step-by-step assembly of the **EarShot** bench prototype on a solderless breadboard using your on-hand lab parts plus an **INMP441** (or **ICS-43434**) I2S MEMS microphone breakout.

---

## 1. Parts Checklist

| Qty | Item | Source | Notes |
| :--- | :--- | :--- | :--- |
| 1 | **Seeed Studio XIAO ESP32-C6** | In Stock | Pre-soldered headers |
| 1 | **INMP441 I2S MEMS Mic Breakout** | Order (~$5) | 6-pin (`VDD`, `GND`, `L/R`, `SCK`, `WS`, `SD`) |
| 1 | **SK6812 RGBW LED Puck** | In Stock | 3-pin (`5V`/`3V3`, `DIN`, `GND`) |
| 1 | **Tactile Pushbutton** | In Stock (`REXQualis`) | 6x6mm momentary switch |
| 1 | **Passive Piezo Buzzer** *(optional)* | In Stock (`REXQualis`) | 2-pin confirmation chime |
| 1 | **10 µF + 100 nF Capacitors** | In Stock (`REXQualis`) | `3V3` rail decoupling |
| 1 | **830 Tie-Point Breadboard + Jumpers** | In Stock (`REXQualis`) | — |

---

## 2. Power Rails

1. Mount the **XIAO ESP32-C6** straddling the center divider of the breadboard.
2. Connect **XIAO `3V3`** (Pin 12) → **Top Red Rail (+)**.
3. Connect **XIAO `GND`** (Pin 13) → **Top Blue Rail (-)**.
4. Place a **10 µF** capacitor and a **100 nF (`104`)** capacitor across Top Red (+) and Top Blue (-).

---

## 3. Subsystem Wiring

### A. I2S MEMS Microphone (`INMP441` / `ICS-43434`)
| Mic Pin | Connect To | Notes |
| :--- | :--- | :--- |
| `VDD` | **Top Red Rail (`3V3`)** | Do **not** connect to 5V |
| `GND` | **Top Blue Rail (`GND`)** | — |
| `L/R` | **Top Blue Rail (`GND`)** | Selects Left I2S channel |
| `SCK` (BCLK) | **XIAO `D0` (`GPIO0`)** | 16 kHz * 64-bit clock |
| `WS` (LRCLK) | **XIAO `D1` (`GPIO1`)** | Word select |
| `SD` (DOUT) | **XIAO `D2` (`GPIO2`)** | I2S serial audio data |

### B. Status RGB LED (`SK6812 RGBW` / `WS2812B`)
| LED Pin | Connect To |
| :--- | :--- |
| `VCC` | **Top Red Rail (`3V3`)** (or `5V` for full brightness) |
| `GND` | **Top Blue Rail (`GND`)** |
| `DIN` | **XIAO `D3` (`GPIO21`)** |

### C. Learn / Factory Reset Button (`SW1`)
- Connect one leg of the tactile button to **XIAO `D8` (`GPIO19`)**.
- Connect the opposite leg to **Top Blue Rail (`GND`)**.
- *(Internal pull-up is enabled in firmware; short press = Learn Beep, 5s hold = Factory Reset.)*

### D. Optional Piezo Confirmation Chime (`BZ1`)
- Connect piezo `+` to **XIAO `D9` (`GPIO20`)** and `-` to **Top Blue Rail (`GND`)**.

---

## 4. Testing Before the Mic Arrives
Even before the `INMP441` arrives, you can flash the firmware and test the full Wi-Fi/BLE/HTTP/Zigbee pipeline:
1. Short-press `SW1` (`D8`) to trigger **Learning Mode** (LED pulses amber).
2. In Wi-Fi mode, hit `POST /api/simulate` (`{"kind":"slot","slot":0}` or `{"kind":"smoke"}`) to verify mobile app updates and SmartThings/Zigbee reporting.
