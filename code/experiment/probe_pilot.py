"""Record and diagnose the Android reply chirp and the dual-tone phase pilot."""

import argparse
from dataclasses import asdict, replace
import json
from pathlib import Path
import signal
from tempfile import mkdtemp
from time import monotonic

import numpy as np
from scipy.io.wavfile import write
from sounddevice import PortAudioError

from audio.capture_history import CaptureDiscontinuity
from audio.phase_pilot import PilotLayout
from ranging.phase import PhaseLockLost, PhaseTracker

from .absolute import wait_round_gap
from .cli import add_local_arguments, local_options
from .controller import ChirpSettings, Experiment, ExperimentConfig
from .phase import LOCK_BLOCKS, PhaseSettings


PRE_ROLL = 0.1
TAIL_MARGIN = 0.25


def analyze_pilot(samples, recording_start, nominal_frame, config, layout):
    """Apply the production tracker to adjacent blocks and restart after each failure."""
    settings = config.tracking
    rate = config.audio.sample_rate
    frames = layout.block_frames

    def tracker():
        # Use an arbitrary positive origin since this probe only evaluates relative phase.
        return PhaseTracker(rate, frames, settings.frequencies_hz, 10.0, config.sound_speed,
                            settings.max_speed_m_s, settings.min_snr_db)

    active = tracker()
    blocks = []
    nominal = None
    first_stable = None
    run = 0
    longest_run = 0
    offset = 0 if nominal_frame is None else (nominal_frame - recording_start) % frames
    for index in range(offset, len(samples) - frames + 1, frames):
        frame = recording_start + index
        block = samples[index:index + frames]
        row = {"offset_ms": 1000 * index / rate, "frame": frame, "reason": None}
        try:
            phasors, snr_db = active.measure_pilot(block)
            row["peak_amplitudes"] = np.abs(phasors).tolist()
            row["snr_db"] = snr_db.tolist()
        except PhaseLockLost as exc:
            row["reason"] = str(exc)
        if frame == nominal_frame:
            # A fresh tracker reproduces the first-block test in the classroom runner.
            nominal = row.copy()
            try:
                tracker().update(frame, block)
            except PhaseLockLost as exc:
                nominal["reason"] = str(exc)
        if row["reason"] is None:
            try:
                active.update(frame, block)
            except PhaseLockLost as exc:
                row["reason"] = str(exc)
        if row["reason"] is not None:
            active = tracker()
            run = 0
        else:
            run += 1
            longest_run = max(longest_run, run)
            if run == LOCK_BLOCKS and first_stable is None:
                first_stable = blocks[-(LOCK_BLOCKS - 1)]["offset_ms"]
        blocks.append(row)
    return {"nominal_test": nominal, "first_stable_ms": first_stable,
            "longest_lock_ms": 1000 * longest_run * frames / rate, "blocks": blocks}


class PilotProbeRun:
    def __init__(self, config, history, exchange, stop, directory):
        self.config = config
        self.history = history
        self.exchange = exchange
        self.stop = stop
        self.directory = directory
        self.rate = config.audio.sample_rate
        phase = config.tracking
        self.layout = PilotLayout.for_rate(self.rate, phase.block_seconds, phase.window_seconds)

    def anchor(self, channel):
        for number in range(1, self.config.round_limit + 1):
            if self.stop.is_set() or channel.peer_stop.is_set():
                break
            start = self.history.mark(self.stop, min_frames=round(PRE_ROLL * self.rate))
            observation = self.exchange.initiate(channel, number, pilot=True)
            if observation is None:
                break
            try:
                result = self.exchange.calculate(channel, number, observation)
                self.exchange.publish(channel, result)
                self.record(number, start, observation, result)
            finally:
                channel.send("pilot_stop", round=number)
                channel.control("pilot_stopped", round_id=number)
            if number < self.config.round_limit:
                wait_round_gap(channel, self.stop, self.config.round_gap)
        channel.finish()

    def record(self, number, start, observation, result):
        rate = self.rate
        recording_start = start - round(PRE_ROLL * rate)
        reply_end = observation.reply_end_frame
        nominal = None if reply_end is None else reply_end + self.layout.first_block_offset
        expected_end = nominal
        if expected_end is None:
            expected_end = start + round(2 * self.config.chirp_timeout * rate)
        stop_frame = expected_end + round((self.config.tracking.window_seconds + TAIL_MARGIN) * rate)
        report = {"sample_rate_hz": rate, "recording_start_frame": recording_start,
                  "reply_end_frame": reply_end, "nominal_frame": nominal,
                  "received_chirp_snr_db": observation.received_snr_db,
                  "ranging_result": asdict(result), "chirp_diagnostic": observation.diagnostic}
        wav_path = self.directory / f"round-{number:02d}.wav"
        try:
            samples = self.history.recording_from(
                recording_start, stop_frame - recording_start,
                monotonic() + (stop_frame - recording_start) / rate + 0.5, self.stop, exact=True,
            )
        except (CaptureDiscontinuity, TimeoutError) as exc:
            report["capture_error"] = str(exc)
            print(f"第 {number} 轮录音失败 · {exc}", flush=True)
        else:
            write(wav_path, rate, samples.astype(np.float32))
            analysis = analyze_pilot(samples, recording_start, nominal, self.config, self.layout)
            report.update(analysis)
            self.print_result(number, wav_path, analysis)
        report_path = wav_path.with_suffix(".json")
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False),
                               encoding="utf-8")

    def print_result(self, number, path, analysis):
        nominal = analysis["nominal_test"]
        print(f"第 {number} 轮 · {path.name}", flush=True)
        if nominal is None:
            print("  未检测到应答扫频结束位置，改为扫描整段录音。", flush=True)
        else:
            outcome = nominal["reason"] or "通过"
            print(f"  原窗口 {nominal['offset_ms']:.1f} ms · {outcome}", flush=True)
            if "snr_db" in nominal:
                tones = zip(self.config.tracking.frequencies_hz, nominal["peak_amplitudes"], nominal["snr_db"])
                for hz, amplitude, snr in tones:
                    print(f"    {hz:.0f} Hz · 峰值 {amplitude:.5f} · SNR {snr:.1f} dB", flush=True)
        first_stable = analysis["first_stable_ms"]
        if first_stable is None:
            print(f"  连续 {LOCK_BLOCKS} 块锁相未通过。", flush=True)
        else:
            offset = "" if nominal is None else f"（相对原窗口 {first_stable - nominal['offset_ms']:+.1f} ms）"
            print(f"  首次连续锁相 {first_stable:.1f} ms{offset}，"
                  f"最长 {analysis['longest_lock_ms']:.0f} ms。", flush=True)


class PilotProbe(Experiment):
    def __init__(self, config, directory):
        super().__init__(config)
        self.directory = directory

    def _make_runner(self, config, history, exchange, emit):
        return PilotProbeRun(config, history, exchange, self._stop, self.directory)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_local_arguments(parser)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--amplitude", type=float, default=ChirpSettings().amplitude)
    parser.add_argument("--high-tone-gain", type=float, default=1.0,
                        help="Relative amplitude of the 5 kHz pilot tone.")
    parser.add_argument("--round-gap", type=float, default=0.15,
                        help="Seconds to wait between probe rounds after the stop acknowledgement.")
    parser.add_argument("--output-dir", type=Path,
                        default=Path(__file__).resolve().parents[1] / "recordings" / "pilot-probe")
    args = parser.parse_args()
    try:
        config = ExperimentConfig(
            "anchor", args.host, **local_options(args), chirp=replace(ChirpSettings(), amplitude=args.amplitude),
            round_limit=args.rounds, round_gap=args.round_gap, scheduling="serial",
            tracking=PhaseSettings(high_tone_gain=args.high_tone_gain), target_device="android",
        )
        root = args.output_dir.resolve()
        root.mkdir(parents=True, exist_ok=True)
        directory = Path(mkdtemp(prefix="pilot-", dir=root))
        (directory / "session.json").write_text(json.dumps(asdict(config), indent=2), encoding="utf-8")
        print(f"保存目录 · {directory}", flush=True)
        probe = PilotProbe(config, directory)
        signal.signal(signal.SIGINT, lambda *_: probe.stop())
        probe.run(lambda event: print(f"{event.kind} · {event.message}", flush=True))
    except (OSError, RuntimeError, ValueError, PortAudioError) as exc:
        parser.exit(1, f"Pilot probe failed: {exc}\n")


if __name__ == "__main__":
    main()
