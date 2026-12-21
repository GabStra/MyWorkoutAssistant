"""Stationary support measurements on sampled source pose tracks."""
from __future__ import annotations

import math
import statistics
from typing import Any

from ...contracts.measurement_values import clamp_unit, is_point3, parse_optional_float
from ...contracts.exercise_definition import exercise_motion_contract_for_prompt, slugify
from ...contracts.repetition_phase import complete_repetition
from ...contracts.target_motion import observable_motion_spec_for_contract, observable_motion_spec_requires_return
from ..anatomy.phase_signals import phase_track_signal_evidence, robust_phase_track_values


def source_pose_joint_median(
    frames: list[dict[str, Any]],
    joint_name: str,
) -> list[float] | None:
    points: list[list[float]] = []
    for frame in frames:
        joints = frame.get("joints") if isinstance(frame, dict) else None
        point = joints.get(joint_name) if isinstance(joints, dict) else None
        if is_point3(point):
            points.append([float(point[0]), float(point[1]), float(point[2])])
    if not points:
        return None
    return [statistics.median(point[axis] for point in points) for axis in range(3)]


def source_pose_joint_angle_2d(
    first: list[float] | None,
    vertex: list[float] | None,
    third: list[float] | None,
) -> float | None:
    if first is None or vertex is None or third is None:
        return None
    left = (first[0] - vertex[0], first[1] - vertex[1])
    right = (third[0] - vertex[0], third[1] - vertex[1])
    left_length = math.hypot(*left)
    right_length = math.hypot(*right)
    if left_length <= 1e-6 or right_length <= 1e-6:
        return None
    cosine = max(-1.0, min(1.0, (left[0] * right[0] + left[1] * right[1]) / (left_length * right_length)))
    return math.degrees(math.acos(cosine))


TORSO_HORIZONTAL_VERTICAL_FRACTION_MAX = 0.42
TORSO_HINGED_DX_DY_RATIO_MIN = 0.48
STANCE_SPLIT_RATIO_MIN = 2.6
STANCE_WIDE_RATIO_MIN = 1.65
STANCE_SHOULDER_WIDTH_RATIO_MIN = 0.65
KNEE_EXTENDED_DEGREES_MIN = 155.0
KNEE_DEEP_FLEXION_DEGREES_MAX = 105.0


def source_pose_torso_orientation(vertical_fraction: float, hinge_ratio: float) -> str:
    """Classify torso orientation from continuous geometry.

    ``hinge_ratio`` is ``dx/dy``.  A pose close to the hinge threshold is not a
    reliable categorical label on its own, so callers keep the continuous
    values alongside the label (see ``source_pose_endpoint_features``).
    """

    if vertical_fraction < TORSO_HORIZONTAL_VERTICAL_FRACTION_MAX:
        return "horizontal"
    if hinge_ratio >= TORSO_HINGED_DX_DY_RATIO_MIN:
        return "hinged"
    return "upright"


def source_pose_knee_state(knee_angle: float | None) -> str:
    if knee_angle is None:
        return "unknown"
    if knee_angle >= KNEE_EXTENDED_DEGREES_MIN:
        return "extended"
    if knee_angle <= KNEE_DEEP_FLEXION_DEGREES_MAX:
        return "deep_flexion"
    return "flexed"


def source_pose_stance_label(stance_ratio: float | None) -> str:
    if stance_ratio is None:
        return "unknown"
    if stance_ratio >= STANCE_SPLIT_RATIO_MIN:
        return "split"
    if stance_ratio >= STANCE_WIDE_RATIO_MIN:
        return "wide"
    if stance_ratio >= STANCE_SHOULDER_WIDTH_RATIO_MIN:
        return "shoulder_width"
    return "narrow"


def source_pose_hand_height_label(
    *,
    wrist_y: float | None,
    nose_y: float,
    hip_y: float,
    body_span: float,
) -> str:
    if wrist_y is None:
        return "unknown"
    if wrist_y < nose_y + body_span * 0.02:
        return "above_head"
    if wrist_y < hip_y - body_span * 0.10:
        return "shoulder_chest"
    if wrist_y <= hip_y + body_span * 0.10:
        return "hip"
    return "below_hips"


def source_pose_standing_posture(
    joints: dict[str, Any],
    *,
    knee_angles: list[float],
    torso_orientation: str,
    body_span: float,
    hip_y: float,
    lower_y: float,
) -> bool:
    downward_thighs = all(
        joints.get(f"{side}_hip") is not None
        and joints.get(f"{side}_knee") is not None
        and joints[f"{side}_knee"][1] - joints[f"{side}_hip"][1] > body_span * 0.10
        and joints[f"{side}_knee"][1] - joints[f"{side}_hip"][1] >= 0.70 * math.hypot(
            joints[f"{side}_knee"][0] - joints[f"{side}_hip"][0],
            joints[f"{side}_knee"][1] - joints[f"{side}_hip"][1],
        )
        for side in ("left", "right")
    )
    return bool(
        len(knee_angles) == 2
        and all(angle >= KNEE_EXTENDED_DEGREES_MIN for angle in knee_angles)
        and downward_thighs
        and torso_orientation != "horizontal"
        and lower_y > hip_y + body_span * 0.20
    )


def _source_pose_measurement_summary(values: list[float]) -> dict[str, Any] | None:
    finite = [
        float(value)
        for value in values
        if value is not None and math.isfinite(float(value))
    ]
    if not finite:
        return None
    return {
        "samples": [round(value, 6) for value in finite],
        "median": round(statistics.median(finite), 6),
        "min": round(min(finite), 6),
        "max": round(max(finite), 6),
    }


def source_pose_endpoint_sample_geometry(
    frames: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Measure every boundary sample so labels carry their own spread.

    Endpoint labels are derived from medians of a short boundary window.  A
    label can therefore flip when the window changes even though the movement
    is continuous.  Keeping per-sample geometry lets consumers distinguish a
    near-boundary label from a genuinely different pose instead of comparing
    two categorical strings that hide that uncertainty.
    """

    rows: list[dict[str, Any]] = []
    for frame in frames:
        joints = frame.get("joints") if isinstance(frame, dict) else None
        if not isinstance(joints, dict):
            continue
        shoulder = joints.get("shoulders") or source_pose_midpoint3(
            joints.get("left_shoulder"), joints.get("right_shoulder")
        )
        hip = joints.get("pelvis") or source_pose_midpoint3(
            joints.get("left_hip"), joints.get("right_hip")
        )
        if shoulder is None or hip is None:
            continue
        wrists = [
            point
            for name in ("left_wrist", "right_wrist")
            if is_point3(point := joints.get(name))
        ]
        ankles = [
            point
            for name in ("left_ankle", "right_ankle")
            if is_point3(point := joints.get(name))
        ]
        nose = joints.get("nose")
        lower_y = max((float(point[1]) for point in ankles), default=float(hip[1]))
        upper_y = float(nose[1]) if is_point3(nose) else float(shoulder[1])
        body_span = max(1e-6, lower_y - upper_y)
        torso_dx = abs(float(shoulder[0]) - float(hip[0]))
        torso_dy = abs(float(shoulder[1]) - float(hip[1]))
        torso_length = max(1e-6, math.hypot(torso_dx, torso_dy))
        vertical_fraction = torso_dy / torso_length
        hinge_ratio = torso_dx / max(torso_dy, 1e-6)
        wrist_y = (
            statistics.median(float(point[1]) for point in wrists)
            if wrists
            else None
        )
        nose_y = (
            float(nose[1]) if is_point3(nose) else float(shoulder[1]) - body_span * 0.12
        )
        knee_angles = [
            angle
            for angle in (
                source_pose_joint_angle_2d(
                    joints.get("left_hip"), joints.get("left_knee"), joints.get("left_ankle")
                ),
                source_pose_joint_angle_2d(
                    joints.get("right_hip"), joints.get("right_knee"), joints.get("right_ankle")
                ),
            )
            if angle is not None
        ]
        knee_angle = statistics.median(knee_angles) if knee_angles else None
        left_shoulder = joints.get("left_shoulder")
        right_shoulder = joints.get("right_shoulder")
        shoulder_width = (
            abs(float(left_shoulder[0]) - float(right_shoulder[0]))
            if is_point3(left_shoulder) and is_point3(right_shoulder)
            else 0.0
        )
        stance_ratio = (
            abs(float(ankles[0][0]) - float(ankles[1][0])) / shoulder_width
            if len(ankles) == 2 and shoulder_width >= body_span * 0.04
            else None
        )
        torso_orientation = source_pose_torso_orientation(
            vertical_fraction, hinge_ratio
        )
        labels = {
            "torsoOrientation": torso_orientation,
            "handHeight": source_pose_hand_height_label(
                wrist_y=wrist_y,
                nose_y=nose_y,
                hip_y=float(hip[1]),
                body_span=body_span,
            ),
            "kneeState": source_pose_knee_state(knee_angle),
            "stance": source_pose_stance_label(stance_ratio),
            "supportMode": (
                "standing"
                if source_pose_standing_posture(
                    joints,
                    knee_angles=knee_angles,
                    torso_orientation=torso_orientation,
                    body_span=body_span,
                    hip_y=float(hip[1]),
                    lower_y=lower_y,
                )
                else "unknown"
            ),
        }
        rows.append(
            {
                "bodySpan": body_span,
                "sourceTimeSec": parse_optional_float(frame.get("sourceTimeSec")),
                "torsoVerticalFraction": vertical_fraction,
                "torsoHingeRatio": hinge_ratio,
                "torsoAxisAngleDegrees": (
                    math.degrees(math.atan2(torso_dx, torso_dy))
                    if torso_dy > 1e-9
                    else 90.0
                ),
                "handHeightRatio": (
                    (wrist_y - float(hip[1])) / body_span
                    if wrist_y is not None
                    else None
                ),
                "kneeAngleDegrees": knee_angle,
                "stanceToShoulderWidthRatio": stance_ratio,
                "pelvisX": float(hip[0]),
                "pelvisY": float(hip[1]),
                "labels": labels,
            }
        )
    return rows


def source_pose_endpoint_features(frames: list[dict[str, Any]]) -> dict[str, Any]:
    if not frames:
        return {"available": False, "reason": "source_pose_endpoint_frames_missing"}
    joints = {
        name: source_pose_joint_median(frames, name)
        for name in (
            "nose",
            "left_shoulder",
            "right_shoulder",
            "shoulders",
            "left_wrist",
            "right_wrist",
            "left_hip",
            "right_hip",
            "pelvis",
            "left_knee",
            "right_knee",
            "left_ankle",
            "right_ankle",
        )
    }
    shoulder = joints["shoulders"] or source_pose_midpoint3(joints["left_shoulder"], joints["right_shoulder"])
    hip = joints["pelvis"] or source_pose_midpoint3(joints["left_hip"], joints["right_hip"])
    wrists = [point for point in (joints["left_wrist"], joints["right_wrist"]) if point is not None]
    ankles = [point for point in (joints["left_ankle"], joints["right_ankle"]) if point is not None]
    if shoulder is None or hip is None:
        return {"available": False, "reason": "source_pose_endpoint_torso_missing"}
    lower_y = max((point[1] for point in ankles), default=hip[1])
    upper_y = joints["nose"][1] if joints["nose"] is not None else shoulder[1]
    body_span = max(1e-6, lower_y - upper_y)

    wrist_y: float | None = (
        statistics.median(point[1] for point in wrists) if wrists else None
    )
    nose_y = joints["nose"][1] if joints["nose"] is not None else shoulder[1] - body_span * 0.12
    hand_height = source_pose_hand_height_label(
        wrist_y=wrist_y,
        nose_y=nose_y,
        hip_y=hip[1],
        body_span=body_span,
    )

    torso_dx = abs(shoulder[0] - hip[0])
    torso_dy = abs(shoulder[1] - hip[1])
    torso_length = max(1e-6, math.hypot(torso_dx, torso_dy))
    vertical_fraction = torso_dy / torso_length
    hinge_ratio = torso_dx / max(torso_dy, 1e-6)
    torso_orientation = source_pose_torso_orientation(vertical_fraction, hinge_ratio)

    knee_angles = [
        angle
        for angle in (
            source_pose_joint_angle_2d(joints["left_hip"], joints["left_knee"], joints["left_ankle"]),
            source_pose_joint_angle_2d(joints["right_hip"], joints["right_knee"], joints["right_ankle"]),
        )
        if angle is not None
    ]
    knee_angle = statistics.median(knee_angles) if knee_angles else None
    knee_state = source_pose_knee_state(knee_angle)

    shoulder_width = (
        abs(joints["left_shoulder"][0] - joints["right_shoulder"][0])
        if joints["left_shoulder"] is not None and joints["right_shoulder"] is not None
        else 0.0
    )
    if len(ankles) == 2 and shoulder_width >= body_span * 0.04:
        stance_ratio: float | None = abs(ankles[0][0] - ankles[1][0]) / shoulder_width
    else:
        stance_ratio = None
    stance = source_pose_stance_label(stance_ratio)

    boundary_support_motion = source_pose_endpoint_support_motion(
        frames,
        body_span=body_span,
    )
    # Feet below the pelvis also occur in seated poses. In particular, a
    # seated press has stationary legs, so dynamic support inference cannot
    # disambiguate it later. Require two straight, downward-extending thighs
    # for a standing posture; bent, foreshortened or hidden legs remain unknown
    # rather than manufacturing an explicit conflict with seated source review.
    standing_posture = source_pose_standing_posture(
        joints,
        knee_angles=knee_angles,
        torso_orientation=torso_orientation,
        body_span=body_span,
        hip_y=hip[1],
        lower_y=lower_y,
    )
    support_mode = "standing" if standing_posture else "unknown"
    if boundary_support_motion.get("commonBodyTranslation") is True:
        # Monocular normalized-image translation alone cannot distinguish
        # flight from a camera/scale change or a supported whole-body dip.
        # Preserve the anatomical posture classification unless contact/depth
        # evidence exists elsewhere; this signal remains diagnostic below.
        boundary_support_motion["supportInference"] = "ambiguous_2d_translation"

    sample_rows = source_pose_endpoint_sample_geometry(frames)
    label_fields = ("supportMode", "handHeight", "torsoOrientation", "kneeState", "stance")
    label_samples = {
        field: [str(row["labels"].get(field) or "unknown") for row in sample_rows]
        for field in label_fields
    }
    ambiguous_labels = sorted(
        field
        for field, values in label_samples.items()
        if len({value for value in values if value not in {"unknown", "any"}}) > 1
    )
    return {
        "available": True,
        "sampleCount": len(frames),
        "handHeight": hand_height,
        "torsoOrientation": torso_orientation,
        "kneeState": knee_state,
        "stance": stance,
        "supportMode": support_mode,
        "supportMotion": boundary_support_motion,
        "bodySpan": round(body_span, 6),
        "stanceToShoulderWidthRatio": round(stance_ratio, 4) if stance_ratio is not None else None,
        "medianJointPositions": {name: point for name, point in joints.items() if point is not None},
        "sampleGeometry": {
            "sampleCount": len(sample_rows),
            "torsoVerticalFraction": _source_pose_measurement_summary(
                [row["torsoVerticalFraction"] for row in sample_rows]
            ),
            "torsoHingeRatio": _source_pose_measurement_summary(
                [row["torsoHingeRatio"] for row in sample_rows]
            ),
            "torsoAxisAngleDegrees": _source_pose_measurement_summary(
                [row["torsoAxisAngleDegrees"] for row in sample_rows]
            ),
            "handHeightRatio": _source_pose_measurement_summary(
                [row["handHeightRatio"] for row in sample_rows]
            ),
            "kneeAngleDegrees": _source_pose_measurement_summary(
                [row["kneeAngleDegrees"] for row in sample_rows]
            ),
            "stanceToShoulderWidthRatio": _source_pose_measurement_summary(
                [row["stanceToShoulderWidthRatio"] for row in sample_rows]
            ),
            "pelvisX": _source_pose_measurement_summary(
                [row["pelvisX"] for row in sample_rows]
            ),
            "pelvisY": _source_pose_measurement_summary(
                [row["pelvisY"] for row in sample_rows]
            ),
            "bodySpan": _source_pose_measurement_summary(
                [row["bodySpan"] for row in sample_rows]
            ),
        },
        "labelSamples": label_samples,
        "ambiguousLabels": ambiguous_labels,
        # The boundary-most samples anchor the endpoint to the actual cut.
        # Window medians describe an interior pose; these rows let a consumer
        # compare the two sides of the loop seam without that time shift.
        "firstSampleGeometry": sample_rows[0] if sample_rows else None,
        "lastSampleGeometry": sample_rows[-1] if sample_rows else None,
    }


def source_pose_endpoint_support_motion(
    frames: list[dict[str, Any]],
    *,
    body_span: float,
) -> dict[str, Any]:
    """Distinguish a supported boundary from whole-body flight in 2D pose."""

    if len(frames) < 2 or body_span <= 1e-6:
        return {"available": False, "reason": "insufficient_boundary_motion_samples"}

    def joint_center_y(frame: dict[str, Any], names: tuple[str, ...]) -> float | None:
        joints = frame.get("joints")
        if not isinstance(joints, dict):
            return None
        values = [
            float(point[1])
            for name in names
            if is_point3(point := joints.get(name))
        ]
        return statistics.median(values) if values else None

    first = frames[0]
    last = frames[-1]
    first_ankle_y = joint_center_y(first, ("left_ankle", "right_ankle"))
    last_ankle_y = joint_center_y(last, ("left_ankle", "right_ankle"))
    first_pelvis_y = joint_center_y(first, ("pelvis", "left_hip", "right_hip"))
    last_pelvis_y = joint_center_y(last, ("pelvis", "left_hip", "right_hip"))
    if None in (first_ankle_y, last_ankle_y, first_pelvis_y, last_pelvis_y):
        return {"available": False, "reason": "boundary_support_joints_missing"}

    ankle_delta_ratio = (last_ankle_y - first_ankle_y) / body_span
    pelvis_delta_ratio = (last_pelvis_y - first_pelvis_y) / body_span
    same_direction = ankle_delta_ratio * pelvis_delta_ratio > 0.0
    common_body_translation = bool(
        same_direction
        and abs(ankle_delta_ratio) >= 0.16
        and abs(pelvis_delta_ratio) >= 0.12
        and abs(ankle_delta_ratio - pelvis_delta_ratio) <= 0.16
    )
    return {
        "available": True,
        "ankleVerticalDeltaBodyRatio": round(ankle_delta_ratio, 6),
        "pelvisVerticalDeltaBodyRatio": round(pelvis_delta_ratio, 6),
        "commonBodyTranslation": common_body_translation,
    }


def contract_requires_distinct_external_support_end_state(
    contract: dict[str, Any] | None,
) -> bool:
    """Identify one-way transitions whose endpoint is on a different support.

    Pose labels such as ``standing`` intentionally describe anatomy, not the
    floor, step, platform, or apparatus carrying that pose.  The free-text
    endpoint states retain that distinction, so use their *difference* rather
    than an exercise-name lookup.  This covers any transition onto/off an
    elevated or otherwise distinct external support.
    """

    if not isinstance(contract, dict) or contract_completion_mode(contract) != "distinct_end_state":
        return False
    start_state = " ".join(
        str(value or "").casefold()
        for value in (
            contract.get("validStartState"),
            (contract.get("movementTopology") or {}).get("startState", {}).get("label")
            if isinstance(contract.get("movementTopology"), dict)
            else None,
        )
    )
    end_state = " ".join(
        str(value or "").casefold()
        for value in (
            contract.get("validEndState"),
            (contract.get("movementTopology") or {}).get("endState", {}).get("label")
            if isinstance(contract.get("movementTopology"), dict)
            else None,
        )
    )
    support_markers = (
        " on top of ",
        " onto ",
        " off of ",
        " elevated support",
        " raised support",
        " raised surface",
        " elevated surface",
        " platform",
        " step",
        " bench",
        " box",
    )
    start_markers = {marker for marker in support_markers if marker in f" {start_state} "}
    end_markers = {marker for marker in support_markers if marker in f" {end_state} "}
    return bool(start_markers != end_markers and (start_markers or end_markers))


DETERMINISTIC_SUPPORT_MIN_SAMPLE_COUNT = 5
SOURCE_POSE_SUPPORT_STATIONARY_CHUNK_RANGE_RATIO_THRESHOLD = 0.12
SOURCE_POSE_SUPPORT_STATIONARY_ENDPOINT_RATIO_THRESHOLD = 0.08
SOURCE_POSE_CONTACT_LOCAL_RANGE_RATIO_THRESHOLD = 0.055
SOURCE_POSE_CONTACT_GROUND_HEIGHT_RATIO_THRESHOLD = 0.10
SOURCE_POSE_FOREFOOT_REACH_RATIO = 0.25
SOURCE_POSE_CONTACT_MIN_SAMPLE_COUNT = 4
# Foot contact can change within a normal step. Source-pose observations farther
# apart than this cannot establish that support remained continuous between them.
SOURCE_POSE_SUPPORT_MAX_OBSERVATION_GAP_SECONDS = 0.5


def contract_completion_mode(contract: dict[str, Any] | None) -> str:
    prompt_contract = exercise_motion_contract_for_prompt(contract)
    contract_payload = prompt_contract if isinstance(prompt_contract, dict) else contract
    if not isinstance(contract_payload, dict):
        return ""
    topology = contract_payload.get("movementTopology")
    topology_mode = topology.get("completionMode") if isinstance(topology, dict) else None
    return slugify(str(contract_payload.get("completionMode") or topology_mode or "")).replace("-", "_")


def source_pose_midpoint3(left: list[float] | None, right: list[float] | None) -> list[float] | None:
    if left is not None and right is not None:
        return [
            (left[0] + right[0]) * 0.5,
            (left[1] + right[1]) * 0.5,
            (left[2] + right[2]) * 0.5,
        ]
    return left or right


def source_pose_temporal_foot_contacts(
    frames: list[dict[str, Any]],
    *,
    joint_name: str,
    body_span: float,
    shared_ground_y: float,
    moving_ankle_samples: frozenset[int] = frozenset(),
) -> list[dict[str, Any]]:
    """Detect stance intervals without treating the whole clip as one contact.

    The exact source gate already requires a stable camera. A rolling source-pixel
    range therefore separates detector jitter from a planted ankle, while the
    ankle's lower-envelope check avoids locking a briefly stationary lifted foot.
    Ratios, rather than source frame numbers, make the evidence portable to the
    independently sampled RECONSTRUCTION/Wear timeline.
    """
    if len(frames) < SOURCE_POSE_CONTACT_MIN_SAMPLE_COUNT or body_span <= 1e-6:
        return []
    points: list[list[float] | None] = []
    for frame in frames:
        joints = frame.get("joints") if isinstance(frame, dict) else None
        point = joints.get(joint_name) if isinstance(joints, dict) else None
        points.append([float(point[0]), float(point[1])] if is_point3(point) else None)
    observed_y = sorted(point[1] for point in points if point is not None)
    if len(observed_y) < SOURCE_POSE_CONTACT_MIN_SAMPLE_COUNT:
        return []
    stationary: list[bool] = []
    local_ranges: list[float | None] = []
    for index, point in enumerate(points):
        if point is None:
            stationary.append(False)
            local_ranges.append(None)
            continue
        window = [
            sample
            for sample in points[max(0, index - 2) : min(len(points), index + 3)]
            if sample is not None
        ]
        if len(window) < 3:
            stationary.append(False)
            local_ranges.append(None)
            continue
        x_range = max(sample[0] for sample in window) - min(sample[0] for sample in window)
        y_range = max(sample[1] for sample in window) - min(sample[1] for sample in window)
        local_range_ratio = math.hypot(x_range, y_range) / body_span
        near_ground = point[1] >= shared_ground_y - body_span * SOURCE_POSE_CONTACT_GROUND_HEIGHT_RATIO_THRESHOLD
        stationary.append(
            index not in moving_ankle_samples and near_ground
            and local_range_ratio <= SOURCE_POSE_CONTACT_LOCAL_RANGE_RATIO_THRESHOLD
        )
        local_ranges.append(local_range_ratio)

    # Bridge one missed detector sample inside an otherwise stable stance.
    for index in range(1, len(stationary) - 1):
        if (index not in moving_ankle_samples and not stationary[index] and stationary[index - 1]
                and stationary[index + 1] and points[index] is not None):
            stationary[index] = True

    intervals: list[dict[str, Any]] = []
    start: int | None = None
    for index in range(len(stationary) + 1):
        active = index < len(stationary) and stationary[index]
        if active and start is None:
            start = index
        if active or start is None:
            continue
        end = index - 1
        if end - start + 1 >= SOURCE_POSE_CONTACT_MIN_SAMPLE_COUNT:
            interval_ranges = [
                value for value in local_ranges[start : end + 1] if value is not None
            ]
            median_range = statistics.median(interval_ranges) if interval_ranges else None
            range_confidence = (
                clamp_unit(1.0 - median_range / SOURCE_POSE_CONTACT_LOCAL_RANGE_RATIO_THRESHOLD)
                if median_range is not None
                else 0.0
            )
            coverage_confidence = min(1.0, (end - start + 1) / 8.0)
            interval_points = [point for point in points[start:end + 1] if point is not None]
            chunk_size = max(1, len(interval_points) // 3)
            first_center = [statistics.median(p[axis] for p in interval_points[:chunk_size]) for axis in range(2)]
            last_center = [statistics.median(p[axis] for p in interval_points[-chunk_size:]) for axis in range(2)]
            stationary_episode = math.dist(first_center, last_center) / body_span <= SOURCE_POSE_SUPPORT_STATIONARY_ENDPOINT_RATIO_THRESHOLD
            intervals.append(
                {
                    "jointName": joint_name,
                    "supportKind": "foot",
                    "sourceStartSample": start,
                    "sourceEndSample": end,
                    "sourceStartTimeSec": frames[start].get("sourceTimeSec", frames[start].get("timeSec")),
                    "sourceEndTimeSec": frames[end].get("sourceTimeSec", frames[end].get("timeSec")),
                    "sourceTimeBasis": "absolute_source_video",
                    "startRatio": start / max(1, len(frames) - 1),
                    "endRatio": end / max(1, len(frames) - 1),
                    "confidence": 0.55 + 0.45 * range_confidence * coverage_confidence,
                    "sampleCount": end - start + 1,
                    "medianLocalRangeRatio": median_range,
                    # Small local velocity can still accumulate into a real
                    # surface slide across a long interval.
                    "contactMotion": "stationary" if stationary_episode else "sliding",
                }
            )
        start = None
    return intervals


def _distal_ankle_motion_policy_applies(contract):
    spec = observable_motion_spec_for_contract(contract) if isinstance(contract, dict) else None
    return bool(spec and spec.get('motionPattern') == 'distal_limb_vertical'
                and observable_motion_spec_requires_return(contract))


def _returning_ankle_lift_samples(frames, joint_name, body_span, image_height):
    """Qualify sustained lift separately from short-window ankle stationarity."""
    if not isinstance(image_height, (int, float)) or not math.isfinite(image_height) or image_height <= 0.:
        return frozenset()
    values = []
    for frame in frames:
        if not isinstance(frame, dict):
            return frozenset()
        point = (frame.get('joints') or {}).get(joint_name)
        confidence = parse_optional_float((frame.get('jointConfidence') or {}).get(joint_name))
        if (not is_point3(point) or not 0. <= float(point[1]) <= 1.
                or confidence is None or not math.isfinite(confidence) or confidence < .5):
            return frozenset()
        values.append(float(point[1]))
    signal = phase_track_signal_evidence(values)
    if not signal.get('resolved') or not signal.get('returnAdmissionResolved'):
        return frozenset()
    smoothed = signal['smoothedValues']
    if not complete_repetition(smoothed)[0]:
        return frozenset()
    # Image y points down. Only a lift relative to both stance endpoints
    # contradicts this ankle plant. Require clearance above both the measured
    # noise envelope and a few pixels of detector ambiguity.
    endpoint = signal['endpointSampleCount']
    base = min(statistics.median(smoothed[:endpoint]), statistics.median(smoothed[-endpoint:]))
    uncertainty = max(3. / image_height, .01 * body_span, 3. * signal['noiseEnvelope'])
    lift = [index for index, value in enumerate(smoothed) if base - value > uncertainty]
    if len(lift) < SOURCE_POSE_CONTACT_MIN_SAMPLE_COUNT:
        return frozenset()
    return frozenset(range(lift[0], lift[-1] + 1))


def source_pose_temporal_forefoot_contacts(
    frames: list[dict[str, Any]],
    *,
    ankle_name: str,
    body_span: float,
    shared_ground_y: float,
    excluded_sample_indexes: set[int] | None = None,
) -> list[dict[str, Any]]:
    """Infer toe contact when a moving heel keeps the ankle above the floor.

    COCO-style source pose has ankles but no toe landmarks. An ankle within
    one anatomical foot reach of the support plane can therefore represent a
    planted forefoot even while the heel and ankle move.
    """
    if len(frames) < SOURCE_POSE_CONTACT_MIN_SAMPLE_COUNT or body_span <= 1e-6:
        return []
    points: list[list[float] | None] = []
    for frame in frames:
        joints = frame.get("joints") if isinstance(frame, dict) else None
        point = joints.get(ankle_name) if isinstance(joints, dict) else None
        points.append(
            [float(point[0]), float(point[1])] if is_point3(point) else None
        )
    active: list[bool] = []
    for index, point in enumerate(points):
        window = [
            sample
            for sample in points[max(0, index - 2) : min(len(points), index + 3)]
            if sample is not None
        ]
        horizontal_range_ratio = (
            (max(sample[0] for sample in window) - min(sample[0] for sample in window))
            / body_span
            if len(window) >= 3
            else math.inf
        )
        active.append(bool(
            index not in (excluded_sample_indexes or set())
            and
            point is not None
            and point[1] >= shared_ground_y - body_span * SOURCE_POSE_FOREFOOT_REACH_RATIO
            and horizontal_range_ratio <= SOURCE_POSE_CONTACT_LOCAL_RANGE_RATIO_THRESHOLD
        ))
    intervals: list[dict[str, Any]] = []
    start: int | None = None
    for index in range(len(active) + 1):
        contact = index < len(active) and active[index]
        if contact and start is None:
            start = index
        if contact or start is None:
            continue
        end = index - 1
        sample_count = end - start + 1
        if sample_count >= SOURCE_POSE_CONTACT_MIN_SAMPLE_COUNT:
            intervals.append({
                "jointName": ankle_name.replace("_ankle", "_foot"),
                "supportKind": "forefoot",
                "verticalOnly": True,
                "sourceStartSample": start,
                "sourceEndSample": end,
                "startRatio": start / max(1, len(frames) - 1),
                "endRatio": end / max(1, len(frames) - 1),
                "confidence": 0.85,
                "sampleCount": sample_count,
            })
        start = None
    return intervals


def _stationary_contract_supports(
    frames: list[dict[str, Any]], body_span: float, joint_names: tuple[str, ...], support_kind: str,
) -> list[dict[str, Any]]:
    """Report stationary contract candidates without granting physical contact authority."""
    support_contacts = []
    for joint_name in joint_names:
        points = [
            [float(point[0]), float(point[1])]
            for frame in frames
            if isinstance(frame, dict)
            for joints in [frame.get("joints")]
            if isinstance(joints, dict)
            for point in [joints.get(joint_name)]
            if is_point3(point)
        ]
        if len(points) < DETERMINISTIC_SUPPORT_MIN_SAMPLE_COUNT:
            continue
        chunk_size = max(3, math.ceil(len(points) / 5))
        centers = [
            [statistics.median(point[axis] for point in chunk) for axis in range(2)]
            for start in range(0, len(points), chunk_size)
            if len(chunk := points[start : start + chunk_size]) >= 3
        ]
        if len(centers) < 2:
            continue
        center_range_ratio = math.hypot(
            max(point[0] for point in centers) - min(point[0] for point in centers),
            max(point[1] for point in centers) - min(point[1] for point in centers),
        ) / body_span
        endpoint_ratio = math.dist(centers[0], centers[-1]) / body_span
        if (
            center_range_ratio <= SOURCE_POSE_SUPPORT_STATIONARY_CHUNK_RANGE_RATIO_THRESHOLD
            and endpoint_ratio <= SOURCE_POSE_SUPPORT_STATIONARY_ENDPOINT_RATIO_THRESHOLD
        ):
            support_contacts.append(
                {
                    "jointName": joint_name,
                    "supportKind": support_kind,
                    "surfaceKind": "contract_inferred_support_surface",
                    "sourceStationarySupportCandidate": False,
                    "contactMotion": "unknown",
                    "startRatio": 0.0,
                    "endRatio": 1.0,
                    "confidence": 1.0,
                    "sourceChunkCenterRangeRatio": center_range_ratio,
                    "sourceEndpointDisplacementRatio": endpoint_ratio,
                }
            )
    return support_contacts


def source_pose_stationary_support_evidence(
    source_pose_payload: dict[str, Any],
    *,
    exercise_motion_contract: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Identify continuously stationary feet from the exact source pixels.

    RECONSTRUCTION drift must not decide whether a support was stationary.  We use robust
    chunk centers from the source 2D pose so detector jitter is tolerated while
    genuine travelling or distal-leg motion remains observable.
    """
    frames = source_pose_payload.get("frames")
    if not isinstance(frames, list) or len(frames) < DETERMINISTIC_SUPPORT_MIN_SAMPLE_COUNT:
        return {
            "source": "exact_selected_source_video_yolo_pose",
            "reason": "insufficient_source_pose_frames",
            "feet": {},
        }
    observation_times = []
    for frame in frames:
        if not isinstance(frame, dict):
            continue
        value = frame.get("sourceTimeSec", frame.get("timeSec"))
        if isinstance(value, (int, float)) and math.isfinite(float(value)):
            observation_times.append(float(value))
    observation_gaps = [
        current - previous
        for previous, current in zip(observation_times, observation_times[1:])
        if current > previous
    ]
    median_observation_gap_seconds = (
        statistics.median(observation_gaps) if observation_gaps else None
    )
    max_observation_gap_seconds = max(observation_gaps) if observation_gaps else None
    temporal_resolution_sufficient = bool(
        len(observation_times) == len(frames)
        and max_observation_gap_seconds is not None
        and max_observation_gap_seconds <= SOURCE_POSE_SUPPORT_MAX_OBSERVATION_GAP_SECONDS
    )
    body_spans: list[float] = []
    for frame in frames:
        joints = frame.get("joints") if isinstance(frame, dict) else None
        if not isinstance(joints, dict):
            continue
        points = [value for value in joints.values() if is_point3(value)]
        if points:
            y_values = [float(point[1]) for point in points]
            body_spans.append(max(y_values) - min(y_values))
    positive_body_spans = [value for value in body_spans if value > 1e-6]
    body_span = statistics.median(positive_body_spans) if positive_body_spans else 0.0
    if body_span <= 1e-6:
        return {
            "source": "exact_selected_source_video_yolo_pose",
            "reason": "invalid_source_pose_body_span",
            "feet": {},
        }

    # Image Y grows downward. Estimate one physical support plane from all
    # distal support candidates instead of deriving a separate "ground" from
    # each ankle. The latter made a stationary elevated foot (bench, box,
    # hanging strap) declare its own height to be the floor.
    support_candidate_y: list[float] = []
    for candidate_name in (
        "left_ankle",
        "right_ankle",
        "left_knee",
        "right_knee",
        "left_wrist",
        "right_wrist",
    ):
        candidate_points = [
            [float(point[0]), float(point[1])]
            for frame in frames
            if isinstance(frame, dict)
            for joints in [frame.get("joints")]
            if isinstance(joints, dict)
            for point in [joints.get(candidate_name)]
            if is_point3(point)
        ]
        if len(candidate_points) < DETERMINISTIC_SUPPORT_MIN_SAMPLE_COUNT:
            continue
        chunk_size = max(3, math.ceil(len(candidate_points) / 5))
        centers = [
            [
                statistics.median(point[0] for point in chunk),
                statistics.median(point[1] for point in chunk),
            ]
            for start in range(0, len(candidate_points), chunk_size)
            if len(chunk := candidate_points[start : start + chunk_size]) >= 3
        ]
        if len(centers) < 2:
            continue
        center_range = math.hypot(
            max(point[0] for point in centers) - min(point[0] for point in centers),
            max(point[1] for point in centers) - min(point[1] for point in centers),
        ) / body_span
        endpoint_range = math.dist(centers[0], centers[-1]) / body_span
        if (
            center_range <= SOURCE_POSE_SUPPORT_STATIONARY_CHUNK_RANGE_RATIO_THRESHOLD
            and endpoint_range <= SOURCE_POSE_SUPPORT_STATIONARY_ENDPOINT_RATIO_THRESHOLD
        ):
            support_candidate_y.extend(point[1] for point in candidate_points)
    start_constraints = (
        exercise_motion_contract.get("startPoseConstraints")
        if isinstance(exercise_motion_contract, dict)
        else None
    )
    end_constraints = (
        exercise_motion_contract.get("endPoseConstraints")
        if isinstance(exercise_motion_contract, dict)
        else None
    )
    endpoint_support_modes = {
        str(constraints.get("supportMode") or "").casefold()
        for constraints in (start_constraints, end_constraints)
        if isinstance(constraints, dict)
    }
    support_plane_evidence: dict[str, Any] = {"source": "whole_clip_stationary_distal_support"}
    if not support_candidate_y and endpoint_support_modes.intersection(
        {"standing", "floor", "ground"}
    ):
        # Standing establishes the lower ankle envelope as the floor even when
        # neither foot stays fixed for the entire clip. The temporal pass below
        # still decides which limb owns contact at each phase.
        support_candidate_y.extend(
            float(point[1])
            for frame in frames
            if isinstance(frame, dict)
            for joints in [frame.get("joints")]
            if isinstance(joints, dict)
            for joint_name in ("left_ankle", "right_ankle")
            for point in [joints.get(joint_name)]
            if is_point3(point)
        )
        if support_candidate_y:
            support_plane_evidence = {"source": "contract_endpoint_ground_support_mode"}
    if not support_candidate_y:
        ground_mode = str(
            exercise_motion_contract.get("groundContactMode") or ""
        ).casefold() if isinstance(exercise_motion_contract, dict) else ""
        if (ground_mode in {"continuous", "intermittent"}
                and not contract_requires_distinct_external_support_end_state(exercise_motion_contract)):
            # A whole-clip stationarity gate misses valid stance evidence in
            # transitions. Recover a plane only from a locally upright,
            # anatomically supported posture with both ankles visible and
            # stationary at a common lower envelope. Elevated/one-way external
            # supports stay unresolved when the contract identifies them.
            local_standing_indexes: set[int] = set()
            window_size = SOURCE_POSE_CONTACT_MIN_SAMPLE_COUNT
            for start in range(max(0, len(frames) - window_size + 1)):
                window = frames[start : start + window_size]
                ankle_pairs: list[tuple[list[float], list[float]]] = []
                for frame in window:
                    joints = frame.get("joints") if isinstance(frame, dict) else None
                    left = joints.get("left_ankle") if isinstance(joints, dict) else None
                    right = joints.get("right_ankle") if isinstance(joints, dict) else None
                    if not is_point3(left) or not is_point3(right):
                        ankle_pairs = []
                        break
                    ankle_pairs.append((
                        [float(left[0]), float(left[1])],
                        [float(right[0]), float(right[1])],
                    ))
                if len(ankle_pairs) != window_size:
                    continue
                features = source_pose_endpoint_features(window)
                if features.get("supportMode") != "standing":
                    continue
                if any(
                    math.hypot(
                        max(pair[side][0] for pair in ankle_pairs) - min(pair[side][0] for pair in ankle_pairs),
                        max(pair[side][1] for pair in ankle_pairs) - min(pair[side][1] for pair in ankle_pairs),
                    ) / body_span > SOURCE_POSE_CONTACT_LOCAL_RANGE_RATIO_THRESHOLD
                    for side in (0, 1)
                ):
                    continue
                if any(
                    abs(left[1] - right[1]) / body_span
                    > SOURCE_POSE_CONTACT_GROUND_HEIGHT_RATIO_THRESHOLD
                    for left, right in ankle_pairs
                ):
                    continue
                local_standing_indexes.update(range(start, start + window_size))
            support_candidate_y.extend(
                float(joints[joint_name][1])
                for index in sorted(local_standing_indexes)
                for joints in [frames[index].get("joints")]
                if isinstance(joints, dict)
                for joint_name in ("left_ankle", "right_ankle")
                if is_point3(joints.get(joint_name))
            )
            if support_candidate_y:
                support_plane_evidence = {
                    "source": "phase_local_standing_bilateral_ankle_lower_envelope",
                    "sampleIndexes": sorted(local_standing_indexes),
                    "groundContactMode": ground_mode,
                }
    if not support_candidate_y:
        return {
            "source": "exact_selected_source_video_yolo_pose",
            "reason": "source_pose_support_plane_unavailable",
            "feet": {},
        }
    support_candidate_y.sort()
    shared_ground_y = support_candidate_y[
        round((len(support_candidate_y) - 1) * 0.90)
    ]

    foot_evidence: dict[str, Any] = {}
    temporal_contacts: list[dict[str, Any]] = []
    distal_ankle_policy = _distal_ankle_motion_policy_applies(exercise_motion_contract)
    continuous_ground = (exercise_motion_contract or {}).get('groundContactMode') == 'continuous'
    for side in ("left", "right"):
        joint_name = f"{side}_ankle"
        points = []
        for frame in frames:
            joints = frame.get("joints") if isinstance(frame, dict) else None
            point = joints.get(joint_name) if isinstance(joints, dict) else None
            if is_point3(point):
                points.append([float(point[0]), float(point[1])])
        coverage_ratio = len(points) / len(frames)
        chunk_size = max(3, math.ceil(len(points) / 5)) if points else 3
        chunk_centers = [
            [
                statistics.median(point[0] for point in chunk),
                statistics.median(point[1] for point in chunk),
            ]
            for start in range(0, len(points), chunk_size)
            if len(chunk := points[start : start + chunk_size]) >= 3
        ]
        if len(chunk_centers) >= 2:
            x_range = max(point[0] for point in chunk_centers) - min(
                point[0] for point in chunk_centers
            )
            y_range = max(point[1] for point in chunk_centers) - min(
                point[1] for point in chunk_centers
            )
            chunk_center_range_ratio = math.hypot(x_range, y_range) / body_span
            endpoint_displacement_ratio = math.dist(
                chunk_centers[0], chunk_centers[-1]
            ) / body_span
        else:
            chunk_center_range_ratio = None
            endpoint_displacement_ratio = None
        moving_ankle_samples = (_returning_ankle_lift_samples(
            frames, joint_name, body_span, source_pose_payload.get('imageHeight'))
            if distal_ankle_policy and temporal_resolution_sufficient
            and source_pose_payload.get('coordinateSpace') == 'normalized_image_xy' else frozenset())
        contact_intervals = (
            source_pose_temporal_foot_contacts(
                frames,
                joint_name=joint_name,
                body_span=body_span,
                shared_ground_y=shared_ground_y,
                moving_ankle_samples=moving_ankle_samples,
            )
            if temporal_resolution_sufficient
            else []
        )
        temporal_contacts.extend(contact_intervals)
        if temporal_resolution_sufficient and (
            endpoint_support_modes.intersection({"standing", "floor", "ground"})
            or (continuous_ground and moving_ankle_samples)
        ):
            ankle_contact_indexes = {
                index
                for interval in contact_intervals
                for index in range(
                    int(interval["sourceStartSample"]),
                    int(interval["sourceEndSample"]) + 1,
                )
            }
            temporal_contacts.extend(source_pose_temporal_forefoot_contacts(
                frames,
                ankle_name=joint_name,
                body_span=body_span,
                shared_ground_y=shared_ground_y,
                excluded_sample_indexes=ankle_contact_indexes,
            ))
        temporal_coverage_ratio = sum(
            int(interval["sampleCount"]) for interval in contact_intervals
        ) / len(frames)
        contact_gap_seconds = [
            max(0, int(right["sourceStartSample"]) - int(left["sourceEndSample"]) - 1)
            * float(median_observation_gap_seconds or math.inf)
            for left, right in zip(contact_intervals, contact_intervals[1:])
        ]
        contact_restart_displacement_ratios: list[float] = []
        for left, right in zip(contact_intervals, contact_intervals[1:]):
            left_frame = frames[int(left["sourceEndSample"])]
            right_frame = frames[int(right["sourceStartSample"])]
            left_joints = left_frame.get("joints") if isinstance(left_frame, dict) else None
            right_joints = right_frame.get("joints") if isinstance(right_frame, dict) else None
            left_point = left_joints.get(joint_name) if isinstance(left_joints, dict) else None
            right_point = right_joints.get(joint_name) if isinstance(right_joints, dict) else None
            if is_point3(left_point) and is_point3(right_point):
                contact_restart_displacement_ratios.append(
                    math.dist(
                        [float(left_point[0]), float(left_point[1])],
                        [float(right_point[0]), float(right_point[1])],
                    )
                    / body_span
                )
        contact_intervals_are_continuous = bool(
            len(contact_intervals) == 1
            or (
                len(contact_intervals) > 1
                and contact_gap_seconds
                and max(contact_gap_seconds) <= SOURCE_POSE_SUPPORT_MAX_OBSERVATION_GAP_SECONDS
                and len(contact_restart_displacement_ratios) == len(contact_gap_seconds)
                and max(contact_restart_displacement_ratios)
                <= SOURCE_POSE_CONTACT_LOCAL_RANGE_RATIO_THRESHOLD
            )
        )
        continuous_support = bool(
            not moving_ankle_samples and coverage_ratio >= 0.60
            and chunk_center_range_ratio is not None
            and endpoint_displacement_ratio is not None
            and chunk_center_range_ratio
            <= SOURCE_POSE_SUPPORT_STATIONARY_CHUNK_RANGE_RATIO_THRESHOLD
            and endpoint_displacement_ratio
            <= SOURCE_POSE_SUPPORT_STATIONARY_ENDPOINT_RATIO_THRESHOLD
            and temporal_coverage_ratio >= 0.70
            # Brief detector gaps may split one stationary support. Merge only
            # when the time gap is already within the supported observation
            # cadence and the contact resumes at the same physical anchor.
            # A real stance adjustment therefore remains temporal.
            and contact_intervals_are_continuous
        )
        foot_evidence[side] = {
            "jointName": joint_name,
            "continuousSupport": continuous_support,
            "sampleCount": len(points),
            "coverageRatio": coverage_ratio,
            "chunkCenterCount": len(chunk_centers),
            "chunkCenterRangeRatio": chunk_center_range_ratio,
            "endpointDisplacementRatio": endpoint_displacement_ratio,
            "temporalContactCoverageRatio": temporal_coverage_ratio,
            "maxContactGapSeconds": max(contact_gap_seconds) if contact_gap_seconds else 0.0,
            "maxContactRestartDisplacementRatio": (
                max(contact_restart_displacement_ratios)
                if contact_restart_displacement_ratios
                else 0.0
            ),
            "contactIntervals": contact_intervals,
            **({'returningAnkleLiftSampleRange': [min(moving_ankle_samples), max(moving_ankle_samples)]}
               if moving_ankle_samples else {}),
        }
    support_contacts: list[dict[str, Any]] = []
    contract_text = " ".join(
        str(exercise_motion_contract.get(key) or "")
        for key in ("validStartState", "validEndState", "advisoryText")
    ).casefold() if isinstance(exercise_motion_contract, dict) else ""
    torso_orientation = (
        str(start_constraints.get("torsoOrientation") or "").casefold()
        if isinstance(start_constraints, dict)
        else ""
    )
    # Contract posture and stationarity propose contacts, not physical anchors.
    if endpoint_support_modes.intersection({"hanging", "suspended"}):
        support_contacts.extend(_stationary_contract_supports(
            frames, body_span, ("left_wrist", "right_wrist"), "external_anchor",
        ))
    # A seated body has an external support at the pelvis even while both feet
    # and legs move continuously (cycling, rowing, seated machines, etc.).
    # Keep the stationary pelvis as advisory until actual contact is observed.
    if "seated" in endpoint_support_modes:
        support_contacts.extend(_stationary_contract_supports(
            frames, body_span, ("pelvis",), "external_surface",
        ))
    has_external_body_support = bool(
        any(token in contract_text for token in (" on a ", " on the ", "against ", "supported by "))
        and torso_orientation in {"horizontal", "inclined", "declined"}
    )
    if has_external_body_support:
        support_contacts.extend(_stationary_contract_supports(
            frames, body_span, ("left_shoulder", "right_shoulder", "left_hip", "right_hip"),
            "external_surface",
        ))
    return {
        "source": "exact_selected_source_video_yolo_pose",
        "reason": (
            "source_pose_stationary_support_measurement"
            if temporal_resolution_sufficient
            else "insufficient_source_pose_temporal_resolution_for_support"
        ),
        "bodySpan": body_span,
        "sharedSupportPlaneY": shared_ground_y,
        "supportPlaneEvidence": support_plane_evidence,
        "temporalResolutionSufficient": temporal_resolution_sufficient,
        "maxObservationGapSeconds": max_observation_gap_seconds,
        "maxSupportedObservationGapSeconds": SOURCE_POSE_SUPPORT_MAX_OBSERVATION_GAP_SECONDS,
        "chunkCenterRangeRatioThreshold": SOURCE_POSE_SUPPORT_STATIONARY_CHUNK_RANGE_RATIO_THRESHOLD,
        "endpointDisplacementRatioThreshold": SOURCE_POSE_SUPPORT_STATIONARY_ENDPOINT_RATIO_THRESHOLD,
        "localContactRangeRatioThreshold": SOURCE_POSE_CONTACT_LOCAL_RANGE_RATIO_THRESHOLD,
        "contactGroundHeightRatioThreshold": SOURCE_POSE_CONTACT_GROUND_HEIGHT_RATIO_THRESHOLD,
        "forefootReachRatio": SOURCE_POSE_FOREFOOT_REACH_RATIO,
        "contacts": temporal_contacts,
        "supportContacts": support_contacts,
        "feet": foot_evidence,
        **({'sourcePoseDistalAnklePolicyVersion': 1} if distal_ankle_policy else {}),
    }
