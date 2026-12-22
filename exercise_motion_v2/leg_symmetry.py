"""Legs the video shows alike are made alike in depth.

One camera cannot place a knee along its view ray, so reconstruction can swing one leg out while the other
stays in. When the detector sees both legs in the same shape, and the mirrored legs explain that image at
least as well as the reconstructed ones, the difference is depth error. A stance the video shows as
asymmetric keeps its shape, and so does any difference too large to be that error.
"""
from __future__ import annotations

import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

from .contracts import Execution
from .fit.canonical import bilateral_reference
from .physics.grounding import _close_knee
from .validate.source_agreement import MIN_COVERAGE, Observation, _angle, _limb
from .source.repair_record import Repair

ALIKE_DEG = 10.0          # image direction difference between the two thighs, and between the two shins
WORSE_DEG = 3.0           # reprojection cost the mirrored legs may add, within detector noise
MAX_MOVE_M = 0.15         # a larger correction is not depth error
SEATED = 0.7              # horizontal share of a thigh above which its direction gives the foot heading
PRIOR = 0.15              # pull toward the average shape where the image says nothing


def _seen(observation, points, names, times):
    return [_limb(observation, points, names, times, [f"{side}_{part}" for part in ("hip", "knee", "ankle")])
            for side in ("left", "right")]


def _error(limbs) -> float:
    """Over the frames that were seen: an unseen frame holds no angle, and NaN would pass the worse-than check."""
    return float(np.mean([np.sum(_angle(source[i], exported[i])[trust > 0] * trust[trust > 0]) / trust[trust > 0].sum()
                          for source, exported, trust in limbs for i in (0, 1)]))


def _reflect(v, axis):
    return v - 2 * np.sum(v * axis, axis=-1, keepdims=True) * axis


def _unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)


def _fit_common_shape(points, names, mirrored, limbs, observation):
    """One mirrored leg shape that best explains both legs in the image.

    Averaging the two reconstructed legs would carry the depth error into both. The image of each leg
    constrains the shared thigh and shin; the average only settles what the camera cannot see. One turn per
    bone over the whole clip keeps the reconstruction's own motion, so planted feet stay planted.
    """
    joint = {f"{side}_{part}": names.index(f"{side}_{part}") for side in ("left", "right")
             for part in ("hip", "knee", "ankle", "foot") if f"{side}_{part}" in names}
    axis = _unit(points[:, joint["right_hip"]] - points[:, joint["left_hip"]])
    plane = observation.world_to_camera[:2]
    scale = np.hypot(*observation.similarity)
    bones = [mirrored[:, joint["left_" + b]] - mirrored[:, joint["left_" + a]]
             for a, b in (("hip", "knee"), ("knee", "ankle"))]

    def turned(flat):
        return [Rotation.from_rotvec(turn).apply(bone) for turn, bone in zip(flat.reshape(2, 3), bones)]

    def error(flat):
        shape = turned(flat)
        # Frames the detector missed carry no trust and may be NaN.
        rows = [(np.nan_to_num(bone @ plane.T - source[i] / scale) / np.linalg.norm(bone, axis=1, keepdims=True)
                 * np.nan_to_num(trust)[:, None]).ravel()
                for (source, _, trust), sided in zip(limbs, (shape, [_reflect(b, axis) for b in shape]))
                for i, bone in enumerate(sided)]
        return np.concatenate((*rows, PRIOR * np.sqrt(len(points)) * flat))

    shape = turned(least_squares(error, np.zeros(6)).x)
    out = points.copy()
    for side, sided in (("left", shape), ("right", [_reflect(b, axis) for b in shape])):
        hip, knee, ankle = (points[:, joint[f"{side}_{part}"]] for part in ("hip", "knee", "ankle"))
        thigh, shin = (np.linalg.norm(v, axis=1) for v in (knee - hip, ankle - knee))
        # Each ankle keeps its own motion and moves by one constant, so a planted foot stays planted.
        shift = np.median(hip + sided[0] + sided[1] - ankle, axis=0)
        reach = np.linalg.norm(ankle + shift - hip, axis=1)
        target = hip + (ankle + shift - hip) * np.minimum(1.0, (thigh + shin - 1e-6) / reach)[:, None]
        out[:, joint[side + "_knee"]] = _close_knee(hip, hip + sided[0], target, thigh, shin)
        out[:, joint[side + "_ankle"]] = target
        if side + "_foot" in joint:
            out[:, joint[side + "_foot"]] += target - ankle
    return _point_feet(out, joint, axis)


def _point_feet(points, joint, axis):
    """Feet of legs seen alike point where their own knees point.

    The detector has no toe or heel, so a foot's heading is the least observed thing in the leg. With the
    thighs raised (seated) each foot follows its thigh; with near-vertical thighs a heading cannot be read
    from them, so the two feet keep the reconstruction's turn-out, mirrored. One turn per foot over the
    clip, so a planted foot stays planted and its pitch is kept.
    """
    if "left_foot" not in joint or "right_foot" not in joint:
        return points

    def heading(v):
        return np.arctan2(*np.median(v, axis=0)[[2, 0]])

    def bone(side, a, b):
        return points[:, joint[f"{side}_{b}"]] - points[:, joint[f"{side}_{a}"]]

    thighs = {side: bone(side, "hip", "knee") for side in ("left", "right")}
    raised = all(np.median(np.hypot(v[:, 0], v[:, 2]) / np.linalg.norm(v, axis=1)) > SEATED for v in thighs.values())
    if raised:
        wanted = {side: heading(v) for side, v in thighs.items()}
    else:
        across = np.median(axis, axis=0) * [1.0, 0.0, 1.0]
        across /= np.linalg.norm(across)
        mean = _unit(np.median(_unit(bone("left", "ankle", "foot")
                                     + _reflect(bone("right", "ankle", "foot"), across)), axis=0))
        wanted = {"left": np.arctan2(mean[2], mean[0])}
        other = _reflect(mean, across)
        wanted["right"] = np.arctan2(other[2], other[0])
    out = points.copy()
    for side, yaw in wanted.items():
        foot = bone(side, "ankle", "foot")
        turn = Rotation.from_rotvec([0.0, heading(foot) - yaw, 0.0])
        out[:, joint[side + "_foot"]] = points[:, joint[side + "_ankle"]] + turn.apply(foot)
    return out


def mirror_legs_seen_alike(points: np.ndarray, names, times_s, pose, camera) -> tuple[np.ndarray, tuple[Repair, ...]]:
    names = tuple(names)
    wanted = [f"{side}_{part}" for side in ("left", "right") for part in ("hip", "knee", "ankle")]
    if not set(wanted) <= set(names) or not set(wanted) <= set(pose.names):
        return points, ()
    observation = Observation(pose.times_s, pose.joints, pose.confidence, tuple(pose.names), camera.matrix,
                              tuple(camera.transform[:2]), camera.swap_bilateral)
    times = np.asarray(times_s, float)
    before = _seen(observation, points, names, times)
    if any(trust.mean() < MIN_COVERAGE for _, _, trust in before):
        return points, ()
    apart = [np.median(_angle(before[0][0][i], before[1][0][i])) for i in (0, 1)]
    if max(apart) > ALIKE_DEG:
        return points, ()
    mirrored = _fit_common_shape(points, names, bilateral_reference(points, names, Execution(legs="mirrored")),
                                 before, observation)
    move = float(np.linalg.norm(mirrored - points, axis=2).max())
    old, new = _error(before), _error(_seen(observation, mirrored, names, times))
    if move > MAX_MOVE_M or new > old + WORSE_DEG:
        return points, ()
    return mirrored, (Repair("legs_mirrored", "legs", old, new, True, ""),)
