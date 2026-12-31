"""Physics stage: contact, support and anatomical measurements for a fitted joint track.

``evaluate`` is the one entry point. It measures; it never edits joints, and it reports support gaps
instead of masking them. ``PhysicsReport.plan`` is the SupportPlan for the fit stage and
``PhysicsReport.measures`` / ``margins`` are the native gate rows and dense margin families for validate.
Verdict policy belongs to the validate stage; ``checks`` are the physics owner's own quick limits.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from exercise_motion_v2.contracts import Check, Contact, Measure, SupportPlan

from .body import body_masks, contact_error
from .clearance import clear_pads, drawn_body, drawn_checks, level_prop, lift_off_floor, required_support_checks
from .articulation import BONE_DRIFT_LIMIT, ArticulationReport, check_articulation
from .contacts import contact_list
from .dense import dense_pad_gaps
from .gates import RigidPair
from .ground import CONTACT_TOL_M, FootClearance, foot_clearance, infer_floor
from .grounding import ground_legs, keep_head_above_floor
from .hold import hold_bar, hold_rings, hold_weight, separate_dumbbells
from .grip_held import HeldChoice, bar_spacing, held_margins, select_held
from .grip_selection import SHARED, GripChoice, cupped_gap, seen_hand_gap, select_grip
from .margins import physics_gates
from .native_foot import NativeFoot, load_native_feet
from .plan import body_contact_rows, build_support_plan
from .shoe import heel_pitch, shoe_pad_penetration
from .support import (LIMB_PENETRATION_LIMIT_M, PENETRATION_LIMIT_M, Pad, PadGaps, cross_bench, infer_bench, lifted_union,
                      limb_penetration, pad_gaps, resting_block)
from .torso import torso_shell

OWNER = "physics"


@dataclass(frozen=True)
class PhysicsReport:
    contacts: tuple[Contact, ...]
    floor_y: float
    feet: tuple[FootClearance, ...]
    pad_gaps: tuple[PadGaps, ...]
    articulation: ArticulationReport
    dense_gaps: dict[float, tuple[PadGaps, ...]]   # offset -> per-pad gaps on the dense grid
    shoe_penetration_m: dict[str, np.ndarray]      # "<side>:<surface>" -> (T,) shoe depth in pad
    heel_pitch_rad: dict[str, np.ndarray]          # side -> (T,) ankle->toe pitch
    checks: tuple[Check, ...]
    known_gaps: tuple[str, ...]
    plan: SupportPlan
    measures: tuple[Measure, ...]
    margins: dict[float, dict[str, np.ndarray]]    # offset -> family -> (N,) margin, >= 0 feasible
    grip: GripChoice | HeldChoice | None = None


def evaluate(points: np.ndarray, names, fps: float, *, times_s: np.ndarray | None = None,
             pads: list[Pad] | None = None, infer_pads: bool = False,
             observed_contact: dict[str, np.ndarray] | None = None, reference: np.ndarray | None = None,
             rigid_pair: RigidPair | None = None, native_feet: dict[str, NativeFoot] | None = None,
             loop: bool = True, dense: bool = True, dumbbell_sides: tuple[str, ...] = (),
             held: str | None = None, anchor_side: str | None = None,
             anchor_level: str | None = None, grip_stated: str | None = None,
             hands_apart: float | None = None, single_hand: bool = False) -> PhysicsReport:
    """Measure contacts, bench support, shoe clearance, articulation and the native physics gates.

    ``observed_contact`` (PoseTrack.observed_contact) decides floor contact when given; the geometric
    decision stays on each ``FootClearance``. ``reference`` is the pose support alignment is judged against.
    ``held`` is a ``held_implement`` family (BARBELL, CABLE, RINGS), exclusive with ``dumbbell_sides``.
    ``native_feet`` defaults to the packaged native foot geometry asset.
    """
    points = np.asarray(points, dtype=float)
    times_s = np.arange(len(points)) / fps if times_s is None else times_s
    native = native_feet or load_native_feet()
    floor_y = infer_floor(points, names, fps, native, observed_contact)
    feet = foot_clearance(points, names, fps, floor_y, native, observed_contact)
    shell = torso_shell(points, names) if (pads or infer_pads) else None
    pads = pads or (infer_bench(points, names, shell) if infer_pads else [])
    gaps = tuple(pad_gaps(shell, p) for p in pads)
    dense_gaps = dense_pad_gaps(points, names, pads, loop=loop) if dense and pads else {}
    shoes = {f"{f.side}:{p.surface}": shoe_pad_penetration(f.vertices, p) for f in feet for p in pads}
    art = check_articulation(points, names)
    body = body_masks(observed_contact, len(points))
    contacts = contact_list(feet, pads, gaps) + body_contact_rows(body)
    grip = select_grip(points, names, dumbbell_sides, grip_stated, hands_apart) if dumbbell_sides else None
    if held and dumbbell_sides:
        raise ValueError("dumbbells and a held implement are exclusive")
    if held == "BARBELL" and rigid_pair is None:
        rigid_pair = bar_spacing(points if reference is None else reference, names)
    measures, margins = physics_gates(points, names, times_s, feet=feet, floor_y=floor_y, native=native, pads=pads,
                                      observed=observed_contact, reference=reference,
                                      rigid_pair=rigid_pair, loop=loop, grip=grip) if dense else ((), {})
    if held:
        grip = select_held(points, names, held, anchor_side, anchor_level, single_hand=single_hand)
        if dense:
            measures = _with_held(grip, points, names, loop, measures, margins, rigid_pair)
    return PhysicsReport(contacts, floor_y, tuple(feet), gaps, art, dense_gaps, shoes,
                         {f.side: heel_pitch(points, names, f.side) for f in feet},
                         _checks(feet, gaps, art, dense_gaps, shoes) + _body_checks(points, names, floor_y, body),
                         _known_gaps(gaps),
                         build_support_plan(points, names, floor_y, feet, contacts, body), measures, margins, grip)


def _with_held(choice, points, names, loop, measures, margins, rigid_pair) -> tuple[Measure, ...]:
    """Attach dense clearance and fold hand spacing and body overlap into the one equipment gate."""
    for offset, clearance in held_margins(choice, points, names, loop).items():
        margins[offset]["dumbbellClearance"] = margins[offset]["equipment"] = clearance  # family name validate reads
    worst = min(choice.clearance_m, *(float(row["equipment"].min()) for row in margins.values()))
    spacing = next(m for m in measures if m.name == "equipment")
    excess = max(0., spacing.value - spacing.limit) if rigid_pair is not None else 0.
    return tuple(m for m in measures if m.name != "equipment") + (
        Measure("equipment", max(0., -worst, excess), 0., "physics.grip_held"),)


def _checks(feet, gaps, art, dense_gaps, shoes) -> tuple[Check, ...]:
    floor_pen = max((max(-f.sole_height_m.min(), 0.0) for f in feet), default=0.0)
    dense_all = [g for per_offset in dense_gaps.values() for g in per_offset]
    pad_pen = max((g.max_penetration_m for g in (*gaps, *dense_all)), default=0.0)
    shoe_pen = max((float(v.max()) for v in shoes.values()), default=0.0)
    return (
        Check("floor_penetration_m", floor_pen <= PENETRATION_LIMIT_M, float(floor_pen), PENETRATION_LIMIT_M, OWNER),
        Check("pad_penetration_m", pad_pen <= PENETRATION_LIMIT_M, float(pad_pen), PENETRATION_LIMIT_M, OWNER),
        Check("shoe_pad_penetration_m", shoe_pen <= PENETRATION_LIMIT_M, shoe_pen, PENETRATION_LIMIT_M, OWNER),
        Check("bone_length_drift", art.bone_drift <= BONE_DRIFT_LIMIT, art.bone_drift, BONE_DRIFT_LIMIT, OWNER),
        Check("hinge_range", not [v for v in art.violations if v != "bone_length"], float(len(art.violations)), 0.0, OWNER),
    )


def _body_checks(points, names, floor_y, masks) -> tuple[Check, ...]:
    if not masks:
        return ()
    error = contact_error(points, names, floor_y, masks)
    return (Check("body_contact_m", error <= CONTACT_TOL_M, error, CONTACT_TOL_M, OWNER),)


def _known_gaps(gaps: tuple[PadGaps, ...]) -> tuple[str, ...]:
    if not gaps:
        return ()
    union = int(lifted_union(list(gaps)).sum())
    detail = ", ".join(f"{g.surface} max gap {g.max_gap_m * 1000:.2f} mm" for g in gaps)
    return (f"pads lifted on {union}/{len(gaps[0].gap_m)} frames ({detail})",) if union else ()
