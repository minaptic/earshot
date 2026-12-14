#!/usr/bin/env python3
"""
Train the glass-break and dog-bark event models on real recordings and generate
main/dsp_event_models.h.

Features come from the C engine itself (dsp_harness --dump-events), so training and firmware
cannot drift. Each ESC-50 clip (tests/fetch_real_audio.py) is run through the mic model at
-40/-30/-20 dBFS. Events within 6 dB of the loudest event in a glass_breaking / dog clip are
positives; every event in any other clip is a negative, plus tonal negatives ESC-50 lacks (the
synthetic library's alarms/chimes/melodies and the real recordings in test-audio/positives/). Model: boosted depth-2 trees.
The threshold is the lowest that keeps <= 1% of non-target clips firing (sensitivity 6).

Reports 5-fold cross-validation by ESC-50 fold (clip-level detection and false triggers),
then trains on all folds and writes the header.

Usage:
  python3 tests/fetch_real_audio.py          # once
  python3 tests/train_event_models.py [--trees 40] [--no-write]
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import wave
import zlib
from concurrent.futures import ThreadPoolExecutor

import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
from run_audio_suite import HARNESS_BIN, ensure_compiled  # noqa: E402
import gen_audio_library as gal  # noqa: E402
from run_library_suite import clip_gain  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
LIBRARY = os.path.join(ROOT, "test-audio", "library")
POSITIVES = os.path.join(ROOT, "test-audio", "positives")
HEADER = os.path.join(ROOT, "main", "dsp_event_models.h")
LEVELS = (-40, -30, -20)
FEATURES = ["ln_dur_ms", "attack_db", "centroid_khz", "hf_frac", "flatness", "harmonicity", "tonal_med_db",
            "crest_max", "ln_decay", "front_share", "drop_db", "level_std_db", "onsets", "f0_med_khz",
            "f0_slope_khzps", "voiced_frac"]
TARGETS = {"glass": "glass_breaking", "bark": "dog"}
MAX_FP = 0.01


# ------------------------------------------------------------------ data

def tonal_negatives():
    """Always-negative clips ESC-50 lacks: alarms, chimes, melodies, whistles (fold 0 = train only).
    Synthetic library clips go through the mic model; real mic recordings are used as recorded."""
    out = []
    lib_manifest = os.path.join(LIBRARY, "manifest.json")
    if os.path.exists(lib_manifest):
        with open(lib_manifest) as f:
            for c in json.load(f)["clips"]:
                if c["gate"] in ("core", "sweep") and c["category"] not in ("glass_break", "dog_bark"):
                    out.append({**c, "root": LIBRARY, "fold": 0, "category": "tonal_lib"})
    for name in sorted(os.listdir(POSITIVES)):
        if name.endswith(".wav"):
            real = {"file": name, "root": POSITIVES, "fold": 0, "category": "tonal_real",
                    "expect": None, "signal_dbfs": None}
            # also as-is, no pre-roll: run_audio_suite feeds them this way, before the floor settles
            out += [real, {**real, "raw": True}]
    return out


AUGS = ("none", "noise", "reverb", "noise+reverb")
NOISE_KINDS = ("pink", "fan", "babble", "hum")


def render(clip, level, aug, out_path):
    """Clip at `level` dBFS (or as recorded), optionally augmented, behind 3 s of pre-roll, plus
    mic self-noise. Background noise runs through the pre-roll too, so the floor settles on it."""
    path = clip.get("path") or os.path.join(clip["root"], clip["file"])
    with wave.open(path, "rb") as w:
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2") / 32768.0
    seed = zlib.crc32(f"{clip['file']}|{level}|{aug}".encode())
    rng = np.random.default_rng(seed)
    gain = 1.0 if clip["signal_dbfs"] is None else clip_gain(clip, level)
    if clip.get("raw"):
        (np.clip(x, -1, 1) * 32767).astype("<i2").tofile(out_path)
        return
    x = x * gain
    if "reverb" in aug:
        x = gal.reverb(x, rng.uniform(0.3, 0.9), rng.uniform(0.2, 0.5), rng)
    x = np.concatenate([np.zeros(16000 * 3), x])
    if "noise" in aug:
        sig_rms = 10 ** (((clip["signal_dbfs"] if clip["signal_dbfs"] is not None else -34) + 20 * np.log10(gain)) / 20)
        snr = rng.uniform(6, 20)
        x = x + gal.noise(NOISE_KINDS[seed % len(NOISE_KINDS)], len(x), rng) * sig_rms / 10 ** (snr / 20)
    x = x + 0.0012 * rng.standard_normal(len(x))
    (np.clip(x, -1, 1) * 32767).astype("<i2").tofile(out_path)


def dump_events(clips, jobs, augment):
    ensure_compiled()

    def one(job):
        clip, level, aug = job
        with tempfile.NamedTemporaryFile(suffix=".pcm") as tmp:
            render(clip, level, aug, tmp.name)
            out = subprocess.check_output([HARNESS_BIN, tmp.name, "--pattern", "dog_bark", "--dump-events"],
                                          text=True)
        evs = [json.loads(line) for line in out.splitlines() if line.startswith('{"event_ms"')]
        return {"cat": clip["category"], "expect": clip["expect"], "fold": clip["fold"], "level": level,
                "aug": aug, "events": evs}

    augs = AUGS if augment else ("none",)
    jobs_list = [(c, lv, a) for c in clips for lv in (LEVELS if c["signal_dbfs"] is not None else (0,))
                 for a in (("none",) if c.get("raw") else augs)]
    with ThreadPoolExecutor(jobs) as ex:
        return list(ex.map(one, jobs_list))


def dataset(rows, cat, folds):
    X, y = [], []
    for r in rows:
        if (r["fold"] not in folds and r["fold"] != 0) or not r["events"]:  # augmented rows included
            continue
        top = max(e["peak_db"] for e in r["events"])
        for e in r["events"]:
            if r["cat"] == cat:
                if e["peak_db"] >= top - 6:
                    X.append(e["feat"])
                    y.append(1)
            else:
                X.append(e["feat"])
                y.append(0)
    return np.array(X, float), np.array(y)


# ------------------------------------------------------------------ boosted depth-2 trees

def fit_tree(X, g, h, depth=2, min_leaf=20):
    def best_split(idx):
        best, G, H = (0.0, None), g[idx].sum(), h[idx].sum()
        for j in range(X.shape[1]):
            o = np.argsort(X[idx, j])
            xs, gs, hs = X[idx, j][o], np.cumsum(g[idx][o]), np.cumsum(h[idx][o])
            for k in range(min_leaf, len(idx) - min_leaf, max(1, len(idx) // 64)):
                if xs[k] == xs[k - 1]:
                    continue
                gl, hl = gs[k - 1], hs[k - 1]
                gain = gl * gl / (hl + 1) + (G - gl) ** 2 / (H - hl + 1) - G * G / (H + 1)
                if gain > best[0]:
                    best = (gain, (j, float((xs[k] + xs[k - 1]) / 2)))
        return best[1]

    def build(idx, d):
        sp = best_split(idx) if d < depth and len(idx) > 2 * min_leaf else None
        if sp is None:
            return ("leaf", float(-g[idx].sum() / (h[idx].sum() + 1)))
        j, t = sp
        return ("node", j, t, build(idx[X[idx, j] <= t], d + 1), build(idx[X[idx, j] > t], d + 1))

    return build(np.arange(len(g)), 0)


def tree_pred(t, x):
    while t[0] == "node":
        t = t[3] if x[t[1]] <= t[2] else t[4]
    return t[1]


def boost(X, y, n_trees, lr=0.3):
    pos_w = (len(y) - y.sum()) / max(1, y.sum())
    sw = np.where(y == 1, pos_w, 1.0)
    F = np.zeros(len(y))
    trees = []
    for _ in range(n_trees):
        p = 1 / (1 + np.exp(-F))
        t = fit_tree(X, (p - y) * sw, p * (1 - p) * sw)
        trees.append(t)
        F += lr * np.array([tree_pred(t, x) for x in X])
    return trees, lr


def score(model, x):
    trees, lr = model
    return lr * sum(tree_pred(t, x) for t in trees)


def clip_fires(model, row, thr):
    return any(score(model, e["feat"]) > thr for e in row["events"])


def pick_threshold(model, negs, max_fp=None):
    max_fp = MAX_FP if max_fp is None else max_fp
    for thr in np.arange(-3, 15, 0.1):
        if np.mean([clip_fires(model, r, thr) for r in negs]) <= max_fp:
            return round(float(thr), 2)
    return 15.0


# ------------------------------------------------------------------ header

def emit(name, model, thr):
    trees, lr = model
    nodes, roots = [], []

    def walk(t):
        i = len(nodes)
        nodes.append(None)
        if t[0] == "leaf":
            nodes[i] = f"{{ -1, 0.0f, 0, 0, {t[1]:.6f}f }}"
        else:
            left, right = walk(t[3]), walk(t[4])
            nodes[i] = f"{{ {t[1]}, {t[2]:.6f}f, {left}, {right}, 0.0f }}"
        return i

    for t in trees:
        roots.append(walk(t))
    body = ",\n    ".join(nodes)
    return (f"static const dsp_tree_node_t k_{name}_nodes[] = {{\n    {body}\n}};\n"
            f"static const uint16_t k_{name}_roots[] = {{ {', '.join(map(str, roots))} }};\n"
            f"static const dsp_event_model_t k_{name}_model = {{ k_{name}_nodes, k_{name}_roots, "
            f"{len(trees)}, {lr:.3f}f, {thr:.2f}f }};\n")


# ------------------------------------------------------------------ main

SOURCES = {
    "esc50": os.path.join(ROOT, "test-audio", "real", "esc50"),        # CC BY-NC: not for shipping firmware
    "freesound": os.path.join(ROOT, "test-audio", "real", "freesound"),  # CC0 only (tests/fetch_freesound.py)
}
CATEGORY_TARGET = {"glass_breaking": "glass", "dog": "bark"}  # ESC-50 names; Freesound uses the same


def load_sources(names):
    clips = []
    for name in names:
        root = SOURCES[name]
        with open(os.path.join(root, "manifest.json")) as f:
            for c in json.load(f)["clips"]:
                clips.append({**c, "root": root, "fold": c["tags"]["fold"]})
    return clips


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sources", default="esc50", help="comma list: esc50 (CC BY-NC), freesound (CC0)")
    ap.add_argument("--no-augment", action="store_true", help="train on clean clips only")
    ap.add_argument("--trees", type=int, default=40)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--no-write", action="store_true", help="report only; leave the header alone")
    ap.add_argument("--max-fp", type=float, default=MAX_FP,
                    help="share of non-target training clips allowed to fire at the chosen threshold")
    ap.add_argument("--eval-sources", default="",
                    help="comma list of sources never trained on, scored with the final models (e.g. esc50)")
    args = ap.parse_args()

    names = args.sources.split(",")
    clips = load_sources(names)
    rows = dump_events(clips + tonal_negatives(), args.jobs, not args.no_augment)
    clean = [r for r in rows if r["aug"] == "none"]
    print(f"sources {names}: {len(clips)} clips, {len(rows)} renders, {sum(len(r['events']) for r in rows)} events"
          f"{'' if args.no_augment else ' (augmented: ' + ', '.join(AUGS[1:]) + ')'}")

    final = {}
    for name, cat in TARGETS.items():
        det = {lv: 0 for lv in LEVELS}
        fp = {lv: 0 for lv in LEVELS}
        det_noisy = fp_noisy = n_noisy_pos = n_noisy_neg = 0
        for k in range(1, 6):
            train = {1, 2, 3, 4, 5} - {k}
            model = boost(*dataset(rows, cat, train), args.trees)
            thr = pick_threshold(model, [r for r in clean if r["fold"] in train and r["expect"] is None], args.max_fp)
            for r in rows:
                if r["fold"] != k:
                    continue
                fires = None
                if r["aug"] == "none":
                    fires = clip_fires(model, r, thr)
                    if r["cat"] == cat:
                        det[r["level"]] += fires
                    elif r["expect"] is None:
                        fp[r["level"]] += fires
                elif r["aug"] == "noise" and not args.no_augment:
                    fires = clip_fires(model, r, thr)
                    if r["cat"] == cat:
                        det_noisy += fires
                        n_noisy_pos += 1
                    elif r["expect"] is None:
                        fp_noisy += fires
                        n_noisy_neg += 1
        npos = sum(1 for c in clips if c["category"] == cat)
        nneg = sum(1 for c in clips if c["expect"] is None)
        print(f"{name} ({cat}) 5-fold CV, clean: " + "  ".join(
            f"{lv} dBFS det {det[lv]}/{npos} fp {fp[lv]}/{nneg}" for lv in LEVELS))
        if n_noisy_pos:
            print(f"  held-out with background noise (6-20 dB SNR): det {det_noisy}/{n_noisy_pos} "
                  f"fp {fp_noisy}/{n_noisy_neg}")
        model = boost(*dataset(rows, cat, {1, 2, 3, 4, 5}), args.trees)
        thr = pick_threshold(model, [r for r in clean if r["fold"] > 0 and r["expect"] is None], args.max_fp)
        final[name] = (model, thr)
        tonal = [r for r in clean if r["fold"] == 0]
        print(f"  final model: {args.trees} trees, threshold {thr}; tonal negatives firing "
              f"{sum(clip_fires(model, r, thr) for r in tonal)}/{len(tonal)}")

    if args.eval_sources:
        held = [c for c in load_sources(args.eval_sources.split(",")) if c["expect"] in (None, "glass_break", "dog_bark")]
        erows = [r for r in dump_events(held, args.jobs, False)]
        for name, cat in TARGETS.items():
            model, thr = final[name]
            npos = sum(1 for c in held if c["category"] == cat)
            nneg = sum(1 for c in held if c["expect"] is None)
            parts = []
            for lv in LEVELS:
                lr = [r for r in erows if r["level"] == lv]
                d = sum(clip_fires(model, r, thr) for r in lr if r["cat"] == cat)
                f = sum(clip_fires(model, r, thr) for r in lr if r["expect"] is None)
                parts.append(f"{lv} dBFS det {d}/{npos} fp {f}/{nneg}")
            print(f"{name} on unseen {args.eval_sources}: " + "  ".join(parts))

    if args.no_write:
        return
    licence = "CC BY-NC 3.0 (ESC-50): NOT for commercial firmware" if "esc50" in names else "CC0"
    with open(HEADER, "w") as f:
        f.write(f"/* GENERATED by tests/train_event_models.py --sources {args.sources} --max-fp {args.max_fp}"
                f" - do not edit.\n"
                f" * Training audio licence: {licence}\n"
                f" * Features (dsp_engine.c event_features): {', '.join(FEATURES)}\n */\n"
                "#pragma once\n#include \"dsp_engine.h\"\n\n")
        for name, (model, thr) in final.items():
            f.write(emit(name, model, thr) + "\n")
    print(f"wrote {os.path.relpath(HEADER, ROOT)}")


if __name__ == "__main__":
    main()
