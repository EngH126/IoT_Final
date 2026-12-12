"""Coordinate complete ranging rounds and publish the anchor's result."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import logging
from time import monotonic

from session.protocol import ProtocolError
from session.results import compute_result, read_result, result_fields, timing_fields

from .acoustic import AcousticObservation
from .events import ExperimentEvent


audio_log = logging.getLogger("experiment.audio")


class AbsoluteExchange:
    def __init__(self, config, acoustic, stop, emit):
        self._acoustic = acoustic
        self._stop = stop
        self._emit = emit
        self._calibration = (config.sound_speed, config.a_self_m, config.b_self_m)
        self._distance_offset_m = config.distance_offset_m

    def initiate(self, channel, round_id, *, pilot=False, report_round=True):
        start = self._mark()
        if start is None:
            return None
        channel.send("begin", round=round_id, pilot=pilot)
        # The target marks its recording before acknowledging, so it can capture B's first chirp.
        channel.control("armed", round_id=round_id)
        if report_round:
            self._emit(ExperimentEvent("round_started", round_id=round_id))
        return self._measure(start, round_id, initiator=True)

    def respond(self, channel, round_id, message, *, reply_tail=None, cancel_playback=None,
                report_round=True):
        actual = message.get("round")
        if type(actual) is not int or actual != round_id:
            raise ProtocolError(f"Expected new round {round_id}, got {actual!r}.")
        start = self._mark()
        channel.send("armed", round=round_id)
        if report_round:
            self._emit(ExperimentEvent("round_started", round_id=round_id))
        observation = self._measure(
            start, round_id, initiator=False, reply_tail=reply_tail, cancel_playback=cancel_playback,
        )
        channel.send("timing", **timing_fields(round_id, observation.timing, observation.received_snr_db))

    def calculate(self, channel, round_id, observation):
        message = channel.measurement("timing", round_id)
        return self._combine(round_id, observation, message)

    def _combine(self, round_id, observation, message):
        result = compute_result(
            round_id, observation.timing, message, self._calibration, observation.received_snr_db,
            distance_offset_m=self._distance_offset_m,
        )
        if audio_log.isEnabledFor(logging.DEBUG):
            _log_round_audio(round_id, observation, message, result)
        return result

    def publish(self, channel, result, *, source="absolute", phase=None):
        channel.send("result", **result_fields(result, source=source, phase=phase))
        self._emit_result(result, source, phase)

    def receive_result(self, round_id, message, *, expected_source=None):
        result, source, phase = read_result(round_id, message)
        if expected_source is not None and source != expected_source:
            raise ProtocolError(f"Expected an {expected_source} ranging result.")
        self._emit_result(result, source, phase)

    def _emit_result(self, result, source, phase):
        self._emit(ExperimentEvent("result", result=result, round_id=result.round_id,
                                   source=source, phase=phase))

    def _mark(self):
        try:
            return self._acoustic.mark()
        except InterruptedError:
            if not self._stop.is_set():
                raise
            return None

    def _measure(self, start, round_id, **kwargs):
        if start is None:
            return AcousticObservation()
        try:
            observation = self._acoustic.measure(start, **kwargs)
        except InterruptedError:
            if not self._stop.is_set():
                raise
            return AcousticObservation()
        if observation.diagnostic:
            self._emit(ExperimentEvent("diagnostic", f"Round {round_id}: {observation.diagnostic}"))
        return observation


class AbsoluteRun:
    def __init__(self, config, exchange, stop, emit):
        self._config = config
        self._exchange = exchange
        self._stop = stop
        self._emit = emit

    def anchor(self, channel):
        with self._result_worker() as worker:
            previous = None
            round_id = 1
            while not self._stop.is_set() and not channel.peer_stop.is_set():
                observation = self._exchange.initiate(channel, round_id)
                if observation is None:
                    break
                if previous is not None:
                    previous.result()
                if worker is None:
                    self._publish(channel, round_id, observation)
                else:
                    previous = worker.submit(self._publish, channel, round_id, observation)
                if round_id == self._config.round_limit:
                    break
                wait_round_gap(channel, self._stop, self._config.round_gap)
                round_id += 1
            if previous is not None:
                previous.result()
            self._emit(ExperimentEvent("measurement_finished"))
            channel.finish()

    def target(self, channel):
        with self._result_worker() as worker:
            previous = None
            round_id = 1
            while True:
                message = channel.control("begin", "stop", request_stop=True)
                if message["type"] == "stop":
                    break
                self._exchange.respond(channel, round_id, message)
                if previous is not None:
                    previous.result()
                if worker is None:
                    self._receive(channel, round_id)
                else:
                    previous = worker.submit(self._receive, channel, round_id)
                round_id += 1
            if previous is not None:
                previous.result()
            self._emit(ExperimentEvent("measurement_finished"))
            channel.send("stopped")

    def _publish(self, channel, round_id, observation):
        result = self._exchange.calculate(channel, round_id, observation)
        self._exchange.publish(channel, result)

    def _receive(self, channel, round_id):
        message = channel.measurement("result", round_id)
        self._exchange.receive_result(round_id, message, expected_source="absolute")

    def _result_worker(self):
        if self._config.scheduling == "pipeline":
            return ThreadPoolExecutor(max_workers=1, thread_name_prefix="ranging-result")
        return nullcontext()


def _log_round_audio(round_id, observation, target, result):
    timing = observation.timing
    arrivals = (timing.first, timing.second) if timing is not None else (observation.first_arrival,)
    anchor_peaks = ", ".join(f"{peak.sample_index:.2f}/{peak.correlation:.3f}"
                             for peak in arrivals if peak is not None)
    target_samples = target.get("delta_samples")
    target_ms = None if target_samples is None else round(1000 * target_samples / target["sample_rate"], 3)
    anchor_ms = None if timing is None else round(1000 * timing.interval_seconds, 3)
    audio_log.debug(
        "round=%d B_peaks_frame/correlation=[%s] B_ms=%s A_ms=%s A_status=%s distance_m=%s reason=%s diagnostic=%s",
        round_id, anchor_peaks, anchor_ms, target_ms, target.get("audio_status"),
        result.distance_m, result.reason, observation.diagnostic or "-",
    )


def wait_round_gap(channel, stop, seconds):
    """Allow either device to stop during the quiet interval."""
    deadline = monotonic() + seconds
    while not stop.is_set():
        remaining = deadline - monotonic()
        if remaining <= 0 or channel.peer_stop.wait(min(remaining, 0.05)):
            return
