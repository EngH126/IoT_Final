"""Continuous microphone capture and queued speaker playback."""

from collections import deque
from contextlib import ExitStack, contextmanager
import ctypes
from dataclasses import dataclass
from queue import Empty, Full, Queue, SimpleQueue
import sys

import numpy as np
import sounddevice as sd

from .capture_clock import compare_capture_clock


@contextmanager
def _windows_audio_com():
    """Keep COM initialized on the thread that owns the Windows audio stream."""
    if sys.platform != "win32":
        yield
        return

    ole = ctypes.windll.ole32
    apartment = ctypes.c_int()
    qualifier = ctypes.c_int()
    not_initialized = 0x800401F0
    status = ole.CoGetApartmentType(ctypes.byref(apartment), ctypes.byref(qualifier))
    if (status & 0xFFFFFFFF) != not_initialized:
        # Preserve the apartment already in effect, including PortAudio's main thread.
        yield
        return

    apartment_threaded = 0x2
    changed_mode = 0x80010106
    result = ole.CoInitializeEx(None, apartment_threaded)
    if (result & 0xFFFFFFFF) == changed_mode:
        # The caller already initialized COM with another threading model.
        yield
        return
    if result < 0:
        raise RuntimeError(f"Could not initialize Windows audio COM (0x{result & 0xFFFFFFFF:08X}).")
    try:
        yield
    finally:
        ole.CoUninitialize()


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
        *,
        trace_clock=False,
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
        self._clock_trace = deque(maxlen=8192) if trace_clock else None
        self._stream = None
        self._resources = None

    def __enter__(self):
        if self._stream is not None:
            raise RuntimeError("Create a new AudioStream for each capture session.")
        with ExitStack() as resources:
            resources.enter_context(_windows_audio_com())
            self._stream = sd.Stream(
                samplerate=self.sample_rate,
                device=self.devices,
                channels=self.channels,
                dtype="float32",
                callback=self._callback,
            )
            try:
                self._stream.start()
            except BaseException:
                self._stream.close()
                raise
            resources.push(self._stream)
            self._resources = resources.pop_all()
        return self

    def __exit__(self, exc_type, exc, traceback):
        return self._resources.__exit__(exc_type, exc, traceback)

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

    def compare_clock(self, first, second):
        if self._clock_trace is None:
            return None
        return compare_capture_clock(self._clock_trace.copy(), first, second, self.sample_rate)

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
        if self._clock_trace is not None:
            self._clock_trace.append((self._next_frame, frames, time_info.inputBufferAdcTime))
        self._next_frame += frames
        try:
            self._capture.put_nowait(block)
        except Full:
            self.dropped_blocks += 1
