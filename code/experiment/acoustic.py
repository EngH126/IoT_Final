"""One live acoustic exchange using role-specific signals."""

from dataclasses import dataclass
from math import ceil, floor
from time import monotonic

import numpy as np

from audio.capture_history import CaptureDiscontinuity
from audio.signal_quality import BandSnrEstimator
from ranging.beepbeep import LocalTiming
from ranging.detection import ChirpArrival, ChirpNotFoundError

from .methods import DEFAULT_METHOD, make_signal_plan


@dataclass(frozen=True)
class AcousticObservation:
    timing: LocalTiming | None = None
    received_snr_db: float | None = None
    diagnostic: str = ""
    reply_end_frame: int | None = None
    first_arrival: ChirpArrival | None = None


class AcousticRound:
    def __init__(self, audio, history, chirp_settings, timeout, stop_event, *, method=DEFAULT_METHOD,
                 b_debug=None):
        self._audio = audio
        self._history = history
        self._timeout = timeout
        self._stop = stop_event
        self._signals = make_signal_plan(method, audio.sample_rate, chirp_settings)
        self._chirp_frames = len(self._signals.target_signal)
        self._lookahead = max(1, round(0.02 * audio.sample_rate))
        self._snr = BandSnrEstimator(audio.sample_rate, chirp_settings.start_hz, chirp_settings.end_hz)
        self._b_debug = b_debug
        if b_debug is not None:
            b_debug.reference = self._signals.anchor_signal

    @property
    def signals(self):
        return self._signals

    def mark(self):
        return self._history.mark(self._stop, min_frames=self._chirp_frames)

    def find_anchor(self, start_frame, trace=None):
        return self._find(self._signals.anchor_detector, start_frame, "B", trace)

    def measure(self, start_frame, *, initiator, reply_tail=None, cancel_playback=None, round_id=None):
        trace = None
        try:
            background = self._history.recording_from(
                start_frame - self._chirp_frames, self._chirp_frames,
                monotonic(), self._stop, exact=True,
            )
        except (CaptureDiscontinuity, TimeoutError):
            background = None
        if initiator:
            if self._b_debug is not None:
                trace = self._b_debug.new_round(round_id, start_frame)
            self._audio.play(self._signals.anchor_signal)
        remote_chirp = None
        timing = None
        first = None
        diagnostic = ""
        try:
            first, first_samples = self.find_anchor(start_frame, trace)
            if not initiator:
                remote_chirp = first_samples
                if reply_tail is None:
                    self._audio.play(self._signals.target_signal)
                else:
                    reply = np.concatenate((self._signals.target_signal, reply_tail))
                    self._audio.play(reply, cancel_event=cancel_playback)
            reply_start = floor(first.sample_index) + self._chirp_frames
            second, second_samples = self._find(self._signals.target_detector, reply_start, "A")
            if initiator:
                remote_chirp = second_samples
            timing = LocalTiming(first, second, self._audio.sample_rate)
        except (CaptureDiscontinuity, ChirpNotFoundError) as exc:
            diagnostic = str(exc)
        if trace is not None:
            self._b_debug.finish_round(trace, first, diagnostic, self._audio.dropped_blocks)
        reply_end = ceil(second.sample_index) + self._chirp_frames if timing is not None else None
        return AcousticObservation(
            timing, self._snr.estimate(remote_chirp, background), diagnostic, reply_end, first,
        )

    def _find(self, detector, start_frame, role, trace=None):
        deadline = monotonic() + self._timeout
        required = self._chirp_frames + self._lookahead
        while True:
            if trace is not None:
                trace.required_frames = required
            try:
                samples = self._history.recording_from(start_frame, required, deadline, self._stop)
            except TimeoutError as exc:
                if trace is not None:
                    trace.outcome = "capture_wait_timeout"
                raise ChirpNotFoundError(f"Chirp {role} was not detected in time.") from exc
            except CaptureDiscontinuity:
                if trace is not None:
                    trace.outcome = "capture_discontinuity"
                raise
            # Leave a little audio after a candidate so that its peak can be compared with echoes.
            stop = len(samples) - self._chirp_frames - self._lookahead + 1
            if trace is not None:
                trace.attempt(samples, stop, monotonic() - deadline + self._timeout)
            try:
                arrival = detector.detect(samples, stop_frame=stop)
            except ChirpNotFoundError:
                if monotonic() >= deadline:
                    if trace is not None:
                        trace.outcome = "no_match_before_deadline"
                    raise ChirpNotFoundError(f"Chirp {role} was not detected in time.") from None
                required = len(samples) + self._lookahead
            else:
                if trace is not None:
                    trace.outcome = "detected"
                first_sample = round(arrival.sample_index)
                window = samples[first_sample : first_sample + self._chirp_frames]
                return ChirpArrival(start_frame + arrival.sample_index, arrival.correlation), window
