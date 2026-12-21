"""Closed-chain leg constraints for planted feet.

A planted shoe contact point fixes the distance from the ankle to its target (rigid shoe offset);
the fixed hip limits the ankle to a spherical shell between the shortest and longest two-bone reach.
Their intersection is the exact set of contact-feasible ankles. ``reachable_ankle`` returns the one
nearest the incoming ankle, so the supplied articulation is preserved.
"""
from __future__ import annotations

import numpy as np

from exercise_motion_v2.contracts import LegChain

from .geometry import joint_index
from .ground import FootClearance

REACH_MARGIN_M = 0.002
EPS = 1e-9


def _unit_or(v: np.ndarray, fallback: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(v, axis=1, keepdims=True)
    return np.where(n > EPS, v / np.maximum(n, EPS), fallback)


def reach_bounds(distance, radius, thigh, shin, margin=REACH_MARGIN_M):
    """(lower, upper) ankle-to-hip distances compatible with both spheres and the leg's reach."""
    lower = np.maximum(abs(thigh - shin) + margin, np.abs(distance - radius) + 1e-6)
    upper = np.minimum(thigh + shin - margin, distance + radius - 1e-6)
    return lower, upper


def reachable_ankle(hip, ankle, target, radius, thigh, shin, margin=REACH_MARGIN_M) -> np.ndarray:
    """Ankle nearest to ``ankle`` on the hip reach shell and the target sphere. Raises if infeasible."""
    reach = target - hip
    distance = np.linalg.norm(reach, axis=1)
    if np.any(distance <= EPS) or np.any(radius <= EPS) or thigh <= EPS or shin <= EPS:
        raise ValueError("point contact reach geometry is undefined")
    lower, upper = reach_bounds(distance, radius, thigh, shin, margin)
    if np.any(lower >= upper):
        raise ValueError("point contact target is outside the fixed-hip reach")
    solved = np.clip(np.linalg.norm(ankle - hip, axis=1), lower, upper)
    along = (solved ** 2 - radius ** 2 + distance ** 2) / (2. * distance)
    height = np.sqrt(np.maximum(solved ** 2 - along ** 2, 0.))
    axis = reach / distance[:, None]
    centre = hip + along[:, None] * axis
    off = ankle - centre
    perpendicular = off - axis * np.sum(off * axis, axis=1, keepdims=True)
    fallback = _unit_or(np.cross(axis, [1., 0., 0.]), _unit_or(np.cross(axis, [0., 0., 1.]), axis))
    return centre + height[:, None] * _unit_or(perpendicular, fallback)


def contact_points(vertices: np.ndarray) -> np.ndarray:
    """(T,3) lowest shoe vertex per frame."""
    low = vertices[:, :, 1].argmin(axis=1)
    return vertices[np.arange(len(vertices)), low]


def build_chain(points: np.ndarray, names, foot: FootClearance, floor_y: float) -> LegChain:
    ix = joint_index(names)
    side = foot.side
    hip, knee, ankle = (points[:, ix[f"{side}_{j}"]] for j in ("hip", "knee", "ankle"))
    contact = contact_points(foot.vertices)
    target = contact.copy()
    target[:, 1] = floor_y
    return LegChain(side, hip, target, np.linalg.norm(ankle - contact, axis=1),
                    float(np.median(np.linalg.norm(hip - knee, axis=1))),
                    float(np.median(np.linalg.norm(knee - ankle, axis=1))), foot.in_contact)
