"""Bind selected source intervals to parent clocks and exact phase evidence."""
from __future__ import annotations

import copy
import hashlib
import json
import math
from exercise_motion_pkg.artifact_state import (
    BOUNDED_MOVEMENT_SELECTION, CYCLE_SELECTION, FULL_CLIP_BAKE, baked_payload_identity,
    bounded_movement_selection_evidence,
)
from exercise_motion_pkg.reconstruction_compat import loads_reconstruction_metadata
from .discovery_contract import exercise_motion_contract_prompt_identity_matches
from pathlib import Path
from typing import Any
from .source_pose_metrics import file_sha256, parse_optional_float


# Canonical source landmarks now include explicit bilateral association evidence.
EXACT_SOURCE_PHASE_VALIDATION_POLICY_VERSION = 71
# Endpoint labels/return-consistency are derived evidence, separate from the
# source-phase clock. Bump when their producer semantics change so a stored
# validation computed by older endpoint logic is recomputed from the exact
# retained pose instead of being trusted or accepted.
SOURCE_POSE_ENDPOINT_EVIDENCE_POLICY_VERSION = 3


def parse_optional_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        try:
            parsed = float(value.strip())
        except ValueError:
            return None
        if math.isfinite(parsed) and parsed.is_integer():
            return int(parsed)
    return None


def canonical_json_text(value: Any) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str
    )


def exact_phase_authority_sha256(metrics: dict[str, Any]) -> str:
    """Hash verified phase facts, excluding operational cache/promotion metadata."""
    stable = dict(metrics)
    stable.pop("sourceVideoPath", None)
    stable.pop("sourcePoseReferencePath", None)
    stable.pop("cacheStatus", None)
    stable.pop("sourcePoseReferencePromoted", None)
    return hashlib.sha256(canonical_json_text(stable).encode("utf-8")).hexdigest()


RETAINED_SOURCE_MAPPING_IDENTITY_KEYS = (
    "selectedSegmentSha256",
    "parentSourceSha256",
    "selectedFrameClockReceiptSha256",
    "sourcePosePayloadSha256",
)


def _retained_source_mapping(
    payload: dict[str, Any],
) -> tuple[dict[str, Any] | None, str | None]:
    """Return the payload's verified selected-segment mapping, or a fail-closed reason."""
    camera_reference = payload.get("sourcePoseCameraReference")
    if not isinstance(camera_reference, dict):
        return None, "retained_source_camera_reference_missing"
    camera = camera_reference.get("camera")
    mapping = camera_reference.get("sourceTimelineMapping")
    if not isinstance(camera, dict) or not isinstance(mapping, dict):
        return None, "retained_source_timeline_mapping_missing"
    frames = payload.get("frames")
    frame_count = len(frames) if isinstance(frames, list) else 0
    if (
        mapping.get("schemaVersion") != 1
        or mapping.get("verified") is not True
        or mapping.get("mappingKind") != "selected_segment_to_parent_source"
    ):
        return None, "retained_source_timeline_mapping_unverified"
    if (
        type(mapping.get("selectedFrameCount")) is not int
        or mapping["selectedFrameCount"] != frame_count
    ):
        return None, "retained_source_frame_count_mismatch"
    lineage = mapping.get("selectedFrameLineage")
    if not isinstance(lineage, list) or len(lineage) != frame_count:
        return None, "retained_source_frame_lineage_mismatch"
    if camera.get("available") is not True:
        return None, "retained_source_camera_reference_unavailable"
    identity = camera.get("sourceTimelineMappingIdentity")
    if not isinstance(identity, dict):
        return None, "retained_source_mapping_identity_missing"
    for key in RETAINED_SOURCE_MAPPING_IDENTITY_KEYS:
        value = mapping.get(key)
        if (
            not isinstance(value, str)
            or len(value) != 64
            or identity.get(key) != value
        ):
            return None, "retained_source_mapping_identity_mismatch"
    return mapping, None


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
    from .pose_fidelity import _canonical_source_pose_timeline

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


def source_pose_endpoint_evidence_policy_version(metrics: dict[str, Any] | None) -> int | None:
    return parse_optional_int(
        metrics.get("sourcePoseEndpointEvidencePolicyVersion")
        if isinstance(metrics, dict)
        else None
    )


def exact_source_endpoint_mismatch_is_hard_reject(validation: dict[str, Any]) -> bool:
    """Reject unresolved endpoint contradictions in an exact source cut.

    Endpoint validation already reconciles noisy labels when the measured
    return endpoints are consistent. A remaining mismatch therefore cannot be
    overridden by an unrelated scalar track that happens to form a cycle.
    """
    endpoint_validation = validation.get("sourcePoseEndpointContractValidation")
    return bool(
        isinstance(endpoint_validation, dict)
        and endpoint_validation.get("available")
        and not endpoint_validation.get("passed", True)
    )


def _action_evidence_rejections(validation):
    return [evidence.get("reason") or "source_action_unconfirmed"
            for key in ("elbowCycleEvidence", "sharedHoldEvidence")
            if isinstance(evidence := validation.get(key), dict)
            and evidence.get("required") and evidence.get("passed") is not True]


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


def source_body_anchor_observability_passed(validation: dict[str, Any]) -> bool:
    """An unrelated joint cycle cannot establish required body-to-anchor motion."""
    for key in ("observableMotionMetrics", "targetMotionObservabilityMetrics"):
        metrics = validation.get(key)
        if (isinstance(metrics, dict) and metrics.get("required")
                and (metrics.get("observableMotionSpec") or {}).get("motionPattern")
                in {"body_toward_anchor", "body_away_from_anchor"}
                and not metrics.get("passed")):
            return False
    return True


def exact_camera_rejection_reasons(validation):
    proof = validation.get("staticCameraProof")
    if proof is None and "validationPolicyVersion" not in validation:
        return []  # Phase-only diagnostics, not a materialized video validation.
    if isinstance(proof, dict) and proof.get("passed") is True:
        return []
    return list((proof or {}).get("rejectionReasons") or ["source_scene_camera_unverified"])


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


def _materialized_source_interval(
    movement_payload: dict[str, Any],
    *,
    interval_type: str,
) -> dict[str, Any] | None:
    loop = movement_payload.get("loop")
    frames = movement_payload.get("frames")
    if not isinstance(loop, dict) or not isinstance(frames, list) or not frames:
        return None
    source_frames = [
        frame
        for frame in frames
        if isinstance(frame, dict) and not bool(frame.get("syntheticLoopBridge"))
    ]
    if not source_frames:
        return None
    first = source_frames[0]
    last = source_frames[-1]
    start_frame = loop.get("sourceStartFrame", first.get("sourceFrameIndex"))
    end_frame = loop.get("sourceEndFrame", last.get("sourceFrameIndex"))
    start_time = loop.get("sourceStartTimeSec", first.get("sourceTimeSec"))
    end_time = loop.get("sourceEndTimeSec", last.get("sourceTimeSec"))
    if (
        type(start_frame) is not int
        or type(end_frame) is not int
        or not isinstance(start_time, (int, float))
        or isinstance(start_time, bool)
        or not isinstance(end_time, (int, float))
        or isinstance(end_time, bool)
        or not math.isfinite(float(start_time))
        or not math.isfinite(float(end_time))
        or end_frame <= start_frame
        or float(end_time) <= float(start_time)
    ):
        return None
    return {
        "type": interval_type,
        "startFrame": start_frame,
        "endFrame": end_frame,
        "startTimeSec": float(start_time),
        "endTimeSec": float(end_time),
        "durationSec": float(end_time) - float(start_time),
    }


def _interval_is_within_parent(
    interval: dict[str, Any],
    parent_interval: dict[str, Any],
) -> bool:
    return (
        type(interval.get("startFrame")) is int
        and type(interval.get("endFrame")) is int
        and type(parent_interval.get("startFrame")) is int
        and type(parent_interval.get("endFrame")) is int
        and interval["startFrame"] >= parent_interval["startFrame"]
        and interval["endFrame"] <= parent_interval["endFrame"]
        and float(interval["startTimeSec"]) >= float(parent_interval["startTimeSec"]) - 1e-6
        and float(interval["endTimeSec"]) <= float(parent_interval["endTimeSec"]) + 1e-6
    )


def selection_evidence_for_materialized_interval(
    *,
    parent_selection_evidence: dict[str, Any],
    movement_payload: dict[str, Any],
    selection_class: str,
    parent_interval: dict[str, Any] | None = None,
    source_parent_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Rebind fitted frame provenance to its validated source selection."""
    if selection_class not in {
        FULL_CLIP_BAKE,
        CYCLE_SELECTION,
        BOUNDED_MOVEMENT_SELECTION,
    }:
        return {}
    if selection_class in {FULL_CLIP_BAKE, CYCLE_SELECTION}:
        parent_selection = parent_selection_evidence.get("cycleSelection")
        full_clip_identity = parent_selection_evidence.get("fullClipBake")
        if not isinstance(full_clip_identity, dict):
            return {}
        if selection_class == FULL_CLIP_BAKE:
            if not isinstance(source_parent_payload, dict):
                return {}
            if baked_payload_identity(source_parent_payload) != full_clip_identity:
                return {}
            parent_interval = parent_interval or _materialized_source_interval(
                source_parent_payload,
                interval_type="full_clip_bake",
            )
        else:
            parent_interval = parent_interval or (
                parent_selection.get("interval")
                if isinstance(parent_selection, dict)
                else None
            )
        loop = movement_payload.get("loop")
        if not isinstance(loop, dict) or loop.get("enabled") is not True:
            return {}
    else:
        parent_selection = parent_selection_evidence.get("boundedMovementSelection")
        parent_interval = parent_interval or (
            parent_selection.get("interval")
            if isinstance(parent_selection, dict)
            else None
        )
        loop = movement_payload.get("loop")
        if not isinstance(loop, dict) or loop.get("enabled") is not False:
            return {}

    if not isinstance(parent_interval, dict):
        return {}
    if (selection_class in {FULL_CLIP_BAKE, CYCLE_SELECTION}
            and isinstance(source_parent_payload, dict)):
        from .artifact_state import cycle_selection_evidence
        if baked_payload_identity(source_parent_payload) != full_clip_identity:
            return {}
        parent_frames = [frame for frame in source_parent_payload.get("frames", [])
                         if not frame.get("syntheticLoopBridge")]
        child_frames = [frame for frame in movement_payload.get("frames", [])
                        if not frame.get("syntheticLoopBridge")]
        if not parent_frames or not child_frames:
            return {}
        native_interval = _materialized_source_interval(
            movement_payload, interval_type="selected_source_interval")
        def same_source_sample(parent, child):
            return (
                type(parent.get("sourceFrameIndex")) is int
                and type(child.get("sourceFrameIndex")) is int
                and parent.get("sourceFrameIndex") == child.get("sourceFrameIndex")
                and isinstance(parent.get("sourceTimeSec"), (int, float))
                and isinstance(child.get("sourceTimeSec"), (int, float))
                and abs(parent["sourceTimeSec"] - child["sourceTimeSec"]) <= 1e-6
                and (child.get("inferenceFrameIndex") is None
                     or parent.get("inferenceFrameIndex") == child["inferenceFrameIndex"]))

        matches = [start for start in range(len(parent_frames) - len(child_frames) + 1)
                   if all(same_source_sample(parent, child) for parent, child in zip(
                       parent_frames[start:start + len(child_frames)], child_frames))]
        if len(matches) != 1:
            return {}
        first, last = matches[0], matches[0] + len(child_frames) - 1
        if last <= first:
            return {}
        if (native_interval is None
                or native_interval["startFrame"] != child_frames[0].get("sourceFrameIndex")
                or native_interval["endFrame"] != child_frames[-1].get("sourceFrameIndex")
                or abs(native_interval["startTimeSec"] - child_frames[0].get("sourceTimeSec", float('inf'))) > 1e-6
                or abs(native_interval["endTimeSec"] - child_frames[-1].get("sourceTimeSec", float('inf'))) > 1e-6):
            return {}

        local_interval = {
            "type": "controlled_fit_cycle" if selection_class == FULL_CLIP_BAKE
                    else str(parent_interval.get("type") or "selected_source_interval"),
            "startFrame": first, "endFrame": last,
            "startTimeSec": float(parent_frames[first]["timeSec"]),
            "endTimeSec": float(parent_frames[last]["timeSec"]),
            "durationSec": float(parent_frames[last]["timeSec"] - parent_frames[first]["timeSec"]),
        }
        if (selection_class == CYCLE_SELECTION
                and not _interval_is_within_parent(local_interval, parent_interval)):
            return {}
        return cycle_selection_evidence(source_parent_payload, local_interval)
    selected_interval = _materialized_source_interval(
        movement_payload,
        interval_type=(
            "controlled_fit_cycle"
            if selection_class == FULL_CLIP_BAKE
            else str(parent_interval.get("type") or "selected_source_interval")
        ),
    )
    if selected_interval is None or not _interval_is_within_parent(
        selected_interval,
        parent_interval,
    ):
        return {}

    if selection_class in {FULL_CLIP_BAKE, CYCLE_SELECTION}:
        selection_payload = {
            "fullClipContentSha256": full_clip_identity.get("contentSha256"),
            "interval": selected_interval,
        }
        selection_id = hashlib.sha256(
            json.dumps(
                selection_payload,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            ).encode("utf-8")
        ).hexdigest()
        return {
            "fullClipBake": copy.deepcopy(full_clip_identity),
            "cycleSelection": {
                "selectionId": selection_id,
                "interval": selected_interval,
            },
        }

    if not isinstance(source_parent_payload, dict):
        return {}
    return {
        "boundedMovementSelection": bounded_movement_selection_evidence(
            selected_interval,
            source_parent_payload=source_parent_payload,
        )
    }


def attach_materialized_source_interval(
    movement_payload: dict[str, Any],
    selection_evidence: dict[str, Any],
    *,
    selection_class: str,
) -> bool:
    """Keep source-frame bounds alongside any fit-local loop bounds."""
    selection_key = (
        "cycleSelection"
        if selection_class == CYCLE_SELECTION
        else "boundedMovementSelection"
        if selection_class == BOUNDED_MOVEMENT_SELECTION
        else None
    )
    selection = (
        selection_evidence.get(selection_key)
        if selection_key is not None
        else None
    )
    interval = selection.get("sourceInterval", selection.get("interval")) if isinstance(selection, dict) else None
    loop = movement_payload.get("loop")
    if not isinstance(interval, dict) or not isinstance(loop, dict):
        return False
    fit_report = movement_payload.get("controlledMotionFit")
    immutable_fit = isinstance(fit_report, dict) and (
        fit_report.get("validationOnly") is True
        or "immutableValidationBinding" in fit_report
    )
    fit_pose_digest = None
    fit_source_evidence_digest = None
    if not immutable_fit and isinstance(fit_report, dict) and fit_report.get("applied") is True:
        from .sequence_geometry import pose_digest
        from .fit_identity import controlled_motion_fit_source_evidence_digest

        fit_pose_digest = pose_digest(movement_payload)
        fit_source_evidence_digest = controlled_motion_fit_source_evidence_digest(movement_payload)
    loop.update({
        "sourceStartFrame": interval.get("startFrame"),
        "sourceEndFrame": interval.get("endFrame"),
        "sourceStartTimeSec": interval.get("startTimeSec"),
        "sourceEndTimeSec": interval.get("endTimeSec"),
    })
    if immutable_fit:
        from .fit_identity import invalidate_changed_controlled_motion_receipt

        checked = invalidate_changed_controlled_motion_receipt(movement_payload)
        movement_payload["controlledMotionFit"] = checked["controlledMotionFit"]
        return True
    if (
        isinstance(fit_report, dict)
        and fit_report.get("applied") is True
        and fit_report.get("outputPoseDigest") == fit_pose_digest
    ):
        # These source bounds bind the selected lineage; they do not alter the
        # fitted frames or the fit-local loop. Keep the pose digest current so
        # valid selected artifacts remain reusable by downstream gates.
        fit_report["outputPoseDigest"] = pose_digest(movement_payload)
    if (
        isinstance(fit_report, dict)
        and fit_report.get("applied") is True
        and fit_report.get("fitSourceEvidenceDigest") == fit_source_evidence_digest
    ):
        from .fit_identity import controlled_motion_fit_source_evidence_digest

        fit_report["fitSourceEvidenceDigest"] = controlled_motion_fit_source_evidence_digest(
            movement_payload
        )
    return True
