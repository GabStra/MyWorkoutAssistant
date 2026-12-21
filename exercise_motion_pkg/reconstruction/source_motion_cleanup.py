"""Exercise-independent, source-faithful whole-body motion cleanup.

The production bake already has a skeletal projector (bone lengths, contacts,
articulation) in :mod:`sequence_stabilization`; this module only supplies the
missing *policy*: an excess-only temporal de-glitcher that removes high-frequency
reconstruction/processing artefacts relative to the retained source motion and
leaves genuine fast motion, timing, range and equipment coordination untouched.

Design rules
------------
* No exercise names, poses or camera assumptions. Everything is derived from the
  supplied joint tracks and the per-frame source reference.
* Glitch energy is measured as a third difference (jerk proxy) *in excess of the
  source reference at the same sample*, so a sharp turn, fast swing or source
  loop seam that the video actually shows is never attenuated.
* Corrections are local, weighted to zero on clean samples, magnitude-bounded and
  tapered, so slow trajectories keep their shape and fast trajectories keep their
  speed.
* Bone lengths are re-derived from the original per-frame lengths, so a cleaned
  bone direction can never stretch a segment. Contact-anchored joints are bounded
  to a small drift and reported honestly.
* Contact protection merges the source observation with the serialized baked
  contact track the shipped rig actually pins; the rig-space baked track supplies
  the authority when the observation is absent or its bilateral mapping is
  unresolved, so the planted-leg pass never refuses solely for missing evidence.
* The proposal is returned only when independent preservation checks pass;
  otherwise the caller gets the untouched payload plus the failure reasons.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import math
from time import monotonic

import numpy as np
from scipy.ndimage import convolve1d

from exercise_motion_pkg.anatomy_constraints import body_scale
from exercise_motion_pkg.smpl_joint_names import SMPL_JOINT_NAMES, SMPL_JOINT_PARENTS

STRATEGY = "source_relative_excess_temporal_cleanup_v1"
MAX_BONE_ERROR_METERS = 0.002
MAX_CONTACT_DRIFT_METERS = 0.002
MAX_SPEED_GROWTH = 1.05
MIN_RANGE_FRACTION = 0.97


LEG_JOINT_SUFFIXES = ("_hip", "_knee", "_ankle", "_foot")


def _is_leg_joint(name):
    return any(str(name).endswith(suffix) for suffix in LEG_JOINT_SUFFIXES)


def _parents(names):
    index = {name: i for i, name in enumerate(names)}
    parents = {}
    for child, parent in zip(SMPL_JOINT_NAMES, SMPL_JOINT_PARENTS):
        if parent >= 0 and child in index and SMPL_JOINT_NAMES[parent] in index:
            parents[index[child]] = index[SMPL_JOINT_NAMES[parent]]
    return parents


def _breadth_first_order(parents, count):
    children = {}
    for child, parent in parents.items():
        children.setdefault(parent, []).append(child)
    roots = [i for i in range(count) if i not in parents]
    order = list(roots)
    queue = list(roots)
    while queue:
        node = queue.pop(0)
        for child in sorted(children.get(node, ())):
            order.append(child)
            queue.append(child)
    order.extend(i for i in range(count) if i not in order)  # disconnected fallback
    return order


def _local_mean(values, radius, cyclic):
    """Binomial (1,2,1) repeated ``radius`` times, i.e. a smooth local mean."""
    if radius <= 0:
        return values.copy()
    kernel = np.array([1.0, 2.0, 1.0]) / 4.0
    mode = "wrap" if cyclic else "nearest"
    result = values
    for _ in range(int(radius)):
        result = convolve1d(result, kernel, axis=0, mode=mode)
    return result


def _third_difference(values, cyclic):
    """Centered jerk proxy (per frame). Cyclic input includes the loop seam."""
    count = len(values)
    if count < 4:
        return np.zeros_like(values)
    if cyclic:
        previous = np.roll(values, 1, axis=0)
        following = np.roll(values, -1, axis=0)
        following2 = np.roll(values, -2, axis=0)
        return following2 - 3.0 * following + 3.0 * values - previous
    result = np.zeros_like(values)
    if count > 3:
        result[1:count - 2] = values[3:] - 3.0 * values[2:count - 1] + 3.0 * values[1:count - 2] - values[:count - 3]
        result[0] = result[1]
        result[count - 2] = result[count - 3]
        result[count - 1] = result[count - 2]
    return result


def introduced_excess(output, reference, *, body_scale_m=None, reference_allowance=1.25,
                      floor_ratio=0.0006, cyclic=False):
    """Per joint/frame high-frequency energy beyond what the source already has.

    ``output`` and ``reference`` are ``(frames, joints, 3)`` arrays in the same
    world space. Root-relative differences are used so global travel is not a
    glitch. Returns ``(excess, output_jerk, reference_jerk)`` with the two jerk
    arrays aligned to ``output`` frames.
    """
    output = np.asarray(output, float)
    reference = np.asarray(reference, float)
    count = len(output)
    scale = float(body_scale_m if body_scale_m else body_scale(output, [str(i) for i in range(output.shape[1])]))
    # root-relative: subtract the pelvis-like root (first joint by SMPL order).
    out_rel = output - output[:, :1]
    jerk_out = np.linalg.norm(_third_difference(out_rel, cyclic), axis=-1)
    if reference.shape != output.shape:
        return np.zeros_like(jerk_out), jerk_out, np.zeros_like(jerk_out)
    ref_rel = reference - reference[:, :1]
    jerk_ref = np.linalg.norm(_third_difference(ref_rel, cyclic), axis=-1)
    allowance = np.maximum(float(reference_allowance) * jerk_ref, float(floor_ratio) * max(scale, 1e-6))
    return np.maximum(0.0, jerk_out - allowance), jerk_out, jerk_ref


def _rebuild_with_bone_lengths(positions, original, names):
    """Keep cleaned directions but restore each bone's original per-frame length."""
    parents = _parents(names)
    order = _breadth_first_order(parents, positions.shape[1])
    count = positions.shape[0]
    lengths = {}
    for child, parent in parents.items():
        lengths[child] = np.linalg.norm(original[:, child] - original[:, parent], axis=-1)
    rebuilt = positions.copy()
    for child in order:
        parent = parents.get(child)
        if parent is None:
            continue
        direction = positions[:, child] - positions[:, parent]
        norm = np.linalg.norm(direction, axis=-1, keepdims=True)
        safe = norm > 1e-9
        fallback = original[:, child] - original[:, parent]
        fallback_norm = np.maximum(np.linalg.norm(fallback, axis=-1, keepdims=True), 1e-9)
        unit = np.where(safe, direction / np.maximum(norm, 1e-12), fallback / fallback_norm)
        rebuilt[:, child] = rebuilt[:, parent] + unit * lengths[child][:, None]
    return rebuilt


def _unit(values):
    return values / np.maximum(np.linalg.norm(values, axis=-1, keepdims=True), 1e-12)


def _runs(mask):
    runs = []
    start = None
    for index, value in enumerate(mask):
        if value and start is None:
            start = index
        elif not value and start is not None:
            runs.append((start, index - 1))
            start = None
    if start is not None:
        runs.append((start, len(mask) - 1))
    return runs


def _baked_contact_planting(payload, names, count):
    """Rig-space planted mask from the serialized baked contact track.

    ``fixedRig.contactFootTracks`` is the contact authority the shipped rig
    actually enforces: per-frame rig-space ``active`` flags, independent of the
    source observation. It stays authoritative when ``sourceFootSupportEvidence``
    is absent or its bilateral mapping is unresolved, so the planted-leg pass can
    run against real baked contact instead of refusing for missing evidence. Only
    the bound foot joint is protected (the sole the rig pins); the ankle above it
    is solved by the leg IK under its own gates, matching the source-evidence
    path, so this does not change which samples the ordinary cleaner protects.
    """
    mask = np.zeros((count, len(names)), dtype=bool)
    planted = {side: np.zeros(count, dtype=bool) for side in ("left", "right")}
    rig = payload.get("fixedRig")
    tracks = rig.get("contactFootTracks") if isinstance(rig, dict) else None
    if not isinstance(tracks, dict):
        return mask, planted, {"available": False}
    present = {}
    for side in ("left", "right"):
        record = tracks.get(side)
        if not isinstance(record, dict):
            continue
        active = record.get("active")
        if not isinstance(active, list) or len(active) != count:
            continue
        active_array = np.asarray(active, dtype=bool)
        if not active_array.any():
            continue
        present[side] = active_array
        planted[side] = active_array
        joint = (f"{side}_foot" if f"{side}_foot" in names
                 else f"{side}_ankle" if f"{side}_ankle" in names else None)
        if joint is not None:
            mask[:, names.index(joint)] = active_array
    return mask, planted, {
        "available": bool(present),
        "plantedFramesBySide": {side: int(active.sum()) for side, active in present.items()},
    }


def _baked_contact_signature(payload):
    """Compact deterministic view of the baked contact track for reuse digests."""
    rig = payload.get("fixedRig")
    tracks = rig.get("contactFootTracks") if isinstance(rig, dict) else None
    if not isinstance(tracks, dict):
        return None
    signature = {}
    for side in ("left", "right"):
        record = tracks.get(side)
        if not isinstance(record, dict):
            continue
        signature[side] = {
            "active": list(record.get("active") or []),
            "anchorIds": list(record.get("anchorIds") or []),
            "episodes": record.get("episodes"),
        }
    return signature or None


def _support_contact_info(payload, names, count):
    """Normalized rig-space support mask plus per-side planted frames.

    Two independent authorities are merged:

    * ``sourceFootSupportEvidence`` -- the observed support, remapped into the
      baked rig's left/right space by ``motion_space_support_evidence`` so a
      swapped camera assignment protects the correct rig side.
    * ``fixedRig.contactFootTracks`` -- the per-frame contact the shipped rig
      actually pins, in rig space, independent of the observation.

    The baked track fills in when the source observation is absent or its
    bilateral mapping is unresolved (baked tracks are already rig space, so they
    cannot be assigned to the wrong side). This lets the contact-aware planted-leg
    pass run against the authority the renderer enforces rather than refusing for
    missing source evidence; when both describe the same samples the merged mask
    is unchanged, so existing artifacts clean exactly as before.
    """
    mask = np.zeros((count, len(names)), dtype=bool)
    planted = {side: np.zeros(count, dtype=bool) for side in ("left", "right")}
    source_available = False
    source_resolved = False
    bilateral = "identity"
    source_error = None
    try:
        from exercise_motion_pkg.contact_exposures import contact_frame_bounds, is_stationary_contact
        from exercise_motion_pkg.support_contacts import motion_space_support_evidence, motion_support_contacts
        from exercise_motion_pkg.contact_constraints import source_support_mapping_unresolved
        evidence = motion_space_support_evidence(payload)
        source_available = isinstance(evidence, dict) and bool(evidence)
        source_resolved = not source_support_mapping_unresolved(payload)
        contacts = motion_support_contacts(evidence) if source_available else []
        for contact in contacts:
            if not is_stationary_contact(contact):
                continue
            joint = str(contact.get("jointName", ""))
            if joint not in names:
                continue
            start, end = contact_frame_bounds(contact, count)
            if end < start:
                continue
            mask[start:end + 1, names.index(joint)] = True
            side = joint.split("_", 1)[0]
            if side in planted and joint.endswith(("_ankle", "_foot", "_heel")):
                planted[side][start:end + 1] = True
        mapping = evidence.get("motionSpaceMapping") if isinstance(evidence, dict) else None
        bilateral = (mapping or {}).get("bilateralAssignment", "identity")
    except Exception as exc:  # observation is optional; absence is reported, not fatal
        source_error = type(exc).__name__

    baked_mask, baked_planted, baked_report = _baked_contact_planting(payload, names, count)
    baked_available = bool(baked_report.get("available"))
    mask |= baked_mask
    for side in planted:
        planted[side] |= baked_planted[side]

    sources = []
    if source_available:
        sources.append("sourceFootSupportEvidence")
    if baked_available:
        sources.append("bakedContactFootTracks")
    report = {
        "available": bool(source_available or baked_available),
        # Baked tracks are rig space and authoritative, so they resolve the side
        # even when the source mapping is unresolved.
        "resolved": bool(source_resolved or baked_available),
        "source": "+".join(sources) if sources else "none",
        "pinnedSamples": int(mask.sum()),
        "protectedJointNames": sorted({names[i] for i in np.nonzero(mask.any(axis=0))[0]}),
        "bilateralAssignment": bilateral,
        "bakedContactTracks": baked_report,
    }
    if source_error is not None:
        report["sourceError"] = source_error
    return mask, planted, report


def _planted_by_side(protected, names, count):
    planted = {}
    for side in ("left", "right"):
        active = np.zeros(count, dtype=bool)
        for part in ("ankle", "foot"):
            name = f"{side}_{part}"
            if name in names:
                active |= protected[:, names.index(name)]
        planted[side] = active
    return planted


def _authority_digest(payload, equipment_constraints, protected_joints, fps, cyclic,
                      reference_joints):
    contents = {
        "support": payload.get("sourceFootSupportEvidence"),
        "camera": payload.get("sourcePoseCameraReference"),
        "equipment": equipment_constraints,
        "protected": (None if protected_joints is None
                      else np.asarray(protected_joints, dtype=bool).tolist()),
        "fps": fps,
        "cyclic": cyclic,
        "reference": (None if reference_joints is None
                      else hashlib.sha256(np.asarray(reference_joints, dtype=float).tobytes()).hexdigest()),
        # Baked contact authority now feeds the planted mask, so reuse must be
        # invalidated when the track changes even if the source evidence does not.
        "bakedContact": _baked_contact_signature(payload),
    }
    return hashlib.sha256(json.dumps(contents, sort_keys=True, separators=(",", ":"),
                                     default=str).encode("utf-8")).hexdigest()


LEG_PARTS = ("hip", "knee", "ankle", "foot")


def _leg_side_indices(names, side):
    indices = {}
    for part in LEG_PARTS:
        name = f"{side}_{part}"
        if name in names:
            indices[part] = names.index(name)
    return indices


def _smooth_on_runs(values, active, radius):
    """Symmetric local mean restricted to contiguous active runs (no bleed)."""
    result = values.copy()
    if radius <= 0:
        return result
    for start, end in _runs(active):
        if end - start < 2:
            continue
        result[start:end + 1] = _local_mean(values[start:end + 1], radius, cyclic=False)
    return result


def _two_bone_knee(hip, ankle, old_knee, pole, upper, lower):
    """Planar two-bone knee on the pole side; exact ``upper``/``lower`` lengths."""
    vector = ankle - hip
    distance = float(np.linalg.norm(vector))
    if distance <= 1e-9 or distance >= upper + lower - 1e-6 or distance <= abs(upper - lower) + 1e-6:
        return None
    axis = vector / distance
    along = (upper * upper - lower * lower + distance * distance) / (2.0 * distance)
    height = np.sqrt(max(upper * upper - along * along, 0.0))
    lateral = pole - axis * float(np.dot(pole, axis))
    if float(np.linalg.norm(lateral)) < 1e-9:
        lateral = (old_knee - hip) - axis * float(np.dot(old_knee - hip, axis))
    norm = float(np.linalg.norm(lateral))
    if norm < 1e-12:
        return None
    return hip + along * axis + height * (lateral / norm)


def _peak_speed(track):
    if len(track) < 2:
        return 0.0
    return float(np.linalg.norm(np.diff(track, axis=0), axis=-1).max(initial=0.0))


def _apply_planted_leg_ik(points, reference, names, planted_by_side, excess, *,
                          control_radius, floor, max_speed_growth=MAX_SPEED_GROWTH):
    """Contact-aware leg cleanup for planted chains.

    The observed planted joint (foot/ankle) is held byte-identical, the hip stays
    fixed by the untouched pelvis, and only the ankle/knee that carry introduced
    excess are re-solved. Ankle and shin lengths are preserved exactly, so a real
    pivot cannot drift. Any unreachable or speed-violating side is rejected as a
    whole; unsupported input therefore yields no modification.
    """
    candidate = points.copy()
    applied_sides = []
    details = {}
    for side in ("left", "right"):
        planted = np.asarray(planted_by_side.get(side, np.zeros(len(points), dtype=bool)),
                             dtype=bool)
        leg = _leg_side_indices(names, side)
        if len(leg) < len(LEG_PARTS) or not planted.any():
            continue
        hip_i, knee_i, ankle_i, foot_i = (leg[part] for part in LEG_PARTS)
        hip = points[:, hip_i]
        knee = points[:, knee_i]
        ankle = points[:, ankle_i]
        foot = points[:, foot_i]
        thigh = np.linalg.norm(knee - hip, axis=-1)
        shin = np.linalg.norm(ankle - knee, axis=-1)
        ankle_len = np.linalg.norm(ankle - foot, axis=-1)
        ankle_edit = planted & (excess[:, ankle_i] > floor)
        knee_edit = planted & (excess[:, knee_i] > floor)
        edit = ankle_edit | knee_edit
        # The hip is a fixed pelvis socket in the shipped rig: its offset has
        # lateral components and the resync owner keeps the stored socket
        # orientation, so relative hip (leg-root) excess is a pelvis
        # rotation/translation property this distal solver cannot represent. It
        # is measured and reported, never silently moved. The distal chain is
        # still solved with the hip held byte-identical; the speed/bone/excess
        # gates below reject the side when a root glitch makes the knee/ankle
        # solution unfaithful, so an unownable root is never faked into a
        # distal edit, but a small root residual does not by itself veto a
        # source-faithful knee/ankle correction.
        hip_root_excess = float(excess[planted, hip_i].sum())
        if not edit.any():
            details[side] = {"editedFrames": 0, "plantedFrames": int(planted.sum()),
                             "hipRootExcessUntouched": hip_root_excess,
                             "reason": (None if hip_root_excess <= floor
                                        else "leg_root_only_excess_not_owned")}
            continue
        ankle_vec = ankle - foot
        smoothed_ankle = _smooth_on_runs(ankle_vec, planted, control_radius)
        new_ankle = ankle.copy()
        new_ankle[ankle_edit] = (foot[ankle_edit]
                                 + _unit(smoothed_ankle[ankle_edit]) * ankle_len[ankle_edit, None])
        axis_vec = new_ankle - hip
        axis = _unit(axis_vec)
        # Smooth the knee *position*, then project onto the feasible circle.
        # Smoothing the perpendicular direction alone cannot remove a planar
        # wobble whose direction is constant but magnitude varies.
        target_knee = _smooth_on_runs(knee, planted, control_radius)
        thigh_vec = target_knee - hip
        smoothed_pole = thigh_vec - axis * np.sum(thigh_vec * axis, axis=-1, keepdims=True)
        new_knee = knee.copy()
        unreachable = False
        for frame in np.nonzero(edit)[0]:
            solution = _two_bone_knee(hip[frame], new_ankle[frame], knee[frame],
                                      smoothed_pole[frame],
                                      float(thigh[frame]), float(shin[frame]))
            if solution is None:
                unreachable = True
                break
            new_knee[frame] = solution
        if unreachable:
            details[side] = {"editedFrames": 0, "plantedFrames": int(planted.sum()),
                             "hipRootExcessUntouched": hip_root_excess,
                             "reason": "unreachable_planted_geometry"}
            continue
        side_candidate = candidate.copy()
        side_candidate[:, knee_i] = new_knee
        side_candidate[:, ankle_i] = np.where(edit[:, None], new_ankle, ankle)
        speed_ok = True
        for part in ("knee", "ankle", "foot"):
            index = leg[part]
            before = _peak_speed(points[:, index])
            ref = _peak_speed(reference[:, index])
            after = _peak_speed(side_candidate[:, index])
            if after > max_speed_growth * max(before, ref) + 1e-9:
                speed_ok = False
                break
            baseline = min(before, ref)
            if baseline > 0.005 and after < 0.90 * baseline - 1e-9:
                speed_ok = False
                break
        if not speed_ok:
            details[side] = {"editedFrames": 0, "plantedFrames": int(planted.sum()),
                             "hipRootExcessUntouched": hip_root_excess,
                             "reason": "speed_preservation"}
            continue
        bone_error = 0.0
        for child_i, parent_i in ((knee_i, hip_i), (ankle_i, knee_i), (foot_i, ankle_i)):
            original = np.linalg.norm(points[:, child_i] - points[:, parent_i], axis=-1)
            edited = np.linalg.norm(side_candidate[:, child_i] - side_candidate[:, parent_i], axis=-1)
            bone_error = max(bone_error, float(np.max(np.abs(edited - original), initial=0.0)))
        if bone_error > MAX_BONE_ERROR_METERS:
            details[side] = {"editedFrames": 0, "plantedFrames": int(planted.sum()),
                             "hipRootExcessUntouched": hip_root_excess,
                             "reason": "bone_length_preservation"}
            continue
        after_excess, _, _ = introduced_excess(side_candidate, reference,
                                               body_scale_m=body_scale(points, names))
        before_sum = float(excess[:, [knee_i, ankle_i]].sum())
        after_sum = float(after_excess[:, [knee_i, ankle_i]].sum())
        if after_sum > before_sum + 1e-9:
            details[side] = {"editedFrames": 0, "plantedFrames": int(planted.sum()),
                             "hipRootExcessUntouched": hip_root_excess,
                             "reason": "excess_not_reduced"}
            continue
        candidate = side_candidate
        applied_sides.append(side)
        details[side] = {"editedFrames": int(edit.sum()),
                         "plantedFrames": int(planted.sum()),
                         "hipRootExcessUntouched": hip_root_excess,
                         "excessBefore": before_sum, "excessAfter": after_sum,
                         "boneLengthErrorMeters": bone_error,
                         "maxCorrectionMeters": float(np.linalg.norm(
                             candidate[:, [knee_i, ankle_i]] - points[:, [knee_i, ankle_i]],
                             axis=-1).max(initial=0.0))}
    return (candidate if applied_sides else None,
            {"applied": bool(applied_sides), "sides": applied_sides, "details": details})


def _grip_relationship(equipment):
    if isinstance(equipment, dict):
        relationship = equipment.get("handRelationship")
        if isinstance(relationship, str):
            return relationship
    return "none"



def _grip_distance(payload, names, points, constraint):
    """Resolve the rigid-pair distance through the shared equipment owner.

    Only ``rigid_pair`` is a spacing constraint. Any other declared relationship
    is reported by the caller as unsupported and never turned into one here. The
    measured/robust distance and tolerance are owned by
    :func:`equipment_constraints.calibrated_grip_constraint`, so this cleanup
    cannot drift from the production grip gate.
    """
    if not isinstance(constraint, dict) or constraint.get("handRelationship") != "rigid_pair":
        return None
    from exercise_motion_pkg.equipment_constraints import calibrated_grip_constraint
    shared = calibrated_grip_constraint({"equipmentConstraints": constraint}, points, names)
    if not shared.get("available"):
        return None
    return {"pair": list(shared["endpointPair"]),
            "distanceMeters": float(shared["distanceMeters"]),
            "toleranceMeters": float(shared["toleranceMeters"])}


def _apply_grip(rebuilt, names, grip):
    """Restore measured rigid-pair spacing only within bone-length authority.

    The symmetric hand translation is the minimal spacing fix, but it changes the
    terminal hand bone length. If that cost exceeds the authoritative bone gate
    the grip fix is refused and reported instead of silently breaking the rig;
    the production owner (``_stabilize_rigid_paired_hand_spacing``) is the path
    for larger corrections.
    """
    if grip is None:
        return rebuilt, {"required": False}
    left, right = [names.index(n) for n in grip["pair"]]
    distance = grip["distanceMeters"]
    spacing = np.linalg.norm(rebuilt[:, left] - rebuilt[:, right], axis=-1)
    error = float(np.max(np.abs(spacing - distance), initial=0.0))
    if error <= 1e-4:
        return rebuilt, {"required": True, "applied": False, "maxSpacingErrorMeters": error,
                         "distanceMeters": distance, "toleranceMeters": grip["toleranceMeters"]}
    axis = rebuilt[:, right] - rebuilt[:, left]
    norm = np.maximum(np.linalg.norm(axis, axis=-1, keepdims=True), 1e-9)
    unit = axis / norm
    shift = (spacing - distance)[:, None] / 2.0
    candidate = rebuilt.copy()
    candidate[:, left] += unit * shift
    candidate[:, right] -= unit * shift
    # Hand bones terminate at the moved joints; parent is the ipsilateral wrist.
    bone_error = 0.0
    for hand, wrist in (("left_hand", "left_wrist"), ("right_hand", "right_wrist")):
        if hand in names and wrist in names:
            before = np.linalg.norm(rebuilt[:, names.index(hand)] - rebuilt[:, names.index(wrist)], axis=-1)
            after = np.linalg.norm(candidate[:, names.index(hand)] - candidate[:, names.index(wrist)], axis=-1)
            bone_error = max(bone_error, float(np.max(np.abs(after - before), initial=0.0)))
    if bone_error > MAX_BONE_ERROR_METERS:
        return rebuilt, {"required": True, "applied": False,
                         "reason": "grip_bone_length_cost_exceeds_authority",
                         "maxSpacingErrorMeters": error, "distanceMeters": distance,
                         "toleranceMeters": grip["toleranceMeters"],
                         "handBoneLengthCostMeters": bone_error}
    candidate_spacing = np.linalg.norm(candidate[:, left] - candidate[:, right], axis=-1)
    return candidate, {"required": True, "applied": True, "distanceMeters": distance,
                       "toleranceMeters": grip["toleranceMeters"],
                       "handBoneLengthCostMeters": bone_error,
                       "maxSpacingErrorMeters": float(np.max(np.abs(candidate_spacing - distance), initial=0.0))}


def _robust_range(points):
    """Per-joint 10th-90th percentile span per axis; sparse glitch samples cannot inflate it."""
    if len(points) < 5:
        return np.linalg.norm(np.ptp(points, axis=0), axis=-1)
    low = np.percentile(points, 10.0, axis=0)
    high = np.percentile(points, 90.0, axis=0)
    return np.linalg.norm(high - low, axis=-1)


def _joint_metrics(points, names):
    velocity = np.diff(points, axis=0) if len(points) > 1 else np.zeros((1, points.shape[1], 3))
    peak = np.linalg.norm(velocity, axis=-1).max(axis=0) if len(points) > 1 else np.zeros(points.shape[1])
    span = _robust_range(points)
    return {"peakSpeedMetersPerFrame": {names[i]: float(peak[i]) for i in range(len(names))},
            "rangeMeters": {names[i]: float(span[i]) for i in range(len(names))}}


# --------------------------------------------------------------------------- #
# Pelvis (root) absolute rigid cleanup
#
# The pelvis is the rig root: its *position* is the stored root track
# (``fixedRig.coordinates[:, :3]``), which the production resync writes exactly
# from the keyframe root, and its *orientation* is the free root rotation slot.
# A pelvis correction is therefore a rigid whole-body transform about the root
# (translation shifts every joint equally; rotation rotates every joint about the
# pelvis). That preserves every bone length and the entire relative pose
# exactly, so it is the only pelvis edit that cannot break the rig.
#
# Both transforms move every joint, including planted soles, so they are only
# admissible on frames where no observed support contact is planted. The
# detector measures *absolute* pelvis motion (``introduced_excess`` is
# root-relative by design and is blind to root travel) against the source's
# absolute pelvis motion at the same sample.
# --------------------------------------------------------------------------- #

# Per-frame absolute root translation beyond the source that is material: below
# ~0.4% of body scale (a few millimetres) a root shift is sub-image-pixel and
# indistinguishable from estimator noise, so it is reported, not edited.
PELVIS_TRANSLATION_MATERIAL_RATIO = 0.004
# Per-frame pelvis-orientation excess measured on unit basis vectors (a radian
# like quantity); below this the orientation tracks the source.
PELVIS_ROTATION_MATERIAL_RATIO = 0.02


def _pelvis_basis(points, names):
    """Right-handed pelvis basis: lateral (hip axis), up (spine), forward."""
    index = {name: i for i, name in enumerate(names)}
    required = ("pelvis", "left_hip", "right_hip", "spine1")
    if not all(name in index for name in required):
        return None
    lateral = _unit(points[:, index["left_hip"]] - points[:, index["right_hip"]])
    up = points[:, index["spine1"]] - points[:, index["pelvis"]]
    up = _unit(up - lateral * np.sum(up * lateral, axis=-1, keepdims=True))
    forward = np.cross(lateral, up)
    return lateral, up, forward


def _pelvis_translation_excess(points, reference, root_index, *, body_scale_m,
                               reference_allowance, floor_ratio, cyclic):
    """Per-frame absolute pelvis-translation glitch beyond the source sample."""
    out = points[:, root_index]
    ref = reference[:, root_index]
    jerk_out = np.linalg.norm(_third_difference(out, cyclic), axis=-1)
    jerk_ref = np.linalg.norm(_third_difference(ref, cyclic), axis=-1)
    allowance = np.maximum(float(reference_allowance) * jerk_ref,
                           float(floor_ratio) * max(float(body_scale_m), 1e-6))
    return np.maximum(0.0, jerk_out - allowance)


def _pelvis_rotation_excess(points, reference, names, *, reference_allowance, cyclic):
    """Per-frame pelvis-orientation glitch beyond the source sample (unit basis)."""
    basis_out = _pelvis_basis(points, names)
    basis_ref = _pelvis_basis(reference, names)
    if basis_out is None or basis_ref is None:
        zeros = np.zeros(len(points))
        return zeros, zeros, zeros
    jerk_out = np.zeros(len(points))
    jerk_ref = np.zeros(len(points))
    for out_axis, ref_axis in zip(basis_out, basis_ref):
        jerk_out += np.linalg.norm(_third_difference(out_axis, cyclic), axis=-1)
        jerk_ref += np.linalg.norm(_third_difference(ref_axis, cyclic), axis=-1)
    allowance = float(reference_allowance) * jerk_ref + 1e-4
    return np.maximum(0.0, jerk_out - allowance), jerk_out, jerk_ref


def _merge_rigid_transform(points, root_index, delta=None, rotation=None):
    """Apply a per-frame rigid transform about the root to every joint."""
    centred = points - points[:, root_index][:, None, :]
    if rotation is not None:
        centred = np.einsum("fij,fkj->fki", rotation, centred)
    result = centred + points[:, root_index][:, None, :]
    if delta is not None:
        result = result + delta[:, None, :]
    return result


def _blend_rotation_toward(target, source, weight):
    """Per-frame rotation taking ``source`` basis to ``target`` basis, slerped by weight."""
    # Orthonormalize each basis into a 3x3 (columns lat, up, fwd).
    def matrix_of(basis):
        return np.stack(basis, axis=-1)
    rot = np.einsum("fij,fjk->fik", matrix_of(target),
                    np.transpose(matrix_of(source), (0, 2, 1)))
    from scipy.spatial.transform import Rotation
    rotvec = Rotation.from_matrix(rot).as_rotvec() * np.clip(weight, 0.0, 1.0)[:, None]
    return Rotation.from_rotvec(rotvec).as_matrix()


def _coupled_root_leg_translation(points, reference, names, planted_by_side,
                                  translation_excess, *, root_index, control_radius,
                                  floor, cyclic, max_iterations=8,
                                  max_speed_growth=MAX_SPEED_GROWTH):
    """Translate the root while a planted sole is held, re-solving that leg.

    A contact-free rigid root shift moves every planted sole. The smallest edit
    that preserves the observed sole is therefore *coupled*: move the root, hold
    the planted ankle and foot byte-identical (the foot bone fully determines the
    shoe/sole), and re-solve only the knee with the exact thigh/shin lengths. The
    requested root target is projected onto the reachable sphere about the
    planted ankle, because a target beyond leg reach is infeasible rather than
    cleanable.

    Only samples carrying introduced root excess are edited, so a source-faithful
    root path -- including a low-frequency arc the planted straight-leg geometry
    forces -- is left untouched. Returns ``(candidate_or_None, report)``.
    """
    models = {}
    for side in ("left", "right"):
        planted = np.asarray(planted_by_side.get(side, np.zeros(len(points), dtype=bool)),
                             dtype=bool)
        leg = _leg_side_indices(names, side)
        if len(leg) < len(LEG_PARTS) or not planted.any():
            continue
        hip_i, knee_i, ankle_i, foot_i = (leg[part] for part in LEG_PARTS)
        models[side] = {
            "planted": planted, "hip": hip_i, "knee": knee_i,
            "ankle": ankle_i, "foot": foot_i,
            "upper": np.linalg.norm(points[:, knee_i] - points[:, hip_i], axis=-1),
            "lower": np.linalg.norm(points[:, ankle_i] - points[:, knee_i], axis=-1),
            "offset": points[:, hip_i] - points[:, root_index],
        }
    if not models:
        return None, {"applied": False, "reason": "no_planted_leg"}

    weight_kernel = np.array([0.25, 0.5, 0.25])
    mode = "wrap" if cyclic else "nearest"
    input_speed = np.linalg.norm(np.diff(points, axis=0), axis=-1).max(axis=0)
    reference_speed = np.linalg.norm(np.diff(reference, axis=0), axis=-1).max(axis=0)
    input_relative = np.linalg.norm(
        np.diff(points - points[:, [root_index]], axis=0), axis=-1).max(axis=0)
    reference_relative = np.linalg.norm(
        np.diff(reference - reference[:, [root_index]], axis=0), axis=-1).max(axis=0)

    def root_excess(values):
        return _pelvis_translation_excess(
            values, reference, root_index, body_scale_m=1.0,
            reference_allowance=1.25, floor_ratio=0.0, cyclic=cyclic)

    current = points.copy()
    total = float(root_excess(current).sum())
    report = {"applied": False, "excessBefore": float(translation_excess.sum()),
              "excessAfter": total, "sides": [], "frames": [],
              "reachClampedFrames": [], "maximumCorrectionMeters": 0.0,
              "maximumKneeCorrectionMeters": 0.0}
    max_correction = 0.0
    max_knee_correction = 0.0
    clamped_frames = set()
    applied_frames = set()

    for _iteration in range(max(1, int(max_iterations))):
        residual = root_excess(current)
        weight = (residual > floor).astype(float)
        if not weight.any():
            break
        weight = convolve1d(weight, weight_kernel, axis=0, mode=mode)
        target = _local_mean(current[:, root_index], control_radius, cyclic)
        desired_root = current[:, root_index] + weight[:, None] * (
            target - current[:, root_index])

        # Project each planted hip onto the reachable two-bone annulus about the
        # observed ankle (held sole), then back out the implied root.
        side_roots = []
        for side, model in models.items():
            ankle = points[:, model["ankle"]]
            hip_desired = desired_root + model["offset"]
            vector = hip_desired - ankle
            distance = np.linalg.norm(vector, axis=-1)
            low = np.abs(model["upper"] - model["lower"]) + 1e-5
            high = model["upper"] + model["lower"] - 1e-5
            corrected_hip = hip_desired.copy()
            for frame in np.nonzero(model["planted"] & (weight > 0))[0]:
                if distance[frame] > high[frame] or distance[frame] < low[frame]:
                    if distance[frame] > 1e-12:
                        amount = float(np.clip(distance[frame], low[frame], high[frame]))
                        corrected_hip[frame] = ankle[frame] + vector[frame] * (
                            amount / distance[frame])
                        clamped_frames.add(int(frame))
            side_roots.append(corrected_hip - model["offset"])
        desired_root = np.mean(side_roots, axis=0)
        delta = desired_root - current[:, root_index]
        trial = _merge_rigid_transform(current, root_index, delta=delta)

        unreachable = False
        for side, model in models.items():
            hip_i, knee_i = model["hip"], model["knee"]
            ankle_i, foot_i = model["ankle"], model["foot"]
            # The observed sole is authoritative: restore it after the shift.
            trial[:, ankle_i] = points[:, ankle_i]
            trial[:, foot_i] = points[:, foot_i]
            hip = trial[:, hip_i]
            ankle = points[:, ankle_i]
            knee = current[:, knee_i]
            axis = _unit(ankle - hip)
            thigh = points[:, knee_i] - points[:, hip_i]
            pole = thigh - axis * np.sum(thigh * axis, axis=-1, keepdims=True)
            solved = knee.copy()
            for frame in np.nonzero(model["planted"])[0]:
                solution = _two_bone_knee(
                    hip[frame], ankle[frame], knee[frame], pole[frame],
                    float(model["upper"][frame]), float(model["lower"][frame]))
                if solution is None:
                    unreachable = True
                    break
                solved[frame] = solution
                max_knee_correction = max(
                    max_knee_correction,
                    float(np.linalg.norm(solution - points[frame, knee_i])))
            if unreachable:
                break
            trial[:, knee_i] = solved
        if unreachable:
            report["reason"] = "unreachable_planted_leg"
            break

        # A rigid root translation legitimately changes every joint's absolute
        # speed, so judge upper-body shape on root-relative tracks (matching the
        # shared acceptance gate). The absolute root track is the cleaned
        # quantity; the planted knee's absolute path is the physical result and
        # is guarded directly.
        after_relative = np.linalg.norm(
            np.diff(trial - trial[:, [root_index]], axis=0), axis=-1).max(axis=0)
        relative_limit = max_speed_growth * np.maximum(input_relative,
                                                       reference_relative)
        leg_indices = {model[key] for model in models.values()
                       for key in ("hip", "knee", "ankle", "foot")}
        upper = [index for index in range(len(names))
                 if index not in leg_indices and index != root_index]
        failing = [index for index in upper
                   if after_relative[index] > relative_limit[index] + 1e-9]
        if failing:
            report["reason"] = "speed_growth"
            report["speedFailure"] = {
                "joint": names[failing[0]],
                "after": float(after_relative[failing[0]]),
                "limit": float(relative_limit[failing[0]]),
            }
            break
        root_after = float(np.linalg.norm(np.diff(trial[:, root_index], axis=0),
                                          axis=-1).max(initial=0.0))
        root_limit = max_speed_growth * max(float(input_speed[root_index]),
                                            float(reference_speed[root_index]))
        root_baseline = min(float(input_speed[root_index]),
                            float(reference_speed[root_index]))
        if (root_after > root_limit + 1e-9
                or (root_baseline > 0.005
                    and root_after < 0.90 * root_baseline - 1e-9)):
            report["reason"] = "speed_preservation"
            report["speedFailure"] = {"joint": names[root_index], "after": root_after,
                                      "input": float(input_speed[root_index]),
                                      "reference": float(reference_speed[root_index])}
            break
        knee_speed_failure = False
        for model in models.values():
            index = model["knee"]
            after_knee = float(np.linalg.norm(np.diff(trial[:, index], axis=0),
                                              axis=-1).max(initial=0.0))
            limit = max_speed_growth * max(float(input_speed[index]),
                                           float(reference_speed[index]))
            baseline = min(float(input_speed[index]), float(reference_speed[index]))
            if (after_knee > limit + 1e-9
                    or (baseline > 0.005
                        and after_knee < 0.90 * baseline - 1e-9)):
                knee_speed_failure = True
                report["speedFailure"] = {
                    "joint": names[index], "after": after_knee,
                    "input": float(input_speed[index]),
                    "reference": float(reference_speed[index])}
                break
        if knee_speed_failure:
            report["reason"] = "speed_preservation"
            break

        after = float(root_excess(trial).sum())
        if after >= total - 1e-12:
            report["reason"] = "excess_not_reduced"
            break
        applied_frames.update(int(f) for f in np.nonzero(
            np.abs(delta).max(axis=-1) > 1e-12)[0])
        current = trial
        total = after
        max_correction = max(max_correction, float(np.abs(delta).max(initial=0.0)))
        report.update({"applied": True, "excessAfter": total,
                       "maximumCorrectionMeters": max_correction})

    if not report["applied"]:
        return None, report
    report["reason"] = "coupled_root_leg_solve"
    report["sides"] = sorted(models)
    report["frames"] = sorted(applied_frames)
    report["reachClampedFrames"] = sorted(clamped_frames)
    report["maximumKneeCorrectionMeters"] = max_knee_correction
    return current, report


def _apply_pelvis_cleanup(points, reference, names, protected_mask, *, root_index,
                          translation_excess, rotation_excess, control_radius,
                          translation_floor, rotation_floor, cyclic,
                          allow_rotation, max_contact_drift, planted_by_side=None):
    """Pelvis translation/rotation cleanup, rigid on free frames, coupled on planted ones.

    Returns ``(candidate_or_None, report)``. A free-frame transform is a rigid
    whole-body motion, preserving bone lengths and relative pose exactly. On
    planted frames an optional ``planted_by_side`` map enables the coupled
    root/leg solve: the root still translates, the observed sole is held
    byte-identical and only the knee is re-solved. The report carries the precise
    reason when evidence exists but the edit is not admissible (unreachable
    planted leg, or the fixed rig cannot carry a reorientation).
    """
    free = ~np.asarray(protected_mask, dtype=bool).any(axis=1)
    report = {"applied": False, "rootJoint": names[root_index],
              "translation": {"applied": False, "excessBefore": float(translation_excess.sum()),
                              "excessAfter": float(translation_excess.sum()),
                              "frames": []},
              "rotation": {"applied": False, "excessBefore": float(rotation_excess.sum()),
                           "excessAfter": float(rotation_excess.sum()),
                           "frames": []},
              "contactFreeFrames": int(free.sum())}
    candidate = points.copy()
    weight_kernel = np.array([0.25, 0.5, 0.25])
    mode = "wrap" if cyclic else "nearest"

    # ---- translation ------------------------------------------------------- #
    trans_frames = np.nonzero(translation_excess > translation_floor)[0]
    if len(trans_frames):
        report["translation"]["frames"] = trans_frames.tolist()
        blocked = [int(f) for f in trans_frames if not free[f]]
        if blocked:
            coupled, coupled_report = ((None, {"applied": False,
                                               "reason": "blocked_by_planted_contact"})
                                       if not planted_by_side
                                       else _coupled_root_leg_translation(
                                           points, reference, names, planted_by_side,
                                           translation_excess, root_index=root_index,
                                           control_radius=control_radius,
                                           floor=translation_floor, cyclic=cyclic))
            if coupled is not None:
                candidate = coupled
                report["translation"].update(coupled_report)
                report["translation"]["reason"] = "coupled_root_leg_solve"
                report["translation"]["applied"] = True
                drift = (float(np.linalg.norm(candidate - points, axis=-1)[protected_mask]
                               .max(initial=0.0))
                         if np.asarray(protected_mask).any() else 0.0)
                if drift > max_contact_drift + 1e-9:
                    candidate = points.copy()
                    report["translation"].update({
                        "applied": False, "reason": "contact_drift"})
            else:
                report["translation"].update({
                    "reason": str(coupled_report.get("reason")
                                  or "blocked_by_planted_contact"),
                    "blockedFrames": blocked,
                })
                for key in ("excessAfter", "speedFailure", "reachClampedFrames"):
                    if coupled_report.get(key) is not None:
                        report["translation"][f"coupled_{key}"] = coupled_report[key]
        else:
            max_correction = 0.0
            for _ in range(4):
                residual = _pelvis_translation_excess(
                    candidate, reference, root_index, body_scale_m=1.0,
                    reference_allowance=1.25, floor_ratio=0.0, cyclic=cyclic)
                weight = (residual > translation_floor).astype(float) * free
                weight = convolve1d(weight, weight_kernel, axis=0, mode=mode) * free
                if not weight.any():
                    break
                target = _local_mean(candidate[:, root_index], control_radius, cyclic)
                delta = weight[:, None] * (target - candidate[:, root_index])
                trial = _merge_rigid_transform(candidate, root_index, delta=delta)
                drift = float(np.linalg.norm(trial - points, axis=-1)[protected_mask].max(initial=0.0)) if np.asarray(protected_mask).any() else 0.0
                if drift > max_contact_drift + 1e-9:
                    report["translation"]["reason"] = "contact_drift"
                    break
                trial_residual = _pelvis_translation_excess(
                    trial, reference, root_index, body_scale_m=1.0,
                    reference_allowance=1.25, floor_ratio=0.0, cyclic=cyclic)
                if float(trial_residual.sum()) >= float(residual.sum()) - 1e-12:
                    break
                candidate = trial
                max_correction = max(max_correction, float(np.abs(delta).max(initial=0.0)))
                report["translation"].update({
                    "applied": True, "excessAfter": float(trial_residual.sum()),
                    "maximumCorrectionMeters": max_correction})
            if report["translation"].get("applied"):
                drift = float(np.linalg.norm(candidate - points, axis=-1)[protected_mask].max(initial=0.0)) if np.asarray(protected_mask).any() else 0.0
                if drift > max_contact_drift + 1e-9:
                    candidate = points.copy()
                    report["translation"].update({"applied": False, "reason": "contact_drift"})
    else:
        report["translation"]["reason"] = "source_faithful_below_material"

    # ---- rotation ---------------------------------------------------------- #
    rot_frames = np.nonzero(rotation_excess > rotation_floor)[0]
    if not len(rot_frames):
        report["rotation"]["reason"] = "source_faithful_below_material"
    elif not allow_rotation:
        report["rotation"]["reason"] = "fixed_rig_cannot_carry_root_reorientation"
        report["rotation"]["frames"] = rot_frames.tolist()
    else:
        report["rotation"]["frames"] = rot_frames.tolist()
        rot_blocked = [int(f) for f in rot_frames if not free[f]]
        if rot_blocked:
            report["rotation"]["reason"] = "blocked_by_planted_contact"
            report["rotation"]["blockedFrames"] = rot_blocked
        else:
            basis = _pelvis_basis(candidate, names)
            if basis is None:
                report["rotation"]["reason"] = "pelvis_basis_unavailable"
            else:
                weight = (rotation_excess > rotation_floor).astype(float) * free
                weight = convolve1d(weight, weight_kernel, axis=0, mode=mode) * free
                lateral_smoothed = _local_mean(basis[0], control_radius, cyclic)
                up_smoothed = _local_mean(basis[1], control_radius, cyclic)
                # Re-orthonormalize the smoothed basis per frame.
                lateral_target = _unit(lateral_smoothed)
                up_target = _unit(up_smoothed - lateral_target * np.sum(
                    up_smoothed * lateral_target, axis=-1, keepdims=True))
                forward_target = np.cross(lateral_target, up_target)
                target = (lateral_target, up_target, forward_target)
                rotation = _blend_rotation_toward(target, basis, weight)
                trial = _merge_rigid_transform(candidate, root_index, rotation=rotation)
                drift = float(np.linalg.norm(trial - points, axis=-1)[protected_mask].max(initial=0.0))                     if np.asarray(protected_mask).any() else 0.0
                after, _, _ = _pelvis_rotation_excess(
                    trial, reference, names, reference_allowance=1.25, cyclic=cyclic)
                if drift <= max_contact_drift + 1e-9 and float(after.sum()) < float(rotation_excess.sum()) - 1e-12:
                    candidate = trial
                    report["rotation"].update({
                        "applied": True, "excessAfter": float(after.sum()),
                        "maximumRotationDegrees": float(np.degrees(
                            np.arccos(np.clip((np.trace(rotation, axis1=1, axis2=2) - 1.0) / 2.0,
                                              -1.0, 1.0))).max(initial=0.0))})
                else:
                    report["rotation"]["reason"] = (
                        "contact_drift" if drift > max_contact_drift + 1e-9 else "excess_not_reduced")

    report["applied"] = bool(report["translation"]["applied"] or report["rotation"]["applied"])
    return (candidate if report["applied"] else None), report


def _event_identities(payload):
    from exercise_motion_pkg.motion_metrics import track_discontinuity_metrics
    names = list(payload.get("jointNames") or [])
    frames = payload.get("frames") or []
    if not frames or "pelvis" not in names:
        return None
    tracks = {n: np.asarray([f["joints"][n] for f in frames], float) for n in names}
    reference = None
    if all("sourceJoints" in f for f in frames):
        reference = {n: np.asarray([f["sourceJoints"][n] for f in frames], float) for n in names}
    metrics = track_discontinuity_metrics(
        tracks, root_joint="pelvis", fps=float(payload.get("fps", 30.0)),
        reference_tracks=reference, reference_fps=float(payload.get("fps", 30.0)))
    return {(e["joint"], int(round(float(e["timeSec"]) * 100)))
            for e in metrics.get("events", []) if e.get("introducedByProcessing")}


def _payload_joints(payload, names):
    frames = payload.get("frames") or []
    return np.asarray([[frame["joints"][n] for n in names] for frame in frames], float)


def _reference_joints(payload, names):
    frames = payload.get("frames") or []
    if not frames or not all("sourceJoints" in frame for frame in frames):
        return None
    return np.asarray([[frame["sourceJoints"][n] for n in names] for frame in frames], float)


def pose_digest(payload):
    contents = {"fps": payload.get("fps"), "jointNames": payload.get("jointNames"),
                "frames": [{k: frame.get(k) for k in ("timeSec", "joints", "sourceJoints")}
                           for frame in payload.get("frames", [])],
                "loop": payload.get("loop"), "renderFloorY": payload.get("renderFloorY")}
    return hashlib.sha256(json.dumps(contents, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def clean_source_motion(payload, *, reference_joints=None, equipment_constraints=None,
                        fps=None, cyclic=None, protected_joints=None,
                        control_seconds=0.10, reference_allowance=1.25,
                        floor_body_ratio=0.0006,
                        max_contact_drift=MAX_CONTACT_DRIFT_METERS, max_iterations=2):
    """Return an atomic source-faithful cleanup candidate or the original payload.

    ``protected_joints`` is an optional ``(frames, joints)`` boolean mask of
    samples that must not move. When omitted, stationary observed support
    contacts are used. A joint that is not in the payload is ignored.
    """
    started = monotonic()
    frames = payload.get("frames") or []
    names = list(payload.get("jointNames") or [])
    report = {"applied": False, "strategy": STRATEGY, "diagnosticOnly": True}
    if len(frames) < 5 or len(names) < 4 or "pelvis" not in names:
        return payload, {**report, "reason": "insufficient_sequence"}
    if any(frame.get("syntheticLoopBridge") for frame in frames):
        return payload, {**report, "reason": "synthetic_loop_bridge"}
    fps = float(fps if fps is not None else payload.get("fps", 30.0))
    if fps <= 0:
        return payload, {**report, "reason": "invalid_fps"}
    loop = payload.get("loop") or {}
    cyclic = bool(loop.get("enabled")) if cyclic is None else bool(cyclic)
    active_equipment = (equipment_constraints if equipment_constraints is not None
                        else payload.get("equipmentConstraints"))
    authority = _authority_digest(payload, active_equipment, protected_joints, fps, cyclic,
                                  reference_joints)
    previous = payload.get("sourceMotionCleanup") or {}
    if (previous.get("strategy") == STRATEGY
            and previous.get("outputPoseDigest") == pose_digest(payload)
            and previous.get("authorityDigest") == authority):
        return payload, {**previous, "reused": True}
    points = _payload_joints(payload, names)
    if not np.isfinite(points).all():
        return payload, {**report, "reason": "nonfinite_motion"}
    reference = np.asarray(reference_joints, float) if reference_joints is not None \
        else _reference_joints(payload, names)
    if reference is None or reference.shape != points.shape or not np.isfinite(reference).all():
        return payload, {**report, "reason": "source_reference_unavailable"}

    scale = float(body_scale(points, names))
    excess_before, jerk_before, _ = introduced_excess(
        points, reference, body_scale_m=scale, reference_allowance=reference_allowance,
        floor_ratio=floor_body_ratio, cyclic=cyclic)
    total_excess_before = float(excess_before.sum())
    editable = np.array([not _is_leg_joint(name) for name in names], dtype=bool)
    editable_excess_before = float(excess_before[:, editable].sum())
    leg_excess_before = float(excess_before[:, ~editable].sum())

    if protected_joints is None:
        protected, planted_by_side, contact_evidence = _support_contact_info(
            payload, names, len(frames))
    else:
        protected = np.asarray(protected_joints, dtype=bool)
        if protected.shape != (len(frames), len(names)):
            raise ValueError("protected_joints must be (frames, joints)")
        planted_by_side = _planted_by_side(protected, names, len(frames))
        contact_evidence = {
            "available": True, "resolved": True, "source": "caller",
            "protectedJointNames": sorted({names[i] for i in np.nonzero(protected.any(axis=0))[0]}),
        }
    legs_supported = bool(contact_evidence.get("available")) and bool(contact_evidence.get("resolved", True))
    leg_owned = np.array([_is_leg_joint(name) and legs_supported for name in names], dtype=bool)
    leg_owned_excess_before = float(excess_before[:, leg_owned].sum())
    ownable_excess_before = editable_excess_before + leg_owned_excess_before
    root_index = names.index("pelvis")
    pelvis_trans_excess = _pelvis_translation_excess(
        points, reference, root_index, body_scale_m=scale,
        reference_allowance=reference_allowance, floor_ratio=floor_body_ratio, cyclic=cyclic)
    pelvis_rot_excess, _, _ = _pelvis_rotation_excess(
        points, reference, names, reference_allowance=reference_allowance, cyclic=cyclic)
    pelvis_trans_floor = PELVIS_TRANSLATION_MATERIAL_RATIO * scale
    pelvis_rot_floor = PELVIS_ROTATION_MATERIAL_RATIO
    pelvis_trans_material = float(pelvis_trans_excess.max(initial=0.0)) > pelvis_trans_floor
    pelvis_rot_material = float(pelvis_rot_excess.max(initial=0.0)) > pelvis_rot_floor
    if (ownable_excess_before <= 1e-9 and not pelvis_trans_material
            and not pelvis_rot_material):
        return payload, {**report, "reason": "no_editable_glitch_excess",
                         "fps": fps, "cyclic": cyclic,
                         "bodyScaleMeters": scale,
                         "legsSupported": legs_supported,
                         "contactEvidence": contact_evidence,
                         "plantedFramesBySide": {side: int(planted_by_side[side].sum())
                                                 for side in planted_by_side},
                         "legExcessUntouchedBefore": leg_excess_before,
                         "totalIntroducedExcessBefore": total_excess_before,
                         "pelvisTranslationExcessBefore": float(pelvis_trans_excess.sum()),
                         "pelvisRotationExcessBefore": float(pelvis_rot_excess.sum()),
                         "pelvisCleanup": {"applied": False,
                                           "translation": {"applied": False, "reason": "source_faithful_below_material"},
                                           "rotation": {"applied": False, "reason": "source_faithful_below_material"}}}
    grip = _grip_distance(payload, names, points, active_equipment)
    equipment_relationship = _grip_relationship(active_equipment)

    radius = max(1, int(round(fps * float(control_seconds) / 2.0)))
    max_angle = 0.35  # 20 degrees per bone/frame; real swings need far less
    parents = _parents(names)
    order = _breadth_first_order(parents, len(names))
    root = order[0]
    weight_kernel = np.array([0.25, 0.5, 0.25])

    def unit(values):
        return values / np.maximum(np.linalg.norm(values, axis=-1, keepdims=True), 1e-12)

    dirs = {child: unit(points[:, child] - points[:, parents[child]])
            for child in order if child in parents}
    lengths = {child: np.linalg.norm(points[:, child] - points[:, parents[child]], axis=-1)
               for child in order if child in parents}

    def rebuild(root_positions, bone_directions):
        result = np.empty_like(points)
        result[:, root] = root_positions
        for child in order:
            parent = parents.get(child)
            if parent is None:
                continue
            result[:, child] = result[:, parent] + bone_directions[child] * lengths[child][:, None]
        return result

    original_joint_excess = excess_before.sum(axis=0)

    def no_worsen(candidate_excess):
        # A cleanup step may not make any single joint worse than it started,
        # even if the global sum improves (a torso fix must not add head wobble).
        totals = candidate_excess.sum(axis=0)
        return not bool(np.any(totals > original_joint_excess + 0.05 * original_joint_excess + 1e-9))

    def excess_total(candidate):
        values, _, _ = introduced_excess(
            candidate, reference, body_scale_m=scale, reference_allowance=reference_allowance,
            floor_ratio=floor_body_ratio, cyclic=cyclic)
        return float(values.sum()), values

    working_dirs = {child: values.copy() for child, values in dirs.items()}
    working_root = points[:, root].copy()
    working = rebuild(working_root, working_dirs)
    protected_drift = 0.0
    accepted_joints = []
    mode = "wrap" if cyclic else "nearest"
    input_speed = (np.linalg.norm(np.diff(points, axis=0), axis=-1).max(axis=0)
                   if len(points) > 1 else np.zeros(len(names)))
    reference_speed = (np.linalg.norm(np.diff(reference, axis=0), axis=-1).max(axis=0)
                       if len(reference) > 1 else np.zeros(len(names)))

    descendants = {i: [] for i in range(len(names))}
    for node in range(len(names)):
        cursor = node
        while cursor in parents:
            cursor = parents[cursor]
            descendants.setdefault(cursor, []).append(node)

    def subtree_speed_ok(candidate, child):
        # Rotating a bone rigidly translates its whole subtree. Guard every
        # measured descendant, not just the directly edited joint, so cleaning
        # a proximal wobble cannot create a faster distal step.
        for node in (child, *descendants.get(child, ())):
            speed = float(np.linalg.norm(np.diff(candidate[:, node], axis=0), axis=-1).max(initial=0.0))
            limit = MAX_SPEED_GROWTH * max(float(input_speed[node]), float(reference_speed[node]))
            if speed > limit + 1e-9:
                return False
            baseline = min(float(input_speed[node]), float(reference_speed[node]))
            if baseline > 0.005 and speed < 0.90 * baseline - 1e-9:
                # Removing a genuine fast step is motion freezing, not cleanup.
                return False
        return True

    def drift_ok(candidate):
        if not protected.any():
            return True, 0.0
        drift = float(np.linalg.norm(candidate - points, axis=-1)[protected].max(initial=0.0))
        return drift <= max_contact_drift + 1e-9, drift

    for _iteration in range(max(1, int(max_iterations))):
        current_total, current_excess = excess_total(working)
        improved = False

        for child in order:
            if child == root or child not in working_dirs:
                continue
            if _is_leg_joint(names[child]):
                # Contact-chain bones (hip/knee/ankle/foot) are solved by the
                # contact-aware IK pass below; a rigid direction blend here
                # would translate a planted sole.
                continue
            # Never rotate an ancestor of an observed support contact: a rigid
            # bone rotation would translate the planted joint too.
            if any(bool(protected[:, node].any()) for node in (child, *descendants.get(child, ()))):
                continue
            base = float(current_excess[:, child].sum())
            if base <= max(float(floor_body_ratio) * scale, 1e-9):
                continue
            mask = (current_excess[:, child] > 0).astype(float)
            mask = convolve1d(mask, weight_kernel, axis=0, mode=mode)
            mean_direction = unit(_local_mean(working_dirs[child], radius, cyclic))
            accepted = False
            for strength in (1.0, 0.6, 0.3):
                delta = (mask * strength)[:, None] * (mean_direction - working_dirs[child])
                target = unit(working_dirs[child] + delta)
                angle = np.arccos(np.clip(np.sum(target * working_dirs[child], axis=-1), -1.0, 1.0))
                if np.any(angle > max_angle):
                    blend = np.where(angle > max_angle, max_angle / np.maximum(angle, 1e-9), 1.0)
                    target = unit(working_dirs[child] * (1.0 - blend)[:, None] + target * blend[:, None])
                candidate_dirs = dict(working_dirs)
                candidate_dirs[child] = target
                candidate = rebuild(working_root, candidate_dirs)
                ok, drift = drift_ok(candidate)
                if not ok or not subtree_speed_ok(candidate, child):
                    continue
                total, candidate_excess = excess_total(candidate)
                if total < current_total - 1e-9 and no_worsen(candidate_excess):
                    working_dirs = candidate_dirs
                    working = candidate
                    protected_drift = max(protected_drift, drift)
                    current_total, current_excess = total, candidate_excess
                    accepted_joints.append(names[child])
                    improved = True
                    accepted = True
                    break
            if accepted:
                continue
        if not improved:
            break

    if legs_supported:
        leg_ik_candidate, leg_ik_report = _apply_planted_leg_ik(
            working, reference, names, planted_by_side, excess_before,
            control_radius=radius, floor=float(floor_body_ratio) * scale)
        if leg_ik_candidate is not None:
            working = leg_ik_candidate
    else:
        leg_ik_report = {"applied": False, "reason": "support_evidence_unavailable"}

    # Pelvis absolute rigid cleanup: the only pelvis edit a fixed rig can carry
    # exactly is a whole-body translation (root track) / rotation about the root.
    # Both move every joint including planted soles, so they are admitted only on
    # frames without an observed support contact. A rigged payload cannot carry a
    # root reorientation through the shared resync (socket offsets are kept), so
    # rotation is offered only for unrigged input and reported otherwise.
    if pelvis_trans_material or pelvis_rot_material:
        pelvis_candidate, pelvis_report = _apply_pelvis_cleanup(
            working, reference, names, protected, root_index=root_index,
            translation_excess=pelvis_trans_excess, rotation_excess=pelvis_rot_excess,
            control_radius=radius, translation_floor=pelvis_trans_floor,
            rotation_floor=pelvis_rot_floor, cyclic=cyclic,
            allow_rotation=not isinstance(payload.get("fixedRig"), dict),
            max_contact_drift=max_contact_drift, planted_by_side=planted_by_side)
        if pelvis_candidate is not None:
            working = pelvis_candidate
    else:
        pelvis_report = {"applied": False,
                         "translation": {"applied": False, "reason": "source_faithful_below_material"},
                         "rotation": {"applied": False, "reason": "source_faithful_below_material"}}

    rebuilt = working
    grip_report = {"required": False}
    rebuilt, grip_report = _apply_grip(rebuilt, names, grip)
    grip_report["handRelationship"] = equipment_relationship
    # ``supportedRelationship`` means "a coupling constraint is actually
    # enforced", which is true only for a resolved ``rigid_pair``. Non-rigid
    # relationships (independent implements, a single held implement, none) are
    # known facts with *no* inter-hand distance to enforce, which is different
    # from an undeclared relationship we must not guess. Keep the two distinct
    # so ``False`` is never mistaken for an unsupported input.
    grip_report["supportedRelationship"] = grip is not None
    grip_report["relationshipKnown"] = equipment_relationship in (
        "rigid_pair", "independent", "single", "none")
    grip_report["interHandConstraint"] = (
        "rigid_distance" if equipment_relationship == "rigid_pair"
        else "not_applicable" if equipment_relationship in ("independent", "single", "none")
        else "undeclared")
    grip_report["uncertainty"] = (None if grip_report["relationshipKnown"]
                                  else "hand_relationship_undeclared")
    if np.allclose(rebuilt, points, atol=1e-12) and not grip_report.get("applied"):
        return payload, {**report, "reason": "no_applicable_cleanup",
                         "fps": fps, "cyclic": cyclic, "bodyScaleMeters": scale,
                         "legsSupported": legs_supported,
                         "legOwnedIntroducedExcessBefore": leg_owned_excess_before,
                         "legContactIk": leg_ik_report,
                         "contactEvidence": contact_evidence,
                         "pelvisCleanup": pelvis_report,
                         "pelvisTranslationPolicy": (
                             "owned" if (pelvis_report.get("translation") or {}).get("applied")
                             else (pelvis_report.get("translation") or {}).get("reason", "not_evaluated")),
                         "pelvisTranslationExcessBefore": float(pelvis_trans_excess.sum()),
                         "pelvisRotationExcessBefore": float(pelvis_rot_excess.sum()),
                         "elapsedSeconds": monotonic() - started}
    contact_drift = protected_drift
    if protected.any():
        contact_drift = float(np.linalg.norm(rebuilt - points, axis=-1)[protected].max(initial=0.0))
    bone_error = 0.0
    hand_bone_error = 0.0
    hand_indices = {names.index(n) for n in ("left_hand", "right_hand") if n in names}
    parents = _parents(names)
    for child, parent in parents.items():
        error = float(np.max(np.abs(
            np.linalg.norm(rebuilt[:, child] - rebuilt[:, parent], axis=-1)
            - np.linalg.norm(points[:, child] - points[:, parent], axis=-1)), initial=0.0))
        # The grip projection moves the terminal hands symmetrically; its exact
        # bone cost is reported separately instead of silently inflating the
        # authoritative-bone gate.
        if grip_report.get("applied") and child in hand_indices:
            hand_bone_error = max(hand_bone_error, error)
        else:
            bone_error = max(bone_error, error)

    excess_after, jerk_after, _ = introduced_excess(
        rebuilt, reference, body_scale_m=scale, reference_allowance=reference_allowance,
        floor_ratio=floor_body_ratio, cyclic=cyclic)
    total_excess_after = float(excess_after.sum())
    editable_excess_after = float(excess_after[:, editable].sum())
    leg_excess_after = float(excess_after[:, ~editable].sum())
    leg_owned_excess_after = float(excess_after[:, leg_owned].sum())
    ownable_excess_after = editable_excess_after + leg_owned_excess_after
    # The upper body must reduce on its own; the contact-aware leg pass is an
    # optional, separately-validated improvement that is dropped (legs left
    # byte-identical) when it cannot help. Untouched or unsupported leg excess
    # never rescues or blocks an upper-body result.
    editable_reduced = (editable_excess_before <= 1e-9
                        or editable_excess_after <= 0.80 * editable_excess_before)
    leg_reduced = (not leg_ik_report.get("applied")
                   or leg_owned_excess_before <= 1e-9
                   or leg_owned_excess_after <= 0.80 * leg_owned_excess_before)
    reduced = editable_reduced and leg_reduced

    # A rigid pelvis translation moves every joint by the same per-frame delta,
    # so absolute per-joint range/speed change while the *relative* pose does
    # not. When the pelvis stage translated, judge motion preservation on
    # root-relative tracks (shape) and let the dedicated pelvis check own the
    # absolute root track; otherwise keep the original absolute comparison.
    pelvis_translation_applied = bool((pelvis_report.get("translation") or {}).get("applied"))
    if pelvis_translation_applied:
        metrics_before = _joint_metrics(points - points[:, [root_index]], names)
        metrics_after = _joint_metrics(rebuilt - rebuilt[:, [root_index]], names)
        metrics_reference = _joint_metrics(reference - reference[:, [root_index]], names)
    else:
        metrics_before = _joint_metrics(points, names)
        metrics_after = _joint_metrics(rebuilt, names)
        metrics_reference = _joint_metrics(reference, names)
    range_failures = []
    speed_failures = []
    for index, name in enumerate(names):
        input_span = metrics_before["rangeMeters"][name]
        if protected[:, index].any() or input_span <= 0.01:
            continue
        retained = metrics_after["rangeMeters"][name] / input_span
        if retained < MIN_RANGE_FRACTION:
            range_failures.append({"joint": name, "fraction": retained})
        peak_limit = MAX_SPEED_GROWTH * max(metrics_before["peakSpeedMetersPerFrame"][name],
                                            metrics_reference["peakSpeedMetersPerFrame"][name])
        if metrics_after["peakSpeedMetersPerFrame"][name] > peak_limit + 1e-9:
            speed_failures.append({"joint": name,
                                   "peak": metrics_after["peakSpeedMetersPerFrame"][name]})

    before_events = _event_identities(payload)
    candidate = deepcopy(payload)
    for frame_index, (frame, values) in enumerate(zip(candidate["frames"], rebuilt)):
        frame["joints"].update({n: p.tolist() for n, p in zip(names, values)})
    bone_side_refresh = "not_attempted"
    try:
        from exercise_motion_pkg.fitting.contacts.bone_transport import transport_corrected_bone_sides
        from exercise_motion_pkg.motion_metrics import refresh_motion_bounds
        trial = deepcopy(candidate)
        transport_corrected_bone_sides(payload["frames"], trial)
        trial["jointNames"] = list(names)
        refresh_motion_bounds(trial)
        candidate = trial
        bone_side_refresh = "updated"
    except Exception as exc:
        # The mesh samples ``boneSides``; a candidate whose authoritative bone
        # roll could not be re-attached to the moved bones must never be shipped
        # with stale axes. Fail closed and keep the untouched payload.
        return payload, {**report, "reason": "bone_side_refresh_failed",
                         "boneSideRefresh": f"failed:{type(exc).__name__}",
                         "failureReasons": ["bone_side_refresh_failed"],
                         "elapsedSeconds": monotonic() - started}
    after_events = _event_identities(candidate)
    raw_new_events = (sorted(after_events - before_events)
                      if before_events is not None and after_events is not None else [])
    # A detector identity only counts as a *new processing* defect when the
    # candidate still carries source-relative excess at that joint/sample. A
    # severe absolute step that the source itself shows, or that survives only
    # as estimator noise after the excess is gone, is not a regression.
    material_floor = 0.5 * float(floor_body_ratio) * scale
    new_events = []
    for joint, centis in raw_new_events:
        if joint not in names:
            continue
        frame_index = int(round(centis / 100.0 * fps))
        frame_index = min(max(frame_index, 0), len(excess_after) - 1)
        if float(excess_after[frame_index, names.index(joint)]) > material_floor:
            new_events.append((joint, centis))

    failure_reasons = []
    if bone_error > MAX_BONE_ERROR_METERS:
        failure_reasons.append("bone_length_error")
    if contact_drift > max_contact_drift + 1e-9:
        failure_reasons.append("contact_drift")
    if (grip_report.get("required") and grip_report.get("maxSpacingErrorMeters", 0.0)
            > float(grip["toleranceMeters"])):
        failure_reasons.append("equipment_grip")
    if not reduced:
        failure_reasons.append("glitch_excess_not_reduced")
    if range_failures:
        failure_reasons.append("range_not_preserved")
    if speed_failures:
        failure_reasons.append("speed_growth")
    if new_events:
        failure_reasons.append("new_severe_discontinuity")

    report.update({
        "fps": fps, "cyclic": cyclic, "frameCount": len(frames),
        "bodyScaleMeters": scale, "controlRadiusFrames": radius,
        # Pelvis absolute motion is cleaned only as a rigid whole-body transform
        # and only on frames without an observed planted contact (a rigid root
        # shift/rotation moves every sole). The precise per-case policy is
        # carried in ``pelvisCleanup``; this string is the one-line summary.
        "pelvisTranslationPolicy": (
            "owned" if (pelvis_report.get("translation") or {}).get("applied")
            else (pelvis_report.get("translation") or {}).get("reason", "not_evaluated")),
        "pelvisCleanup": pelvis_report,
        "pelvisTranslationExcessBefore": float(pelvis_trans_excess.sum()),
        "pelvisRotationExcessBefore": float(pelvis_rot_excess.sum()),
        "totalIntroducedExcessBefore": total_excess_before,
        "totalIntroducedExcessAfter": total_excess_after,
        "editableIntroducedExcessBefore": editable_excess_before,
        "editableIntroducedExcessAfter": editable_excess_after,
        "editableExcessReductionFraction": (0.0 if editable_excess_before <= 0 else
                                            1.0 - editable_excess_after / editable_excess_before),
        "legExcessUntouchedBefore": leg_excess_before,
        "legExcessUntouchedAfter": leg_excess_after,
        "excessReductionFraction": (0.0 if total_excess_before <= 0 else
                                    1.0 - total_excess_after / total_excess_before),
        "maximumBoneLengthErrorMeters": bone_error,
        "handBoneLengthErrorMeters": hand_bone_error,
        "maximumContactDriftMeters": contact_drift,
        "contactEvidence": contact_evidence,
        "legsSupported": legs_supported,
        "legOwnedIntroducedExcessBefore": leg_owned_excess_before,
        "legOwnedIntroducedExcessAfter": leg_owned_excess_after,
        "ownableIntroducedExcessBefore": ownable_excess_before,
        "ownableIntroducedExcessAfter": ownable_excess_after,
        "plantedFramesBySide": {side: int(planted_by_side[side].sum()) for side in planted_by_side},
        "legContactIk": leg_ik_report,
        "equipmentRelationship": equipment_relationship,
        "boneSideRefresh": bone_side_refresh,
        "equipment": grip_report,
        "rangeFailures": range_failures, "speedFailures": speed_failures,
        "newSevereEvents": [[joint, round(index / 100.0, 2)] for joint, index in new_events],
        "maximumCorrectionMeters": float(np.max(np.linalg.norm(rebuilt - points, axis=-1), initial=0.0)),
        "perJoint": {
            name: {
                "excessBefore": float(excess_before[:, index].sum()),
                "excessAfter": float(excess_after[:, index].sum()),
                "jerkRmsBefore": float(np.sqrt(np.mean(jerk_before[:, index] ** 2))),
                "jerkRmsAfter": float(np.sqrt(np.mean(jerk_after[:, index] ** 2))),
                "rangeBefore": metrics_before["rangeMeters"][name],
                "rangeAfter": metrics_after["rangeMeters"][name],
                "rangeReference": metrics_reference["rangeMeters"][name],
                "peakSpeedBefore": metrics_before["peakSpeedMetersPerFrame"][name],
                "peakSpeedAfter": metrics_after["peakSpeedMetersPerFrame"][name],
                "peakSpeedReference": metrics_reference["peakSpeedMetersPerFrame"][name],
            } for index, name in enumerate(names)
        },
        "topGlitchSamples": _top_samples(payload, names, excess_before),
    })
    if failure_reasons:
        return payload, {**report, "reason": failure_reasons[0], "failureReasons": failure_reasons,
                         "elapsedSeconds": monotonic() - started}
    return candidate, {**report, "applied": True, "reason": "validated_source_faithful_cleanup",
                       "outputPoseDigest": pose_digest(candidate),
                       "authorityDigest": authority,
                       "elapsedSeconds": monotonic() - started}


def _top_samples(payload, names, excess, limit=10):
    frames = payload.get("frames") or []
    order = np.dstack(np.unravel_index(np.argsort(-excess, axis=None), excess.shape))[0]
    rows = []
    for frame_index, joint_index in order[:limit]:
        if excess[frame_index, joint_index] <= 0:
            break
        rows.append({"joint": names[joint_index], "frameIndex": int(frame_index),
                     "timeSec": float(frames[frame_index].get("timeSec", 0.0)),
                     "excessMeters": float(excess[frame_index, joint_index])})
    return rows


# --------------------------------------------------------------------------- #
# Production integration (fail-closed)
#
# The cleanup above edits keyframe joint directions. A payload that ships a
# serialized ``fixedRig`` is sampled by the renderer through that rig, so an
# edited keyframe without a matching rig silently renders the old movement.
# Integration therefore delegates to the bake owner's existing
# ``_resync_fixed_rig_with_corrected_frames`` (no duplicate pipeline), re-derives
# only the bones the cleanup actually rotated, and refuses the whole proposal
# whenever the rescanned rig cannot be proven to reproduce the cleaned joints or
# the candidate leaves the source articulation envelope.  Any failure returns the
# untouched input, never a partially corrected payload.
# --------------------------------------------------------------------------- #

RIG_REPRODUCTION_TOLERANCE_METERS = 0.003
DENSE_RIG_REPRODUCTION_TOLERANCE_METERS = 0.02


def _changed_bone_names(original, candidate, names, *, angle_epsilon=1e-7,
                        length_epsilon=1e-6):
    """Names of bones whose direction/length the cleanup actually changed."""
    parents = _parents(names)
    before = _payload_joints(original, names)
    after = _payload_joints(candidate, names)
    changed = set()
    for child, parent in parents.items():
        b0 = before[:, child] - before[:, parent]
        b1 = after[:, child] - after[:, parent]
        l0 = np.linalg.norm(b0, axis=-1)
        l1 = np.linalg.norm(b1, axis=-1)
        if float(np.max(np.abs(l0 - l1), initial=0.0)) > length_epsilon:
            changed.add(names[child])
            continue
        u0 = b0 / np.maximum(l0[:, None], 1e-12)
        u1 = b1 / np.maximum(l1[:, None], 1e-12)
        cos = np.clip(np.sum(u0 * u1, axis=-1), -1.0, 1.0)
        if float(np.min(cos, initial=1.0)) < math.cos(angle_epsilon):
            changed.add(names[child])
    # A re-encoded shin changes its parent world rotation. The foot bone's world
    # direction is held byte-identical by the planted-sole solve, so its local
    # rotation must be re-derived too, otherwise FK rotates the held foot with
    # the shin. This is leg-chain semantics, not an exercise special case.
    for side in ("left", "right"):
        if any(f"{side}_{part}" in changed for part in ("knee", "ankle")):
            foot = f"{side}_foot"
            if foot in names:
                changed.add(foot)
    return changed


def _envelope_constrained_joints(payload, names):
    """Joints the source-articulation envelope would have to re-clamp."""
    from exercise_motion_pkg.models import MotionClip, MotionFrame
    from exercise_motion_pkg.fitting.contacts.articulation_envelope import constrain_to_source_articulation_envelope
    frames = payload.get("frames") or []
    fps = float(payload.get("fps") or 30.0)

    def clip_for(field):
        return MotionClip(fps=fps, joint_names=list(names), frames=[
            MotionFrame(
                time_sec=float(frame.get("timeSec", index)),
                joints={name: tuple(float(v) for v in frame[field][name][:3])
                        for name in names if name in (frame.get(field) or {})},
                bone_sides=({key: tuple(axis) for key, axis in frame["boneSides"].items()}
                            if isinstance(frame.get("boneSides"), dict) else None),
                bone_side_provenance=(dict(frame["boneSideProvenance"])
                                      if isinstance(frame.get("boneSideProvenance"), dict) else None),
            )
            for index, frame in enumerate(frames)])
    source = clip_for("sourceJoints")
    proposed = clip_for("joints")
    _, metrics = constrain_to_source_articulation_envelope(
        source, proposed, phase_tolerance_degrees=10.0)
    return set(metrics.get("constrainedJoints") or ())


def _preservation_audit(original, candidate):
    """Prove the integration changed only pose/rig, never source authority."""
    problems = []
    original_frames = original.get("frames") or []
    candidate_frames = candidate.get("frames") or []
    if len(original_frames) != len(candidate_frames):
        problems.append("frame_count_changed")
    else:
        for before, after in zip(original_frames, candidate_frames):
            if before.get("timeSec") != after.get("timeSec"):
                problems.append("source_timing_changed")
                break
            if before.get("sourceTimeSec") != after.get("sourceTimeSec"):
                problems.append("source_timing_changed")
                break
            if before.get("sourceJoints") != after.get("sourceJoints"):
                problems.append("source_identity_changed")
                break
    for key in ("jointNames", "equipmentConstraints", "equipment", "nativeFootGeometry",
                "renderFloorY", "sourceFootSupportEvidence",
                "loop", "fps", "sourcePoseReference", "sourcePoseCameraReference"):
        if original.get(key) != candidate.get(key):
            problems.append(f"{key}_changed")
    # These two are derived projections of the cleaned pose, recomputed by the
    # existing owners (``refresh_motion_bounds`` / ``transport_corrected_bone_
    # sides``). They must move with the joints, but they are not independent
    # source authority, so they are recorded rather than treated as violations.
    derived = {}
    if original.get("footRestPitchRadians") != candidate.get("footRestPitchRadians"):
        derived["footRestPitchRadians"] = "recomputed_from_cleaned_feet"
    if original.get("bounds") != candidate.get("bounds"):
        derived["bounds"] = "recomputed_from_cleaned_joints"
    original_rig = original.get("fixedRig")
    candidate_rig = candidate.get("fixedRig")
    if isinstance(original_rig, dict) and isinstance(candidate_rig, dict):
        for key in set(original_rig) | set(candidate_rig):
            if key == "coordinates":
                continue
            if key == "contactFootTracks":
                def strip(tracks):
                    return {side: ({k: v for k, v in track.items() if k not in ("directions", "toes")}
                                   if isinstance(track, dict) else track)
                            for side, track in (tracks or {}).items()}
                if strip(original_rig.get(key)) != strip(candidate_rig.get(key)):
                    problems.append("rig_contact_tracks_changed")
                continue
            if original_rig.get(key) != candidate_rig.get(key):
                problems.append(f"rig_{key}_changed")
    elif isinstance(original_rig, dict) != isinstance(candidate_rig, dict):
        problems.append("rig_presence_changed")
    return {"passed": not problems, "problems": problems, "derivedChanges": derived}


def _dense_rig_reproduction_error(candidate, *, subdivisions=4):
    """Sampled-rig vs linear keyframe path, the view the renderer interpolates."""
    rig = candidate.get("fixedRig")
    frames = candidate.get("frames") or []
    if not isinstance(rig, dict) or len(frames) < 2:
        return 0.0
    from exercise_motion_pkg.rig_sampling import sample_rig, _native_sampling_rig
    names = list(rig["jointNames"])
    count = len(frames)
    cursors = np.linspace(0.0, count - 1, (count - 1) * int(subdivisions) + 1)
    sampled = sample_rig(_native_sampling_rig(candidate), cursors)
    joints = _payload_joints(candidate, names)
    first = np.floor(cursors).astype(int)
    last = np.minimum(first + 1, count - 1)
    alpha = (cursors - first)[:, None, None]
    linear = joints[first] * (1.0 - alpha) + joints[last] * alpha
    return float(np.max(np.abs(sampled - linear), initial=0.0))


def _compact_leg_ik(report):
    """Small per-side leg audit for the persisted provenance record."""
    if not isinstance(report, dict):
        return None
    details = report.get("details") or {}
    return {
        "applied": bool(report.get("applied")),
        "reason": report.get("reason"),
        "sides": list(report.get("sides") or []),
        "reasons": {side: detail.get("reason")
                    for side, detail in details.items() if isinstance(detail, dict)},
        "hipRootExcessUntouched": {side: detail.get("hipRootExcessUntouched")
                                   for side, detail in details.items()
                                   if isinstance(detail, dict)},
    }


def _compact_pelvis(report):
    """Small pelvis audit for the persisted provenance record."""
    if not isinstance(report, dict):
        return None
    def _side(key):
        sub = report.get(key) or {}
        return {"applied": bool(sub.get("applied")), "reason": sub.get("reason"),
                "frames": int(len(sub.get("frames") or [])),
                "excessBefore": sub.get("excessBefore"), "excessAfter": sub.get("excessAfter")}
    return {"applied": bool(report.get("applied")),
            "translation": _side("translation"), "rotation": _side("rotation")}


def integrate_source_motion_cleanup(
    payload, *, reference_joints=None, equipment_constraints=None, fps=None,
    cyclic=None, protected_joints=None, enforce_articulation_envelope=True,
    rig_tolerance_meters=RIG_REPRODUCTION_TOLERANCE_METERS,
    dense_tolerance_meters=DENSE_RIG_REPRODUCTION_TOLERANCE_METERS,
):
    """Apply source-faithful cleanup only where the shipped rig can prove it.

    Returns ``(payload_or_cleaned_payload, report)``. The original object is
    returned unchanged (fail-closed) whenever the cleanup did not apply, the
    serialized rig cannot be resynchronized to the cleaned keyframes, the
    candidate leaves the source articulation envelope, or the preservation audit
    detects a change to source identity/contact/material authority.
    """
    report = {"stage": "source_motion_cleanup_integration", "applied": False,
              "strategy": STRATEGY}
    cleaned, cleanup_report = clean_source_motion(
        payload, reference_joints=reference_joints,
        equipment_constraints=equipment_constraints, fps=fps, cyclic=cyclic,
        protected_joints=protected_joints)
    report["cleanup"] = cleanup_report
    if not cleanup_report.get("applied") or cleaned is payload:
        report["reason"] = str(cleanup_report.get("reason") or "cleanup_not_applied")
        return payload, report

    names = list(payload.get("jointNames") or [])
    if enforce_articulation_envelope and names:
        try:
            before = _envelope_constrained_joints(payload, names)
            after = _envelope_constrained_joints(cleaned, names)
        except Exception as exc:  # envelope evaluator unavailable -> refuse
            report["reason"] = "articulation_envelope_unavailable"
            report["error"] = f"{type(exc).__name__}: {exc}"
            return payload, report
        introduced = sorted(after - before)
        report["articulationEnvelope"] = {
            "constrainedBefore": sorted(before),
            "constrainedAfter": sorted(after),
            "introduced": introduced,
        }
        if introduced:
            report["reason"] = "articulation_envelope_violation"
            return payload, report

    rig = cleaned.get("fixedRig")
    if isinstance(rig, dict):
        try:
            from exercise_motion_pkg.fitting.contacts.rig_reencoding import (
                _fixed_rig_reproduction_error, _resync_fixed_rig_with_corrected_frames,
            )
            baseline = _fixed_rig_reproduction_error(payload, payload.get("frames") or [])
            if not math.isfinite(baseline) or baseline > rig_tolerance_meters:
                report["reason"] = "fixed_rig_unverifiable"
                report["fixedRig"] = {"baselineReproductionErrorMeters": baseline}
                return payload, report
            changed = sorted(_changed_bone_names(payload, cleaned, names))
            consistent = _resync_fixed_rig_with_corrected_frames(
                cleaned, cleaned["frames"], None, baseline_error=baseline,
                reencode_bones=set(changed), force_reencode=bool(changed),
                tolerance_meters=rig_tolerance_meters,
            )
            residual = _fixed_rig_reproduction_error(cleaned, cleaned["frames"])
            dense = _dense_rig_reproduction_error(cleaned)
        except Exception as exc:
            report["reason"] = "fixed_rig_resync_failed"
            report["error"] = f"{type(exc).__name__}: {exc}"
            return payload, report
        report["fixedRig"] = {
            "baselineReproductionErrorMeters": baseline,
            "reencodedBones": changed,
            "consistent": bool(consistent),
            "residualReproductionErrorMeters": residual,
            "densePlaybackErrorMeters": dense,
            "toleranceMeters": rig_tolerance_meters,
            "denseToleranceMeters": dense_tolerance_meters,
        }
        if (not consistent or not math.isfinite(residual)
                or residual > rig_tolerance_meters
                or not math.isfinite(dense) or dense > dense_tolerance_meters):
            report["reason"] = "fixed_rig_resync_failed"
            return payload, report

    audit = _preservation_audit(payload, cleaned)
    report["preservation"] = audit
    if not audit["passed"]:
        report["reason"] = "preservation_audit_failed"
        return payload, report

    report.update({"applied": True,
                   "reason": "source_faithful_cleanup_integrated",
                   "outputPoseDigest": pose_digest(cleaned)})
    cleanup = report.get("cleanup") or {}
    # Persist a compact provenance record, not the full per-joint diagnostic
    # (which stays in the returned report) so published payload size is stable.
    cleaned["sourceMotionCleanup"] = {
        "stage": report["stage"],
        "applied": True,
        "reason": report["reason"],
        "cleanupReason": cleanup.get("reason"),
        "outputPoseDigest": report["outputPoseDigest"],
        "editableExcessReductionFraction": cleanup.get("editableExcessReductionFraction"),
        "maximumCorrectionMeters": cleanup.get("maximumCorrectionMeters"),
        "maximumBoneLengthErrorMeters": cleanup.get("maximumBoneLengthErrorMeters"),
        "maximumContactDriftMeters": cleanup.get("maximumContactDriftMeters"),
        "boneSideRefresh": cleanup.get("boneSideRefresh"),
        "legContactIk": _compact_leg_ik(cleanup.get("legContactIk")),
        "pelvis": _compact_pelvis(cleanup.get("pelvisCleanup")),
        "equipment": {key: (cleanup.get("equipment") or {}).get(key)
                      for key in ("handRelationship", "interHandConstraint",
                                  "relationshipKnown", "uncertainty", "applied")},
        "newSevereEvents": cleanup.get("newSevereEvents"),
        "fixedRig": report.get("fixedRig"),
        "articulationEnvelope": report.get("articulationEnvelope"),
        "preservation": report.get("preservation"),
    }
    return cleaned, report
