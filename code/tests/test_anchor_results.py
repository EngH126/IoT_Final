"""Regression tests for anchor-side ranging and synchronized result data."""

import unittest

from ranging.beepbeep import LocalTiming
from ranging.detection import ChirpArrival
from ranging.phase import PhaseEstimate
from session.protocol import ProtocolError
from session.results import RoundResult, compute_result, read_result, result_fields, timing_fields


def local_timing(interval, sample_rate):
    return LocalTiming(ChirpArrival(0, 1), ChirpArrival(interval * sample_rate, 1), sample_rate)


class AnchorResultTest(unittest.TestCase):
    def test_anchor_interval_is_first_and_snr_keeps_its_direction(self):
        anchor = local_timing(0.130, 48_000)
        target = local_timing(0.118, 44_100)
        message = timing_fields(1, target, 12.0)
        result = compute_result(1, anchor, message, (343.0, 0.02, 0.04), 19.0)
        self.assertAlmostEqual(result.distance_m, 2.088)
        self.assertEqual((result.snr_a_to_b_db, result.snr_b_to_a_db), (19.0, 12.0))

    def test_missed_local_detection_keeps_the_same_role(self):
        timing = local_timing(0.118, 48_000)
        calibration = (343, 0, 0)
        missing_at_target = compute_result(1, timing, timing_fields(1, None, None), calibration, 19)
        missing_at_anchor = compute_result(2, None, timing_fields(2, timing, 12), calibration, None)
        self.assertEqual(missing_at_target.reason, "target_no_detection")
        self.assertEqual(missing_at_anchor.reason, "anchor_no_detection")

    def test_phase_update_keeps_the_id_and_quality_at_the_receiver(self):
        result = RoundResult(9, 2.11)
        estimate = PhaseEstimate(2.11, 48_240, 15.2)
        message = result_fields(result, source="phase", phase=estimate)
        self.assertEqual(read_result(9, message), (result, "phase", estimate))
        with self.assertRaises(ProtocolError):
            read_result(10, message)
        message.pop("pilot_snr_db")
        with self.assertRaises(ProtocolError):
            read_result(9, message)
