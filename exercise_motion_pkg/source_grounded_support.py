"""Source-observed grounded support: general producer for retargeting a solved
rig so a foot whose source observation shows a grounded sole/stance is actually
planted on the scene floor, using the *actual playback physical sole* geometry.

This module owns three concerns that were previously missing at the producer
boundary:

1. ``observed_ground_support_masks`` derives an image-only, source-bound
   grounded-support mask per side from the landmark cache.  It reuses the
   existing contact-observation primitives (never fabricates a sole from a
   hidden/low-confidence heel and never promotes a heel-up pivot to a flat
   sole); frames with no observed support stay uncorrected.
2. ``playback_sole_gaps`` measures the real lowest sole vertex of the baked
   playback (``sample_rig`` + native shoe geometry), which is the surface the
   renderer and dense support gate actually see.
3. ``grounded_correction_field`` builds a temporally coupled downward ankle
   correction: the per-frame required drop is smoothed cyclically so the seam
   and the pivot transition stay continuous, and clamped so no sample is pushed
   below the floor.  ``realize_leg_grounding`` applies it through a
   bone-length-preserving two-bone leg IK (reusing ``_flat_leg_pose``), so the
   shoe is translated rigidly onto the floor and the knee absorbs the change.

Nothing here is an acceptance gate or an exercise/camera branch.
"""
from __future__ import annotations

import numpy as np

__all__ = [
    "observed_ground_support_masks",
    "observed_patch_ground_masks",
    "promote_observed_ground_support",
    "playback_sole_gaps",
    "bridge_short_support_gaps",
    "grounded_correction_field",
    "realize_leg_grounding",
    "realize_bilateral_root_articulation",
    "grounded_leg_reach_deficit",
    "apply_source_grounded_support",
    "material_anchored_source_target",
]


def _as_bool(values):
    return np.asarray(values, dtype=bool)


def observed_ground_support_masks(observations, *, sides=("left", "right")):
    """Image-only grounded-support masks from a landmark-cache observation.

    Returns ``{side: {"full_sole": mask, "toe_grounded": mask, "reject": mask}}``.
    ``toe_grounded`` marks frames whose toe landmark sits on the measured image
    ground line (support of the forefoot).  ``full_sole`` additionally requires a
    visible, level heel.  ``reject`` marks reliable, visibly heel-up frames and
    must never be promoted to a sole.  A hidden/low-confidence heel yields
    neither ``full_sole`` nor ``reject``; callers must leave those frames alone.
    """
    from .foot_contact_observation import (
        _observed_ground_full_sole,
        _observed_ground_geometry,
    )

    frames = (observations or {}).get("frames") or []
    if not frames:
        raise ValueError("observations carry no frames")
    count = len(frames)
    axes = np.array(
        [observations.get("imageWidth"), observations.get("imageHeight")], dtype=float
    )
    result = {}
    for side in sides:
        heel_rows = [frame["joints"][f"{side}_heel"] for frame in frames]
        toe_rows = [frame["joints"][f"{side}_toe"] for frame in frames]
        heel_image = np.array([row["image"] for row in heel_rows], dtype=float)
        toe_image = np.array([row["image"] for row in toe_rows], dtype=float)
        toe_valid = _as_bool([row.get("confidence", 0.0) >= 0.65 for row in toe_rows])
        # Anchor the image ground line on the observed toe itself; an unobserved
        # side then has no anchor run and ``_observed_ground_geometry`` refuses.
        possible_contact = toe_valid.copy()
        full, reject = _observed_ground_full_sole(
            frames=frames, side=side, count=count, toe_valid=toe_valid,
            toe_points=toe_image, heel_points=heel_image,
            possible_contact=possible_contact, image_axes=axes,
        )
        geometry = _observed_ground_geometry(
            frames=frames, side=side, count=count, toe_valid=toe_valid,
            toe_points=toe_image, heel_points=heel_image,
            possible_contact=possible_contact, image_axes=axes,
        )
        toe_grounded = (np.zeros(count, dtype=bool) if geometry is None
                        else _as_bool(geometry["toe_grounded"]))
        result[side] = {
            "full_sole": _as_bool(full),
            "toe_grounded": toe_grounded,
            "reject": _as_bool(reject),
        }
    return result


def playback_sole_gaps(payload, cursors=None):
    """Signed lowest-vertex sole clearance per side on the actual playback rig."""
    from .shoe_geometry import _sample_material_foot_geometry, foot_scale_from_pose, shoe_vertices
    from .rig_sampling import _native_sampling_rig, sample_rig

    names = list(payload["jointNames"])
    count = len(payload["frames"])
    cursors = (np.arange(count, dtype=float) if cursors is None
               else np.asarray(cursors, dtype=float))
    wrap = bool((payload.get("loop") or {}).get("enabled"))
    points, axes = sample_rig(
        _native_sampling_rig(payload), cursors, wrap=wrap, return_side_axes=True)
    geometry = _sample_material_foot_geometry(
        payload, cursors, points, side_axes_override=axes)
    foot_scale = foot_scale_from_pose(
        np.asarray([payload["frames"][0]["joints"][name] for name in names]), names)
    floor = float(payload["renderFloorY"])
    rest_pitch = payload.get("footRestPitchRadians") or {}
    gaps = {}
    for side, values in geometry.items():
        vertices = shoe_vertices(
            points[:, names.index(f"{side}_ankle")],
            points[:, names.index(f"{side}_foot")],
            values["lateral"], rest_pitch.get(side), foot_scale,
            orientation=values.get("orientation"),
            native_geometry=values.get("nativeGeometry"))
        gaps[side] = vertices[:, :, 1].min(axis=1) - floor
    return gaps, cursors


def bridge_short_support_gaps(support, clearance, *, max_frames=4,
                              max_clearance_m=0.06, max_boundary_jump_m=0.025,
                              cyclic=True):
    """Mark brief unobserved islands between supported frames as continuous.

    A short run of unobserved frames bounded on both sides by observed support is
    usually a contact classifier dropout over a stance that visibly continues,
    not a real lift.  Grounding those frames independently leaves the foot at its
    uncorrected height for one or two frames while its neighbours are planted,
    which appears as a foot pop and a matching knee/ankle snap.

    The bridge is intentionally conservative and generic:

    * the run must be bounded by observed support on both sides (cyclically when
      ``cyclic``), so a lift at the clip boundary is never invented;
    * the run may not exceed ``max_frames`` frames;
    * the measured sole clearance within and at both boundaries may not exceed
      ``max_clearance_m`` (a genuinely airborne foot is not bridged);
    * the two boundary clearances may differ by at most
      ``max_boundary_jump_m`` (a rising/falling trajectory is left unknown).

    Returns ``(bridged_support, bridged_mask)``.  The mask is True only for
    frames the caller inferred support for; callers should carry that provenance
    instead of treating them as directly observed.
    """
    support = _as_bool(support)
    clearance = np.asarray(clearance, dtype=float)
    if support.shape != clearance.shape:
        raise ValueError("support and clearance must share shape")
    count = support.size
    bridged = np.zeros(count, dtype=bool)
    if count == 0 or support.all() or not support.any():
        return support.copy(), bridged

    if cyclic:
        first = int(np.flatnonzero(support)[0])
        order = np.roll(np.arange(count), -first)
    else:
        order = np.arange(count)
    ordered_support = support[order]
    ordered_clearance = clearance[order]
    inferred = ordered_support.copy()

    index = 0
    while index < count:
        if ordered_support[index]:
            index += 1
            continue
        end = index
        while end < count and not ordered_support[end]:
            end += 1
        left_ok = index - 1 >= 0
        if end < count:
            right_ok, right_index = True, end
        elif cyclic:
            # The run reaches the rotated end; position 0 is support by
            # construction, so the island is bounded cyclically.
            right_ok, right_index = bool(ordered_support[0]), 0
        else:
            right_ok, right_index = False, end
        bounded = left_ok and right_ok
        short = (end - index) <= int(max_frames)
        if bounded and short:
            left = float(ordered_clearance[index - 1])
            right = float(ordered_clearance[right_index])
            inside = np.abs(ordered_clearance[index:end])
            if (max(abs(left), abs(right)) <= float(max_clearance_m)
                    and abs(left - right) <= float(max_boundary_jump_m)
                    and (inside.size == 0 or float(inside.max()) <= float(max_clearance_m))):
                inferred[index:end] = True
                bridged[order[index:end]] = True
        index = end

    restored = np.empty(count, dtype=bool)
    restored[order] = inferred
    return restored, bridged


def grounded_correction_field(gap, support, *, sigma=2.5, floor_tolerance=0.0015,
                              max_lift=0.02, cyclic=True, bridge_max_frames=0,
                              bridge_max_clearance_m=0.06,
                              bridge_max_boundary_jump_m=0.025):
    """Temporally coupled downward ankle correction realising observed support.

    ``gap`` is the measured lowest-sole clearance, ``support`` the observed
    grounded-support mask.  The correction is the smoothed drop where support is
    observed; smoothing is cyclic so the loop seam shares one continuous field.
    It is then clamped above ``-(gap + floor_tolerance)`` so no sample penetrates
    by more than ``floor_tolerance`` and below ``max_lift`` so an already-penetrating
    frame is only lifted bounded.  Frames without observed support receive no
    drop (``raw == 0`` there), preserving unknown evidence.

    ``bridge_max_frames > 0`` first bridges brief unobserved islands bounded by
    observed support (see ``bridge_short_support_gaps``) so a one- or two-frame
    classifier dropout cannot leave a planted foot floating while its neighbours
    are grounded.  The default of 0 keeps the original per-frame semantics.
    """
    from scipy.ndimage import gaussian_filter1d

    gap = np.asarray(gap, dtype=float)
    support = _as_bool(support)
    if gap.shape != support.shape:
        raise ValueError("gap and support must share shape")
    if int(bridge_max_frames) > 0:
        support, _ = bridge_short_support_gaps(
            support, gap, max_frames=int(bridge_max_frames),
            max_clearance_m=float(bridge_max_clearance_m),
            max_boundary_jump_m=float(bridge_max_boundary_jump_m),
            cyclic=bool(cyclic))
    raw = np.where(support, gap, 0.0)
    smooth = gaussian_filter1d(raw, float(sigma), mode="wrap" if cyclic else "nearest")
    delta = np.minimum(smooth, gap + float(floor_tolerance))
    delta = np.maximum(delta, -float(max_lift))
    # A frame without observed support must not be grounded (or lifted): smoothing
    # may only shape the ramp *inside* observed support, never fabricate a
    # correction across an unknown phase.
    return np.where(support, delta, 0.0)


def realize_leg_grounding(points, names, side, delta):
    """Lower one foot rigidly by ``delta`` (positive down) with a two-bone IK.

    The shoe is translated straight down (its world orientation and every bone
    length are preserved); the knee is re-solved against the fixed hip with the
    original ankle->toe heading.  Returns ``(points, reachable_mask)``.
    """
    from .leg_geometry import _flat_leg_pose, _source_knee_poles

    names = list(names)
    hip, knee, ankle, toe = (
        np.asarray(points[:, names.index(f"{side}_{part}")], dtype=float)
        for part in ("hip", "knee", "ankle", "foot"))
    delta = np.asarray(delta, dtype=float)
    thigh = float(np.median(np.linalg.norm(knee - hip, axis=1)))
    shin = float(np.median(np.linalg.norm(ankle - knee, axis=1)))
    foot = float(np.median(np.linalg.norm(toe - ankle, axis=1)))
    heading = (toe - ankle) / np.maximum(
        np.linalg.norm(toe - ankle, axis=1, keepdims=True), 1e-12)
    toe_target = toe - delta[:, None] * np.array([0.0, 1.0, 0.0])[None, :]
    flat_knees, flat_ankles, _, distance = _flat_leg_pose(
        hip, toe_target, heading, thigh, shin, foot,
        knee_poles=_source_knee_poles(hip, knee, ankle), source_axes=ankle - hip)
    reachable = distance <= thigh + shin + 1e-6
    out = np.array(points, dtype=float, copy=True)
    indexes = np.flatnonzero(reachable)
    out[indexes, names.index(f"{side}_knee")] = flat_knees[indexes]
    out[indexes, names.index(f"{side}_ankle")] = flat_ankles[indexes]
    out[indexes, names.index(f"{side}_foot")] = toe_target[indexes]
    return out, reachable


def _knee_flexion_degrees(points, names, side):
    """Interior hip-knee-ankle angle in degrees for one side of a pose array."""
    values = np.asarray(points, dtype=float)
    hip = values[..., names.index(f"{side}_hip"), :]
    knee = values[..., names.index(f"{side}_knee"), :]
    ankle = values[..., names.index(f"{side}_ankle"), :]
    upper = hip - knee
    lower = ankle - knee
    cosine = np.sum(upper * lower, axis=-1) / np.maximum(
        np.linalg.norm(upper, axis=-1) * np.linalg.norm(lower, axis=-1), 1e-12)
    return np.degrees(np.arccos(np.clip(cosine, -1.0, 1.0)))


def realize_bilateral_root_articulation(
    points, names, sides, support, articulation_reference, *,
    max_root_offset=0.05, samples=161, cyclic=True, smooth_sigma=0.0,
    weights=None,
):
    """Smallest rigid root vertical correction for bilateral knee articulation.

    The v5 grounding path drops the whole root, then re-solves each knee against
    a fixed hip, which can move a planted knee many degrees away from the
    source-estimated flexion.  This routine searches one *shared* root vertical
    offset per frame (never per-hip translation) that minimises the summed
    squared knee-flexion error of both supported sides, then re-solves each leg
    with its existing toe target.  Because the root translation is rigid and the
    legs are re-solved through the same bone-length-preserving two-bone IK:

    * every bone length (including pelvis-to-hip) is preserved, for the
      supported and the unsupported chains alike (an unsupported leg translates
      with the root rather than leaving its hip pinned to the old pelvis);
    * the toe/foot world position and heading, and therefore the sole floor and
      foot orientation, are preserved;
    * no horizontal (X/Z) root motion is introduced, so supported horizontal
      freedom is untouched;
    * both legs share one offset, so the correction is the minimum rigid root
      change, not an independent hip shift.

    ``articulation_reference`` is the monocular source-pose estimate.  It is
    used only as an evidence-weighted objective (``weights`` per frame), never
    as hard truth: the returned receipt reports the residual error so a caller
    can decide whether the partial correction is trustworthy.  A single root
    offset cannot in general satisfy both legs exactly; that impossibility is
    reported rather than hidden.

    Returns ``(out_points, reachable, receipt)`` where ``reachable`` maps each
    side to a per-frame boolean mask of frames the leg IK could solve.
    """
    names = list(names)
    sides = tuple(sides)
    out = np.array(points, dtype=float, copy=True)
    count = len(out)
    reference = np.asarray(articulation_reference, dtype=float)
    if reference.shape != out.shape:
        raise ValueError("articulation reference shape mismatch")
    if weights is None:
        weights = np.ones(count, dtype=float)
    weights = np.asarray(weights, dtype=float)
    if weights.shape != (count,):
        raise ValueError("articulation weights must be per frame")

    support_masks = {}
    for side in sides:
        mask = support.get(side) if isinstance(support, dict) else support
        mask = np.asarray(mask, dtype=bool)
        if mask.shape != (count,):
            raise ValueError("support mask shape mismatch")
        support_masks[side] = mask

    from .leg_geometry import _flat_leg_pose, _source_knee_poles

    leg = {}
    for side in sides:
        joint = {part: names.index(f"{side}_{part}")
                 for part in ("hip", "knee", "ankle", "foot")}
        leg[side] = {
            "index": joint,
            "thigh": float(np.median(np.linalg.norm(
                out[:, joint["knee"]] - out[:, joint["hip"]], axis=1))),
            "shin": float(np.median(np.linalg.norm(
                out[:, joint["ankle"]] - out[:, joint["knee"]], axis=1))),
            "foot": float(np.median(np.linalg.norm(
                out[:, joint["foot"]] - out[:, joint["ankle"]], axis=1))),
        }

    reference_flexion = {side: _knee_flexion_degrees(reference, names, side)
                         for side in sides}

    def resolve_frame(frame, offset_y, base, supported):
        """Rigidly offset the root, then re-solve only the supported legs.

        The whole skeleton, including an unsupported leg, translates with the
        shared root. That is the only way a rigid root move can preserve the
        pelvis-to-hip edge and every other bone in the unsupported chain; moving
        the pelvis while pinning the unsupported hip back to its old position
        would change the pelvis-hip length. Supported legs keep their contact
        ankle/foot fixed and absorb the root move through the two-bone knee IK.
        """
        candidate = np.array(base, dtype=float, copy=True)
        candidate[:, 1] += offset_y
        reachable = {}
        for side in sides:
            joints = leg[side]["index"]
            reachable[side] = True
            if side not in supported:
                # The unsupported chain translated rigidly with the root above;
                # keep it there so every skeletal edge stays rigid.
                continue
            foot_target = base[joints["foot"]]
            ankle_target = base[joints["ankle"]]
            heading = foot_target - ankle_target
            heading = heading / max(float(np.linalg.norm(heading)), 1e-12)
            flat_knees, flat_ankles, _, distance = _flat_leg_pose(
                candidate[joints["hip"]][None, :], foot_target[None, :],
                heading[None, :], leg[side]["thigh"], leg[side]["shin"],
                leg[side]["foot"],
                knee_poles=_source_knee_poles(
                    base[joints["hip"]][None, :], base[joints["knee"]][None, :],
                    base[joints["ankle"]][None, :]),
                source_axes=ankle_target[None, :] - candidate[joints["hip"]][None, :])
            reachable[side] = bool(
                distance[0] <= leg[side]["thigh"] + leg[side]["shin"] + 1e-6)
            if reachable[side]:
                candidate[joints["knee"]] = flat_knees[0]
                candidate[joints["ankle"]] = flat_ankles[0]
                candidate[joints["foot"]] = foot_target
        return candidate, reachable

    offsets = np.zeros(count, dtype=float)
    reachable = {side: np.zeros(count, dtype=bool) for side in sides}
    active = np.zeros(count, dtype=bool)
    for side in sides:
        active |= support_masks[side]
    grid = np.linspace(-float(max_root_offset), float(max_root_offset), int(samples))
    before_error = {side: np.zeros(count, dtype=float) for side in sides}
    after_error = {side: np.zeros(count, dtype=float) for side in sides}
    for frame in range(count):
        base = out[frame]
        for side in sides:
            before_error[side][frame] = abs(
                float(_knee_flexion_degrees(base, names, side))
                - float(reference_flexion[side][frame]))
        if not active[frame]:
            continue
        best = None
        for offset_y in grid:
            supported = {side for side in sides if support_masks[side][frame]}
            candidate, solved = resolve_frame(frame, offset_y, base, supported)
            if not all(solved[side] for side in supported):
                continue
            error = 0.0
            for side in sides:
                if not support_masks[side][frame]:
                    continue
                delta = (float(_knee_flexion_degrees(candidate, names, side))
                         - float(reference_flexion[side][frame]))
                error += float(weights[frame]) * delta * delta
            if best is None or error < best[0]:
                best = (error, float(offset_y), candidate, solved)
        if best is None:
            continue
        offsets[frame] = best[1]
        out[frame] = best[2]
        for side in sides:
            reachable[side][frame] = best[3][side]

    if smooth_sigma and float(smooth_sigma) > 0.0 and np.any(active):
        from scipy.ndimage import gaussian_filter1d
        smoothed = gaussian_filter1d(
            np.where(active, offsets, 0.0), float(smooth_sigma),
            mode="wrap" if cyclic else "nearest")
        smoothed = np.where(active, smoothed, 0.0)
        for frame in np.flatnonzero(active):
            supported = {side for side in sides if support_masks[side][frame]}
            candidate, solved = resolve_frame(
                frame, float(smoothed[frame]), np.asarray(points, dtype=float)[frame],
                supported)
            if all(solved[side] for side in supported):
                offsets[frame] = float(smoothed[frame])
                out[frame] = candidate
                for side in sides:
                    reachable[side][frame] = solved[side]

    for side in sides:
        for frame in range(count):
            after_error[side][frame] = abs(
                float(_knee_flexion_degrees(out[frame], names, side))
                - float(reference_flexion[side][frame]))

    receipt = {
        "rootOffsetRangeMeters": [float(offsets.min()), float(offsets.max())],
        "maxRootOffsetMeters": float(np.abs(offsets).max()),
        "rootOffsetSeamDeltaMeters": (float(offsets[0] - offsets[-1])
                                      if count else 0.0),
        "sides": {
            side: {
                "supportedFrames": int(support_masks[side].sum()),
                "reachableFrames": int(reachable[side].sum()),
                "beforeMaxErrorDegrees": float(before_error[side].max()),
                "afterMaxErrorDegrees": float(after_error[side].max()),
                "afterMedianErrorDegrees": float(np.median(after_error[side])),
            } for side in sides
        },
    }
    return out, reachable, receipt


def grounded_leg_reach_deficit(points, names, side, sole_gap, support, *,
                               knee_bend_margin_m=0.010):
    """Per-frame root drop needed to plant a supported foot with a bent knee.

    Uses exactly ``realize_leg_grounding``'s foot-aware reach model: the toe
    target is the current toe lowered by the measured clearance, the ankle
    target is that toe pulled back along the rigid ankle->toe heading by the foot
    bone length, and the deficit is the distance from the hip to that ankle
    target beyond the leg's reach.

    A small ``knee_bend_margin_m`` is subtracted from thigh+shin.  Without it the
    root is dropped only far enough for the leg to *just* reach the planted toe,
    leaving the two-bone IK at (or numerically past) full extension, where the
    knee position is a square-root singularity and consecutive frames snap across
    the straight-leg branch (the measured woodchopper f21-23 / f36 knee twitch).
    A centimetre-scale bend margin keeps the planted leg articulated and is small
    relative to the leg length.  Frames without observed support contribute no
    deficit, so a genuine lift is never forced down.
    """
    names = list(names)
    points = np.asarray(points, dtype=float)
    gap = np.asarray(sole_gap, dtype=float)
    support = _as_bool(support)
    hip, knee, ankle, toe = (
        points[:, names.index(f"{side}_{part}")]
        for part in ("hip", "knee", "ankle", "foot"))
    thigh = float(np.median(np.linalg.norm(knee - hip, axis=1)))
    shin = float(np.median(np.linalg.norm(ankle - knee, axis=1)))
    foot_vector = toe - ankle
    foot_length = np.linalg.norm(foot_vector, axis=1)
    heading = foot_vector / np.maximum(foot_length[:, None], 1e-12)
    toe_target = toe - gap[:, None] * np.array([0.0, 1.0, 0.0])[None, :]
    ankle_target = toe_target - foot_length[:, None] * heading
    distance = np.linalg.norm(ankle_target - hip, axis=1)
    deficit = np.maximum(distance - (thigh + shin - float(knee_bend_margin_m)), 0.0)
    return np.where(support, deficit, 0.0)


def _track_directions(payload):
    tracks = (payload.get("fixedRig") or {}).get("contactFootTracks") or {}
    return {side: np.array(track.get("directions"), dtype=float)
            for side, track in tracks.items()
            if isinstance(track, dict) and track.get("directions") is not None}


def _bone_directions(payload, sides, names):
    frames = payload["frames"]
    result = {}
    for side in sides:
        vectors = np.array([
            np.asarray(frame["joints"][f"{side}_foot"], dtype=float)
            - np.asarray(frame["joints"][f"{side}_ankle"], dtype=float)
            for frame in frames])
        result[side] = vectors / np.maximum(
            np.linalg.norm(vectors, axis=1, keepdims=True), 1e-12)
    return result


def _restore_unchanged_track_directions(payload, original_tracks, original_bones, *,
                                        angle_tolerance=1e-3):
    """Keep native contact-track directions when the foot orientation did not change."""
    tracks = (payload.get("fixedRig") or {}).get("contactFootTracks") or {}
    current_bones = _bone_directions(payload, original_bones.keys(), payload["jointNames"])
    for side, original in original_tracks.items():
        track = tracks.get(side)
        if not isinstance(track, dict) or track.get("directions") is None:
            continue
        dot = np.sum(current_bones[side] * original_bones[side], axis=1)
        changed = np.degrees(np.arccos(np.clip(dot, -1.0, 1.0))).max(initial=0.0)
        if changed <= np.degrees(angle_tolerance):
            track["directions"] = original.tolist()


def apply_source_grounded_support(payload, observations, *, sigma=2.5,
                                  floor_tolerance=0.0015, max_lift=0.02,
                                  sides=("left", "right"),
                                  bridge_max_frames=4,
                                  bridge_max_clearance_m=0.06,
                                  bridge_max_boundary_jump_m=0.025,
                                  articulation_reference=None,
                                  articulation_max_root_offset=0.05,
                                  articulation_smooth_sigma=0.0,
                                  articulation_weights=None):
    """Ground observed stances on the actual playback sole and rebake the rig.

    Mutates a deep copy of ``payload`` (the caller owns the returned dict),
    writes corrected keyframe joints, resynchronises ``fixedRig`` (rotation
    re-encode + contact-track directions), and returns ``(payload, receipt)``.
    The receipt records the dense clearance before/after and the seam delta so a
    caller can verify what changed; it is not an acceptance decision.

    ``articulation_reference`` is an optional monocular source-pose estimate.
    When supplied, a final single-root bilateral pass
    (:func:`realize_bilateral_root_articulation`) trades knee-flexion error
    between both planted legs without breaking any bone length, the sole floor
    or horizontal freedom; its residual is reported in ``receipt['articulation']``
    and is never treated as hard truth.
    """
    import copy

    from .bake_and_rank import (
        _fixed_rig_reproduction_error,
        _resync_fixed_rig_with_corrected_frames,
    )

    masks = observed_ground_support_masks(observations, sides=sides)
    gaps_before, _ = playback_sole_gaps(payload)
    names = list(payload["jointNames"])
    working = copy.deepcopy(payload)
    points = np.asarray(
        [[frame["joints"][name] for name in names] for frame in working["frames"]],
        dtype=float)
    receipt = {"sides": {}, "sigma": float(sigma),
               "floorToleranceMeters": float(floor_tolerance)}
    for side in sides:
        observed = masks[side]
        support = observed["full_sole"] | observed["toe_grounded"]
        delta = grounded_correction_field(
            gaps_before[side], support, sigma=sigma,
            floor_tolerance=floor_tolerance, max_lift=max_lift,
            cyclic=bool((working.get("loop") or {}).get("enabled")),
            bridge_max_frames=bridge_max_frames,
            bridge_max_clearance_m=bridge_max_clearance_m,
            bridge_max_boundary_jump_m=bridge_max_boundary_jump_m)
        points, reachable = realize_leg_grounding(points, names, side, delta)
        receipt["sides"][side] = {
            "observedFullSoleFrames": int(observed["full_sole"].sum()),
            "observedToeGroundedFrames": int(observed["toe_grounded"].sum()),
            "rejectedHeelUpFrames": int(observed["reject"].sum()),
            "maximumDropMeters": float(max(delta.max(), 0.0)),
            "reachableFrames": int(reachable.sum()),
            "frameCount": int(delta.size),
        }
    if articulation_reference is not None:
        support = {side: masks[side]["full_sole"] | masks[side]["toe_grounded"]
                   for side in sides}
        points, articulation_reachable, articulation = (
            realize_bilateral_root_articulation(
                points, names, sides, support, articulation_reference,
                max_root_offset=articulation_max_root_offset,
                cyclic=bool((working.get("loop") or {}).get("enabled")),
                smooth_sigma=articulation_smooth_sigma,
                weights=articulation_weights))
        receipt["articulation"] = articulation
        for side in sides:
            receipt["sides"][side]["articulationReachableFrames"] = int(
                articulation_reachable[side].sum())
    for index, frame in enumerate(working["frames"]):
        frame["joints"] = {name: points[index, slot].tolist()
                           for slot, name in enumerate(names)}
    baseline_error = _fixed_rig_reproduction_error(payload, payload["frames"])
    original_tracks = _track_directions(working)
    original_bones = _bone_directions(working, sides, names)
    receipt["fixedRigResynced"] = bool(_resync_fixed_rig_with_corrected_frames(
        working, working["frames"], None, baseline_error=baseline_error))
    # A pure vertical translation preserves each foot's world orientation, so the
    # stored native contact-track directions/side axes remain valid even though
    # ``directions`` here is the contact-track axis, not the ankle->toe bone.  The
    # renderer treats the pair as a rigid frame; restoring the unchanged original
    # directions keeps the cross-runtime side-axis perpendicularity contract.

    # The shoe roll is coupled to the leg side axes, so a vertical ankle drop is
    # only approximately a rigid translation of the sole.  One bounded safety
    # pass lifts any sample the first pass pushed below the floor instead of
    # letting the coupling silently violate the producer's own clearance bound.
    gaps_after, _ = playback_sole_gaps(working)
    for side in sides:
        penetration = np.minimum(0.0, gaps_after[side] + float(floor_tolerance))
        if not np.any(penetration < 0.0):
            continue
        points = np.asarray(
            [[frame["joints"][name] for name in names] for frame in working["frames"]],
            dtype=float)
        points, _ = realize_leg_grounding(points, names, side, penetration)
        for index, frame in enumerate(working["frames"]):
            frame["joints"] = {name: points[index, slot].tolist()
                               for slot, name in enumerate(names)}
        _resync_fixed_rig_with_corrected_frames(
            working, working["frames"], None,
            baseline_error=_fixed_rig_reproduction_error(payload, payload["frames"]))
        gaps_after, _ = playback_sole_gaps(working)
    _restore_unchanged_track_directions(working, original_tracks, original_bones)
    for side in sides:
        receipt["sides"][side].update({
            "gapBeforeMeters": [float(gaps_before[side].min()), float(gaps_before[side].max())],
            "gapAfterMeters": [float(gaps_after[side].min()), float(gaps_after[side].max())],
            "seamDeltaMeters": float(gaps_after[side][0] - gaps_after[side][-1]),
        })
    return working, receipt


OBSERVED_SOLE_CONTACT_SOURCE = (
    "exact_visual_contact_and_independent_stationary_sole"
)
OBSERVED_TOE_CONTACT_SOURCE = (
    "exact_visual_contact_and_independent_stationary_toe"
)


def _mask_runs(mask):
    """Return inclusive ``[start, end]`` runs of a boolean mask."""
    runs = []
    for index in np.flatnonzero(np.asarray(mask, dtype=bool)):
        if runs and index == runs[-1][1] + 1:
            runs[-1][1] = int(index)
        else:
            runs.append([int(index), int(index)])
    return [tuple(run) for run in runs]


def _patch_ground_observations(evidence):
    """Rebuild per-frame heel/toe image observations from stored patch evidence.

    The foot-patch evidence already carries the source-bound
    ``heelImageObservations`` (visible-heel frames with confidence) and
    ``rayObservations`` (toe image point per frame). Re-expressing them in the
    landmark-cache shape lets the existing image-ground-line primitives decide
    full-sole versus heel-up toe pivot from the payload's own observation,
    without the stale whole-side ``pitchReferenceSource`` scalar.
    """
    patch = (evidence or {}).get("footPatchEvidence") or {}
    count = int(patch.get("sourceFrameCount") or 0)
    if patch.get("available") is not True or count <= 0:
        return None
    width, height = patch.get("imageWidth"), patch.get("imageHeight")
    if not width or not height:
        return None
    frames = [{"joints": {}} for _ in range(count)]
    for side in ("left", "right"):
        foot = (patch.get("feet") or {}).get(side) or {}
        heel_by_frame = {
            int(row["sourceFrameIndex"]): row
            for row in (foot.get("heelImageObservations") or [])
            if row.get("sourceFrameIndex") is not None
        }
        toe_by_frame = {
            int(row["sourceFrameIndex"]): row
            for row in (foot.get("rayObservations") or [])
            if row.get("sourceFrameIndex") is not None
        }
        for index in range(count):
            heel = heel_by_frame.get(index)
            toe = toe_by_frame.get(index)
            frames[index]["joints"][f"{side}_heel"] = {
                "image": (heel["heelImagePoint"] if heel else [0.0, 0.0]),
                "confidence": (heel.get("heelConfidence", 0.0) if heel else 0.0),
            }
            toe_image = (heel["toeImagePoint"] if heel
                         else (toe["toeImagePoint"] if toe else [0.0, 0.0]))
            toe_conf = (heel.get("toeConfidence", 0.0) if heel
                        else (toe.get("confidence", 0.0) if toe else 0.0))
            frames[index]["joints"][f"{side}_toe"] = {
                "image": toe_image, "confidence": toe_conf}
    return {"frames": frames, "imageWidth": width, "imageHeight": height}


def observed_patch_ground_masks(evidence, *, sides=("left", "right")):
    """Image-only ground-support masks derived from stored foot-patch evidence.

    Returns ``None`` when the payload carries no usable heel/toe image track, so
    callers never fabricate support from a missing observation. Otherwise this is
    :func:`observed_ground_support_masks` on the payload's own observation.
    """
    observations = _patch_ground_observations(evidence)
    if observations is None:
        return None
    return observed_ground_support_masks(observations, sides=sides)


def _is_unresolved_height_only(contact):
    from .contact_constraints import source_contact_is_ankle_height_only
    return bool(source_contact_is_ankle_height_only(contact))


def _contact_bounds(contact, count):
    from .contact_constraints import contact_frame_bounds
    return contact_frame_bounds(contact, count)


def _inferred_height_only_mask(evidence, names, count):
    """Per-frame, per-joint mask of explicitly inferred ankle-height-only rows."""
    result = np.zeros((count, len(names)), dtype=bool)
    for contact in list((evidence or {}).get("contacts") or []) + list(
            (evidence or {}).get("supportContacts") or []):
        if not isinstance(contact, dict) or not _is_unresolved_height_only(contact):
            continue
        name = str(contact.get("jointName") or "")
        if name not in names:
            continue
        start, end = _contact_bounds(contact, count)
        if end >= start:
            result[start:end + 1, names.index(name)] = True
    return result


def _resolved_contact(side, contact_state, start, end, count, source_video_sha256):
    """Build one resolved contact that replaces a matching inferred obligation.

    ``observed_source_stance_interval`` rows are re-timed by the shared fit clock
    from ``sourceVideoSha256``/``sourceFrameCount``/``sourceFrameBounds``. Without
    that native contract the fit-local materialization recomputes an empty
    ``_fitFrameRuns`` and the resolved stance never pins the foot.
    """
    full = contact_state == "full_sole"
    contact = {
        "jointName": f"{side}_foot",
        "contactState": contact_state,
        "contactMotion": "stationary",
        "surfaceKind": "ground",
        "verticalOnly": False,
        "worldHeightResolved": True,
        "source": (OBSERVED_SOLE_CONTACT_SOURCE if full
                   else OBSERVED_TOE_CONTACT_SOURCE),
        "supportKind": "observed_source_stance_interval",
        "sourceVideoSha256": source_video_sha256,
        "sourceFrameCount": int(count),
        "sourceFrameBounds": [int(start), int(end)],
        "_fitFrameBounds": [int(start), int(end)],
        "_fitFrameCount": int(count),
        "startRatio": start / max(1, count - 1),
        "endRatio": end / max(1, count - 1),
        "anchorGroupId": f"{side}:observed-{'sole' if full else 'toe'}:{start}",
        "confidence": 0.8,
        "minimumLiftRatio": 0.0,
    }
    if full:
        contact["ankleAnchorGroupId"] = f"{side}:observed-sole:{start}:ankle"
    return contact


def _expand_mask_run(mask, start, end):
    """Grow an inclusive run while the observed class stays contiguous."""
    first, last = int(start), int(end)
    while first > 0 and mask[first - 1]:
        first -= 1
    while last + 1 < len(mask) and mask[last + 1]:
        last += 1
    return first, last


def promote_observed_ground_support(evidence, *, sides=("left", "right")):
    """Replace *matching* inferred height-only obligations with resolved support.

    Only frames an unresolved ankle-height-only contact already covered are
    rewritten, and only when the payload's own observed heel/toe track proves a
    resolved class there:

    * an observed level full sole becomes an absolute full-sole contact;
    * an observed heel-up toe pivot becomes a resolved toe contact.

    Frames whose heel is occluded (toe grounded but neither full sole nor a
    reliable heel-up) stay unresolved, so a hidden phase is never promoted to a
    fabricated sole. The raw source rows and every other key are preserved;
    anchor identities are emitted per run. Returns the input unchanged when the
    payload carries no usable observation.
    """
    import copy

    masks = observed_patch_ground_masks(evidence, sides=sides)
    if masks is None:
        return evidence
    patch = evidence.get("footPatchEvidence") or {}
    count = int(patch.get("sourceFrameCount") or 0)
    source_video_sha256 = patch.get("sourceVideoSha256")
    names = [f"{side}_foot" for side in sides]
    inferred = _inferred_height_only_mask(evidence, names, count)
    working = copy.deepcopy(evidence)
    contacts = list(working.get("contacts") or [])
    for side in sides:
        joint = names.index(f"{side}_foot")
        side_inferred = inferred[:, joint]
        if not np.any(side_inferred):
            continue
        replace = np.zeros(count, dtype=bool)
        planned = []
        for start, end in _mask_runs(masks[side]["full_sole"] & side_inferred):
            # The observed flat stance is the full contiguous full-sole run that
            # contains the inferred sub-span. Leaving the visible run outside the
            # promoted interval would pin only part of one physical stance and
            # leave its surroundings floating.
            start, end = _expand_mask_run(masks[side]["full_sole"], start, end)
            replace[start:end + 1] = True
            planned.append((start, end, "full_sole"))
        toe_pivot = masks[side]["reject"] & masks[side]["toe_grounded"]
        for start, end in _mask_runs(toe_pivot & side_inferred):
            if masks[side]["full_sole"][start:end + 1].any():
                continue
            replace[start:end + 1] = True
            planned.append((start, end, "toe_only"))
        if not planned:
            continue
        kept = []
        for contact in contacts:
            if (isinstance(contact, dict)
                    and str(contact.get("jointName") or "") == f"{side}_foot"
                    and _is_unresolved_height_only(contact)):
                first, last = _contact_bounds(contact, count)
                if first <= last and np.all(replace[first:last + 1]):
                    continue  # fully replaced
            kept.append(contact)
        contacts = kept
        for start, end, state in planned:
            contacts.append(_resolved_contact(
                side, state, start, end, count, source_video_sha256))
    working["contacts"] = contacts
    return working


def _legacy_material_anchored_source_target(points, names, native_foot_tracks, payload, *,
                                            sides=("left", "right")):
    """Make a source-conditioned target agree with its native material contacts.

    For every frame inside a stationary native material episode the leg is
    re-aimed so the calibrated shoe material point reaches the episode's
    ``targetWorld``.  A ``full_sole`` episode also lays the rigid sole plane on
    the observed support normal (and re-solves the knee from the fixed hip), so
    the soft trajectory target and the hard full-sole constraint describe the
    same physical pose.  A ``forefoot``/``heel`` pivot preserves the source
    foot orientation and pivots the whole leg over the persistent material
    point: the rigid foot is translated onto the anchor and the knee is
    re-solved from the fixed hip with exact thigh/shin lengths and a
    continuously transported source bend plane, so the knee follows the leg
    instead of swinging the shin about a frozen knee.  Where that coupled
    pivot would break reach or the ground plane it falls back to a knee-fixed
    foot rotation.  The pelvis and every non-leg joint never move, and frames
    without a stationary material episode (unknown or height-only support) are
    left bit-exact.  This creates no contact: it only removes the
    target/contact disagreement before the fit is asked to satisfy both.
    without a stationary material episode (unknown or height-only support) are
    left bit-exact.  This creates no contact: it only removes the target/contact
    disagreement before the fit is asked to satisfy both.
    """
    from .contact_interpolation import (
        _native_material_point, _solve_knee, project_supported_material_contact)
    from .shoe_geometry import foot_scale_from_pose, shoe_vertices
    from .heel_contacts import resolved_foot_side_axes
    from .native_foot_geometry import validated_native_foot_geometry

    names = list(names)
    points = np.array(points, dtype=float, copy=True)
    if points.ndim != 3 or points.shape[1] != len(names) or not np.isfinite(points).all():
        raise ValueError('material-anchored target needs a finite (frames, joints, 3) pose')
    geometry = validated_native_foot_geometry((payload or {}).get('nativeFootGeometry'))
    if geometry is None or not isinstance(native_foot_tracks, dict):
        return points, {'applied': False, 'reason': 'native_material_unavailable'}
    if native_foot_tracks.get('version') != 2:
        return points, {'applied': False, 'reason': 'native_material_version_unsupported'}
    frames = (payload or {}).get('frames') or [{} for _ in range(len(points))]
    try:
        scale = float(foot_scale_from_pose(points[0], names))
    except (KeyError, IndexError, ValueError):
        return points, {'applied': False, 'reason': 'native_foot_scale_unavailable'}
    if not np.isfinite(scale) or scale <= 0.:
        return points, {'applied': False, 'reason': 'native_foot_scale_unavailable'}
    axes = resolved_foot_side_axes(points, names, frames)
    floor = (payload or {}).get('renderFloorY')
    receipt = {'applied': False, 'sides': {}, 'policy': 'material_anchored_target_v2'}

    def lowest_sole(ankle, foot, axis, side):
        vertices = shoe_vertices(ankle, foot, axis, None, scale,
                                 native_geometry=geometry['sides'][side])
        return float(np.asarray(vertices)[:, 1].min())

    for side in sides:
        track = native_foot_tracks.get(side)
        if not isinstance(track, dict) or side not in geometry.get('sides', {}):
            continue
        if side not in axes:
            continue
        episodes = [episode for episode in (track.get('episodes') or ())
                    if isinstance(episode, dict)
                    and str(episode.get('mode')) == 'stationary'
                    and episode.get('targetWorld') is not None]
        if not episodes:
            continue
        ankle_i, foot_i, knee_i, hip_i = (names.index(f'{side}_{part}')
                                          for part in ('ankle', 'foot', 'knee', 'hip'))
        side_geometry = geometry['sides'][side]
        applied = rejected = already_consistent = coupled = 0
        maximum_material_residual = 0.
        maximum_ankle_displacement = 0.
        maximum_bone_error = 0.
        gaps_before, gaps_after = [], []
        for episode in episodes:
            target = np.asarray(episode['targetWorld'], dtype=float)
            if target.shape != (3,) or not np.isfinite(target).all():
                continue
            full_sole = str(episode.get('regionRole')) == 'full_sole'
            sole_local = episode.get('soleNormalLocalMeters')
            for frame in range(int(episode['startFrame']), int(episode['endFrame']) + 1):
                # Snapshot the source pose: the arrays below are views into
                # ``points`` and are overwritten in place, so later receipts
                # must compare against the pre-edit values.
                ankle, foot, knee, hip = (
                    points[frame, ankle_i].copy(), points[frame, foot_i].copy(),
                    points[frame, knee_i].copy(), points[frame, hip_i].copy())
                axis = np.asarray(axes[side][frame], dtype=float)
                try:
                    material = _native_material_point(
                        ankle, foot, axis, episode, side_geometry, scale)
                    initial_residual = float(np.linalg.norm(target - material))
                    material_normal = target_normal = None
                    if full_sole and sole_local is not None:
                        forward = foot - ankle
                        forward /= np.linalg.norm(forward)
                        lateral = axis - forward * float(np.dot(axis, forward))
                        lateral /= np.linalg.norm(lateral)
                        up = np.cross(lateral, forward)
                        local = np.asarray(sole_local, dtype=float)
                        material_normal = (forward * local[0] + lateral * local[1]
                                           + up * local[2])[None]
                        target_normal = np.asarray(
                            episode['surfaceNormal'], dtype=float)[None]
                    elif initial_residual <= 5e-4:
                        # A stationary pivot already reaches its anchor: any
                        # re-aim would only move an already-satisfied foot.
                        already_consistent += 1
                        continue
                    new_knee = None
                    new_ankle = new_foot = new_axis = None
                    if not full_sole:
                        # Evidence-qualified forefoot/heel pivot: keep the
                        # source foot orientation and pivot the whole leg over
                        # the persistent material point. Translate the rigid
                        # foot so the anchor reaches the station target, then
                        # re-solve the knee from the fixed hip with exact
                        # thigh/shin lengths and a continuously transported
                        # source bend plane. This lets the knee follow instead
                        # of swinging the shin about a frozen knee.
                        delta = target - material
                        candidate_ankle = ankle + delta
                        candidate_foot = foot + delta
                        thigh = float(np.linalg.norm(knee - hip))
                        shin = float(np.linalg.norm(ankle - knee))
                        try:
                            candidate_knee = _solve_knee(
                                hip[None], knee[None], ankle[None],
                                candidate_ankle[None], np.array([thigh]),
                                np.array([shin]), side)[0]
                        except ValueError:
                            candidate_knee = None
                        penetrates = (
                            candidate_knee is not None
                            and floor is not None and np.isfinite(float(floor))
                            and lowest_sole(candidate_ankle, candidate_foot,
                                            axis, side) < float(floor) - 1e-4)
                        if candidate_knee is not None and not penetrates:
                            new_ankle, new_foot = candidate_ankle, candidate_foot
                            new_axis = axis.copy()
                            new_knee = candidate_knee
                            coupled += 1
                        else:
                            # The coupled leg cannot pivot without breaking
                            # reach or the ground plane: fall back to the
                            # knee-fixed material rotation so infeasibility is
                            # never hidden by flattening or stretching.
                            new_ankle, new_foot, new_axis, _ = (
                                project_supported_material_contact(
                                    knee[None], ankle[None], foot[None],
                                    material[None], target[None], axis[None],
                                    side))
                            new_ankle, new_foot, new_axis = (
                                new_ankle[0], new_foot[0], new_axis[0])
                    else:
                        new_ankle, new_foot, new_axis, _ = (
                            project_supported_material_contact(
                                knee[None], ankle[None], foot[None],
                                material[None], target[None], axis[None], side,
                                material_normal=material_normal,
                                target_normal=target_normal))
                        new_ankle, new_foot, new_axis = (
                            new_ankle[0], new_foot[0], new_axis[0])
                        if material_normal is not None:
                            thigh = float(np.linalg.norm(knee - hip))
                            shin = float(np.linalg.norm(ankle - knee))
                            try:
                                new_knee = _solve_knee(
                                    hip[None], knee[None], ankle[None],
                                    new_ankle[None], np.array([thigh]),
                                    np.array([shin]), side)[0]
                            except ValueError:
                                new_knee = None
                except (ValueError, TypeError, ZeroDivisionError):
                    rejected += 1
                    continue
                anchor_knee = knee if new_knee is None else new_knee
                bone_error = max(
                    abs(float(np.linalg.norm(new_ankle - anchor_knee))
                        - float(np.linalg.norm(ankle - knee))),
                    abs(float(np.linalg.norm(new_foot - new_ankle))
                        - float(np.linalg.norm(foot - ankle))))
                if not np.isfinite(bone_error) or bone_error > 1e-5:
                    rejected += 1
                    continue
                residual = float(np.linalg.norm(
                    target - _native_material_point(
                        new_ankle, new_foot, new_axis, episode, side_geometry, scale)))
                if not np.isfinite(residual) or residual > 5e-4:
                    rejected += 1
                    continue
                if floor is not None and np.isfinite(float(floor)):
                    gaps_before.append(lowest_sole(ankle, foot, axis, side) - float(floor))
                    gaps_after.append(lowest_sole(new_ankle, new_foot, new_axis, side) - float(floor))
                points[frame, ankle_i] = new_ankle
                points[frame, foot_i] = new_foot
                if new_knee is not None:
                    points[frame, knee_i] = new_knee
                axes[side][frame] = new_axis
                applied += 1
                maximum_material_residual = max(maximum_material_residual, residual)
                maximum_ankle_displacement = max(
                    maximum_ankle_displacement,
                    float(np.linalg.norm(new_ankle - ankle)))
                maximum_bone_error = max(maximum_bone_error, bone_error)
        if applied:
            receipt['applied'] = True
        receipt['sides'][side] = {
            'appliedFrameCount': int(applied),
            'alreadyConsistentFrameCount': int(already_consistent),
            'coupledPivotFrameCount': int(coupled),
            'rejectedFrameCount': int(rejected),
            'maximumMaterialResidualMeters': float(maximum_material_residual),
            'maximumAnkleDisplacementMeters': float(maximum_ankle_displacement),
            'maximumBoneLengthErrorMeters': float(maximum_bone_error),
            'lowestSoleBeforeMeters': (min(gaps_before) if gaps_before else None),
            'lowestSoleAfterMeters': (min(gaps_after) if gaps_after else None),
        }
    return points, receipt


_ROOT_TRANSLATION_EPS = 1e-9


def _material_episode_is_qualified(episode):
    """True only when an episode carries the evidence its mode promises."""
    if not isinstance(episode, dict):
        return False
    mode = str(episode.get("mode"))
    if mode == "stationary":
        try:
            target = np.asarray(episode.get("targetWorld"), dtype=float)
        except (TypeError, ValueError):
            return False
        return target.shape == (3,) and bool(np.isfinite(target).all())
    if mode == "verticalOnly":
        try:
            normal = np.asarray(episode.get("surfaceNormal"), dtype=float)
            plane = float(episode.get("planeOffsetMeters"))
        except (TypeError, ValueError):
            return False
        return (normal.shape == (3,) and bool(np.isfinite(normal).all())
                and float(np.linalg.norm(normal)) > 1e-9 and np.isfinite(plane))
    return False


def _material_articulation_confidence(value, count, sides):
    """Resolve optional per-frame/per-side confidence to finite arrays."""
    out = {side: np.ones(count, dtype=float) for side in sides}
    if value is None:
        return out, "unavailable_default_one"
    if isinstance(value, dict):
        for side in sides:
            if side not in value:
                continue
            try:
                array = np.asarray(value[side], dtype=float).reshape(-1)
            except (TypeError, ValueError):
                continue
            if array.size == count:
                out[side] = np.clip(np.nan_to_num(array, nan=0.0), 0.0, 1.0)
        return out, "per_side"
    try:
        array = np.asarray(value, dtype=float)
    except (TypeError, ValueError):
        return out, "invalid_default_one"
    if array.ndim == 0 and np.isfinite(array):
        scalar = float(np.clip(array, 0.0, 1.0))
        for side in sides:
            out[side] = np.full(count, scalar, dtype=float)
        return out, "scalar"
    if array.ndim == 1 and array.size == count:
        for side in sides:
            out[side] = np.clip(np.nan_to_num(array, nan=0.0), 0.0, 1.0)
        return out, "per_frame"
    if array.ndim == 2 and array.shape == (count, len(sides)):
        for index, side in enumerate(sides):
            out[side] = np.clip(np.nan_to_num(array[:, index], nan=0.0), 0.0, 1.0)
        return out, "per_frame_side"
    return out, "invalid_default_one"


def _unit_or_none(value):
    array = np.asarray(value, dtype=float)
    length = float(np.linalg.norm(array))
    if not np.isfinite(length) or length <= 1e-12:
        return None
    return array / length


def _knee_distance_from_angle(thigh, shin, angle_degrees):
    cosine = float(np.cos(np.deg2rad(float(angle_degrees))))
    squared = float(thigh) ** 2 + float(shin) ** 2 - 2.0 * float(thigh) * float(shin) * cosine
    return float(np.sqrt(max(squared, 0.0)))


def _nearest_sphere_point(center, radius, prefer=None):
    center = np.asarray(center, dtype=float)
    length = float(np.linalg.norm(center))
    if length <= _ROOT_TRANSLATION_EPS:
        direction = _unit_or_none(prefer) if prefer is not None else None
        if direction is None:
            direction = np.array([0.0, 1.0, 0.0])
        return direction * float(radius)
    if prefer is not None:
        direction = _unit_or_none(np.asarray(prefer, dtype=float) - center)
        if direction is not None:
            return center + direction * float(radius)
    return center * (1.0 - float(radius) / length)


def _intersect_sphere_translation(first_center, first_radius, second_center,
                                  second_radius, prefer=None):
    """Nearest translation satisfying two hip-on-sphere distance constraints."""
    first_center = np.asarray(first_center, dtype=float)
    second_center = np.asarray(second_center, dtype=float)
    delta = second_center - first_center
    length = float(np.linalg.norm(delta))
    r1, r2 = float(first_radius), float(second_radius)
    if length <= _ROOT_TRANSLATION_EPS:
        if abs(r1 - r2) <= 1e-6:
            return _nearest_sphere_point(first_center, r1, prefer)
        return None
    if length > r1 + r2 + 1e-6 or length < abs(r1 - r2) - 1e-6:
        fraction = float(np.clip((length + r1 - r2) / (2.0 * length), 0.0, 1.0))
        return first_center + fraction * delta
    direction = delta / length
    along = (r1 * r1 - r2 * r2 + length * length) / (2.0 * length)
    height_squared = r1 * r1 - along * along
    height = float(np.sqrt(max(height_squared, 0.0)))
    base = first_center + along * direction
    if height <= 1e-9:
        return base
    seed = np.array([0.0, 1.0, 0.0]) if abs(float(direction[1])) < 0.9 else np.array([1.0, 0.0, 0.0])
    basis_one = _unit_or_none(np.cross(direction, seed))
    if basis_one is None:
        basis_one = np.array([1.0, 0.0, 0.0])
    target = np.zeros(3) if prefer is None else np.asarray(prefer, dtype=float)
    offset = target - base
    offset = offset - direction * float(np.dot(offset, direction))
    radial = _unit_or_none(offset)
    if radial is None:
        radial = basis_one
    return base + height * radial


def _interpolate_missing_offsets(offsets, active, cyclic):
    """Linearly fill root translations through unobserved (free) phases."""
    count = len(offsets)
    indexes = np.flatnonzero(active)
    if indexes.size == 0 or indexes.size == count:
        return offsets
    positions = np.arange(count, dtype=float)
    result = np.array(offsets, dtype=float, copy=True)
    if cyclic:
        source_positions = np.concatenate([indexes - count, indexes, indexes + count]).astype(float)
    else:
        source_positions = indexes.astype(float)
    for axis in range(3):
        values = (np.concatenate([offsets[indexes, axis]] * 3) if cyclic
                  else offsets[indexes, axis])
        result[:, axis] = np.interp(positions, source_positions, values)
    return result


def material_anchored_source_target(points, names, native_foot_tracks, payload, *,
                                    sides=("left", "right"),
                                    articulation_reference=None,
                                    articulation_confidence=None,
                                    max_root_translation=0.05,
                                    root_index=None,
                                    cyclic=False,
                                    smooth_sigma=0.0):
    """Make a source-conditioned target agree with its native material contacts.

    The immutable ``articulation_reference`` is the fit-clock source estimate;
    it is evidence, never anatomical truth.  This helper separately owns:

    * the qualified contact constraint of every frame (a ``stationary`` 3-D
      material anchor, or a ``verticalOnly`` support plane with free tangential
      motion);
    * a shared, bounded root translation chosen from the zero, vertical-only and
      3-D sphere-intersection alternatives by actual constraint feasibility,
      confidence, displacement and temporal continuity;
    * a rigid translation of the whole skeleton, so every skeletal edge (and the
      pelvis-to-hip edge of an unsupported leg in particular) stays rigid;
    * supported-leg knee articulation through the existing bone-length-preserving
      two-bone IK, and a rigidly translated unsupported chain;
    * the source foot pitch/yaw/roll, which is preserved exactly for stationary
      and vertical-only contacts (the foot is only translated).  A full-sole
      episode may rotate the foot onto its observed support normal, as its
      contact contract requires.

    No contact is invented: unqualified, height-only-unresolved and absent
    episodes are left free, and an infeasible frame keeps its original target
    with a rejection receipt.  With no ``articulation_reference`` the historical
    per-side stationary-only rebind is used unchanged.
    """
    if articulation_reference is None:
        return _legacy_material_anchored_source_target(
            points, names, native_foot_tracks, payload, sides=sides)

    from .contact_interpolation import (
        _native_material_point, _solve_knee, project_supported_material_contact)
    from .shoe_geometry import foot_scale_from_pose, shoe_vertices
    from .heel_contacts import resolved_foot_side_axes
    from .native_foot_geometry import validated_native_foot_geometry

    names = list(names)
    points = np.array(points, dtype=float, copy=True)
    sides = tuple(sides)
    if points.ndim != 3 or points.shape[1] != len(names) or not np.isfinite(points).all():
        raise ValueError("material-anchored target needs a finite (frames, joints, 3) pose")
    reference = np.asarray(articulation_reference, dtype=float)
    if reference.shape != points.shape or not np.isfinite(reference).all():
        return points, {"applied": False,
                        "reason": "articulation_reference_shape_or_finiteness_mismatch"}
    geometry = validated_native_foot_geometry((payload or {}).get("nativeFootGeometry"))
    if geometry is None or not isinstance(native_foot_tracks, dict):
        return points, {"applied": False, "reason": "native_material_unavailable"}
    if native_foot_tracks.get("version") != 2:
        return points, {"applied": False, "reason": "native_material_version_unsupported"}
    count = len(points)
    frames = (payload or {}).get("frames") or [{} for _ in range(count)]
    if len(frames) != count:
        return points, {"applied": False, "reason": "native_material_frame_clock_mismatch"}
    try:
        scale = float(foot_scale_from_pose(points[0], names))
    except (KeyError, IndexError, ValueError):
        return points, {"applied": False, "reason": "native_foot_scale_unavailable"}
    if not np.isfinite(scale) or scale <= 0.0:
        return points, {"applied": False, "reason": "native_foot_scale_unavailable"}
    try:
        axes = resolved_foot_side_axes(points, names, frames)
    except (KeyError, IndexError, ValueError):
        return points, {"applied": False, "reason": "native_foot_side_axes_unavailable"}
    floor = (payload or {}).get("renderFloorY")
    if root_index is None:
        root_index = names.index("pelvis") if "pelvis" in names else 0
    root_index = int(root_index)
    try:
        bound = float(max_root_translation)
    except (TypeError, ValueError):
        bound = 0.05
    if not np.isfinite(bound) or bound < 0.0:
        bound = 0.05
    try:
        sigma = float(smooth_sigma)
    except (TypeError, ValueError):
        sigma = 0.0
    if not np.isfinite(sigma) or sigma <= 0.0:
        sigma = 0.0
    cyclic = bool(cyclic)

    confidence, confidence_source = _material_articulation_confidence(
        articulation_confidence, count, sides)
    reference_flexion = {side: _knee_flexion_degrees(reference, names, side)
                         for side in sides}

    joint_index = {}
    thigh = {}
    shin = {}
    for side in sides:
        if side not in geometry.get("sides", {}):
            continue
        joint_index[side] = {
            part: names.index(f"{side}_{part}")
            for part in ("hip", "knee", "ankle", "foot")}
        indexes = joint_index[side]
        thigh[side] = np.linalg.norm(
            points[:, indexes["knee"]] - points[:, indexes["hip"]], axis=1)
        shin[side] = np.linalg.norm(
            points[:, indexes["ankle"]] - points[:, indexes["knee"]], axis=1)

    episode_by_side = {}
    for side in sides:
        mapping = {}
        track = native_foot_tracks.get(side)
        if isinstance(track, dict):
            for episode in track.get("episodes") or ():
                if not _material_episode_is_qualified(episode):
                    continue
                try:
                    start = int(episode["startFrame"])
                    end = int(episode["endFrame"])
                except (KeyError, TypeError, ValueError):
                    continue
                for frame in range(max(0, start), min(count - 1, end) + 1):
                    mapping.setdefault(frame, episode)
        episode_by_side[side] = mapping

    def lowest_sole(ankle, foot, axis, side):
        vertices = shoe_vertices(
            ankle, foot, axis, None, scale,
            native_geometry=geometry["sides"][side])
        return float(np.asarray(vertices)[:, 1].min())

    def build_spec(side, frame, episode):
        """Contact-qualified absolute ankle/foot/axis target for one frame."""
        indexes = joint_index[side]
        ankle = points[frame, indexes["ankle"]].copy()
        foot = points[frame, indexes["foot"]].copy()
        knee = points[frame, indexes["knee"]].copy()
        axis = np.asarray(axes[side][frame], dtype=float)
        if axis.shape != (3,) or not np.isfinite(axis).all():
            return None
        try:
            material = _native_material_point(
                ankle, foot, axis, episode, geometry["sides"][side], scale)
        except (KeyError, IndexError, TypeError, ValueError):
            return None
        mode = str(episode.get("mode"))
        if mode == "verticalOnly":
            normal = _unit_or_none(episode.get("surfaceNormal"))
            if normal is None:
                return None
            plane = float(episode["planeOffsetMeters"])
            shift = (plane - float(np.dot(material, normal))) * normal
            candidate_ankle = ankle + shift
            candidate_foot = foot + shift
            candidate_axis = axis.copy()
            try:
                residual = abs(float(np.dot(_native_material_point(
                    candidate_ankle, candidate_foot, candidate_axis, episode,
                    geometry["sides"][side], scale), normal)) - plane)
            except (KeyError, IndexError, TypeError, ValueError):
                return None
            if not np.isfinite(residual) or residual > 2e-4:
                return None
            return {
                "kind": "verticalOnly", "episode": episode,
                "ankle": candidate_ankle, "foot": candidate_foot,
                "axis": candidate_axis, "target": None,
                "normal": normal, "plane": plane,
                "orientationLocked": True, "fullSoleNormalApplied": False,
                "tolerance": 2e-4,
            }
        try:
            target = np.asarray(episode["targetWorld"], dtype=float)
        except (KeyError, TypeError, ValueError):
            return None
        if target.shape != (3,) or not np.isfinite(target).all():
            return None
        full_sole = str(episode.get("regionRole")) == "full_sole"
        sole_local = episode.get("soleNormalLocalMeters")
        candidate_ankle = candidate_foot = candidate_axis = None
        normal_applied = False
        if full_sole and sole_local is not None:
            forward = _unit_or_none(foot - ankle)
            if forward is not None:
                lateral = _unit_or_none(axis - forward * float(np.dot(axis, forward)))
                if lateral is not None:
                    up = np.cross(lateral, forward)
                    local = np.asarray(sole_local, dtype=float)
                    material_normal = (forward * local[0] + lateral * local[1]
                                       + up * local[2])[None]
                    target_normal = _unit_or_none(episode.get("surfaceNormal"))
                    if target_normal is not None:
                        try:
                            new_ankle, new_foot, new_axis, _ = (
                                project_supported_material_contact(
                                    knee[None], ankle[None], foot[None],
                                    material[None], target[None], axis[None], side,
                                    material_normal=material_normal,
                                    target_normal=target_normal[None]))
                            candidate_ankle = new_ankle[0]
                            candidate_foot = new_foot[0]
                            candidate_axis = new_axis[0]
                            normal_applied = True
                        except (TypeError, ValueError, ZeroDivisionError):
                            candidate_ankle = candidate_foot = candidate_axis = None
        if candidate_ankle is None:
            delta = target - material
            candidate_ankle = ankle + delta
            candidate_foot = foot + delta
            candidate_axis = axis.copy()
        try:
            residual = float(np.linalg.norm(target - _native_material_point(
                candidate_ankle, candidate_foot, candidate_axis, episode,
                geometry["sides"][side], scale)))
        except (KeyError, IndexError, TypeError, ValueError):
            return None
        if not np.isfinite(residual) or residual > 5e-4:
            return None
        return {
            "kind": "stationary", "episode": episode,
            "ankle": candidate_ankle, "foot": candidate_foot,
            "axis": candidate_axis, "target": target,
            "normal": None, "plane": None,
            "orientationLocked": not normal_applied,
            "fullSoleNormalApplied": bool(normal_applied),
            "tolerance": 5e-4,
        }

    specs = {side: {} for side in sides}
    build_rejections = 0
    for side in sides:
        if side not in joint_index:
            continue
        for frame, episode in episode_by_side[side].items():
            spec = build_spec(side, frame, episode)
            if spec is None:
                build_rejections += 1
                continue
            specs[side][frame] = spec

    def evaluate(frame, translation, frame_specs):
        """Attempt one shared root translation; return None when infeasible."""
        base = points[frame]
        candidate = base + translation[None, :]
        side_errors = {}
        side_residuals = {}
        lowest = {}
        for side, spec in frame_specs.items():
            indexes = joint_index[side]
            candidate[indexes["ankle"]] = spec["ankle"]
            candidate[indexes["foot"]] = spec["foot"]
            try:
                new_knee = _solve_knee(
                    (base[indexes["hip"]] + translation)[None],
                    base[indexes["knee"]][None], base[indexes["ankle"]][None],
                    spec["ankle"][None], np.array([thigh[side][frame]]),
                    np.array([shin[side][frame]]), side)[0]
            except (TypeError, ValueError, ZeroDivisionError):
                return None
            candidate[indexes["knee"]] = new_knee
            try:
                material = _native_material_point(
                    candidate[indexes["ankle"]], candidate[indexes["foot"]],
                    spec["axis"], spec["episode"], geometry["sides"][side], scale)
            except (KeyError, IndexError, TypeError, ValueError):
                return None
            if spec["kind"] == "stationary":
                residual = float(np.linalg.norm(material - spec["target"]))
            else:
                residual = abs(float(np.dot(material, spec["normal"])) - spec["plane"])
            if not np.isfinite(residual) or residual > spec["tolerance"] + 1e-9:
                return None
            side_residuals[side] = residual
            if floor is not None and np.isfinite(float(floor)):
                value = lowest_sole(candidate[indexes["ankle"]],
                                    candidate[indexes["foot"]], spec["axis"], side)
                lowest[side] = value
                if value < float(floor) - 1e-4:
                    return None
            if spec["orientationLocked"]:
                changed = np.linalg.norm(
                    (candidate[indexes["foot"]] - candidate[indexes["ankle"]])
                    - (spec["foot"] - spec["ankle"]))
                if changed > 1e-7:
                    return None
            side_errors[side] = abs(
                float(_knee_flexion_degrees(candidate, names, side))
                - float(reference_flexion[side][frame]))
        if floor is not None and np.isfinite(float(floor)):
            # A shared root translation must not push an unsupported foot
            # through the floor either. With no contact, its clearance simply
            # changes by the rigid root offset.
            for side in sides:
                if side not in joint_index or side in frame_specs:
                    continue
                indexes = joint_index[side]
                value = lowest_sole(candidate[indexes["ankle"]],
                                    candidate[indexes["foot"]],
                                    axes[side][frame], side)
                if value < float(floor) - 1e-4:
                    return None
        weighted = sum(float(confidence[side][frame]) * side_errors[side] ** 2
                       for side in frame_specs)
        maximum = max(side_errors.values(), default=0.0)
        return {
            "pose": candidate, "translation": np.asarray(translation, dtype=float),
            "sideErrors": side_errors, "residuals": side_residuals,
            "lowest": lowest, "weightedError": weighted, "maxError": maximum,
        }

    selected = {}
    active = np.zeros(count, dtype=bool)
    rejected_frames = []
    policy_counts = {}
    previous = None
    for frame in range(count):
        frame_specs = {side: specs[side][frame] for side in sides
                       if frame in specs[side]}
        if not frame_specs:
            continue
        active[frame] = True
        stationary_sides = [side for side, spec in frame_specs.items()
                            if spec["kind"] == "stationary"]
        candidates = [("zero", np.zeros(3, dtype=float))]
        # If both the displacement and history costs are zero, this first
        # admissible candidate wins every tie. No vertical scan or sphere
        # construction can improve it. Keep the smoothing pass below.
        if previous is None or not np.any(previous):
            zero = candidates[0][1]
            trial = evaluate(frame, zero, frame_specs)
            if trial is not None and trial["maxError"] <= 2.0 + 1e-9:
                selected[frame] = ("zero", zero, trial)
                policy_counts["zero"] = policy_counts.get("zero", 0) + 1
                previous = zero
                continue
        if previous is not None:
            candidates.append(("previous", np.asarray(previous, dtype=float)))
        best_vertical = None
        if bound > 0.0:
            for dy in np.linspace(-bound, bound, 41):
                translation = np.array([0.0, float(dy), 0.0])
                trial = evaluate(frame, translation, frame_specs)
                if trial is None:
                    continue
                key = (trial["weightedError"], abs(float(dy)))
                if best_vertical is None or key < best_vertical[0]:
                    best_vertical = (key, translation, trial)
        if best_vertical is not None:
            candidates.append(("vertical", best_vertical[1]))
        # A shared 3-D root translation can satisfy a height-only (rolling or
        # toe/side-pivot) contact exactly like a stationary one: the contact
        # ankle position is fixed, the hip translates with the root, and the
        # existing two-bone IK owns the knee. Limiting the sphere seed to
        # stationary sides left rolling frames with only a vertical candidate,
        # which is why they were rejected when both feet were on the floor.
        if frame_specs:
            centers, radii = [], []
            for side in frame_specs:
                spec = frame_specs[side]
                centers.append(spec["ankle"] - points[frame, joint_index[side]["hip"]])
                radii.append(_knee_distance_from_angle(
                    thigh[side][frame], shin[side][frame],
                    reference_flexion[side][frame]))
            if len(centers) == 1:
                seed = _nearest_sphere_point(centers[0], radii[0], previous)
            else:
                seed = _intersect_sphere_translation(
                    centers[0], radii[0], centers[1], radii[1], previous)
            if seed is not None and np.isfinite(seed).all():
                norm = float(np.linalg.norm(seed))
                if norm > bound + 1e-12:
                    seed = seed * (bound / norm)
                candidates.append(("sphere3d", seed))
        evaluations = []
        seen = set()
        for name, translation in candidates:
            key = tuple(np.round(np.asarray(translation, dtype=float), 9))
            if key in seen:
                continue
            seen.add(key)
            trial = evaluate(frame, np.asarray(translation, dtype=float), frame_specs)
            if trial is not None:
                evaluations.append((name, np.asarray(translation, dtype=float), trial))
        if not evaluations:
            rejected_frames.append(frame)
            continue
        zero_eval = next((item for item in evaluations if item[0] == "zero"), None)
        if zero_eval is not None:
            mean_confidence = float(np.mean([
                confidence[side][frame] for side in frame_specs]))
            threshold = max(2.0, (0.65 + 0.35 * (1.0 - mean_confidence))
                            * zero_eval[2]["maxError"])
            acceptable = [item for item in evaluations
                          if item[2]["maxError"] <= threshold + 1e-9]
        else:
            acceptable = []
        if acceptable:
            def displacement_cost(item):
                translation = item[1]
                cost = 50.0 * (translation[0] ** 2 + translation[2] ** 2)
                cost += 5.0 * translation[1] ** 2
                if previous is not None:
                    cost += 2.0 * float(np.sum((translation - previous) ** 2))
                return cost
            chosen = min(acceptable, key=displacement_cost)
        else:
            chosen = min(evaluations, key=lambda item: item[2]["maxError"])
            if (zero_eval is not None
                    and chosen[2]["maxError"] > zero_eval[2]["maxError"] - 1.0):
                chosen = zero_eval
        selected[frame] = chosen
        policy_counts[chosen[0]] = policy_counts.get(chosen[0], 0) + 1
        previous = chosen[1]

    if not selected:
        return points, {
            "applied": False, "reason": "no_feasible_material_anchored_target",
            "policy": "material_anchored_target_v3",
            "rejectedFrameCount": int(len(rejected_frames)),
            "buildRejectedFrameCount": int(build_rejections),
            "articulationConfidenceSource": confidence_source,
        }

    offsets = np.zeros((count, 3), dtype=float)
    for frame, (_, translation, _) in selected.items():
        offsets[frame] = translation
    offsets = _interpolate_missing_offsets(offsets, active, cyclic)
    if sigma > 0.0:
        from scipy.ndimage import gaussian_filter1d
        smoothed = gaussian_filter1d(
            offsets, sigma, axis=0, mode="wrap" if cyclic else "nearest")
        for frame in range(count):
            if active[frame] and frame in selected:
                task_specs = {side: specs[side][frame] for side in sides
                              if frame in specs[side]}
                trial = evaluate(frame, smoothed[frame], task_specs)
                if trial is not None:
                    selected[frame] = ("smoothed", smoothed[frame], trial)
                    offsets[frame] = smoothed[frame]
            elif not active[frame]:
                offsets[frame] = smoothed[frame]

    if floor is not None and np.isfinite(float(floor)):
        floor_value = float(floor)
        for frame in range(count):
            if active[frame] and frame not in selected:
                offsets[frame] = 0.0
                continue
            original_clearance = min(
                lowest_sole(points[frame, joint_index[side]["ankle"]],
                            points[frame, joint_index[side]["foot"]],
                            axes[side][frame], side) - floor_value
                for side in joint_index)
            minimum_y = -original_clearance - 1e-4
            if offsets[frame, 1] >= minimum_y:
                continue
            offsets[frame, 1] = minimum_y
            if frame in selected:
                task_specs = {side: specs[side][frame] for side in sides
                              if frame in specs[side]}
                trial = evaluate(frame, offsets[frame], task_specs)
                if trial is not None:
                    selected[frame] = ("floorClamped", offsets[frame], trial)
                else:
                    offsets[frame] = 0.0
                    selected.pop(frame, None)
                    rejected_frames.append(int(frame))

    selected_mask = np.array([frame in selected for frame in range(count)], dtype=bool)
    if np.any(active) and np.any(~selected_mask & active) and np.count_nonzero(selected_mask) * 2 >= np.count_nonzero(active):
        offsets = _interpolate_missing_offsets(offsets, selected_mask, cyclic)
    out = points.copy()
    for frame in range(count):
        if frame in selected:
            out[frame] = selected[frame][2]["pose"]
        elif not active[frame] or np.count_nonzero(selected_mask) * 2 >= max(1, np.count_nonzero(active)):
            out[frame] = points[frame] + offsets[frame]
        else:
            out[frame] = points[frame]
    if floor is not None and np.isfinite(float(floor)):
        floor_value = float(floor)
        for frame in range(count):
            penetration = 0.0
            for side in joint_index:
                spec = specs[side].get(frame)
                axis = spec["axis"] if spec is not None else axes[side][frame]
                value = lowest_sole(out[frame, joint_index[side]["ankle"]],
                                    out[frame, joint_index[side]["foot"]],
                                    axis, side)
                penetration = min(penetration, float(value) - floor_value)
            if penetration < -1e-4:
                if penetration >= -0.005:
                    lift = -penetration + 1e-5
                    out[frame, :, 1] += lift
                    offsets[frame, 1] += lift
                else:
                    out[frame] = points[frame]
                    offsets[frame] = 0.0
                    selected.pop(frame, None)
                    rejected_frames.append(frame)

    def bone_edges():
        from .smpl_joint_names import SMPL_JOINT_NAMES, SMPL_JOINT_PARENTS
        index = {name: position for position, name in enumerate(names)}
        edges = []
        for child, parent in zip(SMPL_JOINT_NAMES, SMPL_JOINT_PARENTS):
            if child in index and 0 <= parent < len(SMPL_JOINT_NAMES):
                parent_name = SMPL_JOINT_NAMES[parent]
                if parent_name in index:
                    edges.append((index[child], index[parent_name]))
        return edges

    edges = bone_edges()

    receipt = {
        "applied": bool(selected), "policy": "material_anchored_target_v3",
        "articulationConfidenceSource": confidence_source,
        "articulationReferenceAvailable": True,
        "rootJointName": names[root_index] if 0 <= root_index < len(names) else None,
        "maxRootTranslationMeters": float(bound),
        "rejectedFrameCount": int(len(set(rejected_frames))),
        "buildRejectedFrameCount": int(build_rejections),
        "policies": dict(sorted(policy_counts.items())),
        "sides": {},
    }
    for side in sides:
        if side not in joint_index:
            continue
        applied = vertical_only = stationary = 0
        full_sole_normal_fallback = 0
        maximum_residual = 0.0
        maximum_displacement = 0.0
        maximum_bone_error = 0.0
        maximum_orientation_change = 0.0
        gaps_before, gaps_after = [], []
        indexes = joint_index[side]
        for frame in range(count):
            if frame not in specs[side] or frame not in selected:
                continue
            spec = specs[side][frame]
            if spec["kind"] == "verticalOnly":
                vertical_only += 1
            else:
                stationary += 1
                if (str(spec["episode"].get("regionRole")) == "full_sole"
                        and not spec["fullSoleNormalApplied"]):
                    full_sole_normal_fallback += 1
            applied += 1
            before_pose = points[frame]
            after_pose = out[frame]
            maximum_displacement = max(
                maximum_displacement,
                float(np.linalg.norm(after_pose[indexes["ankle"]]
                                     - before_pose[indexes["ankle"]])))
            maximum_residual = max(
                maximum_residual, float(selected[frame][2]["residuals"].get(side, 0.0)))
            if floor is not None and np.isfinite(float(floor)):
                gaps_before.append(
                    lowest_sole(before_pose[indexes["ankle"]],
                                before_pose[indexes["foot"]], spec["axis"], side)
                    - float(floor))
                gaps_after.append(
                    lowest_sole(after_pose[indexes["ankle"]],
                                after_pose[indexes["foot"]], spec["axis"], side)
                    - float(floor))
            before_direction = _unit_or_none(before_pose[indexes["foot"]]
                                             - before_pose[indexes["ankle"]])
            after_direction = _unit_or_none(after_pose[indexes["foot"]]
                                            - after_pose[indexes["ankle"]])
            if before_direction is not None and after_direction is not None:
                cosine = float(np.clip(np.dot(before_direction, after_direction), -1.0, 1.0))
                maximum_orientation_change = max(
                    maximum_orientation_change, float(np.degrees(np.arccos(cosine))))
            maximum_bone_error = max(maximum_bone_error, max(
                abs(float(np.linalg.norm(after_pose[child] - after_pose[parent]))
                    - float(np.linalg.norm(before_pose[child] - before_pose[parent])))
                for child, parent in edges))
        after_error = np.abs(_knee_flexion_degrees(out, names, side)
                             - reference_flexion[side])
        before_error = np.abs(_knee_flexion_degrees(points, names, side)
                              - reference_flexion[side])
        receipt["sides"][side] = {
            "appliedFrameCount": int(applied),
            "stationaryFrameCount": int(stationary),
            "verticalOnlyFrameCount": int(vertical_only),
            "fullSoleNormalFallbackFrameCount": int(full_sole_normal_fallback),
            "maximumMaterialResidualMeters": float(maximum_residual),
            "maximumAnkleDisplacementMeters": float(maximum_displacement),
            "maximumBoneLengthErrorMeters": float(maximum_bone_error),
            "maximumFootOrientationChangeDegrees": float(maximum_orientation_change),
            "lowestSoleBeforeMeters": (min(gaps_before) if gaps_before else None),
            "lowestSoleAfterMeters": (min(gaps_after) if gaps_after else None),
            "kneeFlexBeforeMaxDegrees": float(before_error.max()),
            "kneeFlexAfterMaxDegrees": float(after_error.max()),
            "kneeFlexAfterMedianDegrees": float(np.median(after_error)),
        }
    receipt["root"] = {
        "rangePerAxisMeters": [[float(offsets[:, axis].min()),
                                float(offsets[:, axis].max())] for axis in range(3)],
        "maxNormMeters": float(np.linalg.norm(offsets, axis=1).max()),
        "seamDeltaMeters": (float(np.linalg.norm(offsets[0] - offsets[-1]))
                            if count > 1 else 0.0),
        "maxOneFrameStepMeters": (float(np.linalg.norm(np.diff(offsets, axis=0), axis=1).max())
                                  if count > 1 else 0.0),
        "activeFrames": int(active.sum()),
    }
    return out, receipt
