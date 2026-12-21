"""Anatomical track, joint angle, bone length and distal step measurements."""
from __future__ import annotations

import math
import statistics
from typing import Any

from ...contracts.kinematic_policy import DISTAL_STEP_BODY_RATIO, DISTAL_STEP_SPIKE_RATIO
from ...contracts.measurement_values import clamp_unit, is_point3


KINEMATIC_DISTAL_STEP_SPIKE_RATIO = DISTAL_STEP_SPIKE_RATIO
KINEMATIC_DISTAL_STEP_BODY_RATIO = DISTAL_STEP_BODY_RATIO
KINEMATIC_COORDINATED_SNAP_BODY_RATIO = 0.12
KINEMATIC_ANGLE_STEP_DEGREES = 25.0
KINEMATIC_ISOLATED_SPIKE_SEVERE_MULTIPLIER = 1.25
KINEMATIC_PERSISTENT_SPIKE_MIN_COUNT = 2
KINEMATIC_BONE_LENGTH_VARIATION_RATIO = 0.18
KINEMATIC_BONE_LENGTH_BODY_RATIO = 0.06


def joint_angle_from_payload(
    joints: dict[str, Any],
    start_joint: str,
    mid_joint: str,
    end_joint: str,
) -> float | None:
    start = joints.get(start_joint)
    mid = joints.get(mid_joint)
    end = joints.get(end_joint)
    if not is_point3(start) or not is_point3(mid) or not is_point3(end):
        return None
    return joint_angle_degrees(
        [float(start[0]), float(start[1]), float(start[2])],
        [float(mid[0]), float(mid[1]), float(mid[2])],
        [float(end[0]), float(end[1]), float(end[2])],
    )


def skeleton_joint_tracks_and_body_height(
    frames: list[dict[str, Any]],
    joint_names: list[str],
) -> tuple[dict[str, list[list[float]]], float]:
    joint_tracks: dict[str, list[list[float]]] = {joint_name: [] for joint_name in joint_names}
    frame_body_spans: list[float] = []
    for frame in frames:
        joints = frame.get("joints")
        frame_points: list[list[float]] = []
        if isinstance(joints, dict):
            for joint_name in joint_names:
                point = joints.get(joint_name)
                if is_point3(point):
                    point3 = [float(point[0]), float(point[1]), float(point[2])]
                    joint_tracks[joint_name].append(point3)
                    frame_points.append(point3)
        if frame_points:
            axis_ranges = [
                max(point[axis] for point in frame_points)
                - min(point[axis] for point in frame_points)
                for axis in range(3)
            ]
            frame_body_spans.append(math.sqrt(sum(value * value for value in axis_ranges)))
    return joint_tracks, statistics.median(frame_body_spans) if frame_body_spans else 0.0


def compute_distal_step_spike_metrics(
    joint_tracks: dict[str, list[list[float]]],
    *,
    root_joint: str,
    body_height: float,
    fps: float = 30.,
) -> dict[str, Any]:
    root_points = joint_tracks.get(root_joint, [])
    if not root_points:
        return {
            "severe": False,
            "score": 1.0,
            "maxSeverity": 0.0,
            "maxUncoordinatedSeverity": 0.0,
            "maxStepRatio": 0.0,
            "maxStepBodyRatio": 0.0,
            "joint": None,
            "frameIndex": None,
            "coordinatedCounterpartMotion": False,
        }
    candidates = [
        joint_name
        for joint_name in joint_tracks
        if is_distal_plausibility_joint(joint_name)
    ]
    max_step_ratio = 0.0
    max_step_body_ratio = 0.0
    max_severity = 0.0
    max_uncoordinated_severity = 0.0
    max_coordinated_snap_severity = 0.0
    max_joint = None
    max_frame_index = None
    max_step_coordinated_counterpart_motion = False
    threshold_exceedance_count = 0
    max_consecutive_threshold_exceedance_count = 0
    for joint_name in candidates:
        points = joint_tracks[joint_name]
        if len(points) != len(root_points) or len(points) < 3:
            continue
        relative_points = [
            [point[axis] - root_point[axis] for axis in range(3)]
            for point, root_point in zip(points, root_points)
        ]
        steps = [
            point_distance(relative_points[index], relative_points[index - 1])
            for index in range(1, len(relative_points))
        ]
        positive_steps = [step for step in steps if step > 1e-7]
        if len(positive_steps) < 2:
            continue
        median_step = statistics.median(positive_steps)
        if median_step <= 1e-7:
            continue
        consecutive_threshold_exceedance_count = 0
        for index, step in enumerate(steps, start=1):
            step_ratio = step / median_step
            step_body_ratio = step / body_height
            severity = min(
                step_ratio / KINEMATIC_DISTAL_STEP_SPIKE_RATIO,
                step_body_ratio / KINEMATIC_DISTAL_STEP_BODY_RATIO,
            )
            coordinated_counterpart_motion = distal_step_has_coordinated_counterpart(
                joint_name,
                index,
                relative_points=relative_points,
                joint_tracks=joint_tracks,
                root_points=root_points,
            )
            if severity >= 1.0 and not coordinated_counterpart_motion:
                threshold_exceedance_count += 1
                consecutive_threshold_exceedance_count += 1
                max_consecutive_threshold_exceedance_count = max(
                    max_consecutive_threshold_exceedance_count,
                    consecutive_threshold_exceedance_count,
                )
            else:
                consecutive_threshold_exceedance_count = 0
            if not coordinated_counterpart_motion:
                max_uncoordinated_severity = max(max_uncoordinated_severity, severity)
            else:
                # Coordination discounts ordinary fast motion, not a large
                # simultaneous tracking displacement of both limbs.
                max_coordinated_snap_severity = max(
                    max_coordinated_snap_severity,
                    min(step_ratio / KINEMATIC_DISTAL_STEP_SPIKE_RATIO,
                        step_body_ratio / KINEMATIC_COORDINATED_SNAP_BODY_RATIO),
                )
            if severity > max_severity:
                max_severity = severity
                max_step_ratio = step_ratio
                max_step_body_ratio = step_body_ratio
                max_joint = joint_name
                max_frame_index = index
                max_step_coordinated_counterpart_motion = coordinated_counterpart_motion
    severe = (
        max_uncoordinated_severity >= KINEMATIC_ISOLATED_SPIKE_SEVERE_MULTIPLIER
        or max_coordinated_snap_severity >= KINEMATIC_ISOLATED_SPIKE_SEVERE_MULTIPLIER
        or max_consecutive_threshold_exceedance_count >= KINEMATIC_PERSISTENT_SPIKE_MIN_COUNT
    )
    from .motion_metrics import track_discontinuity_metrics
    discontinuity = track_discontinuity_metrics(joint_tracks, root_joint=root_joint, fps=fps, body_height=body_height)
    severe = discontinuity['severe']
    score = 0.0 if severe else 1.0
    return {
        "discontinuity": discontinuity,
        "severe": severe,
        "score": score,
        "maxSeverity": max_severity,
        "maxUncoordinatedSeverity": max_uncoordinated_severity,
        "maxCoordinatedSnapSeverity": max_coordinated_snap_severity,
        "maxStepRatio": max_step_ratio,
        "maxStepBodyRatio": max_step_body_ratio,
        "joint": max_joint,
        "frameIndex": max_frame_index,
        "coordinatedCounterpartMotion": max_step_coordinated_counterpart_motion,
        "thresholdExceedanceCount": threshold_exceedance_count,
        "maxConsecutiveThresholdExceedanceCount": max_consecutive_threshold_exceedance_count,
        "isolatedSpikeSevereMultiplier": KINEMATIC_ISOLATED_SPIKE_SEVERE_MULTIPLIER,
        "ratioThreshold": KINEMATIC_DISTAL_STEP_SPIKE_RATIO,
        "bodyRatioThreshold": KINEMATIC_DISTAL_STEP_BODY_RATIO,
    }


def distal_step_has_coordinated_counterpart(
    joint_name: str,
    frame_index: int,
    *,
    relative_points: list[list[float]],
    joint_tracks: dict[str, list[list[float]]],
    root_points: list[list[float]],
) -> bool:
    """Distinguish coordinated limb motion from an isolated tracking jump."""
    chain_neighbor_joint_name = distal_terminal_chain_neighbor_joint(joint_name)
    if chain_neighbor_joint_name and joint_step_moves_coherently(
        chain_neighbor_joint_name,
        frame_index,
        reference_relative_points=relative_points,
        joint_tracks=joint_tracks,
        root_points=root_points,
    ):
        return True
    if joint_name.startswith("left_"):
        counterpart_name = f"right_{joint_name.removeprefix('left_')}"
    elif joint_name.startswith("right_"):
        counterpart_name = f"left_{joint_name.removeprefix('right_')}"
    else:
        return False
    return joint_step_moves_coherently(
        counterpart_name,
        frame_index,
        reference_relative_points=relative_points,
        joint_tracks=joint_tracks,
        root_points=root_points,
    )


def distal_terminal_chain_neighbor_joint(joint_name: str) -> str | None:
    if joint_name.endswith("_foot"):
        return joint_name.removesuffix("_foot") + "_ankle"
    if joint_name.endswith("_ankle"):
        return joint_name.removesuffix("_ankle") + "_foot"
    if joint_name.endswith("_hand"):
        return joint_name.removesuffix("_hand") + "_wrist"
    if joint_name.endswith("_wrist"):
        return joint_name.removesuffix("_wrist") + "_hand"
    return None


def joint_step_moves_coherently(
    joint_name: str,
    frame_index: int,
    *,
    reference_relative_points: list[list[float]],
    joint_tracks: dict[str, list[list[float]]],
    root_points: list[list[float]],
) -> bool:
    points = joint_tracks.get(joint_name, [])
    if (
        len(points) != len(root_points)
        or not 0 < frame_index < len(reference_relative_points)
    ):
        return False
    relative_previous = [
        points[frame_index - 1][axis] - root_points[frame_index - 1][axis]
        for axis in range(3)
    ]
    relative_current = [
        points[frame_index][axis] - root_points[frame_index][axis]
        for axis in range(3)
    ]
    movement = [
        reference_relative_points[frame_index][axis]
        - reference_relative_points[frame_index - 1][axis]
        for axis in range(3)
    ]
    related_movement = [
        relative_current[axis] - relative_previous[axis]
        for axis in range(3)
    ]
    previous_link_length = point_distance(
        reference_relative_points[frame_index - 1],
        relative_previous,
    )
    current_link_length = point_distance(
        reference_relative_points[frame_index],
        relative_current,
    )
    shorter_link_length = min(previous_link_length, current_link_length)
    if (
        shorter_link_length <= 1e-7
        or abs(current_link_length - previous_link_length) / shorter_link_length
        > KINEMATIC_BONE_LENGTH_VARIATION_RATIO
    ):
        return False
    movement_length = math.sqrt(sum(component * component for component in movement))
    related_length = math.sqrt(
        sum(component * component for component in related_movement)
    )
    if movement_length <= 1e-7 or related_length <= 1e-7:
        return False
    magnitude_ratio = related_length / movement_length
    if not 0.75 <= magnitude_ratio <= (1.0 / 0.75):
        return False
    direction_cosine = sum(
        component * related_component
        for component, related_component in zip(movement, related_movement)
    ) / (movement_length * related_length)
    return direction_cosine >= 0.8


def compute_joint_angle_step_metrics(joint_tracks: dict[str, list[list[float]]]) -> dict[str, Any]:
    max_angle_step = 0.0
    max_angle_name = None
    max_frame_index = None
    threshold_exceedance_count = 0
    max_consecutive_threshold_exceedance_count = 0
    for angle_name, start_joint, mid_joint, end_joint in kinematic_angle_specs():
        start_points = joint_tracks.get(start_joint, [])
        mid_points = joint_tracks.get(mid_joint, [])
        end_points = joint_tracks.get(end_joint, [])
        if not (len(start_points) == len(mid_points) == len(end_points)) or len(mid_points) < 3:
            continue
        angles = [
            joint_angle_degrees(start, mid, end)
            for start, mid, end in zip(start_points, mid_points, end_points)
        ]
        consecutive_threshold_exceedance_count = 0
        for index in range(1, len(angles)):
            if angles[index] is None or angles[index - 1] is None:
                consecutive_threshold_exceedance_count = 0
                continue
            angle_step = abs(float(angles[index]) - float(angles[index - 1]))
            if angle_step >= KINEMATIC_ANGLE_STEP_DEGREES:
                threshold_exceedance_count += 1
                consecutive_threshold_exceedance_count += 1
                max_consecutive_threshold_exceedance_count = max(
                    max_consecutive_threshold_exceedance_count,
                    consecutive_threshold_exceedance_count,
                )
            else:
                consecutive_threshold_exceedance_count = 0
            if angle_step > max_angle_step:
                max_angle_step = angle_step
                max_angle_name = angle_name
                max_frame_index = index
    severe = (
        max_angle_step >= KINEMATIC_ANGLE_STEP_DEGREES * KINEMATIC_ISOLATED_SPIKE_SEVERE_MULTIPLIER
        or max_consecutive_threshold_exceedance_count >= KINEMATIC_PERSISTENT_SPIKE_MIN_COUNT
    )
    score = clamp_unit(KINEMATIC_ANGLE_STEP_DEGREES / max(max_angle_step, KINEMATIC_ANGLE_STEP_DEGREES))
    return {
        "severe": severe,
        "score": score,
        "maxAngleStepDegrees": max_angle_step,
        "angle": max_angle_name,
        "frameIndex": max_frame_index,
        "thresholdExceedanceCount": threshold_exceedance_count,
        "maxConsecutiveThresholdExceedanceCount": max_consecutive_threshold_exceedance_count,
        "isolatedSpikeSevereMultiplier": KINEMATIC_ISOLATED_SPIKE_SEVERE_MULTIPLIER,
        "thresholdDegrees": KINEMATIC_ANGLE_STEP_DEGREES,
    }


def compute_bone_length_instability_metrics(
    joint_tracks: dict[str, list[list[float]]],
    *,
    body_height: float,
) -> dict[str, Any]:
    max_variation_ratio = 0.0
    max_variation_body_ratio = 0.0
    max_severity = 0.0
    max_bone = None
    for start_joint, end_joint in kinematic_bone_specs():
        start_points = joint_tracks.get(start_joint, [])
        end_points = joint_tracks.get(end_joint, [])
        if len(start_points) != len(end_points) or len(start_points) < 2:
            continue
        lengths = [
            point_distance(start, end)
            for start, end in zip(start_points, end_points)
        ]
        median_length = statistics.median(lengths)
        if median_length <= 1e-7:
            continue
        length_variation = max(lengths) - min(lengths)
        variation_ratio = length_variation / median_length
        variation_body_ratio = length_variation / body_height
        severity = min(
            variation_ratio / KINEMATIC_BONE_LENGTH_VARIATION_RATIO,
            variation_body_ratio / KINEMATIC_BONE_LENGTH_BODY_RATIO,
        )
        if severity > max_severity:
            max_severity = severity
            max_variation_ratio = variation_ratio
            max_variation_body_ratio = variation_body_ratio
            max_bone = f"{start_joint}:{end_joint}"
    severe = max_severity >= 1.0
    score = clamp_unit(1.0 / max(max_severity, 1.0))
    return {
        "severe": severe,
        "score": score,
        "maxSeverity": max_severity,
        "maxLengthVariationRatio": max_variation_ratio,
        "maxLengthVariationBodyRatio": max_variation_body_ratio,
        "bone": max_bone,
        "ratioThreshold": KINEMATIC_BONE_LENGTH_VARIATION_RATIO,
        "bodyRatioThreshold": KINEMATIC_BONE_LENGTH_BODY_RATIO,
    }


def is_distal_plausibility_joint(joint_name: str) -> bool:
    return any(
        joint_name.endswith(suffix)
        for suffix in ("_knee", "_ankle", "_foot", "_elbow", "_wrist", "_hand")
    )


def kinematic_angle_specs() -> tuple[tuple[str, str, str, str], ...]:
    return (
        ("left_knee", "left_hip", "left_knee", "left_ankle"),
        ("right_knee", "right_hip", "right_knee", "right_ankle"),
        ("left_ankle", "left_knee", "left_ankle", "left_foot"),
        ("right_ankle", "right_knee", "right_ankle", "right_foot"),
        ("left_elbow", "left_shoulder", "left_elbow", "left_wrist"),
        ("right_elbow", "right_shoulder", "right_elbow", "right_wrist"),
    )


def kinematic_bone_specs() -> tuple[tuple[str, str], ...]:
    return (
        ("left_hip", "left_knee"),
        ("left_knee", "left_ankle"),
        ("left_ankle", "left_foot"),
        ("right_hip", "right_knee"),
        ("right_knee", "right_ankle"),
        ("right_ankle", "right_foot"),
        ("left_shoulder", "left_elbow"),
        ("left_elbow", "left_wrist"),
        ("left_wrist", "left_hand"),
        ("right_shoulder", "right_elbow"),
        ("right_elbow", "right_wrist"),
        ("right_wrist", "right_hand"),
    )


def joint_angle_degrees(
    start: list[float],
    mid: list[float],
    end: list[float],
) -> float | None:
    start_vector = [start[axis] - mid[axis] for axis in range(3)]
    end_vector = [end[axis] - mid[axis] for axis in range(3)]
    start_length = point_length(start_vector)
    end_length = point_length(end_vector)
    if start_length <= 1e-9 or end_length <= 1e-9:
        return None
    alignment = sum(start_vector[axis] * end_vector[axis] for axis in range(3)) / (start_length * end_length)
    return math.degrees(math.acos(max(-1.0, min(1.0, alignment))))


def point_distance(left: list[float], right: list[float]) -> float:
    return math.sqrt(sum((left[axis] - right[axis]) ** 2 for axis in range(3)))


def point_length(point: list[float]) -> float:
    return math.sqrt(sum(component * component for component in point))
