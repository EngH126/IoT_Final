"""Estimate a known chirp's arrival from a continuous recording."""

from dataclasses import dataclass
from math import isfinite
from operator import index

import numpy as np
from scipy.signal import correlate, find_peaks, hilbert


@dataclass(frozen=True)
class ChirpArrival:
    sample_index: float
    correlation: float


class ChirpNotFoundError(RuntimeError):
    """The search window contained no sufficiently credible match."""


class ChirpDetector:
    def __init__(self, template, min_correlation=0.25, relative_peak=0.5):
        if not 0 < min_correlation <= 1 or not 0 < relative_peak <= 1:
            raise ValueError("Detection thresholds must be within (0, 1].")
        template = _mono_samples(template, "Chirp template")
        template = template - np.mean(template)
        norm = np.linalg.norm(template)
        if template.size < 3 or norm == 0 or not isfinite(norm):
            raise ValueError("Expected a nonconstant chirp template with at least 3 samples.")
        self._template = template / norm
        self._quadrature = hilbert(self._template).imag
        self.min_correlation = min_correlation
        self.relative_peak = relative_peak

    def detect(self, recording, start_frame=0, stop_frame=None):
        """Find the earliest credible peak whose start lies in [start_frame, stop_frame)."""
        samples = _mono_samples(recording, "Recording")
        length = len(self._template)
        start, stop, last_stop = _search_window(len(samples), length, start_frame, stop_frame)

        # Include neighboring lags to test peaks at the window's boundaries.
        left = max(0, start - 1)
        right = min(last_stop, stop + 1)
        segment = samples[left : right + length - 1]
        segment = segment - np.mean(segment)
        in_phase = correlate(segment, self._template, mode="valid")
        quadrature = correlate(segment, self._quadrature, mode="valid")
        magnitude = np.hypot(in_phase, quadrature)
        sums = np.r_[0.0, np.cumsum(segment)]
        squares = np.r_[0.0, np.cumsum(segment * segment)]
        energy = squares[length:] - squares[:-length]
        energy -= (sums[length:] - sums[:-length]) ** 2 / length
        window_norm = np.sqrt(np.maximum(energy, 0))
        normalized = np.divide(
            magnitude, window_norm, out=np.zeros_like(magnitude), where=window_norm > 0
        )

        peaks, _ = find_peaks(np.r_[-np.inf, magnitude, -np.inf])
        peaks -= 1
        peaks = peaks[
            (peaks >= start - left) & (peaks < stop - left)
            & (normalized[peaks] >= self.min_correlation)
        ]
        if not peaks.size:
            raise ChirpNotFoundError(f"No credible chirp start in frames [{start}, {stop}).")
        # A stronger echo can arrive later than a sufficiently strong direct path.
        threshold = self.relative_peak * np.max(magnitude[peaks])
        peak = peaks[magnitude[peaks] >= threshold][0]
        offset = 0.0
        if start - left < peak < stop - left - 1:
            before, center, after = magnitude[peak - 1 : peak + 2]
            curvature = before - 2 * center + after
            if curvature < 0:
                offset = 0.5 * (before - after) / curvature

        return ChirpArrival(float(left + peak + offset), float(min(1.0, normalized[peak])))


def _mono_samples(samples, label):
    values = np.asarray(samples, dtype=np.float64)
    if values.ndim != 1 or not values.size or not np.all(np.isfinite(values)):
        raise ValueError(f"{label} must contain finite samples from one channel.")
    return values


def _search_window(sample_count, template_length, start_frame, stop_frame):
    last_stop = sample_count - template_length + 1
    start = index(start_frame)
    stop = last_stop if stop_frame is None else index(stop_frame)
    if start < 0 or stop <= start or stop > last_stop:
        raise ValueError("Search window must contain only valid signal start frames.")
    return start, stop, last_stop
