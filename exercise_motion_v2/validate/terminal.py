"""Terminal kinematic plausibility: no angle snaps, bone stretch or isolated joint spikes. Pure numpy."""
from __future__ import annotations

from typing import Any, Mapping

import numpy as np

from ..contracts import Artifact, Check
from . import kinematics, policy

OWNER = "validate.terminal"


def _body_height(joints: np.ndarray) -> float:
    # Span across all axes, as legacy measured it: height off the ground alone shrinks a lying body to a third.
    return max(0.01, float(np.median(np.linalg.norm(np.ptp(joints, axis=1), axis=-1))))


def angle_step_check(art: Artifact) -> Check:
    """Largest frame-to-frame elbow/knee angle change, degrees."""
    hinges = [t for t in kinematics.joint_triples(art.parents)
              if any(k in art.names[t[1]] for k in ("elbow", "knee"))]
    angles = kinematics.triple_angles(art.joints, hinges)
    value = float(np.abs(np.diff(angles, axis=0)).max()) if len(hinges) and len(angles) > 1 else 0.0
    return Check("terminal:angle_step", value <= policy.ANGLE_STEP_MAX_DEGREES, value, policy.ANGLE_STEP_MAX_DEGREES, OWNER)


def bone_stretch_check(art: Artifact) -> Check:
    """Bone length variation relative to the bone and to body height; severe only when both limits break."""
    lengths = np.array(list(kinematics.bone_lengths(art.joints, art.parents).values()))
    spread = np.ptp(lengths, axis=1)
    by_bone = spread / np.maximum(lengths.mean(axis=1), 1e-9)
    by_body = spread / _body_height(art.joints)
    severe = bool(np.any((by_bone > policy.BONE_LENGTH_VARIATION_RATIO) & (by_body > policy.BONE_LENGTH_VARIATION_BODY_RATIO)))
    return Check("terminal:bone_stretch", not severe, float(by_body.max()), policy.BONE_LENGTH_VARIATION_BODY_RATIO, OWNER)


def _abruptness(velocity: np.ndarray) -> np.ndarray:
    """How far each step departs from its neighbouring steps (the first and last have one neighbour), metres."""
    if len(velocity) < 2:
        return np.linalg.norm(velocity, axis=-1)
    residual = np.empty_like(velocity)
    residual[1:-1] = velocity[1:-1] - 0.5 * (velocity[:-2] + velocity[2:])
    residual[0], residual[-1] = velocity[0] - velocity[1], velocity[-1] - velocity[-2]
    return np.linalg.norm(residual, axis=-1)


def distal_step_check(art: Artifact) -> Check:
    """A joint step is severe only if it is large against the body and that joint's typical step, and abrupt.

    A fast but smooth lift beside a slow lowering is large against the median step without being a jump.
    """
    velocity = np.diff(art.joints, axis=0)
    steps = np.linalg.norm(velocity, axis=-1)
    height = _body_height(art.joints)
    by_body = steps / height
    by_typical = steps / np.maximum(np.median(steps, axis=0), 1e-9)
    change = _abruptness(velocity) / height * max(1.0, art.fps / 30.0) ** 3
    severe = ((by_body > policy.DISTAL_STEP_BODY_RATIO) & (by_typical > policy.DISTAL_STEP_RATIO)
              & (change > policy.DISTAL_STEP_CHANGE_BODY_RATIO))
    return Check("terminal:distal_step", not severe.any(), float(by_body.max()), policy.DISTAL_STEP_BODY_RATIO, OWNER)


def lineage_check(art: Artifact) -> Check:
    """The candidate is a finite, time-ordered cycle or clip with at least two frames."""
    ok = len(art.joints) >= policy.MIN_FRAMES and bool(np.isfinite(art.joints).all()) and art.fps > 0
    return Check("terminal:well_formed", ok, float(len(art.joints)), float(policy.MIN_FRAMES), OWNER)


def terminal_kinematic_checks(art: Artifact) -> list[Check]:
    if not lineage_check(art).passed:
        return [lineage_check(art)]
    return [lineage_check(art), angle_step_check(art), bone_stretch_check(art), distal_step_check(art)]


def source_loop_check(reference: np.ndarray) -> Check:
    """A generator closes every loop, so only the source can show that the cut never came back to its start
    (half a repetition): its last and first poses must be within the severe seam bound."""
    ratio = float(np.linalg.norm(reference[0] - reference[-1], axis=-1).max()) / _body_height(reference)
    limit = policy.SEAM_ENDPOINT_SEVERE_BODY_RATIO
    return Check("source_loop_endpoint", ratio <= limit, ratio, limit, OWNER)


def seam_checks(art: Artifact, seam: Mapping[str, Any] | None) -> list[Check]:
    """Wrap-seam severity from render.sampler.seam_metrics numbers; required for cyclic candidates only."""
    if not art.cyclic:
        return []
    if seam is None:
        return [Check("missing:seam", False, 0.0, 1.0, OWNER)]
    ratio = seam["endpointMaxDistance"] / _body_height(art.joints)
    # a step that is both large on the body and unlike the clip's own steps is a visible jump
    jump = ratio > policy.SEAM_STEP_BODY_RATIO and seam["seamToMedianStepRatio"] > policy.SEAM_STEP_RATIO
    limit = policy.SEAM_STEP_BODY_RATIO if jump else policy.SEAM_ENDPOINT_SEVERE_BODY_RATIO
    return [Check("terminal:loop_endpoint", ratio <= limit, float(ratio), limit, OWNER)]


def seam_known_gaps(art: Artifact, seam: Mapping[str, Any] | None) -> tuple[str, ...]:
    """What the loop tolerates but must show: a change of speed at the restart, and a large seam step."""
    if not art.cyclic:
        return ()
    points = art.joints
    # The restart is judged against the speed beside it, and against the sharpest change inside the cycle.
    pace = 0.5 * (points[1] - points[0] + points[-1] - points[-2])
    at_seam = np.linalg.norm(points[0] - points[-1] - pace, axis=-1)
    inside = np.linalg.norm(np.diff(points, 2, axis=0), axis=-1).max(axis=0, initial=0.0)
    hitch = float(np.max(at_seam - inside))
    gaps = (f"loop_restart_hitch:{100 * hitch:.1f}cm",) if hitch > policy.SEAM_HITCH_VISIBLE_M else ()
    if seam is None:
        return gaps
    ratio = seam["endpointMaxDistance"] / _body_height(art.joints)
    if seam["seamToMedianStepRatio"] > policy.SEAM_STEP_RATIO and ratio > policy.SEAM_STEP_BODY_RATIO:
        return (*gaps, f"loop_bridge_step:{seam['endpointJoint']}:{seam['endpointMaxDistance'] * 1000:.2f}mm:"
                       f"{seam['seamToMedianStepRatio']:.2f}x_median_step")
    return gaps
