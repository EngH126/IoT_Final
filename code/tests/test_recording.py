"""Regress passive display, complete trial replay and asynchronous recording."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import patch

from experiment.controller import ExperimentConfig
from experiment.events import ExperimentEvent
from experiment.recording import RecordingWriter, _record
from metrics import TrialCondition
from metrics.recording import RecordedTrial, RecordingReader
from ranging.phase import PhaseEstimate
from session.results import RoundResult


class RecordingTest(TestCase):
    def test_writer_keeps_file_io_off_the_publisher_and_replays_every_result(self):
        begun, resume = Event(), Event()

        def delayed_encode(event):
            begun.set()
            if not resume.wait(timeout=3):
                raise ValueError("Result publication waited for the writer")
            return _record(event)

        with TemporaryDirectory() as directory, patch("experiment.recording._record", delayed_encode):
            path = Path(directory) / "recordings" / "trial.jsonl"
            with RecordingWriter(path) as writer:
                writer.submit(ExperimentEvent("ready", config=ExperimentConfig("anchor", "0.0.0.0"),
                                              timestamp=100.0))
                try:
                    self.assertTrue(begun.wait(timeout=3))
                    writer.submit(ExperimentEvent("round_started", round_id=1, timestamp=100.25))
                    writer.submit(ExperimentEvent("tracking_state", timestamp=100.4, tracking_state="tracking"))
                    writer.submit(ExperimentEvent(
                        "result", result=RoundResult(1, .50), source="phase", timestamp=100.5,
                        phase=PhaseEstimate(.50, 96_000, 15.0),
                    ))
                    writer.submit(ExperimentEvent("result", result=RoundResult(2, None, "anchor_no_detection"),
                                                  timestamp=101.0))
                    writer.submit(ExperimentEvent(
                        "phase_diagnostic", timestamp=101.1,
                        phase_diagnostic={"reference_reading": 1, "blocks": [{"snr_db": [5.0, 11.0]}]},
                    ))
                    writer.submit(ExperimentEvent("measurement_finished", timestamp=102.0))
                finally:
                    resume.set()
            self.assertNotIn("round_started", path.read_text(encoding="utf-8"))
            replay = RecordedTrial(TrialCondition("距离影响", .49))
            reader = RecordingReader(path)
            try:
                records = list(reader.read_available())
                for record in records:
                    replay.read(record)
                self.assertEqual(list(reader.read_available()), [])
            finally:
                reader.close()
            snapshot = replay.trial.snapshot()
            self.assertTrue(snapshot.finished)
            self.assertEqual(replay.tracking_state, "tracking")
            self.assertEqual(snapshot.rounds[0].pilot_snr_db, 15)
            diagnostic = next(record for record in records if record["kind"] == "phase_diagnostic")
            self.assertEqual(diagnostic["blocks"][0]["snr_db"], [5.0, 11.0])
            self.assertEqual(snapshot.summary().effective_hz, .5)
            self.assertAlmostEqual(snapshot.summary().mean_absolute_error_m, .01)
            with self.assertRaises(FileExistsError), RecordingWriter(path):
                self.fail("An existing recording was replaced")

    def test_live_reader_can_start_before_file_and_keeps_partial_lines(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "live.jsonl"
            reader = RecordingReader(path)
            try:
                self.assertEqual(list(reader.read_available()), [])
                record = {"kind": "stopped", "timestamp": 1}
                line = json.dumps(record)
                path.write_text(line[:10], encoding="utf-8")
                self.assertEqual(list(reader.read_available()), [])
                with path.open("a", encoding="utf-8") as output:
                    output.write(line[10:] + "\n")
                self.assertEqual(list(reader.read_available()), [record])
            finally:
                reader.close()
