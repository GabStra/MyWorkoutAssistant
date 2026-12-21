"""Kinematic, loop and materialized-source checks shared by fit readback and bake."""
from __future__ import annotations

import copy
import json
import math
import re
import statistics
from exercise_motion_pkg.acceptance import postprocess_geometry_rejections
from exercise_motion_pkg.artifact_state import (
    BOUNDED_MOVEMENT_REBAKE, CYCLIC_REBAKE, FULL_CLIP_BAKE, TERMINAL_ARTIFACT_CLASSES,
    artifact_class_gate,
)
from exercise_motion_pkg.boundary_evidence import endpoint_requirement, explicit_endpoint_requirements
from exercise_motion_pkg.chunking import movement_complexity_from_contract
from exercise_motion_pkg.kinematic_cut import MIN_KEYPOINT_CONFIDENCE
from exercise_motion_pkg.motion_io import load_motion_json
from exercise_motion_pkg.pose_fidelity import (
    _SOURCE_PHASE_ASSOCIATION_AUTHORITY, source_pose_reference_for_motion,
)
from exercise_motion_pkg.contracts.reconstruction_metadata import loads_reconstruction_metadata
from exercise_motion_pkg.render_geometry import UNIFORM_CAPSULE_RADIUS, support_surface_height
from exercise_motion_pkg.contracts.repetition_phase import complete_repetition, major_phase_runs
from exercise_motion_pkg.source_frame_clock import reuse_verified_clock_decodes
from exercise_motion_pkg.target_motion import (
    DISTAL_LEG_VERTICAL_RAISE_PROFILE_KEY, observable_motion_spec_for_contract,
    observable_motion_spec_mentions_lower_body, observable_motion_spec_requires_return,
    observable_target_motion_range, target_motion_profile_for_exercise,
)
from pathlib import Path
from typing import Any, Callable, Iterable
from exercise_motion_pkg.source_interval import (
    _action_evidence_rejections, exact_phase_authority_sha256, parse_optional_int,
    source_body_anchor_observability_passed, verified_full_cut_source_phase,
)
from exercise_motion_pkg.source_metrics import (
    bind_cached_pose_association_to_verified_clock, compute_bone_length_instability_metrics,
    compute_distal_step_spike_metrics, compute_joint_angle_step_metrics, dedupe_text,
    joint_angle_from_payload, materialized_source_pose_fidelity_metrics, point3_to_float_list,
    skeleton_joint_tracks_and_body_height, source_confirmed_support_stationarity_metrics,
    source_frame_clock_path_for_video,
)
from exercise_motion_pkg.source_pose_metrics import (
    DETERMINISTIC_SUPPORT_MIN_SAMPLE_COUNT, TORSO_HINGED_DX_DY_RATIO_MIN,
    TORSO_HORIZONTAL_VERTICAL_FRACTION_MAX, clamp_unit, contract_completion_mode,
    contract_requires_distinct_external_support_end_state, is_point3, parse_optional_float,
    phase_track_signal_evidence, robust_phase_track_values, source_pose_endpoint_features,
    source_pose_midpoint3,
)


LOWER_BODY_CONTRACT_TERMS = (
    "hip",
    "hips",
    "knee",
    "knees",
    "ankle",
    "ankles",
    "leg",
    "legs",
    "thigh",
    "thighs",
    "foot",
    "feet",
    "heel",
    "heels",
    "toe",
    "toes",
    "glute",
    "glutes",
    "quad",
    "quads",
    "hamstring",
    "hamstrings",
    "calf",
    "calves",
    "lower body",
)
LOWER_BODY_MOTION_CONTRACT_PRIMARY_KEYS = ("primaryMotionRegions",)
LOWER_BODY_MOTION_CONTRACT_CONTEXT_KEYS = ("requiredPhases", "reviewNotes", "advisoryText")
LOWER_BODY_MOTION_ACTION_TERMS = (
    "move",
    "moves",
    "moving",
    "motion",
    "travel",
    "travels",
    "traveling",
    "bend",
    "bends",
    "bending",
    "flex",
    "flexes",
    "flexion",
    "extend",
    "extends",
    "extension",
    "lower",
    "lowers",
    "lowering",
    "descend",
    "descends",
    "descending",
    "descent",
    "lift",
    "lifts",
    "lifting",
    "raise",
    "raises",
    "raising",
    "squat",
    "squats",
    "squatting",
    "lunge",
    "lunges",
    "lunging",
    "step",
    "steps",
    "stepping",
    "curl",
    "curls",
    "curling",
    "return",
    "returns",
    "returning",
    "rise",
    "rises",
    "rising",
    "drive",
    "drives",
    "driving",
)
LOWER_BODY_MOTION_ACTION_MAX_TOKEN_DISTANCE = 3
LOOP_BRIDGE_ENDPOINT_BODY_RATIO = 0.10
LOOP_BRIDGE_ENDPOINT_SEVERE_BODY_RATIO = 0.15
LOOP_BRIDGE_STEP_RATIO = 2.5
LOOP_BRIDGE_STEP_BODY_RATIO = 0.03
SOURCE_CUT_POSE_PHASE_COMPLETENESS_MIN_FRAMES = 5
FULL_REPETITION_PHASE_COMPLETENESS_MIN_RANGE_RATIO = 0.12
FULL_REPETITION_PHASE_COMPLETENESS_MAX_ENDPOINT_DELTA_RATIO = 0.55
FULL_REPETITION_PHASE_COMPLETENESS_EDGE_MARGIN_RATIO = 0.12
FULL_REPETITION_PHASE_COMPLETENESS_MIN_FRAMES = 5
SOURCE_ENDPOINT_RETURN_HAND_HEIGHT_DELTA_RATIO_MAX = 0.20
SOURCE_ENDPOINT_RETURN_ROOT_DISPLACEMENT_RATIO_MAX = 0.065


def has_exactly_one_major_repetition_cycle(values: list[float]) -> tuple[bool, list[str]]:
    return complete_repetition(values, exactly_one=True)


def has_one_or_more_major_repetition_cycles(values: list[float]) -> tuple[bool, list[str]]:
    return complete_repetition(values, exactly_one=False)


def movement_artifact_class_gate(
    state: dict[str, Any],
    *,
    accepted_classes: set[str] | frozenset[str],
    gate_name: str,
    require_terminal: bool = False,
) -> dict[str, Any]:
    gate = artifact_class_gate(
        artifact_class=str(state.get("artifactClass") or ""),
        accepted_classes=accepted_classes,
        gate_name=gate_name,
    )
    lineage_complete = state.get("lineageComplete") is True
    gate["lineageComplete"] = lineage_complete
    if state.get("artifactClass") in {
        FULL_CLIP_BAKE,
        CYCLIC_REBAKE,
        BOUNDED_MOVEMENT_REBAKE,
    } and not lineage_complete:
        gate["passed"] = False
        gate["rejectionReasons"] = dedupe_text(
            [*gate["rejectionReasons"], "artifact_lineage_incomplete"]
        )
    if require_terminal and state.get("terminal") is not True:
        gate["passed"] = False
        gate["rejectionReasons"] = dedupe_text(
            [*gate["rejectionReasons"], "artifact_state_not_terminal"]
        )
    return gate


def materialized_cleanup_support_metrics(
    candidate_workspace: Path, *, skeleton_path: Path | None = None,
) -> dict[str, Any]:
    # The pre-render gate runs before the final skeleton is written. In that
    # case, use the cleaned-motion diagnostics below rather than treating the
    # not-yet-materialized output as unreadable support evidence.
    if skeleton_path is not None and skeleton_path.is_file():
        try:
            payload = loads_reconstruction_metadata(skeleton_path.read_text(encoding="utf-8"))
            if payload.get("fixedRig"):
                from exercise_motion_pkg.rig_playback import validate_rig_playback
                playback = validate_rig_playback(payload)
                return {
                    "available": True,
                    "evidenceStage": "materialized_fixed_rig_playback",
                    "supportContactContradiction": not playback["passed"],
                    "unsupportedElevatedSupportGeometry": False,
                    "playback": playback,
                    "reason": "materialized_rig_playback_valid" if playback["passed"] else "materialized_rig_playback_invalid",
                }
        except Exception as exc:
            return {"available": False, "supportContactContradiction": True,
                    "reason": "materialized_support_evidence_unreadable", "errorType": type(exc).__name__}
    # Legacy exports have no executable rig. Preserve their existing diagnostic
    # gate; fitted exports above are judged in their actual final coordinate frame.
    cleaned_motion_path = candidate_workspace / "cleaned" / "motion.cleaned.json"
    if not cleaned_motion_path.is_file():
        return {
            "available": False,
            "supportContactContradiction": False,
            "reason": "cleaned_motion_missing",
        }
    try:
        clip = load_motion_json(cleaned_motion_path)
    except Exception as exc:
        return {
            "available": False,
            "supportContactContradiction": False,
            "reason": "cleaned_motion_unreadable",
            "errorType": type(exc).__name__,
        }
    metadata = clip.metadata if isinstance(clip.metadata, dict) else {}
    cleanup = metadata.get("cleanup")
    support_constraint = (
        cleanup.get("supportSurfaceConstraint")
        if isinstance(cleanup, dict)
        else None
    )
    vertical_grounding = (
        cleanup.get("verticalGrounding")
        if isinstance(cleanup, dict)
        else None
    )
    if not isinstance(support_constraint, dict):
        return {
            "available": False,
            "supportContactContradiction": False,
            "reason": "support_constraint_missing",
        }
    suppressed_lift = parse_optional_float(
        support_constraint.get("maximumSuppressedNonPenetrationLift")
    )
    applied_lift = parse_optional_float(
        support_constraint.get("maximumNonPenetrationLift")
    )
    horizontal_support = bool(
        isinstance(vertical_grounding, dict)
        and vertical_grounding.get("reason")
        == "horizontal_support_orientation_requires_explicit_solver"
    )
    contradiction_depth = (
        suppressed_lift
        if suppressed_lift is not None
        else applied_lift
        if horizontal_support
        else 0.0
    )
    contradiction = bool(
        horizontal_support
        and contradiction_depth is not None
        and contradiction_depth > UNIFORM_CAPSULE_RADIUS
    )
    support_mode = (
        str(cleanup.get("supportMode") or "").strip().casefold()
        if isinstance(cleanup, dict)
        else ""
    )
    ground_y = parse_optional_float(support_constraint.get("groundY"))
    ground_y = ground_y if ground_y is not None else 0.0
    distal_joint_names = [
        name
        for name in ("left_ankle", "right_ankle", "left_foot", "right_foot")
        if name in clip.joint_names
    ]
    maximum_distal_depth = max(
        (
            ground_y - support_surface_height(frame.joints[name][1])
            for frame in clip.frames
            for name in distal_joint_names
            if name in frame.joints
        ),
        default=0.0,
    )
    rendered_support_tolerance = max(0.002, UNIFORM_CAPSULE_RADIUS * 0.05)
    unsupported_elevated_support = bool(
        support_mode == "kneeling"
        and maximum_distal_depth
        > UNIFORM_CAPSULE_RADIUS + rendered_support_tolerance
    )
    return {
        "available": True,
        "supportContactContradiction": contradiction,
        "horizontalSupport": horizontal_support,
        "contradictionDepthMeters": contradiction_depth,
        "renderedJointRadiusMeters": UNIFORM_CAPSULE_RADIUS,
        "renderedSupportToleranceMeters": rendered_support_tolerance,
        "supportMode": support_mode,
        "maximumDistalDepthBelowSupportMeters": maximum_distal_depth,
        "unsupportedElevatedSupportGeometry": unsupported_elevated_support,
        "reason": (
            "authoritative_contact_places_another_joint_below_support_plane"
            if contradiction
            else "distal_chain_requires_unrendered_elevated_support_surface"
            if unsupported_elevated_support
            else "support_contact_geometry_consistent"
        ),
    }


def source_pose_dynamic_support_evidence(
    frames: list[dict[str, Any]],
    *,
    start_features: dict[str, Any],
    end_features: dict[str, Any],
) -> dict[str, Any]:
    """Infer external pelvis support from motion, not from a single silhouette.

    Ankles below the hips occur in both standing and seated poses.  A stable
    pelvis combined with substantial lower-leg articulation and low knees is
    the observable distinction available from monocular pose when the seat or
    machine itself is not represented by a keypoint.
    """

    body_spans: list[float] = []
    pelvis_y: list[float] = []
    ankle_y: dict[str, list[float]] = {"left_ankle": [], "right_ankle": []}
    for frame in frames:
        joints = frame.get("joints") if isinstance(frame, dict) else None
        if not isinstance(joints, dict):
            continue
        pelvis = joints.get("pelvis")
        if not is_point3(pelvis):
            pelvis = source_pose_midpoint3(joints.get("left_hip"), joints.get("right_hip"))
        ankles = [
            point
            for name in ("left_ankle", "right_ankle")
            if is_point3(point := joints.get(name))
        ]
        upper = joints.get("nose")
        if not is_point3(upper):
            upper = source_pose_midpoint3(joints.get("left_shoulder"), joints.get("right_shoulder"))
        if pelvis is not None:
            pelvis_y.append(float(pelvis[1]))
        if upper is not None and ankles:
            body_spans.append(max(float(point[1]) for point in ankles) - float(upper[1]))
        for name in ankle_y:
            point = joints.get(name)
            if is_point3(point):
                ankle_y[name].append(float(point[1]))

    body_span = statistics.median(value for value in body_spans if value > 1e-6) if any(
        value > 1e-6 for value in body_spans
    ) else 0.0
    if body_span <= 1e-6 or len(pelvis_y) < 4:
        return {"available": False, "reason": "dynamic_support_samples_unavailable"}

    pelvis_range_ratio = (max(pelvis_y) - min(pelvis_y)) / body_span
    ankle_ranges = [
        (max(values) - min(values)) / body_span
        for values in ankle_y.values()
        if len(values) >= 4
    ]
    ankle_range_ratio = max(ankle_ranges, default=0.0)

    def hip_to_knee_ratio(features: dict[str, Any]) -> float | None:
        joints = features.get("medianJointPositions")
        feature_span = parse_optional_float(features.get("bodySpan"))
        if not isinstance(joints, dict) or feature_span is None or feature_span <= 1e-6:
            return None
        hip = joints.get("pelvis") or source_pose_midpoint3(joints.get("left_hip"), joints.get("right_hip"))
        knee = source_pose_midpoint3(joints.get("left_knee"), joints.get("right_knee"))
        if hip is None or knee is None:
            return None
        return (float(knee[1]) - float(hip[1])) / feature_span

    endpoint_hip_knee_ratios = [
        ratio
        for features in (start_features, end_features)
        if (ratio := hip_to_knee_ratio(features)) is not None
    ]
    low_knees = bool(
        len(endpoint_hip_knee_ratios) == 2
        and max(endpoint_hip_knee_ratios) <= 0.27
    )
    pelvis_is_supported = pelvis_range_ratio <= 0.05
    legs_move_independently = bool(
        ankle_range_ratio >= 0.08
        and ankle_range_ratio >= pelvis_range_ratio * 2.5
    )
    torso_is_vertical = all(
        features.get("torsoOrientation") in {"upright", "hinged"}
        for features in (start_features, end_features)
    )
    seated = bool(pelvis_is_supported and legs_move_independently and low_knees and torso_is_vertical)
    return {
        "available": True,
        "inferredSupportMode": "seated" if seated else "unknown",
        "seatedExternalSupport": seated,
        "pelvisVerticalRangeBodyRatio": round(pelvis_range_ratio, 6),
        "maxAnkleVerticalRangeBodyRatio": round(ankle_range_ratio, 6),
        "endpointHipToKneeBodyRatios": [round(value, 6) for value in endpoint_hip_knee_ratios],
        "pelvisStable": pelvis_is_supported,
        "lowerLegMotionIndependentOfPelvis": legs_move_independently,
        "lowKnees": low_knees,
    }


def _source_pose_endpoint_window_seconds(frames: list[dict[str, Any]]) -> float:
    """Wall-clock span covered by the samples used for one endpoint estimate."""

    times: list[float] = []
    for frame in frames:
        if not isinstance(frame, dict):
            continue
        parsed = parse_optional_float(frame.get("sourceTimeSec", frame.get("timeSec")))
        if parsed is not None:
            times.append(parsed)
    if len(times) < 2:
        return 0.0
    return max(times) - min(times)


def source_pose_payload_planar_projection(
    source_pose_payload: dict[str, Any],
) -> dict[str, Any]:
    """State whether the pose clock carries only a planar image projection.

    ``normalized_image_xy`` joints keep z at zero, so a projected shoulder-over-
    hip dx/dy change can come from a 3-D torso hinge, from torso twist about the
    vertical axis, or from depth motion.  Consumers must not turn the resulting
    categorical label into hard 3-D authority.
    """

    pose_space = str(source_pose_payload.get("coordinateSpace") or "").strip()
    planar = pose_space.casefold() == "normalized_image_xy"
    if planar:
        for frame in source_pose_payload.get("frames") or []:
            joints = frame.get("joints") if isinstance(frame, dict) else None
            if not isinstance(joints, dict):
                continue
            for point in joints.values():
                if is_point3(point) and abs(float(point[2])) > 1e-6:
                    planar = False
                    break
            if not planar:
                break
    return {
        "poseSpace": pose_space or None,
        "planarProjection": planar,
    }


def source_pose_torso_projection_evidence(
    start: dict[str, Any] | None,
    end: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Expose continuous boundary-anchor torso geometry and its 3-D limits."""

    if not isinstance(start, dict) or not isinstance(end, dict):
        return None
    start_anchor = start.get("boundaryAnchorSample") or start.get("firstSampleGeometry")
    end_anchor = end.get("boundaryAnchorSample") or end.get("lastSampleGeometry")
    if not isinstance(start_anchor, dict) or not isinstance(end_anchor, dict):
        return None
    start_axis = parse_optional_float(start_anchor.get("torsoAxisAngleDegrees"))
    end_axis = parse_optional_float(end_anchor.get("torsoAxisAngleDegrees"))
    if start_axis is None or end_axis is None:
        return None
    threshold_axis = math.degrees(math.atan(TORSO_HINGED_DX_DY_RATIO_MIN))
    start_vertical = parse_optional_float(start_anchor.get("torsoVerticalFraction"))
    end_vertical = parse_optional_float(end_anchor.get("torsoVerticalFraction"))
    planar = start.get("planarProjection") is True and end.get("planarProjection") is True
    horizontal_endpoint = bool(
        (start_vertical is not None and start_vertical < TORSO_HORIZONTAL_VERTICAL_FRACTION_MAX)
        or (end_vertical is not None and end_vertical < TORSO_HORIZONTAL_VERTICAL_FRACTION_MAX)
    )
    return {
        "planarProjection": planar,
        "hingeThresholdAxisDegrees": round(threshold_axis, 3),
        "startAnchorAxisDegrees": round(start_axis, 3),
        "endAnchorAxisDegrees": round(end_axis, 3),
        "axisDeltaDegrees": round(abs(start_axis - end_axis), 3),
        "startAnchorClassificationMarginDegrees": round(abs(start_axis - threshold_axis), 3),
        "endAnchorClassificationMarginDegrees": round(abs(end_axis - threshold_axis), 3),
        "startAnchorTorsoVerticalFraction": start_vertical,
        "endAnchorTorsoVerticalFraction": end_vertical,
        # A planar projection cannot separate a 3-D hinge from torso twist or
        # depth motion. Keep the label diagnostic unless a horizontal pose
        # makes the projected difference unambiguous.
        "hardThreeDimensionalClassificationSupported": bool(
            not planar or horizontal_endpoint
        ),
    }


def source_pose_endpoint_feature_summary(source_pose_payload: dict[str, Any]) -> dict[str, Any]:
    frames_value = source_pose_payload.get("frames")
    frames = [frame for frame in frames_value if isinstance(frame, dict)] if isinstance(frames_value, list) else []
    if not frames:
        return {"available": False, "reason": "source_pose_frames_missing"}
    # Endpoint evidence must describe the boundary pose, not the final quarter
    # of a short repetition while the athlete is still moving toward it.
    endpoint_count = min(6, max(3, int(math.ceil(len(frames) * 0.10))))
    start_frames = frames[:endpoint_count]
    end_frames = frames[-endpoint_count:]
    start_features = source_pose_endpoint_features(start_frames)
    end_features = source_pose_endpoint_features(end_frames)
    dynamic_support = source_pose_dynamic_support_evidence(
        frames,
        start_features=start_features,
        end_features=end_features,
    )
    if dynamic_support.get("inferredSupportMode") == "seated":
        start_features["supportMode"] = "seated"
        end_features["supportMode"] = "seated"
    start_window_seconds = _source_pose_endpoint_window_seconds(start_frames)
    end_window_seconds = _source_pose_endpoint_window_seconds(end_frames)
    sample_boundary_tolerance_seconds = parse_optional_float(
        source_pose_payload.get("sourcePoseSampleBoundaryToleranceSeconds")
    )
    projection = source_pose_payload_planar_projection(source_pose_payload)
    return {
        "available": True,
        "endpointSampleCount": endpoint_count,
        "start": {
            **start_features,
            **projection,
            "boundaryAnchorSample": start_features.get("firstSampleGeometry"),
            "boundaryTimeWindowSeconds": round(start_window_seconds, 6),
            "boundaryTimeUncertaintySeconds": round(start_window_seconds / 2.0, 6),
        },
        "end": {
            **end_features,
            **projection,
            "boundaryAnchorSample": end_features.get("lastSampleGeometry"),
            "boundaryTimeWindowSeconds": round(end_window_seconds, 6),
            "boundaryTimeUncertaintySeconds": round(end_window_seconds / 2.0, 6),
        },
        "sampleBoundaryToleranceSeconds": sample_boundary_tolerance_seconds,
        "sourcePoseSampleIntervalSeconds": parse_optional_float(
            source_pose_payload.get("sourcePoseSampleIntervalSeconds")
        ),
        "sourceVideoSha256": source_pose_payload.get("sourceVideoSha256"),
        "sourcePoseCoordinateSpace": projection["poseSpace"],
        "planarProjection": projection["planarProjection"],
        "dynamicSupportEvidence": dynamic_support,
    }


def source_pose_constraint_compatibility(expected: str, observed: str, *, field: str) -> bool:
    if expected == "any" or observed == "unknown":
        return True
    if expected == observed:
        return True
    compatible = {
        "handHeight": {
            "above_head": {"above_head"},
            "shoulder_chest": {"shoulder_chest"},
            "hip": {"hip", "below_hips"},
            "below_hips": {"hip", "below_hips"},
        },
        "stance": {
            "narrow": {"narrow", "shoulder_width"},
            "shoulder_width": {"narrow", "shoulder_width"},
            "wide": {"shoulder_width", "wide"},
            "split": {"split"},
        },
        "kneeState": {
            "extended": {"extended", "flexed"},
            "flexed": {"extended", "flexed", "deep_flexion"},
            "deep_flexion": {"flexed", "deep_flexion"},
        },
    }
    return observed in compatible.get(field, {}).get(expected, {expected})


def source_pose_endpoint_known_label_samples(
    endpoint: dict[str, Any] | None,
    field: str,
) -> list[str]:
    """Per-sample categorical labels recorded for one endpoint, if present."""

    samples = endpoint.get("labelSamples") if isinstance(endpoint, dict) else None
    values = samples.get(field) if isinstance(samples, dict) else None
    if not isinstance(values, list):
        return []
    return [str(value) for value in values if str(value) not in {"unknown", "any"}]


def source_pose_endpoint_sampling_ambiguity(
    start: dict[str, Any],
    end: dict[str, Any],
    field: str,
) -> dict[str, Any] | None:
    """Return evidence when two endpoints share a label only by sampling choice.

    A shared per-sample label means the same boundary can be described by the
    same category depending on which frame is retained.  That is continuity
    across the label boundary, not a demonstrated pose change.
    """

    start_labels = source_pose_endpoint_known_label_samples(start, field)
    end_labels = source_pose_endpoint_known_label_samples(end, field)
    if not start_labels or not end_labels:
        return None
    common_labels = sorted(set(start_labels) & set(end_labels))
    if not common_labels:
        return None
    return {
        "observedStartLabels": sorted(set(start_labels)),
        "observedEndLabels": sorted(set(end_labels)),
        "commonLabels": common_labels,
    }


def source_pose_endpoint_label_sampling_ambiguity(
    endpoint: dict[str, Any] | None,
    field: str,
    expected_value: str,
) -> dict[str, Any] | None:
    """Return evidence when one endpoint label flips within its own samples."""

    labels = source_pose_endpoint_known_label_samples(endpoint, field)
    distinct = sorted(set(labels))
    if len(distinct) < 2:
        return None
    if expected_value in distinct:
        compatible_labels = [expected_value]
    else:
        compatible_labels = [
            label
            for label in distinct
            if source_pose_constraint_compatibility(expected_value, label, field=field)
        ]
    if not compatible_labels:
        return None
    return {
        "observedLabels": distinct,
        "compatibleLabels": compatible_labels,
        "expected": expected_value,
    }


def source_pose_endpoint_geometry_values(
    endpoint: dict[str, Any] | None,
    field: str,
) -> list[float]:
    geometry = endpoint.get("sampleGeometry") if isinstance(endpoint, dict) else None
    summary = geometry.get(field) if isinstance(geometry, dict) else None
    samples = summary.get("samples") if isinstance(summary, dict) else None
    if not isinstance(samples, list):
        return []
    values: list[float] = []
    for value in samples:
        try:
            values.append(float(value))
        except (TypeError, ValueError):
            continue
    return values


def source_pose_endpoint_root_displacement_uncertainty(
    start: dict[str, Any],
    end: dict[str, Any],
) -> dict[str, dict[str, float]] | None:
    """Plausible displacement range implied by the endpoint sample spreads."""

    start_x = source_pose_endpoint_geometry_values(start, "pelvisX")
    start_y = source_pose_endpoint_geometry_values(start, "pelvisY")
    start_span = source_pose_endpoint_geometry_values(start, "bodySpan")
    end_x = source_pose_endpoint_geometry_values(end, "pelvisX")
    end_y = source_pose_endpoint_geometry_values(end, "pelvisY")
    end_span = source_pose_endpoint_geometry_values(end, "bodySpan")
    if not (
        start_x
        and start_y
        and start_span
        and end_x
        and end_y
        and end_span
    ):
        return None
    if not (
        len(start_x) == len(start_y) == len(start_span)
        and len(end_x) == len(end_y) == len(end_span)
    ):
        return None
    horizontal: list[float] = []
    vertical: list[float] = []
    for start_index, start_x_value in enumerate(start_x):
        for end_index, end_x_value in enumerate(end_x):
            body_span = statistics.median(
                (start_span[start_index], end_span[end_index])
            )
            if body_span <= 1e-6:
                continue
            horizontal.append(abs(start_x_value - end_x_value) / body_span)
            vertical.append(
                abs(start_y[start_index] - end_y[end_index]) / body_span
            )
    if not horizontal or not vertical:
        return None
    return {
        "horizontal": {"min": min(horizontal), "max": max(horizontal)},
        "vertical": {"min": min(vertical), "max": max(vertical)},
    }


def source_pose_return_endpoint_consistency(
    endpoint_features: dict[str, Any] | None,
) -> dict[str, Any]:
    """Compare source endpoints without trusting generated absolute pose labels.

    Endpoint features now also retain per-sample geometry and label samples so
    the comparison can separate a label that is stable within sampling
    uncertainty from a genuinely different endpoint pose.
    """

    if not isinstance(endpoint_features, dict) or not endpoint_features.get("available"):
        return {"available": False, "passed": False, "comparisons": []}
    start = endpoint_features.get("start")
    end = endpoint_features.get("end")
    if not isinstance(start, dict) or not isinstance(end, dict):
        return {"available": False, "passed": False, "comparisons": []}

    comparisons: list[dict[str, Any]] = []
    sampling_ambiguous_fields: list[str] = []
    for field in ("supportMode", "handHeight", "torsoOrientation", "kneeState", "stance"):
        start_value = str(start.get(field) or "unknown")
        end_value = str(end.get(field) or "unknown")
        if "unknown" in {start_value, end_value}:
            continue
        sampling_ambiguity = (
            source_pose_endpoint_sampling_ambiguity(start, end, field)
            if start_value != end_value
            else None
        )
        continuous_delta: float | None = None
        if field == "handHeight":
            start_ratio = source_pose_endpoint_hand_height_ratio(start)
            end_ratio = source_pose_endpoint_hand_height_ratio(end)
            if start_ratio is not None and end_ratio is not None:
                continuous_delta = abs(end_ratio - start_ratio)
        compatible = (
            sampling_ambiguity is not None
            or start_value == end_value
            or (
                field == "handHeight"
                and continuous_delta is not None
                and continuous_delta <= SOURCE_ENDPOINT_RETURN_HAND_HEIGHT_DELTA_RATIO_MAX
            )
            or (
                field == "stance"
                and "split" not in {start_value, end_value}
                and {start_value, end_value}
                <= {"narrow", "shoulder_width", "wide"}
            )
            or (
                source_pose_constraint_compatibility(
                    start_value,
                    end_value,
                    field=field,
                )
                and source_pose_constraint_compatibility(
                    end_value,
                    start_value,
                    field=field,
                )
            )
        )
        comparison: dict[str, Any] = {
            "field": field,
            "start": start_value,
            "end": end_value,
            "passed": compatible,
        }
        if sampling_ambiguity is not None:
            comparison["samplingAmbiguous"] = True
            comparison.update(sampling_ambiguity)
            sampling_ambiguous_fields.append(field)
        if continuous_delta is not None:
            comparison["normalizedDelta"] = round(continuous_delta, 6)
            comparison["maxNormalizedDelta"] = (
                SOURCE_ENDPOINT_RETURN_HAND_HEIGHT_DELTA_RATIO_MAX
            )
        if field == "torsoOrientation":
            torso_projection = source_pose_torso_projection_evidence(start, end)
            if torso_projection is not None:
                comparison["torsoProjectionEvidence"] = torso_projection
                if (
                    not compatible
                    and not torso_projection["hardThreeDimensionalClassificationSupported"]
                ):
                    # Preserve the measured label difference and fail closed,
                    # but do not promote projection ambiguity to a proven
                    # different 3-D endpoint state.
                    comparison["unresolved"] = True
                    comparison["reason"] = "planar_torso_classification_unresolved"
        comparisons.append(comparison)
    root_displacement_ratios = source_pose_endpoint_root_displacement_ratios(
        start,
        end,
    )
    root_displacement_uncertainty = source_pose_endpoint_root_displacement_uncertainty(
        start,
        end,
    )
    if root_displacement_ratios is not None:
        for field, displacement, uncertainty_key in zip(
            ("rootHorizontalPosition", "rootVerticalPosition"),
            root_displacement_ratios,
            ("horizontal", "vertical"),
        ):
            interval = (
                root_displacement_uncertainty.get(uncertainty_key)
                if isinstance(root_displacement_uncertainty, dict)
                else None
            )
            if interval is not None:
                # Only a range entirely beyond the limit proves displacement.
                passed = interval["min"] <= SOURCE_ENDPOINT_RETURN_ROOT_DISPLACEMENT_RATIO_MAX
                sampling_ambiguous = bool(
                    passed
                    and interval["max"] > SOURCE_ENDPOINT_RETURN_ROOT_DISPLACEMENT_RATIO_MAX
                )
            else:
                passed = displacement <= SOURCE_ENDPOINT_RETURN_ROOT_DISPLACEMENT_RATIO_MAX
                sampling_ambiguous = False
            comparison = {
                "field": field,
                "start": "source_start_root",
                "end": "source_end_root",
                "passed": passed,
                "normalizedDelta": round(displacement, 6),
                "maxNormalizedDelta": SOURCE_ENDPOINT_RETURN_ROOT_DISPLACEMENT_RATIO_MAX,
            }
            if interval is not None:
                comparison["normalizedDeltaRange"] = [
                    round(interval["min"], 6),
                    round(interval["max"], 6),
                ]
            if sampling_ambiguous:
                comparison["samplingAmbiguous"] = True
                sampling_ambiguous_fields.append(field)
            comparisons.append(comparison)
    return {
        "available": bool(comparisons),
        "passed": bool(comparisons) and all(item["passed"] for item in comparisons),
        "comparisons": comparisons,
        "consistentFields": [
            str(item["field"])
            for item in comparisons
            if item["passed"]
        ],
        "inconsistentFields": [
            str(item["field"])
            for item in comparisons
            if not item["passed"]
        ],
        "samplingAmbiguousFields": sorted(set(sampling_ambiguous_fields)),
        "unresolvedFields": [
            str(item["field"]) for item in comparisons if item.get("unresolved")
        ],
        "contradictedFields": [
            str(item["field"])
            for item in comparisons
            if not item["passed"] and not item.get("unresolved")
        ],
    }


def source_pose_endpoint_root_displacement_ratios(
    start: dict[str, Any],
    end: dict[str, Any],
) -> tuple[float, float] | None:
    def root_position(endpoint: dict[str, Any]) -> list[float] | None:
        joints = endpoint.get("medianJointPositions")
        if not isinstance(joints, dict):
            return None
        pelvis = joints.get("pelvis")
        if is_point3(pelvis):
            return [float(value) for value in pelvis[:3]]
        midpoint = source_pose_midpoint3(
            joints.get("left_hip"),
            joints.get("right_hip"),
        )
        return midpoint if is_point3(midpoint) else None

    start_root = root_position(start)
    end_root = root_position(end)
    start_span = parse_optional_float(start.get("bodySpan"))
    end_span = parse_optional_float(end.get("bodySpan"))
    if (
        start_root is None
        or end_root is None
        or start_span is None
        or end_span is None
    ):
        return None
    body_span = statistics.median((start_span, end_span))
    if body_span <= 1e-6:
        return None
    return (
        abs(start_root[0] - end_root[0]) / body_span,
        abs(start_root[1] - end_root[1]) / body_span,
    )


def source_pose_endpoint_support_displacement_evidence(
    start: dict[str, Any],
    end: dict[str, Any],
) -> dict[str, Any]:
    """Measure whether endpoint support locations are observably distinct."""

    def support_center(endpoint: dict[str, Any]) -> list[float] | None:
        joints = endpoint.get("medianJointPositions")
        if not isinstance(joints, dict):
            return None
        return source_pose_midpoint3(joints.get("left_ankle"), joints.get("right_ankle"))

    start_support = support_center(start)
    end_support = support_center(end)
    spans = [
        value
        for endpoint in (start, end)
        if (value := parse_optional_float(endpoint.get("bodySpan"))) is not None and value > 1e-6
    ]
    if start_support is None or end_support is None or not spans:
        return {"available": False, "passed": False, "reason": "endpoint_support_points_unavailable"}
    body_span = statistics.median(spans)
    horizontal_ratio = abs(float(end_support[0]) - float(start_support[0])) / body_span
    vertical_ratio = abs(float(end_support[1]) - float(start_support[1])) / body_span
    displacement_ratio = math.hypot(horizontal_ratio, vertical_ratio)
    # A change smaller than the established boundary-motion resolution cannot
    # distinguish a new support plane from detector/camera drift. Reuse that
    # existing resolution boundary instead of introducing an exercise-specific
    # box-height or travel requirement.
    min_resolved_ratio = 0.16
    return {
        "available": True,
        "passed": displacement_ratio >= min_resolved_ratio,
        "normalizedDisplacement": round(displacement_ratio, 6),
        "horizontalDisplacementRatio": round(horizontal_ratio, 6),
        "verticalDisplacementRatio": round(vertical_ratio, 6),
        "minResolvedDisplacementRatio": min_resolved_ratio,
    }


def source_pose_endpoint_hand_height_ratio(endpoint: dict[str, Any]) -> float | None:
    body_span = parse_optional_float(endpoint.get("bodySpan"))
    joints = endpoint.get("medianJointPositions")
    if body_span is None or body_span <= 1e-6 or not isinstance(joints, dict):
        return None
    wrists = [
        point
        for point in (joints.get("left_wrist"), joints.get("right_wrist"))
        if is_point3(point)
    ]
    hip = joints.get("pelvis")
    if not is_point3(hip):
        hip = source_pose_midpoint3(joints.get("left_hip"), joints.get("right_hip"))
    if not wrists or not is_point3(hip):
        return None
    wrist_y = statistics.median(float(point[1]) for point in wrists)
    return (wrist_y - float(hip[1])) / body_span


def source_phase_corroborates_single_return_cycle(
    phase_metrics: dict[str, Any] | None,
    contract: dict[str, Any] | None,
) -> bool:
    return bool(
        isinstance(contract, dict)
        and observable_motion_spec_requires_return(contract)
        and isinstance(phase_metrics, dict)
        and phase_metrics.get("required") is True
        and phase_metrics.get("passed") is True
        and phase_metrics.get("hasCompleteMajorCycle") is True
        and phase_metrics.get("hasSingleMajorCycle") is not False
    )


def validate_source_pose_endpoints_against_contract(
    endpoint_features: dict[str, Any] | None,
    contract: dict[str, Any] | None,
    *,
    phase_metrics: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not isinstance(endpoint_features, dict) or not endpoint_features.get("available"):
        return {"available": False, "passed": True, "skippedReason": "source_pose_endpoints_unavailable"}
    if not isinstance(contract, dict):
        return {"available": False, "passed": True, "skippedReason": "exercise_motion_contract_unavailable"}
    mismatches: list[dict[str, Any]] = []
    blocking_mismatches: list[dict[str, Any]] = []
    sampling_ambiguous_comparisons: list[dict[str, Any]] = []
    comparisons: list[dict[str, str]] = []
    completion_mode = contract_completion_mode(contract)
    start_constraints = contract.get("startPoseConstraints")
    end_constraints = contract.get("endPoseConstraints")
    transition_defining_fields = {
        field
        for field in ("supportMode", "handHeight", "torsoOrientation", "kneeState", "stance")
        if completion_mode == "distinct_end_state"
        and isinstance(start_constraints, dict)
        and isinstance(end_constraints, dict)
        and str(start_constraints.get(field) or "any") not in {"any", "unknown"}
        and str(end_constraints.get(field) or "any") not in {"any", "unknown"}
        and str(start_constraints.get(field)) != str(end_constraints.get(field))
    }
    explicit = explicit_endpoint_requirements(
        str(contract.get("exerciseName") or ""), completion_mode=contract_completion_mode(contract),
    )
    distinct_support_required = contract_requires_distinct_external_support_end_state(contract)
    for endpoint, contract_key in (("start", "startPoseConstraints"), ("end", "endPoseConstraints")):
        observed = endpoint_features.get(endpoint)
        expected = contract.get(contract_key)
        if not isinstance(observed, dict):
            continue
        if not isinstance(expected, dict):
            expected = {}
        for field in ("supportMode", "handHeight", "torsoOrientation", "kneeState", "stance"):
            explicit_value = endpoint_requirement(explicit, endpoint, field)
            if not expected and explicit_value is None:
                continue
            expected_value = explicit_value or str(expected.get(field) or "any")
            observed_value = str(observed.get(field) or "unknown")
            passed = source_pose_constraint_compatibility(expected_value, observed_value, field=field)
            sampling_ambiguity: dict[str, Any] | None = None
            if not passed:
                # The point label can be one of several labels the boundary
                # window actually supports. Do not turn that sampling choice
                # into a hard contradiction with the contract.
                sampling_ambiguity = source_pose_endpoint_label_sampling_ambiguity(
                    observed, field, expected_value
                )
                if sampling_ambiguity is not None:
                    passed = True
            comparison: dict[str, Any] = {
                "endpoint": endpoint,
                "field": field,
                "expected": expected_value,
                "observed": observed_value,
                "passed": passed,
            }
            if sampling_ambiguity is not None:
                comparison["samplingAmbiguous"] = True
                comparison.update(sampling_ambiguity)
                sampling_ambiguous_comparisons.append(comparison)
            comparisons.append(comparison)
            if not passed:
                mismatches.append(comparison)
                horizontal_posture = "horizontal" in {
                    str(expected.get("torsoOrientation") or "any"),
                    str(observed.get("torsoOrientation") or "unknown"),
                }
                primary_regions = {
                    str(region).strip().casefold()
                    for region in contract.get("primaryMovingRegions") or []
                }
                hand_height_is_motion_critical = not primary_regions or bool(
                    primary_regions
                    & {
                        "arms",
                        "arm",
                        "shoulders",
                        "shoulder",
                        "elbows",
                        "elbow",
                        "hands",
                        "hand",
                        "wrists",
                        "wrist",
                    }
                )
                if (
                    field == "handHeight"
                    and not horizontal_posture
                    and hand_height_is_motion_critical
                ) or (
                    field == "supportMode"
                    and expected_value not in {"any", "unknown"}
                    and observed_value not in {"any", "unknown"}
                    and not horizontal_posture
                ) or (
                    field == "stance"
                    and (
                        "split" in {expected_value, observed_value}
                        or (expected_value == "shoulder_width" and observed_value == "wide")
                    )
                ) or (
                    field in transition_defining_fields
                ):
                    blocking_mismatches.append(comparison)
    distinct_support_evidence: dict[str, Any] | None = None
    if distinct_support_required:
        start_features = endpoint_features.get("start")
        end_features = endpoint_features.get("end")
        if isinstance(start_features, dict) and isinstance(end_features, dict):
            distinct_support_evidence = source_pose_endpoint_support_displacement_evidence(
                start_features,
                end_features,
            )
        else:
            distinct_support_evidence = {
                "available": False,
                "passed": False,
                "reason": "endpoint_support_features_unavailable",
            }
        comparison = {
            "endpoint": "transition",
            "field": "externalSupportLocation",
            "expected": "distinct_support_end_state",
            "observed": (
                "resolved_support_transition"
                if distinct_support_evidence.get("passed") is True
                else "unresolved_support_transition"
            ),
            "passed": distinct_support_evidence.get("passed") is True,
            **distinct_support_evidence,
        }
        comparisons.append(comparison)
        if not comparison["passed"]:
            mismatches.append(comparison)
            blocking_mismatches.append(comparison)
    raw_blocking_mismatches = list(blocking_mismatches)
    return_endpoint_consistency = source_pose_return_endpoint_consistency(endpoint_features)
    return_cycle_corroborated = source_phase_corroborates_single_return_cycle(
        phase_metrics,
        contract,
    )
    if (
        completion_mode == "return_to_start"
        and return_endpoint_consistency.get("available") is True
        and return_endpoint_consistency.get("passed") is False
    ):
        return_mismatch = {
            "endpoint": "transition",
            "field": "returnEndpointConsistency",
            "expected": "start_state",
            "observed": "different_end_state",
            "passed": False,
            "inconsistentFields": return_endpoint_consistency.get("inconsistentFields", []),
        }
        unresolved_fields = return_endpoint_consistency.get("unresolvedFields", [])
        if unresolved_fields:
            return_mismatch["unresolvedFields"] = unresolved_fields
            return_mismatch["contradictedFields"] = return_endpoint_consistency.get(
                "contradictedFields", []
            )
            if not return_mismatch["contradictedFields"]:
                return_mismatch["observed"] = "unresolved_end_state"
                return_mismatch["unresolved"] = True
        comparisons.append(return_mismatch)
        mismatches.append(return_mismatch)
        blocking_mismatches.append(return_mismatch)
    consistent_fields = {
        str(field)
        for field in return_endpoint_consistency.get("consistentFields") or []
    }
    return_cycle_contract_reconciliation_allowed = bool(
        return_cycle_corroborated
        and return_endpoint_consistency.get("passed") is True
    )
    downgraded_mismatches = [
        mismatch
        for mismatch in blocking_mismatches
        if return_cycle_contract_reconciliation_allowed
        and str(mismatch.get("field") or "") in consistent_fields
    ]
    if downgraded_mismatches:
        blocking_mismatches = [
            mismatch for mismatch in blocking_mismatches if mismatch not in downgraded_mismatches
        ]
    explicit = explicit_endpoint_requirements(
        str(contract.get("exerciseName") or ""), completion_mode=contract_completion_mode(contract),
    )
    contract_status = str(contract.get("status") or contract.get("exerciseMotionContractStatus") or "").casefold()
    contract_source = str(contract.get("source") or "").casefold()
    generated_pose_expectations_are_advisory = (
        contract_status == "generated"
        or "llm" in contract_source
        or contract_source == "two_scale_revalidation"
    )
    defined_return_geometry_mismatch = (
        contract.get("actionDefinitionAuthority") == "structured_definition"
        and completion_mode == "return_to_start"
        and bool({"rootHorizontalPosition", "rootVerticalPosition"}.intersection(
            return_endpoint_consistency.get("inconsistentFields") or []
        ))
    )
    for row in comparisons:
        if row.get("field") == "returnEndpointConsistency":
            # This row compares the retained source pose with itself. A
            # sampling-stable posture contradiction is genuine source evidence,
            # not a generated absolute-pose expectation, so a generated
            # contract must not downgrade it to advisory. Continuous root
            # displacement keeps its measured sampling-range uncertainty and
            # the existing generated-contract advisory semantics.
            definition_return = defined_return_geometry_mismatch
            inconsistent_fields = {
                str(field) for field in row.get("inconsistentFields") or []
            }
            root_displacement_only = bool(inconsistent_fields) and (
                inconsistent_fields
                <= {"rootHorizontalPosition", "rootVerticalPosition"}
            )
            if definition_return:
                row["requirementOrigin"] = "exercise_definition"
                row["definitionField"] = "completionMode"
            elif root_displacement_only:
                row["requirementOrigin"] = "generated_expectation"
            else:
                row["requirementOrigin"] = "source_endpoint_consistency"
            continue
        row["requirementOrigin"] = (
            "exercise_definition"
            if endpoint_requirement(
                explicit,
                str(row.get("endpoint") or ""),
                str(row.get("field") or ""),
            ) is not None
            else "generated_expectation"
        )
    generated_expectation_mismatches = [
        mismatch
        for mismatch in blocking_mismatches
        if generated_pose_expectations_are_advisory
        and mismatch.get("requirementOrigin") == "generated_expectation"
    ]
    if generated_expectation_mismatches:
        blocking_mismatches = [
            mismatch
            for mismatch in blocking_mismatches
            if mismatch not in generated_expectation_mismatches
        ]
    blocking_signatures = {
        (row.get("endpoint"), row.get("field")) for row in blocking_mismatches
    }
    for row in comparisons:
        explicit_value = endpoint_requirement(
            explicit,
            str(row.get("endpoint") or ""),
            str(row.get("field") or ""),
        )
        if (
            explicit_value is not None
            and row.get("observed") not in {None, "unknown", "any"}
            and row.get("observed") != explicit_value
            and row.get("samplingAmbiguous") is not True
        ):
            signature = (row.get("endpoint"), row.get("field"))
            if signature not in blocking_signatures:
                blocking_mismatches.append(row)
                blocking_signatures.add(signature)
    return {
        # A return-only contract can have no explicit endpoint-label rows.
        # Its measured return comparison still constitutes endpoint evidence.
        "available": bool(comparisons) or bool(return_endpoint_consistency.get("available")),
        "passed": not blocking_mismatches,
        "comparisons": comparisons,
        "mismatches": mismatches,
        "rawBlockingMismatches": raw_blocking_mismatches,
        "blockingMismatches": blocking_mismatches,
        "diagnosticOnlyMismatches": [
            mismatch for mismatch in mismatches if mismatch not in blocking_mismatches
        ],
        "generatedExpectationMismatches": generated_expectation_mismatches,
        "transitionDefiningFields": sorted(transition_defining_fields),
        "distinctExternalSupportEndStateRequired": distinct_support_required,
        "distinctExternalSupportTransitionEvidence": distinct_support_evidence,
        "returnEndpointConsistency": return_endpoint_consistency,
        "returnCycleCorroborated": return_cycle_corroborated,
        "returnCycleContractReconciliationAllowed": (
            return_cycle_contract_reconciliation_allowed
        ),
        "contractMismatchesDowngradedByReturnCycle": downgraded_mismatches,
        "samplingAmbiguousMismatches": sampling_ambiguous_comparisons,
    }


def source_foot_orientation_phase_tracks(
    source_pose_payload: dict[str, Any], support_evidence: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Derive source-only foot pitch tracks from hash- and clock-bound ankle-to-toe rays."""
    patch = support_evidence.get("footPatchEvidence") or {}
    digest = support_evidence.get("sourceVideoSha256")
    if (patch.get("available") is not True or not isinstance(digest, str) or not digest
            or patch.get("sourceVideoSha256") != digest
            or patch.get("sourceTimeBasis") != "absolute_source_video"):
        return {}
    frames = source_pose_payload.get("frames")
    if not isinstance(frames, list) or len(frames) < FULL_REPETITION_PHASE_COMPLETENESS_MIN_FRAMES:
        return {}
    try:
        origin = float(source_pose_payload.get("sourceTimeOriginSec"))
        patch_origin = float(patch.get("sourceTimeOriginSec"))
    except (TypeError, ValueError):
        return {}
    if not math.isfinite(origin) or not math.isfinite(patch_origin) or abs(origin - patch_origin) > 1e-6:
        return {}
    tracks: dict[str, dict[str, Any]] = {}
    for side in ("left", "right"):
        rows = ((patch.get("feet") or {}).get(side) or {}).get("rayObservations")
        if not isinstance(rows, list) or len(rows) < FULL_REPETITION_PHASE_COMPLETENESS_MIN_FRAMES:
            continue
        usable = []
        for row in rows:
            if not isinstance(row, dict) or (parse_optional_float(row.get("confidence")) or 0.0) < 0.8:
                continue
            ray = row.get("ankleToToeImageRay")
            time_value = parse_optional_float(row.get("sourceTimeSec"))
            if not isinstance(ray, (list, tuple)) or len(ray) < 2 or time_value is None:
                continue
            dx, dy = parse_optional_float(ray[0]), parse_optional_float(ray[1])
            if dx is None or dy is None or math.hypot(dx, dy) <= 1e-8:
                continue
            usable.append((
                time_value, math.atan2(dy, dx), row.get("sourceFrameIndex"),
                row.get("sourceParentFrameIndex"),
                parse_optional_float(row.get("confidence")),
            ))
        usable.sort()
        intervals = [b[0] - a[0] for a, b in zip(usable, usable[1:]) if b[0] > a[0]]
        if len(usable) < FULL_REPETITION_PHASE_COMPLETENESS_MIN_FRAMES or not intervals:
            continue
        ordered_intervals = sorted(intervals)
        middle = len(ordered_intervals) // 2
        median_interval = (ordered_intervals[middle] if len(ordered_intervals) % 2
                           else (ordered_intervals[middle - 1] + ordered_intervals[middle]) / 2.0)
        pose_times = []
        for frame in frames:
            frame_time = parse_optional_float(frame.get("sourceTimeSec")) if isinstance(frame, dict) else None
            if frame_time is None and isinstance(frame, dict):
                relative = parse_optional_float(frame.get("timeSec"))
                frame_time = origin + relative if relative is not None else None
            if frame_time is None:
                pose_times = []
                break
            pose_times.append(frame_time)
        tolerance = 0.51 * median_interval
        if (len(pose_times) != len(frames)
                or usable[0][0] > pose_times[0] + tolerance
                or usable[-1][0] < pose_times[-1] - tolerance
                or max(intervals) > 3.0 * median_interval + 1e-9):
            continue
        unwrapped = [float(usable[0][1])]
        for _, angle, _, _, _ in usable[1:]:
            delta = float(angle) - unwrapped[-1]
            delta = (delta + math.pi) % (2.0 * math.pi) - math.pi
            unwrapped.append(unwrapped[-1] + delta)
        values = [value - unwrapped[0] for value in unwrapped]
        value_range = float(max(values) - min(values))
        sample_frame_indices = [min(range(len(pose_times)), key=lambda index: abs(pose_times[index] - row[0]))
                                for row in usable]
        frame_index_domain = (
            "selected_segment" if any(row[3] is not None for row in usable)
            else "source_video"
        )
        tracks[side] = {"joint": f"{side}_foot_orientation", "values": values,
                        "range": value_range, "rangeRatio": value_range / math.pi,
                        "rangeNormalization": math.pi, "unit": "aspect_corrected_image_plane_radian",
                        "sourceVideoSha256": digest, "sourceTimeOriginSec": origin,
                        "sampleFrameIndices": sample_frame_indices,
                        "observationFrameIndices": [row[2] for row in usable],
                        "observationFrameIndexDomain": frame_index_domain,
                        "observationParentFrameIndices": [row[3] for row in usable],
                        "sampleTimesSec": [row[0] for row in usable],
                        "sampleConfidences": [row[4] for row in usable],
                        "sampleCount": len(values), "minimumRayConfidence": 0.8}
    return tracks


GENERIC_OBSERVABLE_MOTION_MIN_RANGE_RATIO = 0.035
GENERIC_OBSERVABLE_MOTION_MIN_FLEXION_RANGE_RATIO = 0.08
GENERIC_OBSERVABLE_MOTION_REFERENCE_PATTERNS = {
    "body_toward_anchor",
    "body_away_from_anchor",
    "limb_toward_body",
    "limb_away_from_body",
}


def materialized_observable_motion_spec_metrics(
    frames: list[dict[str, Any]],
    *,
    spec: dict[str, Any],
    body_span: float,
    foot_orientation_tracks: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    primary_regions = [str(region) for region in spec.get("primaryMovingRegions", [])]
    reference_regions = [str(region) for region in spec.get("referenceRegions", [])]
    axis = str(spec.get("primaryAxis") or "any")
    pattern = str(spec.get("motionPattern") or "other")
    from exercise_motion_pkg.source_observability import associated_observable_moving_regions
    measured_primary_regions = associated_observable_moving_regions(primary_regions, pattern)
    moving_groups = skeleton_joint_groups_for_observable_regions(measured_primary_regions)
    reference_groups = skeleton_joint_groups_for_observable_regions(reference_regions)
    primary_motion_range = max(
        (
            representative_joint_axis_motion_ratio(
                frames,
                group,
                body_span=body_span,
                axis=axis,
            )
            for group in moving_groups
        ),
        default=0.0,
    )
    relative_motion_range = max(
        (
            representative_joint_relative_axis_motion_ratio(
                frames,
                moving_group,
                reference_group,
                body_span=body_span,
                axis=axis,
            )
            for moving_group in moving_groups
            for reference_group in reference_groups
        ),
        default=0.0,
    )
    flexion_range = observable_motion_flexion_range(frames, primary_regions)
    target_motion_range = observable_target_motion_range(
        primary_motion_range=primary_motion_range,
        relative_motion_range=relative_motion_range,
        flexion_range=flexion_range,
        reference_regions=reference_regions,
        motion_pattern=pattern,
    )
    # ``None`` means no output foot-orientation observable was supplied; a
    # measured flat track is still a real zero and stays distinguishable.
    foot_orientation_range: float | None = None
    if pattern == "distal_limb_vertical":
        if foot_orientation_tracks:
            foot_orientation_range = max(
                (float(track.get("rangeRatio") or 0.0) for track in foot_orientation_tracks.values()),
                default=0.0,
            )
            target_motion_range = max(target_motion_range, foot_orientation_range)
    min_motion_range = (
        GENERIC_OBSERVABLE_MOTION_MIN_FLEXION_RANGE_RATIO
        if pattern == "joint_flex_extend" and flexion_range >= target_motion_range
        else GENERIC_OBSERVABLE_MOTION_MIN_RANGE_RATIO
    )
    failure_reasons: list[str] = []
    if not moving_groups:
        failure_reasons.append("missing_observable_primary_moving_region")
    if pattern in GENERIC_OBSERVABLE_MOTION_REFERENCE_PATTERNS and reference_regions and not reference_groups:
        failure_reasons.append("missing_observable_reference_region")
    if target_motion_range < min_motion_range:
        failure_reasons.append("weak_observable_target_motion")
    return {
        "required": True,
        "passed": not failure_reasons,
        "profile": None,
        "target": "observable_motion_spec",
        "observableMotionSpec": spec,
        "failureReasons": failure_reasons,
        "frameCount": len(frames),
        "bodySpan": body_span,
        "primaryMotionRegions": primary_regions,
        "measuredPrimaryMotionRegions": measured_primary_regions,
        "referenceRegions": reference_regions,
        "primaryAxis": axis,
        "motionPattern": pattern,
        "primaryMotionRangeRatio": primary_motion_range,
        "relativeMotionRangeRatio": relative_motion_range,
        "flexionRangeRatio": flexion_range,
        "targetMotionReferenceRangeRatio": target_motion_range,
        "footOrientationRangeRatio": foot_orientation_range,
        "footOrientationRangeUnit": (
            "fraction_of_pi_aspect_corrected_image_plane_radian"
            if foot_orientation_range is not None else None
        ),
        "minTargetMotionRangeRatio": min_motion_range,
    }


def dominant_observable_motion_phase_track(
    frames: list[dict[str, Any]],
    *,
    spec: dict[str, Any],
    body_span: float,
    foot_orientation_tracks: dict[str, dict[str, Any]] | None = None,
    require_audited_evidence: bool = False,
) -> dict[str, Any] | None:
    """Build the phase track from the contract's observable relationship.

    Root-relative joint selection cannot represent exercises where most of the
    body translates relative to a planted support (for example, a pull-up).
    This uses the same generic moving/reference regions as the observability
    gate, without exercise-name or joint-range rules.
    """
    if body_span <= 1e-6:
        return None
    if str(spec.get("motionPattern") or "") == "distal_limb_vertical" and foot_orientation_tracks:
        orientation_candidates = [
            track for track in foot_orientation_tracks.values()
            if len(track.get("values") or []) >= FULL_REPETITION_PHASE_COMPLETENESS_MIN_FRAMES
            and len(track.get("sampleFrameIndices") or []) == len(track.get("values") or [])
            and (track.get("sampleFrameIndices") or [None])[0] <= 1
            and (track.get("sampleFrameIndices") or [None])[-1] >= len(frames) - 2
            and phase_track_signal_evidence(track.get("values") or []).get("resolved")
        ]
        if orientation_candidates:
            selected = max(orientation_candidates, key=lambda track: float(track.get("range") or 0.0))
            return {
                "joint": selected["joint"], "axis": 0, "axisName": "foot_orientation",
                "configuredAxis": str(spec.get("primaryAxis") or "vertical"),
                "values": list(selected["values"]),
                "sampleFrameIndices": list(selected["sampleFrameIndices"]),
                "range": float(selected["range"]), "rangeNormalization": math.pi,
                "selection": (
                    selected.get("selection") or "observable_source_foot_orientation"
                ), "referenceJoint": None,
                "motionUnit": selected.get("unit") or "aspect_corrected_image_plane_radian",
                "sourceSampleTimesSec": list(selected.get("sampleTimesSec") or []),
                "sourceSampleConfidences": list(selected.get("sampleConfidences") or []),
                "sourceObservationFrameIndices": list(selected.get("observationFrameIndices") or []),
            }
    from exercise_motion_pkg.source_observability import associated_observable_moving_regions
    measured_primary_regions = associated_observable_moving_regions(
        [str(region) for region in spec.get("primaryMovingRegions", [])],
        str(spec.get("motionPattern") or "other"),
    )
    moving_groups = skeleton_joint_groups_for_observable_regions(measured_primary_regions)
    reference_groups = skeleton_joint_groups_for_observable_regions(
        str(region) for region in spec.get("referenceRegions", [])
    )
    configured_axis = str(spec.get("primaryAxis") or "any")
    planar_depth_fallback = configured_axis == "depth" and source_pose_frames_are_planar(frames)
    if planar_depth_fallback:
        # Exact source poses are reconstructed from image-space keypoints and
        # therefore cannot observe camera depth. Preserve the contract's depth
        # axis for 3D output, but derive source-cycle timing from either visible
        # image axis instead of manufacturing a zero-motion phase track.
        axes = ("horizontal", "vertical")
    elif configured_axis in {"horizontal", "vertical", "depth"}:
        axes = (configured_axis,)
    else:
        axes = ("horizontal", "vertical", "depth")
    axis_indexes = {"horizontal": 0, "vertical": 1, "depth": 2}
    candidates: list[dict[str, Any]] = []

    def add_track(
        moving_group: tuple[str, ...],
        *,
        axis: str,
        reference_group: tuple[str, ...] | None,
    ) -> None:
        values: list[float] = []
        axis_index = axis_indexes[axis]
        sample_indices: list[int] = []
        for frame_index, frame in enumerate(frames):
            joints = frame.get("joints")
            if not isinstance(joints, dict):
                continue
            moving = representative_joint_center(joints, moving_group)
            if moving is None:
                continue
            value = moving[axis_index]
            if reference_group is not None:
                reference = representative_joint_center(joints, reference_group)
                if reference is None:
                    continue
                value -= reference[axis_index]
            values.append(float(value))
            sample_indices.append(frame_index)
        if len(values) < FULL_REPETITION_PHASE_COMPLETENESS_MIN_FRAMES:
            return
        value_range = max(values) - min(values)
        candidates.append(
            {
                "joint": "+".join(moving_group),
                "axis": axis_index,
                "axisName": axis,
                "configuredAxis": configured_axis,
                "axisFallback": (
                    "planar_source_depth_unobservable" if planar_depth_fallback else None
                ),
                "values": values,
                "sampleFrameIndices": sample_indices,
                "range": value_range,
                "rangeNormalization": body_span,
                "selection": (
                    "observable_motion_spec_relative"
                    if reference_group is not None
                    else "observable_motion_spec_primary"
                ),
                "referenceJoint": (
                    "+".join(reference_group) if reference_group is not None else None
                ),
            }
        )

    def bilateral_pair(
        group: tuple[str, ...] | None, *, require_explicit_pair: bool = False,
    ) -> tuple[str, str] | None:
        if group is None:
            return None
        if require_explicit_pair and len(group) > 2:
            return None
        names = set(group)
        pairs = [
            (name, f"right_{name[5:]}")
            for name in group if name.startswith("left_")
            and f"right_{name[5:]}" in names
        ]
        if not pairs and len(group) == 1 and group[0].startswith("left_"):
            pairs = [(group[0], f"right_{group[0][5:]}")]
        elif not pairs and len(group) == 1 and group[0].startswith("right_"):
            pairs = [(f"left_{group[0][6:]}", group[0])]
        if len(pairs) != 1:
            return None
        return pairs[0]

    def add_bilateral_track(
        moving_group: tuple[str, ...],
        *,
        axis: str,
        reference_group: tuple[str, ...] | None,
    ) -> None:
        if axis != configured_axis:
            return
        # A raw detector pair is not, by itself, evidence that the association
        # owner abstained only on side identity.  Require an explicit bilateral
        # contract and an owner receipt bound to this exposure and source clock.
        relation_approved = (
            spec.get("bilateralPhaseRelations")
            == ["knees_relative_to_shoulders_horizontal"]
            and moving_group in (("left_knee",), ("right_knee",), ("left_knee", "right_knee"))
            and reference_group == ("left_shoulder", "right_shoulder")
            and axis == "horizontal"
        )
        if not relation_approved:
            return
        expected_source_hash = str(spec.get("verifiedSourceVideoSha256") or "").casefold()
        expected_clock_hash = str(spec.get("verifiedSourceFrameClockSha256") or "").casefold()
        if (not re.fullmatch(r"[0-9a-f]{64}", expected_source_hash)
                or not re.fullmatch(r"[0-9a-f]{64}", expected_clock_hash)):
            return
        moving_pair = bilateral_pair(moving_group, require_explicit_pair=True)
        reference_pair = bilateral_pair(reference_group)
        if moving_pair is None or reference_pair is None:
            return
        axis_index = axis_indexes[axis]
        values: list[float] = []
        confidences: list[float] = []
        times: list[float] = []
        for frame in frames:
            owner_receipts = frame.get("bilateralAssociation")
            source_hash = str(frame.get("sourceVideoSha256") or "").casefold()
            clock_hash = str(frame.get("sourceFrameClockSha256") or "").casefold()
            pts_time = parse_optional_float(frame.get("sourcePtsTimeSec"))
            receipt = (
                owner_receipts.get("pairs", {}).get(moving_pair[0][5:])
                if isinstance(owner_receipts, dict)
                and isinstance(owner_receipts.get("pairs"), dict) else None
            )
            reference_receipt = (
                owner_receipts.get("pairs", {}).get(reference_pair[0][5:])
                if isinstance(owner_receipts, dict)
                and isinstance(owner_receipts.get("pairs"), dict) else None
            )
            frame_time = parse_optional_float(frame.get("sourceTimeSec"))
            pts_ticks = frame.get("sourcePtsTicks")
            pts_time_base = parse_optional_float(frame.get("sourcePtsTimeBaseSec"))
            pts_origin = parse_optional_float(frame.get("sourcePtsOriginSec"))
            if pts_origin is None:
                pts_origin = 0.0
            frame_origin = parse_optional_float(frame.get("sourceTimeOriginSec")) or 0.0
            receipt_status = receipt.get("status") if isinstance(receipt, dict) else None
            canonical_joints = frame.get("joints")
            withheld = (
                not isinstance(canonical_joints, dict)
                or any(name not in canonical_joints for name in moving_pair)
            )
            status_is_supported = (
                receipt_status == "unknown"
                and receipt.get("reason") == "side_identity_abstained"
                and withheld
            ) or (
                receipt_status in ("detector_labels_unverified", "inferred_swap")
                and not withheld
            )
            if (not isinstance(receipt, dict)
                    or frame.get("_verifiedSourcePoseAssociationAuthority")
                    is not _SOURCE_PHASE_ASSOCIATION_AUTHORITY
                    or receipt.get("owner") != "source_pose_association"
                    or not status_is_supported
                    or receipt.get("sameExposureRawContributors") != list(moving_pair)
                    or receipt.get("rawContributorPoints") != {
                        name: frame.get("detectorJoints", {}).get(name)
                        for name in moving_pair
                    }
                    or receipt.get("rawContributorConfidence") != {
                        name: frame.get("detectorJointConfidence", {}).get(name)
                        for name in moving_pair
                    }
                    or not isinstance(reference_receipt, dict)
                    or reference_receipt.get("owner") != "source_pose_association"
                    or reference_receipt.get("status") not in (
                        "unknown", "detector_labels_unverified", "inferred_swap")
                    or reference_receipt.get("sameExposureRawContributors") != list(reference_pair)
                    or reference_receipt.get("rawContributorPoints") != {
                        name: frame.get("detectorJoints", {}).get(name)
                        for name in reference_pair
                    }
                    or reference_receipt.get("rawContributorConfidence") != {
                        name: frame.get("detectorJointConfidence", {}).get(name)
                        for name in reference_pair
                    }
                    or source_hash != expected_source_hash
                    or clock_hash != expected_clock_hash
                    or receipt.get("sourceVideoSha256") != expected_source_hash
                    or receipt.get("sourceFrameClockSha256") != expected_clock_hash
                    or receipt.get("sourcePtsTicks") != pts_ticks
                    or receipt.get("sourcePtsTimeBaseSec") != pts_time_base
                    or (parse_optional_float(receipt.get("sourcePtsOriginSec")) or 0.0) != pts_origin
                    or receipt.get("sourceTimeSec") != frame_time
                    or reference_receipt.get("sourceVideoSha256") != expected_source_hash
                    or reference_receipt.get("sourceFrameClockSha256") != expected_clock_hash
                    or reference_receipt.get("sourcePtsTicks") != pts_ticks
                    or (parse_optional_float(reference_receipt.get("sourcePtsOriginSec")) or 0.0) != pts_origin
                    or reference_receipt.get("sourcePtsTimeBaseSec") != pts_time_base
                    or reference_receipt.get("sourceTimeSec") != frame_time
                    or not re.fullmatch(r"[0-9a-f]{64}", source_hash)
                    or not re.fullmatch(r"[0-9a-f]{64}", clock_hash)
                    or not isinstance(pts_ticks, int) or pts_time_base is None
                    or pts_time_base <= 0 or pts_time is None or frame_time is None
                    or abs(pts_ticks * pts_time_base - pts_time) > 1e-6
                    or not math.isfinite(pts_origin) or not math.isfinite(frame_origin)
                    or abs((pts_time - pts_origin) - (frame_time - frame_origin)) > 1e-6):
                return
            detector_joints = frame.get("detectorJoints")
            detector_confidence = frame.get("detectorJointConfidence")
            if not isinstance(detector_joints, dict) or not isinstance(detector_confidence, dict):
                return
            contributors = (*moving_pair, *reference_pair)
            points = [detector_joints.get(name) for name in contributors]
            scores = [parse_optional_float(detector_confidence.get(name)) for name in contributors]
            source_time = frame_time
            if (source_time is None or not math.isfinite(source_time)
                    or any(not is_point3(point) for point in points)
                    or any(score is None or not math.isfinite(score)
                           or score < MIN_KEYPOINT_CONFIDENCE or score > 1
                           for score in scores)):
                return
            moving_center = representative_joint_center(
                dict(zip(moving_pair, points[:2])), moving_pair)
            reference_center = representative_joint_center(
                dict(zip(reference_pair, points[2:])), reference_pair)
            if moving_center is None or reference_center is None:
                return
            values.append(float(moving_center[axis_index] - reference_center[axis_index]))
            confidences.append(float(min(scores)))
            times.append(float(source_time))
        if len(values) != len(frames) or any(
                right <= left for left, right in zip(times, times[1:])):
            return
        # A sampled terminal exposure may be appended after the regular grid.
        # Per-exposure verified PTS bindings above are the clock authority;
        # imposing a fitted uniform cadence rejects valid terminal samples.
        # Do not let a single common-mode detector excursion establish an
        # otherwise absent phase. Require every extreme to persist to a
        # neighboring exposure rather than accepting an isolated spike.
        low, high = min(values), max(values)
        if high - low <= 1e-9 or not any(
                values[index] >= high - .1 * (high - low)
                and (values[index - 1] >= high - .2 * (high - low)
                     or values[index + 1] >= high - .2 * (high - low))
                for index in range(1, len(values) - 1)
        ) or not any(
                values[index] <= low + .1 * (high - low)
                and (values[index - 1] <= low + .2 * (high - low)
                     or values[index + 1] <= low + .2 * (high - low))
                for index in range(1, len(values) - 1)
        ):
            return
        candidates.append({
            "joint": "+".join(moving_pair),
            "axis": axis_index,
            "axisName": axis,
            "configuredAxis": configured_axis,
            "axisFallback": "planar_source_depth_unobservable" if planar_depth_fallback else None,
            "values": values,
            "sampleFrameIndices": list(range(len(frames))),
            "range": max(values) - min(values),
            "rangeNormalization": body_span,
            "selection": "observable_motion_spec_bilateral_detector_midpoint",
            "referenceJoint": "+".join(reference_pair),
            "contributingJoints": list((*moving_pair, *reference_pair)),
            "sourceEvidence": "raw_detector_bilateral_midpoints",
            "sourceSampleTimesSec": times,
            "sourceSampleConfidences": confidences,
        })

    for moving_group in moving_groups:
        for axis in axes:
            if reference_groups:
                for reference_group in reference_groups:
                    add_track(moving_group, axis=axis, reference_group=reference_group)
                    add_bilateral_track(moving_group, axis=axis, reference_group=reference_group)
                    if spec.get("bilateralPhaseRelations") == [
                        "knees_relative_to_shoulders_horizontal"
                    ]:
                        add_bilateral_track(
                            moving_group,
                            axis=axis,
                            reference_group=("left_shoulder", "right_shoulder"),
                        )
            else:
                add_track(moving_group, axis=axis, reference_group=None)
    if not candidates:
        return None
    # Missing detections can erase a return phase entirely. Prefer a resolved
    # track observed throughout the interval over a larger but occluded track;
    # amplitude alone is not evidence that it represents the whole action.
    continuous_candidates = [
        candidate for candidate in candidates
        if len(candidate["values"]) == len(frames)
        and phase_track_signal_evidence(candidate["values"])["resolved"]
    ]
    # Keep the pre-audit winner intact: auditing must validate the candidate
    # selected by the legacy ranking, not preselect a different canonical
    # track. A verified bilateral candidate is an independent fallback only
    # when that legacy winner is incomplete.
    legacy_winner = max(
        continuous_candidates or candidates,
        key=lambda candidate: float(candidate["range"]) / body_span,
    )
    if not require_audited_evidence:
        return legacy_winner
    if source_phase_track_evidence_coverage(frames, legacy_winner).get("resolved") is True:
        return legacy_winner
    bilateral_candidates = [
        candidate for candidate in continuous_candidates
        if candidate.get("sourceEvidence") == "raw_detector_bilateral_midpoints"
        and candidate.get("axisName") == configured_axis
        and source_phase_track_evidence_coverage(frames, candidate).get("resolved") is True
    ]
    return max(
        bilateral_candidates,
        key=lambda candidate: float(candidate["range"]) / body_span,
        default=None,
    )


def output_foot_orientation_phase_tracks(
    payload: dict[str, Any],
    frames: list[dict[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    """Measure the baked clip's own foot pitch on the source gate's relationship.

    The source phase gate measures an aspect-corrected ankle-to-toe image ray.
    The output must measure the same angular relationship on its own geometry,
    never copy an observed source angle. The clip's current ankle-to-toe joint
    geometry supplies the output foot vector (falling back to
    ``foot_geometry.shoe_orientation_tracks`` only when joints are absent), and
    the retained source camera registration projects it into the same
    image-plane basis. Serialized ``shoeOrientation`` metadata is deliberately
    not an observation authority: it can be copied from the fit input and would
    hide a real joint repair. When no camera registration is bound the generic
    world foot pitch is measured instead and labelled as such. A side whose
    camera projection is degenerate (near-zero image-plane component) is omitted
    as unavailable rather than assigned a fabricated angle.

    A side without usable output geometry is omitted entirely, so callers can
    distinguish an unavailable observable from a measured zero.
    """
    fixed_rig = payload.get('fixedRig') or {}
    if 'materialFrames' in fixed_rig:
        from exercise_motion_pkg.material_axes import validate_material_frames
        validate_material_frames(fixed_rig)
    frame_values = [
        frame for frame in (frames if frames is not None else payload.get("frames") or [])
        if isinstance(frame, dict)
    ]
    if len(frame_values) < FULL_REPETITION_PHASE_COMPLETENESS_MIN_FRAMES:
        return {}
    joint_names = payload.get("jointNames")
    if not isinstance(joint_names, list) or not joint_names:
        return {}
    import numpy as np

    camera = (payload.get("sourcePoseCameraReference") or {}).get("camera")
    rotation = None
    if isinstance(camera, dict):
        try:
            candidate_rotation = np.asarray(camera.get("cameraRotation"), dtype=float)
        except (TypeError, ValueError, OverflowError):
            candidate_rotation = None
        if (candidate_rotation is not None
                and candidate_rotation.shape == (3, 3)
                and np.isfinite(candidate_rotation).all()):
            rotation = candidate_rotation

    def joint_forward_vectors(side: str) -> list[list[float]] | None:
        ankle_name, toe_name = f"{side}_ankle", f"{side}_foot"
        if ankle_name not in joint_names or toe_name not in joint_names:
            return None
        rows: list[list[float]] = []
        for frame in frame_values:
            joints = frame.get("joints")
            if not isinstance(joints, dict):
                return None
            ankle, toe = joints.get(ankle_name), joints.get(toe_name)
            if (not isinstance(ankle, (list, tuple)) or len(ankle) < 3
                    or not isinstance(toe, (list, tuple)) or len(toe) < 3):
                return None
            try:
                vector = [float(toe[index]) - float(ankle[index]) for index in range(3)]
            except (TypeError, ValueError, OverflowError):
                return None
            if (not all(math.isfinite(component) for component in vector)
                    or math.sqrt(sum(component * component for component in vector)) <= 1e-9):
                return None
            rows.append(vector)
        return rows

    def generated_forward_vectors() -> dict[str, Any] | None:
        from exercise_motion_pkg.shoe_geometry import shoe_orientation_tracks
        points = []
        for frame in frame_values:
            joints = frame.get("joints")
            if not isinstance(joints, dict):
                return None
            row = []
            for name in joint_names:
                point = joints.get(name)
                if not isinstance(point, (list, tuple)) or len(point) < 3:
                    return None
                try:
                    row.append([float(point[index]) for index in range(3)])
                except (TypeError, ValueError, OverflowError):
                    return None
            points.append(row)
        try:
            return shoe_orientation_tracks(
                {**payload, "frames": frame_values}, np.asarray(points, dtype=float),
            )
        except (KeyError, TypeError, ValueError):
            return None

    generated = None
    physical_vectors = None
    fixed_rig = payload.get('fixedRig') or {}
    if 'materialFrames' in fixed_rig:
        from exercise_motion_pkg.native_foot_observations import playback_foot_markers
        if len(frame_values) != len(fixed_rig.get('coordinates', [])):
            raise ValueError('physical foot phase requires the complete published key clock')
        physical_vectors = {}
        for side in ('left', 'right'):
            observations = [dict(leftFrame=index, rightFrame=index, alpha=0., motionSide=side)
                            for index in range(len(frame_values))]
            markers = playback_foot_markers(payload, observations)
            physical_vectors[side] = (markers['toe']-markers['ankle']).tolist()
    tracks: dict[str, dict[str, Any]] = {}
    for side in ("left", "right"):
        vectors = physical_vectors[side] if physical_vectors is not None else joint_forward_vectors(side)
        source = ("output_ankle_to_native_material_toe" if physical_vectors is not None
                  else "output_ankle_to_foot_joints")
        if vectors is None:
            if generated is None:
                generated = generated_forward_vectors() or {}
            generated_track = generated.get(side)
            forward = (generated_track or {}).get("forward") if isinstance(generated_track, dict) else None
            if forward is None:
                continue
            try:
                matrix = np.asarray(forward, dtype=float)
            except (TypeError, ValueError, OverflowError):
                continue
            if matrix.shape != (len(frame_values), 3) or not np.isfinite(matrix).all():
                continue
            lengths = np.linalg.norm(matrix, axis=1, keepdims=True)
            if np.any(lengths <= 1e-9):
                continue
            vectors = (matrix / lengths).tolist()
            source = "shoe_orientation_tracks"
        vectors_array = np.asarray(vectors, dtype=float)
        lengths = np.linalg.norm(vectors_array, axis=1, keepdims=True)
        vectors_array = vectors_array / np.maximum(lengths, 1e-12)
        if rotation is not None:
            # Match pose_fidelity's fixed scaled orthographic camera basis:
            # rotate into the camera frame, flip the image Y axis, and read the
            # image-plane direction. A constant similarity does not change an
            # angular range, so the fitted image transform is not required here.
            camera_vectors = (vectors_array @ rotation.T) * np.asarray([1.0, -1.0, -1.0])
            angles = np.arctan2(-camera_vectors[:, 1], camera_vectors[:, 0]).tolist()
            unit = "aspect_corrected_image_plane_radian"
            projection = "source_camera"
        else:
            horizontal = np.hypot(vectors_array[:, 0], vectors_array[:, 2])
            angles = np.arctan2(vectors_array[:, 1], horizontal).tolist()
            unit = "world_foot_pitch_radian"
            projection = "world_pitch"
        if rotation is not None:
            image_lengths = np.hypot(camera_vectors[:, 0], camera_vectors[:, 1])
            if (not np.isfinite(image_lengths).all()
                    or np.any(image_lengths <= 1e-8)):
                # A foot vector parallel to the camera axis has no observable
                # image-plane heading; an atan2 fallback would fabricate one.
                continue
        unwrapped = [angles[0]]
        for angle in angles[1:]:
            delta = angle - unwrapped[-1]
            delta = (delta + math.pi) % (2.0 * math.pi) - math.pi
            unwrapped.append(unwrapped[-1] + delta)
        values = [value - unwrapped[0] for value in unwrapped]
        value_range = float(max(values) - min(values))
        tracks[side] = {
            "joint": f"{side}_foot_orientation",
            "values": values,
            "range": value_range,
            "rangeRatio": value_range / math.pi,
            "rangeNormalization": math.pi,
            "unit": unit,
            "projection": projection,
            "selection": "observable_output_foot_orientation",
            "geometrySource": source,
            "sampleFrameIndices": list(range(len(frame_values))),
            "sampleCount": len(values),
        }
    return tracks


def source_pose_frames_are_planar(frames: list[dict[str, Any]]) -> bool:
    """Return whether populated pose coordinates contain no depth information."""
    saw_point = False
    for frame in frames:
        joints = frame.get("joints")
        if not isinstance(joints, dict):
            continue
        for point in joints.values():
            if not isinstance(point, (list, tuple)) or len(point) < 3:
                continue
            try:
                depth = float(point[2])
            except (TypeError, ValueError):
                continue
            if not math.isfinite(depth):
                continue
            saw_point = True
            if abs(depth) > 1e-12:
                return False
    return saw_point


def skeleton_joint_groups_for_observable_regions(regions: Iterable[str]) -> list[tuple[str, ...]]:
    groups: list[tuple[str, ...]] = []
    seen: set[tuple[str, ...]] = set()
    for region in regions:
        for group in skeleton_joint_groups_for_observable_region(str(region)):
            if group not in seen:
                groups.append(group)
                seen.add(group)
    return groups


def skeleton_joint_groups_for_observable_region(region: str) -> list[tuple[str, ...]]:
    if region == "torso":
        return [
            ("spine3", "spine2", "chest", "neck", "left_shoulder", "right_shoulder"),
            ("pelvis", "root", "hips", "left_hip", "right_hip"),
        ]
    if region == "head":
        from exercise_motion_pkg.source_observability import HEAD_REGION_JOINTS
        return [HEAD_REGION_JOINTS]
    if region == "shoulders":
        return [("left_shoulder", "right_shoulder")]
    if region == "upper_limb":
        return [
            ("left_hand", "left_wrist", "left_elbow"),
            ("right_hand", "right_wrist", "right_elbow"),
        ]
    if region == "elbows":
        return [("left_elbow",), ("right_elbow",)]
    if region == "hands":
        return [("left_hand", "left_wrist"), ("right_hand", "right_wrist")]
    if region == "hips":
        return [("pelvis", "root", "hips", "left_hip", "right_hip")]
    if region == "lower_limb":
        return [
            ("left_foot", "left_ankle", "left_knee"),
            ("right_foot", "right_ankle", "right_knee"),
        ]
    if region == "knees":
        return [("left_knee",), ("right_knee",)]
    if region == "feet":
        return [("left_foot", "left_ankle"), ("right_foot", "right_ankle")]
    return []


def representative_joint_axis_motion_ratio(
    frames: list[dict[str, Any]],
    names: tuple[str, ...],
    *,
    body_span: float,
    axis: str,
) -> float:
    if axis == "vertical":
        return representative_joint_y_motion_ratio(frames, names, body_span=body_span) or 0.0
    points = representative_joint_points(frames, names)
    if len(points) < DETERMINISTIC_SUPPORT_MIN_SAMPLE_COUNT or body_span <= 1e-6:
        return 0.0
    if axis == "horizontal":
        return (max(point[0] for point in points) - min(point[0] for point in points)) / body_span
    if axis == "depth":
        horizontal_range = max(point[0] for point in points) - min(point[0] for point in points)
        depth_range = max(point[2] for point in points) - min(point[2] for point in points)
        return max(horizontal_range, depth_range) / body_span
    return representative_joint_motion_ratio(frames, names, body_span=body_span) or 0.0


def representative_joint_relative_axis_motion_ratio(
    frames: list[dict[str, Any]],
    names: tuple[str, ...],
    anchor_names: tuple[str, ...],
    *,
    body_span: float,
    axis: str,
) -> float:
    if body_span <= 1e-6:
        return 0.0
    values: list[float] = []
    for frame in frames:
        joints = frame.get("joints")
        if not isinstance(joints, dict):
            continue
        point = representative_joint_center(joints, names)
        anchor = representative_joint_center(joints, anchor_names)
        if point is None or anchor is None:
            continue
        delta = [point[index] - anchor[index] for index in range(3)]
        if axis == "vertical":
            values.append(delta[1])
        elif axis == "horizontal":
            values.append(delta[0])
        elif axis == "depth":
            values.append((delta[0], delta[2]))
        else:
            values.append(vector3_length(delta))
    if len(values) < DETERMINISTIC_SUPPORT_MIN_SAMPLE_COUNT:
        return 0.0
    if axis == "depth":
        horizontal_values = [value[0] for value in values]
        depth_values = [value[1] for value in values]
        return max(
            max(horizontal_values) - min(horizontal_values),
            max(depth_values) - min(depth_values),
        ) / body_span
    return (max(values) - min(values)) / body_span


def observable_motion_flexion_range(frames: list[dict[str, Any]], regions: list[str]) -> float:
    ranges: list[float] = []
    if any(region in {"upper_limb", "elbows", "hands"} for region in regions):
        ranges.extend(elbow_flexion_range_ratio(frames, side=side) for side in ("left", "right"))
    if any(region in {"lower_limb", "knees", "feet"} for region in regions):
        ranges.extend(knee_flexion_range_ratio(frames, side=side) for side in ("left", "right"))
    return max(ranges, default=0.0)


def elbow_flexion_range_ratio(frames: list[dict[str, Any]], *, side: str) -> float:
    angles: list[float] = []
    for frame in frames:
        joints = frame.get("joints")
        if not isinstance(joints, dict):
            continue
        angle = joint_angle_from_payload(
            joints,
            f"{side}_shoulder",
            f"{side}_elbow",
            f"{side}_wrist",
        )
        if angle is not None:
            angles.append(angle)
    if len(angles) < DETERMINISTIC_SUPPORT_MIN_SAMPLE_COUNT:
        return 0.0
    return (max(angles) - min(angles)) / 180.0


def knee_flexion_range_ratio(frames: list[dict[str, Any]], *, side: str) -> float:
    angles: list[float] = []
    for frame in frames:
        joints = frame.get("joints")
        if not isinstance(joints, dict):
            continue
        angle = joint_angle_from_payload(
            joints,
            f"{side}_hip",
            f"{side}_knee",
            f"{side}_ankle",
        )
        if angle is not None:
            angles.append(angle)
    if len(angles) < DETERMINISTIC_SUPPORT_MIN_SAMPLE_COUNT:
        return 0.0
    return (max(angles) - min(angles)) / 180.0


def target_motion_contract_from_ranking_payload(ranking_payload: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(ranking_payload, dict):
        return None
    value = ranking_payload.get("exerciseMotionContract")
    if isinstance(value, dict):
        return value
    return None


def _shared_hold_evidence(frames, requirement, *, rig_pose=False):
    """Veto incompatible wrist motion; proximity alone never proves a shared grip."""
    import numpy as np

    offsets, spans, scales = [], [], []
    names = [side + "_" + joint for joint in ("wrist", "shoulder", "hip")
             for side in ("left", "right")]
    for frame in frames:
        points = frame.get("joints") or {}
        confidence = frame.get("jointConfidence") or {}
        if any(not is_point3(points.get(key)) or (not rig_pose and not (
                (parse_optional_float(confidence.get(key)) or 0.) >= .5)) for key in names):
            continue
        coords = np.array([points[key][:(3 if rig_pose else 2)] for key in names], dtype=float)
        if not np.isfinite(coords).all():
            continue
        wrists, shoulders, hips = coords.reshape(3, 2, -1)
        scales.append(np.linalg.norm(shoulders.mean(0) - hips.mean(0)))
        spans.append(np.linalg.norm(wrists[0] - wrists[1]))
        offsets.append(wrists.mean(0) - shoulders.mean(0))
    scale = float(np.median(scales)) if scales else 0.
    evidence = {"required": True, "passed": False, "observedSamples": len(spans),
                "reason": "shared_hold_visibility_unresolved"}
    if len(spans) < max(3, len(frames) // 3) or scale <= 1e-6:
        return evidence
    # Use robust image-plane excursions relative to the body, not absolute
    # camera coordinates. Do not equate an isolated bad wrist with separation.
    spread = np.sort(spans)[-max(2, math.ceil(.1 * len(spans)))] / scale
    deviations = np.linalg.norm(np.asarray(offsets) - np.median(offsets, axis=0), axis=1)
    travel = np.sort(deviations)[-max(2, math.ceil(.1 * len(spans)))] / scale
    reason = ("shared_hold_wrists_separated" if spread > 1.0 else
              "shared_hold_moves_relative_to_chest" if requirement["fixedAboveChest"] and travel > .5
              else None)
    return {**evidence, "passed": reason is None, "reason": reason,
            "wristSpanTorsoRatio": float(spread), "midpointTravelTorsoRatio": float(travel)}


def complete_source_pair_phase_metrics(
    pose: dict[str, Any], *, exercise_name: str, contract: dict[str, Any],
    member_intervals: list[dict[str, Any]], semantic_answer: Any = None,
    materialized_pose: bool = False,
) -> dict[str, Any]:
    """Validate observed members with the ordinary single-cycle owner before admitting a pair."""
    from exercise_motion_pkg.kinematic_cut import (
        MAX_POSE_OBSERVATION_GAP_SECONDS, _supported_observation_gap_seconds,
    )
    from exercise_motion_pkg.source_evidence import paired_cycle_requirements, resolve_paired_cycle_semantics
    failed = {'required': True, 'passed': False, 'executionUnitComplete': False,
              'reason': 'source_pair_member_intervals_invalid'}
    if not isinstance(member_intervals, list) or len(member_intervals) != 2:
        return failed
    try:
        triples = [tuple(float(member[key]) for key in ('startSeconds', 'peakSeconds', 'endSeconds'))
                   for member in member_intervals]
    except (KeyError, TypeError, ValueError):
        return failed
    open_sequence = contract.get("playbackMode") == "once"
    if (not all(math.isfinite(value) for triple in triples for value in triple)
            or not all(start < peak < end for start, peak, end in triples)
            or (triples[0][2] > triples[1][0] if open_sequence
                else triples[0][2] != triples[1][0])):
        return failed
    frames = pose.get('frames') or []
    source_times = [float(frame.get('sourceTimeSec', frame.get('timeSec', -1))) for frame in frames]
    source_steps = [right - left for left, right in zip(source_times, source_times[1:]) if right > left]
    # Match the existing source_pose_skeleton_payload_for_window half-sample
    # boundary convention. A trim's exclusive end is not an emitted exposure.
    boundary_tolerance = min(0.50, 0.5 * statistics.median(source_steps)) if source_steps else 0.0
    # A pair is a compound execution unit, not a single repetition. Its
    # top-level completion flag cannot disable return checks on its members.
    member_contract = {**contract, "completionMode": "return_to_start", "playbackMode": "loop",
                       "requiresReturnToStart": True}
    if isinstance(contract.get("observableMotionSpec"), dict):
        member_contract["observableMotionSpec"] = {
            **contract["observableMotionSpec"], "requiresReturnToStart": True,
            "mustShowFullCycle": True, "oneWayPartialIsInvalid": True}
    members = []
    for start, peak, end in triples:
        observed_times = [min(source_times, key=lambda time: abs(time - requested))
                          for requested in (start, peak, end)] if source_times else []
        matched = bool(observed_times and all(abs(actual - requested) <= boundary_tolerance
                       for actual, requested in zip(observed_times, (start, peak, end))))
        observed_start, observed_peak, observed_end = observed_times if matched else (start, peak, end)
        scoped = [frame for frame in frames
                  if observed_start <= float(frame.get('sourceTimeSec', frame.get('timeSec', -1))) <= observed_end]
        times = [float(frame.get('sourceTimeSec', frame.get('timeSec', -1))) for frame in scoped]
        gaps = [right - left for left, right in zip(times, times[1:])]
        # Dense native boundary observations must not change the required
        # cadence of the coarser measured interior. Never bridge missing footage.
        gap_limit = _supported_observation_gap_seconds(times)
        if len(gaps) >= 3:
            gap_limit = min(gap_limit, 2.5 * sorted(gaps)[-3])
        observed = bool(matched and len(times) >= 8 and times[0] == observed_start and times[-1] == observed_end
                        and observed_start < observed_peak < observed_end
                        and observed_peak in times and all(0 < gap <= gap_limit for gap in gaps))
        scoped_pose = {**pose, 'frames': scoped}
        phase_validator = (
            full_repetition_phase_completeness_metrics_from_payload
            if materialized_pose
            else full_repetition_phase_completeness_metrics_from_source_pose_payload
        )
        metrics = phase_validator(
            scoped_pose, exercise_name=exercise_name,
            ranking_payload={'exerciseMotionContract': member_contract})
        endpoint = validate_source_pose_endpoints_against_contract(
            source_pose_endpoint_feature_summary(scoped_pose), member_contract, phase_metrics=metrics)
        members.append({'interval': dict(zip(('startSeconds', 'peakSeconds', 'endSeconds'),
                                             (start, peak, end))),
                        'observationsContinuous': observed, 'phase': metrics, 'endpoint': endpoint,
                        'observedRoleTimes': observed_times, 'boundarySamplingToleranceSeconds': boundary_tolerance,
                        'passed': bool(observed and metrics.get('passed') is True
                                       and metrics.get('hasSingleMajorCycle') is True
                                       and endpoint.get('passed') is True)})
    outer_frames = [frame for frame in frames
                    if (members[0]['observedRoleTimes'] or triples[0])[0]
                    <= float(frame.get('sourceTimeSec', frame.get('timeSec', -1)))
                    <= (members[-1]['observedRoleTimes'] or triples[-1])[-1]]
    outer_pose = {**pose, 'frames': outer_frames}
    if open_sequence:
        outer = {"required": False, "passed": True, "reason": "open_sequence_has_no_outer_return"}
        outer_endpoint = {"required": False, "passed": True}
    else:
        outer = full_repetition_phase_completeness_metrics_from_payload(
            outer_pose, exercise_name=exercise_name, ranking_payload={'exerciseMotionContract': member_contract})
        outer_endpoint = validate_source_pose_endpoints_against_contract(
            source_pose_endpoint_feature_summary(outer_pose), contract, phase_metrics=outer)
    requirements = paired_cycle_requirements(contract)
    semantics = resolve_paired_cycle_semantics(semantic_answer, requirements)
    hold = next((row for row in requirements if row["id"] == "shared_hold"), None)
    if hold:
        evidence = _shared_hold_evidence(outer_pose.get("frames") or [], hold,
                                         rig_pose=bool(pose.get("fixedRig")))
        outer = {**outer, "sharedHoldEvidence": evidence}
        if not evidence["passed"]:
            return {**outer, **failed,
                    "memberPhaseChecksPassed": bool(members) and all(
                        bool(member.get("passed")) for member in members
                    ),
                    "members": members, "reason": evidence["reason"]}
    if open_sequence:
        # Retain the nearest real pose sample on either side of each requested
        # exposure. Filtering to the requested interval first loses the
        # brackets and incorrectly requires samples to land on exact times.
        timed_frames = sorted(
            ((float(frame.get('sourceTimeSec', frame.get('timeSec', -1))), frame)
             for frame in frames
             if isinstance(frame, dict)
             and (parsed_time := parse_optional_float(
                 frame.get('sourceTimeSec', frame.get('timeSec', -1)))) is not None
             and math.isfinite(parsed_time)),
            key=lambda row: row[0],
        )
        before = [(time, frame) for time, frame in timed_frames if time <= triples[0][2]]
        after = [(time, frame) for time, frame in timed_frames if time >= triples[1][0]]
        bridge_start = before[-1][0] if before else triples[0][2]
        bridge_end = after[0][0] if after else triples[1][0]
        transition_observations = [
            (time, frame) for time, frame in timed_frames
            if bridge_start <= time <= bridge_end
        ]
        transition_gaps = [
            right_time - left_time
            for (left_time, _), (right_time, _) in zip(
                transition_observations, transition_observations[1:])
        ]
        def transition_pose_is_observed(frame):
            def finite_point(point):
                return (is_point3(point)
                        and all(math.isfinite(float(value)) for value in point[:3]))

            joints = frame.get("joints")
            confidence = frame.get("jointConfidence")
            if materialized_pose:
                return (isinstance(joints, dict) and len(joints) >= 6
                        and all(finite_point(point) for point in joints.values()))
            if isinstance(joints, dict) and isinstance(confidence, dict):
                return len(joints) >= 6 and all(
                    finite_point(point)
                    and (score := parse_optional_float(confidence.get(name))) is not None
                    and math.isfinite(score) and MIN_KEYPOINT_CONFIDENCE <= score <= 1
                    for name, point in joints.items()
                )
            # Legacy keypoints encode detector confidence in the third value.
            keypoints = frame.get("keypoints")
            return (isinstance(keypoints, dict) and len(keypoints) >= 6
                    and all(finite_point(point) and MIN_KEYPOINT_CONFIDENCE <= point[2] <= 1
                            for point in keypoints.values()))

        transition_poses_visible = all(
            transition_pose_is_observed(frame) for _, frame in transition_observations
        )
        transition_continuous = (
            len(transition_observations) >= 2
            and transition_observations[0][0] <= triples[0][2]
            and transition_observations[-1][0] >= triples[1][0]
            and transition_poses_visible
            and all(0 < gap <= MAX_POSE_OBSERVATION_GAP_SECONDS for gap in transition_gaps)
        )
        geometric = bool(all(member['passed'] for member in members) and transition_continuous)
    else:
        geometric = bool(all(member['passed'] for member in members)
                         and outer.get('hasReturnPhase') is True and outer_endpoint.get('passed') is True)
    passed = bool(geometric and semantics['passed'])
    return {**outer, 'required': True, 'passed': passed, 'executionUnitComplete': passed,
            'reason': ('complete_observed_open_pair' if open_sequence else 'complete_observed_paired_return_unit') if passed
                      else 'source_pair_semantic_coverage_unresolved' if geometric
                      else 'source_pair_transition_or_member_validation_failed' if open_sequence
                      else 'source_pair_member_or_outer_return_failed',
            'memberPhaseChecksPassed': geometric, 'members': members,
            'outerEndpoint': outer_endpoint, 'pairedActionSemantics': semantics,
            **({'observedTransition': {
                'required': True, 'passed': transition_continuous,
                'observedFrameCount': len(transition_observations),
                'maxGapSeconds': max(transition_gaps, default=None),
                'sourceBound': bool(transition_observations
                    and transition_observations[0][0] <= triples[0][2]
                    and transition_observations[-1][0] >= triples[1][0]),
            }} if open_sequence else {})}


def full_repetition_phase_completeness_metrics_from_payload(
    payload: dict[str, Any],
    *,
    exercise_name: str,
    ranking_payload: dict[str, Any] | None = None,
    chunk_estimate: Any | None = None,
    foot_orientation_tracks: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    authority = payload.get('preReconstructionSourceIntervalAuthority') or (ranking_payload or {}).get(
        'preReconstructionSourceIntervalAuthority') or {}
    if authority.get('sourcePairExecutionUnit'):
        from exercise_motion_pkg.source_evidence import verified_source_pair_execution_unit
        context = {**payload, 'preReconstructionSourceIntervalAuthority': authority,
                   'sourcePoseCameraReference': payload.get('sourcePoseCameraReference')
                        or (ranking_payload or {}).get('sourcePoseCameraReference') or {}}
        unit = verified_source_pair_execution_unit(context)
        if unit is None:
            return {'required': True, 'passed': False, 'reason': 'selected_source_execution_unit_unbound'}
        unscoped = dict(payload)
        unscoped.pop('preReconstructionSourceIntervalAuthority', None)
        metrics = complete_source_pair_phase_metrics(unscoped, exercise_name=exercise_name,
            contract=target_motion_contract_from_ranking_payload(ranking_payload) or {},
            member_intervals=unit['memberIntervals'], semantic_answer=unit['semanticAnswer'])
        metrics['preservedSourceExecutionUnit'] = True
        return metrics
    complexity = movement_complexity_for_validation(
        exercise_name,
        ranking_payload=ranking_payload,
        chunk_estimate=chunk_estimate,
    ).strip().lower()
    motion_contract = target_motion_contract_from_ranking_payload(ranking_payload)
    target_motion_profile = target_motion_profile_for_exercise(
        exercise_name,
        contract=motion_contract,
    )
    observable_spec = observable_motion_spec_for_contract(motion_contract)
    requires_return = observable_motion_spec_requires_return(motion_contract)
    if motion_contract is not None and not requires_return:
        return empty_full_repetition_phase_completeness_metrics(
            required=False,
            reason="completion_mode_does_not_require_repetition_phase_return",
            movement_complexity=complexity,
        )
    required = (
        complexity in {"simple", "compound"}
        or target_motion_profile is not None
        or requires_return
    )
    if not required:
        return empty_full_repetition_phase_completeness_metrics(
            required=False,
            reason="movement_complexity_does_not_require_repetition_phase_return",
            movement_complexity=complexity,
        )
    frames_value = payload.get("frames")
    joint_names_value = payload.get("jointNames")
    if not isinstance(frames_value, list) or not isinstance(joint_names_value, list):
        return empty_full_repetition_phase_completeness_metrics(
            required=True,
            reason="missing_frames_or_joint_names",
            movement_complexity=complexity,
        )
    frames = [
        frame
        for frame in frames_value
        if isinstance(frame, dict) and not bool(frame.get("syntheticLoopBridge"))
    ]
    if not frames:
        frames = [frame for frame in frames_value if isinstance(frame, dict)]
    if len(frames) < FULL_REPETITION_PHASE_COMPLETENESS_MIN_FRAMES:
        return empty_full_repetition_phase_completeness_metrics(
            required=True,
            reason="insufficient_frames",
            frame_count=len(frames),
            movement_complexity=complexity,
        )
    joint_names = [str(name) for name in joint_names_value]
    root_joint = str(payload.get("rootJoint") or "")
    if root_joint not in joint_names:
        root_joint = next((name for name in ("pelvis", "hips", "root") if name in joint_names), "")
    if not root_joint:
        return empty_full_repetition_phase_completeness_metrics(
            required=True,
            reason="missing_root_joint",
            frame_count=len(frames),
            movement_complexity=complexity,
        )

    body_height = body_height_from_payload_frames(frames)
    if body_height <= 1e-6:
        return empty_full_repetition_phase_completeness_metrics(
            required=True,
            reason="invalid_body_height",
            frame_count=len(frames),
            movement_complexity=complexity,
        )
    lower_body_target = exercise_requires_lower_body_motion(exercise_name, contract=motion_contract)
    distal_lower_body_target = (
        isinstance(target_motion_profile, dict)
        and target_motion_profile.get("profile") == DISTAL_LEG_VERTICAL_RAISE_PROFILE_KEY
    )
    primary_regions = {
        str(region).strip().lower()
        for region in (observable_spec or {}).get("primaryMovingRegions", [])
        if str(region).strip()
    }
    preferred_joint_region, preferred_joint_predicate, upper_body_target = phase_joint_preference(
        primary_regions=primary_regions,
        lower_body_target=lower_body_target,
        distal_lower_body_target=distal_lower_body_target,
        movement_complexity=complexity,
    )
    dominant = dominant_root_relative_axis_track(
        frames,
        joint_names=joint_names,
        root_joint=root_joint,
        preferred_joint_predicate=preferred_joint_predicate,
    )
    angle_dominant = dominant_joint_angle_phase_track(
        frames,
        upper_body=upper_body_target,
        lower_body=lower_body_target,
    )
    if foot_orientation_tracks is None:
        # Output phase must measure the clip's own foot geometry. Callers that
        # already hold qualified tracks keep ownership of them.
        foot_orientation_tracks = output_foot_orientation_phase_tracks(payload, frames)
    observable_dominant = (
        dominant_observable_motion_phase_track(
            frames,
            spec=observable_spec,
            body_span=body_height,
            foot_orientation_tracks=foot_orientation_tracks,
        )
        if observable_spec is not None
        else None
    )
    dominant = preferred_repetition_phase_track(
        dominant, angle_dominant, observable_dominant, observable_spec)
    if dominant is None:
        return empty_full_repetition_phase_completeness_metrics(
            required=True,
            reason="missing_dominant_motion_track",
            frame_count=len(frames),
            movement_complexity=complexity,
        )
    values = dominant["values"]
    if not isinstance(values, list) or len(values) < FULL_REPETITION_PHASE_COMPLETENESS_MIN_FRAMES:
        return empty_full_repetition_phase_completeness_metrics(
            required=True,
            reason="insufficient_dominant_motion_samples",
            frame_count=len(frames),
            movement_complexity=complexity,
        )
    raw_motion_range = float(dominant["range"])
    signal_evidence = phase_track_signal_evidence(values)
    values = signal_evidence["smoothedValues"]
    motion_range = raw_motion_range
    phase_motion_range = max(values) - min(values)
    range_normalization = parse_optional_float(dominant.get("rangeNormalization")) or body_height
    motion_range_ratio = motion_range / range_normalization
    observable_motion_metrics = (
        materialized_observable_motion_spec_metrics(
            frames,
            spec=observable_spec,
            body_span=body_height,
            foot_orientation_tracks=foot_orientation_tracks,
        )
        if observable_spec is not None
        else None
    )
    motion_is_observable_by_contract = bool(
        isinstance(observable_motion_metrics, dict)
        and observable_motion_metrics.get("passed")
    )
    if (
        motion_range_ratio < FULL_REPETITION_PHASE_COMPLETENESS_MIN_RANGE_RATIO
        and not motion_is_observable_by_contract
        and not (
            observable_spec is not None
            and bool(signal_evidence.get("resolved"))
        )
    ):
        return {
            "required": True,
            "passed": False,
            "reason": "dominant_motion_too_small_for_phase_gate",
            "movementComplexity": complexity,
            "targetMotionProfile": target_motion_profile.get("profile") if target_motion_profile is not None else None,
            "observableMotionSpec": observable_spec,
            "frameCount": len(frames),
            "sampleCount": len(values),
            "bodyHeight": body_height,
            "dominantJoint": dominant["joint"],
            "dominantJointSelection": dominant.get("selection"),
            "preferredJointRegion": preferred_joint_region,
            "dominantAxis": dominant["axis"],
            "dominantAxisFallback": dominant.get("axisFallback"),
            "dominantMotionRange": motion_range,
            "dominantMotionRawRange": raw_motion_range,
            "dominantMotionRangeRatio": motion_range_ratio,
            "minDominantMotionRangeRatio": FULL_REPETITION_PHASE_COMPLETENESS_MIN_RANGE_RATIO,
            "observableMotionMetrics": observable_motion_metrics,
            "phaseSignalEvidence": {
                key: value
                for key, value in signal_evidence.items()
                if key != "smoothedValues"
            },
        }

    min_value = min(values)
    max_value = max(values)
    min_index = values.index(min_value)
    max_index = values.index(max_value)
    sample_count = len(values)
    edge_margin = max(1, int(round((sample_count - 1) * FULL_REPETITION_PHASE_COMPLETENESS_EDGE_MARGIN_RATIO)))
    interior_min = edge_margin <= min_index <= (sample_count - 1 - edge_margin)
    interior_max = edge_margin <= max_index <= (sample_count - 1 - edge_margin)
    endpoint_delta_ratio = abs(float(values[-1]) - float(values[0])) / max(phase_motion_range, 1e-8)
    has_interior_extreme = interior_min or interior_max
    finish_at_extreme = min_index >= sample_count - 1 - edge_margin or max_index >= sample_count - 1 - edge_margin
    requires_return = observable_motion_spec_requires_return(motion_contract)
    has_single_cycle, major_phase_sequence = has_exactly_one_major_repetition_cycle(values)
    has_topological_return = bool(has_single_cycle and has_interior_extreme)
    has_return_phase = bool(
        endpoint_delta_ratio <= FULL_REPETITION_PHASE_COMPLETENESS_MAX_ENDPOINT_DELTA_RATIO
        or has_topological_return
    )
    # Endpoint agreement already proves that a return-to-start motion came back
    # near its initial phase. A coordinate can legitimately set a new minimum
    # on the final sampled frame because of tracking drift or axis projection;
    # treating that alone as a one-way partial rejects complete repetitions.
    passed = has_return_phase and has_interior_extreme and has_single_cycle
    reason = (
        "full_repetition_phase_return_detected"
        if passed
        else "multiple_or_unclean_repetition_cycles"
        if has_return_phase and has_interior_extreme and not has_single_cycle
        else "one_way_partial_repetition_phase"
    )
    foot_orientation_selected = (
        isinstance(dominant, dict)
        and dominant.get("selection") == "observable_output_foot_orientation"
    )
    foot_orientation_contract = (
        isinstance(observable_spec, dict)
        and str(observable_spec.get("motionPattern") or "") == "distal_limb_vertical"
        and bool(foot_orientation_tracks)
    )
    if passed and foot_orientation_contract:
        measured_foot_range = (
            parse_optional_float(
                (observable_motion_metrics or {}).get("footOrientationRangeRatio"))
            if isinstance(observable_motion_metrics, dict) else None
        )
        if not foot_orientation_selected:
            # When the output carries foot geometry, the contract's distal
            # relationship owns phase selection. Falling back to a
            # root-relative or body-translation track cannot certify it.
            passed = False
            reason = "output_foot_orientation_phase_unavailable"
        elif (measured_foot_range is None
              or measured_foot_range < GENERIC_OBSERVABLE_MOTION_MIN_RANGE_RATIO):
            passed = False
            reason = "output_foot_orientation_motion_below_observable_minimum"
    return {
        "required": True,
        "passed": passed,
        "reason": reason,
        "movementComplexity": complexity,
        "targetMotionProfile": target_motion_profile.get("profile") if target_motion_profile is not None else None,
        "observableMotionSpec": observable_spec,
        "frameCount": len(frames),
        "sampleCount": sample_count,
        "bodyHeight": body_height,
        "dominantJoint": dominant["joint"],
        "dominantJointSelection": dominant.get("selection"),
        "dominantMotionUnit": dominant.get("motionUnit") or "body_height_ratio",
        **({"dominantSourceSampleTimesSec": dominant["sourceSampleTimesSec"],
            "dominantSourceObservationFrameIndices": dominant["sourceObservationFrameIndices"]}
           if dominant.get("motionUnit") == "aspect_corrected_image_plane_radian" else {}),
        "preferredJointRegion": preferred_joint_region,
        "dominantAxis": dominant["axis"],
        "dominantAxisFallback": dominant.get("axisFallback"),
        "dominantMotionRange": motion_range,
        "dominantMotionRawRange": raw_motion_range,
        "phaseMotionRange": phase_motion_range,
        "dominantMotionRangeRatio": motion_range_ratio,
        "minDominantMotionRangeRatio": FULL_REPETITION_PHASE_COMPLETENESS_MIN_RANGE_RATIO,
        "observableMotionMetrics": observable_motion_metrics,
        "phaseSignalEvidence": {
            key: value
            for key, value in signal_evidence.items()
            if key != "smoothedValues"
        },
        "startValue": float(values[0]),
        "endValue": float(values[-1]),
        "minValue": float(min_value),
        "maxValue": float(max_value),
        "minFrameIndex": min_index,
        "maxFrameIndex": max_index,
        "edgeMarginFrameCount": edge_margin,
        "endpointPhaseDeltaRatio": endpoint_delta_ratio,
        "maxEndpointPhaseDeltaRatio": FULL_REPETITION_PHASE_COMPLETENESS_MAX_ENDPOINT_DELTA_RATIO,
        "hasReturnPhase": has_return_phase,
        "hasTopologicalReturn": has_topological_return,
        "hasInteriorExtreme": has_interior_extreme,
        "hasSingleMajorCycle": has_single_cycle,
        "majorPhaseSequence": major_phase_sequence,
        "majorPhaseRuns": [
            {"phase": phase, "startFrameIndex": start, "endFrameIndex": end,
             "extremumFrameIndex": (max if phase == "high" else min)(
                 range(start, end + 1), key=values.__getitem__)}
            for phase, start, end in major_phase_runs(values)
        ],
        "finishAtExtreme": finish_at_extreme,
        "requiresReturn": requires_return,
        "interiorMin": interior_min,
        "interiorMax": interior_max,
    }


def empty_full_repetition_phase_completeness_metrics(
    *,
    required: bool,
    reason: str,
    frame_count: int = 0,
    movement_complexity: str | None = None,
) -> dict[str, Any]:
    return {
        "required": required,
        "passed": not required,
        "reason": reason,
        "movementComplexity": movement_complexity,
        "frameCount": frame_count,
        "maxEndpointPhaseDeltaRatio": FULL_REPETITION_PHASE_COMPLETENESS_MAX_ENDPOINT_DELTA_RATIO,
    }


def body_height_from_payload_frames(frames: list[dict[str, Any]]) -> float:
    heights: list[float] = []
    for frame in frames:
        joints = frame.get("joints")
        if not isinstance(joints, dict):
            continue
        points = [point3_to_float_list(point) for point in joints.values() if is_point3(point)]
        if not points:
            continue
        y_values = [point[1] for point in points]
        heights.append(max(y_values) - min(y_values))
    return statistics.median(heights) if heights else 0.0


def dominant_root_relative_axis_track(
    frames: list[dict[str, Any]],
    *,
    joint_names: list[str],
    root_joint: str,
    preferred_joint_predicate: Callable[[str], bool] | None = None,
) -> dict[str, Any] | None:
    excluded = {root_joint, "pelvis", "hips", "root"}
    candidate_joints = [name for name in joint_names if name not in excluded]

    def best_for(joints_to_consider: list[str], *, selection: str) -> dict[str, Any] | None:
        best: dict[str, Any] | None = None
        for joint_name in joints_to_consider:
            points: list[list[float]] = []
            for frame in frames:
                joints = frame.get("joints")
                if not isinstance(joints, dict):
                    continue
                point = joints.get(joint_name)
                root = joints.get(root_joint)
                if is_point3(point) and is_point3(root):
                    point3 = point3_to_float_list(point)
                    root3 = point3_to_float_list(root)
                    points.append([point3[axis] - root3[axis] for axis in range(3)])
            if len(points) < max(FULL_REPETITION_PHASE_COMPLETENESS_MIN_FRAMES, int(len(frames) * 0.75)):
                continue
            for axis in range(3):
                values = [point[axis] for point in points]
                value_range = max(values) - min(values)
                if best is None or value_range > float(best["range"]):
                    best = {
                        "joint": joint_name,
                        "axis": axis,
                        "range": value_range,
                        "values": values,
                        "selection": selection,
                    }
        return best

    if preferred_joint_predicate is not None:
        preferred_joints = [name for name in candidate_joints if preferred_joint_predicate(name)]
        preferred_best = best_for(preferred_joints, selection="preferred")
        if preferred_best is not None:
            return preferred_best
    return best_for(candidate_joints, selection="fallback_all_joints")


def phase_track_has_return(values: list[float]) -> bool:
    if len(values) < FULL_REPETITION_PHASE_COMPLETENESS_MIN_FRAMES:
        return False
    values = robust_phase_track_values(values)
    value_range = max(values) - min(values)
    if value_range <= 1e-8:
        return False
    edge_margin = max(1, int(round((len(values) - 1) * FULL_REPETITION_PHASE_COMPLETENESS_EDGE_MARGIN_RATIO)))
    min_index = values.index(min(values))
    max_index = values.index(max(values))
    has_interior_extreme = (
        edge_margin <= min_index <= len(values) - 1 - edge_margin
        or edge_margin <= max_index <= len(values) - 1 - edge_margin
    )
    endpoint_delta_ratio = abs(values[-1] - values[0]) / value_range
    return endpoint_delta_ratio <= FULL_REPETITION_PHASE_COMPLETENESS_MAX_ENDPOINT_DELTA_RATIO and has_interior_extreme


def preferred_repetition_phase_track(dominant, angle, observable, spec):
    if observable is not None:
        spec = spec or {}
        # A moving reference can dominate translation during a stance change;
        # resolved joint flexion still owns the explicitly requested articulation.
        articulation_return = (
            spec.get('motionPattern') == 'joint_flex_extend'
            and any(spec.get(key) is True for key in (
                'requiresReturnToStart', 'oneWayPartialIsInvalid', 'mustShowFullCycle'))
            and angle is not None
            and phase_track_has_return(angle['values'])
            and phase_track_signal_evidence(angle['values'])['resolved']
            and not phase_track_has_return(observable['values']))
        return angle if articulation_return else observable
    if angle is not None and (
            dominant is None or (phase_track_has_return(angle['values'])
                                 and not phase_track_has_return(dominant['values']))):
        return angle
    return dominant


def dominant_joint_angle_phase_track(
    frames: list[dict[str, Any]],
    *,
    upper_body: bool,
    lower_body: bool,
) -> dict[str, Any] | None:
    specs: list[tuple[str, str, str, str]] = []
    if upper_body:
        specs.extend(
            [
                ("left_elbow_flexion", "left_shoulder", "left_elbow", "left_wrist"),
                ("right_elbow_flexion", "right_shoulder", "right_elbow", "right_wrist"),
            ]
        )
    if lower_body:
        specs.extend(
            [
                ("left_knee_flexion", "left_hip", "left_knee", "left_ankle"),
                ("right_knee_flexion", "right_hip", "right_knee", "right_ankle"),
            ]
        )
    candidates: list[dict[str, Any]] = []
    for name, start_joint, mid_joint, end_joint in specs:
        values: list[float] = []
        sample_indices: list[int] = []
        for frame_index, frame in enumerate(frames):
            joints = frame.get("joints")
            if not isinstance(joints, dict):
                continue
            angle = joint_angle_from_payload(joints, start_joint, mid_joint, end_joint)
            if angle is not None:
                values.append(float(angle))
                sample_indices.append(frame_index)
        if len(values) < max(FULL_REPETITION_PHASE_COMPLETENESS_MIN_FRAMES, int(len(frames) * 0.75)):
            continue
        angle_range = max(values) - min(values)
        if angle_range < 15.0:
            continue
        candidates.append(
            {
                "joint": name,
                "axis": "angle",
                "range": angle_range,
                "rangeNormalization": 180.0,
                "values": values,
                "sampleFrameIndices": sample_indices,
                "selection": "returning_joint_angle",
                "contributingJoints": [start_joint, mid_joint, end_joint],
            }
        )
    returning = [candidate for candidate in candidates if phase_track_has_return(candidate["values"])]
    pool = returning or candidates
    return max(pool, key=lambda candidate: float(candidate["range"]), default=None)


def exercise_requires_loop_continuity(
    exercise_name: str,
    *,
    ranking_payload: dict[str, Any] | None = None,
    chunk_estimate: Any | None = None,
) -> bool:
    payload = ranking_payload if isinstance(ranking_payload, dict) else {}
    contract = payload.get("exerciseMotionContract")
    if not isinstance(contract, dict):
        return False
    playback_mode = str(contract.get("playbackMode") or payload.get("playbackMode") or "").strip().lower()
    if playback_mode == "once":
        return False
    topology = contract.get("movementTopology") or {}
    spec = contract.get("observableMotionSpec") or {}
    return bool(
        contract.get("requiresReturnToStart") is True
        or spec.get("requiresReturnToStart") is True
        or contract.get("completionMode") == "return_to_start"
        or topology.get("completionMode") == "return_to_start"
    )


def movement_complexity_for_validation(
    exercise_name: str,
    *,
    ranking_payload: dict[str, Any] | None = None,
    chunk_estimate: Any | None = None,
) -> str:
    if chunk_estimate is not None:
        complexity = getattr(chunk_estimate, "movement_complexity", None)
        if complexity:
            return str(complexity)
    if isinstance(ranking_payload, dict):
        payload_chunk_estimate = ranking_payload.get("chunkEstimate")
        if isinstance(payload_chunk_estimate, dict):
            complexity = payload_chunk_estimate.get("movementComplexity")
            if complexity:
                return str(complexity)
    contract_complexity = movement_complexity_from_contract(
        target_motion_contract_from_ranking_payload(ranking_payload)
        if isinstance(ranking_payload, dict)
        else None
    )
    if contract_complexity is not None:
        return contract_complexity
    return "unknown"


def exercise_motion_contract_mentions_lower_body(contract: dict[str, Any] | None) -> bool:
    if not isinstance(contract, dict):
        return False
    if observable_motion_spec_mentions_lower_body(contract):
        return True
    target_motion_profile = target_motion_profile_for_exercise(None, contract=contract)
    target_motion_profile_key = (
        str(target_motion_profile.get("profile"))
        if isinstance(target_motion_profile, dict) and target_motion_profile.get("profile")
        else None
    )
    if target_motion_profile_key == DISTAL_LEG_VERTICAL_RAISE_PROFILE_KEY:
        return True

    def contract_text_segments_for_keys(keys: Iterable[str]) -> list[str]:
        segments: list[str] = []
        for key in keys:
            value = contract.get(key)
            if isinstance(value, str):
                segments.append(value.casefold())
            elif isinstance(value, list):
                segments.extend(str(item).casefold() for item in value)
        return segments

    def text_mentions_lower_body(text: str) -> bool:
        tokens = set(re.findall(r"[a-z0-9]+", text))
        token_terms = {term for term in LOWER_BODY_CONTRACT_TERMS if " " not in term}
        return "lower body" in text or bool(tokens.intersection(token_terms))

    def text_mentions_lower_body_motion(text: str) -> bool:
        tokens = re.findall(r"[a-z0-9]+", text)
        token_terms = {term for term in LOWER_BODY_CONTRACT_TERMS if " " not in term}
        lower_body_indices = [
            index
            for index, token in enumerate(tokens)
            if token in token_terms
        ]
        if "lower body" in text:
            lower_body_indices.extend(
                index
                for index, token in enumerate(tokens)
                if token == "lower"
                and index + 1 < len(tokens)
                and tokens[index + 1] == "body"
            )
        action_indices = [
            index
            for index, token in enumerate(tokens)
            if token in LOWER_BODY_MOTION_ACTION_TERMS
        ]
        return any(
            abs(lower_body_index - action_index) <= LOWER_BODY_MOTION_ACTION_MAX_TOKEN_DISTANCE
            for lower_body_index in lower_body_indices
            for action_index in action_indices
        )

    primary_segments = contract_text_segments_for_keys(LOWER_BODY_MOTION_CONTRACT_PRIMARY_KEYS)
    if any(text_mentions_lower_body(segment) for segment in primary_segments):
        return True

    context_segments = contract_text_segments_for_keys(LOWER_BODY_MOTION_CONTRACT_CONTEXT_KEYS)
    return any(text_mentions_lower_body_motion(segment) for segment in context_segments)


def exercise_requires_lower_body_motion(
    exercise_name: str,
    *,
    contract: dict[str, Any] | None = None,
) -> bool:
    del exercise_name
    return exercise_motion_contract_mentions_lower_body(contract)


def is_lower_body_joint(joint_name: str) -> bool:
    return any(
        token in joint_name
        for token in ("hip", "knee", "ankle", "foot")
    )


def is_lower_body_proximal_joint(joint_name: str) -> bool:
    return any(
        token in joint_name
        for token in ("hip", "knee")
    )


def is_upper_body_joint(joint_name: str) -> bool:
    return any(
        token in joint_name
        for token in ("shoulder", "collar", "elbow", "wrist", "hand")
    )


def is_torso_joint(joint_name: str) -> bool:
    return any(
        token in joint_name
        for token in ("pelvis", "root", "spine", "chest", "neck", "collar", "shoulder", "hip")
    )


def phase_joint_preference(
    *,
    primary_regions: set[str],
    lower_body_target: bool,
    distal_lower_body_target: bool,
    movement_complexity: str,
) -> tuple[str | None, Callable[[str], bool] | None, bool]:
    upper_body_target = bool(
        primary_regions.intersection(
            {"upper_body", "upper_limb", "elbows", "wrists", "hands"}
        )
    )
    torso_target = bool(
        primary_regions.intersection({"torso", "trunk", "spine", "chest", "pelvis"})
    )
    load_bearing_chain_explicit = bool(
        primary_regions.intersection({"knees", "lower_limb", "lower_body", "legs"})
    )
    if lower_body_target and not distal_lower_body_target and load_bearing_chain_explicit:
        # Lower-body repetitions must be phased from the load-bearing proximal
        # chain even when the generated contract has unknown complexity or also
        # names the arms holding equipment. Distal foot motion and arm setup can
        # otherwise form a convincing return cycle without the exercise action.
        return "lower_body", is_lower_body_proximal_joint, False
    region_predicates: list[tuple[str, Callable[[str], bool]]] = []
    if lower_body_target:
        lower_predicate = (
            is_lower_body_joint
            if distal_lower_body_target or movement_complexity != "compound"
            else is_lower_body_proximal_joint
        )
        region_predicates.append(("lower_body", lower_predicate))
    if upper_body_target:
        region_predicates.append(("upper_body", is_upper_body_joint))
    if torso_target:
        region_predicates.append(("torso", is_torso_joint))
    if not region_predicates:
        return None, None, upper_body_target
    if len(region_predicates) == 1:
        label, predicate = region_predicates[0]
        return label, predicate, upper_body_target

    def matches_any_primary_region(joint_name: str) -> bool:
        return any(predicate(joint_name) for _, predicate in region_predicates)

    return "mixed", matches_any_primary_region, upper_body_target


def compute_kinematic_plausibility_metrics_from_payload(
    payload: dict[str, Any],
    *,
    frames_override: list[Any] | None = None,
    comparison_body_height: float | None = None,
    exercise_motion_contract: dict[str, Any] | None = None,
) -> dict[str, Any]:
    frames_value = frames_override if frames_override is not None else payload.get("frames")
    joint_names_value = payload.get("jointNames")
    if not isinstance(frames_value, list) or not isinstance(joint_names_value, list):
        return empty_kinematic_plausibility_metrics()
    frames = [frame for frame in frames_value if isinstance(frame, dict) and not bool(frame.get("syntheticLoopBridge"))]
    if not frames:
        frames = [frame for frame in frames_value if isinstance(frame, dict)]
    joint_names = [str(name) for name in joint_names_value]
    if len(frames) < 3 or not joint_names:
        return empty_kinematic_plausibility_metrics(frame_count=len(frames))

    joint_tracks, body_height = skeleton_joint_tracks_and_body_height(frames, joint_names)
    if comparison_body_height is not None and math.isfinite(comparison_body_height) and comparison_body_height > 1e-6:
        body_height = comparison_body_height
    if body_height <= 1e-6:
        return empty_kinematic_plausibility_metrics(frame_count=len(frames))

    root_joint = str(payload.get("rootJoint") or "")
    if root_joint not in joint_tracks:
        root_joint = next((joint for joint in ("pelvis", "hips", "root") if joint in joint_tracks), "")

    distal_step = compute_distal_step_spike_metrics(joint_tracks, root_joint=root_joint, body_height=body_height,
                                                   fps=float(payload.get("fps") or 30.))
    angle_step = compute_joint_angle_step_metrics(joint_tracks)
    output_angle_step = float(angle_step.get("maxAngleStepDegrees") or 0.0)
    # Exported sourceJoints are the processed MotionClip before preview-space
    # transforms, not an independent observation of the source video.  Using
    # them to corroborate a discontinuity is circular: an upstream snap is
    # present in both fields and was consequently waived by final validation.
    angle_step["sourceMaxAngleStepDegrees"] = None
    angle_step["sourceAmplification"] = False
    bone_length = compute_bone_length_instability_metrics(joint_tracks, body_height=body_height)
    from exercise_motion_pkg.temporal_quality import rendered_bone_roll_metrics, introduced_joint_spikes, body_orientation_noise_from_payload
    temporal_payload = {**payload, "frames": frames}
    # An explicit source/review-window override is a different observation
    # clock, not the full published rig. Only final-artifact audits resolve FK.
    bone_roll = rendered_bone_roll_metrics(
        temporal_payload, use_fixed_rig=frames_override is None)
    introduced_spikes = introduced_joint_spikes(temporal_payload)
    body_rotation_noise = body_orientation_noise_from_payload(temporal_payload)
    from exercise_motion_pkg.motion_placement import root_motion_quality_from_payload
    root_motion = root_motion_quality_from_payload(temporal_payload)
    from exercise_motion_pkg.physical_validation import physical_metrics_from_payload
    physical = physical_metrics_from_payload(payload if payload.get("fixedRig") and frames_override is not None else temporal_payload)
    reasons: list[str] = []
    if root_motion['available'] and not root_motion['passed']:
        reasons.append("root_translation_discontinuity")
    controlled_report = payload.get("controlledMotionFit")
    processing_reasons: list[str] = []
    controlled_fit_fallback = None
    reusable = False
    if controlled_report is not None:
        from exercise_motion_pkg.fitting.contacts.controlled_reuse import (
            can_reuse_controlled_motion, controlled_fit_processing_incomplete,
            controlled_motion_fit_raw_fallback,
        )
        if controlled_fit_processing_incomplete(controlled_report):
            processing_reasons.append("controlled_motion_processing_incomplete")
        elif controlled_report.get('reason') == 'source_cycle_preflight_rejected':
            if (controlled_report.get('boundaryMotion') or {}).get('failureOwner') == 'source':
                reasons.append('source_cycle_boundary_incompatible')
            else:
                processing_reasons.append("controlled_motion_cycle_proposal_unavailable")
        elif not (reusable := can_reuse_controlled_motion(payload)):
            controlled_fit_fallback = controlled_motion_fit_raw_fallback(payload)
            if controlled_fit_fallback is None:
                reasons.append("controlled_motion_fit_rejected")
    if frames_override is None:
        reasons.extend(postprocess_geometry_rejections(payload, exercise_motion_contract, reusable=reusable))
    if not physical["passed"]:
        reasons.append("physical_pose_constraint_violation")
    repair_report = payload.get("postBakeForefootContactConstraint") or {}
    # Legacy balance-only rejections are advisory under the current policy.
    legacy_balance_only = (repair_report.get("wholeBodyRepair") or {}).get("reason") == "whole_body_balance_requires_review"
    repair_rejected = repair_report.get("requiresReconstruction") and not legacy_balance_only
    if repair_rejected:
        reasons.append("physical_contact_repair_rejected")
    if bone_roll["severe"]:
        reasons.append("bone_orientation_discontinuity")
    if introduced_spikes["severe"]:
        reasons.append("postprocess_joint_spike")
    if body_rotation_noise["severe"]:
        reasons.append("postprocess_body_rotation_jitter")
    if distal_step["severe"]:
        reasons.append("limb_velocity_spike_penalty")
    if angle_step["severe"]:
        reasons.append("joint_angle_spike_penalty")
    if bone_length["severe"]:
        reasons.append("bone_length_instability_penalty")

    score = min(
        0.0 if bone_roll["severe"] or introduced_spikes["severe"] or body_rotation_noise["severe"] or not physical["passed"] or repair_rejected or (root_motion['available'] and not root_motion['passed']) else 1.0,
        float(distal_step["score"]),
        float(angle_step["score"]),
        float(bone_length["score"]),
    )
    return {
        "kinematicPlausibilityScore": score,
        "required": True,
        "available": True,
        "passed": not reasons and not processing_reasons,
        "temporalSampling": "all_non_bridge_frames_loop_bridge_checked_separately",
        "severeArtifact": bool(reasons),
        "artifactReasons": reasons,
        "processingIncompleteReasons": processing_reasons,
        "controlledMotionFitFallback": controlled_fit_fallback,
        "bodyHeight": body_height,
        "rootJoint": root_joint or None,
        "frameCount": len(frames),
        "distalStep": distal_step,
        "jointAngleStep": angle_step,
        "boneLength": bone_length,
        "boneRoll": bone_roll,
        "introducedJointSpikes": introduced_spikes,
        "bodyOrientationNoise": body_rotation_noise,
        "rootMotion": root_motion,
        "physicalConstraints": physical,
    }


def empty_kinematic_plausibility_metrics(*, frame_count: int = 0) -> dict[str, Any]:
    return {
        "required": True,
        "available": False,
        "passed": None,
        "kinematicPlausibilityScore": 1.0,
        "severeArtifact": False,
        "artifactReasons": [],
        "bodyHeight": 0.0,
        "rootJoint": None,
        "frameCount": frame_count,
        "distalStep": {
            "severe": False,
            "score": 1.0,
            "maxSeverity": 0.0,
            "maxUncoordinatedSeverity": 0.0,
            "maxStepRatio": 0.0,
            "maxStepBodyRatio": 0.0,
            "joint": None,
            "frameIndex": None,
            "coordinatedCounterpartMotion": False,
        },
        "jointAngleStep": {
            "severe": False,
            "score": 1.0,
            "maxAngleStepDegrees": 0.0,
            "angle": None,
            "frameIndex": None,
        },
        "boneLength": {
            "severe": False,
            "score": 1.0,
            "maxSeverity": 0.0,
            "maxLengthVariationRatio": 0.0,
            "maxLengthVariationBodyRatio": 0.0,
            "bone": None,
        },
    }


def compute_loop_bridge_quality_metrics_from_payload(
    payload: dict[str, Any],
    *,
    frames_override: list[Any] | None = None,
) -> dict[str, Any]:
    frames_value = frames_override if frames_override is not None else payload.get("frames")
    joint_names_value = payload.get("jointNames")
    if not isinstance(frames_value, list) or not isinstance(joint_names_value, list):
        return empty_loop_bridge_quality_metrics()
    frames = [frame for frame in frames_value if isinstance(frame, dict)]
    joint_names = [str(name) for name in joint_names_value]
    if len(frames) < 2 or not joint_names:
        return empty_loop_bridge_quality_metrics(frame_count=len(frames))

    real_entries = [
        (index, frame)
        for index, frame in enumerate(frames)
        if not bool(frame.get("syntheticLoopBridge"))
    ]
    if len(real_entries) < 2:
        return empty_loop_bridge_quality_metrics(frame_count=len(frames))

    real_frames = [frame for _index, frame in real_entries]
    _joint_tracks, body_height = skeleton_joint_tracks_and_body_height(real_frames, joint_names)
    if body_height <= 1e-6:
        return empty_loop_bridge_quality_metrics(frame_count=len(frames))

    first_real = real_entries[0][1]
    last_real_index, last_real = real_entries[-1]
    endpoint_pairs = joint_distance_pairs_between_frames(last_real, first_real, joint_names)
    if not endpoint_pairs:
        return empty_loop_bridge_quality_metrics(frame_count=len(frames))

    endpoint_average = sum(distance for _joint, distance in endpoint_pairs) / len(endpoint_pairs)
    endpoint_joint, endpoint_max = max(endpoint_pairs, key=lambda item: item[1])
    endpoint_body_ratio = endpoint_max / body_height

    real_step_max_distances = [
        max(distances) if distances else 0.0
        for distances in (
            joint_distances_between_frames(left, right, joint_names)
            for left, right in zip(real_frames, real_frames[1:])
        )
    ]
    positive_real_step_max_distances = [
        distance for distance in real_step_max_distances if distance > 1e-7
    ]
    median_real_max_step = (
        statistics.median(positive_real_step_max_distances)
        if positive_real_step_max_distances
        else None
    )

    trailing_bridge_frames = [
        frame
        for frame in frames[last_real_index + 1 :]
        if bool(frame.get("syntheticLoopBridge"))
    ]
    bridge_path = [last_real, *trailing_bridge_frames, first_real]
    bridge_max_step = 0.0
    bridge_joint = None
    bridge_step_index = None
    for index, (left, right) in enumerate(zip(bridge_path, bridge_path[1:]), start=1):
        step_pairs = joint_distance_pairs_between_frames(left, right, joint_names)
        if not step_pairs:
            continue
        joint_name, distance = max(step_pairs, key=lambda item: item[1])
        if distance > bridge_max_step:
            bridge_max_step = distance
            bridge_joint = joint_name
            bridge_step_index = index
    bridge_step_body_ratio = bridge_max_step / body_height
    bridge_step_ratio = (
        bridge_max_step / median_real_max_step
        if median_real_max_step is not None and median_real_max_step > 1e-7
        else None
    )

    endpoint_severity = endpoint_body_ratio / LOOP_BRIDGE_ENDPOINT_SEVERE_BODY_RATIO
    bridge_step_ratio_severity = (
        bridge_step_ratio / LOOP_BRIDGE_STEP_RATIO
        if (
            bridge_step_ratio is not None
            and bridge_step_body_ratio >= LOOP_BRIDGE_STEP_BODY_RATIO
        )
        else 0.0
    )
    bridge_step_body_severity = (
        bridge_step_body_ratio / LOOP_BRIDGE_STEP_BODY_RATIO
        if trailing_bridge_frames
        else 0.0
    )
    max_severity = max(endpoint_severity, bridge_step_ratio_severity, bridge_step_body_severity)
    severe = max_severity >= 1.0
    playback_seam = None
    if payload.get('fixedRig'):
        if frames_override is None:
            from exercise_motion_pkg.rig_playback import validate_rig_playback
            playback = validate_rig_playback(payload)
            playback_seam = {
                key: playback[key]
                for key in (
                    'seamContinuous', 'seamRenderedVelocityJumpMetersPerSecond',
                    'seamRenderedVelocityJumpLimitMetersPerSecond',
                    'seamStepExcessMeters', 'seamStepExcessLimitMeters',
                    'seamProxyContinuous',
                    'seamVelocityMismatchMetersPerSecond',
                    'seamVelocityMismatchLimitMetersPerSecond',
                )
                if key in playback
            }
            # The terminal materialized gate follows the same production rig
            # sampler as fitting. Missing playback evidence fails closed.
            severe = playback.get('seamContinuous') is not True
            step_limit = playback.get('seamStepExcessLimitMeters')
            velocity_limit = playback.get('seamRenderedVelocityJumpLimitMetersPerSecond')
            rendered_jump = playback.get('seamRenderedVelocityJumpMetersPerSecond')
            if (step_limit is not None and float(step_limit) > 0
                    and velocity_limit is not None and float(velocity_limit) > 0
                    and rendered_jump is not None):
                max_severity = max(
                    float(playback.get('seamStepExcessMeters') or 0.) / float(step_limit),
                    float(rendered_jump) / float(velocity_limit),
                )
            else:
                severe = True
                max_severity = max(max_severity, 1.)
        else:
            # Review-window ranking has sliced frames but no corresponding
            # fixed-rig track. Keep the stored proxy diagnostic-only here.
            import numpy as np
            from exercise_motion_pkg.loop_seam import seam_quality_metrics
            from exercise_motion_pkg.anatomy_constraints import body_scale
            points = np.asarray([[frame['joints'][name] for name in joint_names] for frame in frames])
            playback_seam = seam_quality_metrics(
                points, fps=float(payload['fps']), scale=body_scale(points, joint_names))
            severe = not playback_seam['seamContinuous']
            max_severity = max(
                playback_seam['seamStepExcessMeters'] / playback_seam['seamStepExcessLimitMeters'],
                playback_seam['seamVelocityMismatchMetersPerSecond']
                / playback_seam['seamVelocityMismatchLimitMetersPerSecond'])
    return {
        "loopBridgeQualityScore": clamp_unit(1.0 / max(max_severity, 1.0)),
        "playbackSeam": playback_seam,
        "severeLoopMismatch": severe,
        "frameCount": len(frames),
        "realFrameCount": len(real_frames),
        "bridgeFrameCount": len(trailing_bridge_frames),
        "bodyHeight": body_height,
        "endpointAverageDistance": endpoint_average,
        "endpointMaxDistance": endpoint_max,
        "endpointMaxDistanceBodyRatio": endpoint_body_ratio,
        "endpointJoint": endpoint_joint,
        "endpointBodyRatioThreshold": LOOP_BRIDGE_ENDPOINT_BODY_RATIO,
        "endpointSevereBodyRatioThreshold": LOOP_BRIDGE_ENDPOINT_SEVERE_BODY_RATIO,
        "medianRealMaxStepDistance": median_real_max_step,
        "bridgeMaxStepDistance": bridge_max_step,
        "bridgeMaxStepBodyRatio": bridge_step_body_ratio,
        "bridgeMaxStepRatio": bridge_step_ratio,
        "bridgeJoint": bridge_joint,
        "bridgeStepIndex": bridge_step_index,
        "bridgeStepRatioThreshold": LOOP_BRIDGE_STEP_RATIO,
        "bridgeStepBodyRatioThreshold": LOOP_BRIDGE_STEP_BODY_RATIO,
        "maxSeverity": max_severity,
    }


def empty_loop_bridge_quality_metrics(*, frame_count: int = 0) -> dict[str, Any]:
    return {
        "loopBridgeQualityScore": 1.0,
        "severeLoopMismatch": False,
        "frameCount": frame_count,
        "realFrameCount": 0,
        "bridgeFrameCount": 0,
        "bodyHeight": 0.0,
        "endpointAverageDistance": None,
        "endpointMaxDistance": None,
        "endpointMaxDistanceBodyRatio": None,
        "endpointJoint": None,
        "endpointBodyRatioThreshold": LOOP_BRIDGE_ENDPOINT_BODY_RATIO,
        "medianRealMaxStepDistance": None,
        "bridgeMaxStepDistance": None,
        "bridgeMaxStepBodyRatio": None,
        "bridgeMaxStepRatio": None,
        "bridgeJoint": None,
        "bridgeStepIndex": None,
        "bridgeStepRatioThreshold": LOOP_BRIDGE_STEP_RATIO,
        "bridgeStepBodyRatioThreshold": LOOP_BRIDGE_STEP_BODY_RATIO,
        "maxSeverity": 0.0,
    }


def joint_distances_between_frames(left: dict[str, Any], right: dict[str, Any], joint_names: list[Any]) -> list[float]:
    return [
        distance
        for _joint_name, distance in joint_distance_pairs_between_frames(left, right, joint_names)
    ]


def joint_distance_pairs_between_frames(left: dict[str, Any], right: dict[str, Any], joint_names: list[Any]) -> list[tuple[str, float]]:
    left_joints = left.get("joints") if isinstance(left, dict) else None
    right_joints = right.get("joints") if isinstance(right, dict) else None
    if not isinstance(left_joints, dict) or not isinstance(right_joints, dict):
        return []
    distances: list[tuple[str, float]] = []
    for joint_name_value in joint_names:
        joint_name = str(joint_name_value)
        left_point = left_joints.get(joint_name)
        right_point = right_joints.get(joint_name)
        if not is_point3(left_point) or not is_point3(right_point):
            continue
        distances.append((joint_name, math.dist(left_point[:3], right_point[:3])))
    return distances


def _dense_phase_window(parent, observed, motion=None):
    """Bound a phase comparison only when every parent exposure has its exact pose.

    The clock is immutable and in cut time. The observed poses can be in parent
    time. Check both against the same ordinal; never derive a shorter clock from
    the surviving poses of a sparse reference.
    """
    clock = parent.get("sourceFrameClockEvidence") or {}
    grid = clock.get("exposures")
    frames = parent.get("frames") or []
    crop = observed.get("frames") or []
    if (clock.get("verified") is not True or not isinstance(grid, list)
            or len(grid) != len(frames) or not 0 < len(crop) < len(grid)
            or observed.get("sourceFrameClockEvidence") != clock):
        return None
    digest = clock.get("sourceVideoSha256")
    receipt = clock.get("clockSha256")
    if (not all(isinstance(value, str) and len(value) == 64 for value in (digest, receipt))
            or parent.get("sourceVideoSha256") != digest
            or observed.get("sourceVideoSha256") != digest):
        return None
    mapping = ((motion or {}).get("sourcePoseCameraReference") or {}).get("sourceTimelineMapping")
    lineage = None
    if mapping is not None:
        # source_pose_reference_for_motion already authenticated the mapping.
        if (not isinstance(mapping, dict) or mapping.get("verified") is not True
                or not observed.get("_sourceTimelineMappingApplied")):
            return None
        lineage = mapping.get("selectedFrameLineage")
        if not isinstance(lineage, list) or len(lineage) != len(grid):
            return None
    if not isinstance(crop[0], dict):
        return None
    start = crop[0].get("sourceFrameOrdinal")
    if type(start) is not int or not 0 <= start <= len(grid) - len(crop):
        return None
    try:
        previous = -math.inf
        previous_tick = None
        time_base = float(clock["timeBaseSec"])
        origin = float(clock["ptsOriginSec"]) - float(clock["poseTimeOriginSec"])
        if not math.isfinite(time_base) or time_base <= 0:
            return None
        for index, (row, frame) in enumerate(zip(grid, frames)):
            local = float(row["sourceTimeSec"])
            if (not math.isfinite(local) or local <= previous or row["ordinal"] != index
                    or type(row["ptsTicks"]) is not int or type(row["sourceParentFrameIndex"]) is not int
                    or (previous_tick is not None and row["ptsTicks"] <= previous_tick)
                    or not math.isclose(local, row["ptsTicks"] * time_base - origin, rel_tol=0, abs_tol=1e-6)):
                return None
            previous_tick = row["ptsTicks"]
            previous = local
            expected = local
            if lineage is not None:
                link = lineage[index]
                if (link["selectedFrameIndex"] != index
                        or link["parentSourceFrameIndex"] != row["sourceParentFrameIndex"]
                        or not math.isclose(float(link["selectedFrameTimeSec"]), local, rel_tol=0, abs_tol=1e-6)):
                    return None
                expected = float(link["parentSourceTimeSec"])
            samples = [(frame, expected if parent.get("_sourceTimelineMappingApplied") else local)]
            if start <= index < start + len(crop):
                samples.append((crop[index - start], expected))
            for sample, time in samples:
                if (sample["sourceFrameOrdinal"] != index or sample["sourcePtsTicks"] != row["ptsTicks"]
                        or sample["sourceParentFrameIndex"] != row["sourceParentFrameIndex"]
                        or sample["sourceVideoSha256"] != digest or sample["sourceFrameClockSha256"] != receipt
                        or not math.isclose(float(sample["sourceTimeSec"]), time, rel_tol=0, abs_tol=1e-6)):
                    return None
    except (TypeError, ValueError, KeyError, OverflowError):
        return None
    return range(start, start + len(crop))


def selected_cycle_interval_evidence(payload):
    """Return declared cycle selection evidence, including legacy selections."""
    legacy = payload.get("loopCycleSelection")
    if isinstance(legacy, dict):
        return {"source": "loopCycleSelection", "selection": legacy}
    artifact_state = payload.get("artifactState")
    evidence = artifact_state.get("selectionEvidence") if isinstance(artifact_state, dict) else None
    cycle = evidence.get("cycleSelection") if isinstance(evidence, dict) else None
    if isinstance(cycle, dict) and isinstance(cycle.get("interval"), dict):
        return {"source": "artifactState.selectionEvidence.cycleSelection", "selection": cycle}
    return None


def selected_interval_source_phase_preflight(payload, source_pose, contract):
    """Check the exact selected interval against its matched source phase before fitting."""
    ranking = {"exerciseMotionContract": contract} if contract else {}
    authority = payload.get('preReconstructionSourceIntervalAuthority') or {}
    if authority.get('sourcePairExecutionUnit'):
        ranking.update(preReconstructionSourceIntervalAuthority=authority,
                       sourcePoseCameraReference=payload.get('sourcePoseCameraReference') or {})
    observed_source = source_pose_reference_for_motion(
        source_pose, payload, include_adjacent_boundary_evidence=True)
    foot_orientation_tracks = _selected_interval_source_foot_orientation_tracks(
        source_pose, observed_source, payload,
    )
    source_phase = full_repetition_phase_completeness_metrics_from_source_pose_payload(
        observed_source, exercise_name="", ranking_payload=ranking,
        phase_parent=source_pose, phase_motion=payload,
        foot_orientation_tracks=foot_orientation_tracks)
    if source_phase.get("required") is True and source_phase.get("passed") is not True:
        retained_phase = verified_full_cut_source_phase(payload, source_pose, contract)
        if retained_phase is not None:
            source_phase = {key: retained_phase[key] for key in (
                "required", "passed", "hasSingleMajorCycle", "hasCompleteMajorCycle",
                "hasReturnPhase", "reason", "dominantJoint",
            ) if key in retained_phase}
            source_phase["retainedPhaseSha256"] = exact_phase_authority_sha256(retained_phase)
    output_phase = full_repetition_phase_completeness_metrics_from_payload(
        payload, exercise_name="", ranking_payload=ranking)
    from exercise_motion_pkg.source_action_evidence import elbow_cycle_evidence
    for phase, pose in ((source_phase, observed_source), (output_phase, payload)):
        excursion = elbow_cycle_evidence(pose, contract)
        if excursion["required"]:
            phase["elbowCycleEvidence"] = excursion
            if not excursion["passed"]:
                phase.update(required=True, passed=False, reason=excursion["reason"])
    source_phase_required = source_phase.get("required") is True
    source_phase_passed = source_phase.get("passed") is True
    return {
        "selection": selected_cycle_interval_evidence(payload),
        "sourcePhase": source_phase,
        "sourcePhaseFootOrientationEvidence": {
            side: {
                "joint": track.get("joint"),
                "sampleCount": track.get("sampleCount"),
                "range": track.get("range"),
                "rangeRatio": track.get("rangeRatio"),
                "sourceVideoSha256": track.get("sourceVideoSha256"),
                "sourceTimeOriginSec": track.get("sourceTimeOriginSec"),
                "sampleTimesSec": track.get("sampleTimesSec"),
                "observationFrameIndices": track.get("observationFrameIndices"),
                "observationFrameIndexDomain": track.get("observationFrameIndexDomain"),
                "observationParentFrameIndices": track.get("observationParentFrameIndices"),
            }
            for side, track in foot_orientation_tracks.items()
        },
        "outputPhase": output_phase,
        "required": source_phase_required,
        "passed": (not source_phase_required or source_phase_passed)
                  and (output_phase.get("elbowCycleEvidence") or {}).get("passed", True)
                  and (not authority.get('sourcePairExecutionUnit') or output_phase.get('passed') is True),
    }


def _selected_interval_source_foot_orientation_tracks(source_pose, observed_source, payload):
    """Reuse qualified source ankle-to-toe observations on the selected pose clock.

    A source cut uses local timestamps while reconstructed motion can use its
    verified parent-source timestamps. Only a verified selected-frame lineage
    may bridge those domains. Without it, the existing orientation helper can
    still qualify same-clock evidence by its hash and origin checks.
    """
    evidence = payload.get("sourceFootSupportEvidence")
    if not isinstance(source_pose, dict) or not isinstance(evidence, dict):
        return {}
    expected_video_sha = str(source_pose.get("sourceVideoSha256") or "").casefold()
    if (not expected_video_sha
            or str(evidence.get("sourceVideoSha256") or "").casefold() != expected_video_sha):
        return {}

    pose_for_tracks = observed_source
    evidence_for_tracks = copy.deepcopy(evidence)
    camera_reference = payload.get("sourcePoseCameraReference") or {}
    mapping = camera_reference.get("sourceTimelineMapping") if isinstance(camera_reference, dict) else None
    if mapping is not None:
        from exercise_motion_pkg.pose_fidelity import _canonical_source_pose_timeline

        mapped_pose, mapping_error = _canonical_source_pose_timeline(source_pose, payload)
        if mapping_error or not isinstance(mapped_pose, dict):
            return {}
        selected_sha = str(mapping.get("selectedSegmentSha256") or "").casefold()
        if (selected_sha != expected_video_sha
                or str((evidence_for_tracks.get("footPatchEvidence") or {}).get(
                    "sourceVideoSha256") or "").casefold() != selected_sha):
            return {}
        rows = mapping.get("selectedFrameLineage")
        if not isinstance(rows, list) or not rows:
            return {}
        local_to_parent = {}
        lineage_by_local_time = {}
        for row in rows:
            if not isinstance(row, dict):
                return {}
            local_time = parse_optional_float(row.get("selectedFrameTimeSec"))
            parent_time = parse_optional_float(row.get("parentSourceTimeSec"))
            selected_index = parse_optional_int(row.get("selectedFrameIndex"))
            parent_index = parse_optional_int(row.get("parentSourceFrameIndex"))
            if (local_time is None or parent_time is None or local_time in local_to_parent
                    or selected_index is None or parent_index is None):
                return {}
            local_to_parent[local_time] = parent_time
            lineage_by_local_time[local_time] = (selected_index, parent_index)

        patch = evidence_for_tracks.get("footPatchEvidence") or {}
        for side in ("left", "right"):
            side_patch = (patch.get("feet") or {}).get(side) or {}
            observations = side_patch.get("rayObservations")
            if not isinstance(observations, list):
                continue
            mapped_observations = []
            for row in observations:
                if not isinstance(row, dict):
                    continue
                local_time = parse_optional_float(row.get("sourceTimeSec"))
                if local_time is None:
                    continue
                matched_time = min(local_to_parent, key=lambda value: abs(value - local_time))
                if abs(matched_time - local_time) > 1e-6:
                    return {}
                selected_index, parent_index = lineage_by_local_time[matched_time]
                source_frame_index = parse_optional_int(row.get("sourceFrameIndex"))
                if source_frame_index is not None and source_frame_index != selected_index:
                    return {}
                mapped_observations.append({
                    **row,
                    "sourceTimeSec": local_to_parent[matched_time],
                    "sourceFrameIndexDomain": "selected_segment",
                    "sourceParentFrameIndex": parent_index,
                })
            if observations and len(mapped_observations) != len(observations):
                return {}
            side_patch["rayObservations"] = mapped_observations
        patch_times = patch.get("sourceTimesSec")
        if isinstance(patch_times, list):
            mapped_times = []
            for value in patch_times:
                local_time = parse_optional_float(value)
                if local_time is None:
                    return {}
                matched_time = min(local_to_parent, key=lambda time: abs(time - local_time))
                if abs(matched_time - local_time) > 1e-6:
                    return {}
                mapped_times.append(local_to_parent[matched_time])
            patch["sourceTimesSec"] = mapped_times
        patch["sourceTimeOriginSec"] = mapped_pose.get("sourceTimeOriginSec")
        evidence_for_tracks["footPatchEvidence"] = patch
        pose_for_tracks = mapped_pose

    tracks = source_foot_orientation_phase_tracks(pose_for_tracks, evidence_for_tracks)
    if not tracks:
        return {}

    frames = observed_source.get("frames") if isinstance(observed_source, dict) else None
    if not isinstance(frames, list) or not frames:
        return {}
    observed_times = [parse_optional_float(frame.get("sourceTimeSec")) for frame in frames]
    if any(value is None for value in observed_times):
        return {}
    low, high = min(observed_times), max(observed_times)
    observed_steps = [right - left for left, right in zip(observed_times, observed_times[1:])
                      if right > left]
    observed_tolerance = (0.51 * statistics.median(observed_steps)
                          if observed_steps else 1e-6)
    for side, track in list(tracks.items()):
        times = track.get("sampleTimesSec") or []
        values = track.get("values") or []
        observation_indices = track.get("observationFrameIndices") or []
        parent_observation_indices = track.get("observationParentFrameIndices") or []
        selected_rows = [index for index, time in enumerate(times)
                         if low - 1e-6 <= float(time) <= high + 1e-6]
        if len(selected_rows) < FULL_REPETITION_PHASE_COMPLETENESS_MIN_FRAMES:
            tracks.pop(side)
            continue
        selected_times = [float(times[index]) for index in selected_rows]
        sample_indices = [min(range(len(observed_times)),
                              key=lambda frame_index: abs(observed_times[frame_index] - time))
                          for time in selected_times]
        if (sample_indices[0] > 1 or sample_indices[-1] < len(frames) - 2
                or any(abs(observed_times[frame_index] - time) > observed_tolerance
                       for frame_index, time in zip(sample_indices, selected_times))):
            tracks.pop(side)
            continue
        selected_values = [float(values[index]) for index in selected_rows]
        value_range = max(selected_values) - min(selected_values)
        track.update({
            "values": selected_values,
            "range": value_range,
            "rangeRatio": value_range / math.pi,
            "sampleCount": len(selected_values),
            "sampleFrameIndices": sample_indices,
            "sampleTimesSec": selected_times,
            "sampleConfidences": [
                (track.get("sampleConfidences") or [])[index]
                for index in selected_rows
                if index < len(track.get("sampleConfidences") or [])
            ],
            "observationFrameIndices": [observation_indices[index]
                                        for index in selected_rows
                                        if index < len(observation_indices)],
            "observationFrameIndexDomain": track.get("observationFrameIndexDomain"),
            "observationParentFrameIndices": [parent_observation_indices[index]
                                               for index in selected_rows
                                               if index < len(parent_observation_indices)],
        })
    return tracks


@reuse_verified_clock_decodes
def pre_render_deterministic_gate(
    payload: dict[str, Any],
    source_pose: dict[str, Any] | None,
    *,
    exercise_motion_contract: dict[str, Any] | None = None,
    candidate_workspace: Path | None = None,
    skeleton_path: Path | None = None,
    require_terminal: bool = False,
) -> dict[str, Any]:
    """Use final joint geometry before spending time on review video frames."""
    artifact_state = payload.get("artifactState")
    artifact_class = (
        str(artifact_state.get("artifactClass"))
        if isinstance(artifact_state, dict) and artifact_state.get("artifactClass")
        else CYCLIC_REBAKE
        if isinstance(payload.get("loop"), dict) and payload["loop"].get("enabled") is True
        else FULL_CLIP_BAKE
    )
    class_gate = movement_artifact_class_gate(
        artifact_state if isinstance(artifact_state, dict) else {"artifactClass": artifact_class},
        accepted_classes=TERMINAL_ARTIFACT_CLASSES,
        gate_name="pre_render_deterministic",
        require_terminal=require_terminal,
    )
    kinematics = compute_kinematic_plausibility_metrics_from_payload(
        payload, exercise_motion_contract=exercise_motion_contract)
    fidelity = materialized_source_pose_fidelity_metrics(
        source_pose_payload=source_pose, output_motion_payload=payload, required=source_pose is not None)
    from exercise_motion_pkg.fitting.contacts.support_readiness import declare_support_requirements
    from exercise_motion_pkg.fitting.contacts.support_measurements import validate_final_support_geometry
    support_payload = copy.deepcopy(payload)
    declare_support_requirements(support_payload, exercise_motion_contract)
    support_geometry = validate_final_support_geometry(support_payload)
    correction_metrics = payload.get("sourceContactSequenceCorrection")
    pre_correction_plane = (
        correction_metrics
        if isinstance(correction_metrics, dict)
        and parse_optional_float(correction_metrics.get("supportPlaneY")) is not None
        else None
    )
    support_stationarity = source_confirmed_support_stationarity_metrics(
        payload, payload.get('sourceFootSupportEvidence'),
        pre_correction_plane=pre_correction_plane,
    )
    support_rejections = list(support_stationarity.get('rejectionReasons', []))
    from exercise_motion_pkg.fitting.contacts.foot_material import regional_heel_clearance_gate

    regional_heel_clearance = regional_heel_clearance_gate(payload)
    support_rejections.extend(regional_heel_clearance["rejectionReasons"])
    if support_stationarity.get('required') and not support_stationarity.get('evaluated'):
        support_rejections.append('source_support_contact_geometry_unavailable')
    cleanup_support = (
        materialized_cleanup_support_metrics(candidate_workspace, skeleton_path=skeleton_path)
        if candidate_workspace is not None
        else {"available": False, "supportContactContradiction": False}
    )
    loop_bridge = compute_loop_bridge_quality_metrics_from_payload(payload)
    loop_continuity_required = exercise_requires_loop_continuity(
        str((exercise_motion_contract or {}).get("exerciseName") or ""),
        ranking_payload={"exerciseMotionContract": exercise_motion_contract},
    )
    # The seam premise applies to the loop span. The authoritative full-clip
    # bake contains setup/teardown by construction; its cyclic boundaries are
    # owned by the observed 3D cycle selection and the looped re-bake is
    # validated separately. Payloads without loop state keep the check.
    loop_span_info = payload.get("loop")
    loop_continuity_applies = loop_continuity_required and (
        not isinstance(loop_span_info, dict) or loop_span_info.get("enabled") is True
    )
    from exercise_motion_pkg.source_action_evidence import elbow_cycle_evidence
    from exercise_motion_pkg.source_evidence import shared_hold_requirement
    contract = exercise_motion_contract or payload.get("exerciseMotionContract")
    action_checks = {"elbowCycleEvidence": elbow_cycle_evidence(payload, contract)}
    hold = shared_hold_requirement(contract)
    if hold:
        action_checks["sharedHoldEvidence"] = _shared_hold_evidence(
            payload.get("frames") or [], hold, rig_pose=True)
    reasons = dedupe_text(kinematics["artifactReasons"]
                         + _action_evidence_rejections(action_checks)
                         + kinematics.get("processingIncompleteReasons", [])
                         + fidelity.get("rejectionReasons", [])
                         + support_geometry.get("rejectionReasons", [])
                         + support_rejections
                         + class_gate["rejectionReasons"]
                         + (["material_phase_wear_playback_unsupported"]
                            if "materialPhaseTrack" in (payload.get("fixedRig") or {})
                            or "materialPhaseTrack" in (
                                (payload.get("equipmentConstraints") or {}).get("sharedObject") or {})
                            else [])
                         + (["materialized_support_contact_contradiction"]
                            if cleanup_support.get("supportContactContradiction") else [])
                         + (["materialized_unrendered_elevated_support_surface"]
                            if cleanup_support.get("unsupportedElevatedSupportGeometry") else [])
                         + (["materialized_loop_bridge_pose_mismatch"]
                            if loop_continuity_applies and loop_bridge.get("severeLoopMismatch")
                            else []))
    return {"passed": not reasons, "rejectionReasons": reasons,
            "artifactClassGate": class_gate, **action_checks,
            "kinematics": kinematics, "sourcePoseFidelity": fidelity,
            "supportGeometry": support_geometry, "cleanupSupport": cleanup_support,
            "regionalHeelClearance": regional_heel_clearance,
            "sourceSupportStationarity": support_stationarity,
            "loopBridge": loop_bridge}


def representative_joint_center(
    joints: dict[str, Any],
    names: tuple[str, ...],
) -> list[float] | None:
    points = [
        point3_to_float_list(point)
        for name in names
        if is_point3(point := joints.get(name))
    ]
    if not points:
        return None
    return [
        sum(point[axis] for point in points) / len(points)
        for axis in range(3)
    ]


def vector3_length(vector: list[float]) -> float:
    return math.sqrt(dot_vector3(vector, vector))


def dot_vector3(left: list[float], right: list[float]) -> float:
    return sum(left[axis] * right[axis] for axis in range(3))


def representative_joint_motion_ratio(
    frames: list[dict[str, Any]],
    names: tuple[str, ...],
    *,
    body_span: float,
) -> float | None:
    points = representative_joint_points(frames, names)
    if len(points) < DETERMINISTIC_SUPPORT_MIN_SAMPLE_COUNT or body_span <= 1e-6:
        return None
    axis_ranges = [
        max(point[axis] for point in points) - min(point[axis] for point in points)
        for axis in range(3)
    ]
    return math.sqrt(sum(axis_range * axis_range for axis_range in axis_ranges)) / body_span


def representative_joint_y_motion_ratio(
    frames: list[dict[str, Any]],
    names: tuple[str, ...],
    *,
    body_span: float,
) -> float | None:
    points = representative_joint_points(frames, names)
    if len(points) < DETERMINISTIC_SUPPORT_MIN_SAMPLE_COUNT or body_span <= 1e-6:
        return None
    return (max(point[1] for point in points) - min(point[1] for point in points)) / body_span


def representative_joint_points(frames: list[dict[str, Any]], names: tuple[str, ...]) -> list[list[float]]:
    points: list[list[float]] = []
    for frame in frames:
        joints = frame.get("joints")
        if not isinstance(joints, dict):
            continue
        point = representative_joint_center(joints, names)
        if point is not None:
            points.append(point)
    return points


def source_pose_dominant_root_relative_axis_track(
    frames: list[dict[str, Any]],
    *,
    joint_names: list[str],
    root_joint: str,
    min_frames: int,
    preferred_joint_predicate: Callable[[str], bool] | None = None,
    allow_all_joint_fallback: bool = True,
) -> dict[str, Any] | None:
    excluded = {root_joint, "pelvis", "hips", "root"}
    candidate_joints = [name for name in joint_names if name not in excluded]

    def best_for(joints_to_consider: list[str], *, selection: str) -> dict[str, Any] | None:
        best: dict[str, Any] | None = None
        for joint_name in joints_to_consider:
            points: list[list[float]] = []
            sample_indices: list[int] = []
            for frame_index, frame in enumerate(frames):
                joints = frame.get("joints")
                if not isinstance(joints, dict):
                    continue
                point = joints.get(joint_name)
                root = joints.get(root_joint)
                if is_point3(point) and is_point3(root):
                    point3 = point3_to_float_list(point)
                    root3 = point3_to_float_list(root)
                    points.append([point3[axis] - root3[axis] for axis in range(3)])
                    sample_indices.append(frame_index)
            if len(points) < max(min_frames, int(len(frames) * 0.60)):
                continue
            for axis in range(3):
                values = [point[axis] for point in points]
                value_range = max(values) - min(values)
                if best is None or value_range > float(best["range"]):
                    best = {
                        "joint": joint_name,
                        "axis": axis,
                        "range": value_range,
                        "values": values,
                        "sampleFrameIndices": sample_indices,
                        "selection": selection,
                        "referenceJoint": root_joint,
                    }
        return best

    if preferred_joint_predicate is not None:
        preferred_joints = [name for name in candidate_joints if preferred_joint_predicate(name)]
        preferred_best = best_for(preferred_joints, selection="preferred")
        if preferred_best is not None:
            return preferred_best
        if not allow_all_joint_fallback:
            return None
    return best_for(candidate_joints, selection="fallback_all_joints")


def _verified_phase_window_frames(parent, observed, motion, window):
    """Recover local observations only from an authenticated, dense parent clock."""
    frames = parent["frames"]
    if not all(frame.get("_verifiedSourcePoseAssociationAuthority") is _SOURCE_PHASE_ASSOCIATION_AUTHORITY
               for frame in frames):
        # The in-memory authority token cannot survive a JSON checkpoint. Replay
        # its owner on the original clock, not a byte-identical relocated clip
        # whose sidecar has a different identity.
        mapping = ((motion or {}).get("sourcePoseCameraReference") or {}).get("sourceTimelineMapping") or {}
        receipt = mapping.get("selectedFrameClockReceiptPath")
        if not receipt:
            return None
        try:
            clock_path = Path(receipt)
            if not clock_path.is_file() or clock_path.suffix.lower() != ".json":
                return None
            video = Path(json.loads(clock_path.read_text(encoding="utf-8-sig"))["outputVideoPath"])
            if source_frame_clock_path_for_video(video).resolve() != clock_path.resolve():
                return None
            bound = bind_cached_pose_association_to_verified_clock(
                source_pose_payload=copy.deepcopy(parent), source_video_path=video,
                source_video_sha256=parent["sourceVideoSha256"])
        except (OSError, KeyError, ValueError, TypeError):
            return None
        if not bound or bound[1] != parent["sourceFrameClockEvidence"]["clockSha256"]:
            return None
        frames = bound[0]["frames"]
    local = frames[window.start:window.stop]
    if any(original.get(key) != mapped.get(key)
           for original, mapped in zip(local, observed["frames"])
           for key in ("joints", "jointConfidence", "detectorJoints", "detectorJointConfidence")):
        return None
    return local


def _bounded_phase_track_on_verified_exposures(payload, frames, track, *, window=None):
    """Infer short scalar gaps on a verified clock without inventing pose frames."""
    from exercise_motion_pkg.source_evidence import bounded_interpolate_exposure_track

    clock = payload.get("sourceFrameClockEvidence") or {}
    grid = clock.get("exposures")
    digest = payload.get("sourceVideoSha256")
    clock_digest = clock.get("clockSha256")
    if (clock.get("verified") is not True or not isinstance(digest, str)
            or clock.get("sourceVideoSha256") != digest
            or not isinstance(clock_digest, str) or len(clock_digest) != 64
            or not isinstance(grid, list) or len(grid) < 2
            or [row.get("ordinal") for row in grid if isinstance(row, dict)] != list(range(len(grid)))):
        return None
    times = [parse_optional_float(row.get("sourceTimeSec")) for row in grid]
    ticks = [row.get("ptsTicks") for row in grid]
    time_base = parse_optional_float(clock.get("timeBaseSec"))
    pts_origin = parse_optional_float(clock.get("ptsOriginSec"))
    pose_origin = parse_optional_float(clock.get("poseTimeOriginSec"))
    if (any(time is None or not math.isfinite(time) for time in times)
            or any(right <= left for left, right in zip(times, times[1:]))
            or any(type(tick) is not int for tick in ticks)
            or any(right <= left for left, right in zip(ticks, ticks[1:]))
            or time_base is None or not math.isfinite(time_base) or time_base <= 0.
            or pts_origin is None or not math.isfinite(pts_origin)
            or pose_origin is None or not math.isfinite(pose_origin)
            or any(abs((tick * time_base - pts_origin + pose_origin) - time) > 1e-6
                   for tick, time in zip(ticks, times))):
        return None
    steps = [right - left for left, right in zip(times, times[1:])]
    # The scalar interpolator is ordinal-linear, so do not use it as if it
    # were time-linear on variable-rate input. Limit every inferred gap to
    # 150 ms between its observed endpoints.
    if max(steps) - min(steps) > 2e-6:
        return None
    max_missing = min(3, max(0, math.floor(.15 / max(steps) + 1e-9) - 1))
    # This path supports only a scalar point-to-point source track. It must not
    # infer an observed foot/contact state or substitute for bilateral review.
    if track.get("sourceEvidence") or track.get("axisName") == "foot_orientation":
        return None
    joint = track.get("joint")
    reference = track.get("referenceJoint")
    if (not isinstance(joint, str) or not isinstance(reference, str)
            or not joint.strip() or not reference.strip()):
        return None
    names = tuple(dict.fromkeys(
        part.strip()
        for label in (joint, reference)
        for part in label.split("+")
        if part.strip()
    ))
    if not names:
        return None
    indices = track.get("sampleFrameIndices") or []
    values = track.get("values") or []
    if (len(indices) != len(values)
            or any(type(i) is not int or i < 0 or i >= len(frames) for i in indices)
            or indices != sorted(set(indices))):
        return None
    frame_by_ordinal = {}
    for frame_index, frame in enumerate(frames):
        if not isinstance(frame, dict):
            return None
        ordinal = frame.get("sourceFrameOrdinal")
        frame_time = parse_optional_float(frame.get("sourceTimeSec"))
        if (type(ordinal) is not int or not 0 <= ordinal < len(grid)
                or ordinal in frame_by_ordinal
                or frame.get("_verifiedSourcePoseAssociationAuthority") is not _SOURCE_PHASE_ASSOCIATION_AUTHORITY
                or frame.get("sourceVideoSha256") != digest
                or frame.get("sourceFrameClockSha256") != clock_digest
                or frame.get("sourcePtsTicks") != ticks[ordinal]
                or frame_time is None or not math.isfinite(frame_time)
                or abs(frame_time - times[ordinal]) > 1e-6):
            return None
        frame_by_ordinal[ordinal] = frame_index
    if list(frame_by_ordinal) != sorted(frame_by_ordinal):
        return None
    if window is None:
        window = range(len(grid))
    elif list(frame_by_ordinal) != list(window):
        return None
    sample_values = [None] * len(grid)
    confidence = [None] * len(grid)
    for frame_index, value in zip(indices, values):
        frame = frames[frame_index]
        scores = frame.get("jointConfidence") or {}
        points = frame.get("joints") or {}
        sample_scores = [parse_optional_float(scores.get(name)) for name in names]
        if (not all(is_point3(points.get(name)) for name in names)
                or any(score is None or not math.isfinite(score) or not .25 <= score <= 1.
                       for score in sample_scores)):
            return None
        ordinal = frame["sourceFrameOrdinal"]
        sample_values[ordinal] = value
        confidence[ordinal] = min(sample_scores)
    # Do not silently overwrite a present low-confidence observation.
    for ordinal, frame_index in frame_by_ordinal.items():
        if sample_values[ordinal] is not None:
            continue
        scores = frames[frame_index].get("jointConfidence") or {}
        for name in names:
            score = parse_optional_float(scores.get(name))
            if score is not None and (not math.isfinite(score) or score < .25 or score > 1.):
                return None
    inferred = bounded_interpolate_exposure_track(
        exposure_ordinals=list(window), observed_values=sample_values[window.start:window.stop],
        observed_confidences=confidence[window.start:window.stop], maximum_missing_exposures=max_missing)
    if inferred.get("resolved") is not True:
        return None
    return {**inferred, "frameIndexByExposure": {key - window.start: value for key, value in frame_by_ordinal.items()},
            "sourceTimesSec": times[window.start:window.stop], "clockSha256": clock_digest}


def source_phase_track_evidence_coverage(frames, track):
    """Audit the selected track without filling gaps or inventing confidence.

    This is sampled pose evidence only, never visibility, equipment or contact
    authority. Positive detector confidence is necessary, not a spatial bound.
    """
    indices = track.get("sampleFrameIndices") or []
    abstentions = [
        {
            "frameIndex": frame_index,
            "sourceTimeSec": frame.get("sourceTimeSec"),
            "pairs": sorted(
                pair_name
                for pair_name, row in ((frame.get("bilateralAssociation") or {}).get("pairs") or {}).items()
                if isinstance(row, dict) and row.get("status") == "unknown"
            ),
        }
        for frame_index, frame in enumerate(frames)
        if any(
            isinstance(row, dict) and row.get("status") == "unknown"
            for row in ((frame.get("bilateralAssociation") or {}).get("pairs") or {}).values()
        )
    ]
    evidence = {
        "resolved": False,
        "reason": "source_phase_missing_sample_coverage",
        "sampleFrameIndices": list(indices),
        "sourceSampleTimesSec": [frame.get("sourceTimeSec") for frame in frames],
        "positionalUncertaintyBound": None,
        "directVisibilityEstablished": False,
        **({"bilateralAssociationAbstentions": abstentions} if abstentions else {}),
    }
    values = track.get("values") or []
    if (len(values) != len(indices)
            or any(not isinstance(value, (int, float)) or not math.isfinite(value)
                   for value in values)):
        evidence["reason"] = "source_phase_invalid_sample_values"
        return evidence
    orientation = track.get("axisName") == "foot_orientation"
    expected_indices = sorted(set(indices)) if orientation else indices
    if expected_indices != list(range(len(frames))) or indices != sorted(indices):
        return evidence
    times = [parse_optional_float(frame.get("sourceTimeSec")) for frame in frames]
    if (any(time is None or not math.isfinite(time) for time in times)
            or any(right <= left for left, right in zip(times, times[1:]))):
        evidence["reason"] = "source_phase_invalid_source_clock"
        return evidence
    if orientation:
        # Native foot rays have their own observation clock and confidence.
        # Never substitute pose confidence or the producer's configured floor.
        observation_times = track.get("sourceSampleTimesSec") or []
        scores = track.get("sourceSampleConfidences") or []
        valid = (
            len(observation_times) == len(scores) == len(indices)
            and all(isinstance(value, (float, int)) and math.isfinite(value)
                    for value in observation_times)
            and all(right > left for left, right in zip(observation_times, observation_times[1:]))
            and all(isinstance(score, (float, int)) and math.isfinite(score) and 0 < score <= 1
                    for score in scores)
        )
        evidence.update(
            resolved=valid,
            reason=("source_phase_sample_coverage_observed" if valid
                    else "source_phase_unresolved_orientation_evidence"),
            observationTimesSec=observation_times,
            observationConfidences=scores,
        )
        return evidence
    if track.get("sourceEvidence") == "raw_detector_bilateral_midpoints":
        names = track.get("contributingJoints") or []
        observation_times = track.get("sourceSampleTimesSec") or []
        scores = track.get("sourceSampleConfidences") or []
        valid = len(names) == 4 and len(observation_times) == len(scores) == len(frames)
        samples = []
        if valid:
            for frame, observation_time, score in zip(frames, observation_times, scores):
                detector_joints = frame.get("detectorJoints")
                detector_confidence = frame.get("detectorJointConfidence")
                frame_time = parse_optional_float(frame.get("sourceTimeSec"))
                points = [detector_joints.get(name) for name in names] if isinstance(
                    detector_joints, dict) else []
                raw_scores = [parse_optional_float(detector_confidence.get(name))
                              for name in names] if isinstance(detector_confidence, dict) else []
                valid_sample = (
                    frame_time is not None and observation_time == frame_time
                    and all(is_point3(point) for point in points)
                    and all(value is not None and math.isfinite(value)
                            and MIN_KEYPOINT_CONFIDENCE <= value <= 1 for value in raw_scores)
                    and isinstance(score, (int, float)) and math.isfinite(score)
                    and score == min(raw_scores)
                )
                samples.append({
                    "sourceTimeSec": frame.get("sourceTimeSec"),
                    "confidence": dict(zip(names, raw_scores)),
                })
                if not valid_sample:
                    valid = False
                    break
        evidence.update(
            resolved=valid,
            reason=("source_phase_sample_coverage_observed" if valid
                    else "source_phase_unresolved_bilateral_detector_evidence"),
            evidenceSource="raw_detector_bilateral_midpoints",
            observationTimesSec=observation_times,
            samples=samples,
        )
        return evidence
    names = track.get("contributingJoints")
    if names is None:
        names = [
            name for label in (track.get("joint"), track.get("referenceJoint"))
            if label for name in label.split("+")
        ]
    previous_contributors = None
    samples = []
    for frame in frames:
        joints = frame.get("joints") or {}
        contributors = sorted(name for name in names if is_point3(joints.get(name)))
        confidence = frame.get("jointConfidence") or {}
        scores = {name: parse_optional_float(confidence.get(name)) for name in contributors}
        samples.append({"sourceTimeSec": frame.get("sourceTimeSec"), "confidence": scores})
        if (not contributors or (previous_contributors is not None
                                and contributors != previous_contributors)
                or any(score is None or not math.isfinite(score) or not 0 < score <= 1
                       for score in scores.values())):
            evidence.update(reason="source_phase_unresolved_contributor_confidence", samples=samples)
            return evidence
        previous_contributors = contributors
    evidence.update(resolved=True, reason="source_phase_sample_coverage_observed", samples=samples)
    return evidence


def full_repetition_phase_completeness_metrics_from_source_pose_payload(
    payload: dict[str, Any],
    *,
    exercise_name: str,
    phase_parent: dict[str, Any] | None = None,
    phase_motion: dict[str, Any] | None = None,
    ranking_payload: dict[str, Any] | None = None,
    chunk_estimate: Any | None = None,
    foot_orientation_tracks: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    authority = payload.get('preReconstructionSourceIntervalAuthority') or (ranking_payload or {}).get(
        'preReconstructionSourceIntervalAuthority') or {}
    if authority.get('sourcePairExecutionUnit'):
        return full_repetition_phase_completeness_metrics_from_payload(
            payload, exercise_name=exercise_name, ranking_payload=ranking_payload, chunk_estimate=chunk_estimate)
    complexity = movement_complexity_for_validation(
        exercise_name,
        ranking_payload=ranking_payload,
        chunk_estimate=chunk_estimate,
    ).strip().lower()
    motion_contract = target_motion_contract_from_ranking_payload(ranking_payload)
    target_motion_profile = target_motion_profile_for_exercise(
        exercise_name,
        contract=motion_contract,
    )
    observable_spec = observable_motion_spec_for_contract(motion_contract)
    observed_frames = payload.get("frames")
    reviewed_relation = False
    if isinstance(motion_contract, dict) and observable_spec is not None:
        bilateral = motion_contract.get("bilateralExecution")
        reviewed_relation = (
            motion_contract.get("bilateralExecutionAuthority") == "structured_definition"
            and isinstance(bilateral, dict)
            and bilateral.get("legs") == "mirrored"
            and observable_spec.get("primaryAxis") == "horizontal"
            and observable_spec.get("motionPattern") == "body_away_from_anchor"
            and {"knees", "hips"}.issubset(set(observable_spec.get("primaryMovingRegions", [])))
            and {"feet", "torso"}.issubset(set(observable_spec.get("referenceRegions", [])))
        )
    if observable_spec is not None and reviewed_relation:
        clock_evidence = payload.get("sourceFrameClockEvidence")
        if (isinstance(clock_evidence, dict)
                and clock_evidence.get("verified") is True
                and clock_evidence.get("sourceVideoSha256")
                == payload.get("sourceVideoSha256")
                and isinstance(observed_frames, list)
                and all(
                    isinstance(frame, dict)
                    and frame.get("_verifiedSourcePoseAssociationAuthority")
                    is _SOURCE_PHASE_ASSOCIATION_AUTHORITY
                    for frame in observed_frames
                )
                and re.fullmatch(
                    r"[0-9a-f]{64}",
                    str(clock_evidence.get("clockSha256") or "").casefold(),
                )):
            observable_spec = {
                **observable_spec,
                "bilateralPhaseRelations": (
                    ["knees_relative_to_shoulders_horizontal"]
                    if reviewed_relation else []
                ),
                "verifiedSourceVideoSha256": str(payload["sourceVideoSha256"]).casefold(),
                "verifiedSourceFrameClockSha256": str(
                    clock_evidence["clockSha256"]).casefold(),
            }
    requires_return = observable_motion_spec_requires_return(motion_contract)
    if motion_contract is not None and not requires_return:
        return empty_full_repetition_phase_completeness_metrics(
            required=False,
            reason="completion_mode_does_not_require_repetition_phase_return",
            movement_complexity=complexity,
        )
    required = (
        complexity in {"simple", "compound"}
        or target_motion_profile is not None
        or requires_return
    )
    if not required:
        return empty_full_repetition_phase_completeness_metrics(
            required=False,
            reason="movement_complexity_does_not_require_repetition_phase_return",
            movement_complexity=complexity,
        )
    frames_value = payload.get("frames")
    joint_names_value = payload.get("jointNames")
    if not isinstance(frames_value, list) or not isinstance(joint_names_value, list):
        return empty_full_repetition_phase_completeness_metrics(
            required=True,
            reason="missing_source_pose_frames_or_joint_names",
            movement_complexity=complexity,
        )
    frame_indices = [index for index, frame in enumerate(frames_value) if isinstance(frame, dict)]
    frames = [frames_value[index] for index in frame_indices]
    min_frames = SOURCE_CUT_POSE_PHASE_COMPLETENESS_MIN_FRAMES
    if len(frames) < min_frames:
        return empty_full_repetition_phase_completeness_metrics(
            required=True,
            reason="insufficient_source_pose_samples",
            frame_count=len(frames),
            movement_complexity=complexity,
        )
    joint_names = [str(name) for name in joint_names_value]
    root_joint = str(payload.get("rootJoint") or "")
    if root_joint not in joint_names:
        return empty_full_repetition_phase_completeness_metrics(
            required=True,
            reason="missing_source_pose_root_joint",
            frame_count=len(frames),
            movement_complexity=complexity,
        )
    body_height = body_height_from_payload_frames(frames)
    if body_height <= 1e-6:
        return empty_full_repetition_phase_completeness_metrics(
            required=True,
            reason="invalid_source_pose_body_height",
            frame_count=len(frames),
            movement_complexity=complexity,
        )
    lower_body_target = exercise_requires_lower_body_motion(exercise_name, contract=motion_contract)
    distal_lower_body_target = (
        isinstance(target_motion_profile, dict)
        and target_motion_profile.get("profile") == DISTAL_LEG_VERTICAL_RAISE_PROFILE_KEY
    )
    primary_regions = {
        str(region).strip().lower()
        for region in (observable_spec or {}).get("primaryMovingRegions", [])
        if str(region).strip()
    }
    preferred_joint_region, preferred_joint_predicate, upper_body_target = phase_joint_preference(
        primary_regions=primary_regions,
        lower_body_target=lower_body_target,
        distal_lower_body_target=distal_lower_body_target,
        movement_complexity=complexity,
    )
    observable_motion_metrics = (
        materialized_observable_motion_spec_metrics(
            frames,
            spec=observable_spec,
            body_span=body_height,
            foot_orientation_tracks=foot_orientation_tracks,
        )
        if observable_spec is not None
        else None
    )
    dominant = source_pose_dominant_root_relative_axis_track(
        frames,
        joint_names=joint_names,
        root_joint=root_joint,
        min_frames=min_frames,
        preferred_joint_predicate=preferred_joint_predicate,
        allow_all_joint_fallback=preferred_joint_predicate is None,
    )
    observable_dominant = (
        dominant_observable_motion_phase_track(
            frames,
            spec=observable_spec,
            body_span=body_height,
            foot_orientation_tracks=foot_orientation_tracks,
            require_audited_evidence=True,
        )
        if observable_spec is not None
        else None
    )
    angle_dominant = dominant_joint_angle_phase_track(
        frames,
        upper_body=upper_body_target,
        lower_body=lower_body_target,
    )
    dominant = preferred_repetition_phase_track(
        dominant, angle_dominant, observable_dominant, observable_spec)
    if dominant is None:
        return empty_full_repetition_phase_completeness_metrics(
            required=True,
            reason="missing_source_pose_dominant_motion_track",
            frame_count=len(frames),
            movement_complexity=complexity,
        )
    values = dominant["values"]
    coverage = source_phase_track_evidence_coverage(frames, dominant)
    phase_frame_map = None
    verified_grid = (payload.get("sourceFrameClockEvidence") or {}).get("exposures")
    window = _dense_phase_window(phase_parent or {}, payload, phase_motion) if (
        isinstance(verified_grid, list) and len(verified_grid) != len(frames)) else None
    sparse_exposure_grid = (isinstance(verified_grid, list)
                            and len(verified_grid) != len(frames) and window is None)
    if not coverage["resolved"] or sparse_exposure_grid:
        local_frames = (_verified_phase_window_frames(phase_parent, payload, phase_motion, window)
                        if window is not None else frames)

        def infer_track(track):
            if local_frames is None:
                return None
            return _bounded_phase_track_on_verified_exposures(payload, local_frames, track, window=window)

        inferred = infer_track(dominant)
        if inferred is None and (payload.get("sourceFrameClockEvidence") or {}).get("verified") is True:
            alt_tracks = []
            for candidate_track in (observable_dominant, angle_dominant):
                if candidate_track is not None and candidate_track is not dominant:
                    alt_tracks.append(candidate_track)
            tried_joints = {dominant.get("joint")}
            while True:
                remaining_names = [n for n in joint_names if n not in tried_joints]
                if not remaining_names:
                    break
                alt = source_pose_dominant_root_relative_axis_track(
                    frames,
                    joint_names=remaining_names,
                    root_joint=root_joint,
                    min_frames=min_frames,
                    preferred_joint_predicate=preferred_joint_predicate,
                    allow_all_joint_fallback=preferred_joint_predicate is None,
                )
                if alt is None or alt.get("joint") in tried_joints:
                    break
                tried_joints.add(alt.get("joint"))
                if float(alt.get("range") or 0.0) >= 0.60 * float(dominant.get("range") or 0.0):
                    alt_tracks.append(alt)
            for alt in alt_tracks:
                alt_inf = infer_track(alt)
                if alt_inf is not None:
                    dominant = alt
                    coverage = source_phase_track_evidence_coverage(frames, alt)
                    inferred = alt_inf
                    break
        if inferred is None:
            result = empty_full_repetition_phase_completeness_metrics(
                required=True, reason=("source_phase_missing_exposure_pose_coverage"
                                       if sparse_exposure_grid else coverage["reason"]),
                frame_count=len(frames),
                movement_complexity=complexity,
            )
            result["phaseEvidenceCoverage"] = {
                **coverage, "resolved": False,
                "reason": ("source_phase_missing_exposure_pose_coverage"
                           if sparse_exposure_grid else coverage["reason"]),
            }
            return result
        values = inferred["values"]
        phase_frame_map = [inferred["frameIndexByExposure"].get(i)
                           for i in range(len(values))]
        coverage = {
            **coverage, "resolved": True,
            "reason": "source_phase_bounded_inferred_scalar_track",
            "sourceFrameClockSha256": inferred["clockSha256"],
            "sourceExposureTimesSec": inferred["sourceTimesSec"],
            "sampleProvenance": inferred["sampleProvenance"],
            "inferredExposureIndices": inferred["interpolatedExposureIndices"],
            "uncertainty": inferred["uncertainty"],
        }
    if not isinstance(values, list) or len(values) < min_frames:
        return empty_full_repetition_phase_completeness_metrics(
            required=True,
            reason="insufficient_source_pose_dominant_motion_samples",
            frame_count=len(frames),
            movement_complexity=complexity,
        )
    raw_motion_range = float(dominant["range"])
    signal_evidence = phase_track_signal_evidence(values)
    values = signal_evidence["smoothedValues"]
    motion_range = raw_motion_range
    phase_motion_range = max(values) - min(values)
    range_normalization = parse_optional_float(dominant.get("rangeNormalization")) or body_height
    motion_range_ratio = motion_range / range_normalization
    if bool(signal_evidence["resolved"]):
        probe_complete_cycle, probe_phase_sequence = has_one_or_more_major_repetition_cycles(values)
        if (
            probe_complete_cycle
            and len(probe_phase_sequence) != 3
            and isinstance(observable_motion_metrics, dict)
            and not bool(observable_motion_metrics.get("passed"))
        ):
            # Repeated alternating detector jitter can resemble multiple tiny
            # cycles. Use the existing exercise-contract observability result
            # to distinguish it from coherent low-amplitude repetitions rather
            # than applying a fixed body-size amplitude cutoff.
            signal_evidence = {
                **signal_evidence,
                "resolved": False,
                "reason": "phase_excursion_not_resolved_from_clip_noise",
            }
    if not bool(signal_evidence["resolved"]):
        return {
            "required": True,
            "passed": False,
            "reason": "source_pose_dominant_motion_not_resolved_from_clip_noise",
            "phaseEvidenceCoverage": coverage,
            "movementComplexity": complexity,
            "targetMotionProfile": target_motion_profile.get("profile") if target_motion_profile is not None else None,
            "observableMotionSpec": observable_spec,
            "frameCount": len(frames),
            "sampleCount": len(values),
            "bodyHeight": body_height,
            "dominantJoint": dominant["joint"],
            "dominantJointSelection": dominant.get("selection"),
            "preferredJointRegion": preferred_joint_region,
            "dominantAxis": dominant["axis"],
            "dominantAxisFallback": dominant.get("axisFallback"),
            "dominantMotionRange": motion_range,
            "dominantMotionRawRange": raw_motion_range,
            "dominantMotionRangeRatio": motion_range_ratio,
            "motionResolutionMethod": "clip_noise_separation",
            "observableMotionMetrics": observable_motion_metrics,
            "phaseSignalEvidence": {key: value for key, value in signal_evidence.items() if key != "smoothedValues"},
            "endpointPhaseDeltaRatio": abs(float(values[-1]) - float(values[0])) / max(phase_motion_range, 1e-8),
            "maxEndpointPhaseDeltaRatio": FULL_REPETITION_PHASE_COMPLETENESS_MAX_ENDPOINT_DELTA_RATIO,
        }

    min_value = min(values)
    max_value = max(values)
    min_index = values.index(min_value)
    max_index = values.index(max_value)
    sample_count = len(values)
    edge_margin = max(1, int(round((sample_count - 1) * FULL_REPETITION_PHASE_COMPLETENESS_EDGE_MARGIN_RATIO)))
    interior_min = edge_margin <= min_index <= (sample_count - 1 - edge_margin)
    interior_max = edge_margin <= max_index <= (sample_count - 1 - edge_margin)
    endpoint_delta_ratio = abs(float(values[-1]) - float(values[0])) / max(phase_motion_range, 1e-8)
    has_return_phase = endpoint_delta_ratio <= FULL_REPETITION_PHASE_COMPLETENESS_MAX_ENDPOINT_DELTA_RATIO
    has_interior_extreme = interior_min or interior_max
    finish_at_extreme = min_index >= sample_count - 1 - edge_margin or max_index >= sample_count - 1 - edge_margin
    requires_return = observable_motion_spec_requires_return(motion_contract)
    has_complete_cycle, major_phase_sequence = has_one_or_more_major_repetition_cycles(values)
    has_single_cycle, _ = has_exactly_one_major_repetition_cycle(values)
    phase_runs = major_phase_runs(values)
    if phase_frame_map is not None:
        # Existing role/phase consumers use indices into the detected-pose
        # array, not exposure ordinals. Never silently attach an inferred
        # extremum or run boundary to a different decoded exposure.
        role_indices = [min_index, max_index]
        # A single-cycle reviewer uses only its endpoints and extremum. Internal
        # run boundaries are not pose claims and need not have pose detections.
        if not has_single_cycle:
            for phase, start, end in phase_runs:
                role_indices.extend((start, end, (max if phase == "high" else min)(
                    range(start, end + 1), key=values.__getitem__)))
        if any(phase_frame_map[index] is None for index in role_indices):
            result = empty_full_repetition_phase_completeness_metrics(
                required=True, reason="source_phase_inferred_role_identity_unresolved",
                frame_count=len(frames), movement_complexity=complexity)
            result["phaseEvidenceCoverage"] = coverage
            result["unresolvedRoleExposureOrdinals"] = sorted({
                index for index in role_indices if phase_frame_map[index] is None})
            return result
    def pose_frame_index(index):
        return index if phase_frame_map is None else phase_frame_map[index]
    # A source window only needs to contain a complete usable repetition. The
    # post-RECONSTRUCTION temporal cutter owns isolation of exactly one cycle, while the
    # final-output gate still enforces that the exported motion has one cycle.
    # Rejecting multi-rep source demos here duplicates that later responsibility
    # and prevents otherwise valid, common exercise footage from reaching it.
    body_anchor_observed = source_body_anchor_observability_passed(
        {"observableMotionMetrics": observable_motion_metrics})
    passed = has_return_phase and has_interior_extreme and has_complete_cycle and body_anchor_observed
    reason = (
        "source_pose_body_anchor_motion_unobserved"
        if not body_anchor_observed
        else "source_pose_full_repetition_phase_return_detected"
        if passed
        else "source_pose_no_complete_repetition_cycle"
        if has_return_phase and has_interior_extreme
        else "source_pose_one_way_partial_repetition_phase"
    )
    return {
        "required": True,
        "passed": passed,
        "reason": reason,
        "movementComplexity": complexity,
        "targetMotionProfile": target_motion_profile.get("profile") if target_motion_profile is not None else None,
        "observableMotionSpec": observable_spec,
        "frameCount": len(frames),
        "sampleCount": sample_count,
        "sampleFrameIndices": ([frame_indices[index] for index in range(len(frames))]
                               if phase_frame_map is not None else
                               [frame_indices[index] for index in dominant["sampleFrameIndices"]]),
        "phaseEvidenceCoverage": coverage,
        "bodyHeight": body_height,
        "dominantJoint": dominant["joint"],
        "dominantJointSelection": dominant.get("selection"),
        **({"dominantReferenceJoint": dominant["referenceJoint"]}
           if dominant.get("referenceJoint") else {}),
        "preferredJointRegion": preferred_joint_region,
        "dominantAxis": dominant["axis"],
        "dominantAxisFallback": dominant.get("axisFallback"),
        "dominantMotionRange": motion_range,
        "dominantMotionRawRange": raw_motion_range,
        "phaseMotionRange": phase_motion_range,
        "dominantMotionRangeRatio": motion_range_ratio,
        "motionResolutionMethod": "clip_noise_separation",
        "observableMotionMetrics": observable_motion_metrics,
        "phaseSignalEvidence": {key: value for key, value in signal_evidence.items() if key != "smoothedValues"},
        "startValue": float(values[0]),
        "endValue": float(values[-1]),
        "minValue": float(min_value),
        "maxValue": float(max_value),
        "minFrameIndex": pose_frame_index(min_index),
        "maxFrameIndex": pose_frame_index(max_index),
        "edgeMarginFrameCount": edge_margin,
        "endpointPhaseDeltaRatio": endpoint_delta_ratio,
        "maxEndpointPhaseDeltaRatio": FULL_REPETITION_PHASE_COMPLETENESS_MAX_ENDPOINT_DELTA_RATIO,
        "hasReturnPhase": has_return_phase,
        "hasInteriorExtreme": has_interior_extreme,
        "hasSingleMajorCycle": has_single_cycle,
        "hasCompleteMajorCycle": has_complete_cycle,
        "majorPhaseSequence": major_phase_sequence,
        "majorPhaseRuns": [
            {"phase": phase, "startFrameIndex": pose_frame_index(start),
             "endFrameIndex": pose_frame_index(end),
             "extremumFrameIndex": pose_frame_index((max if phase == "high" else min)(
                 range(start, end + 1), key=values.__getitem__))}
            for phase, start, end in phase_runs
        ],
        "finishAtExtreme": finish_at_extreme,
        "requiresReturn": requires_return,
        "interiorMin": interior_min,
        "interiorMax": interior_max,
    }
