#!/usr/bin/env python3
"""
Host-side DSP benchmark & threshold-sweep runner for EarShot.
Reads .wav natively (any sample rate / channel count, PCM 16/24/32) or converts
other formats via ffmpeg if installed.

Usage:
  python3 tests/run_audio_suite.py
  python3 tests/run_audio_suite.py --sweep
"""

import argparse
import glob
import json
import os
import shutil
import struct
import subprocess
import tempfile
import wave

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
TESTS_DIR = os.path.join(ROOT, "tests")
HARNESS_C = os.path.join(TESTS_DIR, "dsp_harness.c")
HARNESS_BIN = os.path.join(TESTS_DIR, "dsp_harness")
AUDIO_DIR = os.path.join(ROOT, "test-audio")

CATEGORIES = ["smoke", "co", "glass", "doorbell", "water", "bark"]


def ensure_compiled():
    if not os.path.exists(HARNESS_BIN) or os.path.getmtime(HARNESS_C) > os.path.getmtime(HARNESS_BIN):
        subprocess.run(["gcc", "-O2", "-Wall", "-o", HARNESS_BIN, HARNESS_C, "-lm"], check=True)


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

    if sr != 16000 and len(samples) > 1:
        out_len = int(len(samples) * 16000 / sr)
        resampled = []
        ratio = (len(samples) - 1) / max(1, out_len - 1)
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


def to_pcm(src_path, out_raw_path):
    ext = os.path.splitext(src_path)[1].lower()
    if ext == ".wav":
        wav_to_16k_mono_pcm(src_path, out_raw_path)
        return True
    if shutil.which("ffmpeg"):
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", src_path, "-ar", "16000", "-ac", "1", "-f", "s16le", out_raw_path],
            check=True,
        )
        return True
    print(f"Skipping {src_path}: non-WAV and ffmpeg not installed")
    return False


def eval_clips(clips, extra_args):
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        for idx, (label, path) in enumerate(clips):
            raw = os.path.join(tmp, f"{idx}.pcm")
            if not to_pcm(path, raw):
                continue
            out = subprocess.check_output([HARNESS_BIN, raw] + extra_args, text=True).strip()
            res = json.loads(out)
            res["_label"] = label
            res["_file"] = os.path.relpath(path, AUDIO_DIR)
            results.append(res)
    return results


def collect_clips():
    clips = []
    for cat in CATEGORIES:
        for p in sorted(glob.glob(os.path.join(AUDIO_DIR, "positives", cat, "*"))):
            if os.path.isfile(p):
                clips.append((cat, p))
    for p in sorted(glob.glob(os.path.join(AUDIO_DIR, "confusers", "*"))):
        if os.path.isfile(p):
            clips.append(("confuser", p))
    return clips


def score(results):
    tp = fn = fp = tn = 0
    for r in results:
        lbl = r["_label"]
        triggered = [c for c in CATEGORIES if r[c]]
        if lbl == "confuser":
            if triggered:
                fp += 1
            else:
                tn += 1
        else:
            if r[lbl]:
                tp += 1
            else:
                fn += 1
            if any(c != lbl for c in triggered):
                fp += 1
    return tp, fn, fp, tn


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sweep", action="store_true", help="Sweep sensitivity & thresholds")
    args = parser.parse_args()

    ensure_compiled()
    clips = collect_clips()
    if not clips:
        print(f"No audio clips found under {AUDIO_DIR}. See test-audio/README.md for what to add.")
        return

    if not args.sweep:
        results = eval_clips(clips, [])
        for r in results:
            hits = [c for c in CATEGORIES if r[c]]
            print(f"[{r['_label']:8s}] {r['_file']:40s} -> hits={hits} (SNR={r['max_snr_db']}dB crest={r['max_crest']} hf={r['max_hf']})")
        tp, fn, fp, tn = score(results)
        print(f"\nScore: TP={tp} FN={fn} FP={fp} TN={tn}")
        return

    best = None
    for sens in [4, 5, 6, 7, 8]:
        for g_crest in [3.2, 3.6, 4.0]:
            for w_hf in [0.24, 0.28, 0.34]:
                extra = ["--sens", str(sens), "--glass-crest", str(g_crest), "--water-hf", str(w_hf)]
                res = eval_clips(clips, extra)
                tp, fn, fp, tn = score(res)
                f1 = (2 * tp) / max(1, 2 * tp + fp + fn)
                cand = (f1, -fp, sens, g_crest, w_hf, tp, fn, fp, tn)
                if best is None or cand > best:
                    best = cand
    print(f"Best sweep: F1={best[0]:.3f} sens={best[2]} glass_crest={best[3]} water_hf={best[4]} (TP={best[5]} FN={best[6]} FP={best[7]} TN={best[8]})")


if __name__ == "__main__":
    main()
