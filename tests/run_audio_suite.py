#!/usr/bin/env python3
"""
Host-side DSP verification suite for EarShot's single-pattern dsp_engine.c.

Tests:
1. Real INMP441 recorded chimes in test-audio/positives/ (LG, Samsung, Custom learn+replay)
2. Synthetic signals for the tonal patterns (Smoke T3, CO T4, Doorbell), plus rumble cases
5. Glass break / dog bark on real ESC-50 recordings (when fetched; tests/fetch_real_audio.py)
3. Cross-talk isolation (each clip tested against ALL 8 patterns independently)
4. Confuser rejection (room noise, random single tones)

Usage:
  python3 tests/run_audio_suite.py
"""

import glob
import json
import math
import os
import random
import struct
import subprocess
import sys
import tempfile
import wave

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
TESTS_DIR = os.path.join(ROOT, "tests")
MAIN_DIR = os.path.join(ROOT, "main")
HARNESS_C = os.path.join(TESTS_DIR, "dsp_harness.c")
ENGINE_C = os.path.join(MAIN_DIR, "dsp_engine.c")
ENGINE_H = os.path.join(MAIN_DIR, "dsp_engine.h")
HARNESS_BIN = os.path.join(TESTS_DIR, "dsp_harness")
AUDIO_DIR = os.path.join(ROOT, "test-audio")

PATTERNS = [
    "smoke",
    "co",
    "doorbell",
    "lg_chime",
    "samsung_chime",
    "glass_break",
    "dog_bark",
    "custom",
]

SR = 16000


def ensure_compiled():
    sources = [HARNESS_C, ENGINE_C, ENGINE_H, os.path.join(MAIN_DIR, "dsp_event_models.h")]
    needs_build = (not os.path.exists(HARNESS_BIN)) or any(
        os.path.getmtime(s) > os.path.getmtime(HARNESS_BIN) for s in sources
    )
    if needs_build:
        subprocess.run(
            ["gcc", "-O2", "-Wall", "-Wextra", f"-I{MAIN_DIR}", "-o", HARNESS_BIN, HARNESS_C, ENGINE_C, "-lm"],
            check=True,
        )


def wav_to_16k_mono_pcm(wav_path, out_raw_path):
    with wave.open(wav_path, "rb") as w:
        ch = w.getnchannels()
        sw = w.getsampwidth()
        sr = w.getframerate()
        frames = w.readframes(w.getnframes())

    if sw == 2:
        samples = struct.unpack(f"<{len(frames)//2}h", frames)
    elif sw == 3:
        samples = [
            int.from_bytes(frames[i : i + 3], "little", signed=True) >> 8
            for i in range(0, len(frames), 3)
        ]
    elif sw == 4:
        samples = [s >> 16 for s in struct.unpack(f"<{len(frames)//4}i", frames)]
    else:
        raise ValueError(f"Unsupported sample width {sw} in {wav_path}")

    if ch > 1:
        samples = [sum(samples[i : i + ch]) // ch for i in range(0, len(samples), ch)]

    if sr != SR and len(samples) > 1:
        out_len = int(len(samples) * SR / sr)
        ratio = (len(samples) - 1) / max(1, out_len - 1)
        resampled = []
        for i in range(out_len):
            pos = i * ratio
            idx = int(pos)
            frac = pos - idx
            s0 = samples[idx]
            s1 = samples[min(idx + 1, len(samples) - 1)]
            resampled.append(int(s0 + (s1 - s0) * frac))
        samples = resampled

    with open(out_raw_path, "wb") as f:
        f.write(struct.pack(f"<{len(samples)}h", *samples))


def write_pcm(path, samples):
    clamped = [max(-32767, min(32767, int(s * 32767))) for s in samples]
    with open(path, "wb") as f:
        f.write(struct.pack(f"<{len(clamped)}h", *clamped))


def synth_silence(ms, noise=0.001):
    rng = random.Random(42)
    return [rng.uniform(-noise, noise) for _ in range(int(SR * ms / 1000))]


def synth_tone(freq_hz, ms, amp=0.25):
    n = int(SR * ms / 1000)
    return [amp * math.sin(2 * math.pi * freq_hz * i / SR) for i in range(n)]


def synth_smoke_t3():
    out = synth_silence(500)
    for _ in range(3):
        out += synth_tone(3150, 500, 0.30)
        out += synth_silence(500)
    out += synth_silence(500)
    return out


def synth_co_t4():
    out = synth_silence(500)
    for _ in range(4):
        out += synth_tone(3200, 100, 0.30)
        out += synth_silence(100)
    out += synth_silence(500)
    return out


def synth_doorbell():
    out = synth_silence(500)
    out += synth_tone(1318, 350, 0.25)
    out += synth_silence(120)
    out += synth_tone(1046, 500, 0.25)
    out += synth_silence(500)
    return out


def with_rumble(samples, amp=0.02):
    """Add sub-30 Hz rumble like the INMP441/ICS-43434 path carries (18 Hz + ~10 Hz noise)."""
    rng = random.Random(5)
    lp = 0.0
    out = []
    for i, v in enumerate(samples):
        lp += 0.004 * (rng.uniform(-1.0, 1.0) * 40.0 - lp)
        out.append(v + amp * (0.6 * math.sin(2 * math.pi * 18 * i / SR) + 0.4 * lp))
    return out


def run_harness(raw_path, extra_args=None):
    cmd = [HARNESS_BIN, raw_path] + (extra_args or [])
    out = subprocess.check_output(cmd, text=True).strip()
    return json.loads(out)


ESC50_DIR = os.path.join(AUDIO_DIR, "real", "esc50")
# Regression floors for the glass/bark models on ESC-50 at -30 dBFS (40 clips each, 800 non-target
# clips). The shipped models train on CC0 Freesound only, so ESC-50 is unseen data here (CC0 model at
# training time, event band to 7.9 kHz: glass 25/40 with 6 false, dog 30/40 with 8). Fetch with
# tests/fetch_real_audio.py; skipped when not fetched.
ESC50_MIN_DETECT = {"glass_break": 22, "dog_bark": 27}
ESC50_MAX_FALSE = {"glass_break": 10, "dog_bark": 12}


def esc50_check():
    print("\n=== Real recordings: ESC-50 glass break / dog bark at -30 dBFS ===")
    manifest = os.path.join(ESC50_DIR, "manifest.json")
    if not os.path.exists(manifest):
        print("  [SKIP] not fetched (python3 tests/fetch_real_audio.py)")
        return 0
    from run_library_suite import clip_gain, wav_to_mic_raw  # local: that module imports this one
    with open(manifest) as f:
        clips = json.load(f)["clips"]
    failures = 0
    with tempfile.TemporaryDirectory() as tmp:
        for pat in ("glass_break", "dog_bark"):
            det = false = 0
            for c in clips:
                if c["expect"] not in (pat, None):
                    continue
                raw = os.path.join(tmp, "clip.pcm")
                wav_to_mic_raw(os.path.join(ESC50_DIR, c["file"]), raw, clip_gain(c, -30), 0.0012, 3.0)
                hit = run_harness(raw, ["--pattern", pat])["triggered"]
                if c["expect"] == pat:
                    det += hit
                else:
                    false += hit
            npos = sum(1 for c in clips if c["expect"] == pat)
            nneg = sum(1 for c in clips if c["expect"] is None)
            ok = det >= ESC50_MIN_DETECT[pat] and false <= ESC50_MAX_FALSE[pat]
            failures += not ok
            print(f"  [{'PASS' if ok else 'FAIL'}] {pat:14s} detected {det}/{npos} (min {ESC50_MIN_DETECT[pat]}), "
                  f"false {false}/{nneg} (max {ESC50_MAX_FALSE[pat]})")
    return failures


def main():
    ensure_compiled()
    failures = 0

    with tempfile.TemporaryDirectory() as tmp:
        # 1. Synthetic test cases for every built-in pattern + confusers
        synth_cases = [
            ("smoke",       synth_smoke_t3()),
            ("co",          synth_co_t4()),
            ("doorbell",    synth_doorbell()),
            ("confuser",    synth_silence(3000, noise=0.004)),
            ("smoke",       with_rumble(synth_smoke_t3()), "smoke+rumble"),
            ("co",          with_rumble(synth_co_t4()),    "co+rumble"),
        ]

        print("=== Synthetic Pattern & Isolation Tests ===")
        for expected, samples, *label in synth_cases:
            raw = os.path.join(tmp, f"synth_{expected}.pcm")
            write_pcm(raw, samples)
            res = run_harness(raw, ["--pattern", "all"])
            hits = [p for p in PATTERNS if res[p]]
            ok = (hits == []) if expected == "confuser" else (expected in hits and len(hits) == 1)
            status = "PASS" if ok else "FAIL"
            if not ok:
                failures += 1
            print(f"  [{status}] {(label or [expected])[0]:14s} -> hits={hits} (SNR={res['max_snr_db']}dB crest={res['max_crest']} hf={res['max_hf']})")

        # 2. Real INMP441 recordings
        print("\n=== Recorded INMP441 Chime Tests ===")
        real_cases = [
            ("lg_chime",      os.path.join(AUDIO_DIR, "positives", "lg_chime_inmp441.wav"),      None),
            ("samsung_chime", os.path.join(AUDIO_DIR, "positives", "samsung_chime_inmp441.wav"), None),
            ("custom",        os.path.join(AUDIO_DIR, "positives", "whistle_mary_inmp441.wav"),  os.path.join(AUDIO_DIR, "positives", "whistle_mary_inmp441.wav")),
            # Library clips played through headphones over the mic (tests/speaker_loop.py)
            ("doorbell",      os.path.join(AUDIO_DIR, "positives", "doorbell_e6c6_headphone_capture.wav"), None),
            ("doorbell",      os.path.join(AUDIO_DIR, "positives", "doorbell_g5e5_headphone_capture.wav"), None),
            ("smoke",         os.path.join(AUDIO_DIR, "positives", "smoke_t3_headphone_capture.wav"),     None),
            ("co",            os.path.join(AUDIO_DIR, "positives", "co_t4_headphone_capture.wav"),        None),
        ]
        for expected, wav_path, learn_wav in real_cases:
            if not os.path.exists(wav_path):
                print(f"  [SKIP] missing {wav_path}")
                continue
            raw = os.path.join(tmp, f"real_{os.path.basename(wav_path)}.pcm")
            wav_to_16k_mono_pcm(wav_path, raw)
            extra = ["--pattern", "all"]
            if learn_wav:
                learn_raw = os.path.join(tmp, f"learn_{expected}.pcm")
                wav_to_16k_mono_pcm(learn_wav, learn_raw)
                extra += ["--learn", learn_raw]
            res = run_harness(raw, extra)
            hits = [p for p in PATTERNS if res[p]]
            ok = expected in hits and (len(hits) == 1)
            status = "PASS" if ok else "FAIL"
            if not ok:
                failures += 1
            extra_info = f" learned_notes={res['learned_notes']}" if "learned_notes" in res else ""
            print(f"  [{status}] {expected:14s} ({os.path.basename(wav_path):38s}) -> hits={hits}{extra_info}")

    failures += esc50_check()

    print(f"\nSummary: {'ALL PASSED' if failures == 0 else f'{failures} FAILED'}")
    sys.exit(0 if failures == 0 else 1)


if __name__ == "__main__":
    main()
