"""Regression tests for phase tracking and absolute calibration."""

import unittest

import numpy as np

from ranging.phase import AbsoluteReference, PhaseLockLost, PhaseTracker


class PhaseTrackerTest(unittest.TestCase):
    rate = 48_000
    frames = 480
    frequencies = (3_000, 5_000)

    def setUp(self):
        self.tracker = PhaseTracker(
            self.rate, self.frames, self.frequencies, 2.0, 343.0, 1.25, 8.0,
        )

    def pilot(self, frame, distance_by_tone):
        seconds = (frame + np.arange(self.frames)) / self.rate
        phase = 2 * np.pi * (seconds[:, None] - np.asarray(distance_by_tone) / 343)
        return 0.06 * np.cos(phase * self.frequencies).sum(axis=1)

    def test_tracks_distance_over_a_full_phase_wrap(self):
        for index in range(14):
            frame = 400 + index * self.frames
            distance = 2 + index * 0.009
            update = self.tracker.update(frame, self.pilot(frame, distance))
            self.assertAlmostEqual(update.distance_m, distance, places=6)

    def test_rejects_missing_blocks_and_weak_pilot(self):
        self.tracker.update(0, self.pilot(0, 2))
        with self.assertRaisesRegex(PhaseLockLost, "phase_gap"):
            self.tracker.update(960, self.pilot(960, 2))
        with self.assertRaisesRegex(PhaseLockLost, "phase_weak_pilot"):
            self.tracker.update(480, np.zeros(self.frames))

    def test_rejects_excessive_jump_and_disagreement_between_tones(self):
        self.tracker.update(0, self.pilot(0, 2))
        with self.assertRaisesRegex(PhaseLockLost, "phase_jump"):
            self.tracker.update(480, self.pilot(480, 2.02))
        with self.assertRaisesRegex(PhaseLockLost, "phase_tones_disagree"):
            self.tracker.update(480, self.pilot(480, [2.001, 2.013]))


class AbsoluteReferenceTest(unittest.TestCase):
    def test_recovers_after_an_outlier_and_uses_three_consistent_samples(self):
        reference = AbsoluteReference(0.08)
        self.assertIsNone(reference.add(2.02))
        self.assertIsNone(reference.add(2.00))
        self.assertTrue(reference.needs_pilot)
        self.assertIsNone(reference.add(2.50))
        self.assertFalse(reference.needs_pilot)
        self.assertIsNone(reference.add(2.53))
        self.assertTrue(reference.needs_pilot)
        self.assertEqual(reference.add(2.51), 2.51)
        self.assertFalse(reference.needs_pilot)


if __name__ == "__main__":
    unittest.main()
