"""Create stereo environmental effects by shaping noise, resonances and events."""
from __future__ import annotations

import hashlib
import json

import numpy as np
import scipy
from scipy import signal

from app.models.studio_effects import EffectRecipe

RATE = 48000
ENGINE = "studio-procedural-sfx-v1"
NAMES = {
    "rain": "Rain", "wind": "Wind", "footsteps": "Footsteps",
    "knock": "Door knocks", "creak": "Door creak", "thunder": "Distant thunder",
}
AMBIENCE = {"rain", "wind", "thunder"}


def band(samples, low, high):
    return signal.sosfilt(signal.butter(2, (low, high), btype="bandpass", fs=RATE, output="sos"), samples)


def noise(rng, count, low, high):
    return band(rng.standard_normal(count), low, high)


def motion(rng, count, seconds):
    spacing = max(1, round(seconds * RATE))
    return np.interp(np.arange(count), np.arange(0, count + spacing, spacing),
                     rng.uniform(0.55, 1.0, count // spacing + 1 + bool(count % spacing)))


def place(output, samples, first, pan, gain):
    count = min(len(samples), len(output) - first)
    if count > 0:
        stereo = np.sqrt([(1 - pan) / 2, (1 + pan) / 2])
        output[first:first + count] += samples[:count, None] * stereo[None, :] * gain


def rain(rng, count, intensity):
    shared = noise(rng, count, 350, 8000)
    output = np.column_stack([0.49 * shared + 0.41 * noise(rng, count, 640, 10500) for _ in range(2)])
    output *= motion(rng, count, 0.65)[:, None] * (0.32 + 0.43 * intensity)
    drops = round(count / RATE * (17 + 65 * intensity))
    for _ in range(drops):
        length = rng.integers(210, 900)
        time = np.arange(length) / RATE
        drop = noise(rng, length, 900, rng.uniform(3100, 9600)) * np.exp(-time * rng.uniform(135, 340))
        place(output, drop, rng.integers(count), rng.uniform(-0.95, 0.95), rng.uniform(0.2, 1.02))
    return output


def wind(rng, count, intensity):
    gust = motion(rng, count, 0.55 - 0.22 * intensity) ** 2.2
    low = noise(rng, count, 36, 245)
    air = noise(rng, count, 210, 1250)
    return np.column_stack([
        gust * (low + (0.18 + intensity * 0.20) * air + 0.15 * noise(rng, count, 100, 1600))
        for _ in range(2)
    ])


def footsteps(rng, count, intensity):
    output = np.zeros((count, 2))
    start = int(0.11 * RATE)
    side = -1
    while start < count - min(count // 3, int(0.14 * RATE)):
        time = np.arange(int(0.34 * RATE)) / RATE
        variation = rng.uniform(0.73, 1.27)
        heel = (noise(rng, len(time), 42, 325) * 1.3 + np.sin(2 * np.pi * 68 * variation * time) * 0.35)
        heel *= (1 - np.exp(-time * 500)) * np.exp(-time * 25)
        scuff_time = np.maximum(0, time - rng.uniform(0.023, 0.06))
        scuff = noise(rng, len(time), 450, 4800) * (1 - np.exp(-scuff_time * 48)) * np.exp(-scuff_time * 20)
        place(output, heel + scuff * 0.45, start, 0.36 * side, variation)
        side *= -1
        start += round((0.66 - 0.24 * intensity + rng.uniform(-0.035, 0.035)) * RATE)
    return output


def knock(rng, count, intensity):
    output = np.zeros((count, 2))
    time = np.arange(int(0.31 * RATE)) / RATE
    first = rng.uniform(0.06, 0.12)
    gap = 0.21 - intensity * 0.055
    for hit in range(3):
        at = first + hit * gap + rng.uniform(-0.025, 0.025)
        if at >= count / RATE - 0.08:
            break
        tone = sum(gain * np.sin(2 * np.pi * freq * rng.uniform(0.94, 1.06) * time) * np.exp(-time * decay)
                   for freq, gain, decay in ((107, 0.55, 29), (211, 0.36, 43), (377, 0.20, 72)))
        impact = 0.22 * noise(rng, len(time), 380, 2600) * np.exp(-time * 130)
        strike = (tone + impact) * (1 - np.exp(-time * 1200))
        place(output, strike, round(at * RATE), 0.22, rng.uniform(0.71, 1.04))
        place(output, strike, round((at + 0.038) * RATE), -0.5, 0.15)
    return output


def creak(rng, count, intensity):
    time = np.arange(count) / RATE
    phase = time / time[-1]
    sweep = (0.8 + phase * 0.74) * (1 + 0.16 * np.sin(2 * np.pi * phase * 2.3))
    frequency = rng.uniform(82, 144) * sweep
    angle = np.cumsum(frequency) * (2 * np.pi / RATE)
    tone = np.sin(angle) * 0.25 + 0.3 * np.sin(3.21 * angle) + 0.18 * np.sin(5.37 * angle)
    friction = noise(rng, count, 120, 4200)
    ticks = motion(rng, count, 0.038 + 0.035 * (1 - intensity)) ** 4
    gate = np.sin(np.pi * phase) ** 0.75
    output = np.column_stack((tone * 0.8 + friction * 0.47, tone + friction * 0.34)) * (gate * ticks)[:, None]
    tail = np.arange(min(round(0.22 * RATE), count // 4)) / RATE
    thud = noise(rng, len(tail), 40, 390) * np.exp(-tail * 25)
    place(output, thud, round(count * 0.80), 0.28, 0.55)
    return output


def thunder(rng, count, intensity):
    time = np.arange(count) / RATE
    phase = time / time[-1]
    swell = np.clip(phase * 9, 0, 1) * np.exp(-phase * (2.1 - intensity * 0.62))
    low = noise(rng, count, 29, 151)
    crackle = noise(rng, count, 115, 680) * motion(rng, count, 0.16)
    return np.column_stack([low + 0.5 * crackle + 0.18 * noise(rng, count, 40, 590)
                            for _ in range(2)]) * swell[:, None]


_RECIPES = {"rain": rain, "wind": wind, "footsteps": footsteps, "knock": knock, "creak": creak, "thunder": thunder}


def generate(recipe: EffectRecipe, seed: int) -> np.ndarray:
    count = round(recipe.duration * RATE)
    amount = recipe.intensity / 100
    output = _RECIPES[recipe.sound](np.random.Generator(np.random.PCG64(seed)), count, amount)
    ramp = np.linspace(0, 1, min(round(0.04 * RATE), count // 5))
    output[:len(ramp)] *= ramp[:, None]
    output[-len(ramp):] *= ramp[::-1, None]
    peak = float(np.max(np.abs(output)))
    if not np.isfinite(peak) or peak <= 1e-10:
        raise ValueError("This effect did not produce usable audio. Try another seed.")
    level = 0.19 + 0.56 * amount
    return np.rint(output * (level * 32767 / peak)).astype(np.int16)


def pcm_digest(pcm: np.ndarray) -> str:
    return hashlib.sha256(pcm.astype("<i2", copy=False).tobytes()).hexdigest()


def recipe_digest(recipe: EffectRecipe, seed: int) -> str:
    payload = {"engine": ENGINE, "recipe": recipe.model_dump(), "seed": seed, "sample_rate": RATE}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def runtime_versions() -> tuple[str, str]:
    return np.__version__, scipy.__version__
