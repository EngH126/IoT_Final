"""Standalone TCP and speaker tests for the Android client."""

import argparse
import socketserver
from re import fullmatch
from threading import Lock
from time import sleep


class ProbeHandler(socketserver.StreamRequestHandler):
    def handle(self):
        self.request.settimeout(3)
        try:
            request = self.rfile.readline(64)
            match = fullmatch(rb"(PING|PLAY) ([0-9a-f-]{36})\n", request)
            if match is None:
                return
            command, token = match.groups()
            if command == b"PING":
                self.wfile.write(b"PONG " + token + b"\n")
                print(f"已回复 {self.client_address[0]}:{self.client_address[1]}", flush=True)
            else:
                self._play(token)
        except OSError:
            return

    def _play(self, token):
        if self.server.playback is None:
            self.wfile.write(b"OFF " + token + b"\n")
            return
        with self.server.speaker:
            self.wfile.write(b"PLAYING " + token + b"\n")
            sleep(0.15)
            try:
                self.server.playback()
            except RuntimeError as exc:
                print(f"电脑播放失败：{exc}", flush=True)
                return
            print("已播放电脑扫频（B）", flush=True)


class ProbeServer(socketserver.ThreadingTCPServer):
    daemon_threads = True

    def __init__(self, address, handler, playback=None):
        self.playback = playback
        self.speaker = Lock()
        super().__init__(address, handler)


def make_playback(device, *, speaker_test=False):
    import sys
    from pathlib import Path

    import numpy as np
    import sounddevice as sd

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
    from audio.phone_audio import PaddedSpeaker
    from audio.waveforms import linear_chirp

    sample_rate = 48_000
    try:
        speaker = PaddedSpeaker(sample_rate, device)
    except sd.PortAudioError as exc:
        raise RuntimeError(str(exc)) from exc
    print(speaker.description, flush=True)
    if speaker_test:
        frames = round(sample_rate * 0.7)
        time = np.arange(frames) / sample_rate
        signal = 0.15 * np.sin(2 * np.pi * 900 * time) * np.hanning(frames)
    else:
        signal = linear_chirp(sample_rate=sample_rate)[::-1]
    def play():
        speaker.play(signal)

    return play


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=18765)
    audio_modes = parser.add_mutually_exclusive_group()
    audio_modes.add_argument("--audio", action="store_true", help="Enable playing the computer's test sweep.")
    audio_modes.add_argument("--speaker-test", action="store_true", help="Play a longer tone and exit.")
    parser.add_argument("--output-device", type=int, help="Windows speaker ID for the audio test.")
    args = parser.parse_args()
    if not 1 <= args.port <= 65_535:
        parser.error("端口必须在 1–65535 之间。")
    if args.output_device is not None and not (args.audio or args.speaker_test):
        parser.error("--output-device 只用于 --audio 或 --speaker-test。")
    try:
        if args.speaker_test:
            make_playback(args.output_device, speaker_test=True)()
            print("测试音播放结束。", flush=True)
            return
        playback = make_playback(args.output_device) if args.audio else None
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"音频测试失败：{exc}\n")
    try:
        with ProbeServer((args.host, args.port), ProbeHandler, playback) as server:
            print(f"测试服务正在监听 {args.host}:{args.port}", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return
    except OSError as exc:
        parser.exit(1, f"测试服务启动失败：{exc}\n")


if __name__ == "__main__":
    main()
