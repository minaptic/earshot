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

---

## Synthetic Library (`test-audio/library/`, generated, gitignored)

```bash
python3 tests/gen_audio_library.py        # ~300 deterministic 16 kHz WAVs + manifest.json
python3 tests/run_library_suite.py        # scorecard: detection vs SNR, false triggers, core gate
```

Each clip has an `expect` pattern (or none, for confusers) and a `gate` (`core` fails the run, `sweep` is informational). The WAVs are at speaker level so they can be played from the NUC. The suite rescales them to a realistic mic level (`--level-dbfs`, default -34) and adds mic self-noise, because the engine gates on absolute RMS.

## Real Recordings and the Glass/Bark Models (`test-audio/real/`, fetched, gitignored)

```bash
python3 tests/fetch_freesound.py          # 1177 CC0 clips (needs FREESOUND_API_KEY or FREESOUND_CLIENT_SECRET)
python3 tests/fetch_real_audio.py         # 880 ESC-50 clips, CC BY-NC 3.0: evaluation only, never shipped
python3 tests/train_event_models.py --sources freesound --eval-sources esc50 --max-fp 0.02
python3 tests/run_library_suite.py --lib test-audio/real/esc50 --level-dbfs -30
```

The shipped models train on CC0 audio only. ESC-50 stays unseen, so its scores are a true held-out check.

Glass break and dog bark are boosted decision trees over per-event features computed by the C engine (`dsp_harness --dump-events`), so training and firmware share one feature implementation. `run_audio_suite.py` gates on ESC-50 when it has been fetched and skips that check otherwise.
