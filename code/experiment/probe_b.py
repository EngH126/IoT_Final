"""Play and record the BeepBeep anchor sweep on one computer."""

import argparse
from math import isfinite
from pathlib import Path
from tempfile import mkdtemp
from threading import Event
from time import monotonic, sleep

import numpy as np
from scipy.io.wavfile import write
import sounddevice as sd

from audio.audio_stream import AUDIO_MODES, AudioStream
from audio.capture_history import CaptureDiscontinuity, CaptureHistory
from ranging.detection import ChirpDetector, ChirpNotFoundError

from .acoustic import AcousticRound
from .controller import ChirpSettings, DEFAULT_CHIRP_TIMEOUT


SAMPLE_RATE = 48_000
PREROLL_FRAMES = round(0.1 * SAMPLE_RATE)
MIN_CAPTURE_SECONDS = 2.5


def inspect_recording(samples, start, plan, strongest_detector):
    peak_level = float(np.max(np.abs(samples)))
    print(f"  录音峰值 {peak_level:.6f}（满幅为 1）")
    try:
        peak = plan.anchor_detector.detect(samples, start_frame=start)
    except ChirpNotFoundError:
        threshold = plan.anchor_detector.min_correlation
        print(f"  整段重检未找到通过门槛 {threshold:.2f} 的 B 峰")
    else:
        print(f"  整段重检 {describe_peak(peak, start)}")

    try:
        strongest = strongest_detector.detect(samples, start_frame=start)
    except ChirpNotFoundError:
        print("  未找到可报告的 B 候选峰")
    else:
        print(f"  最强相关峰 {describe_peak(strongest, start)}")


def describe_peak(peak, start):
    milliseconds = (peak.sample_index - start) * 1_000 / SAMPLE_RATE
    return f"匹配度 {peak.correlation:.3f}，相对搜索起点 {milliseconds:.1f} ms"


def run_probe(args, directory):
    stop = Event()
    capture_seconds = max(MIN_CAPTURE_SECONDS, args.chirp_timeout + 0.25)
    capture_frames = PREROLL_FRAMES + round(capture_seconds * SAMPLE_RATE)
    detected = 0
    with AudioStream(input_device=args.input_device, output_device=args.output_device, mode=args.audio_mode) as audio:
        with CaptureHistory(audio, history_seconds=capture_seconds + 1) as history:
            chirp = ChirpSettings(amplitude=args.amplitude)
            acoustic = AcousticRound(audio, history, chirp, args.chirp_timeout, stop)
            plan = acoustic.signals
            strongest = ChirpDetector(plan.anchor_signal, min_correlation=0.01, relative_peak=1.0)
            write(directory / "b-reference.wav", SAMPLE_RATE, plan.anchor_signal)
            history.mark(stop, min_frames=PREROLL_FRAMES)
            for number in range(1, args.rounds + 1):
                start = acoustic.mark()
                audio.play(plan.anchor_signal)
                try:
                    arrival, _ = acoustic.find_anchor(start)
                except (CaptureDiscontinuity, ChirpNotFoundError) as exc:
                    print(f"第 {number} 轮 · 在线漏检 · {exc}")
                else:
                    detected += 1
                    print(f"第 {number} 轮 · 在线检出 · {describe_peak(arrival, start)}")
                try:
                    samples = history.recording_from(
                        start - PREROLL_FRAMES, capture_frames, monotonic() + capture_seconds + 1,
                        stop, exact=True,
                    )
                except (CaptureDiscontinuity, TimeoutError) as exc:
                    print(f"  采集窗口不可用 · {exc}")
                else:
                    wav_path = directory / f"round-{number:02d}.wav"
                    write(wav_path, SAMPLE_RATE, samples)
                    inspect_recording(samples, PREROLL_FRAMES, plan, strongest)
                    print(f"  录音 {wav_path.name}")
                sleep(0.05)
            print(f"在线检出 {detected}/{args.rounds} 轮 · 采集队列丢块 {audio.dropped_blocks}")


def main():
    parser = argparse.ArgumentParser(description="播放 B 扫频并检查本机自录。无需手机连接。")
    parser.add_argument("--input-device", type=int)
    parser.add_argument("--output-device", type=int)
    parser.add_argument("--audio-mode", choices=AUDIO_MODES, default="duplex")
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--chirp-timeout", type=float, default=DEFAULT_CHIRP_TIMEOUT)
    parser.add_argument("--amplitude", type=float, default=ChirpSettings().amplitude)
    parser.add_argument("--output-dir", type=Path, default=Path("b-self-probe"))
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("--rounds 必须大于 0。")
    if not (isfinite(args.chirp_timeout) and args.chirp_timeout > ChirpSettings().duration + 0.02):
        parser.error("--chirp-timeout 必须为大于 0.07 秒的有限数值。")
    if not 0 < args.amplitude <= 1:
        parser.error("--amplitude 必须大于 0 且不超过 1。")
    try:
        for kind, index in (("input", args.input_device), ("output", args.output_device)):
            device = sd.query_devices(index, kind)
            api = sd.query_hostapis(device["hostapi"])["name"]
            print(f"{kind} [{device['index']}] {device['name']} ({api})")
        print(f"录放模式 {args.audio_mode}")
        args.output_dir.mkdir(parents=True, exist_ok=True)
        directory = Path(mkdtemp(prefix="run-", dir=args.output_dir.resolve()))
        print(f"录音目录 {directory}", flush=True)
        run_probe(args, directory)
    except (OSError, RuntimeError, ValueError, sd.PortAudioError) as exc:
        parser.exit(1, f"自录诊断失败 · {exc}\n")
    except KeyboardInterrupt:
        return


if __name__ == "__main__":
    main()
