"""Contacts of the body with its supports, and the one limb solver that holds them.

See docs/motion_v2/contact_model.md. A planted part does not move on its surface; a sliding part stays
on the surface and is free along it.
"""
from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation


def runs_cyclic(mask: np.ndarray) -> list[np.ndarray]:
    """Contiguous true frame indices, treating contact across the loop seam as one stance."""
    if mask.all():
        return [np.arange(len(mask))]
    order = np.roll(np.arange(len(mask)), -int(np.argmin(mask)))
    edges = np.flatnonzero(np.diff(np.r_[False, mask[order], False]))
    return [order[a:b] for a, b in zip(edges[::2], edges[1::2])]


def sole_pitch(side: str) -> float:
    """Ankle->toe pitch (radians) of a flat sole, from the native foot's heel and toe."""
    from .physics.native_foot import load_native_feet
    from .physics.shoe import flat_pitch
    return flat_pitch(load_native_feet()[side])


def out_of_the_chest(left_to_right: np.ndarray, up_the_trunk: np.ndarray) -> np.ndarray:
    """The way the front of the body faces (the way the toes of a standing body point)."""
    return np.cross(up_the_trunk, left_to_right)


def two_bone(root, end, bend_hint, upper, lower):
    """Middle joint (T,3) of a two-bone limb between ``root`` and a reachable ``end``.

    ``bend_hint`` points from the root toward the side the joint bends to; only its part across the
    root-to-end line is used. Lengths are (T,1) or scalars.
    """
    span = np.maximum(np.linalg.norm(end - root, axis=1, keepdims=True), 1e-9)
    axis = (end - root) / span
    bend = bend_hint - np.sum(bend_hint * axis, axis=1, keepdims=True) * axis
    bend /= np.maximum(np.linalg.norm(bend, axis=1, keepdims=True), 1e-9)
    along = (upper ** 2 - lower ** 2 + span ** 2) / (2 * span)
    return root + along * axis + np.sqrt(np.maximum(upper ** 2 - along ** 2, 0.)) * bend


# Declared contacts: rows of (part, count, on, onBodyPart, role, when). The model chooses the words;
# code chooses sides and geometry. Body part -> the joint that stands for it, and whether it has two sides.
CONTACT_PARTS = {"foot": ("foot", True), "toes": ("foot", True), "heel": ("ankle", True), "shin": ("knee", True),
                 "knee": ("knee", True), "thigh": ("hip", True), "hip": ("hip", True), "shoulder": ("shoulder", True),
                 "elbow": ("elbow", True), "forearm": ("elbow", True), "hand": ("wrist", True),
                 "lower_back": ("spine1", False), "upper_back": ("spine3", False), "front_torso": ("spine2", False),
                 "side_torso": ("spine2", False), "head": ("head", False)}
CONTACT_TARGETS = ("floor", "wall", "bench_or_box", "bar", "handle", "ball", "body")
CONTACT_FIELDS = {"part": tuple(CONTACT_PARTS), "count": ("one", "both"), "on": CONTACT_TARGETS,
                  "onBodyPart": ("none", *CONTACT_PARTS), "role": ("bears", "grips", "touches"),
                  "when": ("throughout", "part_of_repetition")}
FLOOR_JOINTS = ("foot", "ankle", "knee", "wrist", "elbow")    # joints physics can hold on the floor
TRUNK_PARTS = ("lower_back", "upper_back", "front_torso", "side_torso", "hip")  # weight on these fixes the root
TRUNK_TARGETS = ("floor", "wall", "bench_or_box")  # supports that cannot move
SPREAD_M = .05               # resting places farther than this off one line fix the trunk's turn too


def trunk_joints(rows, targets=TRUNK_TARGETS) -> tuple[str, ...]:
    """Joints the trunk rests on (on one of ``targets``) for the whole repetition."""
    joints = []
    for part, _, on, _, role, when in rows:
        if part in TRUNK_PARTS and on in targets and role == "bears" and when == "throughout":
            base, sided = CONTACT_PARTS[part]
            joints += [f"left_{base}", f"right_{base}"] if sided else [base]
    return tuple(dict.fromkeys(joints))


LIMBS = (("shoulder", ("elbow", "wrist", "hand")), ("hip", ("knee", "ankle", "foot")))


def _fastest(path: np.ndarray) -> float:
    return float(np.linalg.norm(np.diff(path, axis=0), axis=1).max(initial=0.0))


def hold_trunk(points: np.ndarray, names, rows) -> np.ndarray:
    """A trunk that bears on a fixed support does not travel: one rigid transform per frame.

    Articulation is untouched. Travel of the reconstructed pelvis under a resting trunk is camera-depth
    noise. So is its roll about its own length once three places that are not in line are resting. Pitch
    and side tilt are left alone: the spine bends between those places, so a change in their arrangement
    is not a turn of the body, and undoing it as one swings everything that does not rest.
    """
    joints = [name for name in trunk_joints(rows) if name in names]
    if not joints:
        return points
    held = points[:, [names.index(name) for name in joints]]
    centre = held.mean(axis=1)
    shape = held - centre[:, None]
    rest = np.median(shape, axis=0)
    moved = points - centre[:, None]
    if np.linalg.svd(rest, compute_uv=False)[1:2].sum() > SPREAD_M:
        length = np.median(points[:, names.index("spine3")] - points[:, names.index("pelvis")], axis=0)
        length /= max(float(np.linalg.norm(length)), 1e-9)
        across = shape - (shape @ length)[..., None] * length
        resting = rest - (rest @ length)[:, None] * length
        roll = np.arctan2(np.sum(np.cross(across, resting) @ length, axis=1),
                          np.sum(across * resting, axis=(1, 2)))
        moved = moved @ Rotation.from_rotvec(roll[:, None] * length).as_matrix().transpose(0, 2, 1)
        # A limb turns with the trunk only where that does not speed it up: a turn that removes the
        # reconstruction's wobble slows the fastest step of the hand or foot, one that invents motion raises it.
        for anchor, chain in LIMBS:
            for side in ("left", "right"):
                limb = [f"{side}_{part}" for part in (anchor, *chain)]
                if all(part in names for part in limb):
                    root, *below = (names.index(part) for part in limb)
                    end = below[1]  # wrist or ankle
                    kept = moved[:, root, None] + points[:, below] - points[:, root, None]
                    if _fastest(kept[:, 1]) < _fastest(moved[:, end]):
                        moved[:, below] = kept
    return moved + np.median(centre, axis=0)


def chosen_contacts(rows, points: np.ndarray, names):
    """Yield (row, the joints that stand for it). Where one side of a pair is declared, the floor takes the
    lowest one and anything else the stillest of what remains."""
    index = {name: i for i, name in enumerate(names)}

    def height(joint):
        return float(np.median(points[:, index[joint], 1]))

    def travel(joint):
        return float(np.linalg.norm(np.ptp(np.percentile(points[:, index[joint]], (5, 95), axis=0), axis=0)))

    taken = {}
    for row in sorted(rows, key=lambda row: (row[2] != "floor", row)):
        part, count, on = row[:3]
        base, sided = CONTACT_PARTS[part]
        pair = [f"left_{base}", f"right_{base}"] if sided else [base]
        free = [j for j in pair if j in index and j not in taken.get(part, ())]
        chosen = free if count == "both" or not sided else sorted(free, key=height if on == "floor" else travel)[:1]
        taken.setdefault(part, set()).update(chosen)
        yield row, chosen


def holding_rows(rows, raised_feet: bool) -> tuple:
    """The declared contacts the floor can hold: without the foot claims a measured gravity has ruled out."""
    return tuple(row for row in rows if not (raised_feet and row[2] == "floor"
                                             and CONTACT_PARTS[row[0]][0] in ("foot", "ankle")))


def floor_supports(rows, points: np.ndarray, names) -> dict[str, bool]:
    """Joint -> whether it is declared to bear on the floor all the time, for every joint declared to bear there."""
    out: dict[str, bool] = {}
    for (part, _, on, _, role, when), chosen in chosen_contacts(rows, points, names):
        if on == "floor" and role == "bears" and CONTACT_PARTS[part][0] in FLOOR_JOINTS:
            for joint in chosen:
                out[joint] = out.get(joint, False) or when == "throughout"
    return out


def resolve_contacts(rows, points: np.ndarray, names) -> tuple[dict, dict, tuple[str, ...]]:
    """(joint -> bears on the floor, sole -> "floor" | "surface" to anchor, contacts that are not enforced).

    Sides are chosen by ``chosen_contacts``. Every declared contact is either enforced or listed.
    """
    index = {name: i for i, name in enumerate(names)}
    floor, soles, unenforced, taken = {}, {}, [], {}
    for (part, count, on, other, role, when), chosen in chosen_contacts(rows, points, names):
        label = f"{part}_on_{other if on == 'body' else on}:{role}:{when}"
        base, sided = CONTACT_PARTS[part]
        taken.setdefault(part, set()).update(chosen)
        held = part in TRUNK_PARTS and on in TRUNK_TARGETS and role == "bears" and when == "throughout"
        for joint in chosen:
            if role != "bears" or when != "throughout":
                continue
            if on == "floor" and base in FLOOR_JOINTS and part != "toes":
                floor[joint], held = True, True
            if part == "foot" and on in ("floor", "bench_or_box"):
                soles[joint], held = "floor" if on == "floor" else "surface", True
            if on != "floor" and base in FLOOR_JOINTS:
                floor[joint] = False
        if not held:
            unenforced.append(label)
    for part, joints in taken.items():  # the side left out of a one-sided floor or raised support bears nothing
        base, sided = CONTACT_PARTS[part]
        if sided and joints and base in FLOOR_JOINTS:
            for joint in (f"left_{base}", f"right_{base}"):
                if joint in index:
                    floor.setdefault(joint, False)
    return floor, soles, tuple(unenforced)
