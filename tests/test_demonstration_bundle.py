import copy
import hashlib
import json

import pytest

from exercise_motion_pkg.demonstration_bundle import (
    FORMAT, build_bundle, validate_bundle, verify_producer_receipts,
)


def _member(identifier, role, start):
    contract = {"exerciseName": "Example", "contractPolicyVersion": 1,
                "requiredDemonstrationRoles": ["left", "right"]}
    contract_sha = hashlib.sha256(json.dumps(
        contract, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    ).encode()).hexdigest()
    video = hashlib.sha256((identifier + "video").encode()).hexdigest()
    clock = hashlib.sha256((identifier + "clock").encode()).hexdigest()
    interval = [start, start + 10]
    exposures = [start, start + 4, start + 9]
    binding = {
        "sourceVideoSha256": video, "clockSha256": clock,
        "sourceIntervalHalfOpen": interval, "roleExposures": exposures,
        "contractSha256": contract_sha,
    }
    skeleton = '{"frames":[{"joints":{}}]}'
    binding.update(segmentId=identifier, role=role,
                   skeletonSha256=hashlib.sha256(skeleton.encode()).hexdigest())
    source_receipt = dict(binding)
    source_receipt["receiptSha256"] = hashlib.sha256(json.dumps(
        source_receipt, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    ).encode()).hexdigest()
    acceptance = dict(binding, status="valid")
    acceptance["receiptSha256"] = hashlib.sha256(json.dumps(
        acceptance, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    ).encode()).hexdigest()
    evidence = dict(binding, sourceReceipt=source_receipt,
                    acceptanceReceipt=acceptance)
    evidence["sourceEvidenceSha256"] = hashlib.sha256(json.dumps(
        evidence, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    ).encode()).hexdigest()
    return contract, {
        "id": identifier, "label": identifier, "role": role, "playback": "loop",
        "skeletonJson": skeleton,
        "sourceEvidence": evidence,
    }


def test_bundle_v2_round_trip_and_exact_nested_hash():
    contract, left = _member("left-segment", "left", 0)
    _, right = _member("right-segment", "right", 20)
    bundle = build_bundle(contract=contract, required_roles=["left", "right"],
                          segments=[left, right])
    assert bundle["format"] == FORMAT
    assert bundle["version"] == 2
    assert "frames" not in bundle
    assert validate_bundle(bundle) == bundle["segments"]
    assert bundle["segments"][0]["skeletonSha256"] == hashlib.sha256(
        bundle["segments"][0]["skeletonJson"].encode("utf-8")
    ).hexdigest()


def test_bundle_rejects_missing_role_duplicate_source_and_tampered_member():
    contract, left = _member("left-segment", "left", 0)
    _, right = _member("right-segment", "right", 20)
    with pytest.raises(ValueError, match="missing required roles"):
        build_bundle(contract=contract, required_roles=["left", "right"], segments=[left])
    duplicate = copy.deepcopy(right)
    duplicate["sourceEvidence"] = copy.deepcopy(left["sourceEvidence"])
    # Keep the second segment's own receipts internally consistent with its
    # role and payload, while giving it the same independently-bound interval.
    # This reaches the duplicate-source boundary rather than failing earlier
    # on receipt identity.
    evidence = duplicate["sourceEvidence"]
    for key in ("sourceReceipt", "acceptanceReceipt"):
        receipt = evidence[key]
        receipt["segmentId"] = duplicate["id"]
        receipt["role"] = duplicate["role"]
        receipt["skeletonSha256"] = hashlib.sha256(
            duplicate["skeletonJson"].encode()
        ).hexdigest()
        receipt["receiptSha256"] = hashlib.sha256(json.dumps(
            {name: value for name, value in receipt.items() if name != "receiptSha256"},
            sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
        ).encode()).hexdigest()
    evidence["segmentId"] = duplicate["id"]
    evidence["role"] = duplicate["role"]
    evidence["skeletonSha256"] = hashlib.sha256(
        duplicate["skeletonJson"].encode()
    ).hexdigest()
    evidence["sourceEvidenceSha256"] = hashlib.sha256(json.dumps(
        {key: value for key, value in evidence.items() if key != "sourceEvidenceSha256"},
        sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
    ).encode()).hexdigest()
    with pytest.raises(ValueError, match="duplicate source interval"):
        build_bundle(contract=contract, required_roles=["left", "right"],
                     segments=[left, duplicate])
    bundle = build_bundle(contract=contract, required_roles=["left", "right"],
                          segments=[left, right])
    bundle["segments"][0]["skeletonJson"] += " "
    with pytest.raises(ValueError, match="hash mismatch"):
        validate_bundle(bundle)


def test_bundle_receipts_must_bind_actual_segment_identity_and_payload():
    contract, left = _member("left-segment", "left", 0)
    _, right = _member("right-segment", "right", 20)
    right["skeletonJson"] = '{"frames":[{"joints":{"changed":true}}]}'
    with pytest.raises(ValueError, match="identity"):
        build_bundle(contract=contract, required_roles=["left", "right"],
                     segments=[left, right])


def test_bundle_rejects_self_issued_receipts_without_trusted_producer_store():
    contract, left = _member("left-segment", "left", 0)
    _, right = _member("right-segment", "right", 20)
    bundle = build_bundle(contract=contract, required_roles=["left", "right"],
                          segments=[left, right])
    intent = dict(contract, demonstrationMembers={"semantics": "performer_relative", "members": [
        {"id": "left-segment", "role": "left", "playback": "loop"},
        {"id": "right-segment", "role": "right", "playback": "loop"},
    ]})
    bundle["contract"]["sha256"] = hashlib.sha256(json.dumps(
        intent, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False).encode()).hexdigest()
    with pytest.raises(ValueError, match="trusted producer"):
        verify_producer_receipts(bundle, approved_contract=intent, producer_records=None)


def test_forged_source_clock_claim_is_not_a_verification_receipt():
    from exercise_motion_pkg.source_evidence import demonstration_member_source_identity

    video = hashlib.sha256(b"video").hexdigest()
    clock = hashlib.sha256(b"clock").hexdigest()
    with pytest.raises(ValueError, match="byte-identified"):
        demonstration_member_source_identity(
            video_sha256=video, clock_sha256=clock, interval_half_open=[4, 9],
            role_exposures=[4, 8],
            source_receipt={"frames": [{"sourceFrameIndex": 4}, {"sourceFrameIndex": 8}],
                            "videoSha256": video},
        )


def test_bundle_receipts_must_bind_actual_segment_identity_and_payload_role_mutation():
    contract, left = _member("left-segment", "left", 0)
    _, right = _member("right-segment", "right", 20)
    right["playback"] = "hold"
    right["sourceEvidence"]["acceptanceReceipt"]["playback"] = "loop"
    right["sourceEvidence"]["sourceReceipt"]["playback"] = "loop"
    source_receipt = right["sourceEvidence"]["sourceReceipt"]
    source_receipt["receiptSha256"] = hashlib.sha256(json.dumps(
        {key: value for key, value in source_receipt.items() if key != "receiptSha256"},
        sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
    ).encode()).hexdigest()
    receipt = right["sourceEvidence"]["acceptanceReceipt"]
    receipt["receiptSha256"] = hashlib.sha256(json.dumps(
        {key: value for key, value in receipt.items() if key != "receiptSha256"},
        sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
    ).encode()).hexdigest()
    evidence = right["sourceEvidence"]
    evidence["sourceEvidenceSha256"] = hashlib.sha256(json.dumps(
        {key: value for key, value in evidence.items() if key != "sourceEvidenceSha256"},
        sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
    ).encode()).hexdigest()
    with pytest.raises(ValueError, match="identity"):
        build_bundle(contract=contract, required_roles=["left", "right"],
                     segments=[left, right])

    _, right = _member("right-segment", "right", 20)
    right["sourceEvidence"]["acceptanceReceipt"]["role"] = "left"
    receipt = right["sourceEvidence"]["acceptanceReceipt"]
    receipt["receiptSha256"] = hashlib.sha256(json.dumps(
        {key: value for key, value in receipt.items() if key != "receiptSha256"},
        sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
    ).encode()).hexdigest()
    evidence = right["sourceEvidence"]
    evidence["sourceEvidenceSha256"] = hashlib.sha256(json.dumps(
        {key: value for key, value in evidence.items() if key != "sourceEvidenceSha256"},
        sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
    ).encode()).hexdigest()
    with pytest.raises(ValueError, match="identity"):
        build_bundle(contract=contract, required_roles=["left", "right"],
                     segments=[left, right])
