"""Measure leg orientation and blend rigid leg trajectories."""
from __future__ import annotations

import numpy as np

from ...leg_geometry import _knee_angles, _unit


def _leg_orientation(poses):
    axis = _unit(poses[:, 2] - poses[:, 0])
    bend = poses[:, 1] - poses[:, 0]
    bend -= axis * np.sum(bend * axis, axis=1, keepdims=True)
    degenerate = np.linalg.norm(bend, axis=1) < 1e-8
    # A straight knee has no bend plane. Use the foot direction only there.
    foot = poses[:, 3] - poses[:, 2]
    foot -= axis * np.sum(foot * axis, axis=1, keepdims=True)
    bend[degenerate] = foot[degenerate]
    degenerate = np.linalg.norm(bend, axis=1) < 1e-8
    basis = np.eye(3)[np.argmin(np.abs(axis), axis=1)]
    fallback = basis - axis * np.sum(basis * axis, axis=1, keepdims=True)
    bend[degenerate] = fallback[degenerate]
    bend = _unit(bend)
    return np.stack([bend, _unit(np.cross(axis, bend)), axis], axis=-1)


def blend_contact_transition_rotations(original, corrected, supported, fps, knee_bounds=None):
    """Ease an IK correction through free frames using rigid segment rotations.

    Contact targets remain exact. Interpolating joint positions would shorten
    bones; filtering the already anchored track would reintroduce sliding.
    Only the correction is blended, preserving the underlying free motion.
    """
    from scipy.spatial.transform import Rotation

    result = corrected.copy()
    contact_indexes = np.flatnonzero(supported)
    if not len(contact_indexes):
        return result
    # Contact entry/exit delimit the available swing interval. A fixed 150 ms
    # blend can compress a large correction into three frames regardless of
    # how much free motion preceded it. Fit the correction across
    # observed constraints; unobserved clip edges are not zero corrections.
    boundaries = np.unique(np.r_[0, contact_indexes, len(original) - 1])
    free_indexes = np.flatnonzero(~supported)
    original_orientation = _leg_orientation(original)
    corrected_orientation = _leg_orientation(corrected)
    leg_rotations = Rotation.from_matrix(corrected_orientation @ original_orientation.transpose(0, 2, 1)).as_rotvec()
    foot_rotations = np.zeros_like(leg_rotations)
    for boundary in contact_indexes:
        a = _unit(original[boundary, 3] - original[boundary, 2])
        b = _unit(corrected[boundary, 3] - corrected[boundary, 2])
        cross = np.cross(a, b)
        sine = np.linalg.norm(cross)
        if sine > 1e-8:
            foot_rotations[boundary] = cross / sine * np.arctan2(sine, np.dot(a, b))
    original_angles = _knee_angles(original[:, 0], original[:, 1], original[:, 2])
    corrected_angles = _knee_angles(corrected[:, 0], corrected[:, 1], corrected[:, 2])
    corrections = np.column_stack([leg_rotations, foot_rotations, corrected_angles - original_angles])
    corrections[~supported] = 0.
    for index in free_indexes:
        insertion = min(len(boundaries) - 1, np.searchsorted(boundaries, index, side="right"))
        before, after = boundaries[insertion - 1:insertion + 1]
        before_slope = (corrections[before] - corrections[before - 1]
                        if before > 0 and supported[before] and supported[before - 1]
                        else np.zeros(7))
        after_slope = (corrections[after + 1] - corrections[after]
                       if after + 1 < len(original) and supported[after] and supported[after + 1]
                       else np.zeros(7))
        if not supported[before] or not supported[after]:
            # An unobserved clip edge is not a contact target. Relax the
            # correction in physical time, independently of where a file was
            # cut, matching velocity at the only observed boundary.
            anchor = after if not supported[before] else before
            elapsed = abs(index - anchor)
            slope = -after_slope if anchor == after else before_slope
            rate = 1. / max(fps * .30, 1.)
            correction = (corrections[anchor] + (slope + rate * corrections[anchor]) * elapsed) * np.exp(-rate * elapsed)
        else:
            alpha = (index - before) / (after - before)
            span = after - before
            correction = ((2 * alpha**3 - 3 * alpha**2 + 1) * corrections[before]
                          + (alpha**3 - 2 * alpha**2 + alpha) * span * before_slope
                          + (-2 * alpha**3 + 3 * alpha**2) * corrections[after]
                          + (alpha**3 - alpha**2) * span * after_slope)
        orientation = Rotation.from_rotvec(correction[:3]).as_matrix() @ original_orientation[index]
        angle = original_angles[index]
        if knee_bounds is not None:
            angle = np.clip(angle + correction[6], knee_bounds[0][index], knee_bounds[1][index])
        thigh, shin = np.linalg.norm(np.diff(original[index, :3], axis=0), axis=1)
        distance = np.sqrt(max(1e-16, thigh**2 + shin**2 - 2 * thigh * shin * np.cos(angle)))
        along = (thigh**2 - shin**2 + distance**2) / (2 * distance)
        height = np.sqrt(max(0., thigh**2 - along**2))
        result[index, 1] = result[index, 0] + orientation[:, 2] * along + orientation[:, 0] * height
        result[index, 2] = result[index, 0] + orientation[:, 2] * distance
        result[index, 3] = result[index, 2] + Rotation.from_rotvec(correction[3:6]).apply(original[index, 3] - original[index, 2])
    return result


def source_knee_angle_bounds(clip, *, envelope_tolerance_degrees, phase_tolerance_degrees):
    bounds = {}
    for side in ("left", "right"):
        names = [f"{side}_{part}" for part in ("hip", "knee", "ankle")]
        if any(any(name not in frame.joints for name in names) for frame in clip.frames):
            continue
        angles = _knee_angles(*[np.array([frame.joints[name] for frame in clip.frames]) for name in names])
        envelope = np.deg2rad(envelope_tolerance_degrees)
        phase = np.deg2rad(phase_tolerance_degrees)
        bounds[side] = np.column_stack([
            np.maximum(angles - phase, angles.min() - envelope),
            np.minimum(angles + phase, angles.max() + envelope),
        ]).tolist()
    return bounds


def _smooth_track(values: np.ndarray, fps: float, fixed: np.ndarray | None = None) -> np.ndarray:
    """Fit a continuous trajectory while exactly retaining measured contacts."""
    count = len(values)
    if count < 3:
        return values.copy()
    second_difference = np.diff(np.eye(count), n=2, axis=0)
    strength = (max(fps, 1.0) * 0.10) ** 4
    system = np.eye(count) + strength * second_difference.T @ second_difference
    fixed = np.zeros(count, dtype=bool) if fixed is None else fixed
    free = ~fixed
    result = values.copy()
    rhs = values[free] - system[np.ix_(free, fixed)] @ values[fixed]
    result[free] = np.linalg.solve(system[np.ix_(free, free)], rhs)
    return result
