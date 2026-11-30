"""Waveforms used by the acoustic ranging methods."""

import numpy as np
from scipy.signal.windows import tukey


def linear_chirp(
    sample_rate=48_000,
    duration=0.05,
    start_hz=2_000,
    end_hz=6_000,
    amplitude=0.15,
):
    """Generate a windowed, mono, float32 linear sweep."""
    if not 0 < start_hz < end_hz < sample_rate / 2:
        raise ValueError("Sweep frequencies must be increasing and below Nyquist.")
    frames = round(sample_rate * duration)
    if frames < 3 or not 0 < amplitude <= 1:
        raise ValueError("Use at least three samples and an amplitude in (0, 1].")

    time = np.arange(frames) / sample_rate
    sweep_rate = (end_hz - start_hz) / duration
    phase = 2 * np.pi * (start_hz * time + 0.5 * sweep_rate * time**2)
    return (amplitude * np.sin(phase) * np.hanning(frames)).astype(np.float32)


def repeated_noise_burst(sample_rate, duration, start_hz, end_hz, amplitude, *, seed):
    """Synthesize a deterministic band-limited sequence followed by its exact copy."""
    if not 0 < start_hz < end_hz < sample_rate / 2:
        raise ValueError("FAR frequency band must lie below Nyquist.")
    if not np.isfinite(duration) or duration <= 0 or not 0 < amplitude <= 1:
        raise ValueError("FAR duration must be positive and amplitude must be within (0, 1].")

    half_duration = duration / 2
    frames = round(sample_rate * half_duration)
    bins = np.arange(1, (frames + 1) // 2)
    frequencies = bins / half_duration
    occupied = bins[(frequencies >= start_hz) & (frequencies <= end_hz)]
    if occupied.size < 8:
        raise ValueError("Use a longer FAR signal or a wider band to distinguish the two devices.")

    # Seeding by harmonic index keeps the same physical pattern at different sample rates.
    rng = np.random.default_rng(seed)
    phases = rng.uniform(0, 2 * np.pi, size=int(occupied[-1]) + 1)
    coefficients = np.zeros(frames // 2 + 1, dtype=np.complex128)
    coefficients[occupied] = np.exp(1j * phases[occupied])
    half = np.fft.irfft(coefficients, n=frames) * tukey(frames, alpha=0.20)
    half = (half * (amplitude / np.max(np.abs(half)))).astype(np.float32)
    return np.tile(half, 2)
