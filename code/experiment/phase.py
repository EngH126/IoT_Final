"""Calibrate, track from the pilot, then reacquire absolute range on loss or expiry."""

from dataclasses import dataclass, replace
from math import isfinite
from threading import Event
from time import monotonic

from audio.capture_history import CaptureDiscontinuity
from audio.phase_pilot import PilotLayout
from ranging.phase import AbsoluteReference, PhaseLockLost, PhaseTracker
from session.protocol import ProtocolError
from session.results import RoundResult

from .absolute import wait_round_gap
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
    def __init__(self, config, history, exchange, stop, emit):
        self._config = config
        self._settings = config.tracking
        self._layout = PilotLayout.for_rate(
            config.audio.sample_rate, self._settings.block_seconds, self._settings.window_seconds,
        )
        self._history = history
        self._exchange = exchange
        self._stop = stop
        self._emit = emit
        self._reference = AbsoluteReference(self._settings.calibration_spread_m)
        self._reading = 0

    def anchor(self, channel):
        self._state("calibrating")
        round_id = 1
        while not self._done(channel):
            handoff = self._reference.needs_pilot
            observation = self._exchange.initiate(
                channel, round_id, pilot=handoff, report_round=False,
            )
            if observation is None:
                break
            result = self._exchange.calculate(channel, round_id, observation)
            distance = self._calibrate(channel, result)
            if handoff:
                try:
                    if distance is not None and not self._done(channel):
                        reason = self._track(channel, observation.reply_end_frame, distance)
                        if not self._done(channel):
                            self._share_state(channel, "reacquiring", reason)
                except InterruptedError:
                    if not self._stop.is_set():
                        raise
                finally:
                    channel.send("pilot_stop", round=round_id)
                    channel.control("pilot_stopped", round_id=round_id)
            if self._done(channel):
                break
            # The sound device may still have a pilot block queued after cancellation.
            gap = max(self._config.round_gap, 0.1) if handoff else self._config.round_gap
            wait_round_gap(channel, self._stop, gap)
            round_id += 1
        self._emit(ExperimentEvent("measurement_finished"))
        channel.finish()

    def target(self, channel):
        self._state("calibrating")
        pilot = self._layout.waveform(
            self._config.audio.sample_rate, self._settings.frequencies_hz, self._config.chirp.amplitude,
        )
        round_id = 1
        while True:
            message = channel.control("begin", "stop", request_stop=True)
            if message["type"] == "stop":
                break
            handoff = message.get("pilot")
            if type(handoff) is not bool:
                raise ProtocolError("The anchor must specify whether to append a pilot.")
            cancel = Event() if handoff else None
            try:
                self._exchange.respond(
                    channel, round_id, message, reply_tail=pilot if handoff else None,
                    cancel_playback=cancel, report_round=False,
                )
                self._receive(channel.control("result", request_stop=True), "absolute")
                if handoff:
                    self._receive_pilot(channel, round_id)
            finally:
                if cancel is not None:
                    cancel.set()
            if handoff:
                channel.send("pilot_stopped", round=round_id)
            round_id += 1
        self._emit(ExperimentEvent("measurement_finished"))
        channel.send("stopped")

    def _receive_pilot(self, channel, round_id):
        while True:
            message = channel.control("phase_state", "result", "pilot_stop", request_stop=True)
            if message["type"] == "result":
                self._receive(message, "phase")
            elif message["type"] == "phase_state":
                state, reason = message.get("state"), message.get("reason")
                if state not in ("tracking", "reacquiring") or not isinstance(reason, str):
                    raise ProtocolError("The anchor sent an invalid phase tracking state.")
                self._state(state, reason)
            else:
                if type(message.get("round")) is not int or message["round"] != round_id:
                    raise ProtocolError(f"Unexpected pilot stop for round {round_id}.")
                return

    def _receive(self, message, source):
        self._reading += 1
        self._exchange.receive_result(self._reading, message, expected_source=source)

    def _calibrate(self, channel, result):
        distance = self._reference.add(result.distance_m)
        # Intermediate readings contribute elapsed time but are not published as trusted ranges.
        reason = None if distance is not None else result.reason or "calibrating"
        self._publish(channel, replace(result, distance_m=distance, reason=reason))
        return distance

    def _track(self, channel, reply_end, distance):
        rate = self._config.audio.sample_rate
        layout = self._layout
        tracker = PhaseTracker(
            rate, layout.block_frames, self._settings.frequencies_hz, distance,
            self._config.sound_speed, self._settings.max_speed_m_s, self._settings.min_snr_db,
        )
        start = reply_end + layout.first_block_offset
        for block in range(layout.block_count):
            if self._done(channel):
                return "phase_stopped"
            frame = start + block * layout.block_frames
            reason = self._track_block(channel, tracker, frame, first=block == 0)
            if reason is not None:
                self._publish(channel, RoundResult(0, None, reason), source="phase")
                return reason
        return "phase_window_elapsed"

    def _track_block(self, channel, tracker, frame, *, first):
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
            self._share_state(channel, "tracking")
        else:
            self._publish(channel, RoundResult(0, estimate.distance_m), source="phase", phase=estimate)
        return None

    def _publish(self, channel, result, *, source="absolute", phase=None):
        self._reading += 1
        result = replace(result, round_id=self._reading)
        self._exchange.publish(channel, result, source=source, phase=phase)

    def _share_state(self, channel, state, reason=""):
        channel.send("phase_state", state=state, reason=reason)
        self._state(state, reason)

    def _state(self, state, message=""):
        self._emit(ExperimentEvent("tracking_state", message, tracking_state=state))

    def _done(self, channel):
        return (self._stop.is_set() or channel.peer_stop.is_set()
                or self._reading == self._config.round_limit)
