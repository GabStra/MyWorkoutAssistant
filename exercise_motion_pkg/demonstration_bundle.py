"""Versioned multi-segment demonstration bundles.

The producer accepts only independently receipt-backed members. This module
validates wire integrity and role coverage; it does not certify movement quality.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any


FORMAT = "wear_movement_bundle_json_v2"
VERSION = 2
ROLES = frozenset({"primary", "left", "right", "alternating", "other"})
PLAYBACK_MODES = frozenset({"loop", "once", "hold"})
SHA256 = re.compile(r"^[0-9a-f]{64}$")


def canonical_json_bytes(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def build_bundle(
    *, contract: dict[str, Any], required_roles: list[str],
    segments: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build after verifying each member's source and acceptance receipts."""
    contract_sha = hashlib.sha256(canonical_json_bytes(contract)).hexdigest()
    seen_ids: set[str] = set()
    seen_source_intervals: set[tuple[str, str, int, int]] = set()
    normalized: list[dict[str, Any]] = []
    for segment in segments:
        if not isinstance(segment, dict):
            raise ValueError("segment must be an object")
        segment_id, label, role = (segment.get(key) for key in ("id", "label", "role"))
        playback = segment.get("playback")
        if not all(isinstance(value, str) and value.strip()
                   for value in (segment_id, label, role)):
            raise ValueError("segment id, label and role are required")
        if segment_id in seen_ids:
            raise ValueError("duplicate segment id")
        seen_ids.add(segment_id)
        if role not in ROLES or playback not in PLAYBACK_MODES:
            raise ValueError("unsupported segment role or playback mode")
        payload = segment.get("skeletonJson")
        source = segment.get("sourceEvidence")
        if not isinstance(payload, str) or not isinstance(source, dict):
            raise ValueError("segment skeletonJson and sourceEvidence are required")
        try:
            parsed = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise ValueError("segment skeletonJson is not valid JSON") from exc
        if not isinstance(parsed, dict) or not isinstance(parsed.get("frames"), list) or not parsed["frames"]:
            raise ValueError("segment skeleton payload needs nonempty frames")
        source_sha, clock_sha = source.get("sourceVideoSha256"), source.get("clockSha256")
        interval = source.get("sourceIntervalHalfOpen")
        exposures = source.get("roleExposures")
        source_receipt, acceptance_receipt = source.get("sourceReceipt"), source.get("acceptanceReceipt")
        if (not isinstance(source_sha, str) or not SHA256.fullmatch(source_sha)
                or not isinstance(clock_sha, str) or not SHA256.fullmatch(clock_sha)
                or not isinstance(interval, list) or len(interval) != 2
                or any(type(v) is not int for v in interval) or interval[0] < 0
                or interval[1] <= interval[0]
                or not isinstance(exposures, list) or not exposures
                or any(type(v) is not int or v < interval[0] or v >= interval[1] for v in exposures)
                or len(set(exposures)) != len(exposures)
                or not isinstance(source_receipt, dict) or not isinstance(acceptance_receipt, dict)):
            raise ValueError("member source evidence or receipts are incomplete")
        for receipt in (source_receipt, acceptance_receipt):
            receipt_hash = receipt.get("receiptSha256")
            receipt_body = {key: value for key, value in receipt.items() if key != "receiptSha256"}
            if (not isinstance(receipt_hash, str) or not SHA256.fullmatch(receipt_hash)
                    or hashlib.sha256(canonical_json_bytes(receipt_body)).hexdigest() != receipt_hash):
                raise ValueError("member receipt digest is missing or invalid")
        if (source_receipt.get("sourceVideoSha256") != source_sha
                or source_receipt.get("clockSha256") != clock_sha
                or source_receipt.get("sourceIntervalHalfOpen") != interval
                or acceptance_receipt.get("status") != "valid"
                or acceptance_receipt.get("sourceVideoSha256") != source_sha
                or acceptance_receipt.get("clockSha256") != clock_sha
                or acceptance_receipt.get("sourceIntervalHalfOpen") != interval
                or acceptance_receipt.get("roleExposures") != exposures
                or source_receipt.get("segmentId") != segment_id
                or acceptance_receipt.get("segmentId") != segment_id
                or source_receipt.get("role") != role
                or acceptance_receipt.get("role") != role
                or source_receipt.get("playback", playback) != playback
                or acceptance_receipt.get("playback", playback) != playback
                or source_receipt.get("skeletonSha256") != sha256_text(payload)
                or acceptance_receipt.get("skeletonSha256") != sha256_text(payload)
                or source.get("contractSha256") != contract_sha
                or source_receipt.get("contractSha256") != contract_sha
                or acceptance_receipt.get("contractSha256") != contract_sha):
            raise ValueError("member receipt identity does not match bundle source or contract")
        if (source_receipt.get("roleExposures") != exposures
                or source_receipt.get("segmentId") != segment_id
                or acceptance_receipt.get("segmentId") != segment_id
                or source_receipt.get("role") != role
                or acceptance_receipt.get("role") != role
                or source_receipt.get("skeletonSha256") != sha256_text(payload)
                or acceptance_receipt.get("skeletonSha256") != sha256_text(payload)):
            raise ValueError("member receipt identity does not match bundle source or contract")
        interval_key = (source_sha, clock_sha, interval[0], interval[1])
        if interval_key in seen_source_intervals:
            raise ValueError("duplicate source interval cannot substantiate multiple members")
        seen_source_intervals.add(interval_key)
        source_digest = source.get("sourceEvidenceSha256")
        source_body = {key: value for key, value in source.items() if key != "sourceEvidenceSha256"}
        if (not isinstance(source_digest, str) or not SHA256.fullmatch(source_digest)
                or hashlib.sha256(canonical_json_bytes(source_body)).hexdigest() != source_digest):
            raise ValueError("member source evidence digest is missing or invalid")
        normalized.append({
            "id": segment_id, "label": label, "role": role, "playback": playback,
            "skeletonJson": payload, "skeletonSha256": sha256_text(payload),
            "sourceEvidence": source,
        })
    if not normalized:
        raise ValueError("bundle must contain at least one segment")
    if (not isinstance(required_roles, list) or not required_roles
            or any(role not in ROLES for role in required_roles)):
        raise ValueError("approved required roles must be explicit")
    missing = set(required_roles) - {segment["role"] for segment in normalized}
    if missing:
        raise ValueError(f"bundle missing required roles: {', '.join(sorted(missing))}")
    return {
        "format": FORMAT, "version": VERSION,
        "contract": {"sha256": contract_sha, "policyVersion": contract.get("contractPolicyVersion")},
        "requiredRoles": list(dict.fromkeys(required_roles)),
        "segments": normalized,
    }


def validate_bundle(bundle: Any, *, approved_contract: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Validate bundle wire integrity and return ordered members."""
    if (not isinstance(bundle, dict) or bundle.get("format") != FORMAT
            or bundle.get("version") != VERSION or "frames" in bundle):
        raise ValueError("not a wear movement bundle v2 payload")
    contract, roles, segments = bundle.get("contract"), bundle.get("requiredRoles"), bundle.get("segments")
    if (not isinstance(contract, dict) or not isinstance(contract.get("sha256"), str)
            or not SHA256.fullmatch(contract["sha256"])
            or not isinstance(roles, list) or not isinstance(segments, list) or not segments):
        raise ValueError("bundle contract, required roles, or segments are malformed")
    ids: set[str] = set()
    for item in segments:
        if not isinstance(item, dict):
            raise ValueError("segment must be an object")
        if item.get("id") in ids:
            raise ValueError("duplicate segment id")
        ids.add(item.get("id"))
        if item.get("role") not in ROLES or item.get("playback") not in PLAYBACK_MODES:
            raise ValueError("unsupported segment role or playback mode")
        payload = item.get("skeletonJson")
        if (not isinstance(payload, str) or item.get("skeletonSha256") != sha256_text(payload)):
            raise ValueError("segment skeleton hash mismatch")
        try:
            parsed = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise ValueError("segment skeletonJson is not valid JSON") from exc
        if not isinstance(parsed, dict) or not isinstance(parsed.get("frames"), list) or not parsed["frames"]:
            raise ValueError("segment skeleton payload needs nonempty frames")
    if set(roles) - {item["role"] for item in segments}:
        raise ValueError("bundle is missing a required role")
    if approved_contract is not None:
        expected = hashlib.sha256(canonical_json_bytes(approved_contract)).hexdigest()
        if contract["sha256"] != expected:
            raise ValueError("bundle parent contract identity mismatch")
    return segments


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
    from .definition_review import _digest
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
