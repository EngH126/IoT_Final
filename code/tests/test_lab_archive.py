"""Verify that lab exports preserve failed rounds and quantitative report data."""

import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from experiment.controller import ExperimentConfig
from experiment.events import ExperimentEvent
from experiment.recording import RecordingWriter
from metrics import TrialCondition
from metrics.lab_archive import create_trial_directory, finish_trial
from session.results import RoundResult


class LabArchiveTest(TestCase):
    def test_exports_absolute_errors_and_rates_without_dropping_failed_rounds(self):
        with TemporaryDirectory() as root:
            condition = TrialCondition("b-orientation", 3, "back", repeat=2, scene="lab")
            directory = create_trial_directory(Path(root), condition, {"tracking": "absolute"}, [], {})
            self.assertIn("d3m-back-r02", directory.name)
            with RecordingWriter(directory / "events.jsonl") as writer:
                writer.submit(ExperimentEvent("ready", config=ExperimentConfig("anchor", "0.0.0.0"),
                                              timestamp=100))
                writer.submit(ExperimentEvent("result", result=RoundResult(1, 3.1, snr_a_to_b_db=10),
                                              timestamp=101))
                writer.submit(ExperimentEvent("result", result=RoundResult(2, None, "anchor_no_detection"),
                                              timestamp=102))
                writer.submit(ExperimentEvent("result", result=RoundResult(3, 2.7, snr_b_to_a_db=12),
                                              timestamp=103))
                writer.submit(ExperimentEvent("measurement_finished", timestamp=104))
            self.assertEqual(finish_trial(directory, successful=True), "completed")
            summary = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
            self.assertAlmostEqual(summary["mean_absolute_error_m"], 0.2)
            self.assertAlmostEqual(summary["absolute_error_variance_m2"], 0.02)
            self.assertEqual(summary["effective_hz"], 0.5)
            self.assertEqual(summary["invalid_reasons"], {"anchor_no_detection": 1})
            with (directory / "readings.csv").open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(rows[1]["valid"], "0")
            self.assertEqual(rows[1]["absolute_error_m"], "")
            self.assertEqual(rows[-1]["snr_b_to_a_db"], "12")
            with (directory / "refresh_rate.csv").open(encoding="utf-8-sig", newline="") as stream:
                self.assertEqual(list(csv.DictReader(stream))[-1]["effective_hz"], "0.5")
