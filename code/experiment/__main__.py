"""Run a live A/B acoustic ranging experiment using the local audio devices."""

import argparse
import signal

from sounddevice import PortAudioError

from session.beepbeep_session import DEFAULT_PORT, DEFAULT_TIMEOUT

from .controller import DEFAULT_ROUND_GAP, AudioSettings, ChirpSettings, Experiment, ExperimentConfig
from .methods import AVAILABLE_METHODS, DEFAULT_METHOD
from .phase import PhaseSettings


def _print_event(event):
    if event.kind == "result":
        result = event.result
        label = "Phase" if event.source == "phase" else "Round"
        if result.distance_m is None:
            print(f"{label} {result.round_id}: invalid ({result.reason})", flush=True)
        else:
            print(f"{label} {result.round_id}: {result.distance_m:.3f} m", flush=True)
    elif event.kind == "tracking_state":
        detail = f" ({event.message})" if event.message else ""
        print(f"Tracking: {event.tracking_state}{detail}", flush=True)
    else:
        message = f" {event.message}" if event.message else ""
        print(f"{event.kind.capitalize()}.{message}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    roles = parser.add_subparsers(dest="role", required=True)
    anchor = roles.add_parser("anchor", help="B listens and replies to A's signal.")
    target = roles.add_parser("target", help="A connects, sends the first signal, and computes range.")
    anchor.add_argument("--host", default="0.0.0.0", help="Local network address to listen on.")
    target.add_argument("--host", required=True, help="LAN address of the anchor B.")
    target.add_argument("--rounds", type=int, help="Stop after this many absolute or phase readings.")
    target.add_argument("--round-gap", type=float, default=DEFAULT_ROUND_GAP,
                        help="Quiet interval before starting the next acoustic round, in seconds.")
    target.add_argument("--sound-speed", type=float, default=343.0, help="Speed of sound in m/s.")
    target.add_argument("--a-self-m", type=float, default=0.0, help="A's speaker-to-microphone distance.")
    target.add_argument("--b-self-m", type=float, default=0.0, help="B's speaker-to-microphone distance.")
    for role in (anchor, target):
        role.add_argument("--method", choices=AVAILABLE_METHODS, default=DEFAULT_METHOD)
        role.add_argument("--tracking", choices=("absolute", "phase"), default="absolute",
                          help="Enable pilot-based updates between serial absolute calibrations.")
        role.add_argument("--port", type=int, default=DEFAULT_PORT)
        role.add_argument("--scheduling", choices=("pipeline", "serial"), default="pipeline",
                          help="Scheduling for absolute-only runs.")
        role.add_argument("--input-device", type=int)
        role.add_argument("--output-device", type=int)
        role.add_argument("--sample-rate", type=int, default=48_000)
        role.add_argument("--input-channels", type=int, choices=(1, 2), default=1)
        role.add_argument("--output-channels", type=int, choices=(1, 2), default=1)
        role.add_argument("--input-channel", type=int, default=0, help="Zero-based captured channel.")
        role.add_argument("--duration-ms", type=float, default=50.0)
        role.add_argument("--start-hz", type=float, default=2_000)
        role.add_argument("--end-hz", type=float, default=6_000)
        role.add_argument("--amplitude", type=float, default=0.15)
        role.add_argument("--chirp-timeout", type=float, default=0.8, help="Seconds to detect each signal.")
        role.add_argument("--network-timeout", type=float, default=DEFAULT_TIMEOUT)
    args = parser.parse_args()
    audio = AudioSettings(
        sample_rate=args.sample_rate,
        input_device=args.input_device,
        output_device=args.output_device,
        input_channels=args.input_channels,
        output_channels=args.output_channels,
        input_channel=args.input_channel,
    )
    chirp = ChirpSettings(args.duration_ms / 1_000, args.start_hz, args.end_hz, args.amplitude)
    target_options = {}
    if args.role == "target":
        target_options = dict(
            round_limit=args.rounds,
            round_gap=args.round_gap,
            sound_speed=args.sound_speed,
            a_self_m=args.a_self_m,
            b_self_m=args.b_self_m,
        )
    try:
        experiment = Experiment(ExperimentConfig(
            args.role, args.host, args.port, audio, chirp,
            chirp_timeout=args.chirp_timeout, network_timeout=args.network_timeout,
            scheduling=args.scheduling, method=args.method, **target_options,
            tracking=PhaseSettings() if args.tracking == "phase" else None,
        ))
        signal.signal(signal.SIGINT, lambda *_: experiment.stop())
        experiment.run(_print_event)
    except (OSError, RuntimeError, ValueError, PortAudioError) as exc:
        parser.exit(1, f"Experiment failed: {exc}\n")


if __name__ == "__main__":
    main()
