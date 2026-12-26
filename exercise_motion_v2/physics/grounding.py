"""Place the live sole on its support and close each leg without altering bone lengths."""
from __future__ import annotations

import numpy as np
from scipy.ndimage import distance_transform_edt
from scipy.spatial.transform import Rotation

from ..contacts import two_bone
from ..contracts import SupportPlan
from .body import joint_floor, lying, trunk_underside
from .clearance import lift_off_floor
from .hold import _turn, solve_arm
from .chain import EPS, REACH_MARGIN_M
from .gates import FLOOR_LIMIT_M, PITCH_TOLERANCE_DEG
from .geometry import joint_index, require_finite
from ..mannequin import CONTACT_JOINTS, contact_height
from .native_foot import load_native_feet
from .shoe import foot_scale, heel_pitch, shoe_vertices, sole_height

TRANSITION_SECONDS = 0.2


def _vertical_shift(gap: np.ndarray, active: np.ndarray, fps: float) -> np.ndarray:
    """Ease the free foot into stance before the first observed contact, then release it."""
    if active.shape != gap.shape or active.dtype != np.bool_:
        raise ValueError("contact mask must have one boolean per pose")
    if not active.any():
        return np.zeros_like(gap)
    distance = distance_transform_edt(~active)
    phase = np.minimum(distance / (TRANSITION_SECONDS * fps), 1.0)
    free = phase**2 * (3.0 - 2.0 * phase)
    return free * np.maximum(gap, 0.0) - gap


def _tipped(bone: np.ndarray, height: np.ndarray) -> np.ndarray:
    """``bone`` (T,3) at its own length and heading, its far end ``height`` above its near end."""
    length = np.linalg.norm(bone, axis=1)
    height = np.clip(height, -length, length)
    flat = bone[:, [0, 2]]
    span = np.linalg.norm(flat, axis=1, keepdims=True)
    flat = np.where(span > EPS, flat / np.maximum(span, EPS), [1.0, 0.0]) * np.sqrt(length**2 - height**2)[:, None]
    return np.stack([flat[:, 0], height, flat[:, 1]], axis=1)


def _lean_on_elbows(points, ix, plan, masks, fps):
    """Tilt the whole body about its knees, else its planted feet, until resting elbows reach their height.

    Lowering an elbow under a fixed shoulder swings a steep upper arm far sideways; the lean barely moves it.
    A support within an upper arm's length spans no body to lean, so the arm is left to adjust alone.
    """
    elbows = [name for name in masks if name.endswith("_elbow")]
    supports = ([name for name in masks if name.endswith("_knee")]
                or [f"{chain.side}_foot" for chain in plan.chains if chain.active.any()])
    if not elbows or not supports:
        return
    columns = [ix[name] for name in elbows]
    shoulders = [ix[name.replace("_elbow", "_shoulder")] for name in elbows]
    pivot = points[:, [ix[name] for name in supports]].mean(axis=1)
    pivot[:, 1] = plan.floor_y
    span = np.linalg.norm((points[:, columns] - pivot[:, None])[:, :, [0, 2]], axis=-1)
    if np.any(span <= np.linalg.norm(points[:, columns] - points[:, shoulders], axis=-1)):
        return
    height = np.stack([points[:, ix[name], 1] for name in elbows], axis=1)
    rest = {name: contact_height(points, list(ix), name) for name in elbows}
    target = np.stack([y + _vertical_shift(y - plan.floor_y - rest[name], masks[name], fps)
                       for name, y in zip(elbows, height.T)], axis=1)
    for _ in range(4):  # the linear solve for a few degrees converges quadratically
        arm = points[:, columns] - pivot[:, None]
        # Height gained per radian about the two level axes; near-coincident elbows share one.
        lever = np.stack([-arm[:, :, 2], arm[:, :, 0]], axis=-1)
        tilt = np.linalg.pinv(lever, rcond=0.1) @ (target - points[:, columns, 1])[..., None]
        turn = Rotation.from_rotvec(np.insert(tilt[..., 0], 1, 0.0, axis=1)).as_matrix()
        points[:] = pivot[:, None] + (points - pivot[:, None]) @ turn.transpose(0, 2, 1)


def _rest_forearm(points, ix, side, floor_y, masks, fps):
    """Bring a weight-bearing elbow to its resting height, then its wrist if that rests too.

    The shoulder stays, the arm bones keep their length and heading, and the hand keeps its angle to the forearm.
    """
    shoulder, elbow, wrist, hand = (ix[f"{side}_{part}"] for part in ("shoulder", "elbow", "wrist", "hand"))
    s, e, w = (points[:, joint].copy() for joint in (shoulder, elbow, wrist))

    def target(name, joint):
        rest = contact_height(points, list(ix), name)
        return joint[:, 1] + _vertical_shift(joint[:, 1] - floor_y - rest, masks[name], fps)

    new_elbow = s + _tipped(e - s, target(f"{side}_elbow", e) - s[:, 1])
    fore = w - e
    if f"{side}_wrist" in masks:
        fore = _tipped(fore, target(f"{side}_wrist", w) - new_elbow[:, 1])
    a, b = ((v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), EPS)) for v in (w - e, fore))
    points[:, hand] = new_elbow + fore + _turn(points[:, hand] - w, a, b)
    points[:, elbow], points[:, wrist] = new_elbow, new_elbow + fore


def _close_knee(hip, knee, ankle, thigh, shin):
    """Nearest knee on the intersection circle of the hip and ankle spheres."""
    axis = ankle - hip
    span = np.linalg.norm(axis, axis=1)
    if np.any((span <= EPS) | (span > thigh + shin + EPS) | (span < abs(thigh - shin) - EPS)):
        raise ValueError("grounded ankle is outside the leg reach envelope")
    bend = knee - hip
    across = bend - axis * (np.sum(axis * bend, axis=1) / span**2)[:, None]
    straight = (span**2 + thigh**2 - shin**2) / (2 * span)
    if np.any((np.linalg.norm(across, axis=1) < EPS) & (thigh**2 - straight**2 > EPS**2)):
        raise ValueError("cannot infer knee bend direction from a straight leg")
    return two_bone(hip, ankle, bend, thigh[:, None], shin[:, None])


def _pitch_to_surface(points, names, side, native, target_y):
    """Fit the nearest local shoe pitch at fixed ankle, retaining yaw and bone length.

    The lowest material vertex can change under rotation. Re-evaluate the
    native cage for every proposed step and retain only reducing updates.
    """
    ix = joint_index(names)
    ankle, toe = (points[:, ix[f"{side}_{joint}"]] for joint in ("ankle", "foot"))
    radius = np.linalg.norm(toe - ankle, axis=1)
    horizontal = (toe - ankle)[:, [0, 2]]
    length = np.linalg.norm(horizontal, axis=1)
    if np.any(length < EPS):
        raise ValueError("shoe yaw is undefined")
    direction = horizontal / length[:, None]
    scale = foot_scale(points, names)
    original = heel_pitch(points, names, side)
    limit = np.deg2rad(PITCH_TOLERANCE_DEG)

    def residual(pitch):
        toe[:, 1] = ankle[:, 1] + radius * np.sin(pitch)
        toe[:, [0, 2]] = ankle[:, [0, 2]] + direction * (radius * np.cos(pitch))[:, None]
        return sole_height(shoe_vertices(points, names, side, native, scale)) - target_y

    pitch = original.copy()
    epsilon = 1e-4
    for _ in range(5):
        error = residual(pitch)
        derivative = (residual(pitch + epsilon) - error) / epsilon
        step = np.divide(error, derivative, out=np.zeros_like(error), where=np.abs(derivative) > EPS)
        trial = np.clip(pitch - np.clip(step, -0.1, 0.1), original - limit, original + limit)
        improve = np.abs(residual(trial)) < np.abs(error)
        if not np.any(improve):
            break
        pitch = np.where(improve, trial, pitch)
    return -residual(pitch)


def ground_legs(points: np.ndarray, names, plan: SupportPlan, *, fps: float = 30.0) -> np.ndarray:
    """Measure the candidate's live shoe, then preserve its pitch where knees can flex.

    For legs close to extension prefer bounded pitch adjustment over displacing
    the pelvis. Lower the body by a constant only for any remaining reach shortfall.
    The input pose, observation clock and support plan are never modified.
    """
    if not np.isfinite(fps) or fps <= 0 or not np.isfinite(plan.floor_y):
        raise ValueError("invalid support clock or floor")
    out = require_finite(points, names).copy()
    ix = joint_index(names)
    native = load_native_feet()
    legs = []
    drop = 0.0
    masks = {name: np.zeros(len(out), bool) for name in CONTACT_JOINTS}
    for contact in plan.contacts:
        if contact.joint in masks and contact.surface == "floor":
            masks[contact.joint][contact.start:contact.end + 1] = True
    masks = {name: mask for name, mask in masks.items() if mask.any()}
    # One constant shift for the whole body: a lying trunk onto the floor, or knees onto it when no sole is planted.
    if lying(out, names):
        out[:, :, 1] -= trunk_underside(out, names) - plan.floor_y
        out = lift_off_floor(out, names, plan.floor_y, fps)
    elif masks and not any(chain.active.any() for chain in plan.chains):
        out[:, :, 1] -= joint_floor(out, names, masks) - plan.floor_y
    if not lying(out, names):  # a lying trunk already carries the body
        _lean_on_elbows(out, ix, plan, masks, fps)
    for chain in plan.chains:
        side = chain.side
        hip, knee, ankle, toe = (out[:, ix[f"{side}_{j}"]] for j in ("hip", "knee", "ankle", "foot"))
        vertices = shoe_vertices(out, names, side, native, foot_scale(out, names))
        shift = _vertical_shift(sole_height(vertices) - plan.floor_y, chain.active, fps)
        if not chain.active.any():
            continue
        thigh = np.linalg.norm(knee - hip, axis=1)
        shin = np.linalg.norm(ankle - knee, axis=1)
        horizontal = np.linalg.norm((ankle - hip)[:, [0, 2]], axis=1)
        reach = thigh + shin - REACH_MARGIN_M
        # The margin keeps grounding from locking a knee. A leg that already reaches flatter than it, as a
        # free straight leg of a lying body does, keeps its own span there instead.
        reach = np.where(horizontal > reach, np.linalg.norm(ankle - hip, axis=1), reach)
        vertical = np.sqrt(reach**2 - horizontal**2)
        required = hip[:, 1] - ankle[:, 1] - vertical
        if np.any(shift < required):
            shift = _pitch_to_surface(out, names, side, native, sole_height(vertices) + shift)
            if np.max(np.abs(shift)) <= FLOOR_LIMIT_M:
                # The pitch alone supports the leg. Retain its bend unless the
                # opposite leg later requires a shared placement correction.
                shift = np.zeros_like(shift)
            else:
                drop = max(drop, float(np.max(required - shift)))
        legs.append((hip, knee, ankle, toe, shift, thigh, shin))
    out[:, :, 1] -= drop
    for hip, knee, ankle, toe, shift, thigh, shin in legs:
        if not drop and not np.any(shift):
            continue
        ankle[:, 1] += shift + drop
        toe[:, 1] += shift + drop
        knee[:] = _close_knee(hip, knee, ankle, thigh, shin)
    for name, mask in masks.items():
        if name.endswith("_elbow"):
            _rest_forearm(out, ix, name.removesuffix("_elbow"), plan.floor_y, masks, fps)
    for name, mask in masks.items():
        if not name.endswith("_wrist") or name.replace("_wrist", "_elbow") in masks:
            continue
        wrist = out[:, ix[name]].copy()
        wrist[:, 1] += _vertical_shift(wrist[:, 1] - plan.floor_y - contact_height(out, names, name), mask, fps)
        solve_arm(out, names, name.removesuffix("_wrist"), wrist)
    return out


HEAD_CLEARANCE_M = FLOOR_LIMIT_M / 2  # half the floor allowance stays for the curve between knots


def keep_head_above_floor(points: np.ndarray, names, floor_y: float) -> np.ndarray:
    """Turn the neck and head up about their parent wherever they sink under the floor; bone lengths stay.

    Grounding rests the trunk surface and the soles on the floor, and nothing else holds the head over it.
    """
    out = points.copy()
    ix = joint_index(names)
    lowest = floor_y - HEAD_CLEARANCE_M
    for parent, joint, carried in (("spine3", "neck", ("head",)), ("neck", "head", ())):
        if parent not in ix or joint not in ix:
            continue
        bone = out[:, ix[joint]] - out[:, ix[parent]]
        low = out[:, ix[joint], 1] < lowest
        if not low.any():
            continue
        length = np.linalg.norm(bone[low], axis=1)
        rise = np.minimum(lowest - out[low, ix[parent], 1], length)
        flat = bone[low][:, [0, 2]]
        flat *= (np.sqrt(np.maximum(length ** 2 - rise ** 2, 0.0))
                 / np.maximum(np.linalg.norm(flat, axis=1), 1e-12))[:, None]
        turned = np.stack([flat[:, 0], rise, flat[:, 1]], axis=1)
        shift = turned - bone[low]
        for name in (joint, *carried):
            if name in ix:
                out[low, ix[name]] += shift
    return out
