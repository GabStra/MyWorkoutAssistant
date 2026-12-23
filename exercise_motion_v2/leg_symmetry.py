"""Legs the video shows alike are made alike in depth.

One camera cannot place a knee along its view ray, so reconstruction can swing one leg out while the other
stays in. When the detector sees both legs in the same shape, and the mirrored legs put knees and ankles
where the video has them at least as well as the reconstructed ones, the difference is depth error. A stance
the video shows as asymmetric keeps its shape, and so does any difference too large to be that error.

Fit and check compare joint positions, not bone directions: the detector's hips are not the skeleton's hip
sockets, so legs that copy its thigh and shin directions can stand narrower or wider than the video shows.
"""
from __future__ import annotations

import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

from .contracts import Execution
from .fit.canonical import bilateral_reference
from .physics.grounding import _close_knee
from .validate.source_agreement import MIN_COVERAGE, Observation, _angle, _limb, _observed
from .source.repair_record import Repair

ALIKE_DEG = 10.0          # image direction difference between the two thighs, and between the two shins
WORSE_M = 0.002           # mean knee and ankle miss the mirrored legs may add, within detector noise
MAX_MOVE_M = 0.15         # a larger correction is not depth error
SEATED = 0.7              # horizontal share of a thigh above which its direction gives the foot heading
PRIOR = 0.15              # pull toward the average shape where the image says nothing
LEG_JOINTS = tuple(f"{side}_{part}" for side in ("left", "right") for part in ("hip", "knee", "ankle"))
KNEES_ANKLES = [1, 2, 4, 5]


def _seen(observation, points, names, times):
    return [_limb(observation, points, names, times, [f"{side}_{part}" for part in ("hip", "knee", "ankle")])
            for side in ("left", "right")]


def _detected(observation, times):
    """Detector leg joints (T, 6, 2) in metres at camera scale, and their confidence (T, 6)."""
    seen = [_observed(observation, joint, times) for joint in LEG_JOINTS]
    scale = np.hypot(*observation.similarity)
    return (np.nan_to_num(np.stack([xy for xy, _ in seen], 1)) / scale,
            np.nan_to_num(np.stack([confidence for _, confidence in seen], 1)))


def _offsets(legs, detected, observation):
    """Image offset (T, 6, 2) of leg joints (T, 6, 3) from the detector's, placement of the legs removed."""
    joints, confidence = detected
    offset = legs @ observation.world_to_camera[:2].T - joints
    return offset - (np.sum(offset * confidence[..., None], 1)
                     / np.maximum(confidence.sum(1), 1e-9)[:, None])[:, None]


def _miss(points, names, detected, observation) -> float:
    """Mean distance in metres between the figure's knees and ankles and the detector's."""
    offset = _offsets(points[:, [names.index(j) for j in LEG_JOINTS]], detected, observation)
    weight = detected[1][:, KNEES_ANKLES]
    return float(np.sum(np.linalg.norm(offset[:, KNEES_ANKLES], axis=-1) * weight) / weight.sum())


def _reflect(v, axis):
    return v - 2 * np.sum(v * axis, axis=-1, keepdims=True) * axis


def _unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)


def _fit_common_shape(points, names, mirrored, detected, observation):
    """One mirrored leg shape that best explains both legs in the image.

    Averaging the two reconstructed legs would carry the depth error into both. The image positions of the
    knees and ankles constrain the shared thigh and shin; the average only settles what the camera cannot
    see. One turn per bone over the whole clip keeps the reconstruction's own motion, so planted feet stay
    planted.
    """
    joint = {f"{side}_{part}": names.index(f"{side}_{part}") for side in ("left", "right")
             for part in ("hip", "knee", "ankle", "foot") if f"{side}_{part}" in names}
    axis = _unit(points[:, joint["right_hip"]] - points[:, joint["left_hip"]])
    legs = points[:, [joint[j] for j in LEG_JOINTS]]
    bones = [mirrored[:, joint["left_" + b]] - mirrored[:, joint["left_" + a]]
             for a, b in (("hip", "knee"), ("knee", "ankle"))]
    length = np.mean([np.median(np.linalg.norm(bone, axis=1)) for bone in bones])

    def turned(flat):
        return [Rotation.from_rotvec(turn).apply(bone) for turn, bone in zip(flat.reshape(2, 3), bones)]

    def error(flat):
        shape = turned(flat)
        figure = legs.copy()
        for hip, (thigh, shin) in zip((0, 3), (shape, [_reflect(b, axis) for b in shape])):
            figure[:, hip + 1] = figure[:, hip] + thigh
            figure[:, hip + 2] = figure[:, hip + 1] + shin
        rows = _offsets(figure, detected, observation) * detected[1][..., None] / length
        return np.concatenate((rows.ravel(), PRIOR * np.sqrt(len(points)) * flat))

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
    if not set(LEG_JOINTS) <= set(names) or not set(LEG_JOINTS) <= set(pose.names):
        return points, ()
    observation = Observation(pose.times_s, pose.joints, pose.confidence, tuple(pose.names), camera.matrix,
                              tuple(camera.transform[:2]), camera.swap_bilateral)
    times = np.asarray(times_s, float)
    before = _seen(observation, points, names, times)
    if any(trust.mean() < MIN_COVERAGE for _, _, trust in before):
        return points, ()
    both = (before[0][2] > 0) & (before[1][2] > 0)  # an unseen frame holds no angle, and NaN would pass
    if not both.any():
        return points, ()
    apart = [np.median(_angle(before[0][0][i], before[1][0][i])[both]) for i in (0, 1)]
    if max(apart) > ALIKE_DEG:
        return points, ()
    detected = _detected(observation, times)
    mirrored = _fit_common_shape(points, names, bilateral_reference(points, names, Execution(legs="mirrored")),
                                 detected, observation)
    move = float(np.linalg.norm(mirrored - points, axis=2).max())
    old, new = (_miss(p, names, detected, observation) for p in (points, mirrored))
    if move > MAX_MOVE_M or new > old + WORSE_M:
        return points, ()
    return mirrored, (Repair("legs_mirrored", "legs", old * 100, new * 100, True, ""),)  # miss in cm
