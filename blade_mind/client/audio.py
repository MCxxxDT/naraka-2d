"""Warm Wuxia Procedural Audio Engine for BLADE-MIND v4.2 (numpy, zero external wavs).

Completely remastered DSP pipeline to eliminate aliasing, piercing sine whistles,
harsh white-noise hiss, and clipping:
  - Strict anti-aliasing partial cutoff (<= 4800 Hz on steel rings, <= 3400 Hz on impacts).
  - Warm bamboo/silk/wood foley via FFT soft low-pass + pink-weighted noise.
  - Subtle courtyard early-reflection reverb tail (19ms, 33ms, 51ms, 71ms taps).
  - Soft analog tanh limiter + conservative headroom (0.38-0.74 peak) + per-sound cooldown.
  - Chinese pentatonic (宫商角徵羽) jade/guzheng chimes for charge, heal, bloom & shrine.
"""

from __future__ import annotations

import math
from typing import Callable, Dict, Iterable, List, Tuple

import numpy as np

from blade_mind.core.types import CombatEvent, EventType

SAMPLE_RATE: int = 44100


# ---------------------------------------------------------------------------
# DSP & Mastering Helpers (warm, alias-free, courtyard reverb)
# ---------------------------------------------------------------------------
def _time(dur: float) -> np.ndarray:
    return np.arange(max(1, int(SAMPLE_RATE * dur)), dtype=np.float64) / SAMPLE_RATE


def _noise(n: int, rng: np.random.Generator) -> np.ndarray:
    return rng.uniform(-1.0, 1.0, n)


def _pink_noise(n: int, rng: np.random.Generator) -> np.ndarray:
    """Warm -3dB/oct pink noise (eliminates harsh digital hiss!)."""
    w = rng.standard_normal(n)
    spec = np.fft.rfft(w)
    freqs = np.fft.rfftfreq(n, 1.0 / SAMPLE_RATE)
    scale = 1.0 / np.maximum(np.sqrt(freqs / 120.0), 0.7)
    scale[0] = 0.0
    out = np.fft.irfft(spec * scale, n)
    m = float(np.max(np.abs(out))) if len(out) else 0.0
    return out / m if m > 1e-9 else out


def _bandpass(x: np.ndarray, lo: float, hi: float) -> np.ndarray:
    """Zero-phase FFT band-pass with generous smooth cosine skirts."""
    spec = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(len(x), 1.0 / SAMPLE_RATE)
    mask = np.ones_like(freqs)
    if lo > 0:
        w = max(lo * 0.55, 25.0)
        mask *= 0.5 - 0.5 * np.cos(math.pi * np.clip((freqs - (lo - w)) / (2 * w), 0.0, 1.0))
    if hi < SAMPLE_RATE / 2:
        w = max(hi * 0.45, 40.0)
        mask *= 0.5 + 0.5 * np.cos(math.pi * np.clip((freqs - (hi - w)) / (2 * w), 0.0, 1.0))
    return np.fft.irfft(spec * mask, len(x))


def _lowpass(x: np.ndarray, hi: float) -> np.ndarray:
    return _bandpass(x, 0.0, hi)


def _highpass(x: np.ndarray, lo: float) -> np.ndarray:
    return _bandpass(x, lo, SAMPLE_RATE / 2)


def _exp_env(t: np.ndarray, decay: float, attack: float = 0.004) -> np.ndarray:
    env = np.exp(-t / max(decay, 1e-4))
    if attack > 0:
        env *= 1.0 - np.exp(-t / attack)
    return env


def _bell_env(t: np.ndarray, peak: float, total: float) -> np.ndarray:
    u = np.clip(t / max(total, 1e-4), 0.0, 1.0)
    rise = np.sin(0.5 * math.pi * np.clip(u / max(peak, 1e-3), 0.0, 1.0)) ** 2
    fall = np.cos(0.5 * math.pi * np.clip((u - peak) / max(1.0 - peak, 1e-3), 0.0, 1.0)) ** 2
    return np.where(u < peak, rise, fall)


def _sine(freq, t: np.ndarray, phase: float = 0.0) -> np.ndarray:
    arr = np.asarray(freq, dtype=np.float64)
    if arr.ndim == 0:
        return np.sin(2.0 * math.pi * float(arr) * t + phase)
    ph = 2.0 * math.pi * np.cumsum(arr) / SAMPLE_RATE
    return np.sin(ph + phase)


def _sweep(f0: float, f1: float, t: np.ndarray, curve: float = 1.0) -> np.ndarray:
    u = np.clip(t / max(t[-1], 1e-6), 0.0, 1.0) ** curve
    return f0 + (f1 - f0) * u


def _bell(t: np.ndarray, fc: float, partials: Iterable[Tuple[float, float, float]], max_hz: float = 4800.0) -> np.ndarray:
    """Alias-free warm harmonic/inharmonic bell (strictly capped below max_hz)."""
    out = np.zeros_like(t)
    for ratio, amp, decay in partials:
        freq = fc * ratio
        if freq > max_hz:
            continue
        out += amp * _sine(freq, t) * _exp_env(t, decay, 0.0025)
    return out


# Warm antique bronze, jade & deep pavilion gong partials (no shrill Nyquist foldback!)
_WARM_STEEL = ((1.0, 0.90, 0.42), (1.98, 0.42, 0.25), (2.76, 0.24, 0.16), (3.85, 0.11, 0.09))
_WARM_JADE = ((1.0, 1.0, 0.55), (2.0, 0.26, 0.30), (3.0, 0.09, 0.16))
_WARM_GONG = ((1.0, 1.0, 1.5), (1.50, 0.52, 1.15), (2.01, 0.38, 0.95), (2.68, 0.22, 0.72), (3.42, 0.11, 0.45))


def _pad(*layers: Tuple[np.ndarray, float, float]) -> np.ndarray:
    end = max(int(start * SAMPLE_RATE) + len(sig) for sig, _g, start in layers)
    out = np.zeros(end, dtype=np.float64)
    for sig, gain, start in layers:
        i = int(start * SAMPLE_RATE)
        out[i : i + len(sig)] += sig * gain
    return out


def _fade_edges(x: np.ndarray, ms: float = 5.0) -> np.ndarray:
    n = min(int(SAMPLE_RATE * ms / 1000.0), len(x) // 2)
    if n > 0:
        ramp = 0.5 - 0.5 * np.cos(np.linspace(0.0, math.pi, n))
        x = x.copy()
        x[:n] *= ramp
        x[-n:] *= ramp[::-1]
    return x


def _room_reverb(x: np.ndarray, wet: float = 0.14) -> np.ndarray:
    """Short wooden courtyard early reflections so SFX sit smoothly in space."""
    if wet <= 1e-4 or len(x) < 16:
        return x
    taps = ((0.019, 0.38), (0.033, 0.26), (0.051, 0.18), (0.071, 0.11))
    extra = int(SAMPLE_RATE * 0.085)
    rev = np.zeros(len(x) + extra, dtype=np.float64)
    damped = _lowpass(x, 2600.0)
    for delay_s, g in taps:
        d = int(SAMPLE_RATE * delay_s)
        rev[d : d + len(damped)] += damped * g
    dry = np.zeros_like(rev)
    dry[: len(x)] = x
    return dry * (1.0 - wet * 0.3) + rev * wet


def _master(x: np.ndarray, peak: float = 0.62, lp_hz: float = 4200.0, reverb_wet: float = 0.12) -> np.ndarray:
    """Remove DC, warm low-pass, add subtle courtyard space, soft-limit, normalize cleanly."""
    if len(x) == 0:
        return x
    y = x - float(np.mean(x))
    y = _lowpass(y, lp_hz)
    y = _room_reverb(y, wet=reverb_wet)
    m = float(np.max(np.abs(y)))
    if m > 1e-9:
        y = y / m
    y = np.tanh(y * 1.25) / math.tanh(1.25)
    y = _fade_edges(y, ms=6.0)
    m2 = float(np.max(np.abs(y)))
    return y * (peak / m2) if m2 > 1e-9 else y


# ---------------------------------------------------------------------------
# Warm Wuxia Foley Recipes (35 sounds)
# ---------------------------------------------------------------------------
def _snd_whoosh(rng, dur=0.22, lo=360.0, hi=2200.0, level=1.0) -> np.ndarray:
    """Silky bamboo-wind sword cut (warm mid swoosh, zero hiss)."""
    t = _time(dur)
    air = _bandpass(_pink_noise(len(t), rng), lo, hi) * _bell_env(t, 0.36, dur)
    edge = _sine(_sweep(420, 180, t, 0.6), t) * _bell_env(t, 0.28, dur) * 0.14
    return _master(air + edge, peak=0.46 * level, lp_hz=2800.0, reverb_wet=0.10)


def _snd_white_hit(rng) -> np.ndarray:
    """Tactile muffled drum thump + crisp short cloth/wood slap."""
    t = _time(0.20)
    body = _sine(_sweep(165, 58, t, 0.45), t) * _exp_env(t, 0.055, 0.002)
    slap = _bandpass(_pink_noise(len(t), rng), 480, 2400) * _exp_env(t, 0.028, 0.001)
    tone = _bell(t, 520.0, ((1.0, 0.32, 0.05), (2.0, 0.12, 0.03)), max_hz=2600.0)
    return _master(body * 1.15 + slap * 0.65 + tone * 0.35, peak=0.62, lp_hz=3000.0, reverb_wet=0.12)


def _snd_clash(rng) -> np.ndarray:
    """Warm resonant bronze/steel blade lock (rich fundamental, zero whine)."""
    t = _time(0.68)
    hit = _bandpass(_pink_noise(len(t), rng), 900, 3600) * _exp_env(t, 0.018, 0.001)
    ring = _bell(t, 784.0, _WARM_STEEL, max_hz=3800.0) + 0.42 * _bell(t, 1174.66, _WARM_STEEL, max_hz=4200.0)
    sub = _sine(_sweep(180, 72, t, 0.45), t) * _exp_env(t, 0.06, 0.002)
    return _master(ring * 0.62 + hit * 0.65 + sub * 0.55, peak=0.60, lp_hz=4000.0, reverb_wet=0.20)


def _snd_charge_start(rng) -> np.ndarray:
    """Warm breathing resonance Hum (low D4-A4 fifth, silky swell)."""
    t = _time(0.46)
    hum = (_sine(146.83, t) + 0.45 * _sine(220.0, t) + 0.18 * _sine(293.66, t)) * _bell_env(t, 0.5, 0.46)
    breeze = _bandpass(_pink_noise(len(t), rng), 260, 1100) * _bell_env(t, 0.45, 0.46) * 0.18
    return _master(hum + breeze, peak=0.40, lp_hz=1800.0, reverb_wet=0.16)


def _snd_chime_single(f=587.33, dur=0.55) -> np.ndarray:
    """Warm D5 jade chime (pentatonic, never shrill)."""
    t = _time(dur)
    return _master(_bell(t, f, _WARM_JADE, max_hz=3400.0), peak=0.48, lp_hz=3600.0, reverb_wet=0.22)


def _snd_chime_double() -> np.ndarray:
    """Warm D5 -> A5 jade double chime for full Tier 2 focus."""
    a = _bell(_time(0.48), 587.33, _WARM_JADE, max_hz=3400.0)
    b = _bell(_time(0.62), 880.0, _WARM_JADE, max_hz=3800.0)
    return _master(_pad((a, 0.72, 0.0), (b, 0.92, 0.095)), peak=0.54, lp_hz=3800.0, reverb_wet=0.24)


def _snd_blue_release(rng, heavy=False) -> np.ndarray:
    """Deep sweeping sword-qi wave + warm taiko punch (no buzzing saw/zap!)."""
    dur = 0.56 if heavy else 0.46
    t = _time(dur)
    whoosh = _bandpass(_pink_noise(len(t), rng), 280, 2600) * _bell_env(t, 0.22, dur) * 0.85
    sub = _sine(_sweep(112 if not heavy else 96, 44, t, 0.42), t) * _exp_env(t, 0.18 if heavy else 0.14, 0.003)
    blade = _bell(t, 440.0 if heavy else 523.25, _WARM_STEEL, max_hz=2800.0) * 0.42
    return _master(whoosh + sub * (1.25 if heavy else 0.95) + blade, peak=0.68 if heavy else 0.60, lp_hz=3100.0, reverb_wet=0.18)


def _snd_parry_start(rng) -> np.ndarray:
    """Subtle taut sword guard snap (woody metallic clack)."""
    t = _time(0.14)
    clack = _bandpass(_pink_noise(len(t), rng), 700, 2800) * _exp_env(t, 0.015, 0.001)
    ping = _bell(t, 659.25, ((1.0, 0.6, 0.055), (2.0, 0.22, 0.03)), max_hz=2800.0)
    return _master(clack * 0.65 + ping * 0.60, peak=0.44, lp_hz=3000.0, reverb_wet=0.10)


def _snd_parry_success(rng) -> np.ndarray:
    """Iconic crisp, heroic bronze bell ring + deep taiko thump (warm & deeply satisfying!)."""
    t = _time(0.95)
    ring = (
        _bell(t, 880.0, ((1.0, 0.95, 0.65), (2.0, 0.42, 0.36), (3.0, 0.18, 0.20)), max_hz=3600.0)
        + 0.48 * _bell(t, 1318.5, ((1.0, 0.72, 0.48), (2.0, 0.24, 0.22)), max_hz=3800.0)
    )
    thump = _sine(_sweep(145, 48, t, 0.38), t) * _exp_env(t, 0.11, 0.002) * 1.15
    strike = _bandpass(_pink_noise(len(t), rng), 800, 3200) * _exp_env(t, 0.018, 0.0005) * 0.85
    return _master(ring * 0.56 + thump + strike, peak=0.72, lp_hz=3900.0, reverb_wet=0.22)


def _snd_execution(rng) -> np.ndarray:
    """Dramatic low bronze gong + twin silk-blade cuts."""
    t = _time(1.25)
    gong = _bell(t, 130.81, _WARM_GONG, max_hz=2600.0) * 0.72
    boom = _sine(_sweep(84, 34, t, 0.45), t) * _exp_env(t, 0.28, 0.003) * 1.1
    cut = _bandpass(_pink_noise(len(t), rng), 460, 2600) * _bell_env(t, 0.12, 0.28) * 0.55
    cut2 = _pad((np.zeros(int(SAMPLE_RATE * 0.09)), 0.0, 0.0), (cut[: int(SAMPLE_RATE * 0.35)], 0.75, 0.09))
    return _master(_pad((gong + boom, 1.0, 0.0), (cut, 0.8, 0.0), (cut2, 0.7, 0.0)), peak=0.74, lp_hz=3200.0, reverb_wet=0.24)


def _snd_dodge(rng) -> np.ndarray:
    """Soft rushing silk cloth flutter."""
    t = _time(0.22)
    cloth = _bandpass(_pink_noise(len(t), rng), 300, 1750) * _bell_env(t, 0.40, 0.22)
    return _master(cloth, peak=0.38, lp_hz=2200.0, reverb_wet=0.10)


def _snd_grapple_launch(rng) -> np.ndarray:
    """Taut silk cord whistle + crisp light mechanical click (no shrill zip!)."""
    t = _time(0.30)
    cord = _bandpass(_pink_noise(len(t), rng), 520, 2600) * _bell_env(t, 0.35, 0.30)
    tone = _sine(_sweep(360, 720, t, 0.65), t) * _bell_env(t, 0.38, 0.30) * 0.18
    click = _bell(t, 640.0, ((1.0, 0.7, 0.025),), max_hz=2200.0) * 0.45
    return _master(cord * 0.85 + tone + click, peak=0.46, lp_hz=3000.0, reverb_wet=0.12)


def _snd_grapple_enemy(rng) -> np.ndarray:
    t = _time(0.34)
    clink = _bell(t, 698.46, ((1.0, 0.8, 0.12), (2.0, 0.32, 0.06)), max_hz=2800.0)
    thud = _sine(_sweep(130, 56, t, 0.45), t) * _exp_env(t, 0.07, 0.002)
    return _master(clink * 0.55 + thud * 0.95, peak=0.58, lp_hz=3000.0, reverb_wet=0.14)


def _snd_grapple_pillar(rng) -> np.ndarray:
    t = _time(0.30)
    stone = _bandpass(_pink_noise(len(t), rng), 320, 1800) * _exp_env(t, 0.035, 0.001)
    hook = _bell(t, 880.0, ((1.0, 0.75, 0.12), (1.98, 0.28, 0.06)), max_hz=3200.0)
    return _master(stone * 0.75 + hook * 0.55, peak=0.52, lp_hz=3200.0, reverb_wet=0.14)


def _snd_break_f(rng) -> np.ndarray:
    t = _time(0.55)
    boom = _sine(_sweep(120, 38, t, 0.42), t) * _exp_env(t, 0.20, 0.003) * 1.15
    gust = _bandpass(_pink_noise(len(t), rng), 260, 2200) * _exp_env(t, 0.14, 0.002) * 0.85
    chime = _bell(t, 392.0, _WARM_STEEL, max_hz=2600.0) * 0.32
    return _master(boom + gust + chime, peak=0.68, lp_hz=2800.0, reverb_wet=0.20)


def _snd_ultimate(rng) -> np.ndarray:
    """Deep ceremonial temple drum + warm bronze gong + soft rushing wind."""
    t = _time(1.55)
    gong = _bell(t, 146.83, _WARM_GONG, max_hz=2800.0) * 0.75
    drum = _sine(_sweep(86, 36, t, 0.45), t) * _exp_env(t, 0.32, 0.004) * 1.05
    wind = _bandpass(_pink_noise(len(t), rng), 180, 1450) * _bell_env(t, 0.26, 1.55) * 0.48
    halo = _bell(t, 587.33, _WARM_JADE, max_hz=3000.0) * 0.22
    return _master(gong + drum + wind + halo, peak=0.72, lp_hz=3200.0, reverb_wet=0.26)


def _snd_gong(dur=1.6, fc=146.83, double=False) -> np.ndarray:
    t = _time(dur)
    sig = _bell(t, fc, _WARM_GONG, max_hz=2600.0) + 0.35 * _bell(t, fc * 1.006, _WARM_GONG, max_hz=2400.0)
    if double:
        sig = _pad((sig, 0.9, 0.0), (sig * 0.78, 1.0, 0.48))
    return _master(sig, peak=0.62, lp_hz=2800.0, reverb_wet=0.28)


def _snd_armor(rng) -> np.ndarray:
    t = _time(0.22)
    thud = _sine(_sweep(130, 62, t, 0.45), t) * _exp_env(t, 0.055, 0.002)
    wood = _bell(t, 587.33, ((1.0, 0.65, 0.06), (2.0, 0.20, 0.03)), max_hz=2600.0)
    return _master(thud * 0.95 + wood * 0.50, peak=0.52, lp_hz=2600.0, reverb_wet=0.12)


def _snd_whiff(rng) -> np.ndarray:
    t = _time(0.18)
    sig = _bandpass(_pink_noise(len(t), rng), 260, 1200) * _bell_env(t, 0.35, 0.18)
    return _master(sig, peak=0.36, lp_hz=1600.0, reverb_wet=0.08)


def _snd_bait(rng) -> np.ndarray:
    """Pleasant rising pentatonic triad (E5-G#5-B5 -> warm D5-F#5-A5)."""
    a = _bell(_time(0.32), 587.33, _WARM_JADE, max_hz=3000.0)
    b = _bell(_time(0.36), 739.99, _WARM_JADE, max_hz=3200.0)
    c = _bell(_time(0.48), 880.00, _WARM_JADE, max_hz=3400.0)
    return _master(_pad((a, 0.65, 0.0), (b, 0.78, 0.075), (c, 0.92, 0.15)), peak=0.54, lp_hz=3600.0, reverb_wet=0.22)


def _snd_chain_slack(rng) -> np.ndarray:
    t = _time(0.20)
    sig = _bandpass(_pink_noise(len(t), rng), 600, 2200) * _exp_env(t, 0.06, 0.002)
    return _master(sig, peak=0.40, lp_hz=2400.0, reverb_wet=0.10)


def _snd_heal_start(rng) -> np.ndarray:
    """Soft gentle jade chime (G4-A4-D5)."""
    a = _bell(_time(0.45), 392.00, _WARM_JADE, max_hz=2400.0)
    b = _bell(_time(0.50), 440.00, _WARM_JADE, max_hz=2600.0)
    c = _bell(_time(0.60), 587.33, _WARM_JADE, max_hz=2800.0)
    return _master(_pad((a, 0.62, 0.0), (b, 0.68, 0.09), (c, 0.78, 0.18)), peak=0.44, lp_hz=3000.0, reverb_wet=0.22)


def _snd_heal_complete(rng) -> np.ndarray:
    """Warm restorative D major pentatonic swell."""
    layers = []
    for f, st, g in ((293.66, 0.0, 0.85), (369.99, 0.06, 0.72), (440.0, 0.12, 0.68), (587.33, 0.18, 0.60)):
        t = _time(1.1)
        tone = (_sine(f, t) + 0.20 * _sine(f * 2.0, t)) * _exp_env(t, 0.55, 0.025)
        layers.append((tone, g, st))
    return _master(_pad(*layers), peak=0.52, lp_hz=2600.0, reverb_wet=0.28)


def _snd_heal_interrupted(rng) -> np.ndarray:
    """Short low woody thud + muted descending tone (no piercing glass screech)."""
    t = _time(0.28)
    wood = _sine(_sweep(420, 210, t, 0.55), t) * _exp_env(t, 0.06, 0.002)
    slap = _bandpass(_pink_noise(len(t), rng), 450, 1900) * _exp_env(t, 0.025, 0.001)
    return _master(wood * 0.8 + slap * 0.55, peak=0.46, lp_hz=2400.0, reverb_wet=0.10)


def _snd_floor_change(rng) -> np.ndarray:
    """Soft wooden footsteps + gentle sliding shoji screen."""
    layers = []
    for k in range(3):
        t = _time(0.14)
        step = _sine(_sweep(130 - k * 6, 72, t, 0.5), t) * _exp_env(t, 0.032, 0.002)
        knock = _bandpass(_pink_noise(len(t), rng), 300, 1300) * _exp_env(t, 0.018, 0.001) * 0.55
        layers.append((step + knock, 0.72 - 0.06 * k, 0.11 * k))
    t = _time(0.32)
    slide = _bandpass(_pink_noise(len(t), rng), 260, 1200) * _bell_env(t, 0.5, 0.32) * 0.45
    layers.append((slide, 0.65, 0.34))
    return _master(_pad(*layers), peak=0.48, lp_hz=2000.0, reverb_wet=0.16)


def _snd_bloom_pickup(rng) -> np.ndarray:
    """Sparkling soft pentatonic pickup chime (E5-G5-B5-D6)."""
    layers = []
    for k, f in enumerate((523.25, 659.25, 783.99, 1046.5)):
        layers.append((_bell(_time(0.62), f, _WARM_JADE, max_hz=3600.0), 0.78 - 0.06 * k, 0.055 * k))
    return _master(_pad(*layers), peak=0.50, lp_hz=3800.0, reverb_wet=0.22)


def _snd_aegis_broken(rng) -> np.ndarray:
    """Weighty deep bronze shatter boom (warm, cinematic, zero glass-screech!)."""
    t = _time(1.35)
    boom = _sine(_sweep(96, 30, t, 0.45), t) * _exp_env(t, 0.30, 0.003) * 1.4
    gong = _bell(t, 110.0, _WARM_GONG, max_hz=2400.0) * 0.72
    crash = _bandpass(_pink_noise(len(t), rng), 320, 2400) * _exp_env(t, 0.16, 0.002) * 0.65
    spark = _pad(
        (_bell(_time(0.55), 880.0, _WARM_JADE, max_hz=3200.0), 0.32, 0.04),
        (_bell(_time(0.55), 1174.66, _WARM_JADE, max_hz=3400.0), 0.28, 0.10),
    )
    return _master(_pad((boom + gong + crash, 1.0, 0.0), (spark, 0.7, 0.0)), peak=0.72, lp_hz=3200.0, reverb_wet=0.26)


def _snd_shrine_pickup(rng) -> np.ndarray:
    layers = []
    for k, f in enumerate((440.0, 659.25, 880.0)):
        layers.append((_bell(_time(0.80), f, _WARM_JADE, max_hz=3200.0), 0.78 - 0.08 * k, 0.06 * k))
    return _master(_pad(*layers), peak=0.52, lp_hz=3400.0, reverb_wet=0.24)


def _snd_chuangbu(rng) -> np.ndarray:
    t = _time(0.18)
    whoosh = _bandpass(_pink_noise(len(t), rng), 420, 2200) * _exp_env(t, 0.045, 0.001)
    snap = _sine(_sweep(540, 220, t, 0.5), t) * _exp_env(t, 0.022, 0.001) * 0.38
    return _master(whoosh * 0.85 + snap, peak=0.46, lp_hz=2600.0, reverb_wet=0.10)


def _snd_fireball_hit(rng) -> np.ndarray:
    t = _time(0.48)
    boom = _sine(_sweep(125, 36, t, 0.45), t) * _exp_env(t, 0.20, 0.003) * 1.25
    roar = _bandpass(_pink_noise(len(t), rng), 180, 1450) * _exp_env(t, 0.16, 0.003) * 0.85
    return _master(boom + roar, peak=0.68, lp_hz=2200.0, reverb_wet=0.20)


def _snd_ice_shatter(rng) -> np.ndarray:
    t = _time(0.42)
    chime = (
        _bell(t, 1046.5, ((1.0, 0.75, 0.22), (1.5, 0.38, 0.14)), max_hz=3400.0)
        + 0.45 * _bell(t, 1396.9, ((1.0, 0.6, 0.18),), max_hz=3400.0)
    )
    crisp = _bandpass(_pink_noise(len(t), rng), 1200, 3400) * _exp_env(t, 0.032, 0.001) * 0.50
    return _master(chime * 0.70 + crisp, peak=0.52, lp_hz=3600.0, reverb_wet=0.20)


def _snd_tether_lock(rng) -> np.ndarray:
    t = _time(0.48)
    tone = (_sine(_sweep(196, 293.66, t, 0.55), t) + 0.3 * _sine(_sweep(293.66, 440, t, 0.55), t)) * _bell_env(t, 0.38, 0.48)
    return _master(tone, peak=0.46, lp_hz=1800.0, reverb_wet=0.20)


def _snd_ui_click(rng) -> np.ndarray:
    """Warm crisp bamboo woodblock tap."""
    t = _time(0.085)
    wood = _sine(_sweep(640, 420, t, 0.45), t) * _exp_env(t, 0.016, 0.001)
    body = _sine(320.0, t) * _exp_env(t, 0.022, 0.001) * 0.45
    return _master(wood + body, peak=0.40, lp_hz=1800.0, reverb_wet=0.06)


def _recipes() -> Dict[str, Tuple[Callable[[np.random.Generator], np.ndarray], float]]:
    return {
        "white_swing": (lambda r: _snd_whoosh(r), 0.72),
        "white_hit": (_snd_white_hit, 0.85),
        "clash": (_snd_clash, 0.82),
        "charge_start": (_snd_charge_start, 0.52),
        "chime1": (lambda r: _snd_chime_single(), 0.68),
        "chime2": (lambda r: _snd_chime_double(), 0.72),
        "blue_release": (lambda r: _snd_blue_release(r, False), 0.84),
        "blue_hit": (lambda r: _snd_blue_release(r, True), 0.90),
        "armor": (_snd_armor, 0.72),
        "parry_start": (_snd_parry_start, 0.60),
        "parry_success": (_snd_parry_success, 0.92),
        "whiff": (_snd_whiff, 0.46),
        "execution": (_snd_execution, 0.92),
        "dodge": (_snd_dodge, 0.55),
        "bait": (_snd_bait, 0.70),
        "grapple_launch": (_snd_grapple_launch, 0.68),
        "grapple_enemy": (_snd_grapple_enemy, 0.78),
        "grapple_pillar": (_snd_grapple_pillar, 0.74),
        "chain_slack": (_snd_chain_slack, 0.42),
        "break_f": (_snd_break_f, 0.86),
        "ultimate": (_snd_ultimate, 0.90),
        "round_end": (lambda r: _snd_gong(1.5, 146.83), 0.76),
        "match_end": (lambda r: _snd_gong(2.2, 130.81, double=True), 0.82),
        "heal_start": (_snd_heal_start, 0.62),
        "heal_complete": (_snd_heal_complete, 0.74),
        "heal_interrupted": (_snd_heal_interrupted, 0.68),
        "floor_change": (_snd_floor_change, 0.64),
        "bloom_pickup": (_snd_bloom_pickup, 0.70),
        "aegis_broken": (_snd_aegis_broken, 0.90),
        "shrine_pickup": (_snd_shrine_pickup, 0.72),
        "chuangbu": (_snd_chuangbu, 0.70),
        "fireball_hit": (_snd_fireball_hit, 0.84),
        "ice_shatter": (_snd_ice_shatter, 0.72),
        "tether_lock": (_snd_tether_lock, 0.65),
        "ui_click": (_snd_ui_click, 0.58),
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


def _to_stereo_int16(mono: np.ndarray, gain: float, pan: float = 0.0, haas_ms: float = 0.45) -> np.ndarray:
    mono = np.clip(mono * gain, -1.0, 1.0)
    angle = (pan + 1.0) * math.pi / 4.0
    left = mono * math.cos(angle)
    right = mono * math.sin(angle)
    d = int(SAMPLE_RATE * haas_ms / 1000.0)
    if d > 0 and len(mono) > d:
        right = np.concatenate([np.zeros(d), right[:-d]]) * 0.94 + right * 0.06
    st = np.stack([left, right], axis=1)
    return np.ascontiguousarray((np.clip(st, -1.0, 1.0) * 30000.0).astype(np.int16))


class SoundManager:
    """Synthesizes and plays warm, throttled procedural Wuxia SFX. Never raises."""

    def __init__(self, volume: float = 0.72, enabled: bool = True, synthesize: bool = True) -> None:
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

    def _synthesize_all(self) -> None:
        for i, (name, (builder, gain)) in enumerate(_recipes().items()):
            mono = builder(np.random.default_rng(1000 + i))
            pan = {"white_swing": -0.10, "dodge": 0.12, "grapple_launch": 0.08}.get(name, 0.0)
            self.waveforms[name] = _to_stereo_int16(mono, gain, pan)

    def _init_mixer(self) -> None:
        try:
            import pygame

            self._pg = pygame
            if not pygame.mixer.get_init():
                pygame.mixer.pre_init(SAMPLE_RATE, -16, 2, 1024)
                pygame.mixer.init(SAMPLE_RATE, -16, 2, 1024)
            if not pygame.mixer.get_init():
                return
            pygame.mixer.set_num_channels(16)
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

    @property
    def sound_names(self) -> List[str]:
        return list(self.waveforms.keys())

    def set_volume(self, volume: float) -> None:
        self.volume = max(0.0, min(1.0, float(volume)))

    def play(self, name: str, volume: float = 1.0) -> bool:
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
        """Play one frame of events with deduplication & anti-buzz cooldown throttling."""
        self._frame += 1
        played = set()
        count = 0
        for ev in events:
            name = EVENT_TO_SOUND.get(ev.event_type)
            if name is None or name in played:
                continue
            last_f = self._last_play_frame.get(name, -999)
            if name in ("white_swing", "white_hit", "armor", "dodge") and (self._frame - last_f) < 4:
                continue
            played.add(name)
            self._last_play_frame[name] = self._frame
            if self.play(name):
                count += 1
        return count

    def stop_all(self) -> None:
        if self.enabled and self._pg is not None:
            try:
                self._pg.mixer.stop()
            except Exception:
                pass
