"""Regression tests for phase tracking and absolute calibration."""

import unittest
from threading import Event
from unittest.mock import Mock

import numpy as np

from experiment.acoustic import AcousticObservation
from experiment.controller import ExperimentConfig
from experiment.phase import PhaseRun, PhaseSettings
from ranging.phase import AbsoluteReference, PhaseLockLost, PhaseTracker
from session.results import RoundResult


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

    def test_bridges_one_weak_block_using_the_last_valid_distance(self):
        self.tracker.update(0, self.pilot(0, 2))
        with self.assertRaisesRegex(PhaseLockLost, "phase_weak_pilot"):
            self.tracker.update(480, np.zeros(self.frames))
        estimate = self.tracker.update(960, self.pilot(960, 2.020), bridge_weak_block=True)
        self.assertAlmostEqual(estimate.distance_m, 2.020)

    def test_refuses_to_bridge_when_motion_bound_allows_a_phase_wrap(self):
        tracker = PhaseTracker(self.rate, self.frames, self.frequencies, 2.0, 343.0, 2.0, 8.0)
        tracker.update(0, self.pilot(0, 2))
        with self.assertRaisesRegex(PhaseLockLost, "phase_recovery_ambiguous"):
            tracker.update(960, self.pilot(960, 2), bridge_weak_block=True)


class AbsoluteReferenceTest(unittest.TestCase):
    def test_reacquires_from_two_fresh_ranges_close_to_last_track(self):
        reference = AbsoluteReference(0.08)
        reference.start_reacquisition(1.01)
        self.assertFalse(reference.needs_pilot)
        self.assertIsNone(reference.add(1.00))
        self.assertTrue(reference.needs_pilot)
        self.assertAlmostEqual(reference.add(1.02), 1.01)
        self.assertEqual(reference.required_readings, 3)

    def test_reacquisition_falls_back_to_three_after_inconsistent_range(self):
        reference = AbsoluteReference(0.08)
        reference.start_reacquisition(1.0)
        self.assertIsNone(reference.add(0.99))
        self.assertTrue(reference.needs_pilot)
        self.assertIsNone(reference.add(1.04))
        self.assertEqual(reference.required_readings, 3)
        self.assertTrue(reference.needs_pilot)
        self.assertEqual(reference.add(1.02), 1.02)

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


class PhaseRunTest(unittest.TestCase):
    def test_anchor_requests_pilot_on_second_complete_range_after_lock_loss(self):
        config = ExperimentConfig("anchor", "0.0.0.0", tracking=PhaseSettings(), round_gap=0)
        channel = Mock(peer_stop=Event())
        exchange = Mock()
        exchange.initiate.return_value = AcousticObservation(reply_end_frame=100)
        exchange.calculate.side_effect = [
            RoundResult(number, distance)
            for number, distance in enumerate((1.08, 1.00, 1.01, 1.02, 1.03, 1.04), start=1)
        ]
        runner = PhaseRun(config, Mock(), exchange, Event(), Mock())
        references = []

        def track(_channel, _reply_end, distance):
            references.append(distance)
            runner._last_phase_distance_m = 1.03
            if len(references) == 2:
                channel.peer_stop.set()
            return "phase_weak_pilot"

        runner._track = Mock(side_effect=track)
        runner.anchor(channel)

        self.assertEqual([call.args[1] for call in exchange.initiate.call_args_list if call.kwargs["pilot"]],
                         [4, 6])
        self.assertEqual(len(references), 2)
        self.assertAlmostEqual(references[0], 1.01)
        self.assertAlmostEqual(references[1], 1.035)

    def test_searches_past_weak_blocks_before_announcing_tracking(self):
        config = ExperimentConfig("anchor", "0.0.0.0", tracking=PhaseSettings(window_seconds=0.15))
        frames = 480
        reply_end = 100
        sample_positions = np.arange(frames) / config.audio.sample_rate
        pilot = 0.05 * (np.cos(2 * np.pi * 3000 * sample_positions)
                        + np.cos(2 * np.pi * 5000 * sample_positions))
        marginal = pilot + (0.05 / 10**0.35) * np.cos(2 * np.pi * 7500 * sample_positions)
        history = Mock()
        weak = np.zeros(frames)
        history.recording_from.side_effect = [marginal] * 4 + [pilot] * 3 + [
            marginal, pilot, weak, marginal, weak, weak,
        ]
        exchange = Mock()
        channel = Mock(peer_stop=Event())
        emit = Mock()
        runner = PhaseRun(config, history, exchange, Event(), emit)

        self.assertEqual(runner._track(channel, reply_end, 1.0), "phase_weak_pilot")
        channel.send.assert_called_once_with(
            "phase_state", state="tracking", reason="pilot_lock_offset_ms=40.0",
        )
        self.assertEqual(exchange.publish.call_count, 5)
        results = [call.args[1] for call in exchange.publish.call_args_list]
        self.assertTrue(all(result.distance_m is not None for result in results[:-1]))
        self.assertIsNone(results[-1].distance_m)
        self.assertAlmostEqual(exchange.publish.call_args_list[0].args[1].distance_m, 1.0)
        diagnostic = emit.call_args.args[0].phase_diagnostic
        blocks = diagnostic["blocks"]
        self.assertEqual(blocks[0]["stage"], "acquiring")
        self.assertEqual(blocks[0]["min_snr_db"], 8.0)
        self.assertEqual(blocks[0]["reason"], "phase_weak_pilot")
        self.assertEqual(blocks[7]["min_snr_db"], 6.0)
        self.assertIsNone(blocks[7]["reason"])
        self.assertEqual(blocks[10]["min_snr_db"], 6.0)
        self.assertEqual(
            [block.get("action") for block in blocks[-4:]],
            ["hold_output", "resume_output", "hold_output", "reacquire"],
        )
        self.assertEqual(diagnostic["blocks"][-1]["stage"], "recovering")
        self.assertEqual(diagnostic["blocks"][-1]["reason"], "phase_weak_pilot")
        self.assertEqual(diagnostic["blocks"][-1]["below_rms_limit"], [True, True])
        self.assertEqual(diagnostic["blocks"][-1]["below_snr_limit"], [True, True])

    def test_skips_first_range_and_tracks_only_after_three_stable_ranges(self):
        config = ExperimentConfig("anchor", "0.0.0.0", tracking=PhaseSettings(), round_gap=0)
        channel = Mock(peer_stop=Event())
        exchange = Mock()
        exchange.initiate.return_value = AcousticObservation(reply_end_frame=100)
        exchange.calculate.side_effect = [
            RoundResult(number, distance)
            for number, distance in enumerate((1.06, 1.00, 1.02, 1.30, 1.31, 1.32), start=1)
        ]
        runner = PhaseRun(config, Mock(), exchange, Event(), Mock())
        runner._track = Mock(side_effect=lambda *args: channel.peer_stop.set())

        runner.anchor(channel)

        pilot_rounds = [
            call.args[1] for call in exchange.initiate.call_args_list if call.kwargs["pilot"]
        ]
        self.assertEqual(pilot_rounds, [4, 6])
        published = [call.args[1].distance_m for call in exchange.publish.call_args_list]
        self.assertEqual(published, [None, None, None, None, None, 1.31])
        runner._track.assert_called_once_with(channel, 100, 1.31)


if __name__ == "__main__":
    unittest.main()
