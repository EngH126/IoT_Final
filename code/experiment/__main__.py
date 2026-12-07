"""Run a live A/B acoustic ranging experiment using the local audio devices."""

import argparse
from math import isfinite
from pathlib import Path
import signal
from threading import Event, Thread, Timer

from sounddevice import PortAudioError

from metrics.lab_archive import finish_trial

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


def _run_experiment(experiment, args):
    stop_reason = None
    done = Event()
    timer = None
    watcher = None
    status = False
    directory = getattr(args, "lab_trial", None)
    stop_file = directory / "stop.request" if directory is not None else None

    def stop(reason):
        nonlocal stop_reason
        if stop_reason is None:
            stop_reason = reason
        experiment.stop()

    def watch_stop_file():
        while not done.wait(0.1):
            if stop_file.is_file():
                stop("ui_stop")
                return

    def report(event):
        nonlocal timer
        if event.kind == "ready" and getattr(args, "duration_s", None) is not None:
            timer = Timer(args.duration_s, stop, args=("duration_limit",))
            timer.start()
        _print_event(event)
        if recording is not None:
            recording.submit(event)

    signal.signal(signal.SIGINT, lambda *_: stop("interrupt"))
    record_path = directory / "events.jsonl" if directory is not None else args.record
    recording = None
    owns_recording = False
    try:
        if stop_file is not None:
            watcher = Thread(target=watch_stop_file, name="lab-stop-request")
            watcher.start()
        if record_path is None:
            experiment.run(report)
        else:
            with RecordingWriter(record_path) as recording:
                owns_recording = True
                experiment.run(report)
        status = True
    finally:
        done.set()
        if timer is not None:
            timer.cancel()
            timer.join()
        if watcher is not None:
            watcher.join()
        if directory is not None and owns_recording:
            finish_trial(directory, successful=status, stop_reason=stop_reason)
            stop_file.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    roles = parser.add_subparsers(dest="role", required=True)
    anchor = roles.add_parser("anchor", help="B accepts A, sends the first signal, and computes range.")
    target = roles.add_parser("target", help="A connects, replies to B's signal, and receives results.")
    anchor.add_argument("--host", default="0.0.0.0", help="Local network address to listen on.")
    target.add_argument("--host", required=True, help="LAN address of the anchor B.")
    anchor.add_argument("--rounds", type=int, help="Stop after this many absolute or phase readings.")
    anchor.add_argument("--duration-s", type=float, help="Request a graceful stop this many seconds after ready.")
    anchor.add_argument("--lab-trial", type=Path, help="Archive this run in a prepared laboratory directory.")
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
    if args.role == "anchor":
        if args.duration_s is not None and (not isfinite(args.duration_s) or args.duration_s <= 0):
            parser.error("--duration-s must be positive and finite.")
        if args.lab_trial is not None and (args.record is not None or not (args.lab_trial / "metadata.json").is_file()):
            parser.error("--lab-trial requires a prepared metadata.json and its own recording path.")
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
        try:
            _run_experiment(experiment, args)
        finally:
            if debug is not None:
                debug.save()
                print(f"B audio debug saved: {len(debug.rounds)} rounds", flush=True)
    except (OSError, RuntimeError, ValueError, PortAudioError) as exc:
        parser.exit(1, f"Experiment failed: {exc}\n")


if __name__ == "__main__":
    main()
