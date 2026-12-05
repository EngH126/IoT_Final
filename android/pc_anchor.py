"""Run the fixed computer anchor for serial BeepBeep with an Android target."""

import argparse
from math import ceil, isfinite
from pathlib import Path
import signal
import sys

import sounddevice as sd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))

from experiment import AudioSettings, Experiment, ExperimentConfig
from experiment.absolute import AbsoluteExchange
from experiment.controller import ANDROID_CHIRP, ANDROID_CHIRP_TIMEOUT, ANDROID_SAMPLE_RATE
from ranging.calibration import calibrate_reference
from session.beepbeep_session import DEFAULT_PORT


class PhoneAnchorExperiment(Experiment):
    def __init__(self, config, observe_timing=None, *, trace_clock=False):
        super().__init__(config)
        self._observe_timing = observe_timing
        self._trace_clock = trace_clock
        self._audio_stream = None

    def _make_stream(self, settings):
        self._audio_stream = super()._make_stream(settings, trace_clock=self._trace_clock)
        return self._audio_stream

    def _make_exchange(self, config, acoustic, emit):
        stream = self._audio_stream
        for position, (label, kind) in enumerate((("输入", "input"), ("输出", "output"))):
            device = stream.devices[position]
            index = sd.default.device[position] if device is None else device
            info = sd.query_devices(index, kind)
            api = sd.query_hostapis(info["hostapi"])["name"]
            print(f"{label}设备 {index}：{info['name']} [{api}]", flush=True)
        if self._observe_timing is None:
            return super()._make_exchange(config, acoustic, emit)
        return PhoneExchange(config, acoustic, self._stop, emit, self._report_timing)

    def _report_timing(self, round_id, observation, message):
        timing = observation.timing
        clock = None
        if self._trace_clock and timing is not None:
            clock = self._audio_stream.compare_clock(timing.first.sample_index, timing.second.sample_index)
        self._observe_timing(round_id, observation, message, clock)


class PhoneExchange(AbsoluteExchange):
    def __init__(self, config, acoustic, stop, emit, observe):
        super().__init__(config, acoustic, stop, emit)
        self._observe = observe

    def _combine(self, round_id, observation, message):
        # Validate both endpoints' data before giving it to the diagnostics.
        result = super()._combine(round_id, observation, message)
        self._observe(round_id, observation, message)
        return result


class TimingReport:
    def __init__(self, config, *, collect=False):
        self._config = config
        self._collect = collect
        self.raw_meters = []

    def __call__(self, round_id, observation, mobile, clock=None):
        anchor_timing = observation.timing
        samples, rate = mobile["delta_samples"], mobile["sample_rate"]
        mobile_ms = "漏检" if samples is None else f"{1000 * samples / rate:.3f} ms"
        status = {
            "computer_missed": "手机未识别电脑扫频，未回发",
            "self_missed": "手机已请求播放应答，未录到自身信号",
            "detected_both": "手机检出电脑和自身信号",
            "cancelled": "手机已取消",
        }.get(str(mobile.get("audio_status")), "")
        mobile_summary = mobile_ms + (f"（{status}）" if status else "")
        if anchor_timing is None:
            first = observation.first_arrival
            anchor_summary = (f"电脑检出自身扫频（{first.correlation:.2f}），未检出手机应答"
                              if first is not None else "电脑未检出自身扫频")
            print(f"第 {round_id} 轮诊断 · A {mobile_summary} · B {anchor_summary}", flush=True)
            return
        anchor_s = anchor_timing.interval_seconds
        head = (f"第 {round_id} 轮诊断 · A {mobile_summary} · B {1000 * anchor_s:.3f} ms"
                f" · B 录到电脑/手机匹配度 {anchor_timing.first.correlation:.2f}/"
                f"{anchor_timing.second.correlation:.2f}")
        if samples is None:
            print(head, flush=True)
            return
        signed = self._config.sound_speed * (anchor_s - samples / rate) / 2
        corrected = (signed + (self._config.a_self_m + self._config.b_self_m) / 2
                     + self._config.distance_offset_m)
        if self._collect:
            self.raw_meters.append(signed)
        time_diff = (anchor_s - samples / rate) * 1_000
        print(f"{head} · B−A {time_diff:+.3f} ms · 原始 {signed:+.3f} m"
              f" · 补偿后 {corrected:+.3f} m", flush=True)
        if clock is not None:
            sizes = "/".join(map(str, clock.block_sizes))
            timing_info = ("当前驱动未提供可用的 ADC 时间戳" if clock.interval_offset_ms is None
                           else f"ADC 比样本间隔多 {clock.interval_offset_ms:+.3f} ms"
                                f" · 最大相邻缓冲偏差 {clock.largest_gap_ms:+.3f} ms")
            print(f"第 {round_id} 轮录音时钟 · B 自录/收到手机的帧 "
                  f"{anchor_timing.first.sample_index:.1f}/{anchor_timing.second.sample_index:.1f}"
                  f" · 缓冲 {sizes} 帧 · {timing_info}", flush=True)

    def suggest_calibration(self, reference_m, expected_rounds):
        required = max(5, ceil(expected_rounds * 2 / 3))
        if len(self.raw_meters) < required:
            raise ValueError(f"仅取得 {len(self.raw_meters)} 轮双端采样间隔，校准至少需要 {required} 轮。")
        fit = calibrate_reference(self.raw_meters, reference_m)
        if fit.raw_mad_m > 0.03:
            raise ValueError(f"原始读数波动过大（中位绝对偏差 {fit.raw_mad_m * 100:.1f} cm），暂不输出补偿。")
        half = fit.self_sum_m / 2
        print(f"参考 {reference_m:.3f} m，原始中位数 {fit.raw_median_m:+.3f} m，"
              f"中位绝对偏差 {fit.raw_mad_m * 100:.1f} cm。", flush=True)
        print(f"等效补偿参数：--a-self-m {half:.4f} --b-self-m {half:.4f}", flush=True)


def show_event(event):
    if event.kind == "listening":
        print(f"等待手机连接 {event.message}", flush=True)
    elif event.kind == "ready":
        print("已连接，开始测距。", flush=True)
    elif event.kind == "diagnostic":
        print(event.message, flush=True)
    elif event.kind == "result":
        result = event.result
        distance = result.distance_m
        text = f"{distance:.3f} m" if distance is not None else f"无有效结果（{result.reason}）"
        print(f"第 {result.round_id} 轮 · {text}", flush=True)
    elif event.kind == "measurement_finished":
        print("测距已结束。", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--rounds", type=int, help="Stop after this many rounds.")
    parser.add_argument("--input-device", type=int)
    parser.add_argument("--output-device", type=int)
    parser.add_argument("--input-channels", choices=(1, 2), type=int, default=1)
    parser.add_argument("--input-channel", type=int, default=0)
    parser.add_argument("--a-self-m", type=float, default=0.0)
    parser.add_argument("--b-self-m", type=float, default=0.0)
    parser.add_argument("--distance-offset-m", type=float, default=0.0,
                        help="Signed offset added to the final distance, in meters.")
    parser.add_argument("--debug-audio", action="store_true", help="Print the raw intervals and signed distance.")
    parser.add_argument("--reference-m", type=float, help="Suggest a correction for a known static range.")
    args = parser.parse_args()
    try:
        rounds = args.rounds
        if args.reference_m is not None:
            if not isfinite(args.reference_m) or args.reference_m <= 0:
                raise ValueError("参考距离必须是有限的正数。")
            if args.a_self_m != 0 or args.b_self_m != 0 or args.distance_offset_m != 0:
                raise ValueError("参考校准时请将原有补偿留为 0。")
            rounds = 15 if rounds is None else rounds
            if rounds < 5:
                raise ValueError("参考校准至少需要尝试 5 轮。")
        config = ExperimentConfig(
            "anchor", args.host, port=args.port, round_limit=rounds, scheduling="serial",
            chirp=ANDROID_CHIRP, chirp_timeout=ANDROID_CHIRP_TIMEOUT, target_device="android",
            a_self_m=args.a_self_m, b_self_m=args.b_self_m, distance_offset_m=args.distance_offset_m,
            audio=AudioSettings(
                sample_rate=ANDROID_SAMPLE_RATE, input_device=args.input_device,
                output_device=args.output_device,
                input_channels=args.input_channels, input_channel=args.input_channel,
            ),
        )
        reference = args.reference_m is not None
        report = TimingReport(config, collect=reference) if args.debug_audio or reference else None
        experiment = PhoneAnchorExperiment(config, report, trace_clock=args.debug_audio)
        signal.signal(signal.SIGINT, lambda *_: experiment.stop())
        experiment.run(show_event)
        if args.reference_m is not None:
            report.suggest_calibration(args.reference_m, rounds)
    except (OSError, RuntimeError, ValueError, sd.PortAudioError) as exc:
        parser.exit(1, f"测距失败：{exc}\n")


if __name__ == "__main__":
    main()
