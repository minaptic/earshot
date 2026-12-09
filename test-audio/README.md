# EarShot Audio Test Suite

Drop `.wav` clips (or `.mp3`/`.m4a` if `ffmpeg` is installed) into the folders below and run:

```bash
python3 tests/run_audio_suite.py
python3 tests/run_audio_suite.py --sweep
```

*(Recordings from a phone Voice Memos app or clips from Freesound / ESC-50 work great. Keep clips 3–15 seconds long, except `water/` which should be 35+ seconds to test the 30s sustained-hiss gate.)*

---

## 1. Real Positive Sounds (`test-audio/positives/<category>/`)

| Folder | What to Record / Collect (2–3 clips each) |
| :--- | :--- |
| `smoke/` | Real smoke detector **Test** button (UL 217 T3: 3 slow beeps, pause, 3 beeps) from ~6–10 ft away |
| `co/` | Real CO detector **Test** button (UL 2034 T4: 4 fast chirps, pause) |
| `appliances/` | Your actual **washer**, **dryer**, **dishwasher**, **oven/microwave**, and **sump alarm** end-of-cycle beeps |
| `doorbell/` | Your front **doorbell chime** (*ding-dong* mechanical or electronic) from 5–15 ft away |
| `glass/` | Glass shatter / breaking bottle or jar sound effect played at realistic room volume (or YouTube/Freesound glass shatter) |
| `water/` | Bathroom sink or shower **running continuously for 35–45s** from across the room |
| `bark/` | 3–5 consecutive **dog barks** (real dog or playback) |

---

## 2. Confusers (`test-audio/confusers/`)

These should trigger **zero** detections:

* **Tone / Beep Confusers:**
  * iPhone / Android notification chime & ringtone
  * Microwave keypad beeps / single timer beep (when testing Smoke/CO)
  * TV commercial or movie scene with background music / dialogue
* **Glass-Break Confusers:**
  * Dropping metal silverware / pots into a sink
  * Sharp hand claps (3–4 claps)
  * Heavy door slam / cabinet slam
  * Keys jingling loudly
* **Running-Water Confusers (35–45s clips):**
  * Bathroom exhaust fan running
  * HVAC / air-handler vent blowing
  * Box fan or white-noise machine
  * Vacuum cleaner
* **Bark Confusers:**
  * Loud human cough / sneeze
  * Kids yelling / laughing
