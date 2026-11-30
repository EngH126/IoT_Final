"""Estimate chirp SNR in its occupied band from microphone recordings."""

from math import log10

import numpy as np
from scipy.signal import butter, sosfiltfilt


class BandSnrEstimator:
    def __init__(self, sample_rate, start_hz, end_hz):
        self._filter = butter(
            4, (start_hz, end_hz), btype="bandpass", fs=sample_rate, output="sos"
        )

    def estimate(self, chirp_window, background_window):
        """Return dB, or None when either window cannot support an estimate."""
        if chirp_window is None or background_window is None:
            return None
        measured = self._power(chirp_window)
        noise = self._power(background_window)
        if measured is None or noise is None or not 0 < noise < measured:
            return None
        return 10 * (log10(measured - noise) - log10(noise))

    def _power(self, samples):
        samples = np.asarray(samples, dtype=np.float64)
        if samples.ndim != 1 or samples.size < 8 or not np.all(np.isfinite(samples)):
            return None
        pad = min(samples.size - 1, 3 * (2 * len(self._filter) + 1))
        filtered = sosfiltfilt(self._filter, samples, padlen=pad)
        power = float(np.mean(filtered**2))
        return power if np.isfinite(power) else None
