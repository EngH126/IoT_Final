"""Small TCP adapter for the existing Android ranging APK (protocol v2)."""

import base64
import json
from math import isfinite

from .ranging import DETECTION_SECONDS, SAMPLE_RATE, SWEEP_END_HZ, SWEEP_START_HZ


LINE_LIMIT = 4096
PCM_CHUNK_FRAMES = 1024


class StopRequested(Exception):
    pass


class Phone:
    def __init__(self, connection, reader):
        self.connection = connection
        self.reader = reader

    def send(self, kind, **fields):
        data = json.dumps({"type": kind, **fields}, separators=(",", ":"), allow_nan=False)
        self.connection.sendall(data.encode("utf-8") + b"\n")

    def receive(self, kind, number=None):
        while True:
            line = self.reader.readline(LINE_LIMIT + 1)
            if not line:
                raise ConnectionError("手机已断开连接")
            if len(line) > LINE_LIMIT or not line.endswith(b"\n"):
                raise ValueError("手机消息超过长度限制或不完整")
            message = json.loads(line)
            if not isinstance(message, dict):
                raise ValueError("手机消息格式错误")
            actual = message.get("type")
            if kind == "stopped" and actual in ("stop_requested", "armed", "timing"):
                # The phone may already have received a begin sent just before its stop request.
                continue
            if actual == "stop_requested":
                raise StopRequested
            break
        if message.get("type") != kind or (number is not None and message.get("round") != number):
            raise ValueError(f"期望收到 {kind}，实际收到 {message.get('type')!r}")
        return message

    def configure(self, anchor, target):
        start = self.receive("start")
        if start.get("version") != 2 or start.get("target_device") != "android":
            self.send("rejected", reason="请使用支持测距协议 v2 的 Android APK。")
            raise ValueError("手机端测距协议不兼容")
        signals = {"anchor": anchor, "target": target}
        settings = {
            "method": "BeepBeep", "scheduling": "serial", "tracking": None,
            "sample_rate": SAMPLE_RATE, "chirp_timeout": DETECTION_SECONDS,
            "chirp": {"start_hz": SWEEP_START_HZ, "end_hz": SWEEP_END_HZ},
        }
        self.send("ready", version=2, settings=settings,
                  audio_frames={name: len(pcm) for name, pcm in signals.items()})
        for name, pcm in signals.items():
            for offset in range(0, len(pcm), PCM_CHUNK_FRAMES):
                data = pcm[offset:offset + PCM_CHUNK_FRAMES].tobytes()
                self.send("audio_data", name=name, offset=offset, pcm=base64.b64encode(data).decode("ascii"))
        self.receive("configured")

    def begin(self, number):
        self.send("begin", round=number, pilot=False)
        self.receive("armed", number)

    def timing(self, number):
        timing = self.receive("timing", number)
        frames = timing["delta_samples"]
        rate = timing["sample_rate"]
        if frames is None and rate is None:
            return None, timing.get("audio_status")
        if type(frames) not in (int, float) or not isfinite(frames) or frames <= 0 or rate != SAMPLE_RATE:
            raise ValueError("手机返回的采样间隔无效")
        return frames, timing.get("audio_status")

    def finish(self):
        self.send("stop")
        self.receive("stopped")
