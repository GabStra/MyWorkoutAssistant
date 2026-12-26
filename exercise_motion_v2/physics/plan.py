"""SupportPlan producer: floor surface, per-joint sole offsets, closed-chain legs and contacts.

Offsets are measured, not assumed: for every foot joint they are the joint's height above the lowest
shoe-sole vertex, which depends on the measured foot geometry and rest pitch. A solver that places a
planted joint at ``floor_y + offset`` puts the sole on the floor.
"""
from __future__ import annotations

import numpy as np

from exercise_motion_v2.contracts import Contact, SupportPlan


from .chain import build_chain
from .geometry import joint_index
from .ground import FootClearance, floor_contacts, runs
from ..mannequin import contact_height
from .shoe import sole_height

FOOT_JOINTS = ("ankle", "foot")


def sole_offsets(points: np.ndarray, names, feet: list[FootClearance]) -> dict[str, np.ndarray]:
    ix = joint_index(names)
    return {f"{f.side}_{j}": points[:, ix[f"{f.side}_{j}"], 1] - sole_height(f.vertices)
            for f in feet for j in FOOT_JOINTS}


def body_contact_rows(masks: dict[str, np.ndarray]) -> tuple[Contact, ...]:
    return tuple(Contact(name, "floor", a, b, 0.0) for name, mask in masks.items() for a, b in runs(mask))


def build_support_plan(points: np.ndarray, names, floor_y: float, feet: list[FootClearance],
                       contacts: tuple[Contact, ...] | None = None,
                       body: dict[str, np.ndarray] | None = None) -> SupportPlan:
    """``contacts`` defaults to the floor contacts; callers may pass the full list including pads."""
    heights = sole_offsets(points, names, feet)
    heights.update({name: np.full(len(points), contact_height(points, names, name)) for name in body or {}})
    return SupportPlan(
        floor_y=floor_y,
        contacts=floor_contacts(feet) if contacts is None else contacts,
        rest_pitch_rad={f.side: f.rest_pitch_rad for f in feet if f.rest_pitch_rad is not None},
        joint_height_above_sole_m=heights,
        chains=tuple(build_chain(points, names, f, floor_y) for f in feet))
