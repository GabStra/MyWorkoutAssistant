"""Knee bounds, bend transport and rigid leg candidates for contact preparation and solving."""
from __future__ import annotations

import numpy as np


# Proposal resolution, not an anatomical range. Search the geometric domain;
# contact, rigid lengths, source knee articulation and temporal cost choose the
# pose. Final source/anatomy validation remains responsible for acceptance.
ANKLE_PROPOSAL_STEP_DEGREES = 1.0


def ankle_proposal_angles():
    return np.deg2rad(np.arange(0.0, 180.0 + ANKLE_PROPOSAL_STEP_DEGREES,
                               ANKLE_PROPOSAL_STEP_DEGREES))


KNEE_ARTICULATION_TOLERANCE_RADIANS = np.deg2rad(1.0)
# Rear shoe ring: 1.02 * 1.15 times ankle-to-toe length from the toe.
HEEL_BEHIND_ANKLE_RATIO = 1.02 * 1.15 - 1.0


def _unit(vectors: np.ndarray) -> np.ndarray:
    return vectors / np.maximum(np.linalg.norm(vectors, axis=-1, keepdims=True), 1e-10)


def _knee_angles(hips, knees, ankles):
    return np.arccos(np.clip(np.sum(
        _unit(hips - knees) * _unit(ankles - knees), axis=-1,
    ), -1, 1))


def _source_knee_poles(hips, knees, ankles):
    """Use the observed bend, excluding the thigh's axial component.

    Projecting the whole thigh onto a changed target axis can reverse its
    apparent bend even when the source knee never changes hinge branch.
    """
    axis = _unit(ankles - hips)
    thigh = knees - hips
    return _unit(thigh - axis * np.sum(thigh * axis, axis=-1, keepdims=True))


def _transport_knee_poles(poles, source_axes, target_axes):
    """Carry the bend plane with the leg instead of projecting across it."""
    source_axes, target_axes = _unit(source_axes), _unit(target_axes)
    cross = np.cross(source_axes, target_axes)
    sine = np.linalg.norm(cross, axis=-1, keepdims=True)
    cosine = np.clip(np.sum(source_axes * target_axes, axis=-1, keepdims=True), -1., 1.)
    axis = cross / np.maximum(sine, 1e-10)
    rotated = (poles * cosine + np.cross(axis, poles) * sine
               + axis * np.sum(axis * poles, axis=-1, keepdims=True) * (1 - cosine))
    # At antipodal axes the bend itself defines the half-turn axis.
    return np.where(sine > 1e-8, rotated, poles)


def _contact_knee_bounds(hips, knees, ankles, source_bounds=None):
    reference = _knee_angles(hips, knees, ankles)
    low = np.maximum(0., reference - KNEE_ARTICULATION_TOLERANCE_RADIANS)
    high = np.minimum(np.pi, reference + KNEE_ARTICULATION_TOLERANCE_RADIANS)
    if source_bounds is not None:
        original = np.asarray(source_bounds)
        # An intermediate bake is a proposal, not a second source of truth.
        # Enforcing another one-degree band around it can exclude repairs
        # that satisfy the original source policy and every physical contact.
        low = np.maximum(0., original[:, 0])
        high = np.minimum(np.pi, original[:, 1])
    return low, high


def _leg_candidates(
    hip: np.ndarray,
    toes: np.ndarray,
    headings: np.ndarray,
    ankle_angles: np.ndarray,
    knee_branches: np.ndarray,
    thigh_length: float,
    shin_length: float,
    foot_length: float,
    knee_poles: np.ndarray | None = None,
    source_axes: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    # Combine shin + rigid foot into an effective knee-to-toe link. Its
    # length follows from the *relative* ankle angle (law of cosines).
    # Two-bone IK then reaches the toe directly, after which the ankle is
    # recovered analytically. No orientation bound refers to world axes.
    effective_length = np.sqrt(
        shin_length**2 + foot_length**2
        - 2 * shin_length * foot_length * np.cos(ankle_angles)
    )
    reach = toes - hip
    distances = np.linalg.norm(reach, axis=-1)
    direction = _unit(reach)
    reachable = (distances > 1e-8) & (distances >= np.abs(thigh_length - effective_length) - 1e-8) & (
        distances <= thigh_length + effective_length + 1e-8
    )
    along = (thigh_length**2 - effective_length**2 + distances**2) / np.maximum(2 * distances, 1e-8)
    height = np.sqrt(np.maximum(0, thigh_length**2 - along**2))
    poles = headings if knee_poles is None else knee_poles
    if source_axes is not None:
        poles = _transport_knee_poles(poles, source_axes, direction)
    fallback_pole = poles - direction * np.sum(poles * direction, axis=-1, keepdims=True)
    bend = _unit(fallback_pole)
    knees = hip + direction * along[..., None] + bend * (height * knee_branches)[..., None]
    normal = _unit(np.cross(poles, direction))
    knee_to_toe = _unit(toes - knees)
    offset_angle = np.arctan2(
        foot_length * np.sin(ankle_angles),
        shin_length - foot_length * np.cos(ankle_angles),
    )
    shin_down = (
        knee_to_toe * np.cos(offset_angle)[..., None]
        + np.cross(normal, knee_to_toe) * np.sin(offset_angle)[..., None]
    )
    ankles = knees + shin_length * shin_down
    foot_vectors = toes - ankles
    # Reject the mirrored knee hinge as part of candidate construction.
    actual_axis = _unit(ankles - hip)
    knee_bend = (knees - hip) - actual_axis * np.sum((knees - hip) * actual_axis, axis=-1, keepdims=True)
    valid = reachable & (np.sum(knee_bend * poles, axis=-1) >= -1e-6)
    # A collapsed heading/pole can otherwise return shortened segments while
    # still satisfying the reach test. Such a construction is not rigid IK.
    valid &= np.isclose(np.linalg.norm(ankles - knees, axis=-1), shin_length,
                        rtol=1e-6, atol=1e-8)
    valid &= np.isclose(np.linalg.norm(foot_vectors, axis=-1), abs(foot_length),
                        rtol=1e-6, atol=1e-8)
    return knees, ankles, foot_vectors, valid


def _flat_leg_pose(hips, targets, headings, thigh_length, shin_length, foot_length, knee_poles=None, source_axes=None):
    ankles = targets - headings * foot_length
    reach = ankles - hips
    distance = np.linalg.norm(reach, axis=-1)
    direction = _unit(reach)
    poles = headings if knee_poles is None else knee_poles
    if source_axes is not None:
        poles = _transport_knee_poles(poles, source_axes, direction)
    bend = _unit(poles - direction * np.sum(poles * direction, axis=-1, keepdims=True))
    along = (thigh_length**2 - shin_length**2 + distance**2) / np.maximum(2 * distance, 1e-8)
    height = np.sqrt(np.maximum(0, thigh_length**2 - along**2))
    knees = hips + direction * along[..., None] + bend * height[..., None]
    angle = np.arccos(np.clip(np.sum(_unit(knees - ankles) * headings, axis=-1), -1, 1))
    return knees, ankles, angle, distance
