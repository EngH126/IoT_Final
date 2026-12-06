"""Shared audio and session arguments for live command-line tools."""

from audio.audio_stream import AUDIO_MODES
from session.beepbeep_session import DEFAULT_PORT, DEFAULT_TIMEOUT

from .controller import AudioSettings, ChirpSettings, DEFAULT_CHIRP_TIMEOUT
from .methods import AVAILABLE_METHODS, DEFAULT_METHOD


def add_local_arguments(parser):
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--input-device", type=int)
    parser.add_argument("--output-device", type=int)
    parser.add_argument("--audio-mode", choices=AUDIO_MODES, default="duplex",
                        help="Use one duplex stream or separate microphone and speaker streams.")
    parser.add_argument("--input-channels", type=int, choices=(1, 2), default=1)
    parser.add_argument("--output-channels", type=int, choices=(1, 2), default=1)
    parser.add_argument("--input-channel", type=int, default=0, help="Zero-based captured channel.")
    parser.add_argument("--network-timeout", type=float, default=DEFAULT_TIMEOUT)


def add_acoustic_arguments(parser):
    add_local_arguments(parser)
    parser.add_argument("--method", choices=AVAILABLE_METHODS, default=DEFAULT_METHOD)
    parser.add_argument("--scheduling", choices=("pipeline", "serial"), default="pipeline",
                        help="Scheduling for absolute-only runs.")
    parser.add_argument("--sample-rate", type=int, default=48_000)
    parser.add_argument("--duration-ms", type=float, default=50.0)
    parser.add_argument("--start-hz", type=float, default=2_000)
    parser.add_argument("--end-hz", type=float, default=6_000)
    parser.add_argument("--amplitude", type=float, default=0.15)
    parser.add_argument("--chirp-timeout", type=float, default=DEFAULT_CHIRP_TIMEOUT,
                        help="Seconds to detect a signal.")


def local_options(args, *, sample_rate=48_000):
    return {
        "port": args.port,
        "audio": AudioSettings(
            sample_rate=sample_rate,
            input_device=args.input_device,
            output_device=args.output_device,
            input_channels=args.input_channels,
            output_channels=args.output_channels,
            input_channel=args.input_channel,
            mode=args.audio_mode,
        ),
        "network_timeout": args.network_timeout,
    }


def acoustic_options(args):
    return {
        **local_options(args, sample_rate=args.sample_rate),
        "chirp": ChirpSettings(args.duration_ms / 1_000, args.start_hz, args.end_hz, args.amplitude),
        "chirp_timeout": args.chirp_timeout,
        "scheduling": args.scheduling,
        "method": args.method,
    }
