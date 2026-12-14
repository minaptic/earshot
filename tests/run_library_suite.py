#!/usr/bin/env python3
"""
Run the synthetic test-audio library through the host DSP harness and print a scorecard.

Every clip is run against all patterns (single-pattern mode, one at a time). A clip passes
when the expected pattern fires and no other one does; a confuser (expect=null) passes when
nothing fires. Only `core` clips fail the run; `sweep` clips feed the scorecard.

Mic model: the WAVs are at speaker-playback level, so each clip is rescaled until the
target sound's RMS sits at --level-dbfs, then white self-noise at --mic-floor RMS is
added. Defaults match the INMP441 captures in test-audio/positives/ (chimes around
-35 dBFS, quiet-room frames around 0.0012-0.0017 RMS). The engine gates on absolute RMS,
so level changes results.

Usage:
  python3 tests/run_library_suite.py [--regen] [--level-dbfs -34] [--mic-floor 0.0012]
                                     [--jobs N] [--sens 6] [--json out.json] [-v]
  python3 tests/run_library_suite.py --lib test-audio/captures/<run> --no-mic-model
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import wave
import zlib
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
from run_audio_suite import HARNESS_BIN, PATTERNS, ensure_compiled  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
LIB = os.path.join(ROOT, "test-audio", "library")
GEN = os.path.join(ROOT, "tests", "gen_audio_library.py")


def wav_to_mic_raw(wav_path, raw_path, gain, mic_floor, preroll_s=0.0):
    """Apply the mic model (gain + self-noise) and write s16le raw PCM for the harness.

    preroll_s of self-noise ahead of the clip lets the engine's noise floor settle, as on a
    device that has been listening for a while (the floor starts at 0.005 and takes ~1 s)."""
    with wave.open(wav_path, "rb") as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (16000, 1, 2), wav_path
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2") / 32768.0
    rng = np.random.default_rng(zlib.crc32(wav_path.encode()))
    x = np.concatenate([np.zeros(int(16000 * preroll_s)), x * gain])
    x = x + mic_floor * rng.standard_normal(len(x))
    (np.clip(x, -1, 1) * 32767).astype("<i2").tofile(raw_path)


def clip_gain(clip, level_dbfs):
    return 1.0 if level_dbfs is None else 10 ** ((level_dbfs - clip["signal_dbfs"]) / 20)


def run_clip(clip, tmp, args, by_file):
    raw = os.path.join(tmp, clip["file"].replace("/", "__") + ".pcm")
    preroll = 0.0 if args.no_mic_model else args.preroll
    wav_to_mic_raw(os.path.join(args.lib, clip["file"]), raw, clip_gain(clip, args.level_dbfs), args.mic_floor, preroll)
    cmd = [HARNESS_BIN, raw, "--pattern", "all", "--sens", str(args.sens)]
    if clip.get("learn"):
        lraw = raw + ".learn"
        lclip = by_file[clip["learn"]]
        wav_to_mic_raw(os.path.join(args.lib, lclip["file"]), lraw, clip_gain(lclip, args.level_dbfs), args.mic_floor,
                       preroll)
        cmd += ["--learn", lraw]
    res = json.loads(subprocess.check_output(cmd, text=True).strip())
    hits = [p for p in PATTERNS if res.get(p)]
    if not clip.get("learn"):
        hits = [h for h in hits if h != "custom"]  # nothing learned: custom is not meaningful
    exp = clip["expect"]
    ok = hits == [] if exp is None else hits == [exp]
    return {**clip, "hits": hits, "ok": ok, "snr_meas": res.get("max_snr_db")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--regen", action="store_true", help="rebuild the library first")
    ap.add_argument("--lib", default=LIB, help="clip directory with manifest.json (library or a capture)")
    ap.add_argument("--no-mic-model", action="store_true", help="clips are real mic captures: use as-is")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--sens", type=int, default=6)
    ap.add_argument("--level-dbfs", type=float, default=-34.0, help="target sound RMS at the mic")
    ap.add_argument("--mic-floor", type=float, default=0.0012, help="mic self-noise RMS")
    ap.add_argument("--preroll", type=float, default=None,
                    help="seconds of self-noise before each clip (default: the manifest's preroll_s, else 0)")
    ap.add_argument("--json", help="write per-clip results here")
    ap.add_argument("-v", "--verbose", action="store_true", help="list every failing sweep clip too")
    args = ap.parse_args()

    args.lib = os.path.abspath(args.lib)
    if args.no_mic_model:
        args.level_dbfs, args.mic_floor = None, 0.0
    if args.lib == LIB and (args.regen or not os.path.exists(os.path.join(LIB, "manifest.json"))):
        subprocess.run([sys.executable, GEN], check=True)
    ensure_compiled()
    with open(os.path.join(args.lib, "manifest.json")) as f:
        doc = json.load(f)
    manifest = doc["clips"]
    if args.preroll is None:
        args.preroll = float(doc.get("preroll_s", 0.0))
    by_file = {c["file"]: c for c in manifest}
    clips = [c for c in manifest if c["gate"] in ("core", "sweep")]
    if args.no_mic_model:
        print(f"Real captures from {args.lib} (no mic model), sens {args.sens}\n")
    else:
        print(f"Mic model: target {args.level_dbfs:.0f} dBFS, self-noise {args.mic_floor} RMS, sens {args.sens}\n")

    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(args.jobs) as ex:
        results = list(ex.map(lambda c: run_clip(c, tmp, args, by_file), clips))

    # Detection rate per pattern x SNR (noise-grid clips)
    pos = [r for r in results if r["expect"]]
    snrs = sorted({r["tags"].get("snr_db") for r in pos if r["tags"].get("snr_db") is not None}, reverse=True)
    grid = defaultdict(lambda: [0, 0])
    for r in pos:
        s = r["tags"].get("snr_db")
        if s is not None:
            g = grid[(r["expect"], s)]
            g[0] += r["expect"] in r["hits"]
            g[1] += 1
    print("=== Detection rate by SNR (dB), all noise types, expected pattern fired ===")
    print(f"  {'pattern':14s}" + "".join(f"{s:>7d}" for s in snrs))
    for p in PATTERNS:
        if any((p, s) in grid for s in snrs):
            row = "".join(f"{grid[(p, s)][0]:>4d}/{grid[(p, s)][1]:<2d}" if (p, s) in grid else "      -"
                          for s in snrs)
            print(f"  {p:14s}{row}")

    # Cross-talk: which other patterns fired on each category
    xt = defaultdict(lambda: defaultdict(int))
    for r in results:
        for h in r["hits"]:
            if h != r["expect"]:
                xt[r["category"]][h] += 1
    print("\n=== False triggers (clips where a non-expected pattern fired) ===")
    if not xt:
        print("  none")
    for cat, d in sorted(xt.items()):
        print(f"  {cat:14s} " + ", ".join(f"{k}={v}" for k, v in sorted(d.items())))

    # Per category: expected pattern fired / anything unexpected fired
    print("\n=== By category ===")
    print(f"  {'category':18s} {'expect':14s} {'clips':>5s} {'detected':>9s} {'false':>6s}")
    for cat in sorted({r["category"] for r in results}):
        rs = [r for r in results if r["category"] == cat]
        exp = rs[0]["expect"] if len({r["expect"] for r in rs}) == 1 else "mixed"
        det = sum(1 for r in rs if r["expect"] and r["expect"] in r["hits"])
        fal = sum(1 for r in rs if any(h != r["expect"] for h in r["hits"]))
        print(f"  {cat:18s} {str(exp):14s} {len(rs):5d} {det if exp else '-':>9} {fal:6d}")

    # Core gate + sweep summary
    core = [r for r in results if r["gate"] == "core"]
    core_fail = [r for r in core if not r["ok"]]
    sweep = [r for r in results if r["gate"] == "sweep"]
    sweep_fail = [r for r in sweep if not r["ok"]]
    print("\n=== Core clips (gate) ===")
    for r in core_fail:
        print(f"  [FAIL] {r['file']:44s} expect={r['expect']} hits={r['hits']}")
    print(f"  {len(core) - len(core_fail)}/{len(core)} passed")
    print(f"\n=== Sweep clips (informational) ===\n  {len(sweep) - len(sweep_fail)}/{len(sweep)} passed")
    non_grid = [r for r in sweep_fail if r["tags"].get("snr_db") is None or args.verbose]
    if len(non_grid) > 25 and not args.verbose:
        print(f"  ({len(non_grid)} misses; showing 25, -v for all)")
        non_grid = non_grid[:25]
    for r in non_grid:
        note = f"  ({r['tags']['note']})" if r["tags"].get("note") else ""
        print(f"  [miss] {r['file']:44s} expect={r['expect']} hits={r['hits']}{note}")

    if args.json:
        with open(args.json, "w") as f:
            json.dump(results, f, indent=1)
    sys.exit(1 if core_fail else 0)


if __name__ == "__main__":
    main()
