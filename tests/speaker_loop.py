#!/usr/bin/env python3
"""
Speaker-in-the-loop capture: play library clips from the NUC and record what EarShot's mic hears.

For each clip: send `R` over USB serial (10 s raw PCM dump), start `aplay` once PCM:BEGIN
arrives, decode the base64 frames to a WAV. Captures land in a directory with the same
manifest format as the synthetic library, so the host scorecard runs on them unchanged:

  python3 tests/speaker_loop.py --gate core --label headphones-coupler
  python3 tests/run_library_suite.py --lib test-audio/captures/<label> --no-mic-model

Needs only the `R` command, so it works on any firmware build. Detection runs on the host
against main/dsp_engine.c; on-device triggering is a separate firmware parity check.
Clips over 9.5 s are truncated by the 10 s dump and flagged in the manifest.
"""

import argparse
import base64
import datetime
import fnmatch
import glob
import json
import math
import os
import struct
import subprocess
import sys
import time
import wave

import serial

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
LIB = os.path.join(ROOT, "test-audio", "library")
CAPTURES = os.path.join(ROOT, "test-audio", "captures")
DUMP_S = 10.0
SR = 16000


def default_port():
    ports = sorted(glob.glob("/dev/serial/by-id/*Espressif*"))
    if len(ports) != 1:
        sys.exit(f"Need exactly one Espressif port in /dev/serial/by-id, found {ports}; pass --port")
    return ports[0]


def capture(ser, wav_path, alsa_dev, lead_s):
    """Trigger a 10 s dump, play the clip during it, return int16 samples heard."""
    for _attempt in range(3):
        ser.reset_input_buffer()
        ser.write(b"R\n")
        ser.flush()
        t0 = time.time()
        while time.time() - t0 < 3.0:
            # substring: device log lines (e.g. Zigbee retries) can share a line with the marker
            if "PCM:BEGIN" in ser.readline().decode(errors="ignore"):
                break
        else:
            time.sleep(0.3)
            continue
        break
    else:
        raise RuntimeError("no PCM:BEGIN from device (is the `R` command in this firmware?)")
    time.sleep(lead_s)
    player = subprocess.Popen(["aplay", "-q", "-D", alsa_dev, "-d", str(int(DUMP_S - lead_s)), wav_path])
    chunks = []
    t0 = time.time()
    while time.time() - t0 < DUMP_S + 6:
        line = ser.readline().decode(errors="ignore").strip()
        if "PCM:END" in line:
            break
        if line.startswith("PCM:") and line != "PCM:BEGIN":
            try:
                chunks.append(base64.b64decode(line[4:]))
            except ValueError:
                pass
    player.wait()
    raw = b"".join(chunks)
    return struct.unpack(f"<{len(raw) // 2}h", raw[: len(raw) // 2 * 2])


def rms_dbfs(x):
    if not x:
        return -120.0
    return 20 * math.log10(math.sqrt(sum(v * v for v in x) / len(x)) / 32768 + 1e-9)


def write_wav(path, samples):
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(struct.pack(f"<{len(samples)}h", *samples))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", help="EarShot USB serial (default: the one Espressif by-id port)")
    ap.add_argument("--alsa", default="plughw:2,0", help="ALSA playback device (NUC front jack)")
    ap.add_argument("--lib", default=LIB, help="clip directory with manifest.json (library, or test-audio/real/esc50)")
    ap.add_argument("--gate", choices=["core", "sweep", "all"], default="core")
    ap.add_argument("--filter", default="*", help="glob on clip path, e.g. 'smoke/*'")
    ap.add_argument("--label", default="run", help="capture dir name suffix")
    ap.add_argument("--per-category", type=int, default=0,
                    help="cap clips per category, for categories with expect=null (0 = all)")
    ap.add_argument("--lead", type=float, default=0.2, help="seconds between PCM:BEGIN and playback")
    args = ap.parse_args()

    with open(os.path.join(args.lib, "manifest.json")) as f:
        manifest = json.load(f)["clips"]
    with open(os.path.join(LIB, "manifest.json")) as f:
        cal = next(c for c in json.load(f)["clips"] if c["file"] == "calibration/tone_3150hz_-20dbfs.wav")
    by_file = {c["file"]: c for c in manifest}
    want = [c for c in manifest
            if (args.gate == "all" or c["gate"] == args.gate) and fnmatch.fnmatch(c["file"], args.filter)]
    if args.per_category:
        seen = {}
        capped = []
        for c in want:
            if c["expect"] is None:
                seen[c["category"]] = seen.get(c["category"], 0) + 1
                if seen[c["category"]] > args.per_category:
                    continue
            capped.append(c)
        want = capped
    # learn clips for any selected custom replays come along too
    learn = {c["learn"] for c in want if c.get("learn")}
    want = [by_file[f] for f in sorted(learn) if by_file[f] not in want] + want

    out = os.path.join(CAPTURES, f"{datetime.date.today():%Y-%m-%d}-{args.label}")
    os.makedirs(out, exist_ok=True)
    port = args.port or default_port()
    ser = serial.Serial(port, 115200, timeout=0.5, dsrdtr=False, rtscts=False)
    time.sleep(0.2)

    print(f"Port {port}, ALSA {args.alsa}, {len(want)} clips (~{len(want) * 11 / 60:.0f} min) -> {out}")
    items = []
    for i, clip in enumerate([cal] + want):
        src = os.path.join(LIB if clip is cal else args.lib, clip["file"])
        heard = capture(ser, src, args.alsa, args.lead)
        dst = os.path.join(out, clip["file"])
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        write_wav(dst, heard)
        # active level: loudest 20% of 16 ms frames (the target sound, not the gaps)
        frames = sorted((rms_dbfs(heard[k:k + 256]) for k in range(0, len(heard) - 255, 256)), reverse=True)
        top = frames[: max(1, len(frames) // 5)]
        active = 10 * math.log10(sum(10 ** (d / 10) for d in top) / len(top))
        floor = frames[int(len(frames) * 0.9)] if frames else -120.0
        entry = {**clip, "signal_dbfs": round(active, 1),
                 "capture": {"floor_dbfs": round(floor, 1), "seconds": round(len(heard) / SR, 2),
                             "truncated": clip["seconds"] > DUMP_S - args.lead - 0.3}}
        items.append(entry)
        tag = "cal " if i == 0 else f"{i:3d}/{len(want)}"
        print(f"  [{tag}] {clip['file']:44s} active={active:6.1f} dBFS floor={floor:6.1f} dBFS"
              + ("  TRUNCATED" if entry["capture"]["truncated"] else ""), flush=True)
        if i == 0 and active - floor < 15:
            print("  ! calibration tone only {:.0f} dB over the floor: raise the speaker level".format(active - floor))

    ser.close()
    with open(os.path.join(out, "manifest.json"), "w") as f:
        json.dump({"sample_rate": SR, "source": args.lib, "port": port, "alsa": args.alsa,
                   "clips": items}, f, indent=1)
    print(f"\nScore it: python3 tests/run_library_suite.py --lib {os.path.relpath(out, ROOT)} --no-mic-model")


if __name__ == "__main__":
    main()
