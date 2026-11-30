"""FAR arrival detection using repeated-sequence search and template matching."""

import numpy as np
from scipy.ndimage import uniform_filter1d
from scipy.signal import find_peaks

from .detection import (
    ChirpArrival, ChirpDetector, ChirpNotFoundError, _mono_samples, _search_window,
)


class FarDetector:
    def __init__(self, template, sample_rate):
        template = _mono_samples(template, "FAR template")
        self._length = len(template)
        self._half = self._length // 2
        if not np.array_equal(template[:self._half], template[self._half:]):
            raise ValueError("FAR requires two identical halves in its template.")
        self._fine_detector = ChirpDetector(template, min_correlation=0.35)
        self._smooth = 2 * max(1, min(round(0.005 * sample_rate), self._half // 4)) + 1
        # Overlapping paths can merge into one autocorrelation peak between their arrivals.
        self._radius = max(self._smooth // 2 + 2, self._half // 2)

    def detect(self, recording, start_frame=0, stop_frame=None):
        """Find an arrival using start indices in [start_frame, stop_frame)."""
        samples = _mono_samples(recording, "Recording")
        start, stop, _ = _search_window(len(samples), self._length, start_frame, stop_frame)
        segment = samples[start : stop + self._length - 1]
        strength = self._coarse_strength(segment)
        gaps = np.flatnonzero(np.r_[True, strength == 0, True]) - 1
        peaks, _ = find_peaks(np.r_[-np.inf, strength, -np.inf], distance=self._radius)
        peaks -= 1
        peaks = peaks[strength[peaks] > 0]
        strongest_first = peaks[np.argsort(-strength[peaks], kind="stable")]

        matches = []
        for peak in strongest_first[:6]:
            power = strength[peak]
            if matches and power < 0.5 * matches[0][0]:
                break
            gap = np.searchsorted(gaps, peak)
            left = max(gaps[gap - 1] + 1, peak - self._radius)
            right = min(gaps[gap], peak + self._radius + 1)
            # Keep one extra lag on each side for peak interpolation and edge checks.
            origin = max(0, left - 1)
            end = min(len(segment), right + self._length)
            try:
                match = self._fine_detector.detect(segment[origin:end], left - origin, right - origin)
            except ChirpNotFoundError:
                continue
            matches.append((power, ChirpArrival(float(start + origin + match.sample_index), match.correlation)))

        if not matches:
            raise ChirpNotFoundError(f"No matching repeated sequence in frames [{start}, {stop}).")
        return min((arrival for _, arrival in matches), key=lambda arrival: arrival.sample_index)

    def _coarse_strength(self, samples):
        # A single prefix sum per term updates all moving-window statistics in O(N).
        samples = samples - np.mean(samples)
        half = self._half
        sums = _window_sums(samples, half)
        squares = _window_sums(samples**2, half)
        left_sum, right_sum = sums[:-half], sums[half:]
        left_energy = np.maximum(squares[:-half] - left_sum**2 / half, 0)
        right_energy = np.maximum(squares[half:] - right_sum**2 / half, 0)
        norm = np.sqrt(left_energy * right_energy)
        products = _window_sums(samples[:-half] * samples[half:], half)
        covariance = products - left_sum * right_sum / half
        correlation = np.divide(
            covariance, norm, out=np.zeros_like(covariance), where=norm > 0,
        )
        smoothed = uniform_filter1d(np.clip(correlation, 0, 1), size=self._smooth, mode="nearest")
        # A window containing only one transmitted half can still match the fine template.
        balanced = np.minimum(left_energy, right_energy) >= 0.25 * np.maximum(left_energy, right_energy)
        return np.where((smoothed >= 0.25) & balanced, smoothed * norm, 0)


def _window_sums(values, width):
    prefix = np.r_[0.0, np.cumsum(values)]
    return prefix[width:] - prefix[:-width]
