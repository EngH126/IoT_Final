"""Compare repeated trials under selected experiment conditions."""

from collections import defaultdict
from itertools import chain

from .trial import _summarize


def summarize_groups(trials, *, key):
    """Return one pooled summary per key, excluding gaps between trials."""
    groups = defaultdict(list)
    for trial in trials:
        groups[key(trial)].append(trial)
    return {
        name: _summarize(
            chain.from_iterable(trial.rounds for trial in group),
            sum(trial.duration_s for trial in group), len(group),
        )
        for name, group in groups.items()
    }
