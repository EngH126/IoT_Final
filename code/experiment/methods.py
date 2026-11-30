"""Connect each absolute ranging method to its signals and arrival detectors."""

from dataclasses import dataclass
from typing import Protocol

import numpy as np

from audio.waveforms import linear_chirp, repeated_noise_burst
from ranging.detection import ChirpArrival, ChirpDetector
from ranging.far import FarDetector


class ArrivalDetector(Protocol):
    def detect(
        self, recording, start_frame: int = 0, stop_frame: int | None = None,
    ) -> ChirpArrival: ...


@dataclass(frozen=True)
class SignalPlan:
    target_signal: np.ndarray
    anchor_signal: np.ndarray
    target_detector: ArrivalDetector
    anchor_detector: ArrivalDetector


def _beepbeep(**signal):
    target = linear_chirp(**signal)
    anchor = target[::-1].copy()
    return SignalPlan(target, anchor, ChirpDetector(target), ChirpDetector(anchor))


def _far(**signal):
    target = repeated_noise_burst(**signal, seed=0)
    anchor = repeated_noise_burst(**signal, seed=1)
    return SignalPlan(
        target, anchor,
        FarDetector(target, signal["sample_rate"]), FarDetector(anchor, signal["sample_rate"]),
    )


DEFAULT_METHOD = "BeepBeep"
_SIGNAL_FACTORIES = {DEFAULT_METHOD: _beepbeep, "FAR": _far}
AVAILABLE_METHODS = tuple(_SIGNAL_FACTORIES)


def make_signal_plan(method, sample_rate, settings):
    return _SIGNAL_FACTORIES[method](
        sample_rate=sample_rate, duration=settings.duration,
        start_hz=settings.start_hz, end_hz=settings.end_hz, amplitude=settings.amplitude,
    )
