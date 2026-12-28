"""Canonical left/right mirroring as an explicit, optional step after the fit.

Reflects each side through the sagittal plane (through the root, normal along left-hip -> right-hip)
and blends toward the reflection of the partner. ``strength`` 0 keeps the fitted asymmetry untouched,
1 makes the pair exactly mirrored. Pure function of joints; the caller decides which names to mirror.
"""
from __future__ import annotations

from dataclasses import replace

import numpy as np
from scipy.spatial.transform import Rotation

from ..contacts import sole_pitch, two_bone

from ..contracts import Check, hips_tilted
from ..motion_change import dropped_rule, motion_change


def sagittal_reflect(points: np.ndarray, root: np.ndarray, normal: np.ndarray) -> np.ndarray:
    """Reflect (T, 3) points through the plane through ``root`` with unit ``normal`` (both (T, 3))."""
    return points - 2.0 * np.sum((points - root) * normal, axis=1, keepdims=True) * normal


def mirror_blend(joints: np.ndarray, pairs: list[tuple[int, int]],
                 strength: float, root: int, hip_pair: tuple[int, int]) -> np.ndarray:
    """Return joints with every (left, right) pair pulled ``strength`` of the way to exact mirror."""
    if strength <= 0.0:
        return joints
    across = joints[:, hip_pair[1]] - joints[:, hip_pair[0]]
    normal = across / np.maximum(np.linalg.norm(across, axis=1, keepdims=True), 1e-9)
    out, pull = joints.copy(), 0.5 * min(strength, 1.0)
    for left, right in pairs:
        left_target = sagittal_reflect(joints[:, right], joints[:, root], normal)
        right_target = sagittal_reflect(joints[:, left], joints[:, root], normal)
        out[:, left] = joints[:, left] + pull * (left_target - joints[:, left])
        out[:, right] = joints[:, right] + pull * (right_target - joints[:, right])
    return out


def _unit(v):
    lengths = np.linalg.norm(v, axis=-1, keepdims=True)
    if not np.isfinite(lengths).all() or np.any(lengths <= 1e-9):
        raise ValueError("unobservable or contradictory bilateral directions")
    return v / lengths


def _project(vector, axis):
    return np.sum(vector * axis, axis=-1, keepdims=True) * axis


def _torso(points, names, execution):
    """Centre the trunk in its anatomical plane, then level a near-level bilateral axis by yaw-preserving roll."""
    from scipy.spatial.transform import Rotation
    index = names.index
    result = points.copy()
    pairs = [(index("left_" + part), index("right_" + part)) for part in ("hip", "collar", "shoulder")]
    hips, _, shoulders = [points[:, pair].mean(axis=1) for pair in pairs]
    longitudinal = _unit(shoulders - hips)
    across = points[:, pairs[0][1]] - points[:, pairs[0][0]]
    axis = _unit(across - _project(across, longitudinal))
    for part in ("pelvis", "spine1", "spine2", "spine3", "neck"):
        j = index(part)
        result[:, j] -= _project(points[:, j] - hips, axis)
    head = points[:, index("head")] - points[:, index("neck")]
    if execution.head is None and execution.arms == execution.legs == "mirrored":
        head = _unit(head - _project(head, axis)) * np.linalg.norm(head, axis=1, keepdims=True)
    result[:, index("head")] = result[:, index("neck")] + head
    for left, right in pairs:
        mid = (points[:, left] + points[:, right]) * .5
        mid -= _project(mid - hips, axis)
        half = axis * np.linalg.norm(points[:, left] - points[:, right], axis=1, keepdims=True) * .5
        result[:, left], result[:, right] = mid - half, mid + half
    for side in ("left_", "right_"):
        for anchor, chain in CHAINS.values():
            j = index(side + anchor)
            result[:, [index(side + part) for part in chain]] += (result[:, j] - points[:, j])[:, None]
    level = axis if hips_tilted(points, names) else _unit(axis * [1., 0., 1.])
    rotation = Rotation.from_rotvec(_level_rotation_vector(axis, level)).as_matrix()
    result = (result - hips[:, None]) @ rotation.transpose(0, 2, 1) + hips[:, None]
    if execution.legs == "mirrored":
        for side in ("left_", "right_"):
            for part in CHAINS["legs"][1]:
                result[:, index(side + part)] = points[:, index(side + part)]
    return result


def _level_rotation_vector(axis, target):
    cross = np.cross(axis, target)
    sine = np.linalg.norm(cross, axis=1, keepdims=True)
    angle = np.arctan2(sine, np.sum(axis * target, axis=1, keepdims=True))
    return cross * angle / np.maximum(sine, 1e-12)


CHAINS = {"arms": ("shoulder", ("elbow", "wrist", "hand")), "legs": ("hip", ("knee", "ankle", "foot"))}


SEEN_POWER = 4   # confidence .98 against .88 is a 60/40 split; a joint near .4 hardly counts


def bilateral_reference(points, names, execution, visibility=()):
    """Reflect paired bone directions only on chains whose approved policy requests it.

    Each side of a pair counts as much as the camera saw it: a limb hidden behind the body follows the
    seen one instead of dragging it halfway to a guess. Without visibility both count the same.
    """
    seen = dict(visibility)
    base = _torso(points, names, execution) if execution.torso == "sagittal" else points
    result = base.copy()
    for group, (anchor, chain) in CHAINS.items():
        if getattr(execution, group) != "mirrored":
            continue
        def pair(part):
            return names.index("left_" + part), names.index("right_" + part)
        a, b = pair(anchor)
        axis = _unit(base[:, b] - base[:, a])
        wl = wr = 1.
        for part in chain:
            left, right = pair(part)
            # A joint the detector does not have (hand) is seen as well as the joint it hangs from.
            wl, wr = seen.get(names[left], wl), seen.get(names[right], wr)
            u, v = base[:, left] - base[:, a], base[:, right] - base[:, b]
            length = .5 * (np.linalg.norm(u, axis=1, keepdims=True) + np.linalg.norm(v, axis=1, keepdims=True))
            sl, sr = max(wl, 1e-3) ** SEEN_POWER, max(wr, 1e-3) ** SEEN_POWER
            share = sl / (sl + sr)  # only the ratio counts: two unseen sides weigh the same, not nothing
            bone = _unit(share * u + (1 - share) * (v - 2 * _project(v, axis))) * length
            result[:, left] = result[:, a] + bone
            result[:, right] = result[:, b] + bone - 2 * _project(bone, axis)
            a, b = left, right
    return result


LIFT_SECONDS = .15       # shorter gaps in contact evidence are observer noise, not a lifted foot
LIFT_SHARE = .2          # many brief gaps together are not noise either


def lifted(contact: np.ndarray, brief: int) -> bool:
    """True when the contact mask shows a foot really off the ground."""
    off = np.atleast_1d(~contact.astype(bool))
    edges = np.flatnonzero(np.diff(np.r_[False, off, False].astype(int))).reshape(-1, 2)
    return bool(len(edges)) and (int(np.ptp(edges, axis=1).max()) >= brief or off.mean() > LIFT_SHARE)


def stationary_support_frame(points, names):
    """Hold the trunk's heading and lateral position fixed while a rigid support carries it.

    A rigid transform per frame: articulation, travel along the trunk and height are untouched.
    Frame-to-frame heading and sideways drift are unobservable depth noise on a fixed bench.
    """
    from scipy.spatial.transform import Rotation
    left, right = names.index("left_hip"), names.index("right_hip")
    hips = (points[:, left] + points[:, right]) * .5
    across = _unit((points[:, right] - points[:, left]) * [1., 0., 1.])
    yaw = np.unwrap(np.arctan2(across[:, 2], across[:, 0]))
    turn = Rotation.from_euler("y", (yaw - np.median(yaw))[:, None]).as_matrix()
    turned = (points - hips[:, None]) @ turn.transpose(0, 2, 1) + hips[:, None]
    heading = np.median(yaw)
    lateral = np.array([np.cos(heading), 0., np.sin(heading)])
    offset = hips @ lateral
    return turned - ((offset - np.median(offset))[:, None] * lateral)[:, None]


PLANTED_TRAVEL_M = .05   # a touching ankle that the source moves less than this is standing still


def resting_feet(pose) -> tuple[str, ...]:
    """Sides whose source ankle stays put and was seen touching down."""
    sides = []
    source = pose.joints if pose.observed_joints is None else pose.observed_joints
    for side in ("left", "right"):
        ankle = source[:, pose.joint_names.index(f"{side}_ankle")]
        seen = (pose.observed_contact or {}).get(f"{side}_foot")
        travel = np.linalg.norm(np.ptp(np.percentile(ankle, (5, 95), axis=0), axis=0))
        if seen is not None and np.any(seen) and travel <= PLANTED_TRAVEL_M:
            sides.append(side)
    return tuple(sides)


def feet_stay_down(pose) -> bool:
    """Mirrored legs over two feet that never leave their places: approved stance, or a sagittal trunk seen so."""
    if pose.execution.legs != "mirrored":
        return False
    if pose.execution.stance == "stationary_bilateral":
        return True
    return pose.execution.torso == "sagittal" and all(
        np.all((pose.observed_contact or {}).get(f"{side}_foot", False)) for side in ("left", "right"))


def square_pelvis(points, names):
    """Hips level, at one heading and one sideways place; the upper body rides along with its own motion.

    Legs mirrored about a turning or tilted pelvis carry planted feet around, or lift one off the floor.
    """
    left, right = names.index("left_hip"), names.index("right_hip")
    hips = (points[:, left] + points[:, right]) * .5
    across = points[:, right] - points[:, left]
    half = np.median(np.linalg.norm(across, axis=1)) * .5
    heading = np.median(np.unwrap(np.arctan2(across[:, 2], across[:, 0])))
    lateral = np.array([np.cos(heading), 0., np.sin(heading)])
    offset = hips @ lateral
    shift = -(offset - np.median(offset))[:, None] * lateral
    legs = {names.index(f"{side}_{part}") for side in ("left", "right") for part in ("hip", "knee", "ankle", "foot")
            if f"{side}_{part}" in names}
    out = points.copy()
    out[:, [k for k in range(len(names)) if k not in legs]] += shift[:, None]
    mid = hips + shift
    if "pelvis" in names:  # hips centred on the pelvis, or equal-length hip bones would tilt the mirror plane
        mid = mid + ((out[:, names.index("pelvis")] - mid) @ lateral)[:, None] * lateral
    for side in ("left", "right"):
        chain = [names.index(f"{side}_{part}") for part in ("hip", "knee", "ankle", "foot")]
        hip = mid + (half if side == "right" else -half) * lateral
        out[:, chain] += (hip - points[:, chain[0]])[:, None]
    return out


def plant_mirrored(points, names, execution, rigid=None, straight=()):
    """Planted and exactly mirrored legs: square the pelvis, make bones rigid, plant, then mirror.

    ``rigid(points, names)`` resizes bones and belongs here, before planting: resizing afterwards turns
    the hip line, and a few millimetres at the hips become centimetres of mirror error at the ankles.
    """
    # A leg pass changes only legs: the caller owns the trunk and the arms (which may be holding something).
    squared = bilateral_reference(square_pelvis(points, names), names, execution)  # trunk and arms, about these hips
    planted = plant_feet(squared if rigid is None else rigid(squared, names), names, straight=straight)
    return bilateral_reference(planted, names, replace(execution, torso="unconstrained", arms="unconstrained"))


UPRIGHT = .5            # hip->ankle this far from level stands on its foot; a lying leg says nothing about its knee
LEVEL_SOLE_DEG = 4.     # about 1.5 cm between heel and toe of the sole
KNEE_ASIDE_M = .03
STRAIGHT_REACH = .999    # hip->ankle of a straight leg over its bone lengths: about 5 degrees of flexion
REAR_SOLE_STEEPEST = np.radians(35.)
KNEE_CLEAR_M = .03       # knee centre above the planted soles' joint: the kneecap under it
KNEE_LIFT_PASSES = 6
DEPTH_GUESS_M = .15      # a raised foot this close to its hip's line is not evidence of reaching aside


def _over_toes(root, end, hint, heading):
    """The knee's bend direction: toward the toes, so the leg folds in the plane its planted foot points along.

    One camera cannot see a knee moving toward or away from it, and on a nearly straight leg that guess
    alone would choose which way a planted leg folds. How far it folds still comes from the reconstruction.
    """
    axis = _unit(end - root)
    toes = heading - axis * np.sum(axis * heading, axis=1, keepdims=True)
    return np.where(axis[:, 1:2] < -UPRIGHT, toes, hint)


def planted_leg_checks(points, names, sides) -> tuple[Check, ...]:
    """Soles on the floor lie flat, and each knee stays in the plane of its hip, ankle and toes."""
    pitch, aside = 0., 0.
    for side in sides:
        hip, knee, ankle, foot = (points[:, names.index(f"{side}_{p}")] for p in ("hip", "knee", "ankle", "foot"))
        sole = _unit(foot - ankle)
        pitch = max(pitch, float(np.degrees(np.abs(np.arcsin(sole[:, 1]) - sole_pitch(side)).max())))
        axis, heading = _unit(ankle - hip), _unit(sole * [1., 0., 1.])
        normal = np.cross(axis, heading)
        size = np.linalg.norm(normal, axis=1)
        offset = np.abs(np.sum((knee - hip) * normal, axis=1)) / np.maximum(size, 1e-9)
        aside = max(aside, float(np.max(offset, initial=0., where=axis[:, 1] < -UPRIGHT)))
    return (Check("plantedSoleLevel", pitch <= LEVEL_SOLE_DEG, pitch, LEVEL_SOLE_DEG, "fit.canonical"),
            Check("plantedKneeOverToes", aside <= KNEE_ASIDE_M, aside, KNEE_ASIDE_M, "fit.canonical"))


def stretches(pose) -> dict[str, np.ndarray]:
    """Per side of a stepping foot, the frames it stands."""
    return {joint.removesuffix("_foot"): pose.observed_contact[joint] for joint in pose.stepping}


STEP_CLEAR_M = .06   # a stepping foot passes this far over the floor: one camera's height of it is no evidence


def swing_arc(standing):
    """Per frame, 0 while standing and up to 1 midway through each stretch off the floor between two."""
    edges = np.flatnonzero(np.diff(np.r_[False, standing, False].astype(int)))
    arc = np.zeros(len(standing))
    for a, b in zip(edges[1:-1:2], edges[2::2]):
        arc[a:b] = np.sin(np.pi * (np.arange(a, b) - a + 1) / (b - a + 1))
    return arc


def _per_stretch(values, standing):
    """``values`` (T, 3) held at their median over each standing stretch; between two, the change from one to
    the next is carried by the track itself, so a step keeps its lift and its path."""
    edges = np.flatnonzero(np.diff(np.r_[False, standing, False].astype(int)))
    out, offset, frames = values.copy(), np.zeros_like(values), np.arange(len(values))
    for a, b in zip(edges[::2], edges[1::2]):
        offset[a:b] = np.median(values[a:b], axis=0) - values[a:b]
    held = np.flatnonzero(standing)
    for k in range(3):
        out[:, k] += np.where(standing, offset[:, k], np.interp(frames, held, offset[held, k]))
    return out


def plant_feet(points, names, sides=("left", "right"), raised=(), straight=(), stretches=None):
    """Keep each planted sole still and flat; knees take up the difference with unchanged bone lengths.

    Monocular feet tend to pitch with the shin, so their pitch is not evidence. A sole on the floor is flat,
    at the median heading and ankle position, and its knee folds over its toes. A ``raised`` foot rests on
    something that is not the floor and keeps its median pitch; its leg lies in the vertical plane of its
    own heading through the hip, unless it rests farther aside than a depth guess would put it. A frame
    whose hip is then farther than the leg is long lowers the whole body by the shortfall. A ``straight``
    leg was seen straight, so the body moves along it until the leg is: the foot is fixed, and the
    reconstruction's hip position is less certain than what the camera saw of the knee. A side in
    ``stretches`` (side -> (T,) bool, standing) steps: each stretch it stands has its own place and heading.
    """
    legs = []
    for side in sides:
        hip, knee, ankle, foot = (names.index(f"{side}_{part}") for part in ("hip", "knee", "ankle", "foot"))
        sole = points[:, foot] - points[:, ankle]
        length = np.median(np.linalg.norm(sole, axis=1))
        pitch = (np.median(np.arcsin(np.clip(_unit(sole)[:, 1], -1., 1.))) if side in raised
                 else sole_pitch(side))
        heading = _unit(np.median(_unit(sole * [1., 0., 1.]), axis=0))
        planted = np.median(points[:, ankle], axis=0)
        across = None
        if side in raised:
            behind = np.dot(planted - np.median(points[:, hip], axis=0), heading) > 0  # toes point away from the hip
            trailing = behind and np.dot(heading, np.cross([0., 1., 0.], _unit(
                np.median(points[:, names.index("right_hip")] - points[:, names.index("left_hip")], axis=0)))) < 0
            if trailing:  # a foot resting behind lies on its instep; no detector sees how its sole pitches
                pitch = max(pitch, -REAR_SOLE_STEEPEST)
            side_on = np.array([heading[2], 0., -heading[0]])
            aside = float(np.dot(planted - np.median(points[:, hip], axis=0), side_on))
            if abs(aside) < DEPTH_GUESS_M:
                planted, across = planted - aside * side_on, side_on
        vector = length * (np.cos(pitch) * heading + np.sin(pitch) * np.array([0., 1., 0.]))
        standing = (stretches or {}).get(side)
        if standing is not None and np.any(standing) and side not in raised:
            planted = _per_stretch(points[:, ankle], standing)
            held = np.flatnonzero(standing)
            floor_line = np.interp(np.arange(len(standing)), held, planted[held, 1])
            planted[:, 1] = np.where(standing, planted[:, 1],
                                     np.maximum(planted[:, 1], floor_line + STEP_CLEAR_M * swing_arc(standing)))
            flat = _unit(_per_stretch(_unit(sole * [1., 0., 1.]), standing) * [1., 0., 1.])
            vector = length * (np.cos(pitch) * flat + np.sin(pitch) * np.array([0., 1., 0.]))
        upper = np.median(np.linalg.norm(points[:, knee] - points[:, hip], axis=1))
        lower = np.median(np.linalg.norm(points[:, ankle] - points[:, knee], axis=1))
        legs.append((hip, knee, ankle, foot, planted, vector, upper, lower, side in raised, across))
    held = [leg for leg, side in zip(legs, sides) if side in straight and side not in raised]
    drop = np.zeros(len(points))
    for hip, _, _, _, planted, _, upper, lower, _, _ in legs:
        offset = points[:, hip] - planted
        rise = np.sqrt(np.maximum((upper + lower - 1e-6) ** 2 - np.sum(offset[:, [0, 2]] ** 2, axis=1), 0.))
        drop = np.maximum(drop, offset[:, 1] - rise)
    out = points.copy()
    out[..., 1] -= drop[:, None]
    if held:
        away = []
        for hip, _, _, _, planted, _, upper, lower, _, _ in held:
            offset = out[:, hip] - planted
            reach = np.linalg.norm(offset, axis=1, keepdims=True)
            away.append(offset / np.maximum(reach, 1e-9) * (STRAIGHT_REACH * (upper + lower) - reach))
        out += np.mean(away, axis=0)[:, None]
    standing = [np.median(leg[4][..., 1] + leg[5][..., 1]) for leg in legs if not leg[8]]  # sole height of the feet on the floor
    floor = min(standing) if standing and len(standing) < len(legs) else None
    for _ in range(KNEE_LIFT_PASSES):
        solved = _solve_legs(points, out, legs)
        if floor is None:
            return solved
        # A knee over a raised foot cannot go through the floor: the body does not sink that far.
        short = np.max([floor + KNEE_CLEAR_M - solved[:, knee, 1]
                        for _, knee, *_, free, _ in legs if free], axis=0)
        if short.max() <= 0.:
            return solved
        out[..., 1] += np.maximum(short, 0.)[:, None]
    return _solve_legs(points, out, legs)


def _solve_legs(points, body, legs):
    out = body.copy()
    for hip, knee, ankle, foot, planted, vector, upper, lower, free, across in legs:
        root = out[:, hip]
        reach = np.linalg.norm(planted - root, axis=1, keepdims=True)
        u = (planted - root) / np.maximum(reach, 1e-9)
        distance = np.clip(reach, abs(upper - lower) + 1e-4, upper + lower - 1e-6)
        out[:, ankle] = root + distance * u
        hint = points[:, knee] - points[:, hip]
        if not free:
            hint = _over_toes(root, out[:, ankle], hint, _unit(np.atleast_2d(vector) * [1., 0., 1.]))  # as the check reads it
        elif across is not None:
            hint = hint - np.sum(hint * across, axis=1, keepdims=True) * across
        out[:, knee] = two_bone(root, out[:, ankle], hint, upper, lower)
        out[:, foot] = out[:, ankle] + vector
    return out


def technique_target(pose, execution):
    """The fit reference under as much of the approved ``execution`` as leaves the movement the one reconstructed.

    A rule that moves a limb or the trunk past ``motion_change``'s limits (mirroring two feet that pedal in turn,
    say) is dropped, and the drop is recorded with the movement's other source decisions. The returned pose's
    ``execution`` is what was really imposed, so every later stage and check follows it.
    """
    dropped = []
    while True:
        target = _imposed(pose, execution)
        if target is pose:
            break
        at = [lambda name, joints=joints: joints[:, pose.joint_names.index(name)]
              for joints in (pose.joints, target.joints)]
        changes = motion_change(*at, pose.visibility)
        rules = {"legs": (("legs", "mirrored"), ("stance", "stationary_bilateral")),
                 "arms": (("arms", "mirrored"),), "torso": (("torso", "sagittal"),)}
        broken = next(((rule, *changes[group]) for group, options in rules.items() if changes[group][0] > 1
                       for rule, value in options if getattr(execution, rule) == value), None)
        if broken is None:
            break
        rule, excess, what = broken
        execution = replace(execution, **{rule: "unconstrained"})
        dropped.append(dropped_rule(rule, excess, what))
    if dropped:
        target = replace(target, source_repairs=target.source_repairs + tuple(dropped))
    if pose.body_line == "knees_to_shoulders":
        observed = target.observed_joints if target.observed_joints is not None else pose.joints
        target = replace(target, joints=straight_from_knees(target.joints, target.joint_names),
                         observed_joints=observed)
    return target


def straight_from_knees(points, names):
    """``points`` with hips held straight: knees, hips and shoulders on one line in every frame.

    The line is knee to shoulder, both seen far better than the hip between them. The thighs turn about the
    knee line and the trunk about the hip line, so bones and both knees stay exactly put. The arms move with
    their shoulders without turning: the camera saw which way they point, and turning them with a trunk
    that was never bent would carry the hands away from where it saw them.
    """
    names, out = list(names), points.copy()
    knees, hips, shoulders = ([names.index(f"{side}_{part}") for side in ("left", "right")]
                              for part in ("knee", "hip", "shoulder"))
    lower = {f"{side}_{part}" for side in ("left", "right") for part in ("knee", "ankle", "foot")}
    above = [i for i, name in enumerate(names) if name not in lower]  # the pelvis, hips and everything on them
    trunk = [i for i in above if i not in hips]
    arms = [(names.index(f"{side}_shoulder"), [names.index(n) for n in (f"{side}_{part}" for part in
             ("elbow", "wrist", "hand")) if n in names]) for side in ("left", "right")]

    def turn(frame, moved, pair, start, end, along):
        """Rotate ``moved`` about the ``pair`` joint line until start->end points ``along``, seen down that line."""
        centre = frame[pair].mean(axis=0)
        axis = frame[pair[0]] - frame[pair[1]]
        axis /= np.linalg.norm(axis)
        a, b = (v - axis * (v @ axis) for v in (end - start, along))
        angle = np.arctan2(np.cross(a, b) @ axis, a @ b)
        frame[moved] = centre + Rotation.from_rotvec(axis * angle).apply(frame[moved] - centre)

    for frame in out:
        hanging = [frame[limb] - frame[shoulder] for shoulder, limb in arms]
        along = frame[shoulders].mean(axis=0) - frame[knees].mean(axis=0)
        turn(frame, above, knees, frame[knees].mean(axis=0), frame[hips].mean(axis=0), along)
        turn(frame, trunk, hips, frame[hips].mean(axis=0), frame[shoulders].mean(axis=0), along)
        for (shoulder, limb), offsets in zip(arms, hanging):
            frame[limb] = frame[shoulder] + offsets
    return out


def _imposed(pose, execution):
    """Build the fit reference before optimization. Preserve original observations and contact masks."""
    from . import rig
    from ..contracts import Execution
    if pose.stepping and execution.stance == "stationary_bilateral":
        raise ValueError("source shows a foot leaving the ground in a stationary stance")
    if pose.stepping and execution.legs == "mirrored":
        raise ValueError("source shows independent steps in a mirrored stance")
    if execution == Execution():
        return pose
    names = pose.joint_names
    skeleton = rig.build_rig(pose.joints, names)
    target = bilateral_reference(pose.joints, names, execution, pose.visibility)
    target = rig.forward(rig.observed_params(target, skeleton), skeleton)
    if execution.torso == "sagittal" and "BENCH" in pose.equipment:
        target = stationary_support_frame(target, names)
    if execution.stance == "stationary_bilateral":
        feet = ("left_foot", "right_foot")
        # A foot the source never shows follows the approved stance; a seen, lifting foot contradicts it.
        frame_s = (pose.times_s[-1] - pose.times_s[0]) / max(len(pose.times_s) - 1, 1)
        brief = max(2, int(round(LIFT_SECONDS / max(frame_s, 1e-9))))
        if any(lifted(np.asarray((pose.observed_contact or {}).get(name, True)), brief) for name in feet):
            raise ValueError("source shows a foot leaving the ground in a stationary stance")
        # Anchored at the ankles: a sole pitching with the shin moves the toe, not the ankle.
        centre = target[:, [names.index(name) for name in ("left_ankle", "right_ankle")]].mean(axis=1)
        # Planted feet do not move at all; vertical drift left in them would be absorbed by bending the knees.
        target += (np.median(centre, axis=0) - centre)[:, None]
    if feet_stay_down(replace(pose, execution=execution)):
        # squaring the pelvis leaves its bones a few micrometres uneven, which playback rejects
        target = plant_mirrored(target, names, execution, straight=pose.straight_legs)
        # Squaring the pelvis leaves its bones micrometres uneven, which playback rejects. Evened out last:
        # doing it before planting moves the legs by far more than it repairs.
        target = rig.forward(rig.observed_params(target, skeleton), skeleton)
    elif execution.stance == "stationary_bilateral":
        target = plant_feet(target, names, straight=pose.straight_legs)
    return replace(pose, joints=target, execution=execution, observed_joints=pose.joints)
