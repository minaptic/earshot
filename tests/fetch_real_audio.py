#!/usr/bin/env python3
"""
Fetch real recordings from ESC-50 (https://github.com/karolpiczak/ESC-50) into test-audio/real/esc50/.

ESC-50 is CC BY-NC 3.0 (clips from freesound.org), so the clips are gitignored: rebuild them here.
Positives: every glass_breaking and dog clip (40 each). Confusers: up to N clips (default all 40)
of indoor categories that must trigger nothing. Each clip keeps its ESC-50 fold (1-5): tune on
folds 1-4, hold out fold 5. Clips are converted to 16 kHz mono s16 and listed in a
manifest.json in the library format, so the scorecard and speaker loop run on them unchanged:

  python3 tests/fetch_real_audio.py
  python3 tests/run_library_suite.py --lib test-audio/real/esc50 --level-dbfs -30
  python3 tests/speaker_loop.py --lib test-audio/real/esc50 --gate all --label esc50
"""

import argparse
import csv
import io
import json
import os
import shutil
import urllib.request
import wave
from concurrent.futures import ThreadPoolExecutor

import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
OUT = os.path.join(ROOT, "test-audio", "real", "esc50")
BASE = "https://raw.githubusercontent.com/karolpiczak/ESC-50/master"
SR = 16000

POSITIVES = {"glass_breaking": "glass_break", "dog": "dog_bark"}
CONFUSERS = ["footsteps", "door_wood_knock", "door_wood_creaks", "clapping", "coughing", "sneezing",
             "laughing", "crying_baby", "snoring", "can_opening", "keyboard_typing", "mouse_click",
             "clock_alarm", "clock_tick", "cat", "vacuum_cleaner", "washing_machine", "toilet_flush",
             "pouring_water", "drinking_sipping"]


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "earshot-test-fetch"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def to_16k_mono(data):
    with wave.open(io.BytesIO(data), "rb") as w:
        if w.getsampwidth() != 2:
            raise ValueError("expected 16-bit PCM")
        sr, ch = w.getframerate(), w.getnchannels()
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(float) / 32768
    if ch > 1:
        x = x.reshape(-1, ch).mean(1)
    if sr != SR:  # band-limited FFT resample (no aliasing of >8 kHz content)
        n_out = int(round(len(x) * SR / sr))
        X = np.fft.rfft(x)
        x = np.fft.irfft(X[: n_out // 2 + 1], n_out) * (n_out / len(x))
    return x


def active_dbfs(x):
    """Level of the sound itself: power mean of the loudest 20% of 16 ms frames."""
    fr = x[: len(x) // 256 * 256].reshape(-1, 256)
    p = np.sort((fr ** 2).mean(1))[::-1]
    top = p[: max(1, len(p) // 5)]
    return float(10 * np.log10(top.mean() + 1e-12))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--confusers-per-category", type=int, default=40)
    ap.add_argument("--jobs", type=int, default=8)
    args = ap.parse_args()

    meta = list(csv.DictReader(io.StringIO(fetch(f"{BASE}/meta/esc50.csv").decode())))
    want = []
    for cat, expect in POSITIVES.items():
        want += [(r, expect) for r in meta if r["category"] == cat]
    for cat in CONFUSERS:
        want += [(r, None) for r in [m for m in meta if m["category"] == cat][: args.confusers_per_category]]

    if os.path.isdir(OUT):
        shutil.rmtree(OUT)

    def one(item):
        row, expect = item
        x = to_16k_mono(fetch(f"{BASE}/audio/{row['filename']}"))
        x = x * min(1.0, 0.7 / (np.max(np.abs(x)) + 1e-12))  # headroom for playback, never boost
        rel = f"{row['category']}/{row['filename']}"
        path = os.path.join(OUT, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SR)
            w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
        return {"file": rel, "category": row["category"], "expect": expect, "gate": "sweep", "learn": None,
                "seconds": round(len(x) / SR, 2), "signal_dbfs": round(active_dbfs(x), 1),
                "tags": {"source": "ESC-50", "fold": int(row["fold"]), "freesound_id": row["src_file"],
                         "license": "CC BY-NC 3.0"}}

    with ThreadPoolExecutor(args.jobs) as ex:
        clips = list(ex.map(one, want))
    with open(os.path.join(OUT, "manifest.json"), "w") as f:
        # preroll_s: the event models were trained with the noise floor settled on mic self-noise
        json.dump({"sample_rate": SR, "source": "ESC-50 (CC BY-NC 3.0)", "preroll_s": 3.0, "clips": clips}, f,
                  indent=1)
    pos = sum(1 for c in clips if c["expect"])
    print(f"Wrote {len(clips)} clips ({pos} positives, {len(clips) - pos} confusers) to {OUT}")


if __name__ == "__main__":
    main()
