"""Estimate one-way distance changes from two continuous pilot tones."""

from collections import deque
from dataclasses import dataclass
from math import pi
from statistics import median

import numpy as np


MIN_PILOT_RMS = 2e-4


class PhaseLockLost(RuntimeError):
    """A microphone block cannot safely update the current distance."""


@dataclass(frozen=True)
class PhaseEstimate:
    distance_m: float
    frame: int
    pilot_snr_db: float


class AbsoluteReference:
    """Use three consistent absolute ranges, or two confirmed by the previous track."""

    def __init__(self, spread_m, reacquisition_spread_m=0.03):
        self._spread = spread_m
        self._reacquisition_spread = min(spread_m, reacquisition_spread_m)
        self._previous_track_m = None
        self._samples = deque(maxlen=3)

    def start_reacquisition(self, previous_track_m):
        self._samples.clear()
        self._previous_track_m = previous_track_m

    @property
    def required_readings(self):
        return 2 if self._previous_track_m is not None else 3

    @property
    def needs_pilot(self):
        return len(self._samples) == self.required_readings - 1

    def add(self, distance):
        if distance is None:
            self._samples.clear()
            self._previous_track_m = None
            return None
        self._samples.append(distance)
        if self._previous_track_m is not None:
            distances = (*self._samples, self._previous_track_m)
            if max(distances) - min(distances) > self._reacquisition_spread:
                self._previous_track_m = None
        while max(self._samples) - min(self._samples) > self._spread:
            self._samples.popleft()
        if len(self._samples) == self.required_readings:
            result = median(self._samples)
            self._samples.clear()
            self._previous_track_m = None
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
        self.reset()

    def reset(self):
        """Discard a partial lock and keep the same absolute distance reference."""
        self._deltas.fill(0)
        self._previous = None
        self._previous_frame = None

    def measure_pilot(self, samples, *, diagnostic=None):
        """Return the two fitted phasors and their SNRs against the fit residual."""
        samples = np.asarray(samples, dtype=np.float64)
        if samples.shape != (self._frames,) or not np.all(np.isfinite(samples)):
            raise PhaseLockLost("phase_invalid_audio")
        clipped_fraction = float(np.mean(np.abs(samples) >= 0.99))
        if diagnostic is not None:
            diagnostic["clipped_fraction"] = clipped_fraction
        if clipped_fraction >= 0.01:
            raise PhaseLockLost("phase_clipping")
        coefficients = self._fit @ samples
        count = len(self._omega)
        phasors = coefficients[:count] - 1j * coefficients[count:2 * count]
        powers = np.abs(phasors)**2 / 2
        residual_power = np.mean((samples - self._basis @ coefficients)**2)
        snr_db = 10 * np.log10(np.maximum(powers, 1e-20) / max(residual_power, 1e-20))
        if diagnostic is not None:
            diagnostic.update(peak_amplitudes=np.abs(phasors).tolist(), snr_db=snr_db.tolist(),
                              residual_rms=float(np.sqrt(residual_power)))
        return phasors, snr_db

    def update(self, frame, samples, *, bridge_weak_block=False, min_snr_db=None, diagnostic=None):
        """Establish the phase reference on the first block, then update distance."""
        elapsed_blocks = 2 if bridge_weak_block else 1
        if self._previous_frame is not None and frame != self._previous_frame + elapsed_blocks * self._frames:
            raise PhaseLockLost("phase_gap")
        phasors, snr_db = self.measure_pilot(samples, diagnostic=diagnostic)
        snr = float(np.min(snr_db))
        powers = np.abs(phasors)**2 / 2
        snr_limit = self._min_snr if min_snr_db is None else min_snr_db
        if np.min(powers) < MIN_PILOT_RMS**2 or snr < snr_limit:
            if diagnostic is not None:
                diagnostic.update(below_rms_limit=(powers < MIN_PILOT_RMS**2).tolist(),
                                  below_snr_limit=(snr_db < snr_limit).tolist())
            raise PhaseLockLost("phase_weak_pilot")

        # Remove the rotation due to advancing the receiver's sample index.
        phasors *= np.exp(-1j * self._omega * frame)
        deltas = self._deltas
        if self._previous is not None:
            max_step = self._max_step * elapsed_blocks + 0.003
            if bridge_weak_block:
                # Reject the bridge if allowed motion could wrap the shorter wavelength.
                unambiguous_step = pi * float(np.min(self._meters_per_rad))
                if diagnostic is not None:
                    diagnostic.update(max_distance_step_m=max_step, unambiguous_step_m=unambiguous_step)
                if max_step >= unambiguous_step:
                    raise PhaseLockLost("phase_recovery_ambiguous")
            angles = np.angle(phasors * self._previous.conj())
            steps = -angles * self._meters_per_rad
            if diagnostic is not None:
                diagnostic.update(phase_step_rad=angles.tolist(), distance_step_m=steps.tolist())
            if np.any(np.abs(angles) > 0.8 * pi) or np.any(np.abs(steps) > max_step):
                raise PhaseLockLost("phase_jump")
            deltas = self._deltas + steps
            if np.ptp(steps) > 0.006 or np.ptp(deltas) > 0.025:
                if diagnostic is not None:
                    diagnostic["candidate_total_delta_m"] = deltas.tolist()
                raise PhaseLockLost("phase_tones_disagree")
        # The higher tone is more sensitive to displacement at comparable SNR.
        distance = self._origin + np.average(deltas, weights=1 / self._meters_per_rad**2)
        if distance < 0:
            raise PhaseLockLost("phase_negative_distance")
        self._deltas = deltas
        self._previous = phasors
        self._previous_frame = frame
        return PhaseEstimate(float(distance), frame + self._frames // 2, snr)
