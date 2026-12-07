"""Read and replay CLI recordings without importing the acoustic stack."""

import json

from .trial import TrialRecorder


class RecordingReader:
    """Read newly written, complete JSON lines from one recording."""

    def __init__(self, path):
        self.path = path
        self._input = None
        self._partial = ""

    def read_available(self):
        if self._input is None:
            if not self.path.exists():
                return
            self._input = self.path.open(encoding="utf-8")
        lines = (self._partial + self._input.read()).split("\n")
        self._partial = lines.pop()
        for line in lines:
            record = json.loads(line)
            if not isinstance(record, dict):
                raise ValueError("记录行应为 JSON 对象。")
            yield record

    def close(self):
        if self._input is not None:
            self._input.close()
            self._input = None
            self._partial = ""


class RecordedTrial:
    def __init__(self, condition):
        self.condition = condition
        self.trial = None
        self.ended = False
        self.tracking_state = None

    def read(self, record):
        kind = record["kind"]
        timestamp = record["timestamp"]
        if kind == "ready":
            if self.trial is not None or self.ended:
                raise ValueError("一个记录文件只能包含一次测距会话。")
            self.trial = TrialRecorder(self.condition, record["settings"])
            self.trial.start(timestamp)
        elif kind == "result":
            if self.trial is None or self.ended:
                raise ValueError("读数不在有效的测距会话内。")
            return self.trial.record(
                record["round_id"], record["distance_m"], timestamp=timestamp, reason=record["reason"],
                snr_a_to_b_db=record["snr_a_to_b_db"], snr_b_to_a_db=record["snr_b_to_a_db"],
                source=record["source"], pilot_snr_db=record["pilot_snr_db"],
            )
        elif kind == "tracking_state":
            self.tracking_state = record["state"]
        elif kind == "phase_diagnostic":
            return None
        elif kind in ("measurement_finished", "stopped"):
            self.ended = True
            if self.trial is not None:
                self.trial.finish(timestamp)
        else:
            raise ValueError("未知的测距记录类型。")
        return None
