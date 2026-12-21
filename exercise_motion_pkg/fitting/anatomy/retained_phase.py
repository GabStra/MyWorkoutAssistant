"""Bind retained phase evidence to the exact pose, camera clock and selected cut."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

from ...contracts.exercise_definition import exercise_motion_contract_prompt_identity_matches
from ...contracts.measurement_values import parse_optional_float, parse_optional_int
from ...contracts.phase_receipt import (
    EXACT_SOURCE_PHASE_VALIDATION_POLICY_VERSION, SOURCE_POSE_ENDPOINT_EVIDENCE_POLICY_VERSION,
    _action_evidence_rejections, _retained_source_mapping, exact_camera_rejection_reasons,
    exact_source_endpoint_mismatch_is_hard_reject, source_body_anchor_observability_passed,
    source_pose_endpoint_evidence_policy_version,
)
from ...contracts.reconstruction_metadata import loads_reconstruction_metadata
from .pose_reference import file_sha256


def _retained_source_clock(
    mapping: dict[str, Any],
) -> tuple[Path | None, dict[str, Any] | None, str | None]:
    """Re-read the retained selected-segment clock and verify its exact bytes."""
    path_value = mapping.get("selectedFrameClockReceiptPath")
    if not isinstance(path_value, str) or not path_value.strip():
        return None, None, "retained_source_clock_path_missing"
    path = Path(path_value).expanduser()
    try:
        raw = path.read_bytes()
        clock = json.loads(raw)
    except (OSError, json.JSONDecodeError):
        return None, None, "retained_source_clock_unreadable"
    if not isinstance(clock, dict):
        return None, None, "retained_source_clock_invalid"
    if hashlib.sha256(raw).hexdigest().casefold() != str(
        mapping.get("selectedFrameClockReceiptSha256") or ""
    ).casefold():
        return None, None, "retained_source_clock_hash_mismatch"
    selected_sha = str(mapping.get("selectedSegmentSha256") or "").casefold()
    if str(clock.get("outputVideoSha256") or "").casefold() != selected_sha:
        return None, None, "retained_source_clock_names_different_segment"
    if clock.get("outputFrameCount") != mapping.get("selectedFrameCount"):
        return None, None, "retained_source_clock_frame_count_mismatch"
    return path, clock, None


def verified_full_cut_source_phase(payload, source_pose, contract):
    """Revalidate the selected-cut phase without altering the camera-bound pose.

    The validated scalar phase can depend on live association authority which
    cannot be serialized with the pose. Reuse it only for the identical full
    exposure interval, never for a crop or as semantic/source clearance.
    """
    from ...contracts.pose_timeline import _canonical_source_pose_timeline

    if not isinstance(contract, dict) or contract != payload.get("exerciseMotionContract"):
        return None
    mapping, _ = _retained_source_mapping(payload)
    if mapping is None:
        return None
    authority = payload.get("preReconstructionSourceIntervalAuthority") or {}
    if (authority.get("authoritative") is True
            and authority.get("selectedSegmentSha256") != mapping["selectedSegmentSha256"]):
        return None
    _, clock, _ = _retained_source_clock(mapping)
    if clock is None:
        return None
    try:
        for frame, lineage, row in zip(
                payload["frames"], mapping["selectedFrameLineage"], clock["frames"], strict=True):
            time = parse_optional_float(frame.get("sourceTimeSec"))
            if (frame.get("syntheticLoopBridge") or time is None or not math.isfinite(time)
                    or frame.get("sourceFrameIndex") != row["sourceFrameIndex"]
                    or lineage["parentSourceFrameIndex"] != row["sourceFrameIndex"]
                    or abs(time - row["sourceTimeSec"]) > 1e-6
                    or abs(lineage["parentSourceTimeSec"] - row["sourceTimeSec"]) > 1e-6):
                return None
        selection_bytes = Path(mapping["selectionReceiptPath"]).read_bytes()
        if hashlib.sha256(selection_bytes).hexdigest() != mapping["selectionReceiptSha256"]:
            return None
        selection = loads_reconstruction_metadata(selection_bytes)
        metrics = selection["exactSourcePhaseValidation"]
        video_sha = mapping["selectedSegmentSha256"]
        if (selection.get("selectedSegmentSha256") != video_sha
                or not exercise_motion_contract_prompt_identity_matches(
                    selection.get("exerciseMotionContract"), contract)
                or metrics.get("sourceVideoSha256") != video_sha
                or file_sha256(Path(selection["selectedSegmentPath"])) != video_sha
                or metrics.get("validationPolicyVersion") != EXACT_SOURCE_PHASE_VALIDATION_POLICY_VERSION
                or source_pose_endpoint_evidence_policy_version(metrics)
                    != SOURCE_POSE_ENDPOINT_EVIDENCE_POLICY_VERSION
                or any(metrics.get(key) is not True for key in
                       ("required", "passed", "hasSingleMajorCycle", "hasCompleteMajorCycle", "hasReturnPhase"))
                or not exact_source_validation_effectively_passed(metrics)):
            return None
        validated_pose_digest = metrics.get("sourcePoseReferenceSha256")
        if (not validated_pose_digest
                or validated_pose_digest != mapping.get("sourcePoseReferenceSha256")
                or file_sha256(Path(mapping["sourcePoseReferencePath"])) != validated_pose_digest):
            return None
        _, error = _canonical_source_pose_timeline(source_pose, payload)
        if error is not None:
            return None
    except (OSError, KeyError, TypeError, ValueError):
        return None
    return metrics


def source_pose_audit_uncertainty_is_verified_and_masked(
    validation: dict[str, Any],
) -> bool:
    """Accept local pose uncertainty only when the exact cleaned pose is bound.

    The audit producer removes unknown joints from each frame and retains their
    original values in the audit record. A content digest binds that cleaning
    result to the phase metrics; the source video hash alone is not sufficient.
    """
    audit = validation.get("sourcePoseEvidenceAudit")
    reference_path_value = validation.get("sourcePoseReferencePath")
    reference_digest = str(validation.get("sourcePoseReferenceSha256") or "").casefold()
    expected_video_sha = str(validation.get("sourceVideoSha256") or "").casefold()
    if (
        not isinstance(audit, dict)
        or audit.get("unresolved") is not True
        or audit.get("policyVersion") != 1
        or not isinstance(audit.get("events"), list)
        or not audit["events"]
        or not isinstance(reference_path_value, str)
        or not reference_path_value.strip()
        or len(reference_digest) != 64
        or len(expected_video_sha) != 64
    ):
        return False
    try:
        reference_path = Path(reference_path_value).expanduser()
        reference_bytes = reference_path.read_bytes()
        if hashlib.sha256(reference_bytes).hexdigest() != reference_digest:
            return False
        reference = loads_reconstruction_metadata(reference_bytes.decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, TypeError):
        return False
    if (
        not isinstance(reference, dict)
        or str(reference.get("sourceVideoSha256") or "").casefold() != expected_video_sha
    ):
        return False
    pose = reference.get("pose")
    if not isinstance(pose, dict) or pose.get("sourcePoseEvidenceAudit") != audit:
        return False
    frames = pose.get("frames")
    if not isinstance(frames, list) or not frames:
        return False
    # Sampling can request more exposures than produced usable pose rows.
    expected_count = parse_optional_int(validation.get("poseSampleCount"))
    if expected_count is None:
        expected_count = parse_optional_int(validation.get(
            "sampleCount", validation.get("sourcePoseSampleCount", validation.get("frameCount")),
        ))
    if expected_count is not None and expected_count != len(frames):
        return False
    saw_unknown = False
    for event in audit["events"]:
        if (
            not isinstance(event, dict)
            or event.get("reason") != "unilateral_limb_association_collapse"
        ):
            return False
        frame_index = event.get("frameIndex")
        if (
            not isinstance(frame_index, int)
            or isinstance(frame_index, bool)
            or not 0 <= frame_index < len(frames)
        ):
            return False
        frame = frames[frame_index]
        if not isinstance(frame, dict):
            return False
        event_time = parse_optional_float(event.get("sourceTimeSec"))
        frame_time = parse_optional_float(frame.get("sourceTimeSec"))
        if event_time is None or frame_time is None or abs(event_time - frame_time) > 1e-6:
            return False
        event_joints = event.get("joints")
        joints = frame.get("joints")
        if (
            not isinstance(event_joints, list)
            or not event_joints
            or any(not isinstance(name, str) or not name for name in event_joints)
            or not isinstance(joints, dict)
        ):
            return False
        status = event.get("status")
        if status == "unknown":
            saw_unknown = True
            if any(name in joints for name in event_joints):
                return False
        elif status == "recovered":
            if any(name not in joints for name in event_joints):
                return False
        else:
            return False
    return saw_unknown


def exact_source_validation_effectively_passed(validation: dict[str, Any]) -> bool:
    if exact_camera_rejection_reasons(validation) or _action_evidence_rejections(validation):
        return False
    if validation.get("required") and not validation.get("passed"):
        return False
    if not source_body_anchor_observability_passed(validation):
        return False
    for key in ("observableMotionMetrics", "targetMotionObservabilityMetrics"):
        metrics = validation.get(key)
        if (isinstance(metrics, dict) and metrics.get("required")
                and not metrics.get("passed")):
            return False
    if not validation.get("requiredRegionObservations", {}).get("passed", True):
        return False
    support_readiness = validation.get("sourceBodySupportReadiness")
    if (isinstance(support_readiness, dict)
            and support_readiness.get("required") is True
            and support_readiness.get("ready") is False):
        return False
    source_pose_audit = validation.get("sourcePoseEvidenceAudit")
    if (
        isinstance(source_pose_audit, dict)
        and source_pose_audit.get("unresolved") is True
        and not source_pose_audit_uncertainty_is_verified_and_masked(validation)
    ):
        return False
    phase_passed = bool(validation.get("passed", True)) or bool(
        validation.get("poseFailureOverriddenByVlm")
    )
    return phase_passed and not exact_source_endpoint_mismatch_is_hard_reject(validation)
