"""Sweep synthesis, arrival detection, and BeepBeep interval arithmetic."""

from dataclasses import dataclass
from math import isfinite

import numpy as np
from scipy.signal import chirp, fftconvolve, find_peaks, hilbert


SAMPLE_RATE = 48_000
SWEEP_SECONDS = 0.050
SWEEP_START_HZ = 2_000
SWEEP_END_HZ = 6_000
SWEEP_AMPLITUDE = 0.15
DETECTION_SECONDS = 0.8
SOUND_SPEED = 343.0
ANCHOR_SHADOW_FRAMES = round(0.006 * SAMPLE_RATE)
ANCHOR_LATE_FRAMES = round(0.001 * SAMPLE_RATE)


def sweep_pcm():
    """Generate little-endian PCM for the descending B and ascending A sweeps."""
    count = round(SAMPLE_RATE * SWEEP_SECONDS)
    time = np.arange(count) / SAMPLE_RATE
    window = np.sin(np.linspace(0, np.pi, count)) ** 2
    ascending = chirp(time, SWEEP_START_HZ, SWEEP_SECONDS, SWEEP_END_HZ, phi=-90)
    target = np.rint(ascending * window * SWEEP_AMPLITUDE * 32767).astype("<i2")
    return target[::-1].copy(), target


@dataclass(frozen=True)
class Detection:
    frame: float | None
    correlation: float


@dataclass(frozen=True)
class AnchorCandidate:
    frame: float
    envelope: float
    prominence: float
    qualified: bool


@dataclass(frozen=True)
class AnchorDetection:
    peak: Detection
    candidates: tuple[AnchorCandidate, ...]
    noise_floor: float
    reason: str | None


def _correlation(recording, reference, start, stop):
    size = len(reference)
    end = len(recording) if stop is None else stop + size - 1
    window = np.asarray(recording[start:end], dtype=np.float64)
    if len(window) < size:
        return np.empty(0)

    template = np.asarray(reference, dtype=np.float64)
    template = template - template.mean()
    sums = np.r_[0.0, np.cumsum(window)]
    squares = np.r_[0.0, np.cumsum(window**2)]
    power = squares[size:] - squares[:-size] - (sums[size:] - sums[:-size]) ** 2 / size
    norm = np.linalg.norm(template) * np.sqrt(np.maximum(power, 0.0))
    product = fftconvolve(window, template[::-1], mode="valid")
    scores = np.divide(product, norm, out=np.zeros_like(product), where=norm > 1e-12)
    return np.clip(scores, -1.0, 1.0)


def _refine(scores, index):
    if 0 < index < len(scores) - 1:
        left, center, right = scores[index - 1 : index + 2]
        curvature = left - 2 * center + right
        if curvature < 0:
            return float(index + (left - right) / (2 * curvature))
    return float(index)


def detect(recording, reference, start=0, stop=None):
    """Find the phone reply whose onset is in [start, stop)."""
    scores = np.abs(_correlation(recording, reference, start, stop))
    if not len(scores):
        return Detection(None, 0.0)

    # Prefer the first strong peak when a nearby reflection is also a good match.
    best = float(scores.max())
    peaks, _ = find_peaks(np.pad(scores, 1, constant_values=-1), height=max(0.22, 0.75 * best),
                          distance=round(0.0015 * SAMPLE_RATE))
    if not len(peaks):
        return Detection(None, best)
    index = int(peaks[0]) - 1
    return Detection(start + _refine(scores, index), float(scores[index]))


def detect_anchor(recording, reference, playback_frame, previous_frame=None):
    """Find the first credible B arrival near the main self-recorded signal."""
    stop = round(DETECTION_SECONDS * SAMPLE_RATE)
    scores = _correlation(recording, reference, 0, stop)
    if not len(scores):
        return AnchorDetection(Detection(None, 0.0), (), 0.0, "anchor_missed_b")
    # Allow for offsets between the input and output blocks of the duplex stream.
    start = max(0, playback_frame - round(0.020 * SAMPLE_RATE))
    noise_stop = min(start - len(reference) + 1, len(scores))
    envelope = np.abs(hilbert(scores))
    noise = float(np.quantile(envelope[:noise_stop], 0.995)) if noise_stop > 0 else 0.0
    min_height = max(0.22, noise + 0.08)
    min_prominence = max(0.07, noise)

    # The envelope groups carrier oscillations into a peak for each arrival.
    peaks, props = find_peaks(envelope, distance=round(0.0006 * SAMPLE_RATE),
                              prominence=(None, None), wlen=round(0.004 * SAMPLE_RATE) + 1)
    during_playback = peaks >= start
    if not np.any(during_playback):
        best = float(envelope[start:].max(initial=0.0))
        return AnchorDetection(Detection(None, best), (), noise, "anchor_missed_b")

    eligible = during_playback & (envelope[peaks] >= min_height) & (props["prominences"] >= min_prominence)
    pool = peaks[eligible] if np.any(eligible) else peaks[during_playback]
    main = pool[np.argmax(envelope[pool])]
    nearby = (peaks >= max(start, main - ANCHOR_SHADOW_FRAMES)) & (peaks <= main + ANCHOR_SHADOW_FRAMES)
    candidates = tuple(
        AnchorCandidate(_refine(envelope, index), float(envelope[index]), float(prominence), bool(qualified))
        for index, prominence, qualified in zip(peaks[nearby], props["prominences"][nearby], eligible[nearby])
    )
    first = next((candidate for candidate in candidates if candidate.qualified), None)
    if first is None:
        return AnchorDetection(Detection(None, float(envelope[main])), candidates, noise, "anchor_missed_b")
    # During a session the path between the PC speaker and its own mic is fixed.
    if previous_frame is not None and first.frame > previous_frame + ANCHOR_LATE_FRAMES:
        return AnchorDetection(Detection(None, first.envelope), candidates, noise, "anchor_b_late")
    return AnchorDetection(Detection(first.frame, first.envelope), candidates, noise, None)


def distance_m(anchor_frames, target_frames, offset_m):
    """Subtract the phone's turnaround interval from the PC's round-trip interval."""
    result = SOUND_SPEED * (anchor_frames - target_frames) / (2 * SAMPLE_RATE) + offset_m
    return result if isfinite(result) and result >= 0 else None
