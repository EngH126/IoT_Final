"""Run the audio, ranging, and session layers from one GUI-friendly interface."""

from dataclasses import asdict, dataclass, field
from functools import partial
from math import isfinite
import socket
from threading import Event, Lock
from typing import Literal

from audio.audio_stream import AudioStream
from audio.capture_history import CaptureHistory
from session.beepbeep_session import (
    DEFAULT_PORT, DEFAULT_TIMEOUT, AnchorSession, TargetSession,
)
from session.phase import PhaseAnchorSession, PhaseTargetSession

from .acoustic import AcousticObservation, AcousticRound
from .events import ExperimentEvent
from .methods import AVAILABLE_METHODS, DEFAULT_METHOD
from .phase import PhaseRun, PhaseSettings
from .pipeline import PipelinedRun


DEFAULT_ROUND_GAP = 0.05


@dataclass(frozen=True)
class AudioSettings:
    sample_rate: int = 48_000
    input_device: int | None = None
    output_device: int | None = None
    input_channels: int = 1
    output_channels: int = 1
    input_channel: int = 0


@dataclass(frozen=True)
class ChirpSettings:
    duration: float = 0.05
    start_hz: float = 2_000
    end_hz: float = 6_000
    amplitude: float = 0.15


@dataclass(frozen=True)
class ExperimentConfig:
    role: Literal["target", "anchor"]
    host: str
    port: int = DEFAULT_PORT
    audio: AudioSettings = field(default_factory=AudioSettings)
    chirp: ChirpSettings = field(default_factory=ChirpSettings)
    round_limit: int | None = None
    round_gap: float = DEFAULT_ROUND_GAP
    chirp_timeout: float = 0.8
    network_timeout: float = DEFAULT_TIMEOUT
    sound_speed: float = 343.0
    a_self_m: float = 0.0
    b_self_m: float = 0.0
    scheduling: Literal["pipeline", "serial"] = "pipeline"
    method: str = DEFAULT_METHOD
    tracking: PhaseSettings | None = None

    def __post_init__(self):
        if self.role not in ("target", "anchor") or not self.host:
            raise ValueError("Choose a target or anchor role and an IPv4 hostname or address.")
        if not 1 <= self.port <= 65_535:
            raise ValueError("Port must be between 1 and 65535.")
        if self.round_limit is not None and (self.role != "target" or self.round_limit <= 0):
            raise ValueError("Only the target accepts a positive round limit.")
        if not isfinite(self.round_gap) or self.round_gap < 0:
            raise ValueError("Round gap must be finite and nonnegative.")
        if not isfinite(self.chirp_timeout) or self.chirp_timeout <= self.chirp.duration + 0.02:
            raise ValueError("Chirp timeout must allow one complete chirp and its lookahead.")
        if not isfinite(self.network_timeout) or self.network_timeout <= 0:
            raise ValueError("Network timeout must be positive and finite.")
        if not 0 <= self.audio.input_channel < self.audio.input_channels:
            raise ValueError("Selected input channel must be one of the recorded channels.")
        if self.scheduling not in ("pipeline", "serial"):
            raise ValueError("Scheduling must be pipeline or serial.")
        if self.method not in AVAILABLE_METHODS:
            raise ValueError(f"Ranging method must be one of {', '.join(AVAILABLE_METHODS)}.")
        if self.tracking is not None:
            self.tracking.validate(self.audio.sample_rate, self.sound_speed, self.network_timeout)


class Experiment:
    """One experiment run. Run it on a worker; stop() is safe from the UI thread."""

    def __init__(self, config: ExperimentConfig):
        self.config = config
        self._stop = Event()

    def stop(self):
        self._stop.set()

    def run(self, on_event=None):
        """Deliver events serially from background workers. Runtime failures propagate."""
        emit_lock = Lock()

        def emit(event):
            if on_event is not None:
                with emit_lock:
                    on_event(event)

        try:
            if not self._stop.is_set():
                if self.config.role == "target":
                    self._run_target(emit)
                else:
                    self._run_anchor(emit)
        except InterruptedError:
            if not self._stop.is_set():
                raise
        finally:
            emit(ExperimentEvent("stopped"))

    def _make_stream(self):
        settings = self.config.audio
        return AudioStream(
            sample_rate=settings.sample_rate,
            input_device=settings.input_device,
            output_device=settings.output_device,
            input_channels=settings.input_channels,
            output_channels=settings.output_channels,
        )

    def _make_history(self, audio):
        return CaptureHistory(
            audio, self.config.audio.input_channel,
            history_seconds=max(5.0, 3 * self.config.chirp_timeout),
        )

    def _measure(self, acoustic, start_frame, round_id, emit, *, target):
        observation = acoustic.measure(start_frame, target=target)
        if observation.diagnostic:
            emit(ExperimentEvent("diagnostic", f"Round {round_id}: {observation.diagnostic}"))
        return observation

    def _profile(self):
        chirp = asdict(self.config.chirp)
        if self.config.tracking is not None:
            settings = asdict(self.config.tracking)
            settings["frequencies_hz"] = list(settings["frequencies_hz"])
            return {"chirp": chirp, "method": self.config.method, "phase-v1": settings}
        if self.config.method == DEFAULT_METHOD and self.config.scheduling == "serial":
            return chirp
        profile = {"chirp": chirp}
        if self.config.method != DEFAULT_METHOD:
            profile["method"] = f"{self.config.method}-v1"
        if self.config.scheduling == "pipeline":
            profile["scheduling"] = "pipeline-v1"
        return profile

    def _make_acoustic(self, audio, history):
        return AcousticRound(
            audio, history, self.config.chirp, self.config.chirp_timeout, self._stop,
            method=self.config.method,
        )

    def _pipeline(self, acoustic, emit):
        measure = partial(self._measure, acoustic, emit=emit)
        return PipelinedRun(self.config, acoustic, measure, self._stop, emit)

    def _run_target(self, emit):
        config = self.config
        emit(ExperimentEvent("connecting", f"{config.host}:{config.port}"))
        with self._make_stream() as audio, self._make_history(audio) as history:
            acoustic = self._make_acoustic(audio, history)
            acoustic.mark()
            session_type = TargetSession if config.tracking is None else PhaseTargetSession
            with session_type.connect(
                config.host, config.port, config.network_timeout,
                sound_speed=config.sound_speed, a_self_m=config.a_self_m, b_self_m=config.b_self_m,
                cancel_event=self._stop,
            ) as session:
                session.start(self._profile())
                emit(ExperimentEvent("ready"))
                if config.tracking is not None:
                    PhaseRun(config, audio, history, acoustic, self._stop, emit).target(session)
                    return
                if config.scheduling == "pipeline":
                    self._pipeline(acoustic, emit).target(session)
                    return
                while not self._stop.is_set():
                    round_id = session.begin_round(wait_for_anchor=True)
                    emit(ExperimentEvent("round_started", round_id=round_id))
                    try:
                        start_frame = acoustic.mark()
                        observation = self._measure(acoustic, start_frame, round_id, emit, target=True)
                    except InterruptedError:
                        if not self._stop.is_set():
                            raise
                        observation = AcousticObservation()
                    result = session.finish_round(
                        round_id, observation.timing, received_snr_db=observation.received_snr_db,
                        drain_on_cancel=True,
                    )
                    emit(ExperimentEvent("result", result=result))
                    if round_id == config.round_limit or self._stop.wait(config.round_gap):
                        break
                emit(ExperimentEvent("measurement_finished"))
                session.stop()

    def _run_anchor(self, emit):
        config = self.config
        with socket.create_server((config.host, config.port)) as listener:
            listener.settimeout(0.1)
            emit(ExperimentEvent("listening", f"{config.host}:{config.port}"))
            while not self._stop.is_set():
                try:
                    peer, _ = listener.accept()
                except TimeoutError:
                    continue
                with peer:
                    self._serve_anchor(peer, emit)
                return

    def _serve_anchor(self, peer, emit):
        config = self.config
        session_type = AnchorSession if config.tracking is None else PhaseAnchorSession
        with (self._make_stream() as audio, self._make_history(audio) as history,
              session_type(peer, config.network_timeout, cancel_event=self._stop) as session):
            acoustic = self._make_acoustic(audio, history)
            start_frame = acoustic.mark()
            session.accept_start(self._profile())
            emit(ExperimentEvent("ready"))
            if config.tracking is not None:
                PhaseRun(config, audio, history, acoustic, self._stop, emit).anchor(session)
                return
            if config.scheduling == "pipeline":
                self._pipeline(acoustic, emit).anchor(session)
                return

            def prepare():
                nonlocal start_frame
                start_frame = acoustic.mark()

            while (round_id := session.next_round(prepare=prepare)) is not None:
                emit(ExperimentEvent("round_started", round_id=round_id))
                observation = self._measure(acoustic, start_frame, round_id, emit, target=False)
                result = session.finish_round(
                    round_id, observation.timing, received_snr_db=observation.received_snr_db,
                )
                emit(ExperimentEvent("result", result=result))
            emit(ExperimentEvent("measurement_finished"))
