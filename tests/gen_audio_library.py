#!/usr/bin/env python3
"""
Generate EarShot's synthetic test-audio library (16 kHz mono s16 WAV + manifest.json).

Each clip has an `expect` (pattern key, or null for "must not trigger anything") and
`gate`: core clips fail the suite, sweep clips only feed the scorecard.

Output is deterministic (fixed seeds), so the library is gitignored and rebuilt on demand.
The same WAVs are meant for speaker playback from the NUC (tests/run_library_suite.py
on the host; the speaker loop on hardware).

Usage:
  python3 tests/gen_audio_library.py [--out test-audio/library]
"""

import argparse
import json
import os
import shutil
import wave

import numpy as np

SR = 16000
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DEFAULT_OUT = os.path.join(ROOT, "test-audio", "library")

# Melody tables mirrored from main/dsp_engine.c (k_melody_lg / k_melody_samsung).
LG = ([1868, 1988, 1670, 1869, 1989, 1867, 2231],
      [336, 208, 208, 192, 112, 384, 368],
      [0, 64, 224, 0, 0, 112, 208])
SAMSUNG = ([2639, 1761, 2216, 2217, 1760, 2637, 2636, 2640],
           [160, 608, 176, 160, 496, 144, 144, 128],
           [0, 16, 0, 112, 160, 96, 144, 160])

SNRS = [30, 20, 12, 6, 3, 0]
NOISES = ["pink", "white", "fan", "babble", "hum"]


# ---------------------------------------------------------------- primitives

def sil(ms):
    return np.zeros(int(SR * ms / 1000))


def tone(hz, ms, amp=0.3, h2=0.0, ramp_ms=4):
    """Sine with optional 2nd harmonic (piezo-ish) and click-free ramps."""
    n = int(SR * ms / 1000)
    t = np.arange(n) / SR
    x = np.sin(2 * np.pi * hz * t)
    if h2 and 2 * hz < SR / 2:
        x += h2 * np.sin(2 * np.pi * 2 * hz * t)
    r = min(int(SR * ramp_ms / 1000), n // 2)
    if r:
        env = np.ones(n)
        env[:r] = np.linspace(0, 1, r)
        env[-r:] = np.linspace(1, 0, r)
        x *= env
    return amp * x / (1 + h2)


def bell(hz, ms, amp=0.3, decay_s=0.35):
    """Struck-bell note: fundamental plus inharmonic partials, exponential decay."""
    n = int(SR * ms / 1000)
    t = np.arange(n) / SR
    x = np.zeros(n)
    for ratio, a in ((1.0, 1.0), (2.76, 0.25), (5.40, 0.08)):
        if hz * ratio < SR / 2:
            x += a * np.sin(2 * np.pi * hz * ratio * t)
    a = min(int(SR * 0.003), n)
    env = np.exp(-t / decay_s)
    env[:a] *= np.linspace(0, 1, a)
    return amp * x * env / 1.33


def iir(x, b, a):
    """Apply IIR b/a via its frequency response on a 2x zero-padded FFT (numpy-only lfilter)."""
    n = len(x)
    m = 1 << int(np.ceil(np.log2(2 * n)))
    z = np.exp(-1j * np.pi * np.arange(m // 2 + 1) / (m // 2))
    h = np.polyval(b[::-1], z) / np.polyval(a[::-1], z)
    return np.fft.irfft(np.fft.rfft(x, m) * h, m)[:n]


def lowpass(x, alpha):
    return iir(np.asarray(x, float), [alpha], [1.0, alpha - 1.0])


def noise(kind, n, rng):
    if kind == "white":
        x = rng.standard_normal(n)
    elif kind == "pink":
        # Voss-McCartney-ish via FFT 1/f shaping
        spec = np.fft.rfft(rng.standard_normal(n))
        f = np.fft.rfftfreq(n, 1 / SR)
        f[0] = f[1]
        x = np.fft.irfft(spec / np.sqrt(f), n)
    elif kind == "fan":
        spec = np.fft.rfft(rng.standard_normal(n))
        f = np.fft.rfftfreq(n, 1 / SR)
        x = np.fft.irfft(spec / (1 + (f / 400) ** 2), n)
    elif kind == "hum":
        t = np.arange(n) / SR
        x = sum(np.sin(2 * np.pi * 60 * k * t) / k for k in (1, 2, 3, 5, 7))
        x += 0.05 * rng.standard_normal(n)
    elif kind == "babble":
        x = sum(voice(n, rng) for _ in range(4))
    else:
        raise ValueError(kind)
    return x / (np.sqrt(np.mean(x ** 2)) + 1e-12)


def voice(n, rng):
    """Crude talker: glottal pulse train with wandering pitch through 3 vowel formants."""
    t = np.arange(n) / SR
    f0 = 110 + 60 * rng.random() + 25 * np.sin(2 * np.pi * rng.uniform(0.3, 1.5) * t)
    phase = np.cumsum(f0 / SR)
    src = (np.diff(np.floor(phase), prepend=0) > 0).astype(float)
    # syllable gating ~4 Hz
    gate = (np.sin(2 * np.pi * rng.uniform(3, 5) * t + rng.uniform(0, 6)) > -0.2).astype(float)
    src *= lowpass(gate, 0.01)
    out = np.zeros(n)
    for fc, bw in ((rng.uniform(500, 800), 80), (rng.uniform(1100, 1800), 120), (2500, 200)):
        out += resonator(src, fc, bw)
    return out


def resonator(x, fc, bw):
    r = np.exp(-np.pi * bw / SR)
    return iir(x, [1.0], [1.0, -2 * r * np.cos(2 * np.pi * fc / SR), r * r])


def reverb(x, rt60, wet, rng):
    """Exponentially decaying noise impulse response (diffuse room tail)."""
    if rt60 <= 0:
        return x
    n_ir = int(SR * rt60)
    t = np.arange(n_ir) / SR
    ir = rng.standard_normal(n_ir) * np.exp(-6.91 * t / rt60)
    ir /= np.sqrt(np.sum(ir ** 2))
    m = 1 << int(np.ceil(np.log2(len(x) + n_ir)))
    tail = np.fft.irfft(np.fft.rfft(x, m) * np.fft.rfft(ir, m), m)[: len(x)]
    return (1 - wet) * x + wet * tail


def mix(sig, snr_db, kind, rng, lead_ms=600, tail_ms=800):
    """Pad, add noise at snr_db (relative to the signal's active RMS), normalise peak.

    Returns (samples, signal_rms): signal_rms is the target sound's active RMS after
    normalisation, so the suite can rescale clips to a realistic mic level."""
    sig = np.concatenate([sil(lead_ms), sig, sil(tail_ms)])
    active = sig[np.abs(sig) > 1e-4]
    s_rms = np.sqrt(np.mean(active ** 2)) if active.size else 0.0
    if kind and snr_db is not None:
        nz = noise(kind, len(sig), rng)
        sig = sig + nz * s_rms / (10 ** (snr_db / 20))
    else:
        sig = sig + 0.0005 * rng.standard_normal(len(sig))  # mic self-noise floor
    peak = np.max(np.abs(sig))
    g = 0.7 / peak if peak > 0.7 else 1.0
    return sig * g, s_rms * g


# ---------------------------------------------------------------- sources

def smoke_t3(hz=3150, on=500, off=500, pause=1500, cycles=2):
    out = []
    for _ in range(cycles):
        for k in range(3):
            out += [tone(hz, on, h2=0.18), sil(off if k < 2 else pause)]
    return np.concatenate(out)


def co_t4(hz=3200, on=100, off=100, pause=5000, cycles=2):
    out = []
    for _ in range(cycles):
        for k in range(4):
            out += [tone(hz, on, h2=0.18), sil(off if k < 3 else min(pause, 2500))]
    return np.concatenate(out)


def melody(table, tempo=1.0, detune=1.0, voice_fn="bell"):
    hz, dur, gap = table
    out = []
    for f, d, g in zip(hz, dur, gap):
        if g:
            out.append(sil(g * tempo))
        ms = d * tempo
        out.append(bell(f * detune, ms, decay_s=0.6) if voice_fn == "bell" else tone(f * detune, ms))
    return np.concatenate(out)


def doorbell(f1=1318, f2=1046, gap=120, d1=350, d2=600):
    return np.concatenate([bell(f1, d1, decay_s=0.5), sil(gap), bell(f2, d2, decay_s=0.8)])


def glass(rng, level=1.0):
    imp = np.zeros(256)
    for k in range(20, 32):
        imp[k] = (0.95 if k % 2 == 0 else -0.95) * (1 - (k - 20) / 14)
    w = rng.uniform(-0.22, 0.22, int(SR * rng.uniform(0.22, 0.35)))
    shatter = np.clip(w - 0.85 * np.concatenate([[0], w[:-1]]), -0.9, 0.9)
    tinkle = np.concatenate([bell(rng.uniform(3000, 5000), 80, 0.15, 0.05) for _ in range(4)])
    return level * np.concatenate([imp, shatter, tinkle])


def bark(rng, n_barks=3, f_scale=1.0):
    out = []
    for _ in range(n_barks):
        n = int(SR * rng.uniform(0.15, 0.22))
        i = np.arange(n)
        env = np.where((i % 48) < 6, 1.0, 0.25)
        lp = lowpass(rng.uniform(-1, 1, n), 0.35)
        form = sum(a * np.sin(2 * np.pi * f * f_scale * i / SR)
                   for f, a in ((520, 0.35), (980, 0.30), (1640, 0.25)))
        out += [np.clip(env * 1.45 * (0.65 * lp + 0.35 * form), -0.98, 0.98), sil(rng.uniform(280, 450))]
    return np.concatenate(out)


# ---------------------------------------------------------------- library

class Lib:
    def __init__(self, out):
        self.out = out
        self.items = []

    def add(self, cat, name, sig, expect, gate="sweep", learn=None, **tags):
        if isinstance(sig, tuple):
            sig, sig_rms = sig
        else:
            sig_rms = float(np.sqrt(np.mean(sig ** 2)))
        rel = f"{cat}/{name}.wav"
        path = os.path.join(self.out, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        pcm = (np.clip(sig, -1, 1) * 32767).astype("<i2")
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SR)
            w.writeframes(pcm.tobytes())
        self.items.append({"file": rel, "category": cat, "expect": expect, "gate": gate,
                           "learn": learn, "seconds": round(len(pcm) / SR, 2),
                           "signal_dbfs": round(20 * np.log10(sig_rms + 1e-12), 1), "tags": tags})
        return rel


def snr_grid(lib, cat, expect, make, seed, core=True):
    """Clean clip (core unless core=False) plus noise x SNR sweep (with mild reverb)."""
    rng = np.random.default_rng(seed)
    lib.add(cat, f"{cat}_clean", mix(make(rng), None, None, rng), expect, gate="core" if core else "sweep",
            snr_db=None)
    for ki, kind in enumerate(NOISES):
        for si, snr in enumerate(SNRS):
            rng = np.random.default_rng(seed * 100 + ki * 10 + si)
            sig = reverb(make(rng), 0.4, 0.25, rng)
            lib.add(cat, f"{cat}_{kind}_snr{snr:02d}", mix(sig, snr, kind, rng), expect,
                    noise=kind, snr_db=snr, rt60=0.4)


def build(out):
    lib = Lib(out)

    # --- smoke (UL 217 T3)
    snr_grid(lib, "smoke", "smoke", lambda r: smoke_t3(), 100)
    for hz in (2950, 3050, 3300, 3500, 3600, 3700):
        rng = np.random.default_rng(hz)
        lib.add("smoke", f"smoke_freq{hz}", mix(smoke_t3(hz), 20, "pink", rng), "smoke",
                gate="core" if 3000 <= hz <= 3500 else "sweep", hz=hz)
    for tempo in (0.7, 0.85, 1.15, 1.4):
        rng = np.random.default_rng(int(tempo * 100))
        sig = smoke_t3(on=500 * tempo, off=500 * tempo, pause=1500 * tempo)
        lib.add("smoke", f"smoke_tempo{int(tempo*100):03d}", mix(sig, 20, "pink", rng), "smoke",
                gate="core" if 0.85 <= tempo <= 1.15 else "sweep", tempo=tempo)
    for rt in (0.3, 0.8, 1.5):
        rng = np.random.default_rng(int(rt * 10))
        lib.add("smoke", f"smoke_reverb{int(rt*10):02d}", mix(reverb(smoke_t3(), rt, 0.5, rng), 20, "pink", rng),
                "smoke", rt60=rt)
    rng = np.random.default_rng(520)
    lib.add("smoke", "smoke_lowfreq_520hz", mix(smoke_t3(520), 20, "pink", rng), "smoke",
            note="UL 217 sleeping-area 520 Hz alarm; outside the 2.9-3.6 kHz band today")

    # --- CO (UL 2034 T4)
    snr_grid(lib, "co", "co", lambda r: co_t4(), 200)
    for hz in (2950, 3100, 3400, 3700):
        rng = np.random.default_rng(hz + 1)
        lib.add("co", f"co_freq{hz}", mix(co_t4(hz), 20, "pink", rng), "co",
                gate="core" if 3000 <= hz <= 3500 else "sweep", hz=hz)
    for on in (70, 85, 120, 150, 180):
        rng = np.random.default_rng(on)
        lib.add("co", f"co_pulse{on}ms", mix(co_t4(on=on, off=on), 20, "pink", rng), "co",
                gate="core" if 85 <= on <= 120 else "sweep", pulse_ms=on)

    # --- doorbell
    snr_grid(lib, "doorbell", "doorbell", lambda r: doorbell(), 300)
    pairs = {"e6_c6": (1318, 1046), "g5_e5": (784, 659), "c6_a5": (1046, 880),
             "a6_f6": (1760, 1397), "c7_g6": (2093, 1568)}
    for name, (f1, f2) in pairs.items():
        rng = np.random.default_rng(f1)
        lib.add("doorbell", f"doorbell_{name}", mix(doorbell(f1, f2), 20, "pink", rng), "doorbell",
                gate="core" if max(f1, f2) <= 2200 else "sweep", f1=f1, f2=f2)
    for gap in (40, 300, 550, 800):
        rng = np.random.default_rng(gap)
        lib.add("doorbell", f"doorbell_gap{gap}ms", mix(doorbell(gap=gap), 20, "pink", rng), "doorbell",
                gap_ms=gap)

    # --- appliance melodies
    for key, table, seed in (("lg_chime", LG, 400), ("samsung_chime", SAMSUNG, 500)):
        snr_grid(lib, key, key, lambda r, t=table: melody(t), seed)
        for tempo in (0.9, 0.95, 1.05, 1.1):
            rng = np.random.default_rng(seed + int(tempo * 100))
            lib.add(key, f"{key}_tempo{int(tempo*100):03d}", mix(melody(table, tempo), 20, "pink", rng), key,
                    gate="core" if 0.95 <= tempo <= 1.05 else "sweep", tempo=tempo)
        for det in (0.97, 0.985, 1.015, 1.03):
            rng = np.random.default_rng(seed + int(det * 1000))
            lib.add(key, f"{key}_detune{int(det*1000)}", mix(melody(table, detune=det), 20, "pink", rng), key,
                    gate="core" if 0.985 <= det <= 1.015 else "sweep", detune=det)
        rng = np.random.default_rng(seed + 7)
        lib.add(key, f"{key}_sine", mix(melody(table, voice_fn="sine"), 20, "pink", rng), key, timbre="sine")

    # --- glass break and bark (transient detectors)
    # glass/bark are crude synthetics (informational only); the real gate is ESC-50 in run_audio_suite
    snr_grid(lib, "glass_break", "glass_break", lambda r: glass(r), 600, core=False)
    for lvl in (0.3, 0.5, 0.7):
        rng = np.random.default_rng(int(lvl * 10) + 600)
        lib.add("glass_break", f"glass_level{int(lvl*100):03d}", mix(glass(rng, lvl), 20, "pink", rng),
                "glass_break", level=lvl)
    snr_grid(lib, "dog_bark", "dog_bark", lambda r: bark(r), 700, core=False)
    for nb, fs in ((2, 1.0), (5, 1.0), (3, 0.7), (3, 1.4)):
        rng = np.random.default_rng(nb * 10 + int(fs * 10))
        lib.add("dog_bark", f"bark_n{nb}_f{int(fs*100):03d}", mix(bark(rng, nb, fs), 20, "pink", rng),
                "dog_bark", barks=nb, formant_scale=fs)

    # --- custom: learn a whistle-like tune, replay variants
    tune = ([1568, 1397, 1319, 1397, 1568, 1568, 1568], [300] * 7, [0, 80, 80, 80, 80, 80, 80])
    rng = np.random.default_rng(800)
    learn = lib.add("custom", "custom_learn", mix(melody(tune, voice_fn="sine"), None, None, rng), None,
                    gate="none", role="training clip")
    rng = np.random.default_rng(801)
    lib.add("custom", "custom_replay_clean", mix(melody(tune, voice_fn="sine"), None, None, rng), "custom",
            gate="core", learn=learn)
    for snr in (20, 12, 6):
        rng = np.random.default_rng(810 + snr)
        lib.add("custom", f"custom_replay_pink_snr{snr:02d}", mix(melody(tune, voice_fn="sine"), snr, "pink", rng),
                "custom", learn=learn, snr_db=snr)
    rng = np.random.default_rng(830)
    other = ([1046, 1318, 1568, 2093, 1568, 2093], [300] * 6, [0, 80, 80, 80, 80, 80])  # matches no preset
    lib.add("custom", "custom_other_tune", mix(melody(other, voice_fn="sine"), 20, "pink", rng), None,
            gate="core", learn=learn, note="different tune must not match the learned one")

    # --- confusers: nothing should fire
    def conf(name, sig, gate="core", snr=25, kind="pink", seed=0, **tags):
        rng = np.random.default_rng(900 + seed)
        lib.add("confusers", name, mix(sig, snr, kind, rng), None, gate=gate, **tags)

    for i, kind in enumerate(NOISES):
        rng = np.random.default_rng(950 + i)
        lib.add("confusers", f"noise_{kind}", 0.3 * noise(kind, SR * 6, rng), None, gate="core", noise=kind)
    rng = np.random.default_rng(960)
    sp = voice(SR * 6, rng) + voice(SR * 6, rng)
    lib.add("confusers", "speech_two_talkers", mix(0.3 * sp / np.max(np.abs(sp)), None, None, rng),
            None, gate="core")
    conf("microwave_3beep_2khz", np.concatenate([tone(2000, 250), sil(200)] * 3), seed=1)
    conf("microwave_1beep_3khz", tone(3100, 600), seed=2)
    conf("oven_5beep_3200hz", np.concatenate([tone(3200, 200), sil(200)] * 5), seed=3,
         note="4+ short 3.2 kHz beeps: CO-like cadence, wrong pulse width")
    conf("smoke_lowbatt_chirp", np.concatenate([tone(3150, 60), sil(8000), tone(3150, 60)]), seed=4)
    conf("smoke_two_beeps_only", np.concatenate([tone(3150, 500), sil(500), tone(3150, 500)]), seed=5)
    conf("backup_beeper_1khz", np.concatenate([tone(1000, 500), sil(500)] * 6), seed=6)
    conf("phone_ring_us", np.concatenate([tone(440, 2000) + tone(480, 2000), sil(1000)]), seed=7)
    conf("dtmf_digits", np.concatenate([tone(a, 120) + tone(b, 120) for a, b in
                                        ((697, 1209), (770, 1336), (852, 1477), (941, 1633))] * 2), seed=8)
    conf("ascending_dingdong", doorbell(1046, 1318), seed=9, note="rising pair is not a doorbell")
    conf("sweep_500_5k", np.sin(2 * np.pi * np.cumsum(np.linspace(500, 5000, SR * 3)) / SR) * 0.3, seed=10)
    conf("kitchen_clatter", np.concatenate([bell(rng.uniform(800, 4000), 120, 0.4, 0.05) for rng in
                                            [np.random.default_rng(k) for k in range(8)]]), seed=11)
    conf("single_bark", bark(np.random.default_rng(3), 1), seed=12, gate="sweep")
    rng = np.random.default_rng(970)
    notes = rng.choice([523, 587, 659, 698, 784, 880, 988, 1046], 16)
    conf("music_random_melody", np.concatenate([bell(f, 250, 0.3, 0.3) for f in notes]), seed=13, gate="sweep",
         note="random melody can contain descending pairs (doorbell)")

    # --- calibration (speaker level setting, not run by the suite)
    t = np.arange(SR * 5) / SR
    lib.add("calibration", "tone_1khz_-20dbfs", 0.1 * np.sin(2 * np.pi * 1000 * t), None, gate="none")
    lib.add("calibration", "tone_3150hz_-20dbfs", 0.1 * np.sin(2 * np.pi * 3150 * t), None, gate="none")
    rng = np.random.default_rng(1)
    lib.add("calibration", "pink_-20dbfs_rms", 0.1 * noise("pink", SR * 5, rng), None, gate="none")

    with open(os.path.join(out, "manifest.json"), "w") as f:
        json.dump({"sample_rate": SR, "clips": lib.items}, f, indent=1)
    return lib.items


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=DEFAULT_OUT)
    args = ap.parse_args()
    if os.path.isdir(args.out) and os.listdir(args.out):
        if not os.path.exists(os.path.join(args.out, "manifest.json")):
            raise SystemExit(f"{args.out} is not empty and has no manifest.json; refusing to overwrite")
        shutil.rmtree(args.out)
    items = build(args.out)
    cats = {}
    for it in items:
        cats[it["category"]] = cats.get(it["category"], 0) + 1
    print(f"Wrote {len(items)} clips to {args.out}: " + ", ".join(f"{k}={v}" for k, v in cats.items()))


if __name__ == "__main__":
    main()
