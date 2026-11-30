"""Regression tests for the FAR arrival detector."""

import unittest

import numpy as np

from audio.waveforms import repeated_noise_burst
from ranging.detection import ChirpNotFoundError
from ranging.far import FarDetector


class FarDetectorTest(unittest.TestCase):
    def setUp(self):
        self.sample_rate = 48_000
        self.signal = self._signal(seed=0)
        self.detector = FarDetector(self.signal, self.sample_rate)
        self.noise = np.random.default_rng(23).normal(0, 0.004, size=7_200)

    def _signal(self, seed):
        return repeated_noise_burst(self.sample_rate, 0.05, 2_000, 6_000, 0.15, seed=seed)

    def test_does_not_report_a_half_period_early(self):
        start = 2_400
        self.noise[start : start + len(self.signal)] += self.signal
        for stop in range(100, start - 3, 65):
            with self.subTest(stop=stop):
                recording = self.noise[:stop + len(self.signal) + 15]
                with self.assertRaises(ChirpNotFoundError):
                    self.detector.detect(recording, stop_frame=stop)
        arrival = self.detector.detect(self.noise)
        self.assertAlmostEqual(arrival.sample_index, start, delta=1)

    def test_prefers_credible_direct_path_over_overlapping_echo(self):
        for start, gain in ((1_234, 0.30), (1_700, 0.45)):
            self.noise[start : start + len(self.signal)] += gain * self.signal
        arrival = self.detector.detect(self.noise, 1_100, 3_000)
        self.assertAlmostEqual(arrival.sample_index, 1_234, delta=1)

    def test_rejects_the_other_roles_sequence(self):
        self.noise[1_500 : 1_500 + len(self.signal)] += self._signal(seed=1)
        with self.assertRaises(ChirpNotFoundError):
            self.detector.detect(self.noise)


if __name__ == "__main__":
    unittest.main()
