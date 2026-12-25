"""Physics motion generator: smooth periodic fit of the evidence, then a whole-body controller simulated in MuJoCo.

``generate`` returns the simulated motion in the pipeline's own frame. It decides nothing about acceptance beyond the
facts in ``checks``: a fall, solver failure or broken limit is a failed check, never a silent result.
Seam for extensions (contacts, dynamics, equipment): ``scene.py`` builds supports and implements, ``humanoid.py`` the
body, ``reference.py`` the contact schedule, ``control.py`` the controller.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

import numpy as np
from scipy.spatial.transform import Rotation

from ..contacts import chosen_contacts
from ..contracts import SMPL_NAMES, Check
from ..physics.grip import Handle, palm_center
from ..physics.grip_held import obstacle_gaps, select_held
from ..physics.hold import hold_bar
from ..physics.support import LIMB_PENETRATION_LIMIT_M, PENETRATION_LIMIT_M
from .humanoid import GROUP_OF_JOINT
from .quality import posture
from .scene import spec_from_payload
from .simulate import CYCLES, run_balance
from .smooth import FitInput, fit_motion

OWNER = "dynamics"
RANGE_LIMIT_DEG = 1.0  # the controller keeps joints inside their range; more than this is a solver failure
SNAG = 3.  # a hand or ankle accelerating this many times harder than any of them does in the input was caught on something
ENDS_STILL = .001   # m per frame squared: below this nothing has been caught, however still the input was
ENDS = tuple(SMPL_NAMES.index(n) for n in ('left_wrist', 'right_wrist', 'left_ankle', 'right_ankle'))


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


def generate(inp: FitInput, *, cycles: int = CYCLES) -> Motion:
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
    out = run_balance(smooth["joints"], candidate.fit.joints, list(pose.joint_names), inp.times, spec, inp.contacts,
                      turn, inp.floor, bearing_limbs(candidate), cycles=cycles)
    # back from the turned frame the generator works in: p_turned = p @ turn.T; a symmetric body then faces the way the candidate does
    if pose.execution.legs == "mirrored":  # a split or one-legged stance has no left-right line to square by
        turn = turn @ squared(out["joints"] @ turn, candidate.fit.joints, tuple(pose.joint_names))
    held = out["implements"]
    held = np.concatenate([held[..., :3] @ turn, held[..., 3:] @ turn], axis=-1)
    pads = out["pads"].copy()
    if len(pads):
        pads[:, :3] = pads[:, :3] @ turn
        pads[:, 3:7] = (Rotation.from_matrix(turn.T) * Rotation.from_quat(pads[:, 3:7])).as_quat()
    anchors = {side: np.asarray(a) @ turn for side, a in out["equipment"]["anchors"].items()}
    out["metrics"]["implement_in_body_cm"] = round(100 * implement_in_body(
        out["joints"] @ turn, tuple(pose.joint_names), held, spec["objects"]), 1)
    return Motion(out["joints"] @ turn, held, out["foot_sides"] @ turn, pads, smooth["joints"] @ turn, inp.floor,
                  out["metrics"], smooth["info"], anchors, _turned(out["equipment"]["fixed"], turn))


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


def checks(motion: Motion) -> tuple[Check, ...]:
    m = motion.metrics
    fell = m["fell"]
    penetration = m["worst_penetration_cm"] / 100
    violation = m["joint_range_violation_deg"]
    inside = m.get("implement_in_body_cm", 0.) / 100
    return (
        Check("physics_implement_in_body_m", inside <= LIMB_PENETRATION_LIMIT_M, inside, LIMB_PENETRATION_LIMIT_M, OWNER),
        Check("physics_stays_up", fell is None, 0. if fell is None else float(fell["t"]), 0., OWNER),
        Check("physics_solver", m["qp_infeasible_steps"] == 0, float(m["qp_infeasible_steps"]), 0., OWNER),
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
