"""Focused regression for source endpoint boundary-time uncertainty.

These tests exercise the generic representation in
``bake_and_rank.source_pose_endpoint_feature_summary``: endpoint labels are
point estimates over a short boundary window, so comparisons must distinguish
a label that merely sits near a category boundary from a genuinely different
pose. No exercise-specific behaviour is involved.
"""

import copy
import hashlib
import json

import pytest

from exercise_motion_pkg import bake_and_rank as b


def frame(
    *,
    time_sec: float = 0.0,
    pelvis_y: float = 0.58,
    pelvis_x: float = 0.50,
    torso_dx: float = 0.0,
    ankle_separation: float = 0.10,
    wrist_y: float = 0.60,
) -> dict:
    shoulder_x = pelvis_x + torso_dx
    hip_x = pelvis_x
    left_ankle_x = pelvis_x - ankle_separation / 2.0
    right_ankle_x = pelvis_x + ankle_separation / 2.0
    return {
        "sourceTimeSec": time_sec,
        "joints": {
            "nose": [shoulder_x, 0.30, 0.0],
            "left_shoulder": [shoulder_x - 0.05, 0.40, 0.0],
            "right_shoulder": [shoulder_x + 0.05, 0.40, 0.0],
            "shoulders": [shoulder_x, 0.40, 0.0],
            "left_wrist": [shoulder_x - 0.04, wrist_y, 0.0],
            "right_wrist": [shoulder_x + 0.04, wrist_y, 0.0],
            "left_hip": [hip_x - 0.04, pelvis_y, 0.0],
            "right_hip": [hip_x + 0.04, pelvis_y, 0.0],
            "pelvis": [hip_x, pelvis_y, 0.0],
            "left_knee": [left_ankle_x, 0.72, 0.0],
            "right_knee": [right_ankle_x, 0.72, 0.0],
            "left_ankle": [left_ankle_x, 0.88, 0.0],
            "right_ankle": [right_ankle_x, 0.88, 0.0],
        },
    }


def frames(*rows: dict) -> list[dict]:
    return [copy.deepcopy(row) for row in rows]


def repeat(row: dict, count: int) -> list[dict]:
    return [copy.deepcopy(row) for _ in range(count)]


def test_endpoint_summary_exposes_continuous_geometry_and_boundary_time() -> None:
    payload_frames = [
        frame(time_sec=index * 0.1, torso_dx=0.02 * (index % 3))
        for index in range(12)
    ]

    summary = b.source_pose_endpoint_feature_summary(
        {
            "frames": payload_frames,
            "sourcePoseSampleBoundaryToleranceSeconds": 0.0333,
        }
    )

    for endpoint in ("start", "end"):
        features = summary[endpoint]
        assert features["sampleGeometry"]["sampleCount"] == 3
        assert features["sampleGeometry"]["torsoHingeRatio"]["samples"]
        assert len(features["labelSamples"]["torsoOrientation"]) == 3
        assert features["boundaryTimeWindowSeconds"] == pytest.approx(0.2)
        assert features["boundaryTimeUncertaintySeconds"] == pytest.approx(0.1)
    assert summary["sampleBoundaryToleranceSeconds"] == pytest.approx(0.0333)


def test_near_boundary_stance_samples_are_not_a_return_inconsistency() -> None:
    start = repeat(frame(ankle_separation=0.28), 3)  # split, 2.8x shoulder width
    end = frames(
        frame(ankle_separation=0.25),  # wide, 2.5
        frame(ankle_separation=0.27),  # split, 2.7
        frame(ankle_separation=0.255),  # wide, 2.55
    )

    summary = b.source_pose_endpoint_feature_summary({"frames": start + end})
    consistency = b.source_pose_return_endpoint_consistency(summary)

    stance = next(
        row for row in consistency["comparisons"] if row["field"] == "stance"
    )
    assert stance["passed"] is True
    assert stance["samplingAmbiguous"] is True
    assert "split" in stance["commonLabels"]
    assert "stance" not in consistency["inconsistentFields"]
    assert "stance" in consistency["samplingAmbiguousFields"]


def test_genuinely_different_torso_pose_stays_a_return_inconsistency() -> None:
    start = repeat(frame(torso_dx=0.108), 3)  # dx/dy = 0.60, hinged
    end = repeat(frame(torso_dx=0.036), 3)  # dx/dy = 0.20, upright

    summary = b.source_pose_endpoint_feature_summary({"frames": start + end})
    consistency = b.source_pose_return_endpoint_consistency(summary)

    torso = next(
        row for row in consistency["comparisons"] if row["field"] == "torsoOrientation"
    )
    assert torso["passed"] is False
    assert "samplingAmbiguous" not in torso
    assert consistency["passed"] is False
    assert consistency["inconsistentFields"] == ["torsoOrientation"]


def test_contract_label_mismatch_near_boundary_is_not_blocking() -> None:
    end = frames(
        frame(ankle_separation=0.25),  # wide
        frame(ankle_separation=0.27),  # split
        frame(ankle_separation=0.255),  # wide
    )
    observed = b.source_pose_endpoint_feature_summary({"frames": end})
    constraints = {
        "supportMode": "standing",
        "handHeight": "hip",
        "torsoOrientation": "upright",
        "kneeState": "flexed",
        "stance": "split",
    }

    validation = b.validate_source_pose_endpoints_against_contract(
        observed,
        {
            "exerciseName": "Generic Lift",
            "startPoseConstraints": dict(constraints),
            "endPoseConstraints": dict(constraints),
        },
    )

    assert validation["passed"] is True
    assert validation["blockingMismatches"] == []
    assert {
        (row["endpoint"], row["field"])
        for row in validation["samplingAmbiguousMismatches"]
    } == {("start", "stance"), ("end", "stance")}


def test_contract_confident_label_mismatch_still_blocks() -> None:
    end = repeat(frame(ankle_separation=0.20), 3)  # confidently wide
    observed = b.source_pose_endpoint_feature_summary({"frames": end})

    validation = b.validate_source_pose_endpoints_against_contract(
        observed,
        {
            "exerciseName": "Generic Lift",
            "startPoseConstraints": {
                "supportMode": "standing",
                "handHeight": "hip",
                "torsoOrientation": "upright",
                "kneeState": "flexed",
                "stance": "split",
            },
            "endPoseConstraints": {
                "supportMode": "standing",
                "handHeight": "hip",
                "torsoOrientation": "upright",
                "kneeState": "flexed",
                "stance": "split",
            },
        },
    )

    assert validation["passed"] is False
    assert ("end", "stance") in {
        (row["endpoint"], row["field"]) for row in validation["blockingMismatches"]
    }


def test_root_vertical_displacement_uses_sampling_range() -> None:
    start = frames(
        frame(pelvis_y=0.60),
        frame(pelvis_y=0.62),
        frame(pelvis_y=0.64),
    )
    end = frames(
        frame(pelvis_y=0.55),
        frame(pelvis_y=0.57),
        frame(pelvis_y=0.59),
    )

    summary = b.source_pose_endpoint_feature_summary({"frames": start + end})
    consistency = b.source_pose_return_endpoint_consistency(summary)

    vertical = next(
        row
        for row in consistency["comparisons"]
        if row["field"] == "rootVerticalPosition"
    )
    assert vertical["normalizedDelta"] > b.SOURCE_ENDPOINT_RETURN_ROOT_DISPLACEMENT_RATIO_MAX
    assert vertical["normalizedDeltaRange"][0] <= b.SOURCE_ENDPOINT_RETURN_ROOT_DISPLACEMENT_RATIO_MAX
    assert vertical["passed"] is True
    assert vertical["samplingAmbiguous"] is True
    assert "rootVerticalPosition" not in consistency["inconsistentFields"]


def _generated_return_contract() -> dict:
    return {
        "exerciseName": "Generic Return Cycle",
        "status": "generated",
        "source": "reused_candidate_contract",
        "completionMode": "return_to_start",
        "movementType": "cyclic",
        "observableMotionSpec": {
            "schemaVersion": 1,
            "requiresReturnToStart": True,
            "oneWayPartialIsInvalid": True,
            "mustShowFullCycle": True,
        },
    }


def _generated_constrained_return_contract() -> dict:
    contract = _generated_return_contract()
    constraints = {
        "supportMode": "standing",
        "handHeight": "hip",
        "torsoOrientation": "hinged",
        "kneeState": "extended",
        "stance": "shoulder_width",
    }
    contract["startPoseConstraints"] = dict(constraints)
    contract["endPoseConstraints"] = dict(constraints)
    return contract


def _sampled_boundary_frames(
    *,
    start_torso_dx: float,
    end_torso_dx: float,
) -> list[dict]:
    """Fifteen samples at the exact 4-frame + final-frame source cadence."""
    times = [round(index * 4 / 30.0, 6) for index in range(14)] + [1.8]
    rows = []
    for index, time_sec in enumerate(times):
        if index < 3:
            torso_dx = start_torso_dx
        elif index >= 12:
            torso_dx = end_torso_dx
        else:
            torso_dx = 0.02
        rows.append(frame(time_sec=time_sec, torso_dx=torso_dx))
    return rows


def test_boundary_anchor_exposes_planar_torso_projection_evidence() -> None:
    payload = {
        "coordinateSpace": "normalized_image_xy",
        "sourcePoseSampleIntervalSeconds": 4 / 30.0,
        "sourcePoseSampleBoundaryToleranceSeconds": 2 / 30.0,
        "frames": _sampled_boundary_frames(
            start_torso_dx=0.0975,  # dx/dy = 0.542, hinged
            end_torso_dx=0.0752,  # dx/dy = 0.418, upright
        ),
    }

    summary = b.source_pose_endpoint_feature_summary(payload)
    start_anchor = summary["start"]["boundaryAnchorSample"]
    end_anchor = summary["end"]["boundaryAnchorSample"]
    assert summary["planarProjection"] is True
    assert start_anchor["sourceTimeSec"] == pytest.approx(0.0)
    assert end_anchor["sourceTimeSec"] == pytest.approx(1.8)
    assert start_anchor["labels"]["torsoOrientation"] == "hinged"
    assert end_anchor["labels"]["torsoOrientation"] == "upright"

    consistency = b.source_pose_return_endpoint_consistency(summary)
    torso = next(
        row for row in consistency["comparisons"] if row["field"] == "torsoOrientation"
    )
    # The window median still records the difference; the projection evidence
    # states that planar pixels cannot promote it to hard 3-D authority.
    assert torso["passed"] is False
    evidence = torso["torsoProjectionEvidence"]
    assert evidence["planarProjection"] is True
    assert evidence["axisDeltaDegrees"] == pytest.approx(5.76, abs=0.15)
    assert evidence["startAnchorClassificationMarginDegrees"] == pytest.approx(2.8, abs=0.1)
    assert evidence["endAnchorClassificationMarginDegrees"] == pytest.approx(2.96, abs=0.1)
    assert evidence["hardThreeDimensionalClassificationSupported"] is False


def _write_pose_reference(tmp_path, rows: list[dict]) -> tuple[dict, dict]:
    import hashlib
    import json

    pose = {
        "jointNames": sorted(rows[0]["joints"]),
        "rootJoint": "pelvis",
        "frames": rows,
        "coordinateSpace": "normalized_image_xy",
        "imageWidth": 640,
        "imageHeight": 480,
        "sourcePoseSampleIntervalSeconds": 4 / 30.0,
        "sourcePoseSampleBoundaryToleranceSeconds": 2 / 30.0,
    }
    video_sha = "a" * 64
    path = tmp_path / "exact_source_pose_reference.json"
    raw = json.dumps({"pose": pose, "sourceVideoSha256": video_sha}).encode("utf-8")
    path.write_bytes(raw)
    metrics = {
        "required": True,
        "passed": True,
        "reason": "source_pose_full_repetition_phase_return_detected",
        "hasCompleteMajorCycle": True,
        "hasSingleMajorCycle": True,
        "sourceVideoSha256": video_sha,
        "sourcePoseReferencePath": str(path),
        "sourcePoseReferenceSha256": hashlib.sha256(raw).hexdigest(),
        "sourcePoseEndpointEvidencePolicyVersion": 1,
        "sourcePoseEndpointContractValidation": {"available": True, "passed": False},
    }
    return pose, metrics


@pytest.mark.parametrize("planar", [True, False])
def test_torso_projection_uncertainty_blocks_without_claiming_contradiction(planar) -> None:
    summary = b.source_pose_endpoint_feature_summary({
        "coordinateSpace": "normalized_image_xy" if planar else "world",
        "frames": _sampled_boundary_frames(
            start_torso_dx=0.0975, end_torso_dx=0.0752,
        ),
    })
    validation = b.validate_source_pose_endpoints_against_contract(
        summary, _generated_return_contract(),
    )
    consistency = validation["returnEndpointConsistency"]
    assert consistency["inconsistentFields"] == ["torsoOrientation"]
    assert consistency["unresolvedFields"] == (["torsoOrientation"] if planar else [])
    assert consistency["contradictedFields"] == ([] if planar else ["torsoOrientation"])
    blocker, = validation["blockingMismatches"]
    assert blocker["observed"] == (
        "unresolved_end_state" if planar else "different_end_state"
    )
    metrics = {
        "required": True, "passed": True, "hasCompleteMajorCycle": True,
        "sourcePoseEndpointContractValidation": validation,
    }
    assert not b.exact_source_validation_effectively_passed(metrics)
    reasons = b.exact_source_phase_validation_rejection_reasons(metrics)
    assert reasons == [
        "source_cut_pose_endpoint_evidence_unresolved"
        if planar else "source_cut_pose_contract_mismatch"
    ]
    assert b.source_cut_confirmation_failure_class(metrics, reasons) == (
        "pose_evidence_unresolved" if planar else "complete_phase_other_gate_failed"
    )
    # A separate real mismatch must not be hidden by torso uncertainty.
    metrics["sourcePoseEndpointContractValidation"]["blockingMismatches"].append({
        "field": "stance", "passed": False,
    })
    assert b.exact_source_phase_validation_rejection_reasons(metrics) == [
        "source_cut_pose_contract_mismatch"
    ]


def test_stale_endpoint_validation_is_recomputed_from_exact_retained_pose(
    tmp_path,
) -> None:
    _pose, metrics = _write_pose_reference(
        tmp_path,
        _sampled_boundary_frames(start_torso_dx=0.0975, end_torso_dx=0.0975),
    )

    refreshed = b.refresh_source_pose_endpoint_validation(
        metrics,
        exercise_motion_contract=_generated_constrained_return_contract(),
    )

    assert refreshed is not None
    assert refreshed["sourcePoseEndpointEvidencePolicyVersion"] == (
        b.SOURCE_POSE_ENDPOINT_EVIDENCE_POLICY_VERSION
    )
    assert refreshed["sourcePoseEndpointContractValidationProvenance"] == (
        "recomputed_from_exact_retained_pose"
    )
    endpoint_validation = refreshed["sourcePoseEndpointContractValidation"]
    assert endpoint_validation["passed"] is True
    assert endpoint_validation["returnEndpointConsistency"]["passed"] is True
    assert refreshed["sourcePoseEndpointFeatures"]["planarProjection"] is True


def test_stale_endpoint_validation_without_verified_pose_fails_closed(tmp_path) -> None:
    _pose, metrics = _write_pose_reference(
        tmp_path,
        _sampled_boundary_frames(start_torso_dx=0.0975, end_torso_dx=0.0752),
    )
    metrics["sourcePoseReferenceSha256"] = "b" * 64

    assert b.refresh_source_pose_endpoint_validation(
        metrics,
        exercise_motion_contract=_generated_return_contract(),
    ) is None


def test_recomputed_endpoint_validation_preserves_a_genuine_torso_difference(
    tmp_path,
) -> None:
    _pose, metrics = _write_pose_reference(
        tmp_path,
        _sampled_boundary_frames(start_torso_dx=0.108, end_torso_dx=0.036),
    )

    refreshed = b.refresh_source_pose_endpoint_validation(
        metrics,
        exercise_motion_contract=_generated_return_contract(),
    )

    assert refreshed is not None
    endpoint_validation = refreshed["sourcePoseEndpointContractValidation"]
    return_consistency = endpoint_validation["returnEndpointConsistency"]
    assert return_consistency["passed"] is False
    assert return_consistency["inconsistentFields"] == ["torsoOrientation"]
    # A generated contract must not downgrade a measured start/end
    # contradiction to advisory: the return-cycle check compares the retained
    # source pose with itself, not a generated absolute-pose expectation.
    assert endpoint_validation["passed"] is False
    assert endpoint_validation["generatedExpectationMismatches"] == []
    blocking = {
        (row["endpoint"], row["field"]): row
        for row in endpoint_validation["blockingMismatches"]
    }
    assert ("transition", "returnEndpointConsistency") in blocking
    assert (
        blocking[("transition", "returnEndpointConsistency")]["requirementOrigin"]
        == "source_endpoint_consistency"
    )


def test_current_endpoint_evidence_version_reuses_stored_metrics() -> None:
    metrics = {
        "sourcePoseEndpointEvidencePolicyVersion": (
            b.SOURCE_POSE_ENDPOINT_EVIDENCE_POLICY_VERSION
        ),
        "sourcePoseEndpointContractValidation": {"passed": True},
    }

    assert b.refresh_source_pose_endpoint_validation(
        metrics,
        exercise_motion_contract=_generated_return_contract(),
    ) is metrics


def test_exact_source_phase_cache_key_carries_endpoint_evidence_version(tmp_path) -> None:
    video = tmp_path / "source.mp4"
    video.write_bytes(b"x")

    payload, _key = b.exact_source_phase_validation_cache_key(
        source_video_path=video,
        exercise_name="Generic Return Cycle",
        exercise_motion_contract=_generated_return_contract(),
    )

    assert payload["sourcePoseEndpointEvidencePolicyVersion"] == (
        b.SOURCE_POSE_ENDPOINT_EVIDENCE_POLICY_VERSION
    )


def test_refresh_requires_pose_and_video_identity_hashes(tmp_path) -> None:
    """An unbound metrics payload must not authorize an endpoint refresh."""

    _pose, metrics = _write_pose_reference(
        tmp_path,
        _sampled_boundary_frames(start_torso_dx=0.0975, end_torso_dx=0.0975),
    )
    for missing in ("sourcePoseReferenceSha256", "sourceVideoSha256"):
        unbound = dict(metrics)
        unbound.pop(missing)
        assert (
            b.refresh_source_pose_endpoint_validation(
                unbound,
                exercise_motion_contract=_generated_return_contract(),
            )
            is None
        ), missing


def _candidate_return_contract() -> dict:
    """Relevant fields of the actual woodchopper candidate contract."""

    return {
        "exerciseName": "Dumbbell Woodchopper",
        "status": "generated",
        "source": "reused_candidate_contract",
        "completionMode": "return_to_start",
        "movementType": "cyclic",
        "requiresReturnToStart": True,
        "actionDefinitionAuthority": "structured_definition",
        "primaryMovingRegions": ["torso", "upper_limb"],
        "referenceRegions": ["hips", "shoulders"],
        "observableMotionSpec": {
            "schemaVersion": 1,
            "primaryMovingRegions": ["torso", "upper_limb"],
            "referenceRegions": ["hips"],
            "primaryAxis": "depth",
            "motionPattern": "limb_away_from_body",
            "requiresReturnToStart": True,
            "oneWayPartialIsInvalid": True,
            "mustShowFullCycle": True,
            "mustBeVisibleRegions": ["hips", "shoulders", "torso", "upper_limb"],
        },
    }


def _write_authority_fixture(
    tmp_path,
    *,
    start_torso_dx: float,
    end_torso_dx: float,
    mapping_overrides: dict | None = None,
    metrics_overrides: dict | None = None,
) -> dict:
    """Build a complete retained-source payload whose mapping authenticates it.

    Every retained artifact named by the mapping is written under
    ``segment_detection`` so the real ``retained_source_cycle_authority``
    producer can re-read and authenticate it end to end.
    """

    segment_dir = tmp_path / "segment_detection"
    segment_dir.mkdir(parents=True, exist_ok=True)
    rows = _sampled_boundary_frames(
        start_torso_dx=start_torso_dx,
        end_torso_dx=end_torso_dx,
    )

    video_bytes = b"selected-segment-bytes"
    video_path = segment_dir / "selected_segment.mp4"
    video_path.write_bytes(video_bytes)
    video_sha = hashlib.sha256(video_bytes).hexdigest()

    pose = {
        "jointNames": sorted(rows[0]["joints"]),
        "rootJoint": "pelvis",
        "frames": rows,
        "coordinateSpace": "normalized_image_xy",
        "imageWidth": 640,
        "imageHeight": 480,
        "sourcePoseSampleIntervalSeconds": 4 / 30.0,
        "sourcePoseSampleBoundaryToleranceSeconds": 2 / 30.0,
    }
    pose_raw = json.dumps(
        {"pose": pose, "sourceVideoSha256": video_sha}, sort_keys=True
    ).encode("utf-8")
    pose_path = segment_dir / "exact_source_pose_reference.json"
    pose_path.write_bytes(pose_raw)
    pose_sha = hashlib.sha256(pose_raw).hexdigest()
    payload_sha = hashlib.sha256(
        json.dumps(
            pose, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
    ).hexdigest()

    clock = {
        "outputVideoSha256": video_sha,
        "outputFrameCount": len(rows),
        "cropStartSeconds": 0.0,
        "cropEndSeconds": 1.8,
    }
    clock_raw = json.dumps(clock).encode("utf-8")
    clock_path = segment_dir / "selected_segment.source_frame_clock.json"
    clock_path.write_bytes(clock_raw)

    metrics = {
        "required": True,
        "passed": True,
        "reason": "source_pose_full_repetition_phase_return_detected",
        "validationPolicyVersion": b.EXACT_SOURCE_PHASE_VALIDATION_POLICY_VERSION,
        "hasCompleteMajorCycle": True,
        "hasSingleMajorCycle": True,
        "sourceVideoSha256": video_sha,
        "sourceVideoPath": str(video_path),
        "sourcePoseReferencePath": str(pose_path),
        "sourcePoseReferenceSha256": pose_sha,
        # Stale on purpose: the exact retained pose is the only admissible
        # endpoint evidence and must be re-read, not trusted from the receipt.
        "sourcePoseEndpointEvidencePolicyVersion": 1,
        "sourcePoseEndpointContractValidation": {"available": True, "passed": True},
    }
    if metrics_overrides:
        metrics.update(metrics_overrides)
    (segment_dir / "exact_source_phase_validation.json").write_text(
        json.dumps({"metrics": metrics})
    )

    selection_path = segment_dir / "segment_selection.json"
    selection_path.write_text("{}")

    mapping = {
        "schemaVersion": 1,
        "verified": True,
        "mappingKind": "selected_segment_to_parent_source",
        "selectedFrameCount": len(rows),
        "selectedFrameLineage": [str(index) for index in range(len(rows))],
        "selectedSegmentSha256": video_sha,
        "parentSourceSha256": "b" * 64,
        "selectedFrameClockReceiptPath": str(clock_path),
        "selectedFrameClockReceiptSha256": hashlib.sha256(clock_raw).hexdigest(),
        "sourcePoseReferencePath": str(pose_path),
        "sourcePoseReferenceSha256": pose_sha,
        "sourcePosePayloadSha256": payload_sha,
        "selectedSegmentPath": str(video_path),
        "selectionReceiptPath": str(selection_path),
    }
    if mapping_overrides:
        mapping.update(mapping_overrides)
    camera = {
        "available": True,
        "sourceTimelineMappingIdentity": {
            key: mapping[key] for key in b.RETAINED_SOURCE_MAPPING_IDENTITY_KEYS
        },
    }
    return {
        "frames": [{"sourceTimeSec": row["sourceTimeSec"]} for row in rows],
        "sourcePoseCameraReference": {
            "camera": camera,
            "sourceTimelineMapping": mapping,
        },
    }


def test_retained_source_cycle_authority_accepts_authentic_consistent_endpoints(
    tmp_path,
) -> None:
    payload = _write_authority_fixture(
        tmp_path,
        start_torso_dx=0.0975,
        end_torso_dx=0.0975,
    )

    authority = b.retained_source_cycle_authority(
        payload,
        exercise_motion_contract=_candidate_return_contract(),
    )

    assert authority["authoritative"] is True
    assert authority["reason"] == "exact_pre_reconstruction_return_cycle_validated"
    # The actual candidate contract defines no absolute start/end constraints,
    # so a consistent retained cycle yields no recomputed comparison and the
    # stored passing receipt is preserved. A genuine contradiction (below) does
    # produce a blocking comparison and therefore a rejection.
    assert authority["endpointValidationProvenance"] == "stored_current_producer"


@pytest.mark.parametrize(
    ("start_torso_dx", "end_torso_dx"),
    [(0.108, 0.036), (0.30, 0.0)],
)
def test_retained_source_cycle_authority_rejects_unresolved_planar_torso_differences(
    tmp_path,
    start_torso_dx: float,
    end_torso_dx: float,
) -> None:
    payload = _write_authority_fixture(
        tmp_path,
        start_torso_dx=start_torso_dx,
        end_torso_dx=end_torso_dx,
    )

    authority = b.retained_source_cycle_authority(
        payload,
        exercise_motion_contract=_candidate_return_contract(),
    )

    assert authority["authoritative"] is False
    assert authority["reason"] == "retained_source_exact_validation_not_passed"
    # Both remain rejected, but the authenticated planar fixture supplies no
    # depth evidence that could establish a hard 3-D posture contradiction.
    assert "source_cut_pose_endpoint_evidence_unresolved" in authority["rejectionReasons"]


def test_retained_source_cycle_authority_does_not_fall_back_on_tampered_pose_sha(
    tmp_path,
) -> None:
    payload = _write_authority_fixture(
        tmp_path,
        start_torso_dx=0.0975,
        end_torso_dx=0.0975,
        mapping_overrides={"sourcePoseReferenceSha256": "0" * 64},
    )

    authority = b.retained_source_cycle_authority(
        payload,
        exercise_motion_contract=_candidate_return_contract(),
    )

    assert authority["authoritative"] is False
    assert authority["reason"] == "retained_source_pose_reference_hash_mismatch"


@pytest.mark.parametrize(
    ("mapping_overrides", "metrics_overrides", "reason"),
    [
        (
            {"sourcePosePayloadSha256": "1" * 64},
            None,
            "retained_source_pose_payload_hash_mismatch",
        ),
        (
            None,
            {"validationPolicyVersion": b.EXACT_SOURCE_PHASE_VALIDATION_POLICY_VERSION - 1},
            "retained_source_exact_validation_policy_stale",
        ),
        (
            None,
            {"sourceVideoSha256": "c" * 64},
            "retained_source_exact_validation_video_mismatch",
        ),
    ],
)
def test_retained_source_cycle_authority_rejects_stale_or_mismatched_bindings(
    tmp_path,
    mapping_overrides: dict | None,
    metrics_overrides: dict | None,
    reason: str,
) -> None:
    payload = _write_authority_fixture(
        tmp_path,
        start_torso_dx=0.0975,
        end_torso_dx=0.0975,
        mapping_overrides=mapping_overrides,
        metrics_overrides=metrics_overrides,
    )

    authority = b.retained_source_cycle_authority(
        payload,
        exercise_motion_contract=_candidate_return_contract(),
    )

    assert authority["authoritative"] is False
    assert authority["reason"] == reason
