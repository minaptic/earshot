#!/usr/bin/env python3
"""
Fetch CC0 (public-domain) recordings from Freesound into test-audio/real/freesound/ for training
the glass-break and dog-bark models with audio that can ship in commercial firmware.

Needs a free Freesound API key (https://freesound.org/apiv2/apply), read from the
FREESOUND_API_KEY (or FREESOUND_CLIENT_SECRET) environment variable or ~/.config/freesound/api_key. The key is never printed.

Only results whose licence is CC0 are kept. The high-quality OGG previews are decoded with the
system libsndfile (ctypes; no installs), trimmed to 10 s, converted to 16 kHz mono and listed in
a manifest.json in the library format. Folds 1-5 come from a hash of the uploader, so one
person's recordings never sit on both sides of a cross-validation split.

Search results are labelled by their uploaders and are noisy: spot-check positives by ear
(tests/speaker_loop.py --lib test-audio/real/freesound) before trusting a model trained on them.

Usage:
  python3 tests/fetch_freesound.py [--max-positives 200] [--max-per-confuser 40]
"""

import argparse
import ctypes
import ctypes.util
import json
import os
import shutil
import tempfile
import urllib.parse
import urllib.request
import wave
import zlib
from concurrent.futures import ThreadPoolExecutor

import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
OUT = os.path.join(ROOT, "test-audio", "real", "freesound")
API = "https://freesound.org/apiv2/search/text/"
SR = 16000
CC0 = "publicdomain/zero"
EXCLUDE_TAGS = {"synth", "synthesizer", "loop", "music", "electronic", "remix", "beat", "song"}

# category -> (expect, queries). Positives use the ESC-50 category names so training treats both alike.
CATEGORIES = {
    "glass_breaking": ("glass_break", ["glass break", "glass shatter", "breaking glass", "window smash",
                                       "bottle smash", "glass smash"]),
    "dog": ("dog_bark", ["dog bark", "dog barking", "barking dog"]),
    # hard negatives for glass
    "glass_clink": (None, ["glass clink", "glasses toast", "wine glass"]),
    "dishes": (None, ["dishes clatter", "plates", "cutlery", "silverware"]),
    "bottle_set_down": (None, ["bottle put down", "bottles"]),
    "keys_coins": (None, ["keys jingle", "coins drop"]),
    "object_drop": (None, ["object drop floor", "book drop"]),
    "pots_pans": (None, ["pots and pans", "kitchen utensils"]),
    # hard negatives for bark
    "cat": (None, ["cat meow"]),
    "baby": (None, ["baby crying"]),
    "laughing": (None, ["laughing"]),
    "cough_sneeze": (None, ["cough", "sneeze"]),
    "talking": (None, ["talking indoor", "conversation"]),
    # everyday household
    "door": (None, ["door knock", "door slam", "door close"]),
    "footsteps": (None, ["footsteps indoor"]),
    "clapping": (None, ["clapping hands"]),
    "typing": (None, ["keyboard typing"]),
    "vacuum": (None, ["vacuum cleaner"]),
    "appliance": (None, ["washing machine", "dishwasher"]),
    "water": (None, ["sink running water", "pouring water"]),
    "rustle": (None, ["plastic bag rustle", "paper crumple"]),
    "television": (None, ["television", "tv show"]),
}


def api_key():
    key = os.environ.get("FREESOUND_API_KEY") or os.environ.get("FREESOUND_CLIENT_SECRET")
    path = os.path.expanduser("~/.config/freesound/api_key")
    if not key and os.path.exists(path):
        with open(path) as f:
            key = f.read().strip()
    if not key:
        raise SystemExit("No Freesound API key: set FREESOUND_API_KEY / FREESOUND_CLIENT_SECRET or write it to ~/.config/freesound/api_key "
                         "(chmod 600). Get one at https://freesound.org/apiv2/apply")
    return key


def get_json(url, key):
    req = urllib.request.Request(url, headers={"Authorization": f"Token {key}", "User-Agent": "earshot-test-fetch"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def search(query, key, limit):
    params = {"query": query, "filter": 'license:"Creative Commons 0" duration:[0.3 TO 15]',
              "fields": "id,name,username,license,duration,tags,previews", "page_size": 150}
    url = API + "?" + urllib.parse.urlencode(params)
    out = []
    while url and len(out) < limit:
        page = get_json(url, key)
        for s in page.get("results", []):
            if CC0 in s.get("license", "") and not EXCLUDE_TAGS & {t.lower() for t in s.get("tags", [])}:
                out.append(s)
        url = page.get("next")
    return out[:limit]


# ---------------------------------------------------------------- libsndfile decode (OGG/MP3)

class SFInfo(ctypes.Structure):
    _fields_ = [("frames", ctypes.c_int64), ("samplerate", ctypes.c_int), ("channels", ctypes.c_int),
                ("format", ctypes.c_int), ("sections", ctypes.c_int), ("seekable", ctypes.c_int)]


_sf = ctypes.CDLL(ctypes.util.find_library("sndfile") or "libsndfile.so.1")
_sf.sf_open.restype = ctypes.c_void_p
_sf.sf_open.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.POINTER(SFInfo)]
_sf.sf_readf_float.restype = ctypes.c_int64
_sf.sf_readf_float.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_float), ctypes.c_int64]
_sf.sf_close.argtypes = [ctypes.c_void_p]


def decode(path, max_s=10.0):
    info = SFInfo()
    h = _sf.sf_open(path.encode(), 0x10, ctypes.byref(info))  # SFM_READ
    if not h:
        raise ValueError("libsndfile could not open the preview")
    try:
        n = min(info.frames if info.frames > 0 else int(info.samplerate * max_s), int(info.samplerate * max_s))
        buf = (ctypes.c_float * (n * info.channels))()
        got = _sf.sf_readf_float(h, buf, n)
    finally:
        _sf.sf_close(h)
    x = np.frombuffer(buf, np.float32, got * info.channels).reshape(-1, info.channels).mean(1).astype(float)
    if info.samplerate != SR:
        n_out = int(round(len(x) * SR / info.samplerate))
        x = np.fft.irfft(np.fft.rfft(x)[: n_out // 2 + 1], n_out) * (n_out / len(x))
    return x


def active_dbfs(x):
    fr = x[: len(x) // 256 * 256].reshape(-1, 256)
    p = np.sort((fr ** 2).mean(1))[::-1]
    return float(10 * np.log10(p[: max(1, len(p) // 5)].mean() + 1e-12))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--max-positives", type=int, default=200)
    ap.add_argument("--max-per-confuser", type=int, default=40)
    ap.add_argument("--jobs", type=int, default=4)
    args = ap.parse_args()
    key = api_key()

    seen, picks = set(), []
    for cat, (expect, queries) in CATEGORIES.items():   # positives first: an id keeps its first category
        limit = args.max_positives if expect else args.max_per_confuser
        got = []
        for q in queries:
            for s in search(q, key, limit):
                if s["id"] not in seen and len(got) < limit:
                    seen.add(s["id"])
                    got.append(s)
        picks += [(cat, expect, s) for s in got]
        print(f"  {cat:16s} {len(got):4d} CC0 clips", flush=True)

    if os.path.isdir(OUT):
        shutil.rmtree(OUT)

    def one(item):
        cat, expect, s = item
        url = s["previews"].get("preview-hq-ogg") or s["previews"].get("preview-hq-mp3")
        with tempfile.NamedTemporaryFile(suffix=os.path.splitext(url)[1]) as tmp:
            req = urllib.request.Request(url, headers={"User-Agent": "earshot-test-fetch"})
            with urllib.request.urlopen(req, timeout=60) as r:
                tmp.write(r.read())
            tmp.flush()
            try:
                x = decode(tmp.name)
            except ValueError:
                return None
        if len(x) < SR * 0.3:
            return None
        x = x * min(1.0, 0.7 / (np.max(np.abs(x)) + 1e-12))
        rel = f"{cat}/fs{s['id']}.wav"
        path = os.path.join(OUT, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SR)
            w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
        return {"file": rel, "category": cat, "expect": expect, "gate": "sweep", "learn": None,
                "seconds": round(len(x) / SR, 2), "signal_dbfs": round(active_dbfs(x), 1),
                "tags": {"source": "Freesound", "fold": zlib.crc32(s["username"].encode()) % 5 + 1,
                         "freesound_id": s["id"], "username": s["username"], "name": s["name"],
                         "url": f"https://freesound.org/s/{s['id']}/", "license": "CC0 1.0"}}

    with ThreadPoolExecutor(args.jobs) as ex:
        clips = [c for c in ex.map(one, picks) if c]
    with open(os.path.join(OUT, "manifest.json"), "w") as f:
        json.dump({"sample_rate": SR, "source": "Freesound (CC0 only)", "preroll_s": 3.0, "clips": clips}, f,
                  indent=1)
    pos = sum(1 for c in clips if c["expect"])
    print(f"Wrote {len(clips)} clips ({pos} positives, {len(clips) - pos} confusers) to {OUT}")


if __name__ == "__main__":
    main()
