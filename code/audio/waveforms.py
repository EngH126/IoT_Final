"""Waveforms used by the acoustic ranging methods."""

import numpy as np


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
