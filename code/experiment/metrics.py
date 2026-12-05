"""Adapt live experiment events to the independent trial metrics API."""

from dataclasses import asdict

from metrics import RoundMeasurement, TrialCondition, TrialRecorder

from .controller import ExperimentConfig, ExperimentEvent


class ExperimentMetrics:
    """Feed the experiment's serialized events and read snapshots from any thread."""

    def __init__(self, config: ExperimentConfig, condition: TrialCondition, *, method=None):
        self.trial = TrialRecorder(condition, experiment_settings(config, method=method))
        self._ready = False
        self._pending_rounds = set()

    def on_event(self, event: ExperimentEvent) -> RoundMeasurement | None:
        if event.kind == "ready":
            self.trial.start(event.timestamp)
            self._ready = True
        elif event.kind == "round_started":
            self._pending_rounds.add(event.round_id)
        elif event.kind == "result":
            result = event.result
            row = self.trial.record(
                result.round_id, result.distance_m, timestamp=event.timestamp, reason=result.reason,
                snr_a_to_b_db=result.snr_a_to_b_db, snr_b_to_a_db=result.snr_b_to_a_db,
                source=event.source, pilot_snr_db=event.phase.pilot_snr_db if event.phase else None,
            )
            self._pending_rounds.discard(result.round_id)
            return row
        elif event.kind in ("measurement_finished", "stopped") and self._ready:
            for round_id in sorted(self._pending_rounds):
                self.trial.record(
                    round_id, None, timestamp=event.timestamp, reason="interrupted",
                )
            self._pending_rounds.clear()
            self.trial.finish(event.timestamp)
        return None


def experiment_settings(config, *, method=None):
    label = config.method if method is None else method
    if config.tracking is not None:
        label = f"{label} + Phase"
    settings = {
        "method": label,
        "role": config.role,
        "target_device": config.target_device,
        "scheduling": config.scheduling,
        "host": config.host,
        "port": config.port,
        "chirp_duration_ms": config.chirp.duration * 1_000,
        "chirp_start_hz": config.chirp.start_hz,
        "chirp_end_hz": config.chirp.end_hz,
        "chirp_amplitude": config.chirp.amplitude,
        "chirp_timeout_s": config.chirp_timeout,
        **{f"audio_{name}": value for name, value in asdict(config.audio).items()},
    }
    if config.role == "anchor":
        settings.update(
            round_limit=config.round_limit, round_gap_s=config.round_gap,
            sound_speed_m_s=config.sound_speed, a_self_m=config.a_self_m, b_self_m=config.b_self_m,
            distance_offset_m=config.distance_offset_m,
        )
    if config.tracking is not None:
        tracking = asdict(config.tracking)
        frequencies = tracking.pop("frequencies_hz")
        settings.update(scheduling="serial", phase_pilot_hz="/".join(map(str, frequencies)),
                        **{f"phase_{key}": value for key, value in tracking.items()})
    return settings
