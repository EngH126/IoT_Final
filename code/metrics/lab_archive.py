"""Keep each laboratory run self-contained and ready for plotting."""

from bisect import bisect_right
from collections import Counter
import csv
from dataclasses import asdict, fields
from datetime import datetime
import json
from math import floor
from uuid import uuid4

from .recording import RecordedTrial, RecordingReader
from .trial import RoundMeasurement, TrialCondition


EXPERIMENT_TYPES = {
    "a-distance": "a · 距离",
    "b-orientation": "b · 设备朝向",
    "c-signal-snr": "c · 信号参数与信噪比",
    "d-refresh-rate": "d · 有效测距刷新率",
}


def create_trial_directory(root, condition, options, argv, device_labels):
    now = datetime.now().astimezone()
    mode = options["tracking"]
    distance = f"d{condition.reference_m:g}m".replace(".", "p") if condition.reference_m is not None else ""
    tags = (distance,)
    if condition.experiment == "b-orientation":
        tags += (condition.orientation,)
    elif condition.experiment == "c-signal-snr":
        duration = f"{float(options['duration-ms']):g}ms".replace(".", "p")
        band = f"{float(options['start-hz']):g}-{float(options['end-hz']):g}hz".replace(".", "p")
        tags += (duration, band, condition.noise_condition)
    elif condition.experiment == "d-refresh-rate":
        tags = (mode, condition.motion)
    stamp = now.strftime("%Y%m%d-%H%M%S")
    slug = "-".join((*tags, f"r{condition.repeat:02d}"))
    directory = root / condition.experiment / f"{stamp}-{slug}-{uuid4().hex[:6]}"
    directory.mkdir(parents=True, exist_ok=False)
    _write_json(directory / "metadata.json", {
        "schema_version": 1, "trial_id": directory.name, "created_at": now.isoformat(),
        "condition": asdict(condition), "measurement_mode": mode,
        "requested_options": options, "device_labels": device_labels, "argv": argv,
        "status": "pending",
    })
    return directory


def _write_json(path, contents):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(contents, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    temporary.replace(path)


def _write_csv(path, columns, rows):
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, columns)
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(path)


def finish_trial(directory, *, successful, stop_reason=None):
    metadata_path = directory / "metadata.json"
    meta = json.loads(metadata_path.read_text(encoding="utf-8"))
    events_path = directory / "events.jsonl"
    replay = RecordedTrial(TrialCondition(**meta["condition"]))
    reader = RecordingReader(events_path)
    finished = False
    read_error = None
    try:
        for record in reader.read_available():
            replay.read(record)
            finished |= record["kind"] == "measurement_finished"
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        read_error = str(exc)
    finally:
        reader.close()
    snapshot = replay.trial.snapshot() if replay.trial is not None else None
    status = "completed" if successful and finished and snapshot is not None and read_error is None else (
        "interrupted" if snapshot is not None else "not_started"
    )
    if stop_reason is None and status == "completed":
        limit = snapshot.settings.get("round_limit")
        stop_reason = "reading_limit" if limit is not None and len(snapshot.rounds) == limit else "session_end"
    meta.update(status=status, stop_reason=stop_reason, read_error=read_error,
                actual_settings=dict(snapshot.settings) if snapshot else None)
    rows = snapshot.rounds if snapshot else ()
    _write_csv(directory / "readings.csv",
               ["trial_id", "reference_m", "valid", *(field.name for field in fields(RoundMeasurement))],
               ({"trial_id": meta["trial_id"], "reference_m": meta["condition"]["reference_m"],
                 "valid": int(row.distance_m is not None), **asdict(row)} for row in rows))
    summary = asdict(snapshot.summary()) if snapshot else {}
    _write_json(directory / "summary.json", {
        "status": status, **summary,
        "invalid_reasons": Counter(row.reason or "unknown" for row in rows if row.distance_m is None),
    })
    summary_row = {"trial_id": meta["trial_id"], "status": status,
                   "measurement_mode": meta["measurement_mode"], **meta["condition"],
                   **(meta["actual_settings"] or {}), **summary}
    _write_csv(directory / "summary.csv", list(summary_row), [summary_row])
    _write_csv(directory / "refresh_rate.csv", ["elapsed_s", "valid_in_window", "window_s", "effective_hz"],
               _rate_rows(rows, snapshot.duration_s if snapshot else 0))
    _write_json(metadata_path, meta)
    return status


def _rate_rows(rows, duration_s):
    times = [row.elapsed_s for row in rows if row.distance_m is not None]
    endpoints = sorted({*range(1, floor(duration_s) + 1), duration_s})
    for elapsed in endpoints:
        span = min(5.0, elapsed)
        if span <= 0:
            continue
        count = bisect_right(times, elapsed) - bisect_right(times, elapsed - span)
        yield {"elapsed_s": elapsed, "valid_in_window": count, "window_s": span, "effective_hz": count / span}
