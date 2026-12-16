#!/usr/bin/env python3
"""Procedural sound generator (no samples, no TTS): background music + sound effects.

Pure numpy synthesis -> 44.1 kHz stereo 16-bit WAV.

CLI:
    make_audio.py music -s ambient -d 20 -k D --scale minor --bpm 68 --seed 3 -o music.wav
    make_audio.py sfx whoosh -o whoosh.wav
    make_audio.py spec sound.json -o out.wav        # {"duration":12,"music":{...},"sfx":[...]}
    make_audio.py list

Also importable: build_master(total, music=..., sfx=[...], out_path=...)
"""
import argparse
import json
import sys
import wave

import numpy as np

SR = 44100
RNG = np.random.default_rng(0)

NOTE = {"C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "F": 5, "F#": 6,
        "Gb": 6, "G": 7, "G#": 8, "Ab": 8, "A": 9, "A#": 10, "Bb": 10, "B": 11}
SCALES = {"minor": [0, 2, 3, 5, 7, 8, 10], "major": [0, 2, 4, 5, 7, 9, 11],
          "dorian": [0, 2, 3, 5, 7, 9, 10], "lydian": [0, 2, 4, 6, 7, 9, 11]}
PROGRESSIONS = {"minor": [0, 5, 2, 6], "major": [0, 4, 5, 3],
                "dorian": [0, 3, 0, 6], "lydian": [0, 1, 0, 4]}
STYLE_DEFAULTS = {  # bpm, scale
    "ambient": (66, "minor"), "upbeat": (116, "major"),
    "cinematic": (76, "minor"), "chiptune": (132, "major")}


def seed_all(seed):
    global RNG
    RNG = np.random.default_rng(int(seed))


# ------------------------------------------------------------- primitives
def hz(midi):
    return 440.0 * 2 ** ((midi - 69) / 12)


def env(n, a, d, s, r):
    a_n, d_n, r_n = int(a * SR), int(d * SR), int(r * SR)
    sus = max(n - a_n - d_n - r_n, 0)
    e = np.concatenate([np.linspace(0, 1, a_n, endpoint=False),
                        np.linspace(1, s, d_n, endpoint=False),
                        np.full(sus, s), np.linspace(s, 0, r_n)])
    return e[:n] if len(e) >= n else np.pad(e, (0, n - len(e)))


def osc(kind, f, n, phase=0.0):
    f = np.broadcast_to(np.asarray(f, float), (n,))
    ph = phase + np.cumsum(f) / SR
    if kind == "sine":
        return np.sin(2 * np.pi * ph)
    if kind == "saw":
        return 2 * (ph % 1) - 1
    if kind == "square":
        return np.where((ph % 1) < 0.5, 1.0, -1.0)
    if kind == "tri":
        return 2 * np.abs(2 * (ph % 1) - 1) - 1
    raise ValueError(kind)


def fft_filter(x, lo=None, hi=None):
    """Smooth zero-phase high-pass (lo) / low-pass (hi) via FFT."""
    n = len(x)
    X = np.fft.rfft(x)
    fr = np.fft.rfftfreq(n, 1 / SR)
    g = np.ones_like(fr)
    if hi:
        g = g / (1 + (fr / hi) ** 4)
    if lo:
        g = g / (1 + (lo / np.maximum(fr, 1e-9)) ** 4)
    return np.fft.irfft(X * g, n)


def noise(n):
    return RNG.standard_normal(n)


def reverb(stereo, mix=0.25, decay=1.8):
    """Convolution reverb with a synthetic exponentially decaying noise IR."""
    n = len(stereo)
    ir_n = int(decay * SR)
    t = np.arange(ir_n) / SR
    out = np.zeros_like(stereo)
    nfft = 1 << int(np.ceil(np.log2(n + ir_n)))
    for ch in range(2):
        ir = RNG.standard_normal(ir_n) * np.exp(-t * 6.9 / decay)
        ir = fft_filter(ir, hi=5000)
        ir /= np.sqrt(np.sum(ir ** 2)) + 1e-9
        wet = np.fft.irfft(np.fft.rfft(stereo[:, ch], nfft) * np.fft.rfft(ir, nfft), nfft)[:n]
        out[:, ch] = wet
    return stereo * (1 - mix * 0.5) + out * mix


class Mix:
    def __init__(self, dur):
        self.n = int(dur * SR)
        self.buf = np.zeros((self.n, 2))

    def add(self, sig, t, gain=1.0, pan=0.0):
        i = int(round(t * SR))
        if i < 0:
            sig, i = sig[-i:], 0
        if i >= self.n or len(sig) == 0:
            return
        j = min(i + len(sig), self.n)
        seg = sig[:j - i] * gain
        ang = (pan + 1) * np.pi / 4
        self.buf[i:j, 0] += seg * np.cos(ang) * 1.414
        self.buf[i:j, 1] += seg * np.sin(ang) * 1.414


# ------------------------------------------------------------ instruments
def pad_chord(freqs, d, bright=1100):
    n = int(d * SR)
    sig = np.zeros(n)
    for f in freqs:
        sig += (osc("saw", f * 0.997, n) + osc("saw", f * 1.003, n) + 0.8 * osc("sine", f, n)) / 2.8
    sig = fft_filter(sig / max(len(freqs), 1), hi=bright)
    return sig * env(n, min(1.2, d * 0.35), 0.3, 0.8, min(1.6, d * 0.45))


def pluck(f, d=0.7, bright=1.0):
    n = int(d * SR)
    t = np.arange(n) / SR
    sig = np.zeros(n)
    for k in range(1, 7):
        if f * k > SR / 2.2:
            break
        sig += np.sin(2 * np.pi * f * k * t) / k * np.exp(-t * (4 + k * 3 / bright))
    return sig * np.minimum(1, t / 0.004) * 0.9


def bass(f, d=0.35):
    n = int(d * SR)
    sig = fft_filter(osc("sine", f, n) + 0.35 * osc("saw", f, n), hi=500)
    return sig * env(n, 0.004, 0.08, 0.7, 0.06)


def kick(d=0.4):
    n = int(d * SR)
    t = np.arange(n) / SR
    f = 45 + 110 * np.exp(-t * 28)
    sig = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 8)
    sig[: int(0.004 * SR)] += fft_filter(noise(int(0.004 * SR)), lo=1500) * 0.6
    return sig


def clap(d=0.25):
    n = int(d * SR)
    t = np.arange(n) / SR
    body = fft_filter(noise(n), lo=1200, hi=7000)
    bursts = np.exp(-t * 22) + 0.6 * np.exp(-np.maximum(t - 0.012, 0) * 40) * (t > 0.012)
    return body * bursts * 0.8


def hat(open_=False):
    n = int((0.25 if open_ else 0.06) * SR)
    t = np.arange(n) / SR
    return fft_filter(noise(n), lo=7000) * np.exp(-t * (16 if open_ else 70)) * 0.8


def hit(d=1.2):
    n = int(d * SR)
    t = np.arange(n) / SR
    f = 38 + 60 * np.exp(-t * 14)
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 3.2)
    return body + fft_filter(noise(n), hi=900) * np.exp(-t * 9) * 0.6


def chip(f, d=0.12, kind="square"):
    n = int(d * SR)
    return osc(kind, f, n) * env(n, 0.002, 0.04, 0.55, 0.03)


def swell(d, lo=200, hi=5000):
    n = int(d * SR)
    t = np.arange(n) / SR
    out = np.zeros(n)
    base = noise(n)
    centers = np.geomspace(lo, hi, 14)
    fc = lo * (hi / lo) ** (t / d)
    for c in centers:
        band = fft_filter(base, lo=c / 1.4, hi=c * 1.4)
        out += band * np.exp(-((np.log(c) - np.log(fc)) ** 2) / (2 * 0.35 ** 2))
    return out * (t / d) ** 2


# ------------------------------------------------------------------ music
def music(style="ambient", dur=30.0, key="A", scale=None, bpm=None, seed=0, intensity=1.0):
    if style not in STYLE_DEFAULTS:
        raise SystemExit(f"Unknown style '{style}'. Available: {', '.join(STYLE_DEFAULTS)}")
    seed_all(seed)
    d_bpm, d_scale = STYLE_DEFAULTS[style]
    bpm, scale = float(bpm or d_bpm), scale or d_scale
    notes = SCALES[scale]
    prog = PROGRESSIONS[scale]
    root_midi = 48 + NOTE[key]
    beat = 60.0 / bpm
    bar = 4 * beat
    nbars = int(np.ceil(dur / bar)) + 1
    m = Mix(nbars * bar + 3.0)

    def deg(d, octave=0):
        return hz(root_midi + notes[d % 7] + 12 * (d // 7) + 12 * octave)

    for b in range(nbars):
        t0 = b * bar
        r = prog[b % 4]
        chord = [r, r + 2, r + 4]
        if style == "ambient":
            m.add(pad_chord([deg(d, 1) for d in chord + [r + 7]], bar + 1.6), t0 - 0.3, 0.5 * intensity)
            m.add(pluck(deg(r, -1), bar, 0.6), t0, 0.35)
            for s in range(8):
                if RNG.random() < 0.45:
                    d_ = int(RNG.choice(chord + [r + 7])) + 7
                    m.add(pluck(deg(d_, 1), 1.4, 1.2), t0 + s * beat / 2, 0.16 * intensity,
                          pan=float(RNG.uniform(-0.8, 0.8)))
        elif style == "upbeat":
            for q in range(4):
                m.add(kick(), t0 + q * beat, 0.9)
                m.add(hat(), t0 + q * beat + beat / 2, 0.22, pan=0.3)
                if q in (1, 3):
                    m.add(clap(), t0 + q * beat, 0.32)
            m.add(hat(True), t0 + 3.5 * beat, 0.18, pan=-0.3)
            bass_pat = [0, 0, 7, 0, 0, 7, 4, 2]
            for s, o in enumerate(bass_pat):
                m.add(bass(deg(r + o - 7 if o in (0, 7) else r + o - 7, 0), beat * 0.45),
                      t0 + s * beat / 2, 0.55)
            m.add(pad_chord([deg(d, 1) for d in chord], bar + 0.4, 1800), t0, 0.25 * intensity)
            order = [0, 1, 2, 1, 0, 2, 1, 2]
            for s, i in enumerate(order):
                m.add(pluck(deg(chord[i] + 7, 1), 0.4, 1.4), t0 + s * beat / 2, 0.17 * intensity,
                      pan=-0.4 + 0.1 * s)
        elif style == "cinematic":
            m.add(pad_chord([deg(r - 7, 0), deg(r, 0)], bar + 1.0, 400), t0 - 0.3, 0.55)
            m.add(pad_chord([deg(d, 1) for d in chord + [r + 7]], bar + 1.6, 1600), t0 - 0.3, 0.4 * intensity)
            if b % 2 == 0:
                m.add(hit(), t0, 0.8 * intensity)
            if b % 4 == 3:
                m.add(swell(bar, 200, 5000), t0, 0.35 * intensity)
            for s in (0, 3, 5):
                m.add(pluck(deg(chord[s % 3] + 14, 0), 1.6, 1.0), t0 + s * beat / 2, 0.14 * intensity,
                      pan=float(RNG.uniform(-0.7, 0.7)))
        elif style == "chiptune":
            for q in range(4):
                m.add(kick(0.18), t0 + q * beat, 0.6)
                m.add(hat(), t0 + q * beat + beat / 2, 0.16)
            arp = [chord[0], chord[1], chord[2], r + 7]
            for s in range(16):
                m.add(chip(deg(arp[s % 4] + 7, 1), beat / 4 * 0.9), t0 + s * beat / 4, 0.17 * intensity)
            for s in range(8):
                m.add(chip(deg(r - 7, 0), beat / 2 * 0.9, "tri"), t0 + s * beat / 2, 0.45)

    out = m.buf
    mixr = {"ambient": 0.4, "cinematic": 0.32, "upbeat": 0.12, "chiptune": 0.0}[style]
    if mixr:
        out = reverb(out, mixr, 2.2 if style != "upbeat" else 1.0)
    out = out[: int(dur * SR)]
    return out / (np.max(np.abs(out)) + 1e-9) * 0.9


# -------------------------------------------------------------------- sfx
def _band_sweep(n, f_from, f_to, width=0.35, bands=16):
    t = np.arange(n) / SR
    fc = f_from * (f_to / f_from) ** (t / (n / SR))
    base = noise(n)
    out = np.zeros(n)
    for c in np.geomspace(min(f_from, f_to) * 0.8, max(f_from, f_to) * 1.2, bands):
        band = fft_filter(base, lo=c / 1.4, hi=c * 1.4)
        out += band * np.exp(-((np.log(c) - np.log(fc)) ** 2) / (2 * width ** 2))
    return out


def sfx(name, freq=None, dur=None):
    t_ = lambda d: np.arange(int(d * SR)) / SR  # noqa: E731
    if name in ("whoosh", "whoosh_down"):
        d = dur or 1.0
        n = int(d * SR)
        a, b = (300, 4000) if name == "whoosh" else (4000, 300)
        return _band_sweep(n, a, b) * np.sin(np.pi * t_(d) / d) ** 2
    if name == "riser":
        d = dur or 2.5
        n = int(d * SR)
        t = t_(d)
        tone = osc("sine", 200 * (6 ** (t / d)), n) * 0.25
        sig = (_band_sweep(n, 250, 6000, 0.5) + tone * 60) * (t / d) ** 2
        return sig * np.minimum(1, (d - t) / 0.04)
    if name == "impact":
        d = dur or 2.0
        t = t_(d)
        f = 28 + 100 * np.exp(-t * 7)
        body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 2.2)
        return body + fft_filter(noise(len(t)), hi=1800) * np.exp(-t * 6) * 0.6
    if name == "chime":
        d = dur or 2.0
        t = t_(d)
        f0 = freq or 880
        sig = np.zeros(len(t))
        for r, a, dc in [(1, 1, 2.2), (2.0, .5, 3.5), (2.76, .35, 4.5), (5.4, .2, 6)]:
            sig += a * np.sin(2 * np.pi * f0 * r * t) * np.exp(-t * dc)
        return sig * np.minimum(1, t / 0.002)
    if name == "pop":
        d = dur or 0.15
        t = t_(d)
        f = 150 + (freq or 700) * np.exp(-t * 25)
        return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 30)
    if name in ("click", "tick"):
        d = dur or 0.05
        n = int(d * SR)
        t = t_(d)
        hi_ = 2500 if name == "click" else 5000
        return (fft_filter(noise(n), lo=hi_ / 2) * np.exp(-t * 300)
                + np.sin(2 * np.pi * (freq or hi_) * t) * np.exp(-t * 500) * 0.4)
    if name == "beep":
        d = dur or 0.18
        n = int(d * SR)
        return osc("sine", freq or 1000, n) * env(n, 0.005, 0.01, 0.9, 0.03)
    if name == "success":
        out = np.zeros(int(1.6 * SR))
        for i, f in enumerate([523.25, 659.25, 783.99, 1046.5]):
            c = sfx("chime", f, 1.2)
            s = int(i * 0.09 * SR)
            out[s:s + len(c)] += c[: len(out) - s] * 0.6
        return out
    if name == "error":
        n = int(0.15 * SR)
        beep_ = fft_filter(osc("square", freq or 180, n), hi=1200) * env(n, 0.003, 0.01, 0.9, 0.02)
        out = np.zeros(int(0.5 * SR))
        out[:n] += beep_
        out[int(0.23 * SR):int(0.23 * SR) + n] += beep_
        return out
    if name == "typing":
        d = dur or 3.0
        out = np.zeros(int(d * SR))
        t = 0.0
        while t < d - 0.06:
            c = sfx("click") * float(RNG.uniform(0.5, 1.0))
            i = int(t * SR)
            out[i:i + len(c)] += c[: len(out) - i]
            t += float(RNG.uniform(0.045, 0.11))
        return out
    raise SystemExit(f"Unknown sfx '{name}'. Available: {', '.join(SFX_NAMES)}")


SFX_NAMES = ["whoosh", "whoosh_down", "riser", "impact", "chime", "pop", "click",
             "tick", "beep", "success", "error", "typing"]


# ----------------------------------------------------------------- master
def write_wav(path, stereo):
    pcm = (np.clip(stereo, -1, 1) * 32767).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


def build_master(total, music_spec=None, sfx_list=None, out_path="master.wav",
                 music_volume=0.5, sfx_volume=0.7, fade_in=0.5, fade_out=1.5, seed=0):
    """Render music + sfx events to one stereo WAV exactly `total` seconds long."""
    n = int(total * SR)
    master = np.zeros((n, 2))
    if music_spec:
        spec = dict(music_spec)
        spec.setdefault("seed", seed)
        mus = music(dur=total, **spec)
        master[: len(mus)] += mus * music_volume
    if sfx_list:
        seed_all(seed + 101)
        bus = Mix(total + 3.0)
        for ev in sfx_list:
            if isinstance(ev, str):
                ev = {"type": ev}
            sig = sfx(ev["type"], ev.get("freq"), ev.get("duration"))
            sig = sig / (np.max(np.abs(sig)) + 1e-9)
            bus.add(sig, float(ev.get("at", 0)), float(ev.get("volume", 1.0)) * sfx_volume,
                    float(ev.get("pan", 0)))
        bus.buf = reverb(bus.buf, 0.12, 1.2)
        master += bus.buf[:n]
    fi, fo = int(fade_in * SR), int(fade_out * SR)
    if fi:
        master[:fi] *= np.linspace(0, 1, fi)[:, None]
    if fo:
        master[-fo:] *= np.linspace(1, 0, fo)[:, None]
    peak = np.max(np.abs(master))
    if peak > 0.97:
        master *= 0.97 / peak
    write_wav(out_path, master)
    return out_path


# -------------------------------------------------------------------- CLI
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    pm = sub.add_parser("music")
    pm.add_argument("-s", "--style", default="ambient", choices=list(STYLE_DEFAULTS))
    pm.add_argument("-d", "--duration", type=float, default=20)
    pm.add_argument("-k", "--key", default="A", choices=list(NOTE))
    pm.add_argument("--scale", choices=list(SCALES))
    pm.add_argument("--bpm", type=float)
    pm.add_argument("--seed", type=int, default=0)
    pm.add_argument("-o", "--out", required=True)
    ps = sub.add_parser("sfx")
    ps.add_argument("name", choices=SFX_NAMES)
    ps.add_argument("--freq", type=float)
    ps.add_argument("--duration", type=float)
    ps.add_argument("--seed", type=int, default=0)
    ps.add_argument("-o", "--out", required=True)
    pj = sub.add_parser("spec")
    pj.add_argument("json")
    pj.add_argument("-o", "--out", required=True)
    sub.add_parser("list")
    a = ap.parse_args()

    if a.cmd == "list":
        print("music styles:", ", ".join(STYLE_DEFAULTS))
        print("scales:", ", ".join(SCALES))
        print("sfx:", ", ".join(SFX_NAMES))
        return
    elif a.cmd == "music":
        build_master(a.duration, dict(style=a.style, key=a.key, scale=a.scale, bpm=a.bpm),
                     out_path=a.out, music_volume=1.0, seed=a.seed, fade_in=0.3)
    elif a.cmd == "sfx":
        seed_all(a.seed)
        s = sfx(a.name, a.freq, a.duration)
        s = s / (np.max(np.abs(s)) + 1e-9) * 0.9
        write_wav(a.out, np.stack([s, s], axis=1))
    elif a.cmd == "spec":
        sp = json.load(open(a.json, encoding="utf-8"))
        build_master(float(sp["duration"]), sp.get("music"), sp.get("sfx"), a.out,
                     sp.get("music_volume", 0.5), sp.get("sfx_volume", 0.7),
                     sp.get("fade_in", 0.5), sp.get("fade_out", 1.5), sp.get("seed", 0))
    print("wrote", a.out)


if __name__ == "__main__":
    sys.exit(main())
