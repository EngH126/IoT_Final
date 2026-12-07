"""Build the anchor's finite pilot tail and describe capture block positions."""

from dataclasses import dataclass
from math import floor, pi

import numpy as np


@dataclass(frozen=True)
class PilotLayout:
    lead_frames: int
    block_frames: int
    block_count: int
    fade_frames: int

    @classmethod
    def for_rate(cls, sample_rate, block_seconds, window_seconds):
        block = round(sample_rate * block_seconds)
        return cls(round(sample_rate * 0.02), block, floor(window_seconds * sample_rate / block),
                   round(sample_rate * 0.01))

    @property
    def first_block_offset(self):
        return self.lead_frames + self.fade_frames

    def waveform(self, sample_rate, frequencies_hz, amplitude, *, high_tone_gain=1.0):
        # The extra block keeps the last measurement clear of the fade-out.
        n = (self.block_count + 1) * self.block_frames + 2 * self.fade_frames
        angles = 2 * pi * np.arange(n)[:, None] * np.asarray(frequencies_hz) / sample_rate
        level = min(amplitude / 2, 1 / (1 + high_tone_gain))
        tones = level * (np.sin(angles[:, 0]) + high_tone_gain * np.sin(angles[:, 1]))
        ramp = np.linspace(0, 1, self.fade_frames)
        tones[:self.fade_frames] *= ramp
        tones[-self.fade_frames:] *= ramp[::-1]
        return np.r_[np.zeros(self.lead_frames), tones].astype(np.float32)
