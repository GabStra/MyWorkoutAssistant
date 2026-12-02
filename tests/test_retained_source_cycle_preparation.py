import hashlib
import json

import pytest

from exercise_motion_pkg import bake_and_rank

FPS = 8.0
FRAME_COUNT = 8
IDENTITY_KEYS = (
    "selectedSegmentSha256",
    "parentSourceSha256",
    "selectedFrameClockReceiptSha256",
    "sourcePosePayloadSha256",
)


def _sha256(value):
    return hashlib.sha256(value).hexdigest()


def _canonical_sha256(value):
    return _sha256(json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8"))


def _write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    return path


def _contract():
    return {
        "exerciseName": "Retained Test",
        "completionMode": "return_to_start",
        "requiresReturnToStart": True,
        "movementType": "cyclic",
    }


def _payload(tmp_path, *, endpoint_passed=True):
    segment_path = tmp_path / "input" / "selected_segment.mp4"
    segment_path.parent.mkdir(parents=True, exist_ok=True)
    segment_path.write_bytes(b"retained-selected-segment")
    segment_sha = _sha256(segment_path.read_bytes())

    pose = {
        "jointNames": ["pelvis"],
        "rootJoint": "pelvis",
        "frames": [
            {"sourceTimeSec": index / FPS, "joints": {"pelvis": [0.0, 0.0, 0.0]}}
            for index in range(FRAME_COUNT)
        ],
    }
    pose_path = tmp_path / "segment_detection" / "exact_source_pose_reference.json"
    _write_json(pose_path, {
        "schemaVersion": 1,
        "sourceVideoSha256": segment_sha,
        "pose": pose,
    })

    clock_path = (
        tmp_path / "segment_detection" / "source_candidate_A"
        / "selected_segment.source_frame_clock.json"
    )
    _write_json(clock_path, {
        "schemaVersion": 2,
        "sourceVideoSha256": segment_sha,
        "outputVideoSha256": segment_sha,
        "outputFps": FPS,
        "outputFrameCount": FRAME_COUNT,
        "cropStartSeconds": 0.0,
        "cropEndSeconds": (FRAME_COUNT - 1) / FPS,
        "frames": [
            {"outputFrameIndex": index, "sourceFrameIndex": index,
             "sourceTimeSec": index / FPS}
            for index in range(FRAME_COUNT)
        ],
    })

    exact_metrics = {
        "required": True,
        "passed": True,
        "reason": "source_pose_full_repetition_phase_return_detected",
        "validationPolicyVersion": bake_and_rank.EXACT_SOURCE_PHASE_VALIDATION_POLICY_VERSION,
        "hasSingleMajorCycle": True,
        "sourceVideoPath": str(segment_path),
        "sourceVideoSha256": segment_sha,
        "sourcePoseReferencePath": str(pose_path),
        "sourcePoseReferenceSha256": _sha256(pose_path.read_bytes()),
        "sourcePoseEndpointContractValidation": {
            "available": True,
            "passed": endpoint_passed,
        },
    }
    _write_json(clock_path.parent / "exact_source_phase_validation.json",
                {"metrics": exact_metrics})

    selection_path = tmp_path / "segment_detection" / "segment_selection.json"
    _write_json(selection_path, {
        "role": "pre_reconstruction_validated_source_cut",
        "selectedSegmentPath": str(segment_path),
        "selectedSegmentSha256": segment_sha,
        "selectedSpan": {"startSeconds": 0.0, "endSeconds": 0.5},
        "exactSourcePhaseValidation": {
            "validationPolicyVersion": bake_and_rank.EXACT_SOURCE_PHASE_VALIDATION_POLICY_VERSION,
            "passed": True,
            "hasSingleMajorCycle": True,
            "sourceVideoSha256": segment_sha,
        },
    })

    mapping = {
        "schemaVersion": 1,
        "verified": True,
        "mappingKind": "selected_segment_to_parent_source",
        "selectedFrameCount": FRAME_COUNT,
        "selectedFrameLineage": [
            {"selectedFrameIndex": index, "selectedFrameTimeSec": index / FPS,
             "parentSourceFrameIndex": index, "parentSourceTimeSec": index / FPS}
            for index in range(FRAME_COUNT)
        ],
        "selectedFrameClockReceiptPath": str(clock_path),
        "selectedFrameClockReceiptSha256": _sha256(clock_path.read_bytes()),
        "selectedSegmentPath": str(segment_path),
        "selectedSegmentSha256": segment_sha,
        "parentSourceSha256": segment_sha,
        "sourcePoseReferencePath": str(pose_path),
        "sourcePoseReferenceSha256": _sha256(pose_path.read_bytes()),
        "sourcePosePayloadSha256": _canonical_sha256(pose),
        "selectionReceiptPath": str(selection_path),
        "selectionReceiptSha256": _sha256(selection_path.read_bytes()),
    }
    payload = {
        "fps": FPS,
        "jointNames": ["pelvis"],
        "rootJoint": "pelvis",
        "frames": [
            {"sourceFrameIndex": index, "sourceTimeSec": index / FPS,
             "joints": {"pelvis": [0.0, 0.0, 0.0]}}
            for index in range(FRAME_COUNT)
        ],
        "loop": {
            "enabled": True,
            "sourceStartFrame": 0,
            "sourceEndFrame": FRAME_COUNT - 1,
            "sourceStartTimeSec": 0.0,
            "sourceEndTimeSec": (FRAME_COUNT - 1) / FPS,
            "durationSec": (FRAME_COUNT - 1) / FPS,
        },
        "sourcePoseCameraReference": {
            "camera": {
                "available": True,
                "sourceTimelineMappingIdentity": {
                    key: mapping[key] for key in IDENTITY_KEYS
                },
            },
            "sourceTimelineMapping": mapping,
        },
        "exerciseMotionContract": _contract(),
    }
    return payload


def test_retained_source_context_prepares_authenticated_authority(tmp_path):
    payload = _payload(tmp_path)

    context = bake_and_rank.prepare_retained_source_cycle_context(
        payload, exercise_motion_contract=_contract())

    assert context["report"]["status"] == "prepared"
    assert context["report"]["artifactStatePrepared"] is True
    assert context["sourcePoseReference"]["sourceVideoSha256"] == (
        payload["sourcePoseCameraReference"]["sourceTimelineMapping"]["selectedSegmentSha256"]
    )
    authority = context["sourceIntervalAuthority"]
    assert authority["authoritative"] is True
    assert authority["reason"] == "exact_pre_reconstruction_return_cycle_validated"
    assert authority["selectedSegmentSha256"] == (
        payload["sourcePoseCameraReference"]["sourceTimelineMapping"]["selectedSegmentSha256"]
    )
    assert context["artifactState"]["artifactClass"] == "cyclic_rebake"
    assert context["cycleSelection"] == {
        "type": "source_cycle",
        "startFrame": 0,
        "endFrame": FRAME_COUNT - 1,
        "startTimeSec": 0.0,
        "endTimeSec": (FRAME_COUNT - 1) / FPS,
        "durationSec": (FRAME_COUNT - 1) / FPS,
    }


def test_retained_source_context_rejects_endpoint_contract_mismatch(tmp_path):
    payload = _payload(tmp_path, endpoint_passed=False)

    context = bake_and_rank.prepare_retained_source_cycle_context(
        payload, exercise_motion_contract=_contract())

    assert context["report"]["status"] == "prepared"
    authority = context["sourceIntervalAuthority"]
    assert authority["authoritative"] is False
    assert authority["reason"] == "retained_source_exact_validation_not_passed"
    assert "source_cut_pose_contract_mismatch" in authority["rejectionReasons"]
    # The authenticated pose and selected-cycle state are still prepared; only
    # the return-cycle authority claim is refused.
    assert context["sourcePoseReference"] is not None
    assert context["artifactState"]["artifactClass"] == "cyclic_rebake"


def test_retained_source_context_rejects_changed_clock_bytes(tmp_path):
    payload = _payload(tmp_path)
    clock_path = (
        tmp_path / "segment_detection" / "source_candidate_A"
        / "selected_segment.source_frame_clock.json"
    )
    clock_path.write_bytes(clock_path.read_bytes() + b"\n")

    context = bake_and_rank.prepare_retained_source_cycle_context(
        payload, exercise_motion_contract=_contract())

    assert context["report"]["status"] == "unavailable"
    assert context["report"]["reason"] == "retained_source_clock_hash_mismatch"
    assert "sourcePoseReference" not in context
    assert "artifactState" not in context


def test_retained_source_context_rejects_exact_validation_for_other_video(tmp_path):
    payload = _payload(tmp_path)
    exact_path = (
        tmp_path / "segment_detection" / "source_candidate_A"
        / "exact_source_phase_validation.json"
    )
    exact = json.loads(exact_path.read_text(encoding="utf-8"))
    exact["metrics"]["sourceVideoSha256"] = "f" * 64
    _write_json(exact_path, exact)

    context = bake_and_rank.prepare_retained_source_cycle_context(
        payload, exercise_motion_contract=_contract())

    assert context["report"]["status"] == "prepared"
    authority = context["sourceIntervalAuthority"]
    assert authority["authoritative"] is False
    assert authority["reason"] == "retained_source_exact_validation_video_mismatch"


def test_retained_source_context_rejects_stale_selection_receipt(tmp_path):
    payload = _payload(tmp_path)
    # Remove the standalone validation so the embedded selection receipt owns
    # exact-validation evidence, then invalidate that receipt's retained bytes.
    (
        tmp_path / "segment_detection" / "source_candidate_A"
        / "exact_source_phase_validation.json"
    ).unlink()
    selection_path = tmp_path / "segment_detection" / "segment_selection.json"
    selection_path.write_bytes(selection_path.read_bytes() + b"\n")

    context = bake_and_rank.prepare_retained_source_cycle_context(
        payload, exercise_motion_contract=_contract())

    assert context["report"]["status"] == "unavailable"
    assert context["report"]["reason"] == "retained_source_selection_receipt_hash_mismatch"


def test_retained_source_context_uses_embedded_producer_receipt_when_full_file_absent(tmp_path):
    payload = _payload(tmp_path)
    (
        tmp_path / "segment_detection" / "source_candidate_A"
        / "exact_source_phase_validation.json"
    ).unlink()
    selection_path = tmp_path / "segment_detection" / "segment_selection.json"
    selection = json.loads(selection_path.read_text(encoding="utf-8"))
    mapping = payload["sourcePoseCameraReference"]["sourceTimelineMapping"]
    selection["exactSourcePhaseValidation"] = {
        "required": True,
        "passed": True,
        "reason": "source_pose_full_repetition_phase_return_detected",
        "validationPolicyVersion": bake_and_rank.EXACT_SOURCE_PHASE_VALIDATION_POLICY_VERSION,
        "hasSingleMajorCycle": True,
        "sourceVideoSha256": mapping["selectedSegmentSha256"],
    }
    _write_json(selection_path, selection)
    mapping["selectionReceiptSha256"] = _sha256(selection_path.read_bytes())

    context = bake_and_rank.prepare_retained_source_cycle_context(
        payload, exercise_motion_contract=_contract())

    authority = context["sourceIntervalAuthority"]
    assert authority["authoritative"] is True
    assert authority["exactValidationSource"] == "segment_selection_embedded"
    assert context["artifactState"]["artifactClass"] == "cyclic_rebake"
