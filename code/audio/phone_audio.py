"""Padded playback for the standalone phone audio probe."""

import numpy as np
import sounddevice as sd


class PaddedSpeaker:
    def __init__(self, sample_rate, device):
        self.sample_rate = sample_rate
        self.device = sd.default.device[1] if device is None else device
        output = sd.query_devices(self.device, "output")
        host_api = sd.query_hostapis(output["hostapi"])["name"]
        sd.check_output_settings(device=self.device, samplerate=sample_rate, channels=1, dtype="float32")
        self.description = f"输出设备 {self.device}：{output['name']} [{host_api}]"

    def play(self, waveform):
        # The laptop needs space around the short sweep to start and drain the stream.
        samples = np.pad(np.asarray(waveform, dtype=np.float32),
                         (round(self.sample_rate * 0.15), round(self.sample_rate * 0.25)))
        try:
            sd.play(samples, samplerate=self.sample_rate, device=self.device, blocking=False)
            status = sd.wait(ignore_errors=False)
        except sd.PortAudioError as exc:
            raise RuntimeError(str(exc)) from exc
        if status:
            raise RuntimeError(f"播放流出现缓冲异常（{status}）。")
