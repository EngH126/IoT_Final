"""Calibrate, track from the pilot, then reacquire absolute range on loss or expiry."""

from dataclasses import dataclass, replace
from math import isfinite
from threading import Event
from time import monotonic

from audio.capture_history import CaptureDiscontinuity
from audio.phase_pilot import PilotLayout
from ranging.phase import AbsoluteReference, PhaseLockLost, PhaseTracker
from session.beepbeep_session import RoundResult

from .acoustic import AcousticObservation
from .events import ExperimentEvent


@dataclass(frozen=True)
class PhaseSettings:
    frequencies_hz: tuple[float, float] = (3_000.0, 5_000.0)
    block_seconds: float = 0.01
    window_seconds: float = 2.0
    max_speed_m_s: float = 1.25
    calibration_spread_m: float = 0.08
    min_snr_db: float = 8.0

    def validate(self, sample_rate, sound_speed, network_timeout):
        if len(self.frequencies_hz) != 2:
            raise ValueError("Phase tracking requires two pilot frequencies.")
        lower, upper = self.frequencies_hz
        if not 0 < lower < upper < sample_rate / 2:
            raise ValueError("Pilot frequencies must be increasing and below Nyquist.")
        if not isfinite(self.block_seconds) or self.block_seconds <= 0:
            raise ValueError("Phase block duration must be positive and finite.")
        if min(lower, upper - lower) * self.block_seconds < 2:
            raise ValueError("A phase block must resolve both pilot frequencies.")
        if not isfinite(self.window_seconds) or self.window_seconds < 2 * self.block_seconds:
            raise ValueError("The tracking window must include at least two phase blocks.")
        if self.window_seconds + 0.5 >= network_timeout:
            raise ValueError("Network timeout must exceed the phase window by more than 0.5 seconds.")
        if not 0 < self.max_speed_m_s * self.block_seconds < sound_speed / (2 * upper):
            raise ValueError("Phase speed limit must fit within a half wavelength per block.")
        if not isfinite(self.calibration_spread_m) or self.calibration_spread_m <= 0:
            raise ValueError("Calibration spread must be positive and finite.")
        if not isfinite(self.min_snr_db) or self.min_snr_db < 0:
            raise ValueError("Minimum pilot SNR must be finite and nonnegative.")


class PhaseRun:
    def __init__(self, config, audio, history, acoustic, stop, emit):
        self._config = config
        self._settings = config.tracking
        self._layout = PilotLayout.for_rate(
            audio.sample_rate, self._settings.block_seconds, self._settings.window_seconds,
        )
        self._history = history
        self._acoustic = acoustic
        self._stop = stop
        self._emit = emit
        self._reference = AbsoluteReference(self._settings.calibration_spread_m)
        self._reading = 0

    def target(self, session):
        self._state("calibrating")
        while not self._done():
            handoff = self._reference.needs_pilot
            round_id = session.begin_round(wait_for_anchor=True)
            try:
                observation = self._observe(self._acoustic.mark(), target=True)
            except InterruptedError:
                if not self._stop.is_set():
                    raise
                observation = AcousticObservation()
            result = session.finish_round(
                round_id, observation.timing, received_snr_db=observation.received_snr_db,
                drain_on_cancel=True,
            )
            distance = self._calibrate(result)
            if handoff:
                reason = "phase_calibration_retry" if distance is None else "phase_stopped"
                try:
                    if distance is not None and not self._done():
                        reason = self._track(observation.reply_end_frame, distance)
                except InterruptedError:
                    if not self._stop.is_set():
                        raise
                finally:
                    session.finish_phase(reason)
                if not self._done() and distance is not None:
                    self._state("reacquiring", reason)
            if self._done():
                break
            # The sound device may still have a pilot block queued after cancellation.
            gap = max(self._config.round_gap, 0.1) if handoff else self._config.round_gap
            self._stop.wait(gap)
        self._emit(ExperimentEvent("measurement_finished"))
        session.stop()

    def anchor(self, session):
        self._state("calibrating")
        pilot = self._layout.waveform(
            self._config.audio.sample_rate, self._settings.frequencies_hz, self._config.chirp.amplitude,
        )
        start = None

        def prepare():
            nonlocal start
            start = self._acoustic.mark()

        while (round_id := session.next_round(prepare=prepare)) is not None:
            handoff = self._reference.needs_pilot
            cancel = Event() if handoff else None
            observation = self._observe(
                start, target=False, reply_tail=pilot if handoff else None, cancel_playback=cancel,
            )
            result = session.finish_round(
                round_id, observation.timing, received_snr_db=observation.received_snr_db,
            )
            distance = self._calibrate(result)
            if handoff:
                if distance is not None:
                    self._state("tracking")
                try:
                    reason = session.finish_phase(cancel)
                finally:
                    cancel.set()
                if distance is not None and reason != "phase_stopped":
                    self._state("reacquiring", reason)
        self._emit(ExperimentEvent("measurement_finished"))

    def _observe(self, start, **kwargs):
        observation = self._acoustic.measure(start, **kwargs)
        if observation.diagnostic:
            self._emit(ExperimentEvent("diagnostic", observation.diagnostic))
        return observation

    def _calibrate(self, result):
        distance = self._reference.add(result.distance_m)
        # Intermediate readings contribute elapsed time but are not published as trusted ranges.
        reason = None if distance is not None else result.reason or "calibrating"
        self._publish(replace(result, distance_m=distance, reason=reason))
        return distance

    def _track(self, reply_end, distance):
        rate = self._config.audio.sample_rate
        layout = self._layout
        tracker = PhaseTracker(
            rate, layout.block_frames, self._settings.frequencies_hz, distance,
            self._config.sound_speed, self._settings.max_speed_m_s, self._settings.min_snr_db,
        )
        start = reply_end + layout.first_block_offset
        for block in range(layout.block_count):
            if self._done():
                return "phase_stopped"
            frame = start + block * layout.block_frames
            reason = self._track_block(tracker, frame, first=block == 0)
            if reason is not None:
                self._publish(RoundResult(0, None, reason), source="phase")
                return reason
        return "phase_window_elapsed"

    def _track_block(self, tracker, frame, *, first):
        try:
            samples = self._history.recording_from(
                frame, self._layout.block_frames, monotonic() + 0.25, self._stop, exact=True,
            )
            estimate = tracker.update(frame, samples)
        except CaptureDiscontinuity:
            return "phase_capture_gap"
        except TimeoutError:
            return "phase_capture_timeout"
        except PhaseLockLost as exc:
            return str(exc)
        if first:
            self._state("tracking")
        else:
            self._publish(RoundResult(0, estimate.distance_m), source="phase", phase=estimate)
        return None

    def _publish(self, result, *, source="absolute", phase=None):
        self._reading += 1
        result = replace(result, round_id=self._reading)
        self._emit(ExperimentEvent("result", result=result, round_id=self._reading,
                                   source=source, phase=phase))

    def _state(self, state, message=""):
        self._emit(ExperimentEvent("tracking_state", message, tracking_state=state))

    def _done(self):
        return self._stop.is_set() or self._reading == self._config.round_limit
