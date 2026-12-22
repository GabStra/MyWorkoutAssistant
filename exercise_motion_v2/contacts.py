"""Contacts of the body with its supports, and the one limb solver that holds them.

See docs/motion_v2/contact_model.md. A planted part does not move on its surface; a sliding part stays
on the surface and is free along it.
"""
from __future__ import annotations

import numpy as np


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


def resolve_contacts(rows, points: np.ndarray, names) -> tuple[dict, dict, tuple[str, ...]]:
    """(joint -> bears on the floor, sole -> "floor" | "surface" to anchor, contacts that are not enforced).

    Where one side of a pair is declared, the floor takes the lowest one and anything else the stillest of
    what remains. Every declared contact is either enforced or listed.
    """
    index = {name: i for i, name in enumerate(names)}

    def height(joint):
        return float(np.median(points[:, index[joint], 1]))

    def travel(joint):
        return float(np.linalg.norm(np.ptp(np.percentile(points[:, index[joint]], (5, 95), axis=0), axis=0)))

    floor, soles, unenforced, taken = {}, {}, [], {}
    for part, count, on, other, role, when in sorted(rows, key=lambda row: (row[2] != "floor", row)):
        label = f"{part}_on_{other if on == 'body' else on}:{role}:{when}"
        base, sided = CONTACT_PARTS[part]
        pair = [f"left_{base}", f"right_{base}"] if sided else [base]
        free = [j for j in pair if j in index and j not in taken.get(part, ())]
        chosen = free if count == "both" or not sided else sorted(free, key=height if on == "floor" else travel)[:1]
        taken.setdefault(part, set()).update(chosen)
        held = False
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
