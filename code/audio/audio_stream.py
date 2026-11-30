"""Continuous microphone capture and queued speaker playback."""

from dataclasses import dataclass
from queue import Empty, Full, Queue, SimpleQueue

import numpy as np
import sounddevice as sd


@dataclass(frozen=True)
class CaptureBlock:
    start_frame: int
    samples: np.ndarray
    status: str


class AudioStream:
    """One continuous duplex stream with a local input frame index."""

    def __init__(
        self,
        sample_rate=48_000,
        input_device=None,
        output_device=None,
        input_channels=1,
        output_channels=1,
    ):
        self.sample_rate = sample_rate
        self.devices = (input_device, output_device)
        self.channels = (input_channels, output_channels)
        self.dropped_blocks = 0
        self._capture = Queue(maxsize=64)
        self._playback = SimpleQueue()
        self._current = None
        self._offset = 0
        self._next_frame = 0
        self._stream = None

    def __enter__(self):
        if self._stream is not None:
            raise RuntimeError("Create a new AudioStream for each capture session.")
        self._stream = sd.Stream(
            samplerate=self.sample_rate,
            device=self.devices,
            channels=self.channels,
            dtype="float32",
            callback=self._callback,
        )
        try:
            self._stream.start()
        except Exception:
            self._stream.close()
            raise
        return self

    def __exit__(self, exc_type, exc, traceback):
        return self._stream.__exit__(exc_type, exc, traceback)

    def play(self, samples, *, cancel_event=None):
        """Queue a mono waveform, skipping any remaining samples when cancelled."""
        waveform = np.array(samples, dtype=np.float32, copy=True)
        if waveform.ndim != 1 or not waveform.size:
            raise ValueError("Expected a nonempty one-dimensional waveform.")
        if not np.all(np.isfinite(waveform) & (np.abs(waveform) <= 1)):
            raise ValueError("Waveform samples must be finite and within [-1, 1].")
        self._playback.put((waveform, cancel_event))

    def read(self, timeout=2.0):
        """Return the next capture block with its first frame's local index."""
        try:
            return self._capture.get(timeout=timeout)
        except Empty as exc:
            raise TimeoutError("No microphone samples arrived before the timeout.") from exc

    def _callback(self, indata, outdata, frames, time_info, status):
        outdata.fill(0)
        output_offset = 0
        while output_offset < frames:
            if self._current is None:
                try:
                    self._current = self._playback.get_nowait()
                except Empty:
                    break
                self._offset = 0
            waveform, cancel = self._current
            if cancel is not None and cancel.is_set():
                self._current = None
                continue
            count = min(frames - output_offset, len(waveform) - self._offset)
            outdata[output_offset : output_offset + count] = waveform[
                self._offset : self._offset + count, None
            ]
            output_offset += count
            self._offset += count
            if self._offset == len(waveform):
                self._current = None

        # PortAudio reuses indata after the callback, so the reader needs a copy.
        block = CaptureBlock(self._next_frame, indata.copy(), str(status) if status else "")
        self._next_frame += frames
        try:
            self._capture.put_nowait(block)
        except Full:
            self.dropped_blocks += 1
