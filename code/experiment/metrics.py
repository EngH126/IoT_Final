"""Adapt live experiment events to the independent trial metrics API."""

from dataclasses import asdict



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
