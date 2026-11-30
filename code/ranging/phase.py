"""Estimate one-way distance changes from two continuous pilot tones."""

from collections import deque
from dataclasses import dataclass
from math import pi
from statistics import median

import numpy as np


class PhaseLockLost(RuntimeError):
    """A microphone block cannot safely update the current distance."""


@dataclass(frozen=True)
class PhaseEstimate:
    distance_m: float
    frame: int
    pilot_snr_db: float


class AbsoluteReference:
    """Use the median of three consecutive, mutually consistent absolute ranges."""

    def __init__(self, spread_m):
        self._spread = spread_m
        self._samples = deque(maxlen=3)

    @property
    def needs_pilot(self):
        return len(self._samples) == 2

    def add(self, distance):
        if distance is None:
            self._samples.clear()
            return None
        self._samples.append(distance)
        while max(self._samples) - min(self._samples) > self._spread:
            self._samples.popleft()
        if len(self._samples) == self._samples.maxlen:
            result = median(self._samples)
            self._samples.clear()
            return result
        return None


class PhaseTracker:
    def __init__(self, sample_rate, block_frames, frequencies_hz, distance_m, sound_speed,
                 max_speed_m_s, min_snr_db):
        self._frames = block_frames
        self._rate = sample_rate
        self._omega = 2 * pi * np.asarray(frequencies_hz) / sample_rate
        self._meters_per_rad = sound_speed / (2 * pi * np.asarray(frequencies_hz))
        self._max_step = max_speed_m_s * block_frames / sample_rate
        self._min_snr = min_snr_db
        angle = np.arange(block_frames)[:, None] * self._omega
        self._basis = np.column_stack((np.cos(angle), np.sin(angle), np.ones(block_frames)))
        self._fit = np.linalg.pinv(self._basis)
        self._origin = distance_m
        self._deltas = np.zeros(len(self._omega))
        self._previous = None
        self._previous_frame = None

    def update(self, frame, samples):
        """Establish the phase reference on the first block, then update distance."""
        if self._previous_frame is not None and frame != self._previous_frame + self._frames:
            raise PhaseLockLost("phase_gap")
        samples = np.asarray(samples, dtype=np.float64)
        if samples.shape != (self._frames,) or not np.all(np.isfinite(samples)):
            raise PhaseLockLost("phase_invalid_audio")
        if np.mean(np.abs(samples) >= 0.99) >= 0.01:
            raise PhaseLockLost("phase_clipping")
        coefficients = self._fit @ samples
        count = len(self._omega)
        phasors = coefficients[:count] - 1j * coefficients[count:2 * count]
        powers = np.abs(phasors)**2 / 2
        residual_power = np.mean((samples - self._basis @ coefficients)**2)
        snr = float(10 * np.log10(max(float(np.min(powers)), 1e-20) / max(residual_power, 1e-20)))
        if np.min(powers) < (2e-4)**2 or snr < self._min_snr:
            raise PhaseLockLost("phase_weak_pilot")

        # Remove the rotation due to advancing the receiver's sample index.
        phasors *= np.exp(-1j * self._omega * frame)
        if self._previous is not None:
            angles = np.angle(phasors * self._previous.conj())
            steps = -angles * self._meters_per_rad
            if np.any(np.abs(angles) > 0.8 * pi) or np.any(np.abs(steps) > self._max_step + 0.003):
                raise PhaseLockLost("phase_jump")
            deltas = self._deltas + steps
            if np.ptp(steps) > 0.006 or np.ptp(deltas) > 0.025:
                raise PhaseLockLost("phase_tones_disagree")
            self._deltas = deltas
        self._previous = phasors
        self._previous_frame = frame
        # The higher tone is more sensitive to displacement at comparable SNR.
        distance = self._origin + np.average(self._deltas, weights=1 / self._meters_per_rad**2)
        if distance < 0:
            raise PhaseLockLost("phase_negative_distance")
        return PhaseEstimate(float(distance), frame + self._frames // 2, snr)
