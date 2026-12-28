"""Measure declared technique independently of the bilateral target producer."""
from __future__ import annotations

import numpy as np

from ..contracts import Check, Execution, hips_tilted
from .kinematics import triple_angles
from .policy import BODY_LINE_MAX_DEGREES, RIG_CONSISTENCY_METERS


def mirror_errors(points, names, policy: Execution, source=None):
    """Metres from the reflected partner, measured in the current torso or limb plane.

    ``source`` (the observed pose) decides whether pairs must also be level with the ground.
    """
    level = source is None or not hips_tilted(source, names)
    def joint(name):
        return points[:, names.index(name)]

    def plane(anchor):
        left, right = joint("left_" + anchor), joint("right_" + anchor)
        width = np.linalg.norm(right - left, axis=1, keepdims=True)
        if np.any(width < 1e-9):
            raise ValueError("unobservable bilateral axis")
        return (left + right) * .5, (right - left) / width

    def displacement(x):
        return np.sum((x - centre) * axis, axis=1, keepdims=True) * axis

    errors = {}
    if policy.torso == "sagittal":
        centre, axis = plane("hip")
        for part in ("pelvis", "spine1", "spine2", "spine3", "neck"):
            errors[part] = np.linalg.norm(displacement(joint(part)), axis=1)
        if policy.head is None and policy.arms == policy.legs == "mirrored":
            # A sagittal nod is free. Only the lateral component of the neck-to-head bone is constrained.
            errors["head"] = np.abs(np.sum((joint("head") - joint("neck")) * axis, axis=1))
        for part in ("hip", "collar", "shoulder"):
            left, right = joint("left_" + part), joint("right_" + part)
            errors[part] = np.linalg.norm(left - 2 * displacement(left) - right, axis=1)
            if level:
                errors[part + "Level"] = np.abs(left[:, 1] - right[:, 1])
    for mode, anchor, parts in ((policy.arms, "shoulder", ("elbow", "wrist", "hand")),
                                (policy.legs, "hip", ("knee", "ankle", "foot"))):
        if mode == "mirrored":
            centre, axis = plane(anchor)
            for part in parts:
                left, right = joint("left_" + part), joint("right_" + part)
                errors[part] = np.linalg.norm(left - 2 * displacement(left) - right, axis=1)
    return errors


def technique_checks(points, names, policy, source=None):
    errors = mirror_errors(points, names, policy, source)
    return tuple(Check("technique:" + name, bool(np.max(row) <= RIG_CONSISTENCY_METERS),
                       float(np.max(row)), RIG_CONSISTENCY_METERS, "validate.technique")
                 for name, row in errors.items())


def body_line_check(points, names):
    """The largest hip bend between knees, hips and shoulders, for a movement declared to keep them in line."""
    knee, hip, shoulder = (points[:, [names.index(f"{side}_{part}") for side in ("left", "right")]].mean(axis=1)
                           for part in ("knee", "hip", "shoulder"))
    thigh, trunk = hip - knee, shoulder - hip
    cosine = np.sum(thigh * trunk, axis=1) / (np.linalg.norm(thigh, axis=1) * np.linalg.norm(trunk, axis=1))
    worst = float(np.degrees(np.arccos(np.clip(cosine, -1.0, 1.0))).max())
    return Check("technique:bodyLine", worst <= BODY_LINE_MAX_DEGREES, worst, BODY_LINE_MAX_DEGREES,
                 "validate.technique")


def phase_metrics(points, names, policy):
    """Per-side extrema, phase timing and wrist steps for review. Keep both sides even when mirrored."""
    result = {}
    for side in ("left", "right"):
        hip, knee, ankle, shoulder, elbow, wrist = [
            names.index(side + "_" + part) for part in ("hip", "knee", "ankle", "shoulder", "elbow", "wrist")]
        angles = triple_angles(points, [(hip, shoulder, elbow), (shoulder, elbow, wrist), (hip, knee, ankle)])
        result[side] = {part: dict(minDegrees=float(row.min()), maxDegrees=float(row.max()),
                                   minFrame=int(row.argmin()), maxFrame=int(row.argmax()))
                        for part, row in zip(("shoulder", "elbow", "knee"), angles.T)}
        result[side]["wristWrapMeters"] = float(np.linalg.norm(points[0, wrist] - points[-1, wrist]))
    errors = mirror_errors(points, names, policy)
    result["maxAlignmentErrorMeters"] = {name: float(row.max()) for name, row in errors.items()}
    return result
