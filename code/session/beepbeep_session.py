"""Exchange one active BeepBeep round per TCP session."""

from dataclasses import dataclass
from math import isfinite
import socket

from ranging.beepbeep import LocalTiming, distance_from_intervals

from .pipeline import PipelineChannel
from .protocol import JsonConnection, ProtocolError


DEFAULT_PORT = 8765
DEFAULT_TIMEOUT = 10.0
PROTOCOL_VERSION = 1


@dataclass(frozen=True)
class RoundResult:
    round_id: int
    distance_m: float | None
    reason: str | None = None
    snr_a_to_b_db: float | None = None
    snr_b_to_a_db: float | None = None


class _Session:
    # Run these synchronous operations from one network worker per endpoint.
    def __init__(self, sock, timeout, cancel_event=None):
        if not isfinite(timeout) or timeout <= 0:
            raise ValueError("Timeout must be positive and finite.")
        self._connection = JsonConnection(sock, timeout, cancel_event)
        self._timeout = timeout
        self._state = "new"
        self._next_round_id = 1
        self._active_round = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self._connection.close()
        self._state = "closed"

    def open_pipeline(self):
        self._require_state("ready")
        self._state = "pipeline"
        return PipelineChannel(self._connection, self._timeout)

    def _require_state(self, state):
        if self._state != state:
            raise RuntimeError(f"Expected session state {state}, found {self._state}.")

    def _begin(self, round_id):
        self._active_round = round_id
        self._next_round_id += 1
        self._state = "round"
        return round_id

    def _require_round(self, round_id):
        self._require_state("round")
        if type(round_id) is not int or round_id != self._active_round:
            raise ValueError(f"Active round is {self._active_round}.")

    def _end_round(self, result):
        self._active_round = None
        self._state = "ready"
        return result

    def _send(self, message_type, **fields):
        try:
            self._connection.send({"type": message_type, **fields})
        except OSError:
            self.close()
            raise

    def _receive(self, *expected_types, round_id=None, ignore_cancel=False):
        try:
            message = self._connection.receive(ignore_cancel=ignore_cancel)
            if message["type"] not in expected_types:
                raise ProtocolError(f"Expected {' or '.join(expected_types)}, got {message['type']}.")
            if round_id is not None:
                actual_round = message.get("round")
                if type(actual_round) is not int or actual_round != round_id:
                    raise ProtocolError(f"Expected round {round_id}, got {actual_round!r}.")
            return message
        except OSError:
            self.close()
            raise

    def _bad_message(self, reason):
        self.close()
        raise ProtocolError(reason)


class TargetSession(_Session):
    """A initiates rounds and computes the distance after both timings arrive."""

    def __init__(
        self, sock, timeout=DEFAULT_TIMEOUT, *, sound_speed=343.0, a_self_m=0.0, b_self_m=0.0,
        cancel_event=None,
    ):
        distance_from_intervals(1.0, 1.0, sound_speed, a_self_m, b_self_m)
        super().__init__(sock, timeout, cancel_event)
        self._calibration = (sound_speed, a_self_m, b_self_m)

    @classmethod
    def connect(cls, host, port=DEFAULT_PORT, timeout=DEFAULT_TIMEOUT, **calibration):
        sock = socket.create_connection((host, port), timeout=timeout)
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            return cls(sock, timeout, **calibration)
        except Exception:
            sock.close()
            raise

    def start(self, acoustic_profile=None):
        self._require_state("new")
        self._send("start", version=PROTOCOL_VERSION, acoustic_profile=acoustic_profile)
        message = self._receive("ready", "rejected")
        if message["type"] == "rejected":
            self._bad_message(str(message.get("reason", "Peer rejected the session.")))
        if type(message.get("version")) is not int or message["version"] != PROTOCOL_VERSION:
            self._bad_message("Incompatible session protocol version.")
        self._state = "ready"

    def begin_round(self, *, wait_for_anchor=False):
        self._require_state("ready")
        round_id = self._next_round_id
        self._send("begin", round=round_id, arm=wait_for_anchor)
        if wait_for_anchor:
            self._receive("armed", round_id=round_id)
        return self._begin(round_id)

    def finish_round(
        self, round_id, timing: LocalTiming | None, *, received_snr_db=None, drain_on_cancel=False,
    ) -> RoundResult:
        """Submit A's local timing and wait for B. Use None on a missed detection."""
        self._require_round(round_id)
        message = self._receive("timing", round_id=round_id, ignore_cancel=drain_on_cancel)
        try:
            result = compute_result(round_id, timing, message, self._calibration, received_snr_db)
        except ValueError as exc:
            self._bad_message(str(exc))
        self._send("result", **result_fields(result))
        return self._end_round(result)

    def stop(self):
        self._require_state("ready")
        self._send("stop")
        self._receive("stopped", ignore_cancel=True)
        self.close()


class AnchorSession(_Session):
    """B reports its local timing and receives A's calculated result."""

    def __init__(self, sock, timeout=DEFAULT_TIMEOUT, *, cancel_event=None):
        super().__init__(sock, timeout, cancel_event)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    def accept_start(self, acoustic_profile=None):
        """Call once the anchor is prepared to participate."""
        self._require_state("new")
        message = self._receive("start")
        if type(message.get("version")) is not int or message["version"] != PROTOCOL_VERSION:
            self._bad_message("Incompatible session protocol version.")
        if message.get("acoustic_profile") != acoustic_profile:
            reason = ("Both devices must use the same acoustic profile, scheduling mode, "
                      "ranging method, and tracking mode.")
            self._send("rejected", reason=reason)
            self._bad_message(reason)
        self._send("ready", version=PROTOCOL_VERSION)
        self._state = "ready"

    def next_round(self, prepare=None):
        """Wait for A's next round. Return None after a clean stop."""
        self._require_state("ready")
        message = self._receive("begin", "stop")
        if message["type"] == "stop":
            self._send("stopped")
            self.close()
            return None
        round_id = message.get("round")
        if type(round_id) is not int or round_id != self._next_round_id:
            self._bad_message(f"Expected new round {self._next_round_id}, got {round_id!r}.")
        if prepare is not None:
            prepare()
        if message.get("arm") is True:
            self._send("armed", round=round_id)
        return self._begin(round_id)

    def finish_round(self, round_id, timing: LocalTiming | None, *, received_snr_db=None) -> RoundResult:
        """Send B's timing or a miss, then wait for A's result."""
        self._require_round(round_id)
        self._send("timing", **timing_fields(round_id, timing, received_snr_db))
        message = self._receive("result", round_id=round_id)
        try:
            result = read_result(round_id, message)
        except ValueError as exc:
            self._bad_message(str(exc))
        return self._end_round(result)


def compute_result(round_id, timing, message, calibration, received_snr_db):
    remote_interval = _read_interval(message)
    snr_a_to_b_db = _optional_number(message, "received_snr_db")
    distance = None
    if timing is None:
        reason = "both_no_detection" if remote_interval is None else "target_no_detection"
    elif remote_interval is None:
        reason = "anchor_no_detection"
    else:
        try:
            distance = distance_from_intervals(timing.interval_seconds, remote_interval, *calibration)
            reason = None
        except ValueError:
            reason = "invalid_distance"
    return RoundResult(round_id, distance, reason, snr_a_to_b_db, received_snr_db)


def timing_fields(round_id, timing, received_snr_db):
    return {
        "round": round_id,
        "delta_samples": timing.delta_samples if timing is not None else None,
        "sample_rate": timing.sample_rate if timing is not None else None,
        "received_snr_db": received_snr_db,
    }


def result_fields(result):
    return {
        "round": result.round_id,
        "distance_m": result.distance_m,
        "reason": result.reason,
        "snr_a_to_b_db": result.snr_a_to_b_db,
        "snr_b_to_a_db": result.snr_b_to_a_db,
    }


def read_result(round_id, message):
    distance = message.get("distance_m")
    reason = message.get("reason")
    ab = _optional_number(message, "snr_a_to_b_db")
    ba = _optional_number(message, "snr_b_to_a_db")
    if distance is None and isinstance(reason, str) and reason:
        return RoundResult(round_id, None, reason, ab, ba)
    meters = _finite_number(distance)
    if meters is None or meters < 0 or reason is not None:
        raise ValueError("Peer sent an invalid distance result.")
    return RoundResult(round_id, meters, snr_a_to_b_db=ab, snr_b_to_a_db=ba)


def _finite_number(value):
    if type(value) not in (int, float):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if isfinite(number) else None


def _optional_number(message, key):
    value = message.get(key)
    if value is None:
        return None
    number = _finite_number(value)
    if number is None:
        raise ValueError(f"Peer sent an invalid {key} value.")
    return number


def _read_interval(message):
    if not {"delta_samples", "sample_rate"} <= message.keys():
        raise ValueError("Peer omitted the sample interval fields.")
    samples, rate = message["delta_samples"], message["sample_rate"]
    if samples is None and rate is None:
        return None
    samples, rate = _finite_number(samples), _finite_number(rate)
    if samples is None or rate is None or samples <= 0 or rate <= 0:
        raise ValueError("Peer sent an invalid sample interval.")
    interval = samples / rate
    if not isfinite(interval) or interval <= 0:
        raise ValueError("Peer sent an invalid time interval.")
    return interval
