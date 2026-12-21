"""Fit-owned acceptance measures: trajectoryFit, rootTravel, settling, motionDiscontinuity.

Definitions and limits are ported from the legacy controlled-motion validation
(``trajectory_fit_evidence``, root travel preservation, ``weighted_settling_speed`` and
``track_discontinuity_metrics``). Each Measure passes iff ``value <= limit``. Pure functions of arrays.
"""
from __future__ import annotations

import numpy as np
from scipy.interpolate import PchipInterpolator

from exercise_motion_v2.contracts import FitResult, Measure, PoseTrack
from exercise_motion_v2.fit.body import body_scale, hold_weights, settling_speed

OWNER = "fit"
TRAJECTORY_LIMIT_BODY_RATIO = 0.025
ROOT_TRAVEL_TOLERANCE_M = 0.001
ROOT_TRAVEL_MIN_PRESERVED = 0.9
ROOT_TRAVEL_SMALL_BODY_RATIO = 0.05
SETTLING_GROWTH, SETTLING_FLOOR = 1.1, 0.003
DISCONTINUITY_SUFFIXES = ("elbow", "wrist", "hand", "ankle", "foot")
STEP_LIMIT, COORDINATED_STEP_LIMIT, CHANGE_LIMIT = 0.03, 0.12, 0.01
INTRODUCED_RATIO, INTRODUCED_FLOOR, VECTOR_RATIO, VECTOR_FLOOR = 1 / 3, 0.003, 1.4, 0.015


def _pinned_mask(fit: FitResult, names, frames: int) -> np.ndarray:
    pinned = np.zeros((frames, len(names)), dtype=bool)
    for c in fit.contacts:
        pinned[c.start:c.end + 1, names.index(c.joint)] = True
    return pinned


def trajectory_fit_measure(fit: FitResult, target, names, anchored: bool) -> Measure:
    """Anchored: worst of root-displacement and free-joint relative RMS (placement gauge removed);
    otherwise absolute XYZ RMS. Limit 2.5% of body scale."""
    root = names.index("pelvis") if "pelvis" in names else 0
    limit = TRAJECTORY_LIMIT_BODY_RATIO * body_scale(target, names)
    absolute = float(np.sqrt(np.mean((fit.joints - target) ** 2)))
    free = ~_pinned_mask(fit, names, len(target))
    free[:, root] = False
    if not (anchored and free.any()):
        return Measure("trajectoryFit", absolute, limit, OWNER)
    root_error = fit.joints[:, root] - target[:, root]
    root_rms = float(np.sqrt(np.mean((root_error - root_error.mean(axis=0)) ** 2)))
    relative = (fit.joints - fit.joints[:, root:root + 1]) - (target - target[:, root:root + 1])
    return Measure("trajectoryFit", max(root_rms, float(np.sqrt(np.mean(relative[free] ** 2)))), limit, OWNER)


def root_travel_measure(fit: FitResult, target, names) -> Measure:
    """Shortfall of the fitted root range below 90% of the target range (0 when the target barely travels)."""
    root = names.index("pelvis") if "pelvis" in names else 0
    wanted = float(np.linalg.norm(np.ptp(target[:, root], axis=0)))
    fitted = float(np.linalg.norm(np.ptp(fit.joints[:, root], axis=0)))
    small = wanted < ROOT_TRAVEL_SMALL_BODY_RATIO * body_scale(target, names)
    shortfall = 0.0 if small else max(0.0, ROOT_TRAVEL_MIN_PRESERVED * wanted - fitted)
    return Measure("rootTravel", shortfall, ROOT_TRAVEL_TOLERANCE_M, OWNER)


def settling_measure(fit: FitResult, target, names, fps) -> Measure:
    """Weighted settling speed of the fit must stay within 10% (floor 3 mm/s-equivalent) of the source's."""
    weights = hold_weights(target, names, fps)
    limit = max(settling_speed(target, names, fps, weights) * SETTLING_GROWTH, SETTLING_FLOOR)
    return Measure("settling", settling_speed(fit.joints, names, fps, weights), limit, OWNER)


def _on_metric_grid(points: np.ndarray, fps: float) -> np.ndarray:
    """Never coarser than 30 Hz: slower tracks are resampled with monotone PCHIP."""
    if fps >= 30.0:
        return points
    old = np.arange(len(points)) / fps
    return PchipInterpolator(old, points, axis=0)(np.arange(int(np.floor(old[-1] * 30 + 1e-8)) + 1) / 30.0)


def _coordinated(velocity, names, j) -> np.ndarray:
    """Frames where a mirrored/adjacent joint moves with joint ``j`` (a whole-limb motion, not a glitch)."""
    name, a = names[j], velocity[:, j]
    swapped = name.replace("left_", "right_", 1) if name.startswith("left_") else name.replace("right_", "left_", 1)
    partner = {"foot": "ankle", "ankle": "foot", "hand": "wrist", "wrist": "hand"}
    others = [swapped] + [name[:-len(k)] + v for k, v in partner.items() if name.endswith(k)]
    flags = np.zeros(len(a), dtype=bool)
    for other in (o for o in others if o != name and o in names):
        b = velocity[:, names.index(other)]
        lengths = np.linalg.norm(a, axis=-1) * np.linalg.norm(b, axis=-1)
        flags |= (np.sum(a * b, axis=-1) / np.maximum(lengths, 1e-12) > 0.8) & (np.linalg.norm(b, axis=-1) > 0.5 * np.linalg.norm(a, axis=-1))
    return flags


def _joint_candidates(j, names, velocity, residual, reference_residual, scale, rate) -> np.ndarray:
    steps = np.linalg.norm(velocity[1:-1, j], axis=-1) / scale * rate
    meters = np.linalg.norm(residual[:, j], axis=-1)
    changes = meters / scale * rate ** 3
    limits = np.where(_coordinated(velocity[1:-1], names, j), COORDINATED_STEP_LIMIT, STEP_LIMIT)
    found = (steps > limits) & (changes > CHANGE_LIMIT)
    ref = np.linalg.norm(reference_residual[:, j], axis=-1)
    vector_excess = np.linalg.norm(residual[:, j] - reference_residual[:, j], axis=-1)
    introduced = (changes > CHANGE_LIMIT) & (
        (meters - ref > np.maximum(ref * INTRODUCED_RATIO, INTRODUCED_FLOOR * scale))
        | (vector_excess > np.maximum(ref * VECTOR_RATIO, VECTOR_FLOOR * scale)))
    return found | introduced


def discontinuity_measure(fit: FitResult, target, names, fps) -> Measure:
    """Count of local velocity discontinuities (absolute, or introduced relative to the source clock)."""
    scale = float(np.median(np.linalg.norm(np.ptp(fit.joints, axis=1), axis=-1)))
    root = names.index("pelvis") if "pelvis" in names else 0
    rate = max(30.0, fps) / 30.0
    series = []
    for pts in (fit.joints, target):
        grid = _on_metric_grid(pts, fps)
        velocity = np.diff(grid - grid[:, root:root + 1], axis=0)
        series.append((velocity, velocity[1:-1] - 0.5 * (velocity[:-2] + velocity[2:])))
    (velocity, residual), (_, reference_residual) = series
    if len(velocity) < 3 or not np.isfinite(fit.joints).all():
        return Measure("motionDiscontinuity", float("inf"), 0.0, OWNER)
    count = sum(int(_joint_candidates(j, names, velocity, residual, reference_residual, max(scale, 1e-8), rate).sum())
                for j, n in enumerate(names) if n.endswith(DISCONTINUITY_SUFFIXES))
    return Measure("motionDiscontinuity", float(count), 0.0, OWNER)


def fit_gate_measures(pose: PoseTrack, fit: FitResult, target: np.ndarray) -> tuple[Measure, ...]:
    """The four fit-owned gates for ``fit`` against source ``target`` (T, J, 3) on ``pose``'s clock."""
    names = pose.joint_names
    fps = 1.0 / float(np.median(np.diff(pose.times_s))) if len(pose.times_s) > 1 else 30.0
    anchored = bool(fit.contacts) or bool(pose.observed_contact)
    return (trajectory_fit_measure(fit, target, names, anchored), root_travel_measure(fit, target, names),
            settling_measure(fit, target, names, fps), discontinuity_measure(fit, target, names, fps))
