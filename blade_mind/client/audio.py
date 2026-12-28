"""Procedural combat audio for BLADE-MIND: every SFX is synthesized in memory with numpy.

No external wav files. Safe on headless CI: if no audio device is available the manager
silently degrades to ``enabled=False`` (waveforms are still synthesized and inspectable).
"""

from __future__ import annotations

import math
from typing import Callable, Dict, Iterable, List, Optional, Tuple

import numpy as np

from blade_mind.core.types import CombatEvent, EventType

SAMPLE_RATE: int = 44100


# ---------------------------------------------------------------------------
# DSP helpers (all return float64 mono arrays in roughly [-1, 1])
# ---------------------------------------------------------------------------
def _time(dur: float) -> np.ndarray:
    return np.arange(int(SAMPLE_RATE * dur), dtype=np.float64) / SAMPLE_RATE


def _noise(n: int, rng: np.random.Generator) -> np.ndarray:
    return rng.uniform(-1.0, 1.0, n)


def _bandpass(x: np.ndarray, lo: float, hi: float) -> np.ndarray:
    """Zero-phase FFT band-pass with soft raised-cosine skirts."""
    spec = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(len(x), 1.0 / SAMPLE_RATE)
    mask = np.ones_like(freqs)
    if lo > 0:
        w = max(lo * 0.4, 20.0)
        mask *= np.clip((freqs - (lo - w)) / (2 * w), 0.0, 1.0)
    if hi < SAMPLE_RATE / 2:
        w = max(hi * 0.3, 20.0)
        mask *= np.clip(((hi + w) - freqs) / (2 * w), 0.0, 1.0)
    return np.fft.irfft(spec * mask, len(x))


def _lowpass(x: np.ndarray, hi: float) -> np.ndarray:
    return _bandpass(x, 0.0, hi)


def _highpass(x: np.ndarray, lo: float) -> np.ndarray:
    return _bandpass(x, lo, SAMPLE_RATE / 2)


def _exp_env(t: np.ndarray, decay: float, attack: float = 0.002) -> np.ndarray:
    env = np.exp(-t / max(decay, 1e-4))
    if attack > 0:
        env *= 1.0 - np.exp(-t / attack)
    return env


def _bell_env(t: np.ndarray, peak: float, total: float) -> np.ndarray:
    """Smooth asymmetric swell used by whooshes (peak at ``peak`` fraction)."""
    u = np.clip(t / max(total, 1e-4), 0.0, 1.0)
    rise = np.sin(0.5 * math.pi * np.clip(u / peak, 0.0, 1.0)) ** 2
    fall = np.cos(0.5 * math.pi * np.clip((u - peak) / (1.0 - peak), 0.0, 1.0)) ** 2
    return np.where(u < peak, rise, fall)


def _sine(freq, t: np.ndarray, phase: float = 0.0) -> np.ndarray:
    freq_arr = np.asarray(freq, dtype=np.float64)
    if freq_arr.ndim == 0:
        return np.sin(2 * math.pi * float(freq_arr) * t + phase)
    ph = 2 * math.pi * np.cumsum(freq_arr) / SAMPLE_RATE
    return np.sin(ph + phase)


def _sweep(f0: float, f1: float, t: np.ndarray, curve: float = 1.0) -> np.ndarray:
    u = np.clip(t / max(t[-1], 1e-6), 0.0, 1.0) ** curve
    return f0 + (f1 - f0) * u


def _bell(t: np.ndarray, fc: float, partials: Iterable[Tuple[float, float, float]]) -> np.ndarray:
    """Inharmonic bell: partials are (freq_ratio, amplitude, decay_seconds)."""
    out = np.zeros_like(t)
    for ratio, amp, decay in partials:
        out += amp * _sine(fc * ratio, t) * _exp_env(t, decay, 0.0008)
    return out


_METAL = ((1.0, 1.0, 0.55), (2.76, 0.7, 0.38), (5.40, 0.5, 0.26), (8.93, 0.32, 0.18), (13.3, 0.18, 0.1))
_JADE = ((1.0, 1.0, 0.5), (2.0, 0.35, 0.3), (3.0, 0.16, 0.18), (4.17, 0.1, 0.1))
_GONG = ((1.0, 1.0, 1.6), (1.51, 0.7, 1.3), (2.0, 0.6, 1.1), (2.63, 0.45, 0.9), (3.87, 0.3, 0.6), (5.2, 0.18, 0.4))


def _pad(*layers: Tuple[np.ndarray, float, float]) -> np.ndarray:
    """Mix (signal, gain, start_seconds) layers into one buffer."""
    end = max(int(start * SAMPLE_RATE) + len(sig) for sig, _g, start in layers)
    out = np.zeros(end, dtype=np.float64)
    for sig, gain, start in layers:
        i = int(start * SAMPLE_RATE)
        out[i : i + len(sig)] += sig * gain
    return out


def _fade_edges(x: np.ndarray, ms: float = 3.0) -> np.ndarray:
    n = min(int(SAMPLE_RATE * ms / 1000.0), len(x) // 2)
    if n > 0:
        ramp = np.linspace(0.0, 1.0, n)
        x[:n] *= ramp
        x[-n:] *= ramp[::-1]
    return x


def _norm(x: np.ndarray, peak: float = 0.9) -> np.ndarray:
    m = float(np.max(np.abs(x))) if len(x) else 0.0
    return x * (peak / m) if m > 1e-9 else x


# ---------------------------------------------------------------------------
# Individual sound recipes
# ---------------------------------------------------------------------------
def _snd_whoosh(rng, dur=0.30, lo=1100.0, hi=6500.0, level=1.0) -> np.ndarray:
    t = _time(dur)
    body = _bandpass(_noise(len(t), rng), lo, hi) * _bell_env(t, 0.38, dur)
    air = _sine(_sweep(700, 2600, t), t) * _bell_env(t, 0.35, dur) * 0.10
    hiss = _highpass(_noise(len(t), rng), 5000) * _bell_env(t, 0.3, dur) * 0.25
    return _norm(body + air + hiss, 0.8 * level)


def _snd_white_hit(rng) -> np.ndarray:
    t = _time(0.26)
    thud = _sine(_sweep(190, 52, t, 0.45), t) * _exp_env(t, 0.07)
    slash = _bandpass(_noise(len(t), rng), 1800, 9000) * _exp_env(t, 0.035, 0.0003)
    snap = _bandpass(_noise(len(t), rng), 300, 1200) * _exp_env(t, 0.06)
    return _norm(thud * 1.0 + slash * 0.8 + snap * 0.4, 0.9)


def _snd_clash(rng) -> np.ndarray:
    t = _time(1.0)
    tr_t = t[: int(SAMPLE_RATE * 0.05)]
    transient = _highpass(_noise(len(tr_t), rng), 2500) * _exp_env(tr_t, 0.012, 0.0002)
    ring = _bell(t, 1320.0, _METAL) + 0.55 * _bell(t, 2090.0, _METAL)
    fm = _sine(1760 + 420 * _sine(2.4 * 1760, t) * _exp_env(t, 0.09, 0.0), t) * _exp_env(t, 0.3, 0.0005)
    sig = ring * 0.5 + fm * 0.35
    sig[: len(transient)] += transient * 0.9
    return _norm(_fade_edges(sig), 0.9)


def _snd_charge_start(rng) -> np.ndarray:
    t = _time(0.55)
    trem = 0.75 + 0.25 * _sine(9.0, t)
    hum = (_sine(98.0, t) + 0.5 * _sine(147.0, t) + 0.25 * _sine(196.0, t)) * trem
    wind = _bandpass(_noise(len(t), rng), 200, 700) * 0.18
    env = _bell_env(t, 0.55, 0.55)
    return _norm(_fade_edges((hum + wind) * env), 0.55)


def _snd_chime_single(f=1568.0, dur=0.7) -> np.ndarray:
    t = _time(dur)
    return _norm(_fade_edges(_bell(t, f, _JADE)), 0.85)


def _snd_chime_double() -> np.ndarray:
    a = _snd_chime_single(1760.0, 0.55)
    b = _snd_chime_single(2349.0, 0.75)
    return _norm(_pad((a, 0.85, 0.0), (b, 1.0, 0.13)), 0.9)


def _snd_blue_release(rng, heavy=False) -> np.ndarray:
    dur = 0.75 if heavy else 0.6
    t = _time(dur)
    sweep = _bandpass(_noise(len(t), rng), 600, 9000) * _bell_env(t, 0.2, dur) * 0.9
    saw_f = _sweep(210, 55, t, 0.5)
    saw = np.tanh(3.0 * _sine(saw_f, t)) * _exp_env(t, 0.22, 0.001)
    sub = _sine(_sweep(95, 38, t, 0.4), t) * _exp_env(t, 0.2, 0.001) * (1.4 if heavy else 1.0)
    crackle_mask = (rng.uniform(0, 1, len(t)) > 0.9965).astype(np.float64)
    crackle = _highpass(np.convolve(crackle_mask * rng.uniform(-1, 1, len(t)), np.hanning(7), "same"), 2000)
    crackle *= _exp_env(t, 0.25, 0.0) * 6.0
    zap = _sine(_sweep(3200, 400, t, 0.35), t) * _exp_env(t, 0.1, 0.0005) * 0.35
    return _norm(_fade_edges(sweep + saw * 0.6 + sub * 0.8 + crackle * 0.5 + zap), 0.92)


def _snd_parry_start(rng) -> np.ndarray:
    t = _time(0.2)
    scrape = _highpass(_noise(len(t), rng), 3200) * _bell_env(t, 0.3, 0.2) * 0.6
    tick = _bell(t, 2480.0, ((1.0, 1.0, 0.07), (2.76, 0.5, 0.05), (5.4, 0.3, 0.03)))
    return _norm(_fade_edges(scrape + tick * 0.7), 0.7)


def _snd_parry_success(rng) -> np.ndarray:
    t = _time(1.2)
    ring = (
        _bell(t, 2637.0, ((1.0, 1.0, 0.9), (2.01, 0.5, 0.6), (3.99, 0.3, 0.35)))
        + 0.7 * _bell(t, 3520.0, ((1.0, 1.0, 0.75), (2.4, 0.4, 0.4)))
        + 0.45 * _bell(t, 5274.0, ((1.0, 1.0, 0.5),))
        + 0.4 * _bell(t, 1318.0, _METAL)
    )
    ring *= 0.35
    tt = t[: int(SAMPLE_RATE * 0.06)]
    crack = _highpass(_noise(len(tt), rng), 1800) * _exp_env(tt, 0.014, 0.0002)
    thump_t = t[: int(SAMPLE_RATE * 0.35)]
    thump = _sine(_sweep(150, 48, thump_t, 0.4), thump_t) * _exp_env(thump_t, 0.09, 0.001)
    sig = ring.copy()
    sig[: len(crack)] += crack * 1.0
    sig[: len(thump)] += thump * 1.3
    return _norm(_fade_edges(sig), 0.95)


def _snd_execution(rng) -> np.ndarray:
    t = _time(1.7)
    gong = _bell(t, 118.0, _GONG) * 0.6
    boom_t = t[: int(SAMPLE_RATE * 0.6)]
    boom = _sine(_sweep(80, 32, boom_t, 0.5), boom_t) * _exp_env(boom_t, 0.28, 0.002) * 1.4
    cut_t = t[: int(SAMPLE_RATE * 0.22)]
    cut = _bandpass(_noise(len(cut_t), rng), 1200, 10000) * _bell_env(cut_t, 0.25, 0.22)
    cut2 = _bandpass(_noise(len(cut_t), rng), 1500, 11000) * _bell_env(cut_t, 0.25, 0.22)
    sig = gong.copy()
    sig[: len(boom)] += boom
    sig[: len(cut)] += cut * 0.8
    off = int(SAMPLE_RATE * 0.12)
    sig[off : off + len(cut2)] += cut2 * 0.8
    return _norm(_fade_edges(sig), 0.95)


def _snd_dodge(rng) -> np.ndarray:
    t = _time(0.3)
    base = _bandpass(_noise(len(t), rng), 500, 3200) * _bell_env(t, 0.45, 0.3)
    air = _highpass(_noise(len(t), rng), 4500) * _bell_env(t, 0.4, 0.3) * 0.15
    return _norm(_fade_edges(base + air), 0.6)


def _snd_grapple_launch(rng) -> np.ndarray:
    t = _time(0.42)
    rate = _sweep(28.0, 110.0, t, 1.0)
    phase = np.cumsum(rate) / SAMPLE_RATE
    clicks = (np.diff(np.floor(phase), prepend=0.0) > 0).astype(np.float64)
    ratchet = _bandpass(np.convolve(clicks, np.hanning(24), "same"), 1500, 9000)
    ratchet = _norm(ratchet, 1.0) * np.linspace(0.4, 1.0, len(t))
    zip_t = _sine(_sweep(500, 2600, t, 0.7), t) * _bell_env(t, 0.7, 0.42) * 0.25
    air = _bandpass(_noise(len(t), rng), 1500, 7000) * _bell_env(t, 0.6, 0.42) * 0.3
    return _norm(_fade_edges(ratchet * 0.8 + zip_t + air), 0.8)


def _snd_grapple_enemy(rng) -> np.ndarray:
    t = _time(0.5)
    clink = _bell(t, 1900.0, ((1.0, 1.0, 0.12), (2.76, 0.6, 0.07), (5.4, 0.3, 0.04)))
    thud = _sine(_sweep(130, 55, t, 0.5), t) * _exp_env(t, 0.08, 0.001)
    snap = _highpass(_noise(len(t), rng), 3000) * _exp_env(t, 0.02, 0.0002)
    return _norm(_fade_edges(clink * 0.6 + thud * 0.9 + snap * 0.5), 0.88)


def _snd_grapple_pillar(rng) -> np.ndarray:
    t = _time(0.5)
    stone = _bandpass(_noise(len(t), rng), 800, 4200) * _exp_env(t, 0.03, 0.0003)
    clink = _bell(t, 2800.0, ((1.0, 1.0, 0.22), (2.3, 0.45, 0.12), (4.1, 0.3, 0.06)))
    thud = _sine(_sweep(110, 50, t, 0.5), t) * _exp_env(t, 0.07, 0.001)
    return _norm(_fade_edges(stone * 0.7 + clink * 0.55 + thud * 0.7), 0.85)


def _snd_break_f(rng) -> np.ndarray:
    t = _time(0.8)
    burst = _lowpass(_noise(len(t), rng), 4000) * _exp_env(t, 0.18, 0.001)
    burst2 = _highpass(_noise(len(t), rng), 3000) * _exp_env(t, 0.07, 0.0005)
    boom = _sine(_sweep(120, 36, t, 0.4), t) * _exp_env(t, 0.25, 0.001) * 1.3
    ring_t = _sine(_sweep(1200, 2400, t, 0.3), t) * _exp_env(t, 0.12, 0.0005) * 0.25
    return _norm(_fade_edges(burst * 0.8 + burst2 * 0.5 + boom + ring_t), 0.95)


def _snd_ultimate(rng) -> np.ndarray:
    t = _time(2.0)
    roar = _bandpass(_noise(len(t), rng), 120, 2400) * _bell_env(t, 0.25, 2.0) * 0.8
    growl = np.tanh(2.5 * _sine(_sweep(48, 96, t, 0.5), t)) * _bell_env(t, 0.3, 2.0) * 0.7
    gong = _bell(t, 156.0, _GONG) * 0.7
    shimmer = _bell(t, 1046.0, _JADE) * 0.12
    flame = _highpass(_noise(len(t), rng), 3500) * _bell_env(t, 0.2, 2.0) * 0.18
    return _norm(_fade_edges(roar + growl + gong + shimmer + flame), 0.95)


def _snd_gong(dur=2.0, fc=175.0, double=False) -> np.ndarray:
    t = _time(dur)
    swell = 1.0 - np.exp(-t / 0.03)
    detune = _bell(t, fc, _GONG) + 0.5 * _bell(t, fc * 1.012, _GONG)
    low = _sine(fc / 2, t) * _exp_env(t, 0.9, 0.002) * 0.4
    sig = (detune * swell + low) * 0.5
    if double:
        sig = _pad((sig, 1.0, 0.0), (sig * 0.85, 1.0, 0.55))
    return _norm(_fade_edges(sig, 8.0), 0.9)


def _snd_armor(rng) -> np.ndarray:
    t = _time(0.3)
    clink = _bell(t, 1150.0, ((1.0, 1.0, 0.1), (2.76, 0.5, 0.06), (5.4, 0.3, 0.04)))
    thud = _sine(_sweep(120, 60, t, 0.5), t) * _exp_env(t, 0.06, 0.001)
    return _norm(_fade_edges(clink * 0.6 + thud * 0.9), 0.75)


def _snd_whiff(rng) -> np.ndarray:
    t = _time(0.22)
    sig = _bandpass(_noise(len(t), rng), 400, 1800) * _bell_env(t, 0.35, 0.22)
    sig += _sine(_sweep(320, 180, t), t) * _exp_env(t, 0.08) * 0.3
    return _norm(_fade_edges(sig), 0.4)


def _snd_bait(rng) -> np.ndarray:
    a = _snd_chime_single(1397.0, 0.35)
    b = _snd_chime_single(1865.0, 0.45)
    c = _snd_chime_single(2794.0, 0.6)
    return _norm(_pad((a, 0.7, 0.0), (b, 0.85, 0.09), (c, 1.0, 0.18)), 0.85)


def _snd_chain_slack(rng) -> np.ndarray:
    t = _time(0.3)
    clicks = (rng.uniform(0, 1, len(t)) > 0.994).astype(np.float64)
    sig = _bandpass(np.convolve(clicks, np.hanning(18), "same"), 1200, 7000) * _exp_env(t, 0.12, 0.0)
    return _norm(_fade_edges(sig), 0.45)


# ---------------------------------------------------------------------------
# v2.0 sounds: healing, multi-floor, soul bloom, aegis shatter, UI
# ---------------------------------------------------------------------------
def _snd_heal_start(rng) -> np.ndarray:
    """Gentle jade wind chime: three soft rising bell taps with airy shimmer."""
    notes = ((1568.0, 0.0, 0.8), (1976.0, 0.11, 0.85), (2349.0, 0.22, 1.0))
    layers = []
    for f, st, g in notes:
        t = _time(0.9)
        layers.append((_bell(t, f, _JADE) * _exp_env(t, 0.5, 0.0), g * 0.9, st))
    t = _time(0.9)
    air = _bandpass(_noise(len(t), rng), 3000, 8000) * _bell_env(t, 0.3, 0.9) * 0.07
    layers.append((air, 1.0, 0.0))
    return _norm(_fade_edges(_pad(*layers)), 0.7)


def _snd_heal_complete(rng) -> np.ndarray:
    """Warm restorative major chord (C-E-G-C) with a soft pad swell."""
    layers = []
    for f, st, g in ((523.25, 0.0, 1.0), (659.25, 0.07, 0.9), (783.99, 0.14, 0.85), (1046.5, 0.21, 0.7)):
        t = _time(1.5)
        tone = (_sine(f, t) + 0.35 * _sine(f * 2.0, t) + 0.12 * _sine(f * 3.0, t)) * _exp_env(t, 0.75, 0.01)
        layers.append((tone, g * 0.5, st))
    t = _time(1.5)
    glint = _bell(t, 2093.0, _JADE) * 0.2
    layers.append((glint, 1.0, 0.25))
    return _norm(_fade_edges(_pad(*layers), 6.0), 0.85)


def _snd_heal_interrupted(rng) -> np.ndarray:
    """Glass crack: sharp high-passed transient, falling shard ring, tiny tinkles."""
    t = _time(0.55)
    crack = _highpass(_noise(len(t), rng), 3500) * _exp_env(t, 0.018, 0.0001)
    ring = _bell(t, 3150.0, ((1.0, 1.0, 0.18), (2.3, 0.5, 0.1), (4.7, 0.3, 0.06))) * 0.5
    drop = _sine(_sweep(2200, 700, t, 0.5), t) * _exp_env(t, 0.06, 0.0003) * 0.3
    tinkle = np.zeros(len(t))
    for k in range(4):
        off = int(SAMPLE_RATE * (0.05 + 0.06 * k + 0.01 * rng.uniform()))
        n = int(SAMPLE_RATE * 0.12)
        tt = np.arange(n) / SAMPLE_RATE
        tinkle[off : off + n] += _sine(rng.uniform(3500, 6500), tt)[: len(tinkle) - off] * _exp_env(tt, 0.03, 0.0002)[: len(tinkle) - off] * 0.25
    return _norm(_fade_edges(crack * 0.9 + ring + drop + tinkle), 0.85)


def _snd_floor_change(rng) -> np.ndarray:
    """Wooden staircase footsteps followed by a soft sliding-door whoosh."""
    layers = []
    for k in range(4):
        t = _time(0.16)
        thump = _sine(_sweep(170 - k * 6, 90, t, 0.5), t) * _exp_env(t, 0.04, 0.0008)
        knock = _bandpass(_noise(len(t), rng), 500, 2400) * _exp_env(t, 0.02, 0.0003) * 0.6
        layers.append((thump + knock, 0.8 - 0.05 * k, 0.12 * k))
    t = _time(0.4)
    slide = _bandpass(_noise(len(t), rng), 300, 1800) * _bell_env(t, 0.5, 0.4) * 0.5
    layers.append((slide, 0.6, 0.48))
    return _norm(_fade_edges(_pad(*layers)), 0.7)


def _snd_bloom_pickup(rng) -> np.ndarray:
    """Bright lotus chime: ascending pentatonic sparkle."""
    layers = []
    for k, f in enumerate((1318.5, 1760.0, 2093.0, 2637.0)):
        t = _time(0.9)
        layers.append((_bell(t, f, _JADE) * _exp_env(t, 0.55, 0.0), 0.9 - 0.08 * k, 0.07 * k))
    return _norm(_fade_edges(_pad(*layers)), 0.85)


def _snd_aegis_broken(rng) -> np.ndarray:
    """Massive crystal-bronze shatter boom: sub boom + bronze gong + cascading glass shards."""
    t = _time(2.2)
    boom_t = t[: int(SAMPLE_RATE * 0.9)]
    boom = _sine(_sweep(95, 28, boom_t, 0.45), boom_t) * _exp_env(boom_t, 0.32, 0.002) * 1.6
    gong = _bell(t, 92.0, _GONG) * 0.7
    crash_t = t[: int(SAMPLE_RATE * 0.5)]
    crash = _bandpass(_noise(len(crash_t), rng), 800, 9000) * _exp_env(crash_t, 0.15, 0.0005) * 1.0
    sig = gong.copy()
    sig[: len(boom)] += boom
    sig[: len(crash)] += crash
    for k in range(14):
        off = int(SAMPLE_RATE * (0.02 + 0.045 * k + 0.02 * rng.uniform()))
        n = int(SAMPLE_RATE * 0.35)
        tt = np.arange(n) / SAMPLE_RATE
        shard = _bell(tt, rng.uniform(2600, 7800), ((1.0, 1.0, 0.12), (2.4, 0.4, 0.07)))
        end = min(len(sig), off + n)
        sig[off:end] += shard[: end - off] * (0.45 * (1.0 - k / 18.0))
    return _norm(_fade_edges(sig, 5.0), 1.0)


def _snd_shrine_pickup(rng) -> np.ndarray:
    """Resonant sword-spirit chime: shimmering fifth chord + steel blade ring."""
    layers = []
    for k, f in enumerate((880.0, 1318.5, 1760.0, 2637.0)):
        t = _time(0.95)
        layers.append((_bell(t, f, _METAL) * _exp_env(t, 0.48, 0.001), 0.72 - 0.08 * k, 0.05 * k))
    air = _bandpass(_noise(int(SAMPLE_RATE * 0.6), rng), 2000, 7500) * _bell_env(_time(0.6), 0.25, 0.6) * 0.14
    layers.append((air, 1.0, 0.0))
    return _norm(_fade_edges(_pad(*layers)), 0.85)


def _snd_chuangbu(rng) -> np.ndarray:
    """Fist-blade Chuangbu burst dash: tight snappy air whip + metallic knuckle clack."""
    t = _time(0.24)
    whoosh = _bandpass(_noise(len(t), rng), 900, 5200) * _exp_env(t, 0.06, 0.0005)
    snap = _sine(_sweep(1600, 520, t, 0.5), t) * _exp_env(t, 0.025, 0.0002) * 0.45
    return _norm(_fade_edges(whoosh * 0.9 + snap), 0.78)


def _snd_fireball_hit(rng) -> np.ndarray:
    """Roaring fireball impact: deep sub boom + blazing crackle."""
    t = _time(0.55)
    boom = _sine(_sweep(130, 34, t, 0.45), t) * _exp_env(t, 0.22, 0.001) * 1.4
    roar = _lowpass(_noise(len(t), rng), 1800) * _exp_env(t, 0.16, 0.002) * 0.9
    crackle = _highpass(_noise(len(t), rng), 2800) * _exp_env(t, 0.08, 0.0005) * 0.45
    return _norm(_fade_edges(boom + roar + crackle), 0.92)


def _snd_ice_shatter(rng) -> np.ndarray:
    """Crisp crystalline ice burst."""
    t = _time(0.48)
    crack = _highpass(_noise(len(t), rng), 3200) * _exp_env(t, 0.04, 0.0003) * 0.9
    chime = _bell(t, 2480.0, ((1.0, 0.9, 0.24), (1.76, 0.6, 0.16), (3.1, 0.35, 0.10)))
    return _norm(_fade_edges(crack + chime * 0.65), 0.85)


def _snd_tether_lock(rng) -> np.ndarray:
    """Eerie crimson serpent-eye lock drone."""
    t = _time(0.65)
    tone = (_sine(_sweep(220, 440, t, 0.6), t) + 0.4 * _sine(_sweep(330, 660, t, 0.6), t)) * _bell_env(t, 0.35, 0.65)
    hiss = _bandpass(_noise(len(t), rng), 1400, 4200) * _bell_env(t, 0.3, 0.65) * 0.22
    return _norm(_fade_edges(tone * 0.8 + hiss), 0.78)


def _snd_ui_click(rng) -> np.ndarray:
    """Crisp woodblock click."""
    t = _time(0.12)
    wood = _sine(_sweep(950, 620, t, 0.4), t) * _exp_env(t, 0.022, 0.0002)
    body = _sine(430.0, t) * _exp_env(t, 0.03, 0.0003) * 0.5
    tick = _bandpass(_noise(len(t), rng), 1800, 6000) * _exp_env(t, 0.006, 0.0001) * 0.6
    return _norm(_fade_edges(wood + body + tick, 1.0), 0.7)


# name -> (builder, gain)
def _recipes() -> Dict[str, Tuple[Callable[[np.random.Generator], np.ndarray], float]]:
    return {
        "white_swing": (lambda r: _snd_whoosh(r), 0.75),
        "white_hit": (_snd_white_hit, 0.95),
        "clash": (_snd_clash, 0.9),
        "charge_start": (_snd_charge_start, 0.55),
        "chime1": (lambda r: _snd_chime_single(), 0.8),
        "chime2": (lambda r: _snd_chime_double(), 0.85),
        "blue_release": (lambda r: _snd_blue_release(r, False), 0.95),
        "blue_hit": (lambda r: _snd_blue_release(r, True), 1.0),
        "armor": (_snd_armor, 0.8),
        "parry_start": (_snd_parry_start, 0.65),
        "parry_success": (_snd_parry_success, 1.0),
        "whiff": (_snd_whiff, 0.5),
        "execution": (_snd_execution, 1.0),
        "dodge": (_snd_dodge, 0.6),
        "bait": (_snd_bait, 0.8),
        "grapple_launch": (_snd_grapple_launch, 0.8),
        "grapple_enemy": (_snd_grapple_enemy, 0.9),
        "grapple_pillar": (_snd_grapple_pillar, 0.9),
        "chain_slack": (_snd_chain_slack, 0.5),
        "break_f": (_snd_break_f, 1.0),
        "ultimate": (_snd_ultimate, 1.0),
        "round_end": (lambda r: _snd_gong(1.8, 175.0), 0.85),
        "match_end": (lambda r: _snd_gong(2.8, 147.0, double=True), 0.9),
        "heal_start": (_snd_heal_start, 0.7),
        "heal_complete": (_snd_heal_complete, 0.85),
        "heal_interrupted": (_snd_heal_interrupted, 0.8),
        "floor_change": (_snd_floor_change, 0.7),
        "bloom_pickup": (_snd_bloom_pickup, 0.85),
        "aegis_broken": (_snd_aegis_broken, 1.0),
        "shrine_pickup": (_snd_shrine_pickup, 0.85),
        "chuangbu": (_snd_chuangbu, 0.82),
        "fireball_hit": (_snd_fireball_hit, 0.92),
        "ice_shatter": (_snd_ice_shatter, 0.85),
        "tether_lock": (_snd_tether_lock, 0.78),
        "ui_click": (_snd_ui_click, 0.7),
    }


EVENT_TO_SOUND: Dict[EventType, str] = {
    EventType.WHITE_SWING: "white_swing",
    EventType.WHITE_HIT: "white_hit",
    EventType.CLASH: "clash",
    EventType.CHARGE_START: "charge_start",
    EventType.CHARGE_TIER1: "chime1",
    EventType.CHARGE_TIER2: "chime2",
    EventType.BLUE_RELEASE: "blue_release",
    EventType.BLUE_HIT: "blue_hit",
    EventType.BLUE_ARMOR_ABSORB: "armor",
    EventType.PARRY_START: "parry_start",
    EventType.PARRY_SUCCESS: "parry_success",
    EventType.PARRY_WHIFF: "whiff",
    EventType.EXECUTION_HIT: "execution",
    EventType.DODGE_START: "dodge",
    EventType.CHARGE_DODGE_CANCEL: "dodge",
    EventType.FEINT_BAIT_SUCCESS: "bait",
    EventType.GRAPPLE_LAUNCH: "grapple_launch",
    EventType.GRAPPLE_HIT_ENEMY: "grapple_enemy",
    EventType.GRAPPLE_HIT_PILLAR: "grapple_pillar",
    EventType.GRAPPLE_MISS: "chain_slack",
    EventType.BREAK_F_TRIGGER: "break_f",
    EventType.ULTIMATE_V_TRIGGER: "ultimate",
    EventType.ROUND_END: "round_end",
    EventType.MATCH_END: "match_end",
    EventType.HEAL_START: "heal_start",
    EventType.HEAL_COMPLETE: "heal_complete",
    EventType.HEAL_INTERRUPTED: "heal_interrupted",
    EventType.FLOOR_CHANGE: "floor_change",
    EventType.SOUL_BLOOM_PICKUP: "bloom_pickup",
    EventType.AEGIS_BROKEN: "aegis_broken",
    EventType.SHRINE_PICKUP: "shrine_pickup",
    EventType.CHUANG_BU: "chuangbu",
    EventType.HERO_TETHER_LOCK: "tether_lock",
    EventType.HERO_TETHER_DETONATE: "aegis_broken",
    EventType.HERO_TETHER_BREAK: "heal_interrupted",
    EventType.FIREBALL_HIT: "fireball_hit",
    EventType.ICE_SHATTER: "ice_shatter",
    EventType.FROST_DASH: "dodge",
    EventType.GROUND_GRAPPLE: "grapple_pillar",
    EventType.WEAPON_DROP: "armor",
    EventType.ITEM_PICKUP: "bloom_pickup",
    EventType.WEAPON_SWAP: "ui_click",
}


def _to_stereo_int16(mono: np.ndarray, gain: float, pan: float = 0.0, haas_ms: float = 0.6) -> np.ndarray:
    """Mono float -> (n, 2) int16 with constant-power pan and a tiny Haas widening."""
    mono = np.clip(mono * gain, -1.0, 1.0)
    angle = (pan + 1.0) * math.pi / 4.0
    left = mono * math.cos(angle)
    right = mono * math.sin(angle)
    d = int(SAMPLE_RATE * haas_ms / 1000.0)
    if d > 0 and len(mono) > d:
        right = np.concatenate([np.zeros(d), right[:-d]]) * 0.96 + right * 0.04
    st = np.stack([left, right], axis=1)
    return np.ascontiguousarray((np.clip(st, -1.0, 1.0) * 32000.0).astype(np.int16))


class SoundManager:
    """Synthesizes and plays all combat SFX. Never raises on missing audio hardware."""

    def __init__(self, volume: float = 0.8, enabled: bool = True, synthesize: bool = True) -> None:
        self.volume = float(volume)
        self.enabled = False
        self.waveforms: Dict[str, np.ndarray] = {}
        self.sounds: Dict[str, object] = {}
        self._pg = None
        self._last_play_frame: Dict[str, int] = {}
        self._frame = 0
        if synthesize:
            try:
                self._synthesize_all()
            except Exception:  # pragma: no cover - defensive
                self.waveforms = {}
        if enabled:
            self._init_mixer()

    # -- setup ---------------------------------------------------------------
    def _synthesize_all(self) -> None:
        rng = np.random.default_rng(20241226)
        for i, (name, (builder, gain)) in enumerate(_recipes().items()):
            mono = builder(np.random.default_rng(1000 + i))
            pan = {"white_swing": -0.15, "dodge": 0.2, "grapple_launch": 0.1}.get(name, 0.0)
            self.waveforms[name] = _to_stereo_int16(mono, gain, pan)
        del rng

    def _init_mixer(self) -> None:
        try:
            import pygame

            self._pg = pygame
            if not pygame.mixer.get_init():
                pygame.mixer.pre_init(SAMPLE_RATE, -16, 2, 512)
                pygame.mixer.init(SAMPLE_RATE, -16, 2, 512)
            if not pygame.mixer.get_init():
                return
            pygame.mixer.set_num_channels(24)
            for name, arr in self.waveforms.items():
                self.sounds[name] = self._make_sound(pygame, arr)
            self.enabled = bool(self.sounds)
        except Exception:
            self.enabled = False
            self.sounds = {}

    def _make_sound(self, pygame, arr: np.ndarray):
        init = pygame.mixer.get_init()
        data = arr
        if init:
            rate, _fmt, channels = init
            if rate != SAMPLE_RATE:
                n_out = int(len(arr) * rate / SAMPLE_RATE)
                idx = np.linspace(0, len(arr) - 1, n_out)
                data = np.stack(
                    [np.interp(idx, np.arange(len(arr)), arr[:, c]) for c in range(2)], axis=1
                ).astype(np.int16)
            if channels == 1:
                data = data.mean(axis=1, keepdims=True).astype(np.int16)
        return pygame.mixer.Sound(buffer=np.ascontiguousarray(data).tobytes())

    # -- public API ----------------------------------------------------------
    @property
    def sound_names(self) -> List[str]:
        return list(self.waveforms.keys())

    def set_volume(self, volume: float) -> None:
        self.volume = max(0.0, min(1.0, float(volume)))

    def play(self, name: str, volume: float = 1.0) -> bool:
        """Play a named sound. Returns False if skipped / unavailable."""
        if not self.enabled:
            return False
        snd = self.sounds.get(name)
        if snd is None:
            return False
        try:
            snd.set_volume(max(0.0, min(1.0, self.volume * volume)))
            snd.play()
            return True
        except Exception:
            return False

    def play_event(self, ev: CombatEvent) -> bool:
        name = EVENT_TO_SOUND.get(ev.event_type)
        if name is None:
            return False
        return self.play(name)

    def play_events(self, events: Iterable[CombatEvent]) -> int:
        """Play one frame of events (dedupes identical sounds within the same call)."""
        self._frame += 1
        played = set()
        count = 0
        for ev in events:
            name = EVENT_TO_SOUND.get(ev.event_type)
            if name is None or name in played:
                continue
            played.add(name)
            if self.play(name):
                count += 1
        return count

    def stop_all(self) -> None:
        if self.enabled and self._pg is not None:
            try:
                self._pg.mixer.stop()
            except Exception:
                pass
