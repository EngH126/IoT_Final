"""Build the BeepBeep chirp pair and its arrival detectors."""

from dataclasses import dataclass

import numpy as np

from audio.waveforms import linear_chirp
from ranging.detection import ChirpDetector


DEFAULT_METHOD = "BeepBeep"
AVAILABLE_METHODS = (DEFAULT_METHOD,)


@dataclass(frozen=True)
class SignalPlan:
    target_signal: np.ndarray
    anchor_signal: np.ndarray
    target_detector: ChirpDetector
    anchor_detector: ChirpDetector


def make_signal_plan(sample_rate, settings):
    target = linear_chirp(
        sample_rate=sample_rate, duration=settings.duration,
        start_hz=settings.start_hz, end_hz=settings.end_hz, amplitude=settings.amplitude,
    )
    # The time-reversed chirp lets both devices distinguish the anchor from the reply.
    anchor = target[::-1].copy()
    return SignalPlan(target, anchor, ChirpDetector(target), ChirpDetector(anchor))
