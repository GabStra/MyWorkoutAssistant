"""Compare sampled output against the same source pose and endpoint authority."""
from __future__ import annotations

import math
import statistics
from typing import Any

from ...contracts.measurement_values import is_point3, parse_optional_float
from .projection_geometry import _percentile as numeric_percentile
from .kinematic_measurements import joint_angle_from_payload, kinematic_angle_specs, point_length


MATERIALIZED_SOURCE_FIDELITY_MIN_COMPARABLE_FRAME_RATIO = 0.60
MATERIALIZED_SOURCE_FIDELITY_MAX_P90_JOINT_ERROR_BODY_RATIO = 0.45
MATERIALIZED_SOURCE_FIDELITY_MAX_MEDIAN_LOWER_JOINT_ERROR_BODY_RATIO = 0.20
MATERIALIZED_SOURCE_FIDELITY_MAX_P90_JOINT_ANGLE_ERROR_DEGREES = 75.0


def optional_float_or_default(value: Any, default: float) -> float:
    parsed = parse_optional_float(value)
    return default if parsed is None else parsed


def materialized_source_pose_fidelity_metrics(
    *,
    source_pose_payload: dict[str, Any] | None,
    output_motion_payload: dict[str, Any] | None,
    required: bool = False,
) -> dict[str, Any]:
    """Verify that the final retained skeleton still represents the source pose.

    This gate runs on the durable selected input and final skeleton, so retained
    artifacts remain revalidatable after inference-only RECONSTRUCTION intermediates are
    cleaned. Normalized time and similarity fitting make it independent of
    frame rate, camera scale, translation, horizontal world axis, and mirroring.
    """
    if not isinstance(source_pose_payload, dict):
        return {
            "available": False,
            "required": required,
            "passed": not required,
            "rejectionReasons": (
                ["materialized_source_pose_fidelity_unavailable"]
                if required
                else []
            ),
            "skippedReason": "materialized_source_pose_reference_unavailable",
        }
    if not isinstance(output_motion_payload, dict):
        return {
            "available": False,
            "required": required,
            "passed": not required,
            "rejectionReasons": (
                ["materialized_source_pose_fidelity_unavailable"]
                if required
                else []
            ),
            "skippedReason": "materialized_output_motion_payload_unavailable",
        }
    _, materialization_angle_metrics = (
        source_pose_comparison_payload_for_materialized_output(output_motion_payload)
    )
    from .pose_projection import materialized_camera_pose_fidelity_metrics
    metrics = materialized_camera_pose_fidelity_metrics(source_pose_payload, output_motion_payload)
    if materialization_angle_metrics.get("available"):
        # Evaluate the delivered pose. Adding unsigned 3D correction angles to
        # projected source errors penalized successful repairs, mixed different
        # joint sets, and could preserve errors from the pre-repair snapshot.
        metrics["comparisonBasis"] = "materialized_output_joints"
        metrics["materializationAnglePreservation"] = materialization_angle_metrics
        metrics["materializationAnglePreservation"]["role"] = "diagnostic_not_quality_verdict"
    comparable_ratio = optional_float_or_default(
        metrics.get("comparableFrameRatio"),
        0.0,
    )
    gate_applied = bool(
        metrics.get("available")
        and comparable_ratio >= MATERIALIZED_SOURCE_FIDELITY_MIN_COMPARABLE_FRAME_RATIO
    )
    rejection_reasons: list[str] = []
    signed_margins = {
        "comparableFrameRatio": comparable_ratio
        - MATERIALIZED_SOURCE_FIDELITY_MIN_COMPARABLE_FRAME_RATIO,
    }
    endpoint_checks = {}
    if required and not gate_applied:
        rejection_reasons.append("materialized_source_pose_fidelity_unavailable")
    if gate_applied:
        if required and any(metric.get("comparisonUnresolved") for metric in metrics.get("perAngleEndpointMetrics", {}).values()):
            rejection_reasons.append("materialized_source_pose_fidelity_unavailable")
        endpoint_checks = {
            name: not materialized_source_endpoint_mismatch_is_decisive(metrics, name, metric)
            for name, metric in metrics.get("perAngleEndpointMetrics", {}).items()
        }
        if not all(endpoint_checks.values()):
            rejection_reasons.append("materialized_source_endpoint_pose_mismatch")
        p90_joint_error = parse_optional_float(metrics.get("p90JointErrorBodyRatio"))
        median_lower_error = parse_optional_float(
            metrics.get("medianLowerJointErrorBodyRatio")
        )
        if p90_joint_error is not None:
            signed_margins["p90JointErrorBodyRatio"] = (
                MATERIALIZED_SOURCE_FIDELITY_MAX_P90_JOINT_ERROR_BODY_RATIO - p90_joint_error)
        if median_lower_error is not None:
            signed_margins["medianLowerJointErrorBodyRatio"] = (
                MATERIALIZED_SOURCE_FIDELITY_MAX_MEDIAN_LOWER_JOINT_ERROR_BODY_RATIO
                - median_lower_error)
        if (
            p90_joint_error is not None
            and p90_joint_error
            > MATERIALIZED_SOURCE_FIDELITY_MAX_P90_JOINT_ERROR_BODY_RATIO
        ):
            rejection_reasons.append("materialized_source_pose_joint_mismatch")
        if (
            median_lower_error is not None
            and median_lower_error
            > MATERIALIZED_SOURCE_FIDELITY_MAX_MEDIAN_LOWER_JOINT_ERROR_BODY_RATIO
        ):
            rejection_reasons.append("materialized_source_support_posture_mismatch")
        if source_pose_angle_mismatch_is_corroborated(
            metrics,
            threshold_degrees=MATERIALIZED_SOURCE_FIDELITY_MAX_P90_JOINT_ANGLE_ERROR_DEGREES,
        ):
            rejection_reasons.append("materialized_source_joint_angle_mismatch")
    return {
        **metrics,
        "required": required,
        "passed": not rejection_reasons,
        "rejectionReasons": rejection_reasons,
        "gateApplied": gate_applied,
        "signedSourceMargins": signed_margins,
        "sourceEndpointChecks": endpoint_checks,
        "thresholds": {
            "minComparableFrameRatio": MATERIALIZED_SOURCE_FIDELITY_MIN_COMPARABLE_FRAME_RATIO,
            "maxP90JointErrorBodyRatio": (
                MATERIALIZED_SOURCE_FIDELITY_MAX_P90_JOINT_ERROR_BODY_RATIO
            ),
            "maxMedianLowerJointErrorBodyRatio": (
                MATERIALIZED_SOURCE_FIDELITY_MAX_MEDIAN_LOWER_JOINT_ERROR_BODY_RATIO
            ),
            "maxP90JointAngleErrorDegrees": (
                MATERIALIZED_SOURCE_FIDELITY_MAX_P90_JOINT_ANGLE_ERROR_DEGREES
            ),
        },
    }


def source_pose_comparison_payload_for_materialized_output(
    output_motion_payload: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    frames = output_motion_payload.get("frames")
    if not isinstance(frames, list) or not frames:
        return output_motion_payload, {"available": False, "reason": "frames_unavailable"}
    comparison_frames: list[dict[str, Any]] = []
    angle_deltas: list[float] = []
    for frame in frames:
        if not isinstance(frame, dict):
            return output_motion_payload, {"available": False, "reason": "invalid_frame"}
        source_joints = frame.get("sourceJoints")
        output_joints = frame.get("joints")
        if not isinstance(source_joints, dict) or not isinstance(output_joints, dict):
            return output_motion_payload, {
                "available": False,
                "reason": "pre_bake_source_joints_unavailable",
            }
        comparison_frames.append(
            {
                "timeSec": frame.get("sourceTimeSec", frame.get("timeSec")),
                "joints": source_joints,
            }
        )
        for _name, start_joint, mid_joint, end_joint in kinematic_angle_specs():
            source_angle = joint_angle_from_payload(
                source_joints, start_joint, mid_joint, end_joint
            )
            output_angle = joint_angle_from_payload(
                output_joints, start_joint, mid_joint, end_joint
            )
            if source_angle is not None and output_angle is not None:
                angle_deltas.append(abs(source_angle - output_angle))
    comparison_payload = {
        **output_motion_payload,
        "frames": comparison_frames,
    }
    return comparison_payload, {
        "available": bool(angle_deltas),
        "sampleCount": len(angle_deltas),
        "medianAngleDeltaDegrees": statistics.median(angle_deltas) if angle_deltas else None,
        "p90AngleDeltaDegrees": numeric_percentile(angle_deltas, 0.90) if angle_deltas else None,
        "maxAngleDeltaDegrees": max(angle_deltas) if angle_deltas else None,
    }


def source_pose_chain_has_spatial_mismatch(
    metrics: dict[str, Any],
    name: str,
    *,
    min_body_ratio: float = 0.03,
) -> bool:
    from .projection_geometry import ANGLE_CHAINS
    errors = metrics.get("perJointMedianErrorBodyRatio") or {}
    # A projected angle alone cannot establish material source-pose loss.
    return any(
        (parse_optional_float(errors.get(joint)) or 0.0) > min_body_ratio
        for joint in ANGLE_CHAINS.get(name, ())
    )


def materialized_source_endpoint_mismatch_is_decisive(
    metrics: dict[str, Any],
    name: str,
    metric: dict[str, Any] | None = None,
) -> bool:
    """Hard-kill only when endpoint error is well-conditioned and spatially clear.

    Endpoint angles are compared in camera-frame 3D (2D landmarks lifted with
    motion depth). Soft-demote hard-kill until that signal is proven reliable:
    skip when the chain has many unobservable/degenerate samples (>=25%), or
    when spatial corroboration is weak. Clear, well-conditioned mismatches with
    strong spatial error still hard-kill.
    """
    detail = metric if isinstance(metric, dict) else (metrics.get("perAngleEndpointMetrics") or {}).get(name)
    if not isinstance(detail, dict) or not detail.get("mismatch"):
        return False
    conditioned = int(detail.get("conditionedSampleCount") or 0)
    foreshortened = int(detail.get("outputForeshortenedSampleCount") or 0)
    observed = conditioned + foreshortened
    if observed > 0 and foreshortened / observed >= 0.25:
        return False
    # Stronger than the soft 0.03 used for multi-region angle corroboration.
    return source_pose_chain_has_spatial_mismatch(metrics, name, min_body_ratio=0.06)


def source_pose_angle_mismatch_is_corroborated(
    metrics: dict[str, Any],
    *,
    threshold_degrees: float,
) -> bool:
    """Require multiple independent joint chains for an angle-only rejection."""
    p90_angle_error = parse_optional_float(metrics.get("p90JointAngleErrorDegrees"))
    if p90_angle_error is None or p90_angle_error <= threshold_degrees:
        return False
    per_angle = metrics.get("perAngleMedianErrorDegrees")
    if not isinstance(per_angle, dict):
        return False
    # Shoulder and elbow errors share observations and are not independent.
    regions = {name.split("_")[0] + ("_arm" if name.endswith(("shoulder", "elbow")) else "_leg")
               for name, raw_value in per_angle.items()
               if (value := parse_optional_float(raw_value)) is not None
               and value > threshold_degrees and source_pose_chain_has_spatial_mismatch(metrics, name)}
    return len(regions) >= 2
