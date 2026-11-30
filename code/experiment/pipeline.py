"""Run one acoustic round while the preceding round exchanges its result."""

from concurrent.futures import ThreadPoolExecutor

from session.beepbeep_session import compute_result, read_result, result_fields, timing_fields
from session.protocol import ProtocolError

from .acoustic import AcousticObservation
from .events import ExperimentEvent


class PipelinedRun:
    def __init__(self, config, acoustic, measure, stop_event, emit):
        self._config = config
        self._acoustic = acoustic
        self._measure = measure
        self._stop = stop_event
        self._emit = emit

    def target(self, session):
        config = self._config
        calibration = (config.sound_speed, config.a_self_m, config.b_self_m)
        with (ThreadPoolExecutor(max_workers=1, thread_name_prefix="beepbeep-result") as results,
              session.open_pipeline() as channel):
            previous = None
            round_id = 1
            while not self._stop.is_set():
                channel.send("begin", round=round_id)
                channel.control("armed", round_id=round_id)
                self._emit(ExperimentEvent("round_started", round_id=round_id))
                try:
                    start = self._acoustic.mark()
                    observation = self._measure(start, round_id, target=True)
                except InterruptedError:
                    if not self._stop.is_set():
                        raise
                    observation = AcousticObservation()

                # Acoustic work for this round was allowed to run while the previous
                # result was in flight. Drain it before queuing another result.
                if previous is not None:
                    previous.result()
                previous = results.submit(
                    self._target_result, channel, round_id, observation, calibration,
                )
                if round_id == config.round_limit or self._stop.wait(config.round_gap):
                    break
                round_id += 1

            if previous is not None:
                previous.result()
            self._emit(ExperimentEvent("measurement_finished"))
            channel.send("stop")
            channel.control("stopped")

    def anchor(self, session):
        with (ThreadPoolExecutor(max_workers=1, thread_name_prefix="beepbeep-result") as results,
              session.open_pipeline() as channel):
            previous = None
            round_id = 1
            while True:
                message = channel.control("begin", "stop", cancel=self._stop)
                if message["type"] == "stop":
                    break
                if type(message.get("round")) is not int or message["round"] != round_id:
                    raise ProtocolError(f"Expected new round {round_id}, got {message.get('round')!r}.")
                start = self._acoustic.mark()
                channel.send("armed", round=round_id)
                self._emit(ExperimentEvent("round_started", round_id=round_id))
                observation = self._measure(start, round_id, target=False)

                if previous is not None:
                    previous.result()
                previous = results.submit(self._anchor_result, channel, round_id, observation)
                round_id += 1

            if previous is not None:
                previous.result()
            self._emit(ExperimentEvent("measurement_finished"))
            channel.send("stopped")

    def _target_result(self, channel, round_id, observation, calibration):
        message = channel.measurement("timing", round_id)
        try:
            result = compute_result(
                round_id, observation.timing, message, calibration, observation.received_snr_db,
            )
        except ValueError as exc:
            raise ProtocolError(str(exc)) from exc
        channel.send("result", **result_fields(result))
        self._emit(ExperimentEvent("result", result=result))

    def _anchor_result(self, channel, round_id, observation):
        channel.send("timing", **timing_fields(
            round_id, observation.timing, observation.received_snr_db,
        ))
        message = channel.measurement("result", round_id)
        try:
            result = read_result(round_id, message)
        except ValueError as exc:
            raise ProtocolError(str(exc)) from exc
        self._emit(ExperimentEvent("result", result=result))
