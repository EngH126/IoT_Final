"""Run the audio, ranging, and session layers from one GUI-friendly interface."""

from dataclasses import asdict, dataclass, field, replace
from math import isfinite
import socket
from threading import Event, Lock
from typing import Literal

from audio.audio_stream import AudioStream
from audio.capture_history import CaptureHistory
from ranging.beepbeep import distance_from_intervals
from session.beepbeep_session import (
    DEFAULT_PORT, DEFAULT_TIMEOUT, AnchorSession, TargetSession,
)
from session.protocol import ProtocolError

from .absolute import AbsoluteExchange, AbsoluteRun
from .acoustic import AcousticRound
from .android_target import android_waveforms
from .events import ExperimentEvent
from .methods import AVAILABLE_METHODS, DEFAULT_METHOD
from .phase import PhaseRun, PhaseSettings


DEFAULT_ROUND_GAP = 0.05
DEFAULT_CHIRP_TIMEOUT = 0.8


@dataclass(frozen=True)
class AudioSettings:
    sample_rate: int = 48_000
    input_device: int | None = None
    output_device: int | None = None
    input_channels: int = 1
    output_channels: int = 1
    input_channel: int = 0
    mode: Literal["duplex", "split"] = "duplex"


@dataclass(frozen=True)
class ChirpSettings:
    duration: float = 0.05
    start_hz: float = 2_000
    end_hz: float = 6_000
    amplitude: float = 0.15

    def __post_init__(self):
        if not isfinite(self.duration) or self.duration <= 0:
            raise ValueError("Chirp duration must be positive and finite.")
        if not 0 < self.amplitude <= 1:
            raise ValueError("Chirp amplitude must be within (0, 1].")


ANDROID_CHIRP = ChirpSettings(duration=0.05, start_hz=2_000, end_hz=6_000, amplitude=0.15)
ANDROID_SAMPLE_RATE = 48_000
ANDROID_CHIRP_TIMEOUT = 2.5


@dataclass(frozen=True)
class ExperimentConfig:
    role: Literal["target", "anchor"]
    host: str
    port: int = DEFAULT_PORT
    audio: AudioSettings = field(default_factory=AudioSettings)
    chirp: ChirpSettings = field(default_factory=ChirpSettings)
    round_limit: int | None = None
    round_gap: float = DEFAULT_ROUND_GAP
    chirp_timeout: float = DEFAULT_CHIRP_TIMEOUT
    network_timeout: float = DEFAULT_TIMEOUT
    sound_speed: float = 343.0
    a_self_m: float = 0.0
    b_self_m: float = 0.0
    scheduling: Literal["pipeline", "serial"] = "pipeline"
    method: str = DEFAULT_METHOD
    tracking: PhaseSettings | None = None
    target_device: Literal["computer", "android"] = "computer"
    distance_offset_m: float = 0.0

    def __post_init__(self):
        if self.role not in ("target", "anchor") or not self.host:
            raise ValueError("Choose a target or anchor role and an IPv4 hostname or address.")
        if not 1 <= self.port <= 65_535:
            raise ValueError("Port must be between 1 and 65535.")
        if self.round_limit is not None and (
            self.role != "anchor" or type(self.round_limit) is not int or self.round_limit <= 0
        ):
            raise ValueError("Only the anchor accepts a positive round limit.")
        if not isfinite(self.round_gap) or self.round_gap < 0:
            raise ValueError("Round gap must be finite and nonnegative.")
        if not isfinite(self.chirp_timeout) or self.chirp_timeout <= self.chirp.duration + 0.02:
            raise ValueError("Chirp timeout must allow one complete chirp and its lookahead.")
        if not isfinite(self.network_timeout) or self.network_timeout <= 0:
            raise ValueError("Network timeout must be positive and finite.")
        if type(self.audio.sample_rate) is not int or self.audio.sample_rate <= 0:
            raise ValueError("Sample rate must be a positive integer.")
        if not 0 < self.chirp.start_hz < self.chirp.end_hz < self.audio.sample_rate / 2:
            raise ValueError("Sweep frequencies must be increasing and below Nyquist.")
        if not 0 <= self.audio.input_channel < self.audio.input_channels:
            raise ValueError("Selected input channel must be one of the recorded channels.")
        if self.scheduling not in ("pipeline", "serial"):
            raise ValueError("Scheduling must be pipeline or serial.")
        if self.method not in AVAILABLE_METHODS:
            raise ValueError(f"Ranging method must be one of {', '.join(AVAILABLE_METHODS)}.")
        if self.target_device not in ("computer", "android"):
            raise ValueError("Target device must be computer or android.")
        if self.target_device == "android" and self.role != "anchor":
            raise ValueError("安卓手机作为目标端，请在电脑锚节点选择该设备类型。")
        if not isfinite(self.distance_offset_m):
            raise ValueError("距离补偿必须是有限数值。")
        if self.distance_offset_m and self.role != "anchor":
            raise ValueError("距离补偿由锚节点设置。")
        if self.role == "anchor":
            distance_from_intervals(1, 1, self.sound_speed, self.a_self_m, self.b_self_m)
        if self.tracking is not None:
            self.tracking.validate(self.audio.sample_rate, self.sound_speed, self.network_timeout)


class Experiment:
    """One experiment run. Run it on a worker; stop() is safe from the UI thread."""

    def __init__(self, config: ExperimentConfig, *, b_debug=None):
        self.config = config
        self._b_debug = b_debug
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

    def _make_stream(self, settings, *, trace_clock=False):
        return AudioStream(
            sample_rate=settings.sample_rate,
            input_device=settings.input_device,
            output_device=settings.output_device,
            input_channels=settings.input_channels,
            output_channels=settings.output_channels,
            mode=settings.mode,
            trace_clock=trace_clock,
            b_debug=self._b_debug,
        )

    def _make_history(self, audio, config):
        return CaptureHistory(
            audio, config.audio.input_channel,
            history_seconds=max(5.0, 3 * config.chirp_timeout),
        )

    def _make_exchange(self, config, acoustic, emit):
        return AbsoluteExchange(config, acoustic, self._stop, emit)

    def _make_runner(self, config, history, exchange, emit):
        if config.tracking is not None:
            return PhaseRun(config, history, exchange, self._stop, emit)
        return AbsoluteRun(config, exchange, self._stop, emit)

    def _profile(self):
        config = self.config
        tracking = None
        if config.tracking is not None:
            tracking = asdict(config.tracking)
            tracking["frequencies_hz"] = list(config.tracking.frequencies_hz)
        return {
            "chirp": asdict(config.chirp), "method": config.method, "tracking": tracking,
            "scheduling": config.scheduling if tracking is None else "serial",
        }

    def _target_config(self, settings):
        try:
            tracking = settings["tracking"]
            if tracking is not None:
                tracking = PhaseSettings(**{
                    **tracking, "frequencies_hz": tuple(tracking["frequencies_hz"]),
                })
            sound_speed = settings["sound_speed"]
            if not isfinite(sound_speed) or sound_speed <= 0:
                raise ValueError("Sound speed must be positive and finite.")
            return replace(
                self.config,
                audio=replace(self.config.audio, sample_rate=settings["sample_rate"]),
                chirp=ChirpSettings(**settings["chirp"]), method=settings["method"],
                scheduling=settings["scheduling"], tracking=tracking,
                chirp_timeout=settings["chirp_timeout"], sound_speed=sound_speed,
            )
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ProtocolError("The anchor sent invalid ranging settings.") from exc

    def _run_target(self, emit):
        config = self.config
        emit(ExperimentEvent("connecting", f"{config.host}:{config.port}"))
        with TargetSession.connect(
            config.host, config.port, config.network_timeout, cancel_event=self._stop,
        ) as session:
            self._run_connected(session, emit)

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
                with peer, AnchorSession(peer, config.network_timeout, cancel_event=self._stop) as session:
                    self._run_connected(session, emit)
                return

    def _run_connected(self, session, emit):
        config = self.config
        if config.role == "target":
            config = self._target_config(session.request_settings())
        with self._make_stream(config.audio) as audio, self._make_history(audio, config) as history:
            acoustic = AcousticRound(
                audio, history, config.chirp, config.chirp_timeout, self._stop, method=config.method,
                b_debug=self._b_debug,
            )
            acoustic.mark()
            if config.role == "anchor":
                profile = self._profile()
                session.accept_start(
                    profile, {
                        **profile, "sample_rate": config.audio.sample_rate,
                        "chirp_timeout": config.chirp_timeout, "sound_speed": config.sound_speed,
                    }, android=config.target_device == "android",
                    waveforms=lambda: android_waveforms(config, acoustic.signals),
                )
            else:
                session.confirm_settings()
            emit(ExperimentEvent("ready", config=config))
            exchange = self._make_exchange(config, acoustic, emit)
            runner = self._make_runner(config, history, exchange, emit)
            pipelined = config.tracking is None and config.scheduling == "pipeline"
            with session.open_channel(pipelined=pipelined) as channel:
                if config.role == "anchor":
                    runner.anchor(channel)
                else:
                    runner.target(channel)
