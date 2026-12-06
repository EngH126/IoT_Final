"""Record each complete exchange on one microphone sample timeline."""

from threading import Event

import numpy as np
import sounddevice as sd

from .ranging import SAMPLE_RATE


CAPTURE_SECONDS = 2.0
PLAYBACK_LEAD_SECONDS = 0.12


class Capture:
    def __init__(self, waveform):
        self.output = np.zeros(round(PLAYBACK_LEAD_SECONDS * SAMPLE_RATE) + len(waveform), dtype="float32")
        self.output[-len(waveform):] = waveform
        self.samples = np.empty(round(CAPTURE_SECONDS * SAMPLE_RATE), dtype="float32")
        self.position = 0
        self.status = set()
        self.done = Event()


class Recorder:
    def __init__(self):
        self.capture = None

    def stream(self, input_device, output_device):
        return sd.Stream(
            samplerate=SAMPLE_RATE, channels=1, dtype="float32", latency="high",
            device=(input_device, output_device), callback=self.callback,
        )

    def record(self, waveform):
        capture = Capture(waveform)
        self.capture = capture
        if not capture.done.wait(CAPTURE_SECONDS + 2.0):
            raise TimeoutError("等待电脑的录放回调超时")
        return capture.samples, sorted(capture.status)

    def callback(self, indata, outdata, frames, time_info, status):
        outdata.fill(0)
        capture = self.capture
        if capture is None:
            return
        start = capture.position
        stop = min(start + frames, len(capture.samples))
        capture.samples[start:stop] = indata[:stop - start, 0]
        output_stop = min(stop, len(capture.output))
        if output_stop > start:
            outdata[:output_stop - start, 0] = capture.output[start:output_stop]
        if status:
            capture.status.add(str(status))
        capture.position = stop
        if stop == len(capture.samples):
            self.capture = None
            capture.done.set()
