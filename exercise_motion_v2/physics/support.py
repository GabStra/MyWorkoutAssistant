"""Bench pad support: pad inference, per-frame gap/penetration, and honest summaries.

Gap convention: signed distance from the pad top to the lowest torso-shell vertex inside the pad
footprint. Positive = body lifted off the pad (support gap); negative = penetration. Nothing here
shifts the body or the pad to hide a gap; callers receive the measured values.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
from scipy.spatial.transform import Rotation

from ..implements import BODY_CONTACT_HEIGHT_M
from .geometry import joint_index, unit_strict
from .torso import torso_shell

UP = np.array([0., 1., 0.])
LIFT_TOLERANCE_M = 1e-4      # a pad counts as lifted above this gap
PENETRATION_LIMIT_M = 0.012  # published physical gate (roadmap): deeper is a failure
PAD_THICKNESS_M = 0.055


@dataclass(frozen=True)
class Pad:
    surface: str                 # 'backrest' | 'seat'
    center: np.ndarray           # (3,) pad origin; top face plane at local y = 0
    axes: np.ndarray             # (3,3) columns = local x, y(normal), z
    half_x: float
    half_z: float
    support_joints: tuple[str, ...]
    thickness: float = PAD_THICKNESS_M


@dataclass(frozen=True)
class PadGaps:
    surface: str
    gap_m: np.ndarray            # (T,) signed; +lifted, -penetration; inf if footprint misses body

    @property
    def lifted(self) -> np.ndarray:
        return self.gap_m > LIFT_TOLERANCE_M

    @property
    def max_gap_m(self) -> float:
        return float(max(self.gap_m.max(), 0.0))

    @property
    def max_penetration_m(self) -> float:
        return float(max(-self.gap_m.min(), 0.0))


def pad_gaps(shell: np.ndarray, pad: Pad) -> PadGaps:
    """Signed gap per frame between the shell (T,V,3) and one pad."""
    local = (shell - pad.center) @ pad.axes
    inside = (np.abs(local[..., 0]) <= pad.half_x) & (np.abs(local[..., 2]) <= pad.half_z)
    return PadGaps(pad.surface, np.min(np.where(inside, local[..., 1], np.inf), axis=1))


def lifted_union(gaps: list[PadGaps]) -> np.ndarray:
    return np.any([g.lifted for g in gaps], axis=0)


def pad_from_pose(surface, translation, quaternion_xyzw, half_x, half_z, support_joints) -> Pad:
    """Build a Pad from an explicit scene pose (quaternion xyzw)."""
    axes = Rotation.from_quat(quaternion_xyzw).as_matrix()
    return Pad(surface, np.asarray(translation, float), axes, float(half_x), float(half_z), tuple(support_joints))


def resting_block(points: np.ndarray, names) -> list[Pad]:
    """A flat bench under the raised body parts that stay put: a rear foot, or a knee and a hand.

    For a bench the trunk does not lie on. It is drawn only; no contact gate judges it yet.
    """
    ix = joint_index(names)
    floor = min(float(np.median(points[:, ix[f"{side}_foot"], 1])) for side in ("left", "right"))

    def travel(joint):
        return float(np.linalg.norm(np.ptp(np.percentile(points[:, ix[joint]], (5, 95), axis=0), axis=0)))

    limit = max(.1, .5 * travel("pelvis"))

    def raised(joint):
        return float(np.median(points[:, ix[joint], 1])) - floor > .2 and travel(joint) <= limit

    resting = []
    for side in ("left", "right"):
        foot_down = float(np.median(points[:, ix[f"{side}_foot"], 1])) - floor <= .2
        if raised(f"{side}_knee") and not foot_down:
            resting.append((f"{side}_knee", BODY_CONTACT_HEIGHT_M[f"{side}_knee"]))
        elif raised(f"{side}_ankle"):
            resting.append((f"{side}_ankle", .07))
        if raised(f"{side}_wrist"):
            resting.append((f"{side}_wrist", BODY_CONTACT_HEIGHT_M[f"{side}_wrist"]))
    if not resting:
        return []
    at = np.array([np.median(points[:, ix[joint]], axis=0) for joint, _ in resting])
    top = min(point[1] - radius for point, (_, radius) in zip(at, resting))
    flat = at * [1., 0., 1.]
    spans = flat[:, None] - flat[None]
    a, b = np.unravel_index(np.argmax(np.linalg.norm(spans, axis=2)), spans.shape[:2])
    across = np.median(points[:, ix["right_hip"]] - points[:, ix["left_hip"]], axis=0) * [1., 0., 1.]
    long = unit_strict(spans[a, b] if a != b else across)
    centre = (flat[a] + flat[b]) / 2 + UP * top
    half = float(np.linalg.norm(spans[a, b])) / 2 + .15
    return [Pad("block", centre, np.column_stack((long, UP, np.cross(long, UP))), half, .15,
                tuple(joint for joint, _ in resting))]


def _bench_frame(points: np.ndarray, names):
    """Median shoulder width, side, forward and the posterior (backrest) normal."""
    ix = joint_index(names)
    shoulders = points[:, ix["right_shoulder"]] - points[:, ix["left_shoulder"]]
    width = float(np.median(np.linalg.norm(shoulders, axis=1)))
    side = unit_strict(np.median(shoulders, axis=0) * [1., 0., 1.])
    forward = np.cross(UP, side)
    hip = (points[:, ix["left_hip"]] + points[:, ix["right_hip"]]) / 2
    normal = unit_strict(np.cross(np.median(points[:, ix["neck"]] - hip, axis=0), side))
    if normal[1] < .05 or abs(normal @ forward) > .999:
        raise ValueError("posterior bench orientation not supported by pose")
    return width, side, forward, hip, normal


def _hinge(points, names, hip, shell, normal, forward, width):
    """Seat/backrest junction under the pelvis; flat benches split under the lumbar transition."""
    ix = joint_index(names)
    level = float(np.median((shell @ normal).min(axis=1)))
    hinge = np.median(hip, axis=0)
    hinge = hinge + UP * (float(np.median(shell[:, :, 1].min(axis=1))) - hinge[1])
    slope = normal @ forward
    if abs(slope) > .1:
        return hinge + forward * np.clip((level - hinge @ normal) / slope, -width * .6, width * .4), level
    lumbar = np.median((points[:, ix["pelvis"]] + points[:, ix["spine1"]]) / 2, axis=0)
    return hinge + forward * ((lumbar - hinge) @ forward), level


def infer_bench(points: np.ndarray, names, shell: np.ndarray | None = None) -> list[Pad]:
    """Fit one stationary backrest and one seat plane for the whole clip."""
    shell = torso_shell(points, names) if shell is None else shell
    ix = joint_index(names)
    width, side, forward, hip, normal = _bench_frame(points, names)
    tangent = np.cross(normal, side)
    hinge, level = _hinge(points, names, hip, shell, normal, forward, width)
    rear = hinge + normal * (level - hinge @ normal)
    length = float(np.max((rear - points[:, ix["head"]]) @ tangent) + width * .45)
    knees = (points[:, ix["left_knee"]] + points[:, ix["right_knee"]]) / 2
    seat_len = float(np.median((knees - hinge) @ forward) * .56)
    if length <= width or seat_len <= 0.:
        raise ValueError("unresolved bench footprint")
    half_z = width * .85 / 2
    pads = [
        Pad("backrest", rear - tangent * length / 2, np.column_stack((tangent, normal, side)),
            length / 2, half_z, ("spine3",)),
        Pad("seat", hinge + forward * seat_len / 2, np.column_stack((forward, UP, side)),
            seat_len / 2, half_z, ("left_hip", "right_hip")),
    ]
    return [_seat_under_shell(shell, p) for p in pads]


def _seat_under_shell(shell: np.ndarray, pad: Pad) -> Pad:
    """Move the pad along its normal until the resting trunk touches it in every frame.

    The cushion takes up the variation as compression, up to the penetration limit; only a trunk whose
    gap varies more than that leaves the pad.
    """
    gaps = pad_gaps(shell, pad).gap_m
    if not np.isfinite(gaps).all():
        raise ValueError("bench footprint misses torso shell")
    # One stationary plane for the entire clip. Bound compression at the deepest
    # source key and leave one lift-tolerance of clearance for interpolation.
    shift = min(gaps.max(), gaps.min() + PENETRATION_LIMIT_M - LIFT_TOLERANCE_M)
    return replace(pad, center=pad.center + float(shift) * pad.axes[:, 1])
