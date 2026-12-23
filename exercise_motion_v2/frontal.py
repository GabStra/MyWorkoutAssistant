"""Frontal-plane prior for footage taken side-on.

One camera beside the body cannot see left or right, so the reconstruction's sideways positions are
guesses. Where they are unseen they come from anatomy: a standing leg works in the plane ahead of its
hip with the toes slightly out, and a loaded arm that hangs stays by the side, as far out as the weight
needs after the wrist has turned. Sagittal positions, which the camera does see, are kept.
"""
from __future__ import annotations

from dataclasses import replace

import numpy as np
from scipy.spatial.transform import Rotation

from .contacts import out_of_the_chest, two_bone
from .contracts import PoseTrack
from .physics.grip_selection import SPARE_M, select_grip

SIDE_ON_COSINE = .87     # the camera looks along the hip line to within 30 degrees
TOE_OUT_DEG = 7.
RESTING = .35            # an elbow or wrist this close to the floor, in upper-arm lengths, rests on it
STANDING = .8            # vertical share of hip->ankle for at least one leg
HANGING_DEG = 45.        # an arm that never leaves this cone below the shoulder is hanging
ABDUCTION_STEP_DEG = 2.
UP = np.array([0., 1., 0.])


def _unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)


def _legs(points, names, across, forward):
    out = points.copy()
    chains = [[names.index(f"{side}_{part}") for part in ("hip", "knee", "ankle", "foot")]
              for side in ("left", "right")]
    if max(np.median(-_unit(points[:, a] - points[:, h])[:, 1]) for h, _, a, _ in chains) <= STANDING:
        return out  # lying or seated: where the legs go is set by the support, not by standing anatomy
    for sign, (hip, knee, ankle, foot) in zip((-1., 1.), chains):
        root = points[:, hip]
        reach = points[:, ankle] - root
        flat = reach - (reach @ across)[:, None] * across
        end = root + _unit(flat) * np.linalg.norm(reach, axis=1, keepdims=True)
        hint = points[:, knee] - root
        hint = hint - (hint @ across)[:, None] * across
        upper = np.linalg.norm(points[:, knee] - root, axis=1)
        lower = np.linalg.norm(points[:, ankle] - points[:, knee], axis=1)
        out[:, knee] = two_bone(root, end, hint, float(np.median(upper)), float(np.median(lower)))
        out[:, ankle] = end
        sole = points[:, foot] - points[:, ankle]
        level = sole - sole[:, 1:2] * UP
        typical = np.median(level, axis=0)
        ahead = float(typical @ forward)
        if np.linalg.norm(typical) < .5 * np.median(np.linalg.norm(sole, axis=1)):
            ahead = float(np.median(reach @ forward))  # a near-upright sole: a foot behind rests on its toes
        turn = np.radians(TOE_OUT_DEG)
        heading = (1. if ahead >= 0 else -1.) * np.cos(turn) * forward + sign * np.sin(turn) * across
        out[:, foot] = end + np.linalg.norm(level, axis=1, keepdims=True) * heading + sole[:, 1:2] * UP
    return out


def _abducted(points, names, side, across, forward, degrees):
    """The arm turned about the body's forward axis until shoulder->wrist stands ``degrees`` out."""
    sign = -1. if side == "left" else 1.
    shoulder, *chain = (names.index(f"{side}_{part}") for part in ("shoulder", "elbow", "wrist", "hand")
                        if f"{side}_{part}" in names)
    reach = points[:, names.index(f"{side}_wrist")] - points[:, shoulder]
    now = np.arctan2(sign * (reach @ across), -reach[:, 1])
    # turning +angle about forward carries "down" toward -across
    turn = Rotation.from_rotvec((sign * (now - np.radians(degrees)))[:, None] * forward).as_matrix()
    out = points.copy()
    for joint in chain:
        out[:, joint] = points[:, shoulder] + np.einsum("tij,tj->ti", turn, points[:, joint] - points[:, shoulder])
    return out


def _arms(points, names, across, forward, sides, grip):
    hanging, seen = [], []
    for side in sides:
        reach = _unit(points[:, names.index(f"{side}_wrist")] - points[:, names.index(f"{side}_shoulder")])
        if np.percentile(np.degrees(np.arccos(np.clip(-reach[:, 1], -1., 1.))), 95) <= HANGING_DEG:
            hanging.append(side)
            sign = -1. if side == "left" else 1.
            seen.append(np.median(np.degrees(np.arctan2(sign * (reach @ across), -reach[:, 1]))))
    if not hanging:
        return points
    for degrees in np.arange(0., max(max(seen), 0.) + ABDUCTION_STEP_DEG, ABDUCTION_STEP_DEG):
        out = points
        for side in hanging:
            out = _abducted(out, names, side, across, forward, degrees)
        chosen = select_grip(out, names, sides, grip)
        if chosen.clearance_m >= 0.0 and chosen.spare_m >= SPARE_M:  # every wrist angle is tried first
            return out
    return points  # nothing clears nearer the body than the reconstruction put the arms


def propped_forearms(pose: PoseTrack, view: np.ndarray) -> PoseTrack:
    """A forearm lying on the floor under a chest that faces the camera runs ahead of the body.

    Seen end on, the image is the same whether that forearm reaches towards the chest or behind the back,
    and only the first holds a body up with the shoulder at rest. ``view`` is the camera's depth axis.
    """
    names, points = list(pose.joint_names), pose.joints
    needed = [f"{side}_{part}" for side in ("left", "right") for part in ("shoulder", "elbow", "wrist", "hip")]
    if not {*needed, "neck", "pelvis"} <= set(names):
        return pose
    at = lambda name: points[:, names.index(name)]
    chest = _unit(out_of_the_chest(at("right_hip") - at("left_hip"), at("neck") - at("pelvis")))
    if abs(float(np.median(chest @ view))) < SIDE_ON_COSINE:
        return pose
    floor = points[..., 1].min(axis=1)
    out = points.copy()
    for side in ("left", "right"):
        elbow, wrist = at(f"{side}_elbow"), at(f"{side}_wrist")
        near = RESTING * np.median(np.linalg.norm(elbow - at(f"{side}_shoulder"), axis=1))
        if max(np.median(elbow[:, 1] - floor), np.median(wrist[:, 1] - floor)) > near:
            continue
        forearm = wrist - elbow
        unseen = (forearm @ view)[:, None] * view
        behind = np.median(np.sum(forearm * chest, axis=1))
        ahead = np.median(np.sum((forearm - 2. * unseen) * chest, axis=1))
        if behind >= 0 or ahead <= 0:
            continue
        for part in ("wrist", "hand"):
            if f"{side}_{part}" in names:
                joint = names.index(f"{side}_{part}")
                out[:, joint] = points[:, joint] - 2. * ((points[:, joint] - elbow) @ view)[:, None] * view
    return replace(pose, joints=out)


def _frame(pose):
    names = list(pose.joint_names)
    across = np.median(pose.joints[:, names.index("right_hip")] - pose.joints[:, names.index("left_hip")], axis=0)
    across = _unit(across * [1., 0., 1.])
    return names, across, np.cross(UP, across)


def frontal_legs(pose: PoseTrack) -> PoseTrack:
    """Unchanged unless the camera stood beside the body."""
    if not pose.unseen_lateral:
        return pose
    names, across, forward = _frame(pose)
    return replace(pose, joints=_legs(pose.joints, names, across, forward))


def frontal_arms(pose: PoseTrack) -> PoseTrack:
    """For the pose whose legs are final: the thighs decide how far out a hanging weight must be."""
    if not pose.unseen_lateral or not {"DUMBBELL", "DUMBBELLS"} & set(pose.equipment):
        return pose
    sides = (("left", "right") if "DUMBBELLS" in pose.equipment
             else (pose.acting_side,) if pose.acting_side in ("left", "right") else ())
    if not sides:
        return pose
    names, across, forward = _frame(pose)
    return replace(pose, joints=_arms(pose.joints, names, across, forward, sides, pose.grip))
