"""Estimate the combined self-path correction from a known cross-path range."""

from dataclasses import dataclass
from math import isfinite
from statistics import median


@dataclass(frozen=True)
class ReferenceCalibration:
    raw_median_m: float
    raw_mad_m: float
    self_sum_m: float


def calibrate_reference(raw_meters, reference_m):
    """Fit the observable sum from complete rounds acquired with both offsets at zero."""
    if not isfinite(reference_m) or reference_m <= 0:
        raise ValueError("参考距离必须是有限的正数。")
    readings = tuple(raw_meters)
    if not readings or any(not isfinite(value) or value < 0 for value in readings):
        raise ValueError("需要有效的原始距离读数。")
    center = median(readings)
    spread = median(abs(value - center) for value in readings)
    total = 2 * (reference_m - center)
    if total < 0:
        raise ValueError(
            f"原始距离中位数 {center:.4f} m 大于参考距离 {reference_m:.4f} m，"
            "无法用非负自录距离补偿。请核对参考距离和音频设置。"
        )
    return ReferenceCalibration(center, spread, total)
