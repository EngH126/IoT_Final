"""Regression tests for estimating the only observable self-distance correction."""

import unittest

from ranging.beepbeep import distance_from_intervals
from ranging.calibration import calibrate_reference


class ReferenceCalibrationTest(unittest.TestCase):
    def test_estimated_sum_corrects_distance_and_resists_an_outlier(self):
        reference_m = 1.50
        result = calibrate_reference([1.30, 1.30, 1.31, 1.29, 4.0], reference_m)
        self.assertAlmostEqual(result.raw_median_m, 1.30)
        self.assertAlmostEqual(result.raw_mad_m, 0.01)
        self.assertAlmostEqual(result.self_sum_m, 0.40)

        responder = 0.10
        initiator = responder + 2 * result.raw_median_m / 343
        self.assertAlmostEqual(
            distance_from_intervals(initiator, responder, a_self_m=result.self_sum_m / 2,
                                    b_self_m=result.self_sum_m / 2),
            reference_m,
        )

    def test_rejects_unrepresentable_negative_and_invalid_corrections(self):
        with self.assertRaises(ValueError):
            calibrate_reference([1.5, 1.51], 1.4)
        with self.assertRaises(ValueError):
            calibrate_reference([1.5, float("nan")], 1.6)

    def test_signed_raw_distances_can_calibrate_a_stable_negative_bias(self):
        result = calibrate_reference([-0.11, -0.10, -0.09], 0.50)
        self.assertAlmostEqual(result.raw_median_m, -0.10)
        self.assertAlmostEqual(result.self_sum_m, 1.20)
