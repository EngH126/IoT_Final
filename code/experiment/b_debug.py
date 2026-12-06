"""Record the classroom anchor's self-recording and its live B search."""

from collections import deque
from dataclasses import asdict, dataclass, field
import json
from os import getpid, getppid
import sys
from time import monotonic

import numpy as np
from scipy.io.wavfile import write

from ranging.detection import ChirpArrival, ChirpDetector, ChirpNotFoundError


@dataclass
class SearchTrace:
    round_id: int
    start_frame: int
    queued_at: float
    required_frames: int = 0
    outcome: str = "interrupted"
    checks: list = field(default_factory=list)
    last_input: np.ndarray | None = None
    arrival: ChirpArrival | None = None
    diagnostic: str = ""
    dropped_blocks: int = 0

    def attempt(self, samples, stop, elapsed):
        self.last_input = samples
        self.checks.append({"frames": len(samples), "candidate_stop_offset": stop,
                            "elapsed_ms": elapsed * 1000})


class BDebug:
    def __init__(self, directory, config):
        directory.mkdir(parents=True, exist_ok=False)
        self.directory = directory
        self.rate = config.audio.sample_rate
        self.capture_tail = round((config.chirp_timeout + 0.35) * self.rate)
        self.input_channel = config.audio.input_channel
        self.input_blocks = deque(maxlen=4096)
        self.output_starts = deque(maxlen=128)
        self.reference = None
        self.pending = None
        self.rounds = []
        session = {"pid": getpid(), "parent_pid": getppid(), "python": sys.executable, "config": asdict(config)}
        (directory / "session.json").write_text(json.dumps(session, indent=2), encoding="utf-8")

    def new_round(self, number, start_frame):
        return SearchTrace(number, start_frame, monotonic())

    def finish_round(self, trace, arrival, diagnostic, dropped_blocks):
        if self.pending is not None:
            self._snapshot(end_limit=trace.start_frame, next_queue=trace.queued_at)
        trace.arrival = arrival
        trace.diagnostic = diagnostic
        trace.dropped_blocks = dropped_blocks
        self.pending = trace

    def _snapshot(self, *, end_limit=None, next_queue=float("inf")):
        trace = self.pending
        start = max(0, trace.start_frame - round(0.1 * self.rate))
        blocks = self.input_blocks.copy()
        available_end = blocks[-1].start_frame + len(blocks[-1].samples) if blocks else start
        end = min(available_end, trace.start_frame + self.capture_tail)
        if end_limit is not None:
            end = min(end, end_limit)
        end = max(start, end)
        relevant = [block for block in blocks if block.start_frame < end
                    and block.start_frame + len(block.samples) > start]
        playback = [event for event in self.output_starts.copy() if trace.queued_at <= event[0] < next_queue]
        self.rounds.append((trace, start, end, relevant, playback))
        self.pending = None

    def save(self):
        if self.pending is not None:
            self._snapshot()
        if self.reference is None:
            return
        write(self.directory / "b-reference.wav", self.rate, self.reference)
        strict = ChirpDetector(self.reference)
        permissive = ChirpDetector(self.reference, min_correlation=0.01, relative_peak=1.0)
        with (self.directory / "rounds.jsonl").open("x", encoding="utf-8") as log:
            for trace, start, end, blocks, playback in self.rounds:
                record = self._save_round(trace, start, end, blocks, playback, strict, permissive)
                log.write(json.dumps(record, allow_nan=False) + "\n")

    def _save_round(self, trace, start, end, blocks, playback, strict, permissive):
        samples = np.zeros(end - start, dtype=np.float32)
        missing = []
        flags = []
        cursor = start
        for block in blocks:
            left = max(start, block.start_frame)
            right = min(end, block.start_frame + len(block.samples))
            if cursor < left:
                missing.append([cursor, left])
            samples[left - start:right - start] = block.samples[left - block.start_frame:right - block.start_frame,
                                                                self.input_channel]
            if block.status:
                flags.append({"start_frame": left, "end_frame": right, "status": block.status})
            cursor = right
        if cursor < end:
            missing.append([cursor, end])

        stem = f"round-{trace.round_id:02d}"
        raw_name = f"{stem}-mic.wav"
        if len(samples):
            write(self.directory / raw_name, self.rate, samples)
        live_name = None
        live = trace.last_input
        search_stop = trace.checks[-1]["candidate_stop_offset"] if trace.checks else 0
        if live is not None:
            live_name = f"{stem}-live.wav"
            write(self.directory / live_name, self.rate, live)

        raw_start = trace.start_frame - start
        start_count = max(0, len(samples) - len(self.reference) + 1)
        live_end = raw_start + search_stop
        return {
            "round": trace.round_id, "search_start_frame": trace.start_frame,
            "outcome": trace.outcome, "required_frames": trace.required_frames,
            "checks": trace.checks, "diagnostic": trace.diagnostic,
            "live_peak": asdict(trace.arrival) if trace.arrival is not None else None,
            "live_wav": live_name, "mic_wav": raw_name if len(samples) else None,
            "mic_start_frame": start, "mic_end_frame": end, "missing_ranges": missing,
            "callback_flags": flags, "queue_dropped_blocks_total": trace.dropped_blocks,
            "mic_peak": float(np.max(np.abs(samples))) if len(samples) else None,
            "mic_rms": float(np.sqrt(np.mean(samples ** 2))) if len(samples) else None,
            "playback": [{"delay_after_queue_ms": (t - trace.queued_at) * 1000,
                          "callback_input_frame": frame, "output_offset_frames": offset,
                          "dac_time": dac, "adc_time": adc, "status": status}
                         for t, frame, offset, dac, adc, status in playback],
            "offline": {
                "same_live_window": _peak(strict, live, trace.start_frame, 0, search_stop),
                "best_live_candidate": _peak(permissive, live, trace.start_frame, 0, search_stop),
                "mic_before_search": _peak(permissive, samples, start, 0, min(raw_start, start_count)),
                "best_mic_candidate": _peak(permissive, samples, start, raw_start, start_count),
                "mic_after_live_window": _peak(permissive, samples, start, live_end, start_count),
                "mic_full_search": _peak(strict, samples, start, raw_start, start_count),
            },
        }


def _peak(detector, samples, origin, start, stop):
    if samples is None or stop <= start:
        return None
    try:
        peak = detector.detect(samples, start_frame=start, stop_frame=stop)
    except ChirpNotFoundError:
        return None
    return {"sample_index": origin + peak.sample_index, "correlation": peak.correlation}
