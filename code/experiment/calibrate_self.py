"""输出锚节点界面需要的 A、B 自录距离（米）。"""

import argparse
from math import ceil, isfinite
import signal

from sounddevice import PortAudioError

from ranging.calibration import calibrate_reference

from .cli import acoustic_options, add_acoustic_arguments
from .controller import DEFAULT_ROUND_GAP, Experiment, ExperimentConfig


def _print_parameters(a_m, b_m):
    print(f"A 自录距离 m = {a_m:.4f}")
    print(f"B 自录距离 m = {b_m:.4f}")
    print(f"命令行参数：--a-self-m {a_m:.4f} --b-self-m {b_m:.4f}")


def _ruler(args):
    distances_m = []
    for role, value in (("A", args.a_cm), ("B", args.b_cm)):
        if value is None:
            value = float(input(f"{role} 的扬声器到所用麦克风的直线距离（cm）："))
        if not isfinite(value) or value < 0:
            raise ValueError(f"{role} 的自录距离应为非负的有限数值。")
        distances_m.append(value / 100)
    _print_parameters(*distances_m)


def _reference(args):
    if not isfinite(args.reference_m) or args.reference_m <= 0:
        raise ValueError("参考距离必须是有限的正数。")
    if args.rounds < 5:
        raise ValueError("参考距离校准至少需要尝试 5 轮。")
    if not isfinite(args.max_mad_cm) or args.max_mad_cm <= 0:
        raise ValueError("允许的中位绝对偏差必须是有限的正数。")
    experiment = Experiment(ExperimentConfig(
        "anchor", args.host, **acoustic_options(args), round_limit=args.rounds,
        round_gap=args.round_gap, sound_speed=args.sound_speed,
    ))
    readings = []
    cancelled = False

    def stop(*_):
        nonlocal cancelled
        cancelled = True
        experiment.stop()

    def on_event(event):
        if event.kind == "listening":
            print(f"等待 A 连接 {event.message}。请保持两台设备静止。", flush=True)
        elif event.kind == "result":
            result = event.result
            if result.distance_m is None:
                print(f"第 {result.round_id} 轮无有效结果（{result.reason}）", flush=True)
            else:
                readings.append(result.distance_m)

    old_handler = signal.signal(signal.SIGINT, stop)
    try:
        experiment.run(on_event)
    finally:
        signal.signal(signal.SIGINT, old_handler)
    if cancelled:
        raise KeyboardInterrupt

    minimum = max(5, ceil(args.rounds * 2 / 3))
    if len(readings) < minimum:
        raise ValueError(f"仅取得 {len(readings)}/{args.rounds} 个有效读数，至少需要 {minimum} 个。")
    result = calibrate_reference(readings, args.reference_m)
    if result.raw_mad_m * 100 > args.max_mad_cm:
        raise ValueError(f"读数中位绝对偏差为 {result.raw_mad_m * 100:.1f} cm，超过允许值。请重新测量。")
    print(f"有效轮次 {len(readings)}/{args.rounds}，原始距离中位数 {result.raw_median_m:.4f} m")
    print(f"两端等效自录距离之和 {result.self_sum_m:.4f} m。以下按两端均分。")
    _print_parameters(result.self_sum_m / 2, result.self_sum_m / 2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    ruler = modes.add_parser("ruler", help="输入两台设备各自用尺测得的距离。")
    ruler.add_argument("--a-cm", type=float)
    ruler.add_argument("--b-cm", type=float)
    ruler.set_defaults(run=_ruler)

    reference = modes.add_parser("reference", help="在锚节点 B 用已知间距和声波读数校准。")
    reference.add_argument("--reference-m", type=float, required=True)
    reference.add_argument("--rounds", type=int, default=12)
    reference.add_argument("--max-mad-cm", type=float, default=3.0,
                           help="允许的最大中位绝对偏差（cm）。")
    reference.add_argument("--host", default="0.0.0.0")
    reference.add_argument("--round-gap", type=float, default=DEFAULT_ROUND_GAP)
    reference.add_argument("--sound-speed", type=float, default=343.0)
    add_acoustic_arguments(reference)
    reference.set_defaults(run=_reference)

    args = parser.parse_args()
    try:
        args.run(args)
    except KeyboardInterrupt:
        parser.exit(130, "\n校准已取消。\n")
    except (EOFError, OSError, RuntimeError, ValueError, PortAudioError) as exc:
        parser.exit(1, f"校准失败：{exc}\n")


if __name__ == "__main__":
    main()
