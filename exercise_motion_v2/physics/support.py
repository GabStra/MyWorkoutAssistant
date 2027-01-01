"""Bench pad support: pad inference, per-frame gap/penetration, and honest summaries.

Gap convention: signed distance from the pad top to the lowest torso-shell vertex inside the pad
footprint. Positive = body lifted off the pad (support gap); negative = penetration. Nothing here
shifts the body or the pad to hide a gap; callers receive the measured values.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
from scipy.spatial.transform import Rotation

from .geometry import joint_index, unit_strict
from ..mannequin import contact_height, limb_radius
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


# Limb segments as capsules of the drawn thickness, named by their far joint: the near joint.
LIMB_FLESH = {"knee": "hip", "ankle": "knee", "elbow": "shoulder", "wrist": "elbow"}
LIMB_PENETRATION_LIMIT_M = .025   # flesh and cushion give more than a bone contact does
LYING_ON_M = .12                  # a limb meets its support this close to the joint that rests
EDGE_M = .03                      # a support still reaches this far past what it carries
TOE_CAP_M = .012                  # shoe under the toe joint when the foot points down


def _limb_samples(points: np.ndarray, names) -> list[tuple[str, np.ndarray, float]]:
    """(near joint, (T,25,3) points along the bone, flesh radius) for every limb segment present."""
    ix, t = {name: i for i, name in enumerate(names)}, np.linspace(0., 1., 25)[:, None]
    out = []
    for side in ("left", "right"):
        for far, near in LIMB_FLESH.items():
            joints = (f"{side}_{near}", f"{side}_{far}")
            if all(joint in ix for joint in joints):
                a, b = (points[:, ix[joint], None] for joint in joints)
                radius = limb_radius(near, float(np.median(np.linalg.norm(b - a, axis=-1))))
                out.append((joints[0], a + (b - a) * t, radius))
    return out


def _clear_of_rests(samples: np.ndarray, points: np.ndarray, names, joints) -> np.ndarray:
    ix = joint_index(names)
    rests = points[:, [ix[joint] for joint in joints]]
    return samples[np.linalg.norm(samples[:, :, None] - rests[:, None], axis=-1).min(-1) > LYING_ON_M]


def _depths(samples: np.ndarray, pad: Pad, radius: float) -> np.ndarray:
    """How far a capsule of ``radius`` at each sample reaches into the pad's box."""
    local = (samples - pad.center) @ pad.axes
    low, high = np.array([-pad.half_x, -pad.thickness, -pad.half_z]), np.array([pad.half_x, 0., pad.half_z])
    outside = np.linalg.norm(local - np.clip(local, low, high), axis=-1)
    inside = np.minimum(local - low, high - local).min(-1)
    return radius - np.where(inside > 0., -inside, outside)


def limb_penetration(points: np.ndarray, names, pads) -> float:
    """Deepest a limb sinks into any support, away from where it rests on it.

    A limb starting at a trunk joint the support carries (a thigh on a seat) lies on it by construction.
    """
    worst = 0.
    for pad in pads:
        for near, samples, radius in _limb_samples(points, names):
            if near in pad.support_joints:
                continue
            clear = _clear_of_rests(samples, points, names, pad.support_joints)
            if len(clear):
                worst = max(worst, float(_depths(clear, pad, radius).max()))
    return worst


def _trimmed(centre, axes, contacts, limbs):
    """Footprint round the contacting points, its edges drawn in until no limb crosses the block."""
    local = (contacts - centre) @ axes
    held = np.array([local.min(0), local.max(0)])[:, [0, 2]]
    bounds = held + [[-.15], [.15]]
    for _ in range(64):
        middle, half = bounds.mean(0), (bounds[1] - bounds[0]) / 2
        pad = Pad("block", centre + axes @ [middle[0], 0., middle[1]], axes, float(half[0]), float(half[1]), ())
        deepest, at, size = LIMB_PENETRATION_LIMIT_M, None, 0.
        for samples, radius in limbs:
            depth = _depths(samples, pad, radius)
            if len(depth) and depth.max() > deepest:
                deepest, at, size = depth.max(), ((samples[depth.argmax()] - centre) @ axes)[[0, 2]], radius
        if at is None:
            break
        moves = []  # (distance moved, side, axis, new edge) that leaves the deepest point outside
        for axis in (0, 1):
            for side, sign in ((0, 1.), (1, -1.)):
                edge = at[axis] + sign * (size - LIMB_PENETRATION_LIMIT_M / 2)
                keep = held[side, axis] - sign * EDGE_M
                if sign * (edge - bounds[side, axis]) > 1e-4 and sign * (keep - edge) >= 0.:
                    moves.append((sign * (edge - bounds[side, axis]), side, axis, edge))
        if not moves:
            break   # the limb crosses the carried part itself; validation reports it
        _, side, axis, edge = min(moves)
        bounds[side, axis] = edge
    return pad


def resting_block(points: np.ndarray, names) -> list[Pad]:
    """A flat bench under the raised body parts that stay put: a rear foot, or a knee and a hand.

    For a bench the trunk does not lie on. No contact gate judges it yet, only limb clearance.
    """
    ix = joint_index(names)
    floor = min(float(np.median(points[:, ix[f"{side}_foot"], 1])) for side in ("left", "right"))

    def travel(joint):
        return float(np.linalg.norm(np.ptp(np.percentile(points[:, ix[joint]], (5, 95), axis=0), axis=0)))

    # A planted hand or foot still drifts in a reconstruction, by more the less the camera sees of it: still is
    # judged against how far the exercise moves, not only the trunk, which barely moves in a supported row.
    working = max(travel(f"{side}_{end}") for side in ("left", "right") for end in ("wrist", "ankle"))
    limit = max(.12, .5 * travel("pelvis"), .25 * working)

    def raised(joint):
        return float(np.median(points[:, ix[joint], 1])) - floor > .2 and travel(joint) <= limit

    resting = []
    for side in ("left", "right"):
        foot_down = float(np.median(points[:, ix[f"{side}_foot"], 1])) - floor <= .2
        if raised(f"{side}_knee") and not foot_down:
            resting.append((f"{side}_knee", contact_height(points, names, f"{side}_knee")))
        elif raised(f"{side}_ankle"):
            resting.append((f"{side}_ankle", .07))
        if raised(f"{side}_wrist"):
            resting.append((f"{side}_wrist", contact_height(points, names, f"{side}_wrist")))
    if not resting:
        return []
    at = np.array([np.median(points[:, ix[joint]], axis=0) for joint, _ in resting])
    carried, tops = list(at), [point[1] - radius for point, (_, radius) in zip(at, resting)]
    for k, (joint, _) in enumerate(resting):
        side, part = joint.split("_", 1)
        if part == "knee" and f"{side}_ankle" in ix:  # the shin lies on it too: its upper contact point stays on the block
            shin = np.median(points[:, ix[f"{side}_ankle"]], axis=0) - at[k]
            carried.append(at[k] + .35 * shin)
        if part == "ankle":  # a laced foot reaches down to its toes; the block meets whichever is lower
            toes = np.median(points[:, ix[f"{side}_foot"]], axis=0)
            tops[k] = min(tops[k], float(toes[1]) - TOE_CAP_M)
            carried.append(toes)
    top = min(tops)
    flat = at * [1., 0., 1.]
    spans = flat[:, None] - flat[None]
    a, b = np.unravel_index(np.argmax(np.linalg.norm(spans, axis=2)), spans.shape[:2])
    across = np.median(points[:, ix["right_hip"]] - points[:, ix["left_hip"]], axis=0) * [1., 0., 1.]
    # a bench stands square to the body on it: along it where the supports lie mostly one behind the other (a knee and
    # the hand of that side, which is never straight ahead of the knee), across it otherwise
    across = unit_strict(across)
    ahead = np.cross(across, UP)
    long = ahead if abs(spans[a, b] @ ahead) > abs(spans[a, b] @ across) else across
    centre = (flat[a] + flat[b]) / 2 + UP * top
    axes = np.column_stack((long, UP, np.cross(long, UP)))
    joints = tuple(joint for joint, _ in resting)
    limbs = [(_clear_of_rests(samples, points, names, joints), radius)
             for _, samples, radius in _limb_samples(points, names)]
    return [replace(_trimmed(centre, axes, np.array(carried) * [1., 0., 1.] + UP * top, limbs),
                    support_joints=joints)]


CROSS_HALF_WIDTHS = 1.6      # a flat bench is about this many shoulder widths to either side of its middle
CROSS_TRUNK_DEG = 30.        # steeper than this the trunk leans on a backrest, it does not lie across a bench


def cross_bench(points: np.ndarray, names) -> list[Pad]:
    """A flat bench across a lying body, under the upper back only: hips and head stay off it.

    Empty when the trunk is not lying near level.
    """
    ix = joint_index(names)
    trunk = np.median(points[:, ix["neck"]] - points[:, ix["pelvis"]], axis=0)
    if abs(trunk[1]) > np.sin(np.radians(CROSS_TRUNK_DEG)) * np.linalg.norm(trunk):
        return []
    shoulders = points[:, ix["right_shoulder"]] - points[:, ix["left_shoulder"]]
    width = float(np.median(np.linalg.norm(shoulders, axis=1)))
    across = unit_strict(np.cross(trunk * [1., 0., 1.], UP))  # square to the body, whichever way it lies
    across = across if across @ np.median(shoulders, axis=0) >= 0 else -across
    axes = np.column_stack((across, UP, np.cross(across, UP)))
    pad = Pad("block", np.median(points[:, ix["spine3"]], axis=0), axes, width * CROSS_HALF_WIDTHS,
              width * .85 / 2, ("spine3",))
    shell = torso_shell(points, names)
    # start below the whole back, then lift the cushion up to it
    pad = replace(pad, center=pad.center * [1., 0., 1.] + UP * float(shell[..., 1].min()))
    return [_seat_under_shell(shell, pad)]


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
