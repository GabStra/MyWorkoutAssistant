from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from exercise_motion_pkg import body_support_observation, foot_contact_observation
from exercise_motion_pkg import source_frame_clock, source_support_tracking
from exercise_motion_pkg.bake_and_rank import source_pose_support_contract_fingerprint
from exercise_motion_pkg.pose_fidelity import _canonical_source_pose_sha256
from exercise_motion_pkg.wave_pipeline import (
    _reconstruction_only_pending_support_is_valid,
    artifact_disposition,
    final_processing_diagnostics,
    wave_manifest_is_exportable,
)


def _stage(tmp_path, monkeypatch):
    video = tmp_path / "selected.mp4"
    pose_path = tmp_path / "exact_source_pose_reference.json"
    clock_path = tmp_path / "selected.source_frame_clock.json"
    video.write_bytes(b"selected-source-bytes")
    pose_payload = {"frames": [{"sourceTimeSec": 0.0}, {"sourceTimeSec": 1 / 30}]}
    pose_reference = {"sourceVideoSha256": hashlib.sha256(video.read_bytes()).hexdigest(), "pose": pose_payload}
    pose_path.write_text(json.dumps(pose_reference), encoding="utf-8")
    clock_path.write_bytes(b"verified-clock-receipt")
    video_sha = hashlib.sha256(video.read_bytes()).hexdigest()
    pose_reference_sha = hashlib.sha256(pose_path.read_bytes()).hexdigest()
    pose_payload_sha = _canonical_source_pose_sha256(pose_payload)
    clock_sha = hashlib.sha256(clock_path.read_bytes()).hexdigest()
    clock_frames = [
        {"sourceTimeSec": (700 + index) / 30, "sourceFrameIndex": 700 + index}
        for index in range(4)
    ]

    monkeypatch.setattr(source_frame_clock, "source_frame_clock_path_for_video", lambda _path: clock_path)
    monkeypatch.setattr(
        source_frame_clock,
        "load_verified_source_frame_clock",
        lambda *_args, **_kwargs: {"outputFps": 30.0, "outputFrameCount": 4, "frames": clock_frames},
    )
    monkeypatch.setattr(
        source_frame_clock, "verified_review_frame_rows",
        lambda *_args, frame_ordinals, **_kwargs: [
            {"outputPtsSec": index / 30} for index in frame_ordinals
        ],
    )
    answer = {
        "leftFoot": "stationary_full_sole", "leftFootSurface": "ground",
        "rightFoot": "stationary_full_sole", "rightFootSurface": "ground",
    }
    contract = {"bodySupportRequirements": {"required": [
        {"region": "upper_back", "side": "center", "surface": "bench", "contactMode": "stationary"},
        {"region": "foot", "side": "both", "surface": "ground", "contactMode": "stationary"},
    ]}}
    upper_back = {
        "requirement": {"region": "upper_back", "side": "center", "surface": "bench", "contactMode": "stationary"},
        "sourceVideoSha256": video_sha, "sourcePoseReferenceSha256": pose_reference_sha,
        "reviewContactIds": ["upper-back-contact"], "observedStates": ["unknown"],
        "sourceApproval": False, "geometryApproval": False,
    }
    foot_rows = []
    for side, states in (("left", ["unknown"] * 4), ("right", ["unknown", "toe_only", "unknown", "toe_only"])):
        foot_rows.append({
            "kind": "required_foot_ground_material_inference",
            "requirement": {"region": "foot", "side": side, "surface": "ground", "contactMode": "stationary"},
            "sourceVideoSha256": video_sha, "sourcePoseReferenceSha256": pose_reference_sha,
            "sourcePosePayloadSha256": pose_payload_sha, "sourceFrameClockReceiptSha256": clock_sha,
            "footPatchEvidencePolicyVersion": foot_contact_observation.POLICY_VERSION,
            "materialStationarityPolicyVersion": source_support_tracking.FOOT_MATERIAL_POLICY_VERSION,
            "sourceFrameCount": 4, "sourcePoseFrameCount": 2,
            "unknownFrameIndexes": [i for i, state in enumerate(states) if state == "unknown"],
            "unknownSelectedSourceFrameIndexes": [700 + i for i, state in enumerate(states) if state == "unknown"],
            "observedPatchStates": sorted(set(states)),
            "coarseObservedState": answer[f"{side}Foot"],
            "coarseObservedSurface": answer[f"{side}FootSurface"],
            "accountsForReadinessReasons": ["source_support_contact_evidence_incomplete"],
            "sourceApproval": False, "geometryApproval": False,
        })
    evidence = {
        "sourceVideoSha256": video_sha,
        "bodySupportObservation": {
            "status": "observed", "source": "exact_source_visual_support_observation",
            "policyVersion": body_support_observation.POLICY_VERSION,
            "sourceVideoSha256": video_sha, "observation": answer,
        },
        "footPatchEvidence": {
            "available": True,
            "policyVersion": foot_contact_observation.POLICY_VERSION,
            "materialStationarityPolicyVersion": source_support_tracking.FOOT_MATERIAL_POLICY_VERSION,
            "sourceVideoSha256": video_sha, "sourcePoseVideoSha256": video_sha,
            "sourcePosePayloadSha256": pose_payload_sha, "sourcePoseFrameCount": 2,
            "sourceFrameCount": 4, "sourceFps": 30.0,
            "sourceTimesSec": [index / 30 for index in range(4)],
            "feet": {
                "left": {"states": ["unknown"] * 4},
                "right": {"states": ["unknown", "toe_only", "unknown", "toe_only"]},
            },
        },
    }
    evidence["sourcePoseSupportEvidencePolicyVersion"] = 3
    evidence["sourcePoseSupportContractFingerprint"] = source_pose_support_contract_fingerprint(contract)
    stage = {
        "reconstructionOnlyPendingInference": True, "contradiction": False, "timelineError": None,
        "contractInsufficient": True,
        "contractStatus": {
            "status": "insufficient_evidence",
            "failures": ["required_upper_back_center_support_unobserved"],
            "pendingInferenceRequirements": [upper_back],
        },
        "pendingInferenceRequirements": [upper_back, *foot_rows],
        "readiness": {
            "status": "incomplete", "passed": False, "required": True,
            "requiredSides": ["left", "right"], "unresolvedSides": ["left", "right"],
            "rejectionReasons": ["source_support_contact_evidence_incomplete"],
        },
        "evidence": evidence,
    }
    return stage, video, pose_path, contract


def test_required_foot_pending_route_is_exactly_bound_and_reconstruction_only(tmp_path, monkeypatch):
    stage, video, pose, contract = _stage(tmp_path, monkeypatch)
    readiness_before = copy.deepcopy(stage["readiness"])

    assert _reconstruction_only_pending_support_is_valid(
        stage, selected_video=video, source_pose_reference_path=pose, contract=contract,
    ) is True
    assert stage["readiness"] == readiness_before
    assert stage["contractStatus"]["status"] == "insufficient_evidence"
    assert stage["contractInsufficient"] is True


@pytest.mark.parametrize("mutation", [
    lambda stage: stage.update(reconstructionOnlyPendingInference=False),
    lambda stage: stage["evidence"]["bodySupportObservation"].update(policyVersion=-1),
    lambda stage: stage["evidence"]["footPatchEvidence"].update(sourcePosePayloadSha256="0" * 64),
    lambda stage: stage["readiness"].update(rejectionReasons=["source_support_contact_evidence_incomplete", "source_support_evidence_persistence_unavailable"]),
    lambda stage: stage["pendingInferenceRequirements"][1].update(sourceApproval=True),
    lambda stage: stage["pendingInferenceRequirements"][1].update(geometryApproval=True),
    lambda stage: stage["pendingInferenceRequirements"][1].update(sourceFrameClockReceiptSha256="0" * 64),
    lambda stage: stage["pendingInferenceRequirements"][2].update(unknownSelectedSourceFrameIndexes=[999]),
    lambda stage: stage["evidence"]["footPatchEvidence"]["feet"]["left"].update(states=["no_contact"] * 4),
    lambda stage: stage["evidence"]["footPatchEvidence"].update(sourceTimesSec=[i / 30 for i in range(700, 704)]),
    lambda stage: stage["readiness"].update(unresolvedSides=["left", "right", "center"]),
    lambda stage: stage["contractStatus"].update(failures=["required_foot_both_support_missing"]),
])
def test_pending_inference_fails_closed_on_unaccounted_or_unbound_evidence(tmp_path, monkeypatch, mutation):
    stage, video, pose, contract = _stage(tmp_path, monkeypatch)
    mutation(stage)

    assert _reconstruction_only_pending_support_is_valid(
        stage, selected_video=video, source_pose_reference_path=pose, contract=contract,
    ) is False


def test_pending_support_inference_is_nonexportable_and_nonterminal_processing():
    manifest = {"candidateResults": [{"status": "pending_support_inference"}]}

    diagnostics = final_processing_diagnostics(manifest)["candidateDiagnostics"]
    assert diagnostics[0]["stage"] == "support_inference"
    assert artifact_disposition(manifest) == "processing_incomplete"
    assert wave_manifest_is_exportable(manifest) is False


@pytest.fixture(scope="module")
def published_exact_lateral_source():
    from exercise_motion_pkg import bake_and_rank as bake
    from exercise_motion_pkg.source_support_stage import observe_source_support_stage

    scratch = Path(__file__).resolve().parents[1] / ".scratch"
    workspace = scratch / "v2845-dvids/publication"
    video = workspace / "input/selected_segment.mp4"
    reference = workspace / "segment_detection/exact_source_pose_reference.json"
    contract_path = scratch / "v2844-dvids-source-only/contract.json"
    if not (video.is_file() and reference.is_file() and contract_path.is_file()):
        pytest.skip("Retained DVIDS publication is not installed")
    contract = json.loads(contract_path.read_text(encoding="utf-8-sig"))
    assert bake.file_sha256(video) == "2db2d4763ec89101e0b201a3e6bd51e76ae51accbc14ba5a6c9020205cc430fe"
    pose = bake.load_verified_source_pose_reference(reference, video)
    evidence = bake.load_pre_reconstruction_exact_source_phase_metrics(workspace)["sourceFootSupportEvidence"]

    def observe(foot_evidence):
        return observe_source_support_stage(
            workspace, video, contract=contract, caption_images=None, source_pose=pose,
            source_pose_reference={"sourceVideoSha256": pose["sourceVideoSha256"], "pose": pose},
            source_foot_support_evidence=foot_evidence,
            contract_status_fn=bake.body_support_contract_evidence_status,
            persist_evidence=False, write_repair_marker=False,
        )

    return workspace, video, reference, contract, evidence, observe


def test_published_exact_lateral_preflight(published_exact_lateral_source):
    from exercise_motion_pkg import bake_and_rank as bake

    workspace, video, reference, contract, evidence, observe = published_exact_lateral_source
    stage = observe(evidence)
    assert _reconstruction_only_pending_support_is_valid(
        stage, selected_video=video, source_pose_reference_path=reference, contract=contract,
    )
    _, disposition = bake.preflight_candidate_body_support(workspace, contract, None, video)
    assert disposition["status"] == "pending_inference"
    assert disposition["reconstructionOnly"] is True
    assert disposition["acceptanceEligible"] is False
    plan = disposition["footReconstructionHypotheses"]
    assert plan == stage["footReconstructionHypotheses"]
    assert plan["optionalSupportObservation"] == "missing"
    assert plan["acceptanceEligible"] is plan["sourceApproval"] is plan["geometryApproval"] is False
    for foot in plan["feet"].values():
        assert foot["identitySamples"][0]["exposure"]["parentFrameIndex"] == 466
        assert foot["identitySamples"][0]["exposure"]["outputPtsSec"] == 0.
        assert foot["identitySamples"][-1]["exposure"]["parentFrameIndex"] == 570
        assert "visible_airborne" not in {window["hypothesis"] for window in foot["windows"]}

    swapped_patch = copy.deepcopy(evidence["footPatchEvidence"])
    swapped_patch["feet"]["left"], swapped_patch["feet"]["right"] = (
        swapped_patch["feet"]["right"], swapped_patch["feet"]["left"],
    )
    for update in (
        {"sourceVideoSha256": "0" * 64},
        {"footPatchEvidence": None},
        {"footPatchEvidence": swapped_patch},
        {"bodySupportObservation": {"status": "observed"}},
        {"reviewedNegativeSupport": {"status": "rejected"}},
        {"footPatchEvidence": {**evidence["footPatchEvidence"],
                               "sourceTimesSec": [t + 15.548866666666667
                                                  for t in evidence["footPatchEvidence"]["sourceTimesSec"]]}},
    ):
        assert not _reconstruction_only_pending_support_is_valid(
            {**stage, "evidence": {**evidence, **update}},
            selected_video=video, source_pose_reference_path=reference, contract=contract,
        )
    assert not _reconstruction_only_pending_support_is_valid(
        stage, selected_video=video, source_pose_reference_path=reference,
        contract={**contract, "advisoryText": "unapproved contract"},
    )


def test_published_exact_lateral_preflight_preserves_visible_airborne_samples(published_exact_lateral_source):
    _, video, reference, contract, evidence, observe = published_exact_lateral_source
    video_sha = evidence["sourceVideoSha256"]
    fps = evidence["footPatchEvidence"]["sourceFps"]
    row = {
        "sampleId": "visible-airborne", "side": "left", "landmark": "foot",
        "sourceFrameIndex": 4, "sourcePoseFrameIndex": 1, "sourceTimeSec": 4 / fps,
        "sourceFps": fps, "visible": True, "sourceTrackStationary": False, "reviewOnly": True,
        "contactState": "airborne", "surface": "none",
    }
    observation = {
        "status": "observed", "source": "exact_source_visual_support_observation",
        "sourceVideoSha256": video_sha, "policyVersion": body_support_observation.POLICY_VERSION,
        "observation": {"leftFoot": "unknown", "rightFoot": "unknown"},
        "contactTimeline": {
            "schemaVersion": 1, "policyVersion": body_support_observation.CONTACT_TIMELINE_POLICY_VERSION,
            "status": "observed", "source": "exact_source_visual_contact_timeline",
            "sourceClock": "video_frame_zero_seconds", "sourceVideoSha256": video_sha,
            "samples": [row],
        },
    }
    stage = observe({**evidence, "bodySupportObservation": observation})
    assert _reconstruction_only_pending_support_is_valid(
        stage, selected_video=video, source_pose_reference_path=reference, contract=contract,
    )
    windows = stage["footReconstructionHypotheses"]["feet"]["left"]["windows"]
    airborne, = [window for window in windows if window["hypothesis"] == "visible_airborne"]
    assert airborne["firstExposure"] == airborne["lastExposure"]
    assert airborne["firstExposure"]["parentFrameIndex"] == 470
    assert any(window["hypothesis"] == "stance_unresolved" for window in windows)
    contradictory = {**observation, "contactTimeline": {
        **observation["contactTimeline"], "samples": [row, {
            **row, "sampleId": "contradictory", "contactState": "full_sole", "surface": "ground",
        }],
    }}
    assert not _reconstruction_only_pending_support_is_valid(
        {**stage, "evidence": {**evidence, "bodySupportObservation": contradictory}},
        selected_video=video, source_pose_reference_path=reference, contract=contract,
    )


@pytest.mark.parametrize("negative", ["none", "provenance", "time", "airborne"])
def test_retained_lateral_material_handoff(published_exact_lateral_source, tmp_path, negative):
    from exercise_motion_pkg import bake_and_rank as bake
    from exercise_motion_pkg.inferred_foot_support import (
        fit_inferred_foot_support, infer_foot_material_support,
    )

    _, _, _, contract, _, _ = published_exact_lateral_source
    workspace = (Path(__file__).resolve().parents[1] /
                 "build/exercise_motion/v2850-dvids/dumbbell-lateral-lunge-dumbbell-pair-001-549290")
    video = workspace / "input/selected_segment.mp4"
    raw = workspace / "raw/motion.raw.json"
    if not raw.is_file():
        pytest.skip("Retained DVIDS raw reconstruction is not installed")
    evidence, result = bake.preflight_candidate_body_support(workspace, contract, None, video)
    plan = result["footReconstructionHypotheses"]
    if negative == "provenance":
        plan = {**plan, "sourcePoseReferenceSha256": "0" * 64}
    if negative == "time":
        changed = json.loads(raw.read_bytes())
        changed["frames"][52]["sourceTimeSec"] += .001
        raw = tmp_path / "wrong-clock.json"
        raw.write_text(json.dumps(changed), encoding="utf-8")
    if negative == "airborne":
        from exercise_motion_pkg.source_support_stage import source_foot_reconstruction_hypotheses

        evidence = copy.deepcopy(evidence)
        patch = evidence["footPatchEvidence"]
        patch["feet"]["left"]["states"][52] = "airborne"
        plan = source_foot_reconstruction_hypotheses(workspace, video, contract, evidence)
    inferred = infer_foot_material_support(workspace, video, contract, evidence, plan, raw)
    if negative in {"provenance", "time"}:
        assert inferred["reason"] == {
            "provenance": "source_hypothesis_provenance_mismatch",
            "time": "raw_source_exposure_mismatch",
        }[negative]
        return
    cleaned = json.loads((workspace / "cleaned/motion.cleaned.json").read_bytes())
    payload = {"frames": cleaned["frames"], "sourcePoseCameraReference": {
        "sourceTimelineMapping": cleaned["metadata"]["sourceTimelineMapping"],
    }}
    keys = fit_inferred_foot_support(payload, {**evidence, "inferredFootMaterialSupport": inferred})
    assert inferred["status"] == "inferred"
    assert inferred["geometryProvenance"] == "inferred"
    assert inferred["sourceApproval"] is inferred["geometryApproval"] is False
    assert 20 not in keys["left"]  # Lateral step, not planted support.
    assert (52 in keys["left"]) == (negative == "none")
    assert 100 in keys["right"]
    if negative == "none":
        import numpy as np
        from exercise_motion_pkg.contact_interpolation import build_native_foot_contact_tracks
        from exercise_motion_pkg.heel_contacts import resolved_foot_side_axes
        from exercise_motion_pkg.inferred_foot_support import inferred_floor_payload
        from exercise_motion_pkg.native_foot_geometry import native_foot_geometry_from_prior

        names = cleaned["jointNames"]
        frames = cleaned["frames"]
        points = np.asarray([[frame["joints"][name] for name in names] for frame in frames])
        axes = resolved_foot_side_axes(points, names, frames)
        geometry = native_foot_geometry_from_prior(
            cleaned["metadata"]["reconstruction"]["footMarkerPrior"])
        floor = inferred_floor_payload({"nativeFootGeometry": geometry}, points, names, axes, keys)
        tracks, owned = build_native_foot_contact_tracks(
            {"jointNames": names}, points, np.zeros(points.shape[:2], dtype=bool),
            axes, {}, geometry, floor=floor["renderFloorY"], inferred_floor_keys=keys,
        )
        assert floor["renderFloorProvenance"]["observedFloorHeight"] is False
        assert not owned[20, names.index("left_foot")]
        episodes = [ep for side in ("left", "right")
                    for ep in (tracks.get(side) or {}).get("episodes", [])]
        assert episodes and all(ep["mode"] == "verticalOnly"
                                and ep["anchorId"].startswith("inferred-floor:")
                                and "targetWorld" not in ep and "soleNormalLocalMeters" not in ep
                                for ep in episodes)
