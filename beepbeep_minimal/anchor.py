"""A command-line BeepBeep anchor for one PC and one Android target."""

import argparse
from dataclasses import asdict
import json
from math import ceil, isfinite
from pathlib import Path
import socket
from tempfile import mkdtemp
from time import sleep

import numpy as np
import sounddevice as sd
from scipy.io import wavfile

from .audio import PLAYBACK_LEAD_SECONDS, Recorder
from .phone import Phone, StopRequested
from .ranging import SAMPLE_RATE, detect, detect_anchor, distance_m, sweep_pcm


def describe(peak, score_label="相关"):
    if peak.frame is None:
        return f"未采用（{score_label} {peak.correlation:.3f}）"
    return f"{1000 * peak.frame / SAMPLE_RATE:.2f} ms（{score_label} {peak.correlation:.3f}）"


def save_diagnostic(directory, number, recording, anchor, status, **fields):
    name = f"round-{number:03d}.wav"
    wavfile.write(directory / name, SAMPLE_RATE, recording)
    record = {"round": number, "wav": name, "anchor": asdict(anchor), "capture_status": status, **fields}
    with (directory / "rounds.jsonl").open("a", encoding="utf-8") as output:
        output.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")


def measure(phone, recorder, anchor_pcm, target_pcm, args):
    waveform = anchor_pcm.astype(np.float32) / 32768
    playback_frame = round(PLAYBACK_LEAD_SECONDS * SAMPLE_RATE)
    previous_frame = None
    valid = 0
    total = 0
    for number in range(1, args.rounds + 1):
        if phone is not None:
            phone.begin(number)
        recording, status = recorder.record(waveform)
        anchor_detection = detect_anchor(recording, anchor_pcm, playback_frame, previous_frame)
        anchor = anchor_detection.peak
        if anchor.frame is not None and not status:
            previous_frame = anchor.frame
        diagnostic = f"B 峰 {describe(anchor, '包络')}"
        if status:
            diagnostic += f"，录放状态 {', '.join(status)}"
        if phone is None:
            if anchor_detection.reason is not None:
                diagnostic += f"，{anchor_detection.reason}"
            if args.debug_dir is not None:
                save_diagnostic(args.debug_dir, number, recording, anchor_detection, status)
            total += 1
            valid += anchor.frame is not None and not status
            print(f"第 {number} 轮 · {diagnostic}", flush=True)
            continue

        reply = None
        if anchor.frame is not None:
            reply = detect(recording, target_pcm, start=ceil(anchor.frame) + len(anchor_pcm))
            diagnostic += f"，A 峰 {describe(reply)}"
        target_frames, target_status = phone.timing(number)
        distance = None
        if status:
            reason = "anchor_capture_error"
        elif anchor_detection.reason is not None:
            reason = anchor_detection.reason
        elif reply.frame is None:
            reason = "anchor_missed_a"
        elif target_frames is None:
            reason = "target_no_detection"
            diagnostic += f"，手机 {target_status or '无计时'}"
        else:
            anchor_frames = reply.frame - anchor.frame
            distance = distance_m(anchor_frames, target_frames, args.distance_offset_m)
            reason = "invalid_distance" if distance is None else None
            diagnostic += (f"，电脑间隔 {1000 * anchor_frames / SAMPLE_RATE:.2f} ms"
                           f"，手机间隔 {1000 * target_frames / SAMPLE_RATE:.2f} ms")
        phone_reason = reason
        if reason in ("anchor_capture_error", "anchor_missed_b", "anchor_b_late", "anchor_missed_a"):
            phone_reason = "both_no_detection" if target_frames is None else "anchor_no_detection"
        phone.send("result", round=number, source="absolute", distance_m=distance, reason=phone_reason)
        if args.debug_dir is not None:
            save_diagnostic(args.debug_dir, number, recording, anchor_detection, status,
                            reply=asdict(reply) if reply is not None else None, target_frames=target_frames,
                            target_audio_status=target_status, distance_m=distance, reason=reason)
        result = f"{distance:.3f} m" if distance is not None else f"无有效距离（{reason}）"
        print(f"第 {number} 轮 · {result} · {diagnostic}", flush=True)
        total += 1
        valid += distance is not None
    return valid, total


def serve(args, anchor_pcm, target_pcm):
    with socket.socket() as listener:
        listener.bind(("0.0.0.0", args.port))
        listener.listen(1)
        listener.settimeout(0.5)
        print(f"等待手机连接 0.0.0.0:{args.port}", flush=True)
        while True:
            try:
                connection, address = listener.accept()
            except TimeoutError:
                continue
            break
        with connection, connection.makefile("rb") as reader:
            connection.settimeout(10)
            connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            phone = Phone(connection, reader)
            recorder = Recorder()
            with recorder.stream(args.input_device, args.output_device):
                phone.configure(anchor_pcm, target_pcm)
                print(f"手机 {address[0]} 已连接，开始串行 BeepBeep", flush=True)
                try:
                    valid, total = measure(phone, recorder, anchor_pcm, target_pcm, args)
                except StopRequested:
                    phone.finish()
                    print("手机已停止测距。", flush=True)
                    return
                phone.finish()
                print(f"完成 · 有效距离 {valid}/{total}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-device", type=int, default=9, help="电脑麦克风编号，默认 9")
    parser.add_argument("--output-device", type=int, default=8, help="电脑扬声器编号，默认 8")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--rounds", type=int, default=15)
    parser.add_argument("--distance-offset-m", type=float, default=0.0)
    parser.add_argument("--self-test", action="store_true", help="仅用电脑发声并检测 B 峰")
    parser.add_argument("--debug-dir", type=Path, help="在指定目录下保存每轮录音和候选峰")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535 or args.rounds < 1 or not isfinite(args.distance_offset_m):
        parser.error("请检查端口、轮数和距离补偿")
    try:
        if args.debug_dir is not None:
            args.debug_dir.mkdir(parents=True, exist_ok=True)
            args.debug_dir = Path(mkdtemp(prefix="trial-", dir=args.debug_dir))
            print(f"诊断文件目录 {args.debug_dir}", flush=True)
        anchor_pcm, target_pcm = sweep_pcm()
        if args.self_test:
            recorder = Recorder()
            with recorder.stream(args.input_device, args.output_device):
                sleep(0.3)
                valid, total = measure(None, recorder, anchor_pcm, target_pcm, args)
            print(f"完成 · 有效 B 峰 {valid}/{total}", flush=True)
        else:
            serve(args, anchor_pcm, target_pcm)
    except KeyboardInterrupt:
        print("测距已停止。", flush=True)
        return 130
    except (OSError, ValueError, KeyError, sd.PortAudioError) as exc:
        parser.exit(1, f"测距失败 · {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
