"""Measure source-confirmed stationarity on the original contact clock."""
from __future__ import annotations

import copy
import math
import statistics
from typing import Any

from ...contracts.measurement_values import dedupe_text, is_point3, parse_optional_float, parse_optional_int
from .contact_exposures import is_stationary_contact
from ..anatomy.leg_geometry import HEEL_BEHIND_ANKLE_RATIO
from .pose_support import (
    DETERMINISTIC_SUPPORT_MIN_SAMPLE_COUNT, SOURCE_POSE_CONTACT_LOCAL_RANGE_RATIO_THRESHOLD,
    SOURCE_POSE_SUPPORT_STATIONARY_CHUNK_RANGE_RATIO_THRESHOLD,
    SOURCE_POSE_SUPPORT_STATIONARY_ENDPOINT_RATIO_THRESHOLD,
)


def point3_to_float_list(point: Any) -> list[float]:
    return [float(point[0]), float(point[1]), float(point[2])]


def body_span_for_points(points: list[list[float]]) -> float:
    axis_ranges = [
        max(point[axis] for point in points) - min(point[axis] for point in points)
        for axis in range(3)
    ]
    return math.sqrt(sum(axis_range * axis_range for axis_range in axis_ranges))


# A full-sole ground contact that never lifts can still be classified
# "unknown" by the image-space patch tracker when perspective inflates its
# anchor spread past the per-foot threshold (measured: a foot planted within
# 2.1cm in world space produced a 0.013 spread against a 0.005 floor). The
# registered source pose reference observes that same joint independently in
# world space; when it confirms the joint stays within the established
# endpoint-displacement body ratio across the episode, the episode is
# stationary for anchoring. A sliding foot fails this check because the
# reference sees it travel.
SOURCE_REFERENCE_STATIONARITY_BODY_RATIO = SOURCE_POSE_SUPPORT_STATIONARY_ENDPOINT_RATIO_THRESHOLD
SOURCE_REFERENCE_CONTIGUOUS_GAP_RATIO = 0.10
SOURCE_CONFIRMED_SUPPORT_OUTPUT_SOURCE_MULTIPLIER = 1.5
SOURCE_CONFIRMED_SUPPORT_OUTPUT_SOURCE_MARGIN_RATIO = 0.01


def motion_frames_from_export_payload(export_payload: dict[str, Any]) -> list[dict[str, Any]]:
    frames_value = export_payload.get("frames")
    if not isinstance(frames_value, list):
        return []
    frames = [
        frame
        for frame in frames_value
        if isinstance(frame, dict) and not bool(frame.get("syntheticLoopBridge"))
    ]
    if frames:
        return frames
    return [frame for frame in frames_value if isinstance(frame, dict)]


def _reference_confirms_stationary_ankle(
    source_pose_reference: dict[str, Any] | None,
    joint_name: str,
    start_ratio: float,
    end_ratio: float,
) -> bool:
    """True when the source pose reference shows the joint staying planted.

    The reference and the episode live in the same source-window fraction
    space, so no time remapping is needed. Displacement is measured against
    the reference's own body scale so image/world coordinate conventions do
    not matter.
    """
    if not isinstance(source_pose_reference, dict):
        return False
    pose = source_pose_reference.get("pose") or source_pose_reference
    frames = pose.get("frames") or []
    if len(frames) < 3:
        return False
    ankle_name = joint_name.removesuffix("_foot") + "_ankle"
    scale_joints = [
        name for name in ("left_ankle", "right_ankle", "left_knee", "right_knee",
                          "left_hip", "right_hip", "left_shoulder", "right_shoulder")
        if name in frames[0].get("joints", {})
    ]
    if ankle_name not in frames[0].get("joints", {}) or len(scale_joints) < 2:
        return False
    start_index = max(0, round(start_ratio * (len(frames) - 1)))
    end_index = min(len(frames) - 1, round(end_ratio * (len(frames) - 1)))
    samples = []
    scales = []
    for frame in frames[start_index:end_index + 1]:
        joints = frame.get("joints") or {}
        point = joints.get(ankle_name)
        if not is_point3(point):
            continue
        samples.append([float(value) for value in point[:3]])
        available = [joints[name] for name in scale_joints if is_point3(joints.get(name))]
        if len(available) >= 2:
            pairwise = [
                math.dist(
                    [float(value) for value in available[i][:3]],
                    [float(value) for value in available[j][:3]],
                )
                for i in range(len(available)) for j in range(i + 1, len(available))
            ]
            scales.append(max(pairwise))
    if len(samples) < 3 or not scales:
        return False
    scale = statistics.median(scales)
    if scale <= 1e-6:
        return False
    origin = samples[0]
    return max(math.dist(point, origin) for point in samples) / scale <= SOURCE_REFERENCE_STATIONARITY_BODY_RATIO


def _source_foot_patch_state_track(
    source_support_evidence: dict[str, Any] | None,
    joint_name: str,
    frame_count: int,
) -> tuple[list[str], list[int]] | None:
    """Map observed foot-patch states and release epochs onto motion frames."""
    if frame_count <= 0:
        return None
    side = str(joint_name).split("_", 1)[0]
    if side not in {"left", "right"} or not str(joint_name).endswith(
        ("_foot", "_ankle", "_heel")
    ):
        return None
    patch = (source_support_evidence or {}).get("footPatchEvidence") or {}
    foot = (patch.get("feet") or {}).get(side)
    states = foot.get("states") if isinstance(foot, dict) else None
    if not isinstance(states, (list, tuple)) or not states:
        return None
    state_count = len(states)
    state_track = []
    for frame_index in range(frame_count):
        state_index = (
            0
            if frame_count == 1 or state_count == 1
            else round(frame_index * (state_count - 1) / (frame_count - 1))
        )
        state_track.append(str(states[state_index] or "unknown").casefold())
    epoch = 0
    previous_airborne = False
    epochs = []
    for state in state_track:
        airborne = state == "airborne"
        if airborne and not previous_airborne:
            epoch += 1
        epochs.append(epoch)
        previous_airborne = airborne
    return state_track, epochs


def _scope_contacts_to_observed_airborne_epochs(
    intervals: list[dict[str, Any]],
    source_support_evidence: dict[str, Any] | None,
    frame_count: int,
) -> list[dict[str, Any]]:
    """Split foot contacts at observed flight and keep each stance in its epoch.

    Unknown patch frames remain part of independently confirmed support. Only
    explicit airborne observations split or contradict a foot contact.
    """
    scoped_intervals: list[dict[str, Any]] = []
    for interval in intervals:
        joint_name = str(interval.get("jointName") or "")
        state_track = _source_foot_patch_state_track(
            source_support_evidence, joint_name, frame_count
        )
        if state_track is None:
            scoped_intervals.append(interval)
            continue
        states, epochs = state_track
        start = max(0, min(frame_count - 1, int(interval.get("startFrame", 0))))
        end = max(start, min(frame_count - 1, int(interval.get("endFrame", frame_count - 1))))
        segment_start = None
        segment_epoch = None
        for frame_index in range(start, end + 2):
            in_contact = frame_index <= end and states[frame_index] != "airborne"
            epoch = epochs[frame_index] if frame_index <= end else None
            if in_contact and segment_start is None:
                segment_start = frame_index
                segment_epoch = epoch
            if in_contact and epoch == segment_epoch:
                continue
            if segment_start is not None:
                segment_end = frame_index - 1
                scoped = {
                    **interval,
                    "startFrame": segment_start,
                    "endFrame": segment_end,
                    "airborneEpoch": segment_epoch,
                }
                if frame_count > 1:
                    scoped["startRatio"] = segment_start / (frame_count - 1)
                    scoped["endRatio"] = segment_end / (frame_count - 1)
                scoped_intervals.append(scoped)
                segment_start = None
                segment_epoch = None
            if in_contact:
                segment_start = frame_index
                segment_epoch = epoch
    return scoped_intervals


def _resolve_unknown_contact_motion(
    intervals: list[dict[str, Any]],
    source_pose_reference: dict[str, Any] | None,
    frame_count: int,
) -> list[dict[str, Any]]:
    """Upgrade full-sole zero-lift "unknown" episodes the reference confirms.

    Only classification confidence changes: a foot that stayed full-sole with
    zero lift and whose world-space reference trajectory is stationary is the
    same physical contact as an explicitly "stationary" episode, so it may
    share that episode's anchor identity when they are contiguous.
    """
    if source_pose_reference is None or frame_count <= 1:
        return intervals

    def ratio(interval, key):
        bound = float(interval[key]) / (frame_count - 1)
        return max(0.0, min(1.0, bound))

    stationary_by_joint: dict[str, dict[str, Any]] = {}
    for interval in intervals:
        joint_name = str(interval.get("jointName") or "")
        lift_ratio = parse_optional_float(interval.get("minimumLiftRatio"))
        if (str(interval.get("contactMotion") or "").casefold() == "unknown"
                and str(interval.get("contactState") or "").casefold() == "full_sole"
                and lift_ratio is not None and lift_ratio <= 1e-9
                and _reference_confirms_stationary_ankle(
                    source_pose_reference, joint_name,
                    ratio(interval, "startFrame"), ratio(interval, "endFrame"),
                )):
            interval["contactMotion"] = "stationary"
    # A stationary episode contiguous with an already-stationary same-joint
    # episode is the same stance: share the anchor so the whole span locks to
    # one observed surface point instead of freezing its own drifted start.
    for interval in sorted(
        [i for i in intervals if str(i.get("contactMotion") or "").casefold() == "stationary"],
        key=lambda i: int(i.get("startFrame") or 0),
    ):
        joint_name = str(interval.get("jointName") or "")
        group = interval.get("anchorGroupId")
        if group is None and joint_name in stationary_by_joint:
            previous = stationary_by_joint[joint_name]
            gap_frames = (int(interval.get("startFrame") or 0)
                          - int(previous.get("endFrame") or 0))
            if (0 <= gap_frames <= SOURCE_REFERENCE_CONTIGUOUS_GAP_RATIO * (frame_count - 1)
                    and interval.get("airborneEpoch") == previous.get("airborneEpoch")
                    and interval.get("contactState") == previous.get("contactState")):
                interval["anchorGroupId"] = previous.get("anchorGroupId")
        if interval.get("anchorGroupId") is not None:
            stationary_by_joint[joint_name] = interval
    return intervals


def source_contact_intervals_from_evidence(
    source_support_evidence: dict[str, Any] | None,
    *,
    frame_count: int,
    source_pose_reference: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Normalize source support evidence into frame-bounded contact intervals.

    The generic ``contacts`` form supports changing contacts and non-foot
    supports. The legacy feet evidence remains supported as a full-clip
    interval, so existing source analysis does not need exercise-specific
    special cases.
    """
    if not isinstance(source_support_evidence, dict) or frame_count <= 0:
        return []
    intervals: list[dict[str, Any]] = []
    from .contact_exposures import contact_frame_bounds
    from ...support_contacts import motion_support_contacts
    contact_records = motion_support_contacts(source_support_evidence)
    # Mapped patch-state runs are authoritative, including unknown endpoints.
    # Do not let legacy continuous-support summaries expand them to full clip.
    patch_timing_authoritative = bool(
        (source_support_evidence.get("footPatchEvidence") or {}).get("available") is True
        or source_support_evidence.get("_fitFrameStateIndices") is not None
        or any(contact.get("_fitFrameBounds") is not None
               or contact.get("_fitFrameRuns") is not None
               for contact in contact_records)
    )
    if contact_records:
        for contact in contact_records:
            if not isinstance(contact, dict):
                continue
            joint_name = str(contact.get("jointName") or "").strip()
            if not joint_name:
                continue
            try:
                start_frame, end_frame = contact_frame_bounds(contact, frame_count)
                if not (0 <= start_frame <= end_frame < frame_count):
                    continue
                confidence = max(0.0, min(1.0, float(contact.get("confidence", 1.0))))
            except (TypeError, ValueError):
                continue
            if end_frame < start_frame or confidence <= 0.0:
                continue
            intervals.append(
                {
                    "jointName": joint_name,
                    "startFrame": start_frame,
                    "endFrame": end_frame,
                    "confidence": confidence,
                    "supportKind": str(contact.get("supportKind") or "contact"),
                    "surfaceKind": contact.get("surfaceKind"),
                    "medianLocalRangeRatio": contact.get("medianLocalRangeRatio"),
                    "verticalOnly": bool(contact.get("verticalOnly")),
                    # Preserve the producer's explicit height authority so the
                    # stationarity gate and the pinning repair can tell an
                    # observed world height from an unresolved one.
                    "worldHeightResolved": contact.get("worldHeightResolved"),
                    "source": contact.get("source"),
                    "contactMotion": contact.get("contactMotion"),
                    "allowSliding": bool(contact.get("allowSliding")),
                    "contactState": contact.get("contactState"),
                    "minimumLiftRatio": parse_optional_float(contact.get("minimumLiftRatio")),
                    "anchorGroupId": contact.get("anchorGroupId"),
                }
            )
    feet = source_support_evidence.get("feet")
    from ...support_contacts import has_continuous_ankle_support
    continuous_foot_joints: set[str] = set()
    if isinstance(feet, dict) and not patch_timing_authoritative:
        for side in ("left", "right"):
            foot = feet.get(side)
            if not isinstance(foot, dict) or not has_continuous_ankle_support(source_support_evidence, side):
                continue
            joint_name = str(foot.get("jointName") or f"{side}_ankle")
            continuous_foot_joints.add(joint_name)
            # The robust whole-clip measurement is stronger evidence than the
            # rolling contact detector.  The latter intentionally misses noisy
            # edge samples, which must not shrink a confirmed continuous stance
            # and leave foot drift at the beginning or end unvalidated.
            intervals = [
                interval
                for interval in intervals
                if interval["jointName"] != joint_name
            ]
            try:
                confidence = max(0.0, min(1.0, float(foot.get("confidence", 1.0))))
            except (TypeError, ValueError):
                confidence = 1.0
            intervals.append(
                {
                    "jointName": joint_name,
                    "startFrame": 0,
                    "endFrame": frame_count - 1,
                    "confidence": confidence,
                    "supportKind": "foot",
                }
            )
    # Confirmed body-support tracks can provide stronger full-clip foot
    # stationarity than the sparse per-frame contact detector. Keep these
    # constraints in the correction path as well as the final geometry gate;
    # otherwise a foot can be correctly classified as stationary yet never
    # receive a correction outside its detected contact sub-intervals.
    body_support = source_support_evidence.get("bodySupport")
    if (
        isinstance(body_support, dict)
        and body_support.get("required")
        and body_support.get("status") == "confirmed"
        and not patch_timing_authoritative
    ):
        stationary_joints = body_support.get("stationaryJoints")
        if isinstance(stationary_joints, list):
            for value in stationary_joints:
                joint_name = str(value or "").strip()
                if not joint_name.endswith(("_foot", "_ankle")):
                    continue
                continuous_foot_joints.add(joint_name)
                intervals = [
                    interval for interval in intervals
                    if interval["jointName"] != joint_name
                ]
                intervals.append({
                    "jointName": joint_name,
                    "startFrame": 0,
                    "endFrame": frame_count - 1,
                    "confidence": 1.0,
                    "supportKind": (
                        "observed_foot_patch"
                        if source_support_evidence.get("sharedSupportPlaneY") is not None
                        else "foot"
                    ),
                    "surfaceKind": (
                        "ground"
                        if source_support_evidence.get("sharedSupportPlaneY") is not None
                        else None
                    ),
                    "contactState": "full_sole",
                    "contactMotion": "stationary",
                    "verticalOnly": False,
                })
    if continuous_foot_joints:
        # One continuously planted foot fully determines the per-frame rigid
        # root correction. Intermittent contacts from another foot must not
        # pull that shared translation toward a competing temporary anchor.
        intervals = [
            interval
            for interval in intervals
            if str(interval.get("supportKind") or "contact") != "foot"
            or str(interval.get("jointName") or "") in continuous_foot_joints
        ]
    intervals = _scope_contacts_to_observed_airborne_epochs(
        intervals,
        source_support_evidence,
        frame_count,
    )
    return _resolve_unknown_contact_motion(intervals, source_pose_reference, frame_count)


def body_span_for_frame(frame: dict[str, Any]) -> float:
    joints = frame.get("joints")
    if not isinstance(joints, dict):
        return 0.0
    points = [
        point3_to_float_list(point)
        for point in joints.values()
        if is_point3(point)
    ]
    return body_span_for_points(points) if points else 0.0


def baked_source_support_evidence(
    payload: dict[str, Any],
    *,
    evidence_override: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Retain contact evidence across baking and map intervals onto a cut."""
    evidence = evidence_override
    if not isinstance(evidence, dict):
        evidence = payload.get("sourceFootSupportEvidence")
        if isinstance(evidence, dict):
            return evidence
        settings = payload.get("selectedPreviewSettings") or payload.get("bakedPreviewConfiguration") or {}
        evidence = settings.get("sourceFootSupportEvidence")
    if not isinstance(evidence, dict):
        return None
    evidence = copy.deepcopy(evidence)
    frames = [frame for frame in payload.get("frames", []) if not frame.get("syntheticLoopBridge")]
    camera_reference = payload.get("sourcePoseCameraReference") or {}
    timeline_mapping = camera_reference.get("sourceTimelineMapping") if isinstance(camera_reference, dict) else None
    evidence_video_sha = str(evidence.get("sourceVideoSha256") or "").casefold()
    patch_evidence = evidence.get("footPatchEvidence")
    patch_video_sha = str((patch_evidence or {}).get("sourceVideoSha256") or evidence_video_sha).casefold()
    patch_times = (patch_evidence or {}).get("sourceTimesSec")
    if (
        isinstance(timeline_mapping, dict)
        and timeline_mapping.get("schemaVersion") == 1
        and timeline_mapping.get("verified") is True
        and timeline_mapping.get("mappingKind") == "selected_segment_to_parent_source"
    ):
        from ...support_contacts import _foot_patch_times_in_parent_clock
        from .contact_exposures import _validated_selected_frame_lineage
        selected_sha = str(timeline_mapping.get("selectedSegmentSha256") or "").casefold()
        parent_sha = str(timeline_mapping.get("parentSourceSha256") or "").casefold()
        valid_patch_times = (
            isinstance(patch_times, list)
            and len(patch_times) >= 2
            and all(parse_optional_float(value) is not None for value in patch_times)
            and all(float(value) >= float(patch_times[index - 1]) for index, value in enumerate(patch_times) if index)
        )
        parent_patch_times = (
            _foot_patch_times_in_parent_clock(evidence, timeline_mapping, patch_times)
            if valid_patch_times else None
        )
        lineage = _validated_selected_frame_lineage(timeline_mapping)
        exact_timeline = (
            len(selected_sha) == 64
            and len(parent_sha) == 64
            and evidence_video_sha in {selected_sha, parent_sha}
            and patch_video_sha == evidence_video_sha
            and valid_patch_times
            and parent_patch_times is not None
            and lineage is not None
            and bool(frames)
        )
        if exact_timeline:
            patch_start = float(parent_patch_times[0])
            patch_end = float(parent_patch_times[-1])
            parent_fps = parse_optional_float(timeline_mapping.get("parentSourceFps"))
            if parent_fps is None or parent_fps <= 0.0:
                exact_timeline = False
        if exact_timeline:
            time_tolerance = 0.500001 / parent_fps + 1e-7
            parent_exposures = {}
            for _, _, parent_index, parent_time in lineage:
                parent_exposures.setdefault(parent_index, set()).add(parent_time)
            all_parent_times = [parent_time for _, _, _, parent_time in lineage]
            native_times = []
            for frame in frames:
                source_time = parse_optional_float(frame.get("sourceTimeSec"))
                source_index = parse_optional_int(frame.get("sourceFrameIndex"))
                if source_time is None:
                    native_times.append(None)
                elif source_index is not None:
                    candidates = parent_exposures.get(source_index) or set()
                    native_times.append(source_time if any(
                        abs(source_time - exposure_time) <= 1e-6 for exposure_time in candidates
                    ) else None)
                else:
                    native_times.append(source_time if any(
                        abs(source_time - exposure_time) <= 1e-6 for exposure_time in all_parent_times
                    ) else None)
            local_denominator = max(1, len(frames) - 1)

            def rebase_contacts_by_time(records: list[Any]) -> list[dict[str, Any]]:
                clipped: list[dict[str, Any]] = []
                for row in records:
                    if not isinstance(row, dict):
                        continue
                    if row.get("supportKind") == "observed_foot_patch":
                        clipped.append(row)
                        continue
                    ratio_start = parse_optional_float(row.get("startRatio"))
                    ratio_end = parse_optional_float(row.get("endRatio"))
                    if ratio_start is None or ratio_end is None or not 0.0 <= ratio_start <= ratio_end <= 1.0:
                        continue
                    contact_start = parse_optional_float(row.get("sourceStartTimeSec"))
                    contact_end = parse_optional_float(row.get("sourceEndTimeSec"))
                    if contact_start is None or contact_end is None or contact_end < contact_start:
                        contact_start = patch_start + ratio_start * (patch_end - patch_start)
                        contact_end = patch_start + ratio_end * (patch_end - patch_start)
                    else:
                        mapped_bounds = _foot_patch_times_in_parent_clock(
                            evidence, timeline_mapping, [contact_start, contact_end],
                        )
                        if mapped_bounds is None:
                            continue
                        contact_start, contact_end = map(float, mapped_bounds)
                    active_indices = [
                        index for index, source_time in enumerate(native_times)
                        if source_time is not None
                        and contact_start - time_tolerance <= source_time <= contact_end + time_tolerance
                    ]
                    if not active_indices:
                        continue
                    local_start, local_end = active_indices[0], active_indices[-1]
                    clipped.append({
                        **row,
                        "startFrame": local_start,
                        "endFrame": local_end,
                        "startRatio": local_start / local_denominator,
                        "endRatio": local_end / local_denominator,
                        "sourceStartTimeSec": contact_start,
                        "sourceEndTimeSec": contact_end,
                    })
                return clipped

            def rebase_timed(node: dict[str, Any]) -> None:
                for key, value in list(node.items()):
                    if key in {"contacts", "supportContacts", "contactIntervals", "footContactCandidates"} and isinstance(value, list):
                        node[key] = rebase_contacts_by_time(value)
                    elif key == "footPatchEvidence":
                        # Keep the native observation track intact; only summary intervals are cut-local.
                        continue
                    elif isinstance(value, dict):
                        rebase_timed(value)

            rebase_timed(evidence)
            evidence["previewCrop"] = {
                "sourceStartTimeSec": next((value for value in native_times if value is not None), None),
                "sourceEndTimeSec": next((value for value in reversed(native_times) if value is not None), None),
                "sourceTimelineMapping": "verified_selected_cut_to_parent",
                "selectedFrameClockReceiptSha256": timeline_mapping.get("selectedFrameClockReceiptSha256"),
            }
            return evidence
        if isinstance(timeline_mapping, dict):
            def mark_timed_mapping_unresolved(node: dict[str, Any]) -> None:
                for key, value in list(node.items()):
                    if key in {"contacts", "supportContacts", "contactIntervals", "footContactCandidates"} and isinstance(value, list):
                        node[key] = []
                    elif key == "footPatchEvidence":
                        continue
                    elif isinstance(value, dict):
                        mark_timed_mapping_unresolved(value)

            mark_timed_mapping_unresolved(evidence)
            evidence["previewCrop"] = {
                "sourceTimelineMapping": "unresolved",
                "sourceTimelineMappingReason": "contact_evidence_clock_or_video_identity_mismatch",
            }
            return evidence
    count = (payload.get("source") or {}).get("frameCount")
    if frames and isinstance(count, (int, float)) and count > 1:
        start = parse_optional_float(frames[0].get("sourceFrameIndex"))
        end = parse_optional_float(frames[-1].get("sourceFrameIndex"))
        if start is not None and end is not None and end > start:
            first_frame = max(0, min(int(count) - 1, round(start)))
            last_frame = max(first_frame, min(int(count) - 1, round(end)))
            low, high = start / (count - 1), end / (count - 1)

            def rebase_contacts(records: list[Any]) -> list[dict[str, Any]]:
                clipped: list[dict[str, Any]] = []
                for row in records:
                    if not isinstance(row, dict):
                        continue
                    if row.get("supportKind") == "observed_foot_patch":
                        # Patch intervals remain normalized to native patch rows;
                        # the shared source-clock mapper projects them to this cut.
                        clipped.append(row)
                        continue
                    contact_start = parse_optional_float(row.get("startRatio"))
                    contact_end = parse_optional_float(row.get("endRatio"))
                    if contact_start is None:
                        frame_start = parse_optional_float(row.get("startFrame"))
                        contact_start = 0.0 if frame_start is None else frame_start / (count - 1)
                    if contact_end is None:
                        frame_end = parse_optional_float(row.get("endFrame"))
                        contact_end = 1.0 if frame_end is None else frame_end / (count - 1)
                    if contact_end < low or contact_start > high:
                        continue
                    contact_start = max(low, min(high, contact_start))
                    contact_end = max(low, min(high, contact_end))
                    if contact_end < contact_start:
                        continue
                    local_start = (contact_start - low) / (high - low)
                    local_end = (contact_end - low) / (high - low)
                    clipped.append({
                        **row,
                        "startFrame": round(local_start * (last_frame - first_frame)),
                        "endFrame": round(local_end * (last_frame - first_frame)),
                        "startRatio": local_start,
                        "endRatio": local_end,
                    })
                return clipped

            def rebase(node: dict[str, Any]) -> None:
                for key, value in list(node.items()):
                    if key in {"contacts", "supportContacts", "contactIntervals", "footContactCandidates"} and isinstance(value, list):
                        node[key] = rebase_contacts(value)
                    elif key == "footPatchEvidence":
                        # Its states, rays, heel rows, sourceTimesSec and native
                        # contact ratios form one immutable observation track.
                        continue
                    elif isinstance(value, dict):
                        rebase(value)
            rebase(evidence)
    return evidence


def joint_points_from_frames(
    frames: list[dict[str, Any]],
    *,
    joint_name: str,
) -> list[list[float]]:
    points: list[list[float]] = []
    for frame in frames:
        joints = frame.get("joints") if isinstance(frame, dict) else None
        point = joints.get(joint_name) if isinstance(joints, dict) else None
        if isinstance(joints, dict) and joint_name.endswith("_heel"):
            side = joint_name.removesuffix("_heel")
            ankle, toe = joints.get(f"{side}_ankle"), joints.get(f"{side}_foot")
            # Pair landmarks within a frame; independently filtered lists can
            # have equal lengths but refer to different missing-frame times.
            point = (
                [ankle[axis] - HEEL_BEHIND_ANKLE_RATIO * (toe[axis] - ankle[axis]) for axis in range(3)]
                if is_point3(ankle) and is_point3(toe) else None
            )
        if is_point3(point):
            points.append([float(value) for value in point])
    return points


def observed_ground_support_plane_y(
    frames: list[dict[str, Any]],
    foot_contact_intervals: list[dict[str, Any]],
    source_foot_support_evidence: dict[str, Any] | None,
    render_floor_y: float | None,
) -> tuple[float | None, str]:
    """Independent ground plane for planted feet.

    One labeled plant cannot be its own floor. Two observed ground sides define
    the contact plane, so a bench-derived renderFloorY does not fail gym-floor
    feet. A single *resolved* ground plant still uses renderFloorY.

    The ankle-height-only fallback reports ``worldHeightResolved: False``: it
    may prove presence/stationarity but never owns a scene plane. Only resolved
    contacts participate in the plane; when fewer than two sides resolve, the
    scene floor is used instead of inventing a height from unresolved feet.
    """
    from ...support_contacts import is_observed_ground_contact, source_contact_is_ankle_height_only

    by_side: dict[str, list[float]] = {}
    resolved_by_side: dict[str, list[float]] = {}
    for interval in foot_contact_intervals:
        if not is_observed_ground_contact(interval, source_foot_support_evidence):
            continue
        joint_name = str(interval.get("jointName") or "")
        side = joint_name.split("_", 1)[0]
        if side not in {"left", "right"}:
            continue
        if interval.get("contactState") == "heel_only":
            joint_name = f"{side}_heel"
        start_frame = int(interval["startFrame"])
        end_frame = int(interval["endFrame"])
        points = joint_points_from_frames(
            frames[start_frame : end_frame + 1],
            joint_name=joint_name,
        )
        if len(points) < 3:
            continue
        by_side.setdefault(side, []).extend(float(point[1]) for point in points)
        if not source_contact_is_ankle_height_only(interval):
            resolved_by_side.setdefault(side, []).extend(
                float(point[1]) for point in points
            )
    if isinstance(source_foot_support_evidence, dict):
        body_support = source_foot_support_evidence.get("bodySupport") or {}
        observation = source_foot_support_evidence.get("bodySupportObservation") or {}
        if not isinstance(body_support, dict):
            body_support = {}
        from ...support_answers import validated_body_support_answer
        observation_answer = validated_body_support_answer(observation) or {}
        confirmed_ground_feet = {
            f"{side}_foot"
            for side in ("left", "right")
            if observation_answer
            and observation_answer.get(f"{side}Foot")
            in {"stationary_full_sole", "stationary_forefoot"}
            and observation_answer.get(f"{side}FootSurface") == "ground"
        }
        stationary_joints = set(body_support.get("stationaryJoints") or [])
        support_evidence_hash = observation.get("sourceVideoSha256")
        if (
            isinstance(body_support, dict)
            and body_support.get("required")
            and body_support.get("status") == "confirmed"
            and support_evidence_hash
            and body_support.get("sourceVideoSha256") == support_evidence_hash
        ):
            for group in body_support.get("coplanarGroups", []):
                if not isinstance(group, dict):
                    continue
                joints = set(group.get("joints") or [])
                # Exact-source support review plus stationary source pose
                # tracks can confirm bilateral ground contact even when the
                # foot-patch detector has no interval for one obscured foot.
                # Use the explicit plane in that case instead of silently
                # falling back to a possibly unrelated renderFloorY.
                if not {"left_foot", "right_foot"}.issubset(
                    joints & stationary_joints & confirmed_ground_feet
                ):
                    continue
                normal = group.get("normal") or []
                try:
                    normal_y = float(normal[1])
                    normal_length = math.sqrt(sum(float(value) ** 2 for value in normal))
                    plane_offset = float(group["planeOffsetMeters"])
                except (KeyError, TypeError, ValueError, IndexError):
                    continue
                if (
                    normal_length <= 1e-8
                    or abs(normal_y / normal_length) < 1.0 - 1e-6
                    or not math.isfinite(plane_offset)
                ):
                    continue
                # The explicit body-support plane is the acceptance target.
                # Re-estimating it from the already-drifting reconstructed
                # feet simply preserves their vertical error.
                return (
                    plane_offset / (normal_y / normal_length),
                    "confirmed_body_support_geometry",
                )
    if len(resolved_by_side) >= 2:
        samples = [
            value for values in resolved_by_side.values() for value in values
        ]
        return statistics.median(samples), "observed_ground_contacts"
    if len(resolved_by_side) == 1 and render_floor_y is not None:
        # A single resolved plant cannot define a plane on its own; the scene
        # floor is the remaining independent (pre-correction) authority.
        return float(render_floor_y), "single_resolved_ground_contact_render_floor"
    if len(by_side) >= 2:
        samples = [value for values in by_side.values() for value in values]
        return statistics.median(samples), "observed_ground_contacts"
    if render_floor_y is not None:
        return float(render_floor_y), "render_floor"
    return None, "unavailable"


def source_contact_is_ankle_height_only(interval: dict[str, Any]) -> bool:
    """Whether a foot contact proves ankle presence only, not a material patch.

    ``foot_contact_observation`` emits this fallback when the dense forefoot
    anchor is not stationary but an independently observed source-pose ankle
    is. It sets ``verticalOnly`` without a resolved world height, so only
    contact presence and the loose source articulation allowance are proven.
    Intermediate producers may drop the textual ``source`` provenance, so an
    explicit ``worldHeightResolved: False`` carries the same authority.
    """
    from ...support_contacts import source_contact_is_ankle_height_only as _shared_predicate

    return _shared_predicate(interval)


def source_confirmed_support_stationarity_metrics(
    motion_payload: dict[str, Any],
    source_foot_support_evidence: dict[str, Any] | None,
    *,
    pre_correction_plane: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Check that RECONSTRUCTION preserves support which is stationary in source pixels.

    Unsupported, moving, or unavailable feet do not fail it. Full-clip ankle
    proxies retain their articulation allowance; explicitly observed contact
    patches use the local planted-contact limit, including full-clip plants.

    ``pre_correction_plane`` carries the support plane measured before any
    whole-body placement shift. When supplied, corrected heights are judged
    against that stored plane instead of one re-derived from the corrected pose
    (which would make a global relocation undetectable).
    """
    import numpy as np

    frames = motion_frames_from_export_payload(motion_payload)
    # Cycle selection rebases contact intervals onto the exported frames.
    # The caller may still hold evidence for the full source clip; applying
    # those ratios to a cropped repetition tests swing frames as planted feet.
    already_motion_space = (
        isinstance(source_foot_support_evidence, dict)
        and isinstance(source_foot_support_evidence.get("motionSpaceMapping"), dict)
    )
    local_support_evidence = baked_source_support_evidence(motion_payload)
    if local_support_evidence is None:
        local_support_evidence = (
            source_foot_support_evidence
            if already_motion_space
            else baked_source_support_evidence(
                motion_payload,
                evidence_override=source_foot_support_evidence,
            )
        )
    if local_support_evidence is not None:
        from ...support_contacts import motion_space_support_evidence

        source_foot_support_evidence = motion_space_support_evidence(
            motion_payload,
            evidence_override=local_support_evidence,
        )
    elif isinstance(source_foot_support_evidence, dict):
        from ...support_contacts import motion_space_support_evidence

        source_foot_support_evidence = motion_space_support_evidence(
            motion_payload,
            evidence_override=source_foot_support_evidence,
        )
    contact_intervals = source_contact_intervals_from_evidence(
        source_foot_support_evidence,
        frame_count=len(frames),
    )
    foot_contact_intervals = [
        interval
        for interval in contact_intervals
        if str(interval.get("supportKind") or "foot") in {"foot", "observed_foot_patch"}
        and is_stationary_contact(interval)
        and str(interval.get("jointName") or "").startswith(("left_", "right_"))
    ]
    if not foot_contact_intervals:
        return {
            "required": False,
            "evaluated": False,
            "passed": True,
            "reason": "no_source_confirmed_foot_support_intervals",
            "rejectionReasons": [],
            "sides": {},
        }

    body_spans = [body_span_for_frame(frame) for frame in frames]
    body_spans = [span for span in body_spans if span > 1e-6]
    body_span = statistics.median(body_spans) if body_spans else 0.0
    if len(frames) < DETERMINISTIC_SUPPORT_MIN_SAMPLE_COUNT or body_span <= 1e-6:
        return {
            "required": True,
            "evaluated": False,
            "passed": True,
            "reason": "baseline_support_measurement_unavailable",
            "rejectionReasons": [],
            "frameCount": len(frames),
            "bodySpan": body_span,
            "sides": {},
        }

    render_floor_y = parse_optional_float(motion_payload.get("renderFloorY"))
    stored_plane = (
        parse_optional_float((pre_correction_plane or {}).get("supportPlaneY"))
        if isinstance(pre_correction_plane, dict)
        else None
    )
    if stored_plane is not None:
        support_plane_y = stored_plane
        support_plane_source = str(
            (pre_correction_plane or {}).get("supportPlaneSource")
            or "pre_correction_support_plane"
        )
    else:
        support_plane_y, support_plane_source = observed_ground_support_plane_y(
            frames,
            foot_contact_intervals,
            source_foot_support_evidence,
            render_floor_y,
        )

    chunk_range_threshold = float(
        source_foot_support_evidence.get(
            "chunkCenterRangeRatioThreshold",
            SOURCE_POSE_SUPPORT_STATIONARY_CHUNK_RANGE_RATIO_THRESHOLD,
        )
    )
    endpoint_threshold = float(
        source_foot_support_evidence.get(
            "endpointDisplacementRatioThreshold",
            SOURCE_POSE_SUPPORT_STATIONARY_ENDPOINT_RATIO_THRESHOLD,
        )
    )
    rejection_reasons: list[str] = []
    side_metrics: dict[str, Any] = {}
    evaluated_side_count = 0
    material_points = None
    material_points_attempted = False
    for side in ("left", "right"):
        side_intervals = [
            interval
            for interval in foot_contact_intervals
            if str(interval.get("jointName") or "").startswith(f"{side}_")
        ]
        if not side_intervals:
            continue
        source_feet = source_foot_support_evidence.get("feet")
        source_foot = (
            source_feet.get(side)
            if isinstance(source_feet, dict)
            and isinstance(source_feet.get(side), dict)
            else {}
        )
        source_full_range_ratio = parse_optional_float(
            source_foot.get("chunkCenterRangeRatio")
        )
        source_full_endpoint_ratio = parse_optional_float(
            source_foot.get("endpointDisplacementRatio")
        )
        evaluated_intervals: list[dict[str, Any]] = []
        observed_anchor_points: dict[tuple[str, str, int | None], list[list[float]]] = {}
        for interval in side_intervals:
            start_frame = int(interval["startFrame"])
            end_frame = int(interval["endFrame"])
            interval_frames = frames[start_frame : end_frame + 1]
            source_joint_name = str(interval["jointName"])
            joint_name = source_joint_name
            ankle_height_only = source_contact_is_ankle_height_only(interval)
            if ankle_height_only:
                joint_name = f"{side}_ankle"
            elif source_joint_name.endswith("_ankle"):
                foot_joint_name = source_joint_name.removesuffix("_ankle") + "_foot"
                foot_points = joint_points_from_frames(
                    interval_frames,
                    joint_name=foot_joint_name,
                )
                if len(foot_points) >= max(3, int(len(interval_frames) * 0.60)):
                    joint_name = foot_joint_name
            points = joint_points_from_frames(interval_frames, joint_name=joint_name)
            if (not ankle_height_only
                    and interval.get("supportKind") == "observed_foot_patch"
                    and interval.get("contactState") == "toe_only"):
                if not material_points_attempted:
                    material_points_attempted = True
                    # Keep the candidate keyframe stack separate from the
                    # joint samples in ``points``: a sampler that raises or
                    # returns nothing usable must leave the joint fallback
                    # intact instead of crashing on, or measuring, the stack.
                    keyframe_candidate_points = None
                    try:
                        from ...foot_geometry import sample_material_foot_points
                        joint_names = motion_payload.get("jointNames")
                        if (
                            not isinstance(motion_payload.get("fixedRig"), dict)
                            and isinstance(joint_names, list)
                            and joint_names
                        ):
                            keyframe_candidate_points = np.asarray(
                                [[frame["joints"][name] for name in joint_names]
                                 for frame in frames], dtype=float,
                            )
                        material_points = sample_material_foot_points(
                            motion_payload, list(range(len(frames))),
                            points=keyframe_candidate_points)
                    except (KeyError, ValueError, TypeError, IndexError):
                        material_points = None
                if isinstance(material_points, dict) and side in material_points:
                    toe_points = material_points[side].get("toe")
                    if toe_points is not None and len(toe_points) == len(frames):
                        candidate_points = toe_points[start_frame:end_frame + 1].tolist()
                        if all(len(point) == 3 and all(math.isfinite(float(v)) for v in point)
                               for point in candidate_points):
                            points = candidate_points
                            joint_name = f"{side}_material_toe"
            if interval.get("contactState") == "heel_only":
                joint_name = f"{side}_heel"
                points = joint_points_from_frames(interval_frames, joint_name=joint_name)
                if not points:
                    from ...heel_contacts import HeelContacts
                    ankle, toe = f"{side}_ankle", f"{side}_foot"
                    pairs = [[frame['joints'][ankle], frame['joints'][toe]] for frame in interval_frames
                             if ankle in frame.get('joints', {}) and toe in frame.get('joints', {})]
                    points = (HeelContacts([(0, 1)], None, None).positions(np.asarray(pairs))[:, 0].tolist()
                              if pairs else [])
            expected_count = max(1, end_frame - start_frame + 1)
            coverage_ratio = len(points) / expected_count
            interval_metric: dict[str, Any] = {
                **interval,
                "sourceJointName": source_joint_name,
                "evaluatedJointName": joint_name,
                "sampleCount": len(points),
                "coverageRatio": coverage_ratio,
                "evaluated": False,
            }
            if coverage_ratio < 0.60 or len(points) < 3:
                evaluated_intervals.append(interval_metric)
                continue
            if interval.get("anchorGroupId"):
                # Relocation compares episode anchors; sliding is measured below.
                anchor_samples = points[:max(3, math.ceil(len(points) * 0.10))]
                observed_anchor_points.setdefault(
                    (
                        joint_name,
                        str(interval["anchorGroupId"]),
                        interval.get("airborneEpoch"),
                    ), []
                ).append([statistics.median(point[axis] for point in anchor_samples)
                          for axis in range(3)])
            axis_ranges = [
                max(point[axis] for point in points) - min(point[axis] for point in points)
                for axis in range(3)
            ]
            range_ratio = math.sqrt(sum(value * value for value in axis_ranges)) / body_span
            vertical_range_ratio = axis_ranges[1] / body_span
            endpoint_displacement_ratio = math.dist(points[0], points[-1]) / body_span
            is_full_clip_interval = start_frame == 0 and end_frame == len(frames) - 1
            full_clip_proxy = is_full_clip_interval and interval.get("supportKind") != "observed_foot_patch"
            interval_range_threshold = (
                chunk_range_threshold
                if full_clip_proxy
                else SOURCE_POSE_CONTACT_LOCAL_RANGE_RATIO_THRESHOLD
            )
            interval_endpoint_threshold = (
                endpoint_threshold
                if full_clip_proxy
                else SOURCE_POSE_CONTACT_LOCAL_RANGE_RATIO_THRESHOLD
            )
            # Keep the same planted-foot limits used on source pixels.
            # Do not tighten them from 2D source stillness: RECONSTRUCTION 3D ankle
            # travel is a different quantity and routinely exceeds a still
            # 2D support foot during kneeling rollouts, split squats, and
            # similar work without visible skating in the Wear preview.
            if source_full_range_ratio is not None:
                interval_range_threshold = max(
                    interval_range_threshold,
                    source_full_range_ratio
                    * SOURCE_CONFIRMED_SUPPORT_OUTPUT_SOURCE_MULTIPLIER
                    + SOURCE_CONFIRMED_SUPPORT_OUTPUT_SOURCE_MARGIN_RATIO,
                )
            if source_full_endpoint_ratio is not None:
                interval_endpoint_threshold = max(
                    interval_endpoint_threshold,
                    source_full_endpoint_ratio
                    * SOURCE_CONFIRMED_SUPPORT_OUTPUT_SOURCE_MULTIPLIER
                    + SOURCE_CONFIRMED_SUPPORT_OUTPUT_SOURCE_MARGIN_RATIO,
                )
            source_local_contact_range_ratio = parse_optional_float(
                interval.get("medianLocalRangeRatio")
            )
            support_plane_range_threshold = (
                source_local_contact_range_ratio
                * SOURCE_CONFIRMED_SUPPORT_OUTPUT_SOURCE_MULTIPLIER
                + SOURCE_CONFIRMED_SUPPORT_OUTPUT_SOURCE_MARGIN_RATIO
                if source_local_contact_range_ratio is not None
                else SOURCE_POSE_CONTACT_LOCAL_RANGE_RATIO_THRESHOLD
            )
            # The unresolved ankle-height fallback has no local patch range to
            # bound it. A fixed 5.5% body allowance would let an actually
            # static source foot float freely; the producer's own measured
            # full-range articulation is tighter when the source foot is still.
            # Take the smaller bound so this can only tighten the existing
            # allowance, never relax it.
            if (
                ankle_height_only
                and source_local_contact_range_ratio is None
                and source_full_range_ratio is not None
            ):
                support_plane_range_threshold = min(
                    support_plane_range_threshold,
                    source_full_range_ratio
                    * SOURCE_CONFIRMED_SUPPORT_OUTPUT_SOURCE_MULTIPLIER
                    + SOURCE_CONFIRMED_SUPPORT_OUTPUT_SOURCE_MARGIN_RATIO,
                )
            # Returning to the anchor does not undo sliding during contact.
            #
            # The 5 mm patch tolerance is a *resolved material patch* limit. An
            # ankle-height fallback is not resolved: the producer only proved
            # ankle presence at the source pose's own (much looser) local
            # stationarity, and explicitly reported ``worldHeightResolved:
            # False``. Judging that fallback against a 5 mm shoe-point limit
            # rejects the source's own motion (measured: 74 mm ankle travel on
            # a source-exact 55-frame woodchopper loop). Keep the source-derived
            # articulation allowance for it; every resolved patch keeps 5 mm.
            evaluates_material_point = not ankle_height_only
            if (interval.get("supportKind") == "observed_foot_patch"
                    and evaluates_material_point):
                from ...surface_binding import observed_foot_patch_stationarity_threshold
                patch_threshold = observed_foot_patch_stationarity_threshold(body_span)
                interval_range_threshold = min(interval_range_threshold, patch_threshold)
                interval_endpoint_threshold = min(interval_endpoint_threshold, patch_threshold)
                support_plane_range_threshold = min(support_plane_range_threshold, patch_threshold)
            stationarity_margins = {
                "verticalRange": support_plane_range_threshold - vertical_range_ratio,
            }
            if not (interval.get("verticalOnly") is True
                    and interval.get("contactState") != "heel_only"):
                range_margin = interval_range_threshold - range_ratio
                if joint_name.endswith("_ankle"):
                    range_margin = max(
                        range_margin, interval_endpoint_threshold - endpoint_displacement_ratio)
                stationarity_margins["rangeOrQualifiedEndpoint"] = range_margin
            stationary = all(margin >= 0. for margin in stationarity_margins.values())
            from ...support_contacts import is_observed_ground_contact
            source_ground_patch = is_observed_ground_contact(interval, source_foot_support_evidence)
            floor_error_ratio = (
                abs(statistics.median(point[1] for point in points) - support_plane_y) / body_span
                if support_plane_y is not None and source_ground_patch
                else None
            )
            if floor_error_ratio is not None and floor_error_ratio > .06:
                rejection_reasons.append(f"{side}_source_confirmed_support_off_floor")
            interval_metric.update(
                {
                    "evaluated": True,
                    "stationary": stationary,
                    "stationarityMarginsBodyRatio": stationarity_margins,
                    "floorErrorBodyRatio": floor_error_ratio,
                    "onSupportPlane": floor_error_ratio <= .06 if floor_error_ratio is not None else None,
                    "rangeRatio": range_ratio,
                    "verticalRangeRatio": vertical_range_ratio,
                    "supportPlaneRangeRatioThreshold": support_plane_range_threshold,
                    "endpointDisplacementRatio": endpoint_displacement_ratio,
                    "rangeRatioThreshold": interval_range_threshold,
                    "endpointDisplacementRatioThreshold": interval_endpoint_threshold,
                    "sourceObservedRangeRatio": source_full_range_ratio,
                    "sourceObservedEndpointDisplacementRatio": source_full_endpoint_ratio,
                }
            )
            evaluated_intervals.append(interval_metric)
            evaluated_side_count += 1
            if not stationary:
                rejection_reasons.append(f"{side}_source_confirmed_support_slides")
        evaluated_for_side = [metric for metric in evaluated_intervals if metric["evaluated"]]
        anchor_group_metrics = []
        for (joint_name, group_id, airborne_epoch), points in observed_anchor_points.items():
            spread = math.sqrt(sum(
                (max(point[axis] for point in points) - min(point[axis] for point in points)) ** 2
                for axis in range(3)
            )) / body_span
            passed = spread <= SOURCE_POSE_CONTACT_LOCAL_RANGE_RATIO_THRESHOLD
            anchor_group_metrics.append({"anchorGroupId": group_id, "jointName": joint_name,
                                         "airborneEpoch": airborne_epoch,
                                         "rangeBodyRatio": spread, "passed": passed,
                                         "marginBodyRatio":
                                             SOURCE_POSE_CONTACT_LOCAL_RANGE_RATIO_THRESHOLD - spread})
            if not passed:
                rejection_reasons.append(f"{side}_source_confirmed_anchor_relocated")
        side_metrics[side] = {
            "evaluated": bool(evaluated_for_side),
            "stationary": all(bool(metric.get("stationary")) for metric in evaluated_for_side),
            "intervalCount": len(evaluated_intervals),
            "evaluatedIntervalCount": len(evaluated_for_side),
            "intervals": evaluated_intervals,
            "anchorGroups": anchor_group_metrics,
        }
    return {
        "required": True,
        "evaluated": evaluated_side_count > 0,
        "passed": not rejection_reasons,
        "reason": (
            "motion_preserves_source_confirmed_support"
            if not rejection_reasons
            else "motion_contradicts_source_confirmed_support"
        ),
        "rejectionReasons": dedupe_text(rejection_reasons),
        "frameCount": len(frames),
        "bodySpan": body_span,
        "chunkCenterRangeRatioThreshold": chunk_range_threshold,
        "endpointDisplacementRatioThreshold": endpoint_threshold,
        "supportPlaneY": support_plane_y,
        "supportPlaneSource": support_plane_source,
        "sides": side_metrics,
    }
