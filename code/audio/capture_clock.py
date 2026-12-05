"""Compare recording sample indices with driver ADC timestamps."""

from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class CaptureClock:
    block_sizes: tuple[int, ...]
    interval_offset_ms: float | None
    largest_gap_ms: float | None


def compare_capture_clock(blocks, first, second, sample_rate):
    """Compare the ADC clock to the contiguous indices for two detected samples."""
    surrounding = []
    for start, frames, adc_time in blocks:
        if start > second:
            break
        if start + frames > first:
            surrounding.append((start, frames, adc_time))
    if not surrounding or not (
        surrounding[0][0] <= first < surrounding[0][0] + surrounding[0][1]
        and surrounding[-1][0] <= second < surrounding[-1][0] + surrounding[-1][1]
    ):
        return None
    sizes = tuple(sorted({frames for _, frames, _ in surrounding}))
    if any(not isfinite(adc) or adc == 0 for _, _, adc in surrounding):
        return CaptureClock(sizes, None, None)
    gaps = []
    for (a, _, t_a), (b, _, t_b) in zip(surrounding, surrounding[1:]):
        if t_b <= t_a:
            return CaptureClock(sizes, None, None)
        gaps.append((t_b - t_a - (b - a) / sample_rate) * 1_000)
    return CaptureClock(sizes, sum(gaps), max(gaps, key=abs, default=0.0))
