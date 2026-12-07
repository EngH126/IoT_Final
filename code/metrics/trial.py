"""Capture experiment conditions, per-round measurements, and rate statistics."""

from dataclasses import dataclass
from math import isfinite
from statistics import fmean, variance
from threading import Lock
from time import monotonic
from types import MappingProxyType
from typing import Literal, Mapping
from uuid import uuid4


@dataclass(frozen=True)
class TrialCondition:
    experiment: str
    reference_m: float | None = None
    orientation: str = ""
    repeat: int = 1
    scene: str = ""
    noise_condition: str = ""
    noise_level_dba: float | None = None
    motion: str = ""
    trajectory: str = ""
    notes: str = ""

    def __post_init__(self):
        if not self.experiment.strip() or type(self.repeat) is not int or self.repeat < 1:
            raise ValueError("Give the experiment a name and a positive repeat number.")
        if self.reference_m is not None and (
            not isfinite(self.reference_m) or self.reference_m < 0
        ):
            raise ValueError("Reference distance must be nonnegative and finite.")
        if self.noise_level_dba is not None and not isfinite(self.noise_level_dba):
            raise ValueError("Noise level must be finite when provided.")


@dataclass(frozen=True)
class RoundMeasurement:
    round_id: int
    elapsed_s: float
    distance_m: float | None
    absolute_error_m: float | None
    reason: str | None
    snr_a_to_b_db: float | None
    snr_b_to_a_db: float | None
    source: Literal["absolute", "phase"] = "absolute"
    pilot_snr_db: float | None = None


@dataclass(frozen=True)
class TrialSummary:
    trial_count: int
    duration_s: float
    total_rounds: int
    valid_rounds: int
    valid_fraction: float | None
    effective_hz: float | None
    error_count: int
    mean_absolute_error_m: float | None
    absolute_error_variance_m2: float | None
    snr_a_to_b_count: int
    mean_snr_a_to_b_db: float | None
    snr_b_to_a_count: int
    mean_snr_b_to_a_db: float | None


@dataclass(frozen=True)
class TrialSnapshot:
    trial_id: str
    condition: TrialCondition
    settings: Mapping[str, str | int | float | None]
    rounds: tuple[RoundMeasurement, ...]
    duration_s: float
    finished: bool

    def summary(self) -> TrialSummary:
        return _summarize(self.rounds, self.duration_s, trial_count=1)


class TrialRecorder:
    """Thread-safe recorder whose timestamps share a single monotonic clock."""

    def __init__(self, condition: TrialCondition, settings=None):
        self.trial_id = str(uuid4())
        self.condition = condition
        self.settings = MappingProxyType(dict(settings or {}))
        self._lock = Lock()
        self._start = None
        self._end = None
        self._rounds = []

    def start(self, timestamp=None):
        stamp = _timestamp(timestamp)
        with self._lock:
            if self._start is not None:
                raise RuntimeError("This trial has already started.")
            self._start = stamp

    def record(
        self, round_id, distance_m, *, timestamp=None, reason=None,
        snr_a_to_b_db=None, snr_b_to_a_db=None, source="absolute", pilot_snr_db=None,
    ) -> RoundMeasurement:
        stamp = _timestamp(timestamp)
        if type(round_id) is not int or round_id < 1:
            raise ValueError("Round ID must be a positive integer.")
        if distance_m is not None and (not isfinite(distance_m) or distance_m < 0):
            raise ValueError("Measured distance must be nonnegative and finite.")
        if any(value is not None and not isfinite(value)
               for value in (snr_a_to_b_db, snr_b_to_a_db, pilot_snr_db)):
            raise ValueError("SNR must be finite when available.")
        if source not in ("absolute", "phase"):
            raise ValueError("Measurement source must be absolute or phase.")
        with self._lock:
            if self._start is None or self._end is not None:
                raise RuntimeError("A round can only be recorded during an active trial.")
            elapsed = stamp - self._start
            if elapsed < 0 or (self._rounds and (
                round_id <= self._rounds[-1].round_id or elapsed < self._rounds[-1].elapsed_s
            )):
                raise ValueError("Round IDs and times must follow the recording order.")
            reference = self.condition.reference_m
            error = (abs(distance_m - reference)
                     if distance_m is not None and reference is not None else None)
            row = RoundMeasurement(
                round_id, elapsed, distance_m, error, reason,
                snr_a_to_b_db, snr_b_to_a_db, source, pilot_snr_db,
            )
            self._rounds.append(row)
            return row

    def finish(self, timestamp=None):
        stamp = _timestamp(timestamp)
        with self._lock:
            if self._start is None or self._end is not None:
                return
            if stamp < self._start or (self._rounds and stamp - self._start < self._rounds[-1].elapsed_s):
                raise ValueError("The trial cannot end before its recorded measurements.")
            self._end = stamp

    def snapshot(self, timestamp=None) -> TrialSnapshot:
        with self._lock:
            elapsed = self._elapsed(_timestamp(timestamp))
            return TrialSnapshot(
                self.trial_id, self.condition, self.settings,
                tuple(row for row in self._rounds if row.elapsed_s <= elapsed),
                elapsed, self._end is not None,
            )

    def recent_hz(self, window_s=5.0, timestamp=None) -> float | None:
        """Count valid results in a trailing window, including time spent on failures."""
        if not isfinite(window_s) or window_s <= 0:
            raise ValueError("Rate window must be positive and finite.")
        stamp = _timestamp(timestamp)
        with self._lock:
            elapsed = self._elapsed(stamp)
            span = min(window_s, elapsed)
            if span <= 0:
                return None
            count = 0
            for row in reversed(self._rounds):
                if row.elapsed_s <= elapsed - span:
                    break
                if row.elapsed_s <= elapsed and row.distance_m is not None:
                    count += 1
            return count / span

    def _elapsed(self, stamp):
        end = self._end if self._end is not None else stamp
        return max(0.0, end - self._start) if self._start is not None else 0.0


def _timestamp(value):
    value = monotonic() if value is None else value
    if not isfinite(value):
        raise ValueError("Timestamp must be finite.")
    return value


def _summarize(rounds, duration_s, trial_count):
    rounds = tuple(rounds)
    valid = sum(row.distance_m is not None for row in rounds)
    errors = [row.absolute_error_m for row in rounds if row.absolute_error_m is not None]
    ab = [row.snr_a_to_b_db for row in rounds if row.snr_a_to_b_db is not None]
    ba = [row.snr_b_to_a_db for row in rounds if row.snr_b_to_a_db is not None]
    return TrialSummary(
        trial_count, duration_s, len(rounds), valid,
        valid / len(rounds) if rounds else None,
        valid / duration_s if duration_s > 0 else None,
        len(errors), fmean(errors) if errors else None, variance(errors) if len(errors) > 1 else None,
        len(ab), fmean(ab) if ab else None, len(ba), fmean(ba) if ba else None,
    )
