"""CSV files for reporting acoustic ranging experiments."""

import csv
from dataclasses import asdict, fields
from pathlib import Path
from tempfile import NamedTemporaryFile

from .trial import RoundMeasurement, TrialCondition, TrialSummary


def write_rounds_csv(path, trials):
    """Write one row for every attempt, including invalid rounds."""
    def measurements(trial):
        return (asdict(row) for row in trial.rounds)

    _write(path, trials, RoundMeasurement, measurements)


def write_summaries_csv(path, trials):
    """Write one summary row for each trial, even if no round succeeded."""
    _write(path, trials, TrialSummary, lambda trial: (asdict(trial.summary()),))


def _write(path, trials, record_type, get_rows):
    trials = tuple(trials)
    setting_names = sorted({name for trial in trials for name in trial.settings})
    header = (
        ["trial_id", "finished"]
        + [field.name for field in fields(TrialCondition)]
        + [f"setting_{name}" for name in setting_names]
        + [field.name for field in fields(record_type)]
    )
    destination = Path(path)
    output = NamedTemporaryFile(
        mode="w", newline="", encoding="utf-8-sig", dir=destination.parent, delete=False,
    )
    temporary = Path(output.name)
    try:
        with output:
            writer = csv.DictWriter(output, fieldnames=header)
            writer.writeheader()
            for trial in trials:
                metadata = {
                    "trial_id": trial.trial_id,
                    "finished": trial.finished,
                    **asdict(trial.condition),
                    **{f"setting_{name}": value for name, value in trial.settings.items()},
                }
                for row in get_rows(trial):
                    writer.writerow({**metadata, **row})
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
