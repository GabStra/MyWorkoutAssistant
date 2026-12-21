"""Native physics gates as ``contracts.Measure`` rows (value <= limit passes).

Limits are copied from the legacy policy (named per gate). A gate whose evidence is absent is declared
with an owner starting ``not_applicable:`` instead of a fabricated pass.

| gate | value | limit | legacy source |
| heightOnlyContacts | worst within-episode sole height deviation / floor penetration (m) | 0.002 | contracts/kinematic_policy PLAYBACK_FLOOR_LIMIT_METERS; heightOnlyContactContract v3 (episode-relative) |
| sourceFootPatchClock | count of clock/shape violations in the source contact evidence | 0 | fitting/contacts/foot_patch_clock.py |
| sourceFootContactArticulation | worst planted-foot pitch deviation from rest (deg) | 15 | source_validation/body_support_observation STATIONARY_INTERVAL_PITCH_TOLERANCE_DEGREES |
| equipment | rigid-pair hand spacing error (m) | constraint tolerance | fitting/contacts/equipment_constraints.validate_grip |
| supportAlignment | worst feature error as fraction of its limit | 1.0 | fitting/contacts/support_alignment.LIMITS |
| sourceSupportAuthority | highest sole over source-observed contact frames (m) | 0.005 | kinematic_policy SUPPORT_TOLERANCE_METERS |
| sourceSupportTrajectory | worst horizontal toe drift in an observed episode (m) | 0.055 x body span | foot support evidence localContactRangeRatioThreshold |
| groundTrajectory | worst |sole height| over contact samples on the dense grid (m) | 0.002 | PLAYBACK_FLOOR_LIMIT_METERS |
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from exercise_motion_v2.contracts import Measure

from . import alignment
from .geometry import joint_index
from .grip import infer_handle
from .ground import FootClearance, runs
from .shoe import heel_pitch

OWNER = "physics"
NOT_APPLICABLE = f"not_applicable:{OWNER}"
FLOOR_LIMIT_M = 0.002
SUPPORT_TOLERANCE_M = 0.005
PITCH_TOLERANCE_DEG = 15.0
LOCAL_CONTACT_RANGE_RATIO = 0.055
DEFAULT_SPACING_TOLERANCE_M = 0.005


@dataclass(frozen=True)
class RigidPair:
    """Declared rigid hand pair (barbell-like): required inter-hand distance and tolerance."""
    distance_m: float
    tolerance_m: float = DEFAULT_SPACING_TOLERANCE_M
    grip: str = "pronated"


def _measure(name: str, value: float, limit: float) -> Measure:
    return Measure(name, float(value), float(limit), OWNER)


def _absent(name: str) -> Measure:
    return Measure(name, 0.0, 0.0, NOT_APPLICABLE)


def height_only_contacts(feet: list[FootClearance]) -> Measure:
    worst = 0.0
    for foot in feet:
        for start, end in runs(foot.in_contact):
            height = foot.sole_height_m[start:end + 1]
            worst = max(worst, float(np.max(np.abs(height - height.mean()))), float(max(-height.mean(), 0.0)))
    return _measure("heightOnlyContacts", worst, FLOOR_LIMIT_M)


def source_foot_patch_clock(times_s: np.ndarray, observed: dict[str, np.ndarray] | None) -> Measure:
    if not observed:
        return _absent("sourceFootPatchClock")
    clock_bad = int(not np.isfinite(times_s).all() or bool(np.any(np.diff(times_s) <= 0)))
    shape_bad = sum(np.asarray(mask).shape != times_s.shape for mask in observed.values())
    return _measure("sourceFootPatchClock", clock_bad + shape_bad, 0.0)


def source_foot_contact_articulation(points, names, feet: list[FootClearance]) -> Measure:
    deviations = [np.degrees(np.abs(heel_pitch(points, names, f.side)[f.observed_contact] - f.rest_pitch_rad))
                  for f in feet if f.observed_contact is not None and f.rest_pitch_rad is not None
                  and f.observed_contact.any()]
    if not deviations:
        return _absent("sourceFootContactArticulation")
    return _measure("sourceFootContactArticulation", max(d.max() for d in deviations), PITCH_TOLERANCE_DEG)


def equipment(points, names, pair: RigidPair | None) -> Measure:
    """Spacing between the two inferred handle centres versus the declared rigid distance."""
    if pair is None:
        return _absent("equipment")
    left, right = (infer_handle(points, names, s, pair.grip).center for s in ("left", "right"))
    return _measure("equipment", np.max(np.abs(np.linalg.norm(left - right, axis=1) - pair.distance_m)), pair.tolerance_m)


def support_alignment(points, names, normal: np.ndarray | None, reference: np.ndarray | None) -> Measure:
    if not alignment.applicable(names, normal):
        return _absent("supportAlignment")
    if reference is None or reference.shape != points.shape or not np.isfinite(reference).all():
        return _measure("supportAlignment", np.inf, 1.0)     # required but unverifiable: fails, never passes
    ratio = alignment.fraction_of_limit(alignment.features(points, names, normal),
                                        alignment.features(reference, names, normal))
    return _measure("supportAlignment", ratio.max(), 1.0)


def source_support_authority(feet: list[FootClearance]) -> Measure:
    heights = [f.sole_height_m[f.observed_contact] for f in feet if f.observed_contact is not None and f.observed_contact.any()]
    if not heights:
        return _absent("sourceSupportAuthority")
    return _measure("sourceSupportAuthority", max(float(h.max()) for h in heights), SUPPORT_TOLERANCE_M)


def source_support_trajectory(points, names, feet: list[FootClearance]) -> Measure:
    ix = joint_index(names)
    span = float(np.median(np.linalg.norm(points[:, ix["neck"]] - points[:, ix["pelvis"]], axis=1)))
    drifts = []
    for foot in feet:
        if foot.observed_contact is None:
            continue
        contact = points[:, ix[f"{foot.side}_foot"]][:, [0, 2]]   # toe joint: a fixed material point
        drifts += [float(np.ptp(contact[a:b + 1], axis=0).max()) for a, b in runs(foot.observed_contact)]
    if not drifts:
        return _absent("sourceSupportTrajectory")
    return _measure("sourceSupportTrajectory", max(drifts), LOCAL_CONTACT_RANGE_RATIO * span)


def ground_trajectory(dense_contact_error: list[np.ndarray]) -> Measure:
    """Worst |sole height| over dense contact samples (``margins.contact_sole_error`` per offset)."""
    return _measure("groundTrajectory", max((float(e.max()) for e in dense_contact_error if len(e)), default=0.0), FLOOR_LIMIT_M)
