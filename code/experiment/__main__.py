"""Run a live A/B acoustic ranging experiment using the local audio devices."""

import argparse
from pathlib import Path
import signal

from sounddevice import PortAudioError

from .cli import acoustic_options, add_acoustic_arguments, add_local_arguments, local_options
from .controller import DEFAULT_ROUND_GAP, Experiment, ExperimentConfig
from .phase import PhaseSettings
from .recording import RecordingWriter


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
    elif event.kind == "phase_diagnostic":
        print(f"Pilot diagnostic: {event.message}, {len(event.phase_diagnostic['blocks'])} blocks", flush=True)
    else:
        message = f" {event.message}" if event.message else ""
        print(f"{event.kind.capitalize()}.{message}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    roles = parser.add_subparsers(dest="role", required=True)
    anchor = roles.add_parser("anchor", help="B accepts A, sends the first signal, and computes range.")
    target = roles.add_parser("target", help="A connects, replies to B's signal, and receives results.")
    anchor.add_argument("--host", default="0.0.0.0", help="Local network address to listen on.")
    target.add_argument("--host", required=True, help="LAN address of the anchor B.")
    anchor.add_argument("--rounds", type=int, help="Stop after this many absolute or phase readings.")
    anchor.add_argument("--round-gap", type=float, default=DEFAULT_ROUND_GAP,
                        help="Quiet interval before starting the next acoustic round, in seconds.")
    anchor.add_argument("--sound-speed", type=float, default=343.0, help="Speed of sound in m/s.")
    anchor.add_argument("--a-self-m", type=float, default=0.0, help="A's speaker-to-microphone distance.")
    anchor.add_argument("--b-self-m", type=float, default=0.0, help="B's speaker-to-microphone distance.")
    anchor.add_argument("--distance-offset-m", type=float, default=0.0, help="Signed range offset in meters.")
    anchor.add_argument("--target-device", choices=("computer", "android"), default="computer")
    anchor.add_argument("--debug-b-dir", type=Path, help="Save B sweep diagnostics after a serial BeepBeep run.")
    add_local_arguments(target)
    add_acoustic_arguments(anchor)
    for role in (anchor, target):
        role.add_argument("--record", type=Path, help="Write results to a new JSON Lines recording.")
    anchor.add_argument("--tracking", choices=("absolute", "phase"), default="absolute",
                        help="Enable pilot-based updates between serial absolute calibrations.")
    args = parser.parse_args()
    debug_directory = getattr(args, "debug_b_dir", None)
    if debug_directory is not None and (args.method, args.scheduling, args.tracking) != ("BeepBeep", "serial", "absolute"):
        parser.error("--debug-b-dir requires serial, absolute BeepBeep ranging.")
    try:
        if args.role == "anchor":
            config = ExperimentConfig(
                "anchor", args.host, **acoustic_options(args),
                round_limit=args.rounds, round_gap=args.round_gap, sound_speed=args.sound_speed,
                a_self_m=args.a_self_m, b_self_m=args.b_self_m, distance_offset_m=args.distance_offset_m,
                target_device=args.target_device,
                tracking=PhaseSettings() if args.tracking == "phase" else None,
            )
        else:
            config = ExperimentConfig("target", args.host, **local_options(args))
        debug = None
        if debug_directory is not None:
            from .b_debug import BDebug

            debug = BDebug(debug_directory, config)
            print(f"B audio debug directory: {debug.directory.resolve()}", flush=True)
        experiment = Experiment(config, b_debug=debug)
        signal.signal(signal.SIGINT, lambda *_: experiment.stop())
        try:
            if args.record is None:
                experiment.run(_print_event)
            else:
                with RecordingWriter(args.record) as recording:
                    def report(event):
                        _print_event(event)
                        recording.submit(event)

                    experiment.run(report)
        finally:
            if debug is not None:
                debug.save()
                print(f"B audio debug saved: {len(debug.rounds)} rounds", flush=True)
    except (OSError, RuntimeError, ValueError, PortAudioError) as exc:
        parser.exit(1, f"Experiment failed: {exc}\n")


if __name__ == "__main__":
    main()
