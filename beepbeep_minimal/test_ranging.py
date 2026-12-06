"""Regression tests for ambiguity in the computer's B self-recording."""

import unittest

import numpy as np

from .ranging import SAMPLE_RATE, detect_anchor, distance_m, sweep_pcm


class AnchorArrivalTests(unittest.TestCase):
    playback = 5760
    direct = 13242
    echo = 13325
    reply = 29493

    def setUp(self):
        self.anchor, self.target = sweep_pcm()
        self.recording = np.random.default_rng(18).normal(0, 0.0008, 2 * SAMPLE_RATE)

    def add_sweep(self, frame, sweep, gain=1.0):
        self.recording[frame:frame + len(sweep)] += gain * sweep.astype(np.float64) / 32768

    def test_retains_early_peak_under_stronger_echo(self):
        self.add_sweep(self.direct, self.anchor, gain=0.35)
        self.add_sweep(self.echo, self.anchor)
        self.add_sweep(self.reply, self.target)
        detection = detect_anchor(self.recording, self.anchor, self.playback)

        first, later = [peak for peak in detection.candidates if peak.qualified]
        self.assertLess(first.envelope, 0.75 * later.envelope)
        self.assertAlmostEqual(first.frame, self.direct, delta=0.1)
        self.assertAlmostEqual(later.frame, self.echo, delta=0.1)
        self.assertEqual(detection.peak.frame, first.frame)
        target_frames = self.reply - self.direct - 0.46 * 2 * SAMPLE_RATE / 343
        self.assertAlmostEqual(distance_m(self.reply - first.frame, target_frames, 0.04), 0.50, places=3)

    def test_rejects_late_peak_when_known_direct_peak_disappears(self):
        self.add_sweep(self.echo, self.anchor)
        detection = detect_anchor(self.recording, self.anchor, self.playback, previous_frame=self.direct)
        self.assertEqual(detection.reason, "anchor_b_late")
        self.assertIsNone(detection.peak.frame)

    def test_ignores_sweep_before_playback_and_rejects_noise(self):
        self.add_sweep(1500, self.anchor)
        detection = detect_anchor(self.recording, self.anchor, self.playback)
        self.assertEqual(detection.reason, "anchor_missed_b")
        self.assertIsNone(detection.peak.frame)
