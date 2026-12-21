"""Pose frame interpolation, rigid placement and fixed-camera geometry."""
from __future__ import annotations

import math
import statistics
from bisect import bisect_left
from typing import Any, Iterable


POSE_JOINTS = (
    "left_shoulder",
    "right_shoulder",
    "left_elbow",
    "right_elbow",
    "left_wrist",
    "right_wrist",
    "left_hip",
    "right_hip",
    "left_knee",
    "right_knee",
    "left_ankle",
    "right_ankle",
)
LOWER_BODY_JOINTS = frozenset(
    ("left_hip", "right_hip", "left_knee", "right_knee", "left_ankle", "right_ankle")
)
ANGLE_CHAINS = {
    "left_elbow": ("left_shoulder", "left_elbow", "left_wrist"),
    "right_elbow": ("right_shoulder", "right_elbow", "right_wrist"),
    "left_shoulder": ("left_elbow", "left_shoulder", "left_hip"),
    "right_shoulder": ("right_elbow", "right_shoulder", "right_hip"),
    "left_hip": ("left_shoulder", "left_hip", "left_knee"),
    "right_hip": ("right_shoulder", "right_hip", "right_knee"),
    "left_knee": ("left_hip", "left_knee", "left_ankle"),
    "right_knee": ("right_hip", "right_knee", "right_ankle"),
}
ALIGNMENT_JOINTS = (
    "left_shoulder",
    "right_shoulder",
    "left_hip",
    "right_hip",
    "left_knee",
    "right_knee",
)


def _global_similarity_transform(
    source_frames: list[dict[str, Any]],
    motion_frames: list[dict[str, Any]],
    *,
    horizontal_vector: tuple[float, float],
    mirror: bool,
    swap_bilateral: bool,
) -> tuple[float, float, float, float, float, float] | None:
    """Fit one fixed camera transform for the whole clip.

    A per-frame similarity fit can rotate an incorrect pose into the source
    independently at every timestamp, hiding reversed torso lean, missing root
    travel, and support-posture errors. Camera projection and framing are fixed
    properties of a source interval, so their transform must be fixed too.
    """

    source_fit: list[tuple[float, float]] = []
    motion_fit: list[tuple[float, float]] = []
    for source_frame in source_frames:
        motion_frame = _motion_frame_at_time(motion_frames, source_frame["time"])
        if motion_frame is None:
            continue
        source_joints = source_frame["joints"]
        motion_joints = motion_frame["joints"]
        for name in ALIGNMENT_JOINTS:
            motion_name = _bilateral_name(name, swap=swap_bilateral)
            if name not in source_joints or motion_name not in motion_joints:
                continue
            source_fit.append(source_joints[name])
            motion_fit.append(
                _project_motion_point(
                    motion_joints[motion_name],
                    horizontal_vector=horizontal_vector,
                    mirror=mirror,
                )
            )
    if len(source_fit) < 3:
        return None
    return _similarity_transform(motion_fit, source_fit)


def _bilateral_name(name: str, *, swap: bool) -> str:
    if not swap:
        return name
    if name.startswith("left_"):
        return f"right_{name[5:]}"
    if name.startswith("right_"):
        return f"left_{name[6:]}"
    return name


def _pose_frames(payload: dict[str, Any], *, source: bool, time_field: str | None = None) -> list[dict[str, Any]]:
    frames_value = payload.get("frames")
    if not isinstance(frames_value, list):
        return []
    horizontal_scale = 1.0
    if source and payload.get("coordinateSpace") == "normalized_image_xy":
        try:
            width, height = float(payload["imageWidth"]), float(payload["imageHeight"])
        except (KeyError, TypeError, ValueError):
            return []  # A normalized image without dimensions is not metric geometry.
        if not math.isfinite(width + height) or min(width, height) <= 0:
            return []
        horizontal_scale = width / height
    origin = float(payload.get("sourceTimeOriginSec", 0.0)) if source else 0.0
    frames: list[dict[str, Any]] = []
    for index, frame in enumerate(frames_value):
        if not isinstance(frame, dict) or not isinstance(frame.get("joints"), dict):
            continue
        joints = {
            str(name): point
            for name, value in frame["joints"].items()
            if (point := _point(value, dimensions=2 if source else 3)) is not None
        }
        if source:
            joints = {name: (point[0] * horizontal_scale, point[1]) for name, point in joints.items()}
        time_value = frame.get(time_field) if time_field and frame.get(time_field) is not None else (
            frame.get("sourceTimeSec") if source else frame.get("timeSec")
        )
        try:
            time_seconds = float(time_value) if time_value is not None else float(index)
        except (TypeError, ValueError):
            time_seconds = float(index)
        if not math.isfinite(time_seconds):
            continue
        confidence = frame.get("jointConfidence")
        confidence = {str(name): float(value) if isinstance(value, (float, int)) and math.isfinite(value) else 0.
                      for name, value in confidence.items()} if isinstance(confidence, dict) else {}
        if source:
            # Explicitly weak observations must not influence camera fitting or
            # spatial rejection either. Legacy absent confidence stays unknown.
            joints = {name: point for name, point in joints.items() if confidence.get(name, 1.) >= .35}
        frames.append({"time": time_seconds - origin, "joints": joints,
                       "jointConfidence": confidence})
    if not frames:
        return []
    frames.sort(key=lambda frame: frame["time"])
    start = frames[0]["time"]
    duration = frames[-1]["time"] - start
    for index, frame in enumerate(frames):
        frame["normalizedTime"] = (
            (frame["time"] - start) / duration
            if duration > 1e-9
            else index / max(1, len(frames) - 1)
        )
    return frames


def _motion_frame_at_time(frames: list[dict[str, Any]], time_seconds: float) -> dict[str, Any] | None:
    """Interpolate at the observed time without stretching or extrapolating coverage."""
    if not frames or time_seconds < frames[0]["time"] - 1e-8 or time_seconds > frames[-1]["time"] + 1e-8:
        return None
    index = bisect_left([frame["time"] for frame in frames], time_seconds)
    if index == 0:
        return frames[0]
    if index == len(frames):
        return frames[-1]
    left, right = frames[index - 1], frames[index]
    duration = right["time"] - left["time"]
    if duration <= 1e-9:
        return right
    ratio = (time_seconds - left["time"]) / duration
    return {"time": time_seconds, "joints": {
        name: tuple(a + ratio * (b - a) for a, b in zip(left["joints"][name], right["joints"][name]))
        for name in left["joints"].keys() & right["joints"].keys()
    }}


def _nearest_normalized_frame(
    frames: list[dict[str, Any]],
    normalized_time: float,
) -> dict[str, Any]:
    return min(frames, key=lambda frame: abs(float(frame["normalizedTime"]) - normalized_time))


def _point(value: Any, *, dimensions: int) -> tuple[float, ...] | None:
    if not isinstance(value, (list, tuple)) or len(value) < dimensions:
        return None
    try:
        point = tuple(float(value[index]) for index in range(dimensions))
    except (TypeError, ValueError):
        return None
    return point if all(math.isfinite(component) for component in point) else None


def _project_motion_point(
    point: tuple[float, ...],
    *,
    horizontal_axis: int | None = None,
    horizontal_vector: tuple[float, float] | None = None,
    mirror: bool,
) -> tuple[float, float]:
    camera = _motion_point_in_camera_frame(
        point,
        horizontal_axis=horizontal_axis,
        horizontal_vector=horizontal_vector,
        mirror=mirror,
    )
    if camera is None:
        raise ValueError("motion point must include xyz for camera projection")
    return (camera[0], -camera[1])


def _motion_point_in_camera_frame(
    point: tuple[float, ...],
    *,
    horizontal_axis: int | None = None,
    horizontal_vector: tuple[float, float] | None = None,
    mirror: bool,
) -> tuple[float, float, float] | None:
    if len(point) < 3:
        return None
    if horizontal_vector is None:
        horizontal_vector = (1.0, 0.0) if horizontal_axis == 0 else (0.0, 1.0)
    hx, hz = horizontal_vector
    x_cam = point[0] * hx + point[2] * hz
    z_cam = -point[0] * hz + point[2] * hx
    y_cam = point[1]
    if mirror:
        x_cam = -x_cam
    return (x_cam, y_cam, z_cam)


def _lift_source_joint_to_camera_frame(
    source_xy: tuple[float, float],
    motion_camera_xyz: tuple[float, float, float],
    *,
    transform: tuple[float, float, float, float, float, float],
) -> tuple[float, float, float] | None:
    """Place a 2D source landmark into the motion camera frame with motion depth."""
    projected = _invert_similarity(source_xy, transform)
    if projected is None:
        return None
    return (projected[0], -projected[1], motion_camera_xyz[2])


def _invert_similarity(
    point: tuple[float, float],
    transform: tuple[float, float, float, float, float, float],
) -> tuple[float, float] | None:
    scale_cos, scale_sin, source_x, source_y, target_x, target_y = transform
    x = point[0] - target_x
    y = point[1] - target_y
    denominator = scale_cos * scale_cos + scale_sin * scale_sin
    if denominator <= 1e-20:
        return None
    return (
        (scale_cos * x + scale_sin * y) / denominator + source_x,
        (-scale_sin * x + scale_cos * y) / denominator + source_y,
    )


def _projection_axis_label(horizontal_vector: tuple[float, float]) -> str:
    if abs(horizontal_vector[1]) <= 1e-9:
        return "x"
    if abs(horizontal_vector[0]) <= 1e-9:
        return "z"
    return "xz"


def _similarity_transform(
    source: list[tuple[float, float]],
    target: list[tuple[float, float]],
) -> tuple[float, float, float, float, float, float] | None:
    if len(source) != len(target) or len(source) < 3:
        return None
    source_center = (
        statistics.mean(point[0] for point in source),
        statistics.mean(point[1] for point in source),
    )
    target_center = (
        statistics.mean(point[0] for point in target),
        statistics.mean(point[1] for point in target),
    )
    source_zero = [
        (point[0] - source_center[0], point[1] - source_center[1]) for point in source
    ]
    target_zero = [
        (point[0] - target_center[0], point[1] - target_center[1]) for point in target
    ]
    denominator = sum(x * x + y * y for x, y in source_zero)
    if denominator <= 1e-12:
        return None
    # Projection already searches camera yaw in the world XZ plane and flips
    # world Y into image Y.  Allowing another free image-plane rotation here
    # mixes gravity with the horizontal axis: an incorrect crouch can be
    # rotated toward an upright source, and a correct vertical jump can be
    # scored as horizontal drift.  Fit scale and framing only so world up
    # remains source-image up. Camera-roll normalization, when needed, belongs
    # in source preprocessing where it can be measured from the image.
    scale = sum(
        source_x * target_x + source_y * target_y
        for (source_x, source_y), (target_x, target_y) in zip(source_zero, target_zero)
    ) / denominator
    if not math.isfinite(scale) or scale <= 1e-12:
        return None
    return (
        scale,
        0.0,
        source_center[0],
        source_center[1],
        target_center[0],
        target_center[1],
    )


def _apply_similarity(
    point: tuple[float, float],
    transform: tuple[float, float, float, float, float, float],
) -> tuple[float, float]:
    scale_cos, scale_sin, source_x, source_y, target_x, target_y = transform
    x = point[0] - source_x
    y = point[1] - source_y
    return (
        scale_cos * x - scale_sin * y + target_x,
        scale_sin * x + scale_cos * y + target_y,
    )


def _angle_degrees(
    first: tuple[float, float],
    middle: tuple[float, float],
    last: tuple[float, float],
) -> float | None:
    left = (first[0] - middle[0], first[1] - middle[1])
    right = (last[0] - middle[0], last[1] - middle[1])
    denominator = math.hypot(*left) * math.hypot(*right)
    if denominator <= 1e-12:
        return None
    cosine = max(-1.0, min(1.0, (left[0] * right[0] + left[1] * right[1]) / denominator))
    return math.degrees(math.acos(cosine))


def _angle_degrees_3d(
    first: tuple[float, float, float],
    middle: tuple[float, float, float],
    last: tuple[float, float, float],
) -> float | None:
    left = (first[0] - middle[0], first[1] - middle[1], first[2] - middle[2])
    right = (last[0] - middle[0], last[1] - middle[1], last[2] - middle[2])
    left_length = math.sqrt(sum(component * component for component in left))
    right_length = math.sqrt(sum(component * component for component in right))
    if left_length <= 1e-12 or right_length <= 1e-12:
        return None
    cosine = sum(a * b for a, b in zip(left, right)) / (left_length * right_length)
    return math.degrees(math.acos(max(-1.0, min(1.0, cosine))))


def _body_span(points: Iterable[tuple[float, ...]]) -> float:
    points_list = list(points)
    if len(points_list) < 4:
        return 0.0
    return max(
        max(point[axis] for point in points_list) - min(point[axis] for point in points_list)
        for axis in (0, 1)
    )


def _body_span_3d(points: Iterable[tuple[float, float, float]]) -> float:
    points_list = list(points)
    if len(points_list) < 4:
        return 0.0
    return max(
        max(point[axis] for point in points_list) - min(point[axis] for point in points_list)
        for axis in (0, 1, 2)
    )


def _median(values: list[float]) -> float | None:
    return float(statistics.median(values)) if values else None


def _percentile(values: list[float], quantile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(float(value) for value in values)
    position = max(0.0, min(1.0, quantile)) * (len(ordered) - 1)
    lower = int(math.floor(position))
    upper = int(math.ceil(position))
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def _number_or_inf(value: Any) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return math.inf
    return parsed if math.isfinite(parsed) else math.inf


def _rigid_camera_placement(original_points, placed_points, original_roots,
                            placed_roots, unavailable):
    import numpy as np

    x, y = np.asarray(original_points), np.asarray(placed_points)
    if not np.isfinite(x).all() or not np.isfinite(y).all():
        return unavailable('invalid_source_camera_placement')
    # Contact registration can translate the whole body differently per frame.
    # Recover orientation from unchanged root-relative shape; use only ONE
    # constant origin so real root-motion differences remain measurable.
    x0, y0 = x, y
    denominator = float(np.sum(x0*x0))
    if denominator <= 1e-12 or np.linalg.matrix_rank(x0, tol=1e-8) < 2:
        return unavailable('source_camera_placement_degenerate')
    u, _, vt = np.linalg.svd(x0.T @ y0)
    orientation = u @ vt
    if np.linalg.det(orientation) < 0:
        u[:, -1] *= -1
        orientation = u @ vt
    scale = float(np.sum((x0 @ orientation)*y0)/denominator)
    error = np.linalg.norm(scale*x0 @ orientation-y, axis=1)
    extent = max(float(np.max(np.linalg.norm(y0, axis=1))), .01)
    if scale <= 1e-12 or float(np.max(error)) > extent * 1e-5:
        return unavailable('source_camera_placement_not_rigid')
    origins = np.asarray(placed_roots)-scale*np.asarray(original_roots) @ orientation
    origin = origins.mean(0)
    return {'available': True, 'orientation': orientation, 'scale': scale, 'origin': origin,
            'maximumError': float(np.max(error)),
            'rootTranslationRange': np.ptp(origins, axis=0).tolist()}
