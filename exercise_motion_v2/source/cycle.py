"""Repetition (cycle) detection: which [start, stop) frame interval is one loopable repetition.

Stop is exclusive: the frame at ``stop`` is the first sample of the next repetition, so the loop seam
joins points[stop-1] to points[start]. Candidates are ranked by seam quality, not pose match alone.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.signal import find_peaks

from ..alternation import analyse, loop_problem
from .skeleton import ROOT, index_of

ENDPOINT_GAP_BODY_RATIO = 0.08       # max joint distance between the two seam poses, in leg lengths
MIN_CYCLE_SECONDS = 0.5
STEP_EXCESS_BODY_RATIO, VELOCITY_JUMP_BODY_RATIO = 0.004, 0.25
MAX_SUPPORT_WRAP_RATIO = 8.0         # support-joint seam may be at most this many times over its limit
RANGE_RETENTION, DUPLICATE_OVERLAP = 0.9, 0.9
DOMINANT = 0.7          # joints travelling this share of the furthest one define the range of a repetition
WHOLE_BODY_REVERSAL_PENALTY = 0.25
LOW_BAND, HIGH_BAND = 0.30, 0.70
SUPPORT_SUFFIXES = ("hip", "knee", "ankle", "foot")


@dataclass(frozen=True)
class Cycle:
    start: int
    stop: int
    score: float          # lower is better
    endpoint_gap_m: float


def body_scale(points, names):
    """Median leg length (hip->knee->ankle) of the first complete side; joint extent otherwise."""
    idx = index_of(names)
    for side in ("left", "right"):
        chain = [f"{side}_{n}" for n in ("hip", "knee", "ankle")]
        if all(n in idx for n in chain):
            hip, knee, ankle = (points[:, idx[n]] for n in chain)
            return max(0.01, float(np.median(np.linalg.norm(knee - hip, axis=1) + np.linalg.norm(ankle - knee, axis=1))))
    return max(0.01, float(np.max(np.ptp(points, axis=1))))


def phase_track(points, names, fps, phase=None):
    """Smoothed 1-D repetition signal and the per-frame features whose excursion a cycle must preserve.

    Default: first principal component of root-plus-root-relative motion (world-rotation invariant).
    With an explicit source ``phase`` (metres), that signal is both the track and the only feature.
    Returns (track (T,), features (T, F, 3)).
    """
    if phase is not None:
        features = np.asarray(phase, dtype=float)[:, None, None]
    else:
        root = index_of(names)[ROOT]
        features = np.concatenate([points[:, root:root + 1], points - points[:, root:root + 1]], axis=1)
    flat = features.reshape(len(points), -1)
    centred = flat - flat.mean(axis=0)
    principal = np.linalg.svd(centred, full_matrices=False)[2][0]
    return gaussian_filter1d(centred @ principal, max(0.5, fps * 0.04)), features


def phase_bands(values):
    """Alternating 'low'/'high' band visits, e.g. ['high', 'low', 'high'] for one extreme-to-extreme rep."""
    span = values.max() - values.min()
    if len(values) < 5 or span <= 1e-8:
        return []
    ratio = (values - values.min()) / span
    visits = [("low" if r <= LOW_BAND else "high") for r in ratio if r <= LOW_BAND or r >= HIGH_BAND]
    return [band for k, band in enumerate(visits) if k == 0 or band != visits[k - 1]]


def is_single_repetition(values):
    """One full excursion that returns to its start with matching direction at the seam."""
    bands = phase_bands(values)
    if len(bands) == 3:
        return True
    if len(bands) != 2:
        return False
    span = values.max() - values.min()
    start, end = (values[0] - values.min()) / span, (values[-1] - values.min()) / span
    window = max(1, round((len(values) - 1) * 0.08))
    entering, leaving = values[window] - values[0], values[-1] - values[-1 - window]
    return abs(start - end) <= 0.10 and entering * leaving > 0 and min(abs(entering), abs(leaving)) > 0.01 * span


def seam_wrap_ratio(points, fps, scale):
    """Worst seam step/velocity discontinuity over its limit for ``points`` looped (last adjacent to first)."""
    step = points[0] - points[-1]
    incoming, outgoing = points[-1] - points[-2], points[1] - points[0]
    neighbouring = np.maximum(np.linalg.norm(incoming, axis=-1), np.linalg.norm(outgoing, axis=-1))
    excess = np.maximum(np.linalg.norm(step, axis=-1) - 1.25 * neighbouring, 0.0)
    velocity_jump = np.linalg.norm(np.stack((step - incoming, outgoing - step)), axis=-1)
    return max(excess.max() / (STEP_EXCESS_BODY_RATIO * scale),
               velocity_jump.max() * fps / (VELOCITY_JUMP_BODY_RATIO * scale))


def smoothed_velocity(points, fps):
    """Zero-phase joint velocity (T, J, 3) in m/s."""
    return np.gradient(gaussian_filter1d(points, max(0.5, fps * 0.04), axis=0), axis=0) * fps


def _endpoint_gap(points, start, stop):
    return float(np.linalg.norm(points[start] - points[min(stop, len(points) - 1)], axis=-1).max())


def _endpoint_gaps(points):
    """``_endpoint_gap`` of every (start, stop): both searches try all of them, and most fail on it."""
    ends = np.minimum(np.arange(len(points) + 1), len(points) - 1)
    return np.stack([np.linalg.norm(pose - points[ends], axis=-1).max(axis=-1) for pose in points])


def _closable(points, track, support, start, stop, fps, scale):
    """True when [start, stop) is a single repetition whose seam is geometrically and dynamically closable."""
    if _endpoint_gap(points, start, stop) > ENDPOINT_GAP_BODY_RATIO * scale:
        return False
    closing = track[stop:stop + 1] if stop < len(points) else track[start:start + 1]
    if not is_single_repetition(np.concatenate([track[start:stop], closing])):
        return False
    window = points[start:stop][:, support]
    if seam_wrap_ratio(window, fps, scale) > MAX_SUPPORT_WRAP_RATIO:
        return False
    seam_velocity = smoothed_velocity(window, fps)
    tangent_jump = np.linalg.norm(seam_velocity[0] - seam_velocity[-1], axis=-1).max()
    return tangent_jump <= 2 * VELOCITY_JUMP_BODY_RATIO * scale


def _score(points, velocity, start, stop, fps, scale):
    """Seam quality of [start, stop) (lower is better): wrap, endpoint gap, velocity mismatch, reversal, length."""
    count, end = len(points), min(stop, len(points) - 1)
    left, right = velocity[start].ravel(), velocity[end].ravel()
    mismatch = float(np.sqrt(np.mean((left - right) ** 2)))
    reversing = np.linalg.norm(left) * np.linalg.norm(right) > (0.05 * scale) ** 2 and np.dot(left, right) < 0
    return (seam_wrap_ratio(points[start:stop], fps, scale) + 0.2 * _endpoint_gap(points, start, stop) / scale
            + 0.05 * mismatch / scale + (WHOLE_BODY_REVERSAL_PENALTY if reversing else 0.0)
            + 0.01 * (1 - (stop - start) / count))


def whole_clip_cycle(points, names, fps) -> Cycle:
    """The entire clip as one repetition, scored but not gated.

    For an input an upstream authority already validated as exactly one repetition (e.g. a source window
    cut at verified cycle boundaries): the seam may open wider than the gap gate, and downstream fitting
    owns closing it. The caller states that authority; this module never infers it.
    """
    scale = body_scale(points, names)
    return Cycle(0, len(points), float(_score(points, smoothed_velocity(points, fps), 0, len(points), fps, scale)),
                 _endpoint_gap(points, 0, len(points)))


def _estimate_period(signal: np.ndarray, min_frames: int) -> int | None:
    """Dominant repetition period (in frames) via FFT autocorrelation, or None when non-periodic."""
    centered = signal - float(np.mean(signal))
    energy = float(np.dot(centered, centered))
    if energy <= 1e-12 or len(centered) < 2 * min_frames:
        return None
    nfft = 1 << (2 * len(centered) - 1).bit_length()
    spec = np.fft.rfft(centered, n=nfft)
    acf = np.fft.irfft(spec * np.conj(spec), n=nfft)[:len(centered)] / energy
    high = len(acf) // 2 + 1
    if high <= min_frames:
        return None
    lag = int(np.argmax(acf[min_frames:high])) + min_frames
    return lag if acf[lag] >= 0.25 else None


def _resample_cycle(values: np.ndarray, samples: int = 32) -> np.ndarray:
    if len(values) < 2:
        return np.zeros(samples, float)
    src = np.linspace(0.0, 1.0, len(values))
    dst = np.linspace(0.0, 1.0, samples)
    out = np.interp(dst, src, values)
    std = float(np.std(out))
    return (out - float(np.mean(out))) / std if std > 1e-8 else np.zeros(samples, float)


def propose_periodic_cycles(points, names, fps, *, active_joints: tuple[str, ...] | None = None,
                            max_candidates: int = 5) -> list[Cycle]:
    """O(T log T) full-rep detector: FFT autocorrelation + prominence peak/valley triplets + median consensus.

    Robust to single-joint jitter/occlusion (uses p90 endpoint gap on active joints instead of worst-joint max),
    camera zoom/pan (centroid-subtracted phase), and setup/rerack outliers (ranks by median-rep consensus).
    """
    count = len(points)
    min_frames = max(6, round(fps * MIN_CYCLE_SECONDS))
    if count <= min_frames or not np.isfinite(points).all():
        return []
    scale = body_scale(points, names)
    idx = index_of(names)
    if active_joints:
        cols = [idx[n] for n in active_joints if n in idx]
    else:
        cols = list(range(len(names)))
    if not cols:
        return []
    sub = points[:, cols]
    root = points[:, idx[ROOT]:idx[ROOT] + 1] if ROOT in idx else points.mean(axis=1, keepdims=True)
    features = sub - root
    if not (np.linalg.norm(np.ptp(features, axis=0), axis=-1) > 0.03 * scale).any():
        return []
    flat = features.reshape(count, -1)
    centred = flat - flat.mean(axis=0)
    principal = np.linalg.svd(centred, full_matrices=False)[2][0]
    track = gaussian_filter1d(centred @ principal, max(0.5, fps * 0.04))
    span = float(np.percentile(track, 98) - np.percentile(track, 2))
    if span <= 1e-8:
        return []

    period = _estimate_period(track, min_frames)
    min_dist = max(min_frames // 2, int(0.45 * period)) if period else min_frames // 2
    prom = 0.35 * span
    peaks, _ = find_peaks(track, prominence=prom, distance=min_dist)
    valleys, _ = find_peaks(-track, prominence=prom, distance=min_dist)

    spans: list[tuple[int, int]] = []
    for seq in (valleys, peaks):
        for a, b in zip(seq, seq[1:]):
            if b - a >= min_frames:
                spans.append((int(a), int(b)))

    # Fallback for single-rep Shorts: one prominent peak or valley returning near baseline.
    if not spans and (len(peaks) == 1 or len(valleys) == 1):
        base_end = abs(float(track[-1] - track[0]))
        if base_end <= 0.25 * span:
            spans.append((0, count))

    if not spans:
        return []

    templates = np.stack([_resample_cycle(track[a:b]) for a, b in spans])
    consensus = np.median(templates, axis=0)
    scored: list[Cycle] = []
    for (a, b), tmpl in zip(spans, templates):
        end = min(b, count - 1)
        dists = np.linalg.norm(sub[a] - sub[end], axis=-1)
        p90_gap = float(np.percentile(dists, 90))
        consensus_err = float(np.sqrt(np.mean((tmpl - consensus) ** 2)))
        score = consensus_err + 0.5 * (p90_gap / scale)
        scored.append(Cycle(a, b, score, p90_gap))
    scored.sort(key=lambda c: c.score)
    return scored[:max_candidates]


def propose_cycles(points, names, fps, *, phase=None, max_candidates=5):
    """Ranked complete repetitions in a clip. Empty when nothing moves or no interval closes."""
    if phase is not None:
        return _propose(points, names, fps, phase, max_candidates)
    # preparing one clip asks this of the same track several times, and each search takes seconds
    return list(_kept_proposals(points.tobytes(), points.shape, points.dtype.str, tuple(names), fps, max_candidates))


@lru_cache(maxsize=256)
def _kept_proposals(data, shape, dtype, names, fps, max_candidates):
    return tuple(_propose(np.frombuffer(data, dtype).reshape(shape), list(names), fps, None, max_candidates))


def _propose(points, names, fps, phase, max_candidates):
    count = len(points)
    minimum = max(6, round(fps * MIN_CYCLE_SECONDS))
    if count <= minimum or not np.isfinite(points).all():
        return []
    scale = body_scale(points, names)
    track, features = phase_track(points, names, fps, phase)
    if not (np.linalg.norm(np.ptp(features, axis=0), axis=-1) > 0.1 * scale).any():
        return []  # a held pose is not evidence of a repetition
    support = [i for i, n in enumerate(names) if n == ROOT or n.endswith(SUPPORT_SUFFIXES)]
    velocity = smoothed_velocity(points, fps)
    found = []
    gaps = _endpoint_gaps(points)
    for start in range(count - minimum):
        near = np.flatnonzero(gaps[start, start + minimum:] <= ENDPOINT_GAP_BODY_RATIO * scale)
        for stop in (near + start + minimum).tolist():
            if _closable(points, track, support, start, stop, fps, scale):
                excursion = np.linalg.norm(np.ptp(features[start:stop], axis=0), axis=-1)
                found.append((_score(points, velocity, start, stop, fps, scale), start, stop,
                              _endpoint_gap(points, start, stop), excursion))
    return _best_distinct(sorted(found, key=lambda c: c[:3]), max_candidates, scale)


def restart_mismatch(points, start, stop):
    """How far looping [start, stop) is from continuing its own motion: the worst joint's step change at the
    restart, so both the pose and the velocity of the two ends count."""
    window = points[start:stop]
    pace = 0.5 * (window[1] - window[0] + window[-1] - window[-2])
    return float(np.linalg.norm(window[0] - window[-1] - pace, axis=-1).max())


def matched_repetition(points, names, fps, *, phase=None) -> Cycle | None:
    """The full-travel repetition that restarts most smoothly, or None when none keeps the range."""
    smooth = gaussian_filter1d(points, max(0.5, fps * 0.04), axis=0)
    return closest_repetition(points, names, fps, phase=phase,
                              mismatch=lambda start, stop: restart_mismatch(smooth, start, stop))


def closest_repetition(points, names, fps, *, phase=None, defining=None, mismatch=None) -> Cycle | None:
    """The full-travel repetition whose endpoints agree best, for a clip where no interval closes.

    Source joints are too noisy to pass the seam gates in every clip, but a window padded with idle or
    partial motion can never close: cut to matching endpoints and let the fit and its gates own the seam.
    ``defining`` marks the joints (in ``names`` order) whose range a repetition must reproduce; all by default.
    """
    count = len(points)
    minimum = max(6, round(fps * MIN_CYCLE_SECONDS))
    if count <= minimum or not np.isfinite(points).all():
        return None
    track, features = phase_track(points, names, fps, phase)
    travel = np.linalg.norm(np.subtract(*np.percentile(features, (98, 2), axis=0)), axis=-1)
    if defining is not None and phase is None:  # features are the root's path, then each joint around the root
        moving = range_joints(np.where(np.r_[defining[0], defining], travel, 0.0), body_scale(points, names))
    else:
        moving = range_joints(travel, body_scale(points, names))
    if not moving.any():
        return None
    if mismatch is None:
        gaps = _endpoint_gaps(points).tolist()

        def mismatch(start, stop):
            return gaps[start][stop]
    pairs = sorted((mismatch(start, stop), -(stop - start), start, stop)
                   for start in range(count - minimum) for stop in range(start + minimum, count + 1))
    for _, _, start, stop in pairs:
        closing = track[stop:stop + 1] if stop < count else track[start:start + 1]
        if (np.all(np.linalg.norm(np.ptp(features[start:stop], axis=0), axis=-1)[moving]
                   >= RANGE_RETENTION * travel[moving])
                and is_single_repetition(np.concatenate([track[start:stop], closing]))):
            score = _score(points, smoothed_velocity(points, fps), start, stop, fps, body_scale(points, names))
            return Cycle(start, stop, float(score), _endpoint_gap(points, start, stop))
    return None


def range_joints(travel, scale):
    """Joints whose travel a repetition must reproduce, judged against the dominant excursion.

    A joint that only follows along (or jitters) varies from repetition to repetition; requiring its own
    range would reject repetitions whose driving joints go all the way.
    """
    return (travel > 0.1 * scale) & (travel >= DOMINANT * travel.max())


def covering_cycles(points, names, fps, cycles, *, phase=None):
    """Cycles that travel as far as the clip does (trimmed of spikes).

    ``propose_cycles`` compares closable intervals only, so when no whole repetition closes it offers a
    bounce inside one. Generation must not mistake that for the repetition.
    """
    _, features = phase_track(points, names, fps, phase)
    travel = np.linalg.norm(np.subtract(*np.percentile(features, (98, 2), axis=0)), axis=-1)
    moving = range_joints(travel, body_scale(points, names))
    return [c for c in cycles
            if np.all(np.linalg.norm(np.ptp(features[c.start:c.stop], axis=0), axis=-1)[moving]
                      >= RANGE_RETENTION * travel[moving])]


def _overlaps(start, stop, other: Cycle):
    shared = max(0, min(stop, other.stop) - max(start, other.start))
    return shared / min(stop - start, other.stop - other.start) >= DUPLICATE_OVERLAP


def _best_distinct(found, max_candidates, scale):
    """Keep candidates preserving one repetition's full excursion and not near-duplicating a better one."""
    if not found:
        return []
    widest = np.max([c[4] for c in found], axis=0)
    moving = range_joints(widest, scale)
    accepted = []
    for score, start, stop, gap, excursion in found:
        full = not np.any(excursion[moving] < RANGE_RETENTION * widest[moving])
        if full and not any(_overlaps(start, stop, c) for c in accepted):
            accepted.append(Cycle(start, stop, float(score), gap))
    return accepted[:max_candidates]


SEAM_CHOICES = 12  # rest frames tried on each side of a left+right pair


def _rest_choices(first, stop):
    return sorted(set(np.linspace(first, stop, min(SEAM_CHOICES, stop - first + 1)).astype(int).tolist()))


def propose_alternating_cycles(points, names, fps, *, max_candidates=5):
    """Ranked loops holding one excursion of each side, cut in the rest before and after the pair.

    Seam gates match single repetitions: support joints decide closability, the hands are free. When no cut
    passes them, the best-matching one is returned and the fit and its gates own the seam, as for
    ``closest_repetition``.
    """
    if len(points) < 6 or not np.isfinite(points).all():
        return []
    report = analyse(points, names)
    if report.problem:
        return []
    scale, velocity = body_scale(points, names), smoothed_velocity(points, fps)
    ordered = sorted((first, stop, side) for side, found in enumerate(report.episodes) for first, stop in found)
    support = [i for i, n in enumerate(names) if n == ROOT or n.endswith(SUPPORT_SUFFIXES)]

    def closable(start, stop):
        window = points[start:stop][:, support]
        velocity_at = smoothed_velocity(window, fps)
        return (_endpoint_gap(points, start, stop) <= ENDPOINT_GAP_BODY_RATIO * scale
                and seam_wrap_ratio(window, fps, scale) <= MAX_SUPPORT_WRAP_RATIO
                and np.linalg.norm(velocity_at[0] - velocity_at[-1], axis=-1).max()
                <= 2 * VELOCITY_JUMP_BODY_RATIO * scale)

    accepted, closest = [], []
    for i in range(len(ordered) - 1):
        (begin, _, first_side), (_, end, second_side) = ordered[i], ordered[i + 1]
        if first_side == second_side:
            continue
        lower = ordered[i - 1][1] if i else 0
        upper = ordered[i + 2][0] if i + 2 < len(ordered) else len(points)
        if begin <= lower or end >= upper:
            continue  # the clip opens or closes mid-excursion: there is no rest to cut in
        cuts = [(float(_score(points, velocity, start, stop, fps, scale)), start, stop)
                for start in _rest_choices(lower, begin - 1) for stop in _rest_choices(end + 1, upper)
                if not loop_problem(points[start:stop], names)]
        options = [cut for cut in cuts if closable(*cut[1:])]
        if options:
            score, start, stop = min(options)
            accepted.append(Cycle(start, stop, score, _endpoint_gap(points, start, stop)))
        elif cuts:
            _, score, start, stop = min((_endpoint_gap(points, a, b), c, a, b) for c, a, b in cuts)
            closest.append(Cycle(start, stop, score, _endpoint_gap(points, start, stop)))
    return sorted(accepted or closest, key=lambda c: c.score)[:max_candidates]
