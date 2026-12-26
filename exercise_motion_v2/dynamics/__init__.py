"""Physics motion generator: smooth periodic fit of the evidence, then a whole-body controller simulated in MuJoCo.

``generate`` returns the simulated motion in the pipeline's own frame. It decides nothing about acceptance beyond the
facts in ``checks``: a fall, solver failure or broken limit is a failed check, never a silent result.
Seam for extensions (contacts, dynamics, equipment): ``scene.py`` builds supports and implements, ``humanoid.py`` the
body, ``reference.py`` the contact schedule, ``control.py`` the controller.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field, replace

import numpy as np
from scipy.spatial.transform import Rotation

from ..contacts import chosen_contacts
from ..contracts import SMPL_NAMES, Check
from ..implements import grip_rotations
from ..physics.grip import Handle, palm_center
from ..physics.grip_held import obstacle_gaps, select_held
from ..physics.hold import hold_bar
from ..physics.support import LIMB_PENETRATION_LIMIT_M, PENETRATION_LIMIT_M
from .humanoid import GROUP_OF_JOINT
from .quality import posture
from .replay import record
from .scene import spec_from_payload
from .simulate import MAX_CYCLES, STEADY_M, run_balance
from .smooth import FitInput, fit_motion

OWNER = "dynamics"
RANGE_LIMIT_DEG = 1.0  # the controller keeps joints inside their range; more than this is a solver failure
SNAG = 3.  # a hand or ankle accelerating this many times harder than any of them does in the input was caught on something
ENDS_STILL = .001   # m per frame squared: below this nothing has been caught, however still the input was
# a simulated elbow or knee may give way to a support or balance, not leave the movement it was asked to make
BEND_DEPARTURE_DEG = 45.
BENDS = tuple(tuple(SMPL_NAMES.index(f'{side}_{n}') for n in limb) for side in ('left', 'right')
              for limb in (('shoulder', 'elbow', 'wrist'), ('hip', 'knee', 'ankle')))
ENDS = tuple(SMPL_NAMES.index(n) for n in ('left_wrist', 'right_wrist', 'left_ankle', 'right_ankle'))
WRAPPED = ('BARBELL', 'CABLE', 'BAR')  # implements whose handle both closed hands go round
WRIST_DEVIATION = np.radians(30)  # sideways wrist range, the humanoid's own
HAND_WIDTH_M = .076  # wrists closer than this are clasped: the line between them is not a handle
ON_BAR_M = .08  # a palm farther than this from the simulated bar is not holding it


@dataclass(frozen=True)
class Motion:
    """The simulated motion, in the frame of the candidate's kinematic fit."""
    joints: np.ndarray      # (T,24,3)
    implements: np.ndarray  # (T,n,6): centre and axis of each simulated dumbbell or bar
    foot_sides: np.ndarray  # (T,2,3): drawn shoe side axis, left and right
    pads: np.ndarray        # (p,10): top-face centre, quaternion xyzw, half sizes of each support as simulated
    smooth: np.ndarray      # (T,24,3): the controller's input
    floor_y: float
    metrics: dict
    smooth_info: dict
    anchors: dict = field(default_factory=dict)   # where each side's strap or cable is fixed, as simulated
    fixtures: tuple = ()                          # drawn equipment fixed to the room (bar, sled and rails)
    wraps: bool = False                           # both hands go round one handle, along the line between the wrists
    replay: bytes = b""                           # the simulation's exact input and code revision (``replay``)


def generate(inp: FitInput, *, cycles: int = MAX_CYCLES) -> Motion:
    candidate = inp.candidate
    pose, clip = candidate.pose, candidate.clip
    smooth = fit_motion(inp)
    turn = np.asarray(smooth["world_rotation"])
    names = tuple(pose.joint_names)
    if ("BARBELL" in pose.equipment and pose.bar_position != "upper_back"
            and select_held(smooth["joints"], names, "BARBELL").clearance_m < -LIMB_PENETRATION_LIMIT_M):
        # the fit follows the pictures joint by joint and has put the bar in the hands into the head or trunk: the
        # simulated bar would collide with them and be thrown to the wrong side. A clear path is left as fitted.
        smooth["joints"] = hold_bar(smooth["joints"], names, 1. / float(np.median(np.diff(inp.times))), loop=True)
    spec = spec_from_payload(
        candidate.meta["render"], list(pose.joint_names), candidate.fit.joints, equipment=pose.equipment,
        bar_position=pose.bar_position, ground_contact=clip.ground_contact,
        stands=any(c.surface == "floor" for c in candidate.fit.contacts), load_kg=clip.load_kg, bar_kg=clip.bar_kg)
    spec["idle_legs"] = smooth["info"]["idle_legs"]
    if "BARBELL" in pose.equipment:
        left, right = (palm_center(smooth["joints"], tuple(pose.joint_names), side) for side in ("left", "right"))
        spec["bar_grip_m"] = float(np.median(np.linalg.norm(right - left, axis=1)))

    def simulate(reference):
        scene = copy.deepcopy(spec)  # the run writes into its scene, so each run starts from the same one
        args = (reference, candidate.fit.joints, list(pose.joint_names), inp.times, scene, inp.contacts,
                turn, inp.floor, bearing_limbs(candidate))
        recorded = record(args, cycles)
        out = run_balance(*args, cycles=cycles)
        out["scene"], out["recorded"] = scene, recorded
        out["metrics"]["implement_in_body_cm"] = round(100 * implement_in_body(
            out["joints"], names, out["implements"], scene["objects"]), 1)
        return out

    if "BARBELL" in pose.equipment and pose.bar_position != "upper_back":
        smooth["joints"], out = clear_of_body(simulate, smooth["joints"], names,
                                              1. / float(np.median(np.diff(inp.times))))
    else:
        out = simulate(smooth["joints"])
    spec, recorded = out["scene"], out["recorded"]
    # back from the turned frame the generator works in: p_turned = p @ turn.T; a symmetric body then faces the way the candidate does
    if pose.execution.legs == "mirrored":  # a split or one-legged stance has no left-right line to square by
        turn = turn @ squared(out["joints"] @ turn, candidate.fit.joints, tuple(pose.joint_names))
    held = out["implements"]
    held = np.concatenate([held[..., :3] @ turn, held[..., 3:] @ turn], axis=-1)
    joints = out["joints"] @ turn
    bar = held[:, 0] if "BARBELL" in pose.equipment else None
    wraps = wraps_handle(joints, tuple(pose.joint_names), spec["objects"], bar)
    if wraps:
        joints = wrap_hands(joints, tuple(pose.joint_names))
    pads = out["pads"].copy()
    if len(pads):
        pads[:, :3] = pads[:, :3] @ turn
        pads[:, 3:7] = (Rotation.from_matrix(turn.T) * Rotation.from_quat(pads[:, 3:7])).as_quat()
    anchors = {side: np.asarray(a) @ turn for side, a in out["equipment"]["anchors"].items()}
    if bar is not None:  # a bar carried on the back is not tied to the hands, so nothing else keeps them on it
        out["metrics"]["palms_off_bar_cm"] = round(100 * palms_off_bar(joints, tuple(pose.joint_names), bar), 1)
    return Motion(joints, held, out["foot_sides"] @ turn, pads, smooth["joints"] @ turn, inp.floor,
                  out["metrics"], smooth["info"], anchors, _turned(out["equipment"]["fixed"], turn), wraps, recorded)


def clear_of_body(simulate, reference: np.ndarray, names, fps: float) -> tuple[np.ndarray, dict]:
    """``(reference, outcome)`` of simulating a bar held in the hands. The body solves its arms a few centimetres from
    the reference the bar was cleared on, so a bar passing close to the head can hit it after all: the reference is
    then cleared by what was lost and simulated once more, and whichever leaves the bar less inside the body stays."""
    out = simulate(reference)
    inside = out["metrics"]["implement_in_body_cm"] / 100
    if inside <= LIMB_PENETRATION_LIMIT_M:
        return reference, out
    cleared = hold_bar(reference, names, fps, loop=True,
                       clearance=select_held(reference, names, "BARBELL").clearance_m + inside)
    again = simulate(cleared)
    if again["metrics"]["implement_in_body_cm"] < out["metrics"]["implement_in_body_cm"]:
        return cleared, again
    return reference, out


def _wrist_line(joints: np.ndarray, names) -> np.ndarray:
    """(T,3) left wrist to right wrist."""
    return joints[:, names.index("right_wrist")] - joints[:, names.index("left_wrist")]


def palms_off_bar(joints: np.ndarray, names, bar: np.ndarray) -> float:
    """Metres the farther palm typically is from the shaft of a ``bar`` (T,6: centre, axis)."""
    axis = bar[:, 3:] / np.linalg.norm(bar[:, 3:], axis=1, keepdims=True)
    off = []
    for side in ("left", "right"):
        reach = palm_center(joints, names, side) - bar[:, :3]
        off.append(np.median(np.linalg.norm(reach - axis * np.sum(reach * axis, axis=1, keepdims=True), axis=1)))
    return float(max(off))


def wraps_handle(joints: np.ndarray, names, objects, bar: np.ndarray | None = None) -> bool:
    """One handle declared in both hands, and the hands really there: apart, and on the ``bar`` (T,6: centre, axis)
    where one was simulated (a bar carried on the back is not tied to them)."""
    if not any(o["kind"] in WRAPPED and {"left_hand", "right_hand"} <= set(o["contacts"]) for o in objects):
        return False
    if bar is not None and palms_off_bar(joints, names, bar) > ON_BAR_M:
        return False
    return float(np.linalg.norm(_wrist_line(joints, names), axis=1).min()) >= HAND_WIDTH_M


def wrap_hands(joints: np.ndarray, names) -> np.ndarray:
    """Each hand turned at the wrist to cross the handle squarely. A closed hand goes round a handle; left to itself it
    only continues the forearm. The turn stops at the wrist's sideways range, and never bends the wrist past it."""
    out = joints.copy()
    axis = _wrist_line(joints, names)
    axis = axis / np.linalg.norm(axis, axis=1, keepdims=True)
    for side in ("left", "right"):
        elbow, wrist, hand = (names.index(f"{side}_{n}") for n in ("elbow", "wrist", "hand"))
        along = joints[:, hand] - joints[:, wrist]
        forearm = joints[:, wrist] - joints[:, elbow]
        square = along - axis * np.sum(along * axis, axis=1, keepdims=True)
        normal = np.cross(along, square)
        length = np.linalg.norm(normal, axis=1, keepdims=True)
        angle = np.arctan2(length[:, 0], np.sum(along * square, axis=1))
        turn = normal / np.maximum(length, 1e-12) * angle[:, None]
        turned = lambda share: Rotation.from_rotvec(turn * share[:, None]).apply(along)
        bend = lambda v: np.arccos(np.clip(np.sum(v * forearm, axis=1) / np.maximum(
            np.linalg.norm(v, axis=1) * np.linalg.norm(forearm, axis=1), 1e-12), -1, 1))
        limit = np.maximum(bend(along), WRIST_DEVIATION)
        low, high = np.zeros(len(joints)), np.minimum(1, WRIST_DEVIATION / np.maximum(angle, 1e-12))
        share = np.where(bend(turned(high)) <= limit, high, 0.)
        for _ in range(20):  # the largest allowed turn where the whole one bends too far
            middle = (low + high) / 2
            allowed = bend(turned(middle)) <= limit
            low, high = np.where(allowed, middle, low), np.where(allowed, high, middle)
        out[:, hand] = joints[:, wrist] + turned(np.maximum(share, low))
    return out


def squared(made: np.ndarray, reference: np.ndarray, names) -> np.ndarray:
    """Turn about gravity (row vectors, ``p @ R``) that faces ``made`` the way ``reference`` was squared to the world.

    The fit follows the pictures, whose estimated camera leaves the whole body and its bar a few degrees askew.
    Only a body whose left-right line is level has a heading; a larger difference is not a squaring error.
    """
    headings = []
    for joints in (made, reference):
        across = np.median(sum(joints[:, names.index(f"left_{n}")] - joints[:, names.index(f"right_{n}")]
                               for n in ("hip", "shoulder", "foot")), axis=0)
        if abs(across[1]) > .5 * np.linalg.norm(across):
            return np.eye(3)
        headings.append(np.arctan2(across[0], across[2]))
    turn = (headings[1] - headings[0] + np.pi) % (2 * np.pi) - np.pi
    if abs(turn) > np.radians(20):
        return np.eye(3)
    return Rotation.from_euler("y", turn).as_matrix().T


def implement_in_body(joints: np.ndarray, names, held: np.ndarray, objects) -> float:
    """Metres the shaft of a held bar or dumbbell reaches into the head, trunk or a leg (arms hold it, so not them)."""
    shafts = [o for o in objects if o["kind"] in ("DUMBBELL", "BARBELL")]
    handles = {}
    for k, obj in enumerate(shafts):  # the simulated implements come first, in the scene's order
        shaft = min(obj["parts"], key=lambda p: p["radius"])  # not the plates: their rims rest against a body
        half = max(abs(shaft[end][0]) for end in ("start", "end"))
        centre, axis = held[:, k, :3], held[:, k, 3:] / np.linalg.norm(held[:, k, 3:], axis=1, keepdims=True)
        handles[k] = Handle(centre - axis * half, centre + axis * half, centre, shaft["radius"])
    if not handles:
        return 0.
    return max(0., -float(obstacle_gaps(joints, names, handles, False).min()))


def _turned(objects, turn) -> tuple:
    """Scene objects from the generator's turned frame back into the fit frame."""
    back = Rotation.from_matrix(turn.T)
    return tuple(dict(o, poses=[dict(translation=(np.asarray(p["translation"]) @ turn).tolist(),
                                     quaternionXYZW=(back * Rotation.from_quat(p["quaternionXYZW"])).as_quat().tolist())
                                for p in o["poses"]]) for o in objects)


def bearing_limbs(candidate) -> set[str]:
    """Limbs the exercise itself declares to carry weight on something."""
    pose = candidate.pose
    return {GROUP_OF_JOINT[joint] for row, joints in chosen_contacts(candidate.clip.contacts, pose.joints, pose.joint_names)
            if row[4] == "bears" for joint in joints}


def bend_departure(motion: Motion) -> float:
    """Degrees the worst elbow or knee bends differently from the controller's input, sustained over a tenth of the loop."""
    if motion.joints is None:
        return 0.
    def bends(J):
        def one(a, b, c):
            u, v = J[:, a] - J[:, b], J[:, c] - J[:, b]
            cos = (u * v).sum(1) / np.maximum(np.linalg.norm(u, axis=1) * np.linalg.norm(v, axis=1), 1e-9)
            return np.degrees(np.arccos(np.clip(cos, -1, 1)))
        return np.array([one(*limb) for limb in BENDS])
    return float(np.percentile(np.abs(bends(motion.joints) - bends(motion.smooth)), 90, axis=1).max())


def checks(motion: Motion) -> tuple[Check, ...]:
    m = motion.metrics
    fell = m["fell"]
    penetration = m["worst_penetration_cm"] / 100
    violation = m["joint_range_violation_deg"]
    inside = m.get("implement_in_body_cm", 0.) / 100
    changes = m["cycle_change_cm"]  # empty when no second cycle was completed
    change = changes[-1] / 100 if changes else 0.
    steady = not fell and bool(changes) and change < STEADY_M
    return (
        Check("physics_steady_state", steady, change, STEADY_M, OWNER),
        Check("physics_implement_in_body_m", inside <= LIMB_PENETRATION_LIMIT_M, inside, LIMB_PENETRATION_LIMIT_M, OWNER),
        Check("physics_hands_on_bar_m", m.get("palms_off_bar_cm", 0.) / 100 <= ON_BAR_M,
              m.get("palms_off_bar_cm", 0.) / 100, ON_BAR_M, OWNER),
        Check("physics_stays_up", fell is None, 0. if fell is None else float(fell["t"]), 0., OWNER),
        Check("physics_solver", m["qp_infeasible_steps"] == 0, float(m["qp_infeasible_steps"]), 0., OWNER),
        Check("physics_follows_input_deg", (departed := bend_departure(motion)) <= BEND_DEPARTURE_DEG, departed,
              BEND_DEPARTURE_DEG, OWNER),
        Check("physics_penetration_m", penetration <= PENETRATION_LIMIT_M, penetration, PENETRATION_LIMIT_M, OWNER),
        Check("physics_joint_range_deg", violation <= RANGE_LIMIT_DEG, violation, RANGE_LIMIT_DEG, OWNER),
    )


def notes(motion: Motion) -> list[str]:
    """What the simulation assumed or exceeded; reported with the candidate."""
    m = motion.metrics
    out = [f"physics_assumed:{row}" for row in (*m["assumed"], *m["unsupported_equipment"])]
    if m["torque_peak_fraction_max"] > 1:
        out.append(f"above_realistic_strength:{m['torque_peak_fraction_max']:.2f}x:"
                   + "+".join(sorted(n for n, f in m["torque_peak_fraction"].items() if f > 1)))
    if m["fell"]:
        out.append(f"physics_fall:{m['fell']['why']}@{m['fell']['t']}s")
    if motion.joints is None:
        return out
    given, made = (_peak_acceleration(J) for J in (motion.smooth, motion.joints))
    out += [f"end_snag:{SMPL_NAMES[j]}:{a / given.max():.0f}x" for j, a in zip(ENDS, made) if a > max(SNAG * given.max(), ENDS_STILL)]
    depth = m.get("implement_in_pad_cm", 0.)
    if depth > 100 * PENETRATION_LIMIT_M:
        out.append(f"implement_in_pad:{depth}cm")
    for side in ("left", "right"):  # a wrist bent further, most of the time, than the input ever had it
        given, made = (_wrist_bend(J, side) for J in (motion.smooth, motion.joints))
        if np.median(made) > given.max():
            out.append(f"wrist_bent:{side}:{np.median(made):.0f}deg>{given.max():.0f}deg")
    return out


def _peak_acceleration(joints: np.ndarray) -> np.ndarray:
    ends = joints[:, ENDS]
    return np.linalg.norm(np.roll(ends, -1, 0) - 2 * ends + np.roll(ends, 1, 0), axis=-1).max(0)


def _wrist_bend(joints: np.ndarray, side: str) -> np.ndarray:
    """(T,) angle in degrees between the forearm and the hand."""
    elbow, wrist, hand = (joints[:, SMPL_NAMES.index(f"{side}_{n}")] for n in ("elbow", "wrist", "hand"))
    u, v = wrist - elbow, hand - wrist
    cosine = (u * v).sum(1) / np.maximum(np.linalg.norm(u, axis=1) * np.linalg.norm(v, axis=1), 1e-9)
    return np.degrees(np.arccos(np.clip(cosine, -1, 1)))


def drawn_pads(pads: list, motion: Motion) -> list:
    """The inferred pads moved to where the body really rested on them. Unchanged when the numbers differ."""
    if not len(motion.pads) or len(pads) != len(motion.pads):
        return pads
    out = []
    for pad in pads:
        row = min(motion.pads, key=lambda row: np.linalg.norm(row[:3] - pad.center))
        out.append(replace(pad, center=row[:3], axes=Rotation.from_quat(row[3:7]).as_matrix(), half_x=float(row[7]),
                           half_z=float(row[9])))
    return out


def _draw_grip(payload: dict, objects: list) -> None:
    """Palms turned round the handle (``boneSides`` of the hands), and the handle where the delivered hands are."""
    names = tuple(payload["jointNames"])
    joints = np.array([[frame["joints"][n] for n in names] for frame in payload["frames"]])
    axis = _wrist_line(joints, names)
    axis /= np.linalg.norm(axis, axis=1, keepdims=True)
    for side in ("left", "right"):
        along = joints[:, names.index(f"{side}_hand")] - joints[:, names.index(f"{side}_wrist")]
        along /= np.linalg.norm(along, axis=1, keepdims=True)
        across = axis - along * np.sum(axis * along, axis=1, keepdims=True)
        across /= np.linalg.norm(across, axis=1, keepdims=True)
        for frame, row in zip(payload["frames"], across):
            frame["boneSides"][f"{side}_wrist->{side}_hand"] = row.tolist()
    palms = {side: palm_center(joints, names, side) for side in ("left", "right")}
    for item in objects:
        if item["kind"] not in WRAPPED or not {"left_hand", "right_hand"} <= set(item.get("contacts", {})):
            continue
        if item["kind"] == "CABLE":  # a bar is simulated; a cable handle goes where the hands are
            item["poses"] = [dict(translation=p.tolist(), quaternionXYZW=q.tolist()) for p, q in
                             zip((palms["left"] + palms["right"]) / 2, grip_rotations(axis), strict=True)]
        for side, palm in palms.items():
            x = [(p - np.array(pose["translation"])) @ Rotation.from_quat(pose["quaternionXYZW"]).apply([1., 0, 0])
                 for p, pose in zip(palm, item["poses"])]
            item["contacts"][f"{side}_hand"] = [float(np.median(x)), 0, 0]


def draw(payload: dict, motion: Motion, shift: np.ndarray) -> None:
    """Make the payload show what was simulated: implements, anchors, fixtures and shoe sides. ``shift`` is the payload's centring of the
    motion. Supports are passed in before the scene is drawn (``drawn_pads``)."""
    scene = (payload.get("equipmentConstraints") or {}).get("scene") or {}
    objects = scene.get("objects", [])
    held = sorted((o for o in objects if o["kind"] in ("DUMBBELL", "BARBELL")), key=lambda o: sorted(o["contacts"])[0])
    if len(held) != motion.implements.shape[1]:
        raise ValueError(f"payload draws {len(held)} implements, the simulation had {motion.implements.shape[1]}")
    for k, item in enumerate(held):
        item["poses"] = [
            dict(translation=(row[:3] + shift).tolist(), quaternionXYZW=Rotation.align_vectors(
                [row[3:] / np.linalg.norm(row[3:])], [[1, 0, 0]])[0].as_quat().tolist())
            for row in motion.implements[:, k]]
    for item in objects:
        sides = sorted({k.split("_")[0] for k in item.get("contacts", {})} & set(motion.anchors))
        if sides and item.get("tetherAnchor") is not None:
            item["tetherAnchor"] = (np.mean([motion.anchors[s] for s in sides], axis=0) + shift).tolist()
    if motion.wraps:
        _draw_grip(payload, objects)
    if motion.fixtures:
        count = len(payload["frames"])
        constraints = payload.get("equipmentConstraints") or {}
        scene = constraints.get("scene") or dict(version=1, provenance="inferred", objects=[])
        added = [dict(o, poses=[dict(p, translation=(np.asarray(p["translation"]) + shift).tolist()) for p in
                                (o["poses"] if len(o["poses"]) in (1, count) else
                                 [o["poses"][i % len(o["poses"])] for i in range(count)])])
                 for o in motion.fixtures]
        payload["equipmentConstraints"] = dict(constraints, scene=dict(scene, objects=[*scene["objects"], *added]))
    # the drawn shoe cannot derive its side when the foot points up: take it from the simulated foot body
    for t, frame in enumerate(payload["frames"]):
        for s, side in enumerate(("left", "right")):
            forward = np.array(frame["shoeOrientation"][side]["forward"])
            v = motion.foot_sides[t, s]
            v = v - forward * (v @ forward)
            v = (v / np.linalg.norm(v)).tolist()
            frame["shoeOrientation"][side]["side"] = v
            frame["boneSides"][f"{side}_ankle->{side}_foot"] = v
