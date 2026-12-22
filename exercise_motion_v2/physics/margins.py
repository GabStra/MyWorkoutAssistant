"""Dense margin families (margin >= 0 is feasible) and the orchestrator-facing gate entry point.

``physics_gates`` returns ``(measures, margins_by_offset)``: the native gate rows and, per dense sample
offset, the families ``contact``, ``shoe``, ``support``, ``equipment`` and ``supportAlignment`` to attach
to ``contracts.DenseSamples.margins``. Samples follow ``dense.sample_positions`` (loop-closed).
"""
from __future__ import annotations

from typing import Mapping

import numpy as np

from exercise_motion_v2.contracts import Measure

from ..sampling import sample_playback
from . import alignment, gates
from .dense import OFFSETS, SUBDIVISIONS, dense_shell, sample_positions
from .grip import handle_pad_clearance
from .grip_selection import sample_grip
from .ground import FootClearance
from .native_foot import NativeFoot
from .shoe import foot_scale, shoe_pad_penetration, shoe_vertices, sole_height
from .support import PENETRATION_LIMIT_M, Pad, pad_gaps


def _contact_mask(mask: np.ndarray, positions: np.ndarray, loop: bool) -> np.ndarray:
    """Nearest stored frame's contact flag for each dense sample."""
    nearest = np.rint(positions).astype(int)
    return mask[nearest % len(mask)] if loop else mask[np.minimum(nearest, len(mask) - 1)]


def foot_margins(dense_points, names, feet, floor_y, native, scale, positions, loop):
    """(contact margin (N,), contact sole error (M,), per-foot dense shoe vertices)."""
    margin = np.full(len(positions), np.inf)
    errors, shoes = [], {}
    for foot in feet:
        vertices = shoe_vertices(dense_points, names, foot.side, native, scale)
        height = sole_height(vertices) - floor_y
        planted = _contact_mask(foot.in_contact, positions, loop)
        margin = np.minimum(margin, np.where(planted, gates.FLOOR_LIMIT_M - np.abs(height), height + gates.FLOOR_LIMIT_M))
        errors.append(np.abs(height[planted]))
        shoes[foot.side] = vertices
    return margin, np.concatenate(errors), shoes


def pad_margins(shell, shoes, pads: list[Pad]) -> dict[str, np.ndarray]:
    if not pads:
        return {}
    support = np.min([pad_gaps(shell, p).gap_m + PENETRATION_LIMIT_M for p in pads], axis=0)
    shoe = np.min([PENETRATION_LIMIT_M - shoe_pad_penetration(v, p) for v in shoes.values() for p in pads], axis=0)
    return {"support": support, "shoe": shoe}


def alignment_margin(dense_points, dense_reference, names, normal) -> np.ndarray:
    return 1.0 - alignment.fraction_of_limit(alignment.features(dense_points, names, normal),
                                              alignment.features(dense_reference, names, normal))


def _offset_families(points, names, feet, floor_y, native, pads, reference, normal, offset, subdivisions, loop, grip):
    positions = sample_positions(len(points), subdivisions, offset, loop)
    dense_points = sample_playback(points, names, positions, loop)
    shell = dense_shell(points, names, positions, loop, dense_points) if pads or grip else None
    contact, sole_error, shoes = foot_margins(dense_points, names, feet, floor_y, native, foot_scale(points, names), positions, loop)
    families = {"contact": contact, **pad_margins(shell, shoes, pads)}
    if grip is not None:
        sampled = sample_grip(grip, dense_points, names, positions, loop)
        families["dumbbellClearance"] = sampled.margins_m
        families["equipment"] = np.minimum.reduce([handle_pad_clearance(h, shell) for h in sampled.handles.values()])
    if alignment.applicable(names, normal) and reference is not None and reference.shape == points.shape:
        families["supportAlignment"] = alignment_margin(dense_points, sample_playback(reference, names, positions, loop), names, normal)
    return families, sole_error


def physics_gates(points: np.ndarray, names, times_s: np.ndarray, *, feet: list[FootClearance], floor_y: float,
                  native: Mapping[str, NativeFoot], pads: list[Pad], observed: dict[str, np.ndarray] | None = None,
                  reference: np.ndarray | None = None, rigid_pair: gates.RigidPair | None = None,
                  grip=None, loop: bool = True, subdivisions: int = SUBDIVISIONS,
                  offsets: tuple[float, ...] = OFFSETS) -> tuple[tuple[Measure, ...], dict[float, dict[str, np.ndarray]]]:
    """All eight native physics gates plus dense margin families per sample offset."""
    backrest = next((p for p in pads if p.surface == "backrest"), None)
    normal = None if backrest is None else backrest.axes[:, 1]
    margins, sole_errors = {}, []
    for offset in offsets:
        margins[offset], error = _offset_families(points, names, feet, floor_y, native, pads, reference, normal,
                                                  offset, subdivisions, loop, grip)
        sole_errors.append(error)
    measures = (
        gates.height_only_contacts(feet),
        gates.source_foot_patch_clock(times_s, observed),
        gates.source_foot_contact_articulation(points, names, feet),
        gates.equipment(points, names, rigid_pair),
        gates.support_alignment(points, names, normal, reference),
        gates.source_support_authority(feet),
        gates.source_support_trajectory(points, names, feet),
        gates.ground_trajectory(sole_errors))
    if grip is not None:
        if rigid_pair is not None:
            raise ValueError("independent dumbbells and rigid hand spacing are incompatible")
        clearance = min(grip.clearance_m, *(float(m["dumbbellClearance"].min()) for m in margins.values()))
        measures = tuple(m for m in measures if m.name != "equipment") + (
            Measure("equipment", max(0., -clearance), 0., "physics.grip_selection"),)
    return measures, margins
