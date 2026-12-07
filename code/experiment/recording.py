"""Save completed readings on a writer thread while the CLI measures normally."""

from dataclasses import asdict
import json
from queue import SimpleQueue
import sys
from threading import Thread

from .metrics import experiment_settings


class RecordingWriter:
    def __init__(self, path):
        self._path = path
        self._events = SimpleQueue()
        self._error = None

    def __enter__(self):
        # Refuse to mix two sessions in one file or replace a previous trial.
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._output = self._path.open("x", encoding="utf-8")
        self._writer = Thread(target=self._write, name="ranging-recording")
        try:
            self._writer.start()
        except BaseException:
            self._output.close()
            raise
        return self

    def __exit__(self, *_):
        self._events.put(None)
        self._writer.join()
        self._output.close()
        if self._error is not None:
            print(f"Recording failed ({self._path}): {self._error}", file=sys.stderr)

    def submit(self, event):
        if self._error is None and event.kind in (
            "ready", "result", "tracking_state", "phase_diagnostic", "measurement_finished", "stopped",
        ):
            self._events.put(event)

    def _write(self):
        try:
            while (event := self._events.get()) is not None:
                self._output.write(json.dumps(_record(event), allow_nan=False) + "\n")
                self._output.flush()
        except (OSError, ValueError, TypeError) as exc:
            self._error = exc


def _record(event):
    record = {"kind": event.kind, "timestamp": event.timestamp}
    if event.kind == "ready":
        record["settings"] = experiment_settings(event.config)
    elif event.kind == "result":
        record.update(asdict(event.result), source=event.source,
                      pilot_snr_db=event.phase.pilot_snr_db if event.phase is not None else None)
    elif event.kind == "tracking_state":
        record["state"] = event.tracking_state
        record["reason"] = event.message
    elif event.kind == "phase_diagnostic":
        record.update(event.phase_diagnostic)
    return record
