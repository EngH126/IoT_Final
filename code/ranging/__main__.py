"""Inspect the arrival of one or two BeepBeep chirps in a WAV recording."""

import argparse

from scipy.io.wavfile import read

from audio.waveforms import linear_chirp

from .beepbeep import measure_local_timing
from .detection import ChirpDetector, ChirpNotFoundError


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wav")
    parser.add_argument("--channel", type=int, default=0, help="Zero-based microphone channel.")
    parser.add_argument("--first-ms", nargs=2, type=float, metavar=("START", "STOP"), required=True)
    parser.add_argument("--second-ms", nargs=2, type=float, metavar=("START", "STOP"))
    args = parser.parse_args()

    try:
        sample_rate, samples = read(args.wav)
        channels = 1 if samples.ndim == 1 else samples.shape[1]
        if not 0 <= args.channel < channels:
            raise ValueError(f"Channel must be between 0 and {channels - 1}.")
        if samples.ndim == 2:
            samples = samples[:, args.channel]
        detector = ChirpDetector(linear_chirp(sample_rate=sample_rate))
        first_window = tuple(round(ms * sample_rate / 1_000) for ms in args.first_ms)
        if args.second_ms is None:
            arrivals = [detector.detect(samples, *first_window)]
        else:
            second_window = tuple(round(ms * sample_rate / 1_000) for ms in args.second_ms)
            timing = measure_local_timing(detector, samples, sample_rate, first_window, second_window)
            arrivals = [timing.first, timing.second]
            print(f"Local interval: {timing.delta_samples:.2f} samples, "
                  f"{1_000 * timing.interval_seconds:.3f} ms")
        for number, arrival in enumerate(arrivals, start=1):
            print(f"Chirp {number}: frame {arrival.sample_index:.2f}, "
                  f"{1_000 * arrival.sample_index / sample_rate:.3f} ms, "
                  f"correlation {arrival.correlation:.3f}")
    except (OSError, ValueError, OverflowError, ChirpNotFoundError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
