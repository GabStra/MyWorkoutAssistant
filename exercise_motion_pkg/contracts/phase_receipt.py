"""Interpret retained source phase, endpoint and camera evidence fields."""
from __future__ import annotations

import hashlib
import json
from typing import Any

from .measurement_values import parse_optional_int


# Canonical source landmarks now include explicit bilateral association evidence.
EXACT_SOURCE_PHASE_VALIDATION_POLICY_VERSION = 71
# Endpoint labels/return-consistency are derived evidence, separate from the
# source-phase clock. Bump when their producer semantics change so a stored
# validation computed by older endpoint logic is recomputed from the exact
# retained pose instead of being trusted or accepted.
SOURCE_POSE_ENDPOINT_EVIDENCE_POLICY_VERSION = 3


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
