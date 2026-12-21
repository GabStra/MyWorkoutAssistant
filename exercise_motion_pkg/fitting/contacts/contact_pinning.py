"""Deterministic foot-chain pinning for source-confirmed stationary contacts.

The whole-body contact translation correction removes common drift, but a
planted foot can still slide relative to the body because the residual error
lives in the limb, not the root. This module pins the leg chain of a
source-confirmed stationary contact to its anchor with closed-form two-bone
IK: bone lengths are preserved exactly, the hip stays where the reconstruction
put it, and the knee keeps its own bend plane. Only source-confirmed
stationary intervals that still exceed the planted-foot slide threshold after
the translation correction are touched, so genuine travel is never frozen.
Final validation gates still judge the result; nothing here is accepted on
trust.
"""

from __future__ import annotations

import math
import statistics
from typing import Any, Callable

import numpy as np

from exercise_motion_pkg.leg_geometry import HEEL_BEHIND_ANKLE_RATIO

LEG_CHAIN_JOINTS = {
    "left": ("left_hip", "left_knee", "left_ankle", "left_foot"),
    "right": ("right_hip", "right_knee", "right_ankle", "right_foot"),
}

# Correction ramps over this many seconds at each interval boundary so the
# limb travels to its anchor instead of teleporting (velocity/angle spikes).
PINNING_BLEND_SECONDS = 0.25

# Shifts at or below this height are already inside the rendered floor plane
# tolerance; re-solving the leg chain for them would only add noise.
SUPPORT_SURFACE_ANCHOR_EPSILON = 0.0005

# Two *resolved* grounded sides whose sole requirements differ by more than
# this are a genuine evidence conflict. The stage anchors the better-covered
# side instead of bending both knees to force both soles onto one plane.
SUPPORT_SURFACE_ANCHOR_CONFLICT_METERS = 0.003


def _smooth_taper(step: int, span: int) -> float:
    """Cosine taper with zero slope at the contact boundary.

    A linear ramp has a finite derivative jump at a contact edge. On a loop
    that edge can sit inside the measured seam tangent, so the ramp itself
    becomes a velocity discontinuity. A raised-cosine taper starts and ends
    with zero slope, which carries the correction into neighbouring frames
    without inventing a tangent mismatch.
    """
    if span <= 0 or step <= 0:
        return 0.0
    if step >= span:
        return 0.0
    return 0.5 * (1.0 + math.cos(math.pi * step / span))


def _chain_range_ratio(points: list[list[float]], body_span: float) -> float:
    if not points or body_span <= 1e-9:
        return 0.0
    axis_ranges = [
        max(point[axis] for point in points) - min(point[axis] for point in points)
        for axis in range(3)
    ]
    return math.sqrt(sum(value * value for value in axis_ranges)) / body_span


def _payload_fps(frames: list[dict[str, Any]]) -> float:
    times = [
        float(frame.get("timeSec")) for frame in frames
        if isinstance(frame.get("timeSec"), (int, float))
    ]
    steps = [b - a for a, b in zip(times, times[1:]) if b > a]
    if not steps:
        return 30.0
    return 1.0 / statistics.median(steps)


def _solve_leg_chain(
    hip: list[float],
    knee: list[float],
    ankle: list[float],
    ankle_target: list[float],
) -> tuple[list[float], list[float]] | None:
    """Closed-form two-bone IK returning new knee/ankle positions.

    Preserves both bone lengths exactly and keeps the knee in its current
    bend plane. The target is clamped to the reachable annulus when the leg
    cannot reach it, so the correction degrades gracefully instead of
    stretching bones.
    """
    l1 = math.dist(hip, knee)
    l2 = math.dist(knee, ankle)
    if l1 <= 1e-9 or l2 <= 1e-9:
        return None
    distance = math.dist(hip, ankle_target)
    max_reach = l1 + l2 - 1e-9
    min_reach = abs(l1 - l2) + 1e-9
    if distance <= 1e-9 or distance > max_reach or distance < min_reach:
        clamped = min(max(distance, min_reach), max_reach)
        scale = clamped / distance
        ankle_target = [
            hip[i] + (ankle_target[i] - hip[i]) * scale for i in range(3)
        ]
        distance = clamped
    axis = [(ankle_target[i] - hip[i]) / distance for i in range(3)]
    a = (l1 * l1 - l2 * l2 + distance * distance) / (2 * distance)
    height_sq = max(0.0, l1 * l1 - a * a)
    height = math.sqrt(height_sq)
    # Bend plane pole: keep the current knee's offset from the hip-axis line.
    knee_offset = [knee[i] - hip[i] for i in range(3)]
    along = sum(knee_offset[i] * axis[i] for i in range(3))
    pole = [knee_offset[i] - along * axis[i] for i in range(3)]
    pole_length = math.sqrt(sum(value * value for value in pole))
    if pole_length <= 1e-9:
        # Straight leg: pick any axis perpendicular to the hip->target line
        # via a cross product with the least-aligned world axis.
        world = min(((0.0, 0.0, 1.0), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0)),
                    key=lambda candidate: abs(sum(a * b for a, b in zip(axis, candidate))))
        pole = [
            axis[(i + 1) % 3] * world[(i + 2) % 3]
            - axis[(i + 2) % 3] * world[(i + 1) % 3]
            for i in range(3)
        ]
        pole_length = math.sqrt(sum(value * value for value in pole))
        if pole_length <= 1e-9:
            return None
    pole = [value / pole_length for value in pole]
    new_knee = [hip[i] + a * axis[i] + height * pole[i] for i in range(3)]
    return new_knee, list(ankle_target)


def pin_stationary_contact_chains(
    frames: list[dict[str, Any]],
    intervals: list[dict[str, Any]],
    *,
    body_span: float,
    slide_threshold_ratio: float,
    joint_names: list[str] | tuple[str, ...] | None = None,
    support_plane_y: float | None = None,
    floor_threshold_ratio: float = 0.06,
    cyclic: bool = False,
    material_contact_point: Callable[[int, str], list[float] | None] | None = None,
) -> dict[str, Any]:
    """Pin still-sliding or floating source-confirmed feet to their anchors.

    ``frames`` are export-payload frames (mutated in place) after the
    whole-body translation correction. ``intervals`` are stationary contact
    intervals with ``startFrame``/``endFrame``/``anchor``/``evaluatedJointName``
    as produced by the contact correction. Heel-only intervals evaluate the
    shoe's derived heel point, so the ankle solves for the heel target while
    the toe keeps its freedom to rise. When ``support_plane_y`` is known,
    an anchor whose contact floats above or sinks below the plane is projected
    onto it, mirroring the stationarity gate's floor check. Intervals marked
    ``contactPointKind == "material_toe"`` (toe-only observed foot patches) are
    judged and pinned on the rendered shoe-toe marker that the gate evaluates,
    resolved per frame through ``material_contact_point(frame_index, side)``;
    the marker is a rigid function of the foot bone, so the whole foot is
    translated and its pitch is preserved. Returns a
    per-joint report for the correction metrics; frames without a full leg
    chain are left untouched.
    """
    report: dict[str, Any] = {}
    if body_span <= 1e-9 or not frames:
        return {"applied": False, "reason": "body_span_unavailable", "joints": {}}
    known_names = set(joint_names) if joint_names is not None else (
        set().union(*(set(frame.get("joints", {})) for frame in frames[:1]))
    )
    cyclic_owner: dict[str, list[int]] = {}
    if cyclic:
        # A looping limb can have contact episodes on both sides of the seam.
        # Applying each episode's own ramp to the same swing frame superposes
        # two different anchors there and the sum does not converge across the
        # wrap. Assign each frame to its nearest same-joint episode instead, so
        # exactly one anchor owns every corrected sample.
        count = len(frames)
        intervals_by_joint: dict[str, list[tuple[int, int, int]]] = {}
        for interval_index, interval in enumerate(intervals):
            joint_name = str(
                interval.get("evaluatedJointName") or interval.get("jointName") or "")
            if not joint_name.endswith(("_foot", "_ankle", "_heel")):
                continue
            try:
                start = int(interval["startFrame"])
                end = int(interval["endFrame"])
            except (KeyError, TypeError, ValueError):
                continue
            intervals_by_joint.setdefault(joint_name, []).append(
                (interval_index, start, end)
            )
        for joint_name, episodes in intervals_by_joint.items():
            owners = [0] * count
            for frame_index in range(count):
                best_distance = None
                best_owner = episodes[0][0]
                for interval_index, start, end in episodes:
                    if start <= frame_index <= end:
                        distance = 0
                    else:
                        distance = min(
                            (start - frame_index) % count,
                            (frame_index - end) % count,
                        )
                    if best_distance is None or distance < best_distance:
                        best_distance = distance
                        best_owner = interval_index
                owners[frame_index] = best_owner
            cyclic_owner[joint_name] = owners
    for interval_index, interval in enumerate(intervals):
        joint_name = str(
            interval.get("evaluatedJointName") or interval.get("jointName") or "")
        if not joint_name.endswith(("_foot", "_ankle", "_heel")):
            continue
        side = joint_name.split("_", 1)[0]
        chain = LEG_CHAIN_JOINTS.get(side)
        if not chain or not all(name in known_names for name in chain):
            continue
        start = int(interval["startFrame"])
        end = int(interval["endFrame"])
        anchor = interval.get("anchor")
        if not isinstance(anchor, (list, tuple)) or len(anchor) != 3:
            continue
        anchor = [float(anchor[i]) for i in range(3)]
        frame_index_by_id = {id(frame): index for index, frame in enumerate(frames)}
        interval_frames = [
            frame for frame in frames[start : end + 1]
            if isinstance(frame.get("joints"), dict)
            and all(name in frame["joints"] for name in chain)
        ]
        if len(interval_frames) < 3:
            report.setdefault(joint_name, []).append(
                {"applied": False, "reason": "insufficient_samples"})
            continue

        use_material_toe = (
            interval.get("contactPointKind") == "material_toe"
            and material_contact_point is not None
        )

        def _contact_point(frame: dict[str, Any]) -> list[float] | None:
            # Heel-only contacts evaluate the derived heel point; the other
            # contact joints are payload joints at the end of the leg chain.
            joints = frame["joints"]
            if use_material_toe:
                marker = material_contact_point(frame_index_by_id[id(frame)], side)
                return None if marker is None else [float(value) for value in marker]
            if joint_name.endswith("_heel"):
                ankle, foot = joints[chain[2]], joints[chain[3]]
                return [
                    ankle[axis] - HEEL_BEHIND_ANKLE_RATIO * (foot[axis] - ankle[axis])
                    for axis in range(3)
                ]
            contact_joint = chain[3] if joint_name.endswith("_foot") else chain[2]
            point = joints[contact_joint]
            return [float(point[i]) for i in range(3)]

        before_points = [_contact_point(frame) for frame in interval_frames]
        if any(point is None for point in before_points):
            report.setdefault(joint_name, []).append(
                {"applied": False, "reason": "material_contact_point_unavailable"})
            continue
        before_ratio = _chain_range_ratio(before_points, body_span)
        # ``verticalOnly`` means the source proved the contact rests at a
        # stable height but never resolved its horizontal position (e.g.
        # worldHeightResolved=false toe observations). Horizontal travel in
        # those samples is genuine motion, not drift, so judge stationarity
        # on the vertical axis alone and never freeze the observed path.
        vertical_only = interval.get("verticalOnly") is True
        stationarity_ratio = before_ratio
        if vertical_only:
            vertical_range = (
                max(point[1] for point in before_points)
                - min(point[1] for point in before_points)
            )
            stationarity_ratio = vertical_range / body_span
        interval_slide_threshold = slide_threshold_ratio
        configured_threshold = interval.get("slideThresholdRatio")
        if isinstance(configured_threshold, (int, float)) and math.isfinite(float(configured_threshold)):
            interval_slide_threshold = max(0.0, float(configured_threshold))
        floor_error_ratio = None
        if (
            support_plane_y is not None
            and interval.get("isObservedGroundContact") is not False
            # ``worldHeightResolved is False`` means the source never resolved
            # this contact's world height. Snapping it onto the support plane
            # would invent the very quantity the producer reported as unknown,
            # so keep the observed median height and only repair the range.
            and interval.get("worldHeightResolved") is not False
        ):
            median_y = statistics.median(point[1] for point in before_points)
            floor_error_ratio = abs(median_y - support_plane_y) / body_span
            if floor_error_ratio > floor_threshold_ratio:
                # The source confirms this contact rests on the support plane;
                # anchor it there rather than at its floating observed height.
                anchor = [anchor[0], float(support_plane_y), anchor[2]]
        if (
            stationarity_ratio <= interval_slide_threshold
            and (floor_error_ratio is None or floor_error_ratio <= floor_threshold_ratio)
        ):
            report.setdefault(joint_name, []).append({
                "applied": False,
                "reason": "already_stationary",
                "rangeRatio": round(stationarity_ratio, 4),
                "slideThresholdRatio": round(interval_slide_threshold, 6),
                "floorErrorBodyRatio": (
                    round(floor_error_ratio, 4) if floor_error_ratio is not None else None
                ),
            })
            continue
        corrected_count = 0
        fps = _payload_fps(frames)
        count = len(frames)
        blend_frames = max(1, int(round(PINNING_BLEND_SECONDS * fps)))
        # Extend the correction window past the interval: the confirmed
        # contact frames are pinned exactly, and the transition to/from the
        # original trajectory happens in the neighboring non-contact frames
        # so the limb travels to the anchor instead of teleporting.
        #
        # A looping clip has no start or end: the frames just before the
        # interval are the same neighbours as the frames just after it once the
        # seam wraps. Blend over a circular window so a contact interval that
        # touches the loop boundary is not ramped from zero on one side and at
        # full strength on the other (which would tear the seam open). When the
        # interval nearly fills the clip the two blend windows meet in the
        # remaining gap; take the stronger ramp per frame so neither side
        # weakens a confirmed contact sample.
        if cyclic and count > 1 and end - start + 1 < count:
            span = min(blend_frames, max(0, count - (end - start + 1) - 1))
            weights_by_frame: dict[int, float] = {}
            if span > 0:
                window_start = start - span
                window_end = end + span
                for offset in range(window_start, window_end + 1):
                    if start <= offset <= end:
                        weight = 1.0
                    elif offset < start:
                        weight = _smooth_taper(start - offset, span + 1)
                    else:
                        weight = _smooth_taper(offset - end, span + 1)
                    frame_index = offset % count
                    weight = min(1.0, max(0.0, weight))
                    if weight > weights_by_frame.get(frame_index, 0.0):
                        weights_by_frame[frame_index] = weight
            else:
                for offset in range(start, end + 1):
                    weights_by_frame[offset % count] = 1.0
            correction_window = sorted(weights_by_frame.items())
        else:
            window_start = max(0, start - blend_frames)
            window_end = min(count - 1, end + blend_frames)
            correction_window = []
            for frame_index in range(window_start, window_end + 1):
                if start <= frame_index <= end:
                    weight = 1.0
                elif frame_index < start:
                    weight = (frame_index - window_start + 1) / max(
                        1, start - window_start)
                else:
                    weight = (window_end - frame_index + 1) / max(
                        1, window_end - end)
                correction_window.append((frame_index, weight))
        for frame_index, weight in correction_window:
            if cyclic:
                owners = cyclic_owner.get(joint_name)
                if owners is not None and owners[frame_index] != interval_index:
                    continue
            frame = frames[frame_index]
            if not (
                isinstance(frame.get("joints"), dict)
                and all(name in frame["joints"] for name in chain)
            ):
                continue
            joints = frame["joints"]
            hip = [float(value) for value in joints[chain[0]]]
            knee = [float(value) for value in joints[chain[1]]]
            ankle = [float(value) for value in joints[chain[2]]]
            foot = [float(value) for value in joints[chain[3]]]
            # Keep the ankle->foot direction; pin the contact point exactly,
            # ramped at the boundaries so the limb travels instead of jumps.
            foot_offset = [foot[i] - ankle[i] for i in range(3)]
            contact_point = _contact_point(frame)
            if contact_point is None:
                continue
            target = [
                # For a vertical-only contact the source never confirmed the
                # horizontal anchor, so leave x/z at the observed position and
                # correct only the vertical axis. Full 3D contacts are unchanged.
                contact_point[i] + (
                    0.0 if vertical_only and i != 1
                    else weight * (anchor[i] - contact_point[i])
                )
                for i in range(3)
            ]
            if use_material_toe:
                # The marker rides rigidly on the foot bone: translate the
                # ankle by the marker's own correction and keep the pitch.
                ankle_target = [ankle[i] + target[i] - contact_point[i] for i in range(3)]
            elif joint_name.endswith("_foot"):
                ankle_target = [target[i] - foot_offset[i] for i in range(3)]
            elif joint_name.endswith("_heel"):
                # Place the derived heel at the target: heel = ankle -
                # ratio*(foot - ankle) and foot moves with the ankle, so the
                # ankle target picks up ratio * foot_offset.
                ankle_target = [
                    target[i] + HEEL_BEHIND_ANKLE_RATIO * foot_offset[i]
                    for i in range(3)
                ]
            else:
                ankle_target = target
            solved = _solve_leg_chain(hip, knee, ankle, ankle_target)
            if solved is None:
                continue
            new_knee, new_ankle = solved
            new_foot = [new_ankle[i] + foot_offset[i] for i in range(3)]
            joints[chain[1]] = new_knee
            joints[chain[2]] = new_ankle
            joints[chain[3]] = new_foot
            corrected_count += 1
        after_points = [_contact_point(frame) for frame in interval_frames]
        if any(point is None for point in after_points):
            report.setdefault(joint_name, []).append(
                {"applied": False, "reason": "material_contact_point_unavailable"})
            continue
        after_ratio = _chain_range_ratio(after_points, body_span)
        after_stationarity_ratio = after_ratio
        if vertical_only:
            after_vertical_range = (
                max(point[1] for point in after_points)
                - min(point[1] for point in after_points)
            )
            after_stationarity_ratio = after_vertical_range / body_span
        after_floor_error_ratio = None
        if support_plane_y is not None:
            after_median_y = statistics.median(point[1] for point in after_points)
            after_floor_error_ratio = abs(after_median_y - support_plane_y) / body_span
        # Compare the same stationarity definition that armed the correction:
        # a vertical-only contact proved only its height, so its horizontal
        # travel must not be scored as failure to improve.
        range_improved = after_stationarity_ratio < stationarity_ratio - 1e-9
        floor_improved = (
            floor_error_ratio is not None
            and after_floor_error_ratio is not None
            and after_floor_error_ratio < floor_error_ratio - 1e-9
        )
        # A pin that moved frames but did not improve either the measured
        # contact range or its floor error is not a successful correction.
        # Report that honestly so the caller cannot claim a fix from movement
        # alone (observed: a full-clip pin moved 61 frames while the contact
        # error grew).
        applied = corrected_count > 0 and (range_improved or floor_improved)
        # ``applied`` means the limb moved and some measured error improved; it
        # is not proof that the contact now passes the stationarity gate.
        # Report the post-correction stationarity against the same threshold
        # explicitly so a still-sliding pin is never presented as validated.
        stationarity_threshold_met = (
            after_stationarity_ratio <= interval_slide_threshold + 1e-12
        )
        report.setdefault(joint_name, []).append({
            "applied": applied,
            "appliedSemantics": "moved_and_measured_improved",
            "correctedFrameCount": corrected_count,
            "startFrame": start,
            "endFrame": end,
            "verticalOnly": vertical_only,
            "rangeRatioBefore": round(before_ratio, 4),
            "rangeRatioAfter": round(after_ratio, 6),
            "stationarityRatioBefore": round(stationarity_ratio, 6),
            "stationarityRatioAfter": round(after_stationarity_ratio, 6),
            "stationarityThresholdMet": stationarity_threshold_met,
            "slideThresholdRatio": round(interval_slide_threshold, 6),
            "floorErrorBodyRatioBefore": (
                round(floor_error_ratio, 4) if floor_error_ratio is not None else None
            ),
            "floorErrorBodyRatioAfter": (
                round(after_floor_error_ratio, 4)
                if after_floor_error_ratio is not None else None
            ),
            "reason": None if applied else "no_measurable_improvement",
        })
    return {
        "applied": any(
            entry.get("applied")
            for entries in report.values()
            for entry in entries
        ),
        "joints": report,
    }


def apply_surface_support_anchor(payload: dict[str, Any]) -> dict[str, Any]:
    """Anchor observed-ground shoe surfaces onto the rendered floor plane.

    Joint-level support planes cannot own surface height: the joint-to-sole
    offset differs per side and varies through the clip with articulation,
    so any fixed plane trades visible sole float for sole penetration. The
    source evidence knows which frames each foot actually rests on the
    supported surface; on exactly those frames this stage lowers or raises
    the production material shoe until its lowest sole vertex sits on
    ``renderFloorY`` - the same geometry the playback floor validator
    evaluates.

    The grounded sole height is the body's height, not a leg's articulation.
    Solving the common component with per-leg IK forces the knee to extend
    or collapse to reach a target the hip height already fixed (measured on
    the woodchopper loop: 36.6 deg of left-knee change that the physical gate
    rejects). This stage therefore applies the common vertical shift to the
    whole body, which preserves every joint angle, and then solves only the
    small left/right differential with the existing bone-preserving leg-chain
    IK. Non-support frames carry the shift through a raised-cosine ramp
    (cyclically when the payload loops); a swing leg that would cross the
    floor penetration limit is lifted by its own chain, again preserving bone
    lengths and the ankle->foot vector. Nothing is accepted on trust: the
    caller's floor/contact gates still judge the result.
    """
    frames = payload.get("frames")
    names = payload.get("jointNames")
    floor_y = payload.get("renderFloorY")
    if not isinstance(frames, list) or not frames or not isinstance(names, list) \
            or not names or floor_y is None:
        return {"applied": False, "reason": "floor_or_frames_unavailable"}
    if not all(
            isinstance(frame.get("joints"), dict) and all(n in frame["joints"] for n in names)
            for frame in frames):
        return {"applied": False, "reason": "joint_track_incomplete"}
    from exercise_motion_pkg.support_contacts import motion_space_support_evidence, observed_ground_contact_mask
    from exercise_motion_pkg.shoe_geometry import _sample_material_foot_geometry, foot_scale_from_pose, shoe_vertices

    from exercise_motion_pkg.kinematic_policy import PLAYBACK_FLOOR_LIMIT_METERS

    count = len(frames)
    floor_y = float(floor_y)
    points = np.asarray(
        [[frame["joints"][name] for name in names] for frame in frames], dtype=float)
    cursors = np.arange(count, dtype=float)
    cyclic = bool((payload.get("loop") or {}).get("enabled"))
    rig = payload.get("fixedRig")
    side_axes = None
    if (isinstance(rig, dict)
            and (rig.get("contactFootTracks") or {}).get("version") == 2):
        from exercise_motion_pkg.rig_sampling import _native_sampling_rig, sample_rig

        _, side_axes = sample_rig(
            _native_sampling_rig(payload), cursors, wrap=cyclic,
            return_side_axes=True)
    geometry = _sample_material_foot_geometry(
        payload, cursors, points, side_axes_override=side_axes)
    evidence = motion_space_support_evidence(payload)
    ground = observed_ground_contact_mask(evidence, names, count)
    # Resolved contacts only: their world height was measured by the producer.
    resolved_ground = observed_ground_contact_mask(
        evidence, names, count, require_resolved=True)
    pitches = payload.get("footRestPitchRadians") or {}
    scale = foot_scale_from_pose(points[0], names)
    blend_frames = max(1, int(round(PINNING_BLEND_SECONDS * _payload_fps(frames))))

    required: dict[str, np.ndarray] = {}
    grounded: dict[str, np.ndarray] = {}
    lowest_before: dict[str, np.ndarray] = {}
    for side in ("left", "right"):
        chain = LEG_CHAIN_JOINTS.get(side)
        if side not in geometry or chain is None or not all(n in names for n in chain):
            continue
        toe_index = names.index(f"{side}_foot")
        ankle_index = names.index(f"{side}_ankle")
        vertices = shoe_vertices(
            points[:, ankle_index], points[:, toe_index], geometry[side]["lateral"],
            (float(pitches[side]) if side in pitches else None), scale,
            orientation=geometry[side]["orientation"],
            native_geometry=geometry[side].get("nativeGeometry"))
        lowest = vertices[:, :, 1].min(axis=1)
        lowest_before[side] = lowest
        required[side] = floor_y - lowest
        grounded[side] = ground[:, toe_index].astype(bool)
    if not required:
        return {"applied": False, "reason": "no_observed_ground_support", "sides": {}}

    # Resolved vs unresolved grounding is a provenance distinction, not a
    # confidence knob: an ankle-height-only fallback proves that a foot is
    # present and stationary, never that it rests at a known world height. Only
    # resolved contacts may own the body height. Frames with unresolved-only
    # grounding keep their observed height (carried by the constant scene gauge
    # below) and are never individually floored.
    resolved_masks = {}
    unresolved_masks = {}
    resolved_any = np.zeros(count, dtype=bool)
    unresolved_any = np.zeros(count, dtype=bool)
    for side in required:
        toe_index = names.index(f"{side}_foot")
        resolved_masks[side] = resolved_ground[:, toe_index].astype(bool)
        unresolved_masks[side] = (
            ground[:, toe_index].astype(bool) & ~resolved_masks[side]
        )
        resolved_any |= resolved_masks[side]
        unresolved_any |= unresolved_masks[side]
    if not np.any(resolved_any):
        # No resolved world height exists. Do not invent one from the unresolved
        # fallback; report the stage as unverified scene placement instead.
        return {
            "applied": False,
            "reason": "no_observed_ground_support",
            "resolvedGroundedFrames": 0,
            "unresolvedGroundedFrames": int(unresolved_any.sum()),
            "sides": {},
        }

    # Body height from resolved sides. A single side is exact; two agreeing
    # sides take the midpoint; two conflicting sides are a real evidence
    # conflict resolved in favour of the better-covered side rather than by
    # bending both knees.
    raw_shift = np.zeros(count)
    conflict_frames: list[int] = []
    for frame_index in range(count):
        values = [
            float(required[side][frame_index])
            for side in required if resolved_masks[side][frame_index]
        ]
        if not values:
            continue
        if len(values) == 1:
            raw_shift[frame_index] = values[0]
            continue
        if max(values) - min(values) > SUPPORT_SURFACE_ANCHOR_CONFLICT_METERS:
            primary = max(
                (side for side in required if resolved_masks[side][frame_index]),
                key=lambda side: int(resolved_masks[side].sum()),
            )
            raw_shift[frame_index] = float(required[primary][frame_index])
            conflict_frames.append(frame_index)
        else:
            raw_shift[frame_index] = 0.5 * (min(values) + max(values))

    # The median resolved requirement is a scene-level (constant) gauge. Applying
    # it to every frame is a rigid vertical translation: it grounds the body
    # without changing any joint angle and lets the whole clip move together,
    # so it is representable by the fixed rig's root track. The small per-frame
    # residual is likewise a whole-body shift (never limb IK), so the source's
    # vertical articulation is preserved and the rig stays exact.
    gauge = float(np.median(raw_shift[resolved_any]))
    residual = np.zeros(count)
    residual[resolved_any] = raw_shift[resolved_any] - gauge
    weights = resolved_any.astype(float)
    # Carry the residual into the adjacent non-support frames, tapered over the
    # blend window (cyclically when looping), so the body ramps instead of
    # stepping at the contact edge. A loop has no first/last frame, so the taper
    # wraps across the seam.
    for frame_index in range(count):
        if resolved_any[frame_index]:
            continue
        contributions: list[tuple[float, float]] = []
        for direction in (-1, 1):
            for step in range(1, blend_frames + 1):
                neighbor = frame_index + direction * step
                if cyclic:
                    neighbor %= count
                elif not 0 <= neighbor < count:
                    break
                if not resolved_any[neighbor]:
                    continue
                contributions.append(
                    (_smooth_taper(step, blend_frames + 1), float(residual[neighbor]))
                )
                break
        if not contributions:
            continue
        total_weight = sum(weight for weight, _ in contributions)
        if total_weight <= 0.0:
            continue
        weights[frame_index] = max(weight for weight, _ in contributions)
        residual[frame_index] = sum(
            weight * shift for weight, shift in contributions
        ) / total_weight
    if cyclic and count > 1:
        # A loop has no first or last support sample: frame 0 and the last frame
        # are adjacent phases. Level a sub-tolerance residual difference so the
        # taper does not create a wrap velocity; leave a real conflict visible.
        seam_delta = float(residual[0] - residual[-1])
        if abs(seam_delta) <= 0.005:
            seam_shift = 0.5 * (float(residual[0]) + float(residual[-1]))
            residual[0] = seam_shift
            residual[-1] = seam_shift
            seam_weight = max(float(weights[0]), float(weights[-1]))
            weights[0] = seam_weight
            weights[-1] = seam_weight

    applied_shift = gauge + residual * weights
    body_shift_frames = 0
    max_abs_body_shift = 0.0
    for frame_index in range(count):
        shift = float(applied_shift[frame_index])
        if abs(shift) <= SUPPORT_SURFACE_ANCHOR_EPSILON:
            continue
        joints = frames[frame_index]["joints"]
        for joint_name in names:
            joints[joint_name][1] = float(joints[joint_name][1]) + shift
        root_translation = frames[frame_index].get("rootTranslationApplied")
        if isinstance(root_translation, list) and len(root_translation) == 3:
            frames[frame_index]["rootTranslationApplied"] = [
                float(root_translation[0]),
                float(root_translation[1]) + shift,
                float(root_translation[2]),
            ]
        body_shift_frames += 1
        max_abs_body_shift = max(max_abs_body_shift, abs(shift))

    report: dict[str, Any] = {
        "applied": body_shift_frames > 0,
        "bodyShiftFrames": body_shift_frames,
        "maxAbsBodyShiftMeters": round(max_abs_body_shift, 6),
        "sceneGaugeMeters": round(gauge, 6),
        "maxAbsResidualShiftMeters": round(
            float(np.max(np.abs(residual * weights), initial=0.0)), 6
        ),
        "resolvedGroundedFrames": int(resolved_any.sum()),
        "unresolvedGroundedFrames": int(unresolved_any.sum()),
        "conflictingGroundedFrames": conflict_frames,
        "authority": "resolved_ground_contacts_only",
        "placementVerified": bool(
            np.any(resolved_any) and int(unresolved_any.sum()) == 0
        ),
        "sides": {},
    }
    # Keep a full no-op deadband of headroom inside the playback floor limit.
    # A swing sole lifted only to ``limit - epsilon`` can still breach the limit
    # when the residual lift (or lowering) falls under the deadband and is
    # skipped, so nudge the allowed penetration down by two deadbands. The
    # clamped extent is still a fraction of a millimetre, invisible in playback,
    # but no skipped micro-shift can now cross the hard floor limit.
    floor_clearance_target = floor_y - max(
        0.0,
        float(PLAYBACK_FLOOR_LIMIT_METERS) - 2.0 * SUPPORT_SURFACE_ANCHOR_EPSILON,
    )
    for side in required:
        chain = LEG_CHAIN_JOINTS.get(side)
        if chain is None:
            continue
        moved = 0
        max_abs_leg_shift = 0.0
        max_clearance_lift = 0.0
        for frame_index in range(count):
            joints = frames[frame_index]["joints"]
            target_shift = 0.0
            if resolved_masks[side][frame_index]:
                # The body gauge already carries this sole to the plane; a
                # residual conflict side is deliberately left off-planar rather
                # than absorbed by knee IK.
                continue
            # A swing or unresolved foot follows the body height. Lift it only
            # when that would cross the playback floor penetration limit; this
            # prevents penetration, it never invents a support height.
            lowest_after = float(lowest_before[side][frame_index]) + float(
                applied_shift[frame_index])
            target_shift = floor_clearance_target - lowest_after
            if target_shift <= 0.0:
                continue
            max_clearance_lift = max(max_clearance_lift, target_shift)
            if abs(target_shift) <= SUPPORT_SURFACE_ANCHOR_EPSILON:
                continue
            hip = [float(value) for value in joints[chain[0]]]
            knee = [float(value) for value in joints[chain[1]]]
            ankle = [float(value) for value in joints[chain[2]]]
            foot = [float(value) for value in joints[chain[3]]]
            foot_offset = [foot[axis] - ankle[axis] for axis in range(3)]
            solved = _solve_leg_chain(
                hip, knee, ankle, [ankle[0], ankle[1] + target_shift, ankle[2]])
            if solved is None:
                continue
            new_knee, new_ankle = solved
            joints[chain[1]] = new_knee
            joints[chain[2]] = new_ankle
            joints[chain[3]] = [
                new_ankle[axis] + foot_offset[axis] for axis in range(3)
            ]
            moved += 1
            max_abs_leg_shift = max(max_abs_leg_shift, abs(target_shift))
        report["sides"][side] = {
            "groundedFrames": int(grounded[side].sum()),
            "resolvedGroundedFrames": int(resolved_masks[side].sum()),
            "unresolvedGroundedFrames": int(unresolved_masks[side].sum()),
            "blendFrames": blend_frames,
            "movedFrames": int(np.count_nonzero(
                np.abs(applied_shift) > SUPPORT_SURFACE_ANCHOR_EPSILON)),
            "legCorrectedFrames": moved,
            "maxAbsLegShiftMeters": round(max_abs_leg_shift, 6),
            "maxSwingClearanceLiftMeters": round(max_clearance_lift, 6),
        }
    return report
