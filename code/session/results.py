"""Encode target observations and authoritative anchor measurements."""

from dataclasses import dataclass
from math import isfinite

from ranging.beepbeep import distance_from_intervals
from ranging.phase import PhaseEstimate

from .protocol import ProtocolError


@dataclass(frozen=True)
class RoundResult:
    round_id: int
    distance_m: float | None
    reason: str | None = None
    snr_a_to_b_db: float | None = None
    snr_b_to_a_db: float | None = None


def compute_result(round_id, anchor_timing, target_message, calibration, anchor_snr_db,
                   *, distance_offset_m=0.0):
    target_interval = _read_interval(target_message)
    target_snr_db = _optional_number(target_message, "received_snr_db")
    distance = None
    if anchor_timing is None:
        reason = "both_no_detection" if target_interval is None else "anchor_no_detection"
    elif target_interval is None:
        reason = "target_no_detection"
    else:
        try:
            distance = distance_from_intervals(
                anchor_timing.interval_seconds, target_interval, *calibration,
                distance_offset_m=distance_offset_m,
            )
            reason = None
        except ValueError:
            reason = "invalid_distance"
    return RoundResult(round_id, distance, reason, anchor_snr_db, target_snr_db)


def timing_fields(round_id, timing, received_snr_db):
    return {
        "round": round_id,
        "delta_samples": timing.delta_samples if timing is not None else None,
        "sample_rate": timing.sample_rate if timing is not None else None,
        "received_snr_db": received_snr_db,
    }


def result_fields(result, *, source="absolute", phase=None):
    fields = {
        "round": result.round_id,
        "distance_m": result.distance_m,
        "reason": result.reason,
        "snr_a_to_b_db": result.snr_a_to_b_db,
        "snr_b_to_a_db": result.snr_b_to_a_db,
        "source": source,
    }
    if phase is not None:
        fields.update(phase_frame=phase.frame, pilot_snr_db=phase.pilot_snr_db)
    return fields


def read_result(round_id, message):
    if type(message.get("round")) is not int or message["round"] != round_id:
        raise ProtocolError(f"Expected result {round_id}, got {message.get('round')!r}.")
    distance = message.get("distance_m")
    reason = message.get("reason")
    ab = _optional_number(message, "snr_a_to_b_db")
    ba = _optional_number(message, "snr_b_to_a_db")
    source = message.get("source")
    if source not in ("absolute", "phase"):
        raise ProtocolError("Peer sent an invalid measurement source.")
    estimate = None
    if distance is not None:
        distance = _finite_number(distance)
        if distance is None or distance < 0 or reason is not None:
            raise ProtocolError("Peer sent an invalid distance result.")
        if source == "phase":
            frame = message.get("phase_frame")
            snr = _optional_number(message, "pilot_snr_db")
            if type(frame) is not int or frame < 0 or snr is None:
                raise ProtocolError("Peer omitted the phase sample frame or pilot SNR.")
            estimate = PhaseEstimate(distance, frame, snr)
    elif not isinstance(reason, str) or not reason:
        raise ProtocolError("Peer omitted the reason for an invalid reading.")
    return RoundResult(round_id, distance, reason, ab, ba), source, estimate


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
        raise ProtocolError(f"Peer sent an invalid {key} value.")
    return number


def _read_interval(message):
    if not {"delta_samples", "sample_rate"} <= message.keys():
        raise ProtocolError("Peer omitted the sample interval fields.")
    samples, rate = message["delta_samples"], message["sample_rate"]
    if samples is None and rate is None:
        return None
    samples, rate = _finite_number(samples), _finite_number(rate)
    if samples is None or rate is None or samples <= 0 or rate <= 0:
        raise ProtocolError("Peer sent an invalid sample interval.")
    interval = samples / rate
    if not isfinite(interval) or interval <= 0:
        raise ProtocolError("Peer sent an invalid time interval.")
    return interval
