"""Recent, sample-indexed microphone data from a continuous audio stream."""

from collections import deque
from threading import Condition, Event, Thread
from time import monotonic

import numpy as np


class CaptureDiscontinuity(RuntimeError):
    """A requested recording includes missing or unreliable audio."""


class CaptureHistory:
    def __init__(self, audio, channel=0, history_seconds=5.0):
        self._audio = audio
        self._channel = channel
        self._capacity = round(history_seconds * audio.sample_rate)
        self._blocks = deque()
        self._end_frame = 0
        self._condition = Condition()
        self._stop = Event()
        self._thread = Thread(target=self._collect, name="audio-capture", daemon=True)
        self._error = None

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *_):
        self._stop.set()
        self._thread.join()

    def mark(self, cancel_event, min_frames=1):
        """Return the next frame index after the most recent captured block."""
        deadline = monotonic() + 2.0
        with self._condition:
            self._wait(min_frames, deadline, cancel_event)
            return self._end_frame

    def recording_from(self, start_frame, min_frames, deadline, cancel_event, *, exact=False):
        """Return available samples, or exactly min_frames if exact is set."""
        with self._condition:
            self._wait(start_frame + min_frames, deadline, cancel_event)
            stop_frame = start_frame + min_frames if exact else self._end_frame
            cursor = start_frame
            chunks = []
            for block in self._blocks:
                end = block.start_frame + len(block.samples)
                if end <= cursor:
                    continue
                if block.start_frame > cursor:
                    raise CaptureDiscontinuity("Microphone frames are missing from this round.")
                if block.status:
                    raise CaptureDiscontinuity(block.status)
                end = min(end, stop_frame)
                chunks.append(block.samples[cursor - block.start_frame : end - block.start_frame,
                                            self._channel])
                cursor = end
                if cursor == stop_frame:
                    break
        return np.concatenate(chunks)

    def _wait(self, end_frame, deadline, cancel_event):
        while True:
            if cancel_event.is_set():
                raise InterruptedError("Experiment cancelled.")
            if self._error is not None:
                raise RuntimeError("The audio capture stream stopped delivering samples.") from self._error
            if self._end_frame >= end_frame:
                return
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError("Timed out waiting for microphone samples.")
            self._condition.wait(min(remaining, 0.05))

    def _collect(self):
        last_capture = monotonic()
        try:
            while not self._stop.is_set():
                try:
                    block = self._audio.read(timeout=0.1)
                except TimeoutError:
                    if monotonic() - last_capture >= 2.0:
                        raise
                    continue
                last_capture = monotonic()
                with self._condition:
                    self._blocks.append(block)
                    self._end_frame = block.start_frame + len(block.samples)
                    cutoff = self._end_frame - self._capacity
                    while self._blocks[0].start_frame + len(self._blocks[0].samples) <= cutoff:
                        self._blocks.popleft()
                    self._condition.notify_all()
        except Exception as exc:
            with self._condition:
                self._error = exc
                self._condition.notify_all()
