"""Check bundle members against independently retained producer receipts."""
from __future__ import annotations

import hashlib
from typing import Any

from exercise_motion_pkg.contracts.demonstration_bundle import (
    FORMAT,
    VERSION,
    ROLES,
    PLAYBACK_MODES,
    SHA256,
    canonical_json_bytes,
    sha256_text,
    build_bundle,
    validate_bundle,
)


def verify_producer_receipts(
    bundle: Any, *, approved_contract: dict[str, Any],
    producer_records: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Verify members against separately retained producer records and real bytes.

    Self-digests inside the bundle are integrity checks only. The record index
    must come from the trusted producer/store boundary, never from bundle JSON.
    """
    segments = validate_bundle(bundle, approved_contract=approved_contract)
    if not isinstance(producer_records, dict):
        raise ValueError("trusted producer receipt records are required")
    expected_members = approved_contract.get("demonstrationMembers")
    if not isinstance(expected_members, dict) or expected_members.get("semantics") != "performer_relative":
        raise ValueError("approved definition has no demonstration member intent")
    expected = expected_members.get("members")
    if not isinstance(expected, list) or not expected:
        raise ValueError("approved definition has no required members")
    if len(segments) != len(expected):
        raise ValueError("bundle does not contain every approved member")
    from exercise_motion_pkg.contracts.definition_digest import _digest
    contract_sha = _digest(approved_contract)
    for spec, segment in zip(expected, segments):
        if (segment.get("id") != spec.get("id") or segment.get("role") != spec.get("role")
                or segment.get("playback") != spec.get("playback")):
            raise ValueError("bundle member differs from approved definition")
        evidence = segment.get("sourceEvidence")
        key = evidence.get("producerRecordId") if isinstance(evidence, dict) else None
        record = producer_records.get(key) if isinstance(key, str) else None
        if not isinstance(record, dict) or record.get("trust") != "producer":
            raise ValueError("member lacks independently retained producer record")
        source = record.get("sourceReceipt")
        final = record.get("acceptanceReceipt")
        if (not isinstance(source, dict) or not isinstance(final, dict)
                or source.get("stage") != "source_gate"
                or final.get("stage") != "final_gate"
                or final.get("sourceReceiptSha256") != hashlib.sha256(
                    canonical_json_bytes(source)).hexdigest()
                or source.get("intentSha256") != contract_sha
                or source.get("memberId") != spec["id"]
                or source.get("role") != spec["role"]
                or source.get("playback") != spec["playback"]
                or final.get("memberId") != spec["id"]
                or final.get("role") != spec["role"]
                or final.get("playback") != spec["playback"]
                or final.get("skeletonSha256") != sha256_text(segment["skeletonJson"])
                or final.get("validationPassed") is not True
                or final.get("renderPassed") is not True
                or source.get("sourceVideoSha256") != evidence.get("sourceVideoSha256")
                or source.get("clockSha256") != evidence.get("clockSha256")
                or source.get("intervalHalfOpen") != evidence.get("sourceIntervalHalfOpen")
                or source.get("roleExposures") != evidence.get("roleExposures")
                or final.get("policyVersion") is None
                or final.get("rendererIdentity") is None
                or source.get("sourceVideoSha256") == final.get("sourceVideoSha256") and
                   source.get("intervalHalfOpen") != final.get("sourceIntervalHalfOpen")):
            raise ValueError("producer receipts do not verify member lineage and final artifact")
    return segments
