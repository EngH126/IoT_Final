"""Convert the two devices' local chirp intervals to a distance."""

from dataclasses import dataclass
from math import isfinite

from .detection import ChirpArrival, ChirpDetector


@dataclass(frozen=True)
class LocalTiming:
    first: ChirpArrival
    second: ChirpArrival
    sample_rate: float

    def __post_init__(self):
        if not isfinite(self.sample_rate) or self.sample_rate <= 0:
            raise ValueError("Sample rate must be positive and finite.")
        if not isfinite(self.delta_samples) or self.first.sample_index < 0 or self.delta_samples <= 0:
            raise ValueError("The second arrival must follow the first.")

    @property
    def delta_samples(self):
        return self.second.sample_index - self.first.sample_index

    @property
    def interval_seconds(self):
        return self.delta_samples / self.sample_rate


def measure_local_timing(
    detector: ChirpDetector,
    recording,
    sample_rate,
    first_window: tuple[int, int],
    second_window: tuple[int, int],
) -> LocalTiming:
    """Find the first and second chirps in this device's continuous recording."""
    if first_window[1] > second_window[0]:
        raise ValueError("The first and second chirp search windows must be disjoint and ordered.")
    first = detector.detect(recording, *first_window)
    second = detector.detect(recording, *second_window)
    return LocalTiming(first, second, sample_rate)


def distance_from_intervals(
    initiator_interval_s, responder_interval_s, sound_speed=343.0, a_self_m=0.0, b_self_m=0.0,
    *, distance_offset_m=0.0,
):
    """Return meters using the initiator's interval minus the responder's interval."""
    if not all(isfinite(value) and value > 0
               for value in (initiator_interval_s, responder_interval_s, sound_speed)):
        raise ValueError("Intervals and sound speed must be positive and finite.")
    if not all(isfinite(value) and value >= 0 for value in (a_self_m, b_self_m)):
        raise ValueError("Self-path distances must be nonnegative and finite.")
    if not isfinite(distance_offset_m):
        raise ValueError("Distance offset must be finite.")
    # The interval difference cancels the reply delay and leaves both cross-paths minus both self-paths.
    distance = (sound_speed * (initiator_interval_s - responder_interval_s)
                + a_self_m + b_self_m) / 2 + distance_offset_m
    if not isfinite(distance) or distance < 0:
        raise ValueError("Intervals and self-path distances yield an invalid range.")
    return distance
