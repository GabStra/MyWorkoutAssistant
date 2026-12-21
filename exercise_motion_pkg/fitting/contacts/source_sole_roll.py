"""Source-supported sole-roll (bank) alignment for a planted native foot.

Root cause this stage owns
--------------------------
The serialized foot ``material_axes`` side (and therefore ``shoeOrientation`` /
``boneSides``) is transported from the reconstruction's ankle global rotation:
``reconstruction_convert._native_foot_bone_sides`` multiplies the posed ankle
rotation by the rest foot lateral axis.  That rotation carries the whole-leg
lateral tilt and ankle inversion/eversion of the monocular reconstruction.  A
monocular source has no medial/lateral sole observation (heel/toe only), so the
resulting sole *roll about the foot forward axis* is not evidenced by the
source; it can render the sole banked sideways even while the foot is planted on
a level floor.

What this stage does (and deliberately refuses to do)
-----------------------------------------------------
The stage removes an unsupported sole roll about the current ankle->foot
(forward) axis only when *positive* evidence proves the accepted physical sole
is a genuinely flat, full-footprint contact.  It never touches pitch: the
ankle->foot direction, heel lift and toe lift are unchanged, and the foot joint
stays byte-exact because the rotation axis passes through the ankle.

A single grounded point is not evidence of a flat sole.  A toe-only,
heel-only, side-edge or otherwise partial contact is a legitimate pivot/roll and
is preserved untouched.  An unknown side is never granted authority from the
other side's observed contact: mirror symmetry is not sole-roll evidence.
Because a monocular clip cannot observe sole roll at all, the automatic path is
fail-closed by construction; when it cannot prove a flat full footprint it
returns the payload unchanged with an explicit reason.

Explicit, source-bound correction
---------------------------------
A user who has confirmed that a specific source's sole roll is unsupported may
authorize an explicit correction for named sides of one source video only,
using :func:`authorize_source_sole_roll_correction`.  That record carries the
source video sha256 and the authorizing identity/reason; the stage rejects it
when the sha does not match this payload, when no side is named, or when the
physical sole is not in contact.  This is the only path allowed to correct a
bank the source cannot observe; it is never inferred from an exercise name,
canonical mirror symmetry, or a single grounded vertex.

Evidence and guards
-------------------
- The scene must use one level floor (``renderFloorY``) and carry native foot
  geometry plus a ``materialFrames`` binding.
- Automatic correction needs an observed ``full_sole`` state *and* a positive
  full-footprint physical contact: both longitudinal sole edges at every cage
  ring within ``contact_tolerance_meters`` of the floor.
- A bank above ``max_alignment_degrees`` is treated as a representation error,
  not silently inverted: the stage fails closed and reports it.
- A payload whose stored fixed rig already fails to reproduce its keyframes is
  rejected before any edit (``input_fixed_rig_stale``) instead of mislabelling
  the pre-existing mismatch as a correction failure.
- The correction must keep the sole in contact (no penetration and no lift
  beyond ``contact_tolerance_meters``); otherwise the original payload is
  returned unchanged.
"""
from __future__ import annotations

import copy
import math

import numpy as np

STRATEGY = "source_supported_sole_roll_alignment_v1"
AUTHORIZATION_KEY = "sourceSoleRollCorrection"
AUTHORIZATION_SCHEMA = "source_sole_roll_correction/v1"
AUTHORIZATION_AUTHORITY = "user_confirmed_source_unsupported_sole_roll"
CONTACT_TOLERANCE_METERS = 2e-3
PENETRATION_TOLERANCE_METERS = 1e-4
MAX_ALIGNMENT_DEGREES = 45.0
DEFAULT_BLEND_SIGMA_FRAMES = 1.5
SIDE_KEYS = ("left", "right")
_CONTACT_STATES = frozenset(("full_sole", "toe_only", "heel_only"))
# Native physical cage: three 8-vertex rings followed by rear/toe tips. The
# two sole-edge vertices of each ring are the authoritative contact pair.
_SOLE_RING_EDGES = ((5, 6), (13, 14), (21, 22))


def _world_up():
    return np.array([0.0, 1.0, 0.0])


def _bank_components(axis, forward):
    """Return (bank_radians, horizontal_axis) of ``axis`` about ``forward``.

    ``bank`` is the signed elevation of the material side axis from the
    horizontal plane measured about the forward axis: ``+`` when the outer
    (+side) edge is up, ``0`` when the side axis is parallel to the floor.
    """
    axis = np.asarray(axis, dtype=float)
    forward = np.asarray(forward, dtype=float)
    horizontal = np.cross(forward, _world_up())
    length = float(np.linalg.norm(horizontal))
    if not math.isfinite(length) or length <= 1e-9:
        return None, None
    horizontal = horizontal / length
    if float(np.dot(horizontal, axis)) < 0.0:
        horizontal = -horizontal
    up = np.cross(horizontal, forward)
    up /= max(float(np.linalg.norm(up)), 1e-12)
    bank = math.atan2(float(np.dot(axis, up)), float(np.dot(axis, horizontal)))
    return bank, horizontal


def _slerp_to_target(axis, target, weight):
    """Rotate unit ``axis`` toward ``target`` by ``weight`` in [0, 1]."""
    axis = np.asarray(axis, dtype=float)
    target = np.asarray(target, dtype=float)
    if weight <= 0.0:
        return axis / max(float(np.linalg.norm(axis)), 1e-12)
    if weight >= 1.0:
        return target / max(float(np.linalg.norm(target)), 1e-12)
    cosine = float(np.clip(np.dot(axis, target), -1.0, 1.0))
    angle = math.acos(cosine)
    if angle <= 1e-9:
        return axis / max(float(np.linalg.norm(axis)), 1e-12)
    sine = math.sin(angle)
    blended = (math.sin((1.0 - weight) * angle) * axis
               + math.sin(weight * angle) * target) / sine
    return blended / max(float(np.linalg.norm(blended)), 1e-12)


def _mapped_patch_states(payload, count):
    """Per-side observed foot ground-contact states aligned to the fit clock.

    Uses the shared fit-frame patch view when present, then the raw foot-patch
    track mapped onto the fit clock.  Timed stationary support contacts are
    overlaid last so a clip without a foot-patch track can still prove ground
    support from its contact intervals.
    """
    from exercise_motion_pkg.contact_exposures import contact_frame_bounds, is_stationary_contact
    from exercise_motion_pkg.support_contacts import fit_frame_foot_patch_states_by_side, motion_support_contacts

    evidence = payload.get("sourceFootSupportEvidence")
    if not isinstance(evidence, dict):
        return {}
    aligned = fit_frame_foot_patch_states_by_side(evidence, count)
    if aligned:
        result = {side: list(aligned[side]) for side in SIDE_KEYS if side in aligned}
    else:
        result = {side: list(states) for side, states in
                  _states_from_foot_patch_track(payload, evidence, count).items()}
    for contact in motion_support_contacts(evidence):
        state = str(contact.get("contactState") or "").casefold()
        name = str(contact.get("jointName") or "")
        side = name.split("_", 1)[0]
        if side not in SIDE_KEYS or state not in _CONTACT_STATES:
            continue
        if not name.endswith(("_foot", "_ankle")) or not is_stationary_contact(contact):
            continue
        start, end = contact_frame_bounds(contact, count)
        states = result.setdefault(side, ["unknown"] * count)
        for index in range(max(0, start), min(count, end + 1)):
            if states[index] not in _CONTACT_STATES:
                states[index] = state
    return {side: tuple(states) for side, states in result.items()}


def _states_from_foot_patch_track(payload, evidence, count):
    """Map raw ``footPatchEvidence`` states onto the fit clock."""
    from exercise_motion_pkg.support_contacts import mapped_foot_patch_state_indices

    patch = evidence.get("footPatchEvidence") or {}
    feet = patch.get("feet") or {}
    if not isinstance(feet, dict) or not feet:
        return {}
    times = [frame.get("sourceTimeSec") for frame in payload.get("frames") or []]
    indices = mapped_foot_patch_state_indices(evidence, times, frame_count=count)
    result = {}
    for side in SIDE_KEYS:
        record = feet.get(side)
        states = record.get("states") if isinstance(record, dict) else None
        if not isinstance(states, list) or not states:
            continue
        result[side] = tuple(
            str(states[int(index)]).casefold()
            if 0 <= int(index) < len(states) else "unknown"
            for index in indices
        )
    return result


def _source_video_sha256s(payload):
    """Every source-video identity this payload itself carries."""
    evidence = payload.get("sourceFootSupportEvidence") or {}
    patch = evidence.get("footPatchEvidence") or {}
    prior = payload.get("sourceFootMarkerPrior") or {}
    values = (
        evidence.get("sourceVideoSha256"),
        evidence.get("sourcePoseVideoSha256"),
        patch.get("sourceVideoSha256"),
        patch.get("sourcePoseVideoSha256"),
        prior.get("sourceVideoSha256"),
        (payload.get("source") or {}).get("sourceVideoSha256"),
    )
    return {str(value).casefold() for value in values
            if isinstance(value, str) and value}


def authorize_source_sole_roll_correction(
    payload, *, sides, reason, authorized_by, source_video_sha256=None,
):
    """Attach an explicit, source-bound authorization record.

    This is the only supported way to request a sole-roll correction the source
    cannot observe. It binds the request to this payload's own source video and
    to explicitly named sides; nothing is inferred. Returns a modified copy.
    """
    shas = _source_video_sha256s(payload)
    if not shas:
        raise ValueError("source video identity is unavailable on this payload")
    if source_video_sha256:
        requested_sha = str(source_video_sha256).casefold()
    elif len(shas) == 1:
        requested_sha = next(iter(shas))
    else:
        raise ValueError(
            "payload carries several source identities; pass source_video_sha256")
    if requested_sha not in shas:
        raise ValueError("sourceVideoSha256 does not match this payload")
    requested_sides = {str(value).casefold() for value in (sides or [])}
    selected = [side for side in SIDE_KEYS if side in requested_sides]
    if not selected:
        raise ValueError("explicit authorization must name left and/or right")
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("explicit authorization requires a reason")
    if not isinstance(authorized_by, str) or not authorized_by.strip():
        raise ValueError("explicit authorization requires an authorizing identity")
    result = copy.deepcopy(payload)
    result[AUTHORIZATION_KEY] = {
        "schemaVersion": AUTHORIZATION_SCHEMA,
        "authority": AUTHORIZATION_AUTHORITY,
        "sourceVideoSha256": requested_sha,
        "sides": selected,
        "reason": reason.strip(),
        "authorizedBy": authorized_by.strip(),
    }
    return result


def _explicit_authorization(payload):
    """Validate the explicit record against this payload; never invent one."""
    record = payload.get(AUTHORIZATION_KEY)
    if not isinstance(record, dict):
        return None, "explicit_source_authorization_absent"
    if (record.get("schemaVersion") != AUTHORIZATION_SCHEMA
            or record.get("authority") != AUTHORIZATION_AUTHORITY):
        return None, "explicit_source_authorization_invalid"
    shas = _source_video_sha256s(payload)
    sha = str(record.get("sourceVideoSha256") or "").casefold()
    if not sha or sha not in shas:
        return None, "explicit_source_authorization_source_mismatch"
    sides = [side for side in SIDE_KEYS
             if side in {str(value).casefold()
                         for value in (record.get("sides") or [])}]
    if not sides:
        return None, "explicit_source_authorization_sides_missing"
    if not str(record.get("reason") or "").strip():
        return None, "explicit_source_authorization_reason_missing"
    if not str(record.get("authorizedBy") or "").strip():
        return None, "explicit_source_authorization_identity_missing"
    return {"sides": sides, "sourceVideoSha256": sha}, None


def _sole_footprint(vertices, floor, tolerance):
    """Positive full-footprint test on the physical native sole cage.

    True only when the medial and lateral sole edge of every longitudinal cage
    ring is within ``tolerance`` of the floor. A toe, heel or single-edge
    contact fails, which is what preserves a legitimate pivoting foot.
    """
    if vertices.shape[0] <= _SOLE_RING_EDGES[-1][1]:
        return False, {}
    heights = vertices[:, 1] - floor
    edges = [(float(heights[left]), float(heights[right]))
             for left, right in _SOLE_RING_EDGES]
    both_edges = all(max(left, right) <= tolerance for left, right in edges)
    return both_edges, {"ringEdgeHeights": edges}


def _sole_contact(payload, axes, geometry, foot_scale, floor, names, count,
                  tolerance):
    """Per-side physical contact and positive full-footprint masks."""
    from exercise_motion_pkg.shoe_geometry import shoe_vertices

    points = np.asarray([[frame["joints"][name] for name in names]
                         for frame in payload["frames"]], dtype=float)
    contact = {}
    flat = {}
    lowest = {}
    footprint = {}
    for side in SIDE_KEYS:
        ankle = points[:, names.index(f"{side}_ankle")]
        toe = points[:, names.index(f"{side}_foot")]
        side_lowest = np.zeros(count, dtype=float)
        side_flat = np.zeros(count, dtype=bool)
        side_footprint = []
        for index in range(count):
            vertices = shoe_vertices(
                ankle[index], toe[index], np.asarray(axes[side][index], dtype=float),
                None, foot_scale, native_geometry=geometry["sides"][side])
            side_lowest[index] = float(vertices[:, 1].min())
            is_flat, stats = _sole_footprint(vertices, floor, tolerance)
            side_flat[index] = is_flat
            side_footprint.append(stats)
        lowest[side] = side_lowest
        contact[side] = (side_lowest - floor) <= tolerance
        flat[side] = side_flat
        footprint[side] = side_footprint
    return {"contact": contact, "flat": flat, "lowest": lowest,
            "footprint": footprint}


def _full_sole_state_mask(payload, side, count):
    states = _mapped_patch_states(payload, count).get(side, ())
    return np.asarray([str(state).casefold() == "full_sole" for state in states],
                      dtype=bool)


def apply_source_supported_sole_roll_alignment(
    payload, support_by_side=None, *, foot_scale=None, native_geometry=None,
    contact_tolerance_meters=CONTACT_TOLERANCE_METERS,
    max_alignment_degrees=MAX_ALIGNMENT_DEGREES,
    blend_sigma_frames=DEFAULT_BLEND_SIGMA_FRAMES,
    cyclic=None,
):
    """Return ``(payload_or_corrected, report)`` aligning a proven flat sole.

    ``support_by_side`` optionally supplies explicit per-frame grounded masks
    from a caller that already owns flat-footprint evidence; they are still
    intersected with the positive full-footprint test. The automatic evidence
    path requires an observed ``full_sole`` state and a flat full footprint;
    a partial (toe/heel/side-edge) contact is preserved. An explicit
    :func:`authorize_source_sole_roll_correction` record is the only authority
    that may correct a bank the source cannot observe.
    """
    report = {"stage": "source_supported_sole_roll_alignment", "applied": False,
              "strategy": STRATEGY}
    frames = payload.get("frames") or []
    names = list(payload.get("jointNames") or [])
    count = len(frames)
    if count < 2 or not names:
        report["reason"] = "insufficient_frames"
        return payload, report
    rig = payload.get("fixedRig")
    if not isinstance(rig, dict) or not isinstance(rig.get("materialFrames"), dict):
        report["reason"] = "material_frames_unavailable"
        return payload, report
    if not all(f"{side}_ankle" in names and f"{side}_foot" in names for side in SIDE_KEYS):
        report["reason"] = "required_joints_unavailable"
        return payload, report
    if payload.get("elevatedSupportSurfaces"):
        report["reason"] = "elevated_support_surfaces_unsupported"
        return payload, report

    from exercise_motion_pkg.fitting.contacts.rig_reencoding import _fixed_rig_reproduction_error
    from exercise_motion_pkg.shoe_geometry import foot_scale_from_pose, shoe_vertices
    from exercise_motion_pkg.native_foot_geometry import validated_native_foot_geometry
    from exercise_motion_pkg.material_axes import material_axes

    # A pre-existing stale rig cannot be repaired by a foot-roll edit; do not
    # label that upstream mismatch as this stage's failure.
    input_residual = _fixed_rig_reproduction_error(payload, frames)
    report["inputFixedRigReproductionErrorMeters"] = float(input_residual)
    if not math.isfinite(input_residual) or input_residual > 1e-4:
        report["reason"] = "input_fixed_rig_stale"
        return payload, report

    geometry = validated_native_foot_geometry(
        native_geometry if native_geometry is not None else payload.get("nativeFootGeometry"))
    if geometry is None or any(side not in geometry.get("sides", {}) for side in SIDE_KEYS):
        report["reason"] = "native_foot_geometry_unavailable"
        return payload, report

    floor = float(payload.get("renderFloorY") or 0.0)
    points = np.asarray([[frame["joints"][name] for name in names] for frame in frames],
                        dtype=float)
    if foot_scale is None:
        foot_scale = float(foot_scale_from_pose(points[0], names))

    axes = material_axes(rig, np.arange(count))
    if not axes or any(side not in axes for side in SIDE_KEYS):
        report["reason"] = "material_axes_unavailable"
        return payload, report
    axes = {side: np.asarray(axes[side], dtype=float) for side in SIDE_KEYS}
    forward = {side: np.asarray([frame["shoeOrientation"][side]["forward"]
                                 for frame in frames], dtype=float) for side in SIDE_KEYS}

    authorization, authorization_problem = _explicit_authorization(payload)
    if authorization is not None:
        report["supportAuthority"] = "explicit_source_bound_authorization"
        report["authorizedSides"] = list(authorization["sides"])
        report["sourceVideoSha256"] = authorization["sourceVideoSha256"]
    elif _has_authorization_record(payload):
        report["reason"] = authorization_problem
        return payload, report

    contact = _sole_contact(payload, axes, geometry, foot_scale, floor, names,
                            count, contact_tolerance_meters)

    if support_by_side is not None:
        support = {
            side: (np.asarray(support_by_side.get(side, [False] * count), dtype=bool)
                   & contact["flat"][side])
            for side in SIDE_KEYS
        }
        report["supportAuthority"] = "explicit_flat_support_masks"
        observed_states = None
    elif authorization is not None:
        support = {side: (contact["contact"][side]
                          if side in authorization["sides"]
                          else np.zeros(count, dtype=bool))
                   for side in SIDE_KEYS}
        observed_states = {side: sorted(set(_mapped_patch_states(payload, count)
                                            .get(side, ()))) for side in SIDE_KEYS}
        report["observedStates"] = observed_states
    else:
        states = _mapped_patch_states(payload, count)
        report["observedStates"] = {
            side: sorted(set(states.get(side, ()))) for side in SIDE_KEYS
        }
        support = {}
        for side in SIDE_KEYS:
            full = _full_sole_state_mask(payload, side, count)
            support[side] = contact["flat"][side] & full
        report["supportAuthority"] = "observed_full_sole_flat_footprint"

    if not any(np.any(support[side]) for side in SIDE_KEYS):
        if authorization is not None:
            report["reason"] = "explicit_authorization_no_physical_contact"
        elif support_by_side is not None:
            report["reason"] = "no_supported_flat_sole_contact"
        else:
            report["reason"] = "insufficient_positive_full_sole_evidence"
        return payload, report

    if cyclic is None:
        cyclic = bool((payload.get("loop") or {}).get("enabled"))
    weight = {side: support[side].astype(float) for side in SIDE_KEYS}
    if blend_sigma_frames and blend_sigma_frames > 0.0:
        from scipy.ndimage import gaussian_filter1d
        weight = {side: gaussian_filter1d(
            weight[side], float(blend_sigma_frames),
            mode="wrap" if cyclic else "nearest") for side in SIDE_KEYS}
    weight = {side: np.clip(weight[side], 0.0, 1.0) for side in SIDE_KEYS}

    bank_before = {}
    targets = {}
    angles = {}
    limit = math.radians(float(max_alignment_degrees))
    for side in SIDE_KEYS:
        per_frame = []
        for index in range(count):
            bank, horizontal = _bank_components(axes[side][index], forward[side][index])
            if horizontal is None:
                per_frame.append(0.0)
                continue
            if weight[side][index] > 0.0 and abs(bank) > limit:
                report["reason"] = "sole_bank_exceeds_alignment_limit"
                report["offendingFrame"] = index
                report["offendingSide"] = side
                report["offendingBankDegrees"] = float(np.degrees(bank))
                return payload, report
            per_frame.append(bank if weight[side][index] > 0.0 else 0.0)
        bank_before[side] = np.asarray(per_frame, dtype=float)
        targets[side] = np.zeros((count, 3), dtype=float)
        angles[side] = np.zeros(count, dtype=float)
        for index in range(count):
            bank, horizontal = _bank_components(axes[side][index], forward[side][index])
            if horizontal is None:
                targets[side][index] = axes[side][index]
                continue
            targets[side][index] = _slerp_to_target(
                axes[side][index], horizontal, float(weight[side][index]))
            angles[side][index] = float(weight[side][index]) * math.degrees(abs(bank))

    if not any(np.count_nonzero(weight[side] > 1e-6) for side in SIDE_KEYS):
        report["reason"] = "no_supported_sole_contact"
        return payload, report

    working = copy.deepcopy(payload)
    working_frames = working["frames"]
    for index, frame in enumerate(working_frames):
        orientation = frame.get("shoeOrientation") or {}
        for side in SIDE_KEYS:
            if weight[side][index] <= 1e-9:
                continue
            side_orientation = orientation.get(side)
            if not isinstance(side_orientation, dict):
                continue
            side_orientation["side"] = targets[side][index].tolist()
            orientation[side] = side_orientation
            frame["shoeOrientation"] = orientation
            bone_sides = frame.get("boneSides") or {}
            key = f"{side}_ankle->{side}_foot"
            if key in bone_sides:
                bone_sides[key] = targets[side][index].tolist()
                frame["boneSides"] = bone_sides

    from exercise_motion_pkg.fitting.contacts.rig_reencoding import _resync_fixed_rig_with_corrected_frames
    try:
        consistent = _resync_fixed_rig_with_corrected_frames(
            working, working_frames, None,
            reencode_bones={"left_foot", "right_foot"},
            force_reencode=True, tolerance_meters=1e-6)
        residual = _fixed_rig_reproduction_error(working, working_frames)
    except Exception as exc:  # pragma: no cover - defensive fail-closed
        report["reason"] = "fixed_rig_resync_failed"
        report["error"] = f"{type(exc).__name__}: {exc}"
        return payload, report
    report["fixedRigReproductionErrorMeters"] = float(residual)
    if not consistent or not math.isfinite(residual) or residual > 1e-4:
        report["reason"] = "fixed_rig_resync_invalid"
        return payload, report

    new_axes = material_axes(working["fixedRig"], np.arange(count))
    if not new_axes or any(side not in new_axes for side in SIDE_KEYS):
        report["reason"] = "material_axes_unavailable"
        return payload, report

    side_report = {}
    worst_axis_error = 0.0
    worst_bank_after = 0.0
    worst_lift = 0.0
    worst_penetration = 0.0
    for side in SIDE_KEYS:
        after = np.asarray(new_axes[side], dtype=float)
        worst_axis_error = max(worst_axis_error, float(np.max(
            np.linalg.norm(after - targets[side], axis=1))))
        bank_after = []
        for index in range(count):
            bank, _ = _bank_components(after[index], forward[side][index])
            bank_after.append(0.0 if bank is None else bank)
        bank_after = np.asarray(bank_after)
        supported = weight[side] > 0.5
        if np.any(supported):
            worst_bank_after = max(worst_bank_after, float(np.degrees(
                np.max(np.abs(bank_after[supported])))))
        ankle = points[:, names.index(f"{side}_ankle")]
        toe = points[:, names.index(f"{side}_foot")]
        lowest_after = np.asarray([
            shoe_vertices(ankle[i], toe[i], after[i], None, foot_scale,
                          native_geometry=geometry["sides"][side])[:, 1].min()
            for i in range(count)], dtype=float)
        lift = lowest_after - floor
        worst_penetration = max(worst_penetration, float(-np.min(lift)))
        if np.any(supported):
            worst_lift = max(worst_lift, float(np.max(lift[supported])))
        side_report[side] = {
            "correctedFrames": int(np.count_nonzero(weight[side] > 1e-6)),
            "meanBankBeforeDegrees": float(np.degrees(np.mean(bank_before[side][supported]))) if np.any(supported) else 0.0,
            "maxBankBeforeDegrees": float(np.degrees(np.max(np.abs(bank_before[side][supported])))) if np.any(supported) else 0.0,
            "maxBankAfterDegrees": float(np.degrees(np.max(np.abs(bank_after[supported])))) if np.any(supported) else 0.0,
            "maxCorrectionDegrees": float(np.max(angles[side], initial=0.0)),
            "maxSoleLiftMeters": float(np.max(lift[supported])) if np.any(supported) else 0.0,
            "minSoleLiftMeters": float(np.min(lift[supported])) if np.any(supported) else 0.0,
            "soleLiftBelowFloorMeters": float(np.max(-lift, initial=0.0)),
        }
    report["sides"] = side_report
    report["maxMaterialAxisError"] = float(worst_axis_error)
    report["maxBankAfterDegrees"] = float(worst_bank_after)
    report["maxSupportedSoleLiftMeters"] = float(worst_lift)
    report["maxFloorPenetrationMeters"] = float(worst_penetration)

    if worst_axis_error > 1e-5:
        report["reason"] = "material_axis_not_reproduced"
        return payload, report
    if worst_bank_after > 0.05:
        report["reason"] = "sole_bank_not_removed"
        return payload, report
    if worst_penetration > PENETRATION_TOLERANCE_METERS:
        report["reason"] = "sole_floor_penetration"
        return payload, report
    if worst_lift > float(contact_tolerance_meters):
        report["reason"] = "sole_contact_lost"
        return payload, report

    report["applied"] = True
    report["reason"] = ("explicit_source_bound_sole_roll_aligned"
                        if authorization is not None else
                        "positive_full_sole_roll_aligned")
    working["sourceSoleRollAlignment"] = copy.deepcopy(report)
    return working, report


def _has_authorization_record(payload):
    return isinstance(payload, dict) and AUTHORIZATION_KEY in payload


__all__ = [
    "apply_source_supported_sole_roll_alignment",
    "authorize_source_sole_roll_correction",
    "AUTHORIZATION_KEY",
    "AUTHORIZATION_SCHEMA",
    "CONTACT_TOLERANCE_METERS",
    "MAX_ALIGNMENT_DEGREES",
    "STRATEGY",
]
