"""Exercise exact-cut admission without submitting GPU or observer work."""

import hashlib
import json
import math
import shutil
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np
import pytest

from exercise_motion_pkg import bake_and_rank as bake
from exercise_motion_pkg import source_support_stage as support
from exercise_motion_pkg.discovery_vision import normalize_exercise_motion_contract
from exercise_motion_pkg.source_evidence import POLICY_VERSION
from exercise_motion_pkg.source_frame_clock import (
    full_cut_interval_matches_clock,
    load_verified_source_frame_clock,
)
from exercise_motion_pkg.source_interval import exact_camera_rejection_reasons
from exercise_motion_pkg.stage_cache import save_stage


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "build/exercise_motion/weighted-vest-squat-source/replacement-screen"
ORDINALS = range(194, 267)
FPS = 30


def test_full_cut_duration_rejects_missing_exposure_and_clock_tick():
    clock = {
        "outputFrameCount": 91, "outputFps": 30000 / 1001,
        "cropStartSeconds": 28.762066666666667, "cropEndSeconds": 31.798433333333333,
        "exactOrdinalInterval": {
            "sourcePtsTicks": [ordinal * 1001 for ordinal in range(862, 953)],
            "sourceTimeBase": "1/30000",
        },
    }
    duration = clock["cropEndSeconds"] - clock["cropStartSeconds"]
    assert full_cut_interval_matches_clock(clock, 0, duration)
    assert not full_cut_interval_matches_clock(clock, 0, duration - 1001 / 30000)
    assert not full_cut_interval_matches_clock(clock, 0, duration + 1 / 30000)


def test_legacy_phase_requires_camera_proof(tmp_path):
    # The archived E3 phase predates mandatory camera verification. When the
    # export is installed, check its real decoded ledger and original receipt.
    phase = SOURCE / "exact-source-pose/segment_detection/exact_source_phase_validation.json"
    metrics = {"passed": True, "validationPolicyVersion": 66}
    if phase.is_file():
        metrics = read(phase)["metrics"]
        video = SOURCE / "fDCZJagAB_I-194-266.mp4"
        clock = read(bake.source_frame_clock_path_for_video(video))
        for key in ("sourceVideoPath", "outputVideoPath"):
            clock[key] = str(SOURCE / PureWindowsPath(clock[key]).name)
        sidecar = tmp_path / "retained-clock.json"
        bake.write_json_atomic(sidecar, clock)
        verified = load_verified_source_frame_clock(sidecar, expected_video_path=video)
        assert verified["exactOrdinalInterval"]["sourceOrdinals"] == list(ORDINALS)
        assert verified["outputVideoSha256"] == metrics["sourceVideoSha256"]
    assert exact_camera_rejection_reasons(metrics) == ["source_scene_camera_unverified"]
    assert not bake.exact_source_validation_effectively_passed(metrics)


def test_pending_projection_preserves_retained_evidence_and_rejects_observed_contacts():
    candidate = {
        "source": "source_pose_stationary_ankle_excluding_observed_airborne",
        "supportKind": "foot", "contactMotion": "stationary",
        "anchorKind": "ankle", "jointName": "left_ankle",
    }
    retained = {"contacts": [candidate], "footPatchEvidence": {"available": True}}
    assert support.pending_unobserved_foot_evidence(retained) == {**retained, "contacts": []}
    assert retained["contacts"] == [candidate]
    assert support.pending_unobserved_foot_evidence(
        {**retained, "supportContacts": [{**candidate, "source": "observed"}]},
    ) is None


def read(path):
    return json.loads(path.read_bytes())


def pin(path):
    return {"path": str(path), "sha256": bake.file_sha256(path)}


def squat_contract():
    endpoint = dict(supportMode="standing", handHeight="hip", torsoOrientation="upright",
                    kneeState="extended", stance="shoulder_width")
    return normalize_exercise_motion_contract(
        dict(movementType="repetition", groundContactMode="continuous", implementSupportMode="none",
             completionMode="return_to_start", requiresReturnToStart=True,
             startPoseConstraints=endpoint, endPoseConstraints=endpoint,
             validStartState="Standing upright on both feet", validEndState="Standing upright on both feet",
             requiredPhases=["Bend hips and knees", "Return to standing"],
             primaryMovingRegions=["hips"], referenceRegions=["feet"], primaryAxis="vertical",
             motionPattern="joint_flex_extend", mustBeVisibleRegions=["hips", "knees", "feet", "torso"],
             excludedSetupOrCleanup=["approach"]),
        exercise=bake.ExerciseEntry(exercise_id="squat", name="Squat", slug="squat"), source="test")


def make_video(directory):
    """Use a nonzero parent offset and occluded heels so only the ankle rays resolve."""
    parent = directory / "parent.mp4"
    video = directory / "squat.mp4"
    width, height, count = 320, 320, len(ORDINALS)
    frames, samples = [], []
    writer = cv2.VideoWriter(str(parent), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (width, height))
    try:
        assert writer.isOpened()
        for _ in range(ORDINALS.start):
            writer.write(np.zeros((height, width, 3), np.uint8))
        for i in range(count):
            time = i / FPS
            depth = .16 * math.sin(math.pi * i / (count - 1)) ** 2
            joints, feet = {}, {}
            image = np.full((height, width, 3), 110, np.uint8)
            for side, sign in (("left", -1), ("right", 1)):
                x = .5 + sign * .10
                for joint, y in (("shoulder", .20 + depth), ("elbow", .34 + depth),
                                 ("wrist", .48 + depth), ("hip", .48 + depth),
                                 ("knee", .69 + depth / 2), ("ankle", .90)):
                    joints[f"{side}_{joint}"] = [x, y, .99]
                for part, xy in (("ankle", [x, .90]), ("toe", [x + sign * .05, .94])):
                    feet[f"{side}_{part}"] = {"image": xy, "confidence": .99}
            for x, y, _ in joints.values():
                cv2.circle(image, (round(width * x), round(height * y)), 4, (255, 255, 255), -1)
            writer.write(image)
            frames.append(dict(timeSeconds=time, keypoints=joints))
            samples.append(dict(timeSeconds=time, joints=feet))
    finally:
        writer.release()
    with patch("exercise_motion_pkg.video_materialization_cache.default_video_materialization_cache_dir",
               return_value=directory / "materialization"):
        assert bake._materialize_irregular_source_interval(
            source_path=parent, output_path=video, start_seconds=ORDINALS.start / FPS,
            end_seconds=ORDINALS.stop / FPS, required_frame_indices=list(ORDINALS),
        )
    digest = bake.file_sha256(video)
    pose = SimpleNamespace(payload=dict(
        imageWidth=width, imageHeight=height, sampledFrameCount=count, maxSignificantPersonCount=1,
        singlePersonRatio=1., multiPersonRatio=0., sampleFps=FPS, dominantPoseSamples=frames))
    landmarks = dict(available=True, source="mediapipe_full_heel_forefoot", frames=samples,
                     sourceVideoSha256=digest, fps=FPS, imageWidth=width, imageHeight=height)
    return video, pose, landmarks


def phase_fixture(directory):
    contract = squat_contract()
    video, pose, landmarks = make_video(directory)
    cache = directory / "phase.json"
    with (
        patch.object(bake, "run_yolo_pose_prefilter", return_value=pose),
        patch.object(bake, "observe_foot_landmarks", return_value=landmarks),
    ):
        metrics = bake.validate_exact_pre_reconstruction_source_video(
            source_video_path=video, exercise_name=contract["exerciseName"],
            exercise_motion_contract=contract, cache_path=cache)
    assert bake.exact_source_validation_effectively_passed(metrics)
    return video, cache, contract


def review_fixture(directory, video, contract, duration):
    # Simulate the reviewer only. Checkpoint loading, payload equality, video,
    # phase, canonical execution evidence and clock validation stay in production.
    review = directory / "review.json"
    checkpoint = directory / "checkpoint.json"
    inventory = [dict(sampling="uniform", sourceVideoSha256=bake.file_sha256(video),
                      timestampSeconds=t) for t in (0., 1., 2.)]
    key = hashlib.sha256(bake.canonical_json_text(inventory).encode()).hexdigest()
    execution = dict(passed=True, response={"squat": "observed"}, boundEvidence=inventory,
                     executionEvidenceSha256=key)
    payload = dict(sourceReviewCache={"key": key}, exerciseMotionContract=contract, passed=True,
                   reviewStatus="passed", sourceEvidencePolicyVersion=POLICY_VERSION,
                   missingEvidenceReasons=[], rejectionReasons=[], sourceIntervalSeconds=[0., duration],
                   frameInventory=inventory, gates={"structuredEvidence": {
                       "passed": True, "correction": {"executionSequence": execution}}})
    bake.write_json_atomic(review, payload)
    save_stage(checkpoint, key, payload, [review])
    return review, checkpoint


@pytest.fixture(scope="module")
def source_cut(tmp_path_factory):
    directory = tmp_path_factory.mktemp("connected-cut")
    video, phase, contract = phase_fixture(directory)
    duration = len(ORDINALS) / FPS
    review, checkpoint = review_fixture(directory, video, contract, duration)
    contract_json = directory / "contract.json"
    bake.write_json_atomic(contract_json, {"contract": contract})
    return video, phase, review, checkpoint, contract_json


@pytest.fixture
def exact_cut(tmp_path, source_cut):
    workspace = tmp_path
    source, phase, review, checkpoint, contract_json = source_cut
    contract = read(contract_json)["contract"]
    candidate = bake.RankedCandidate(
        0, 0, "squat", contract["exerciseName"], "squat",
        {"id": "synthetic", "exerciseMotionContract": contract},
    )
    cut_workspace = workspace / candidate.workspace_slug
    cut = cut_workspace / "input/selected_segment.mp4"
    cut.parent.mkdir(parents=True)
    shutil.copyfile(source, cut)
    clock_path = bake.rebind_existing_source_frame_clock_for_video_copy(
        source_video_path=source, output_video_path=cut, transform="byte_identical_copy",
    )
    assert clock_path is not None
    clock = load_verified_source_frame_clock(clock_path, expected_video_path=cut)
    assert clock["exactOrdinalInterval"]["sourceOrdinals"] == list(ORDINALS)
    duration = clock["outputFrameCount"] / clock["outputFps"]
    bake.write_pre_reconstruction_source_selection_manifest(
        ranked_candidate=candidate, candidate_workspace=cut_workspace,
        source_video_path=Path(clock["sourceVideoPath"]), detection_source_video_path=cut,
        source_window=bake.DetectionWindow(index=0, start_seconds=0, end_seconds=duration),
        detection_source_offset_seconds=clock["frames"][0]["sourceTimeSec"], source_chunk_hint=None,
        ranking=None, render_seconds=0, vlm_seconds=0, exercise_motion_contract=contract,
        source_detection_result=None, chunk_estimate=None, segment_settings=None,
    )
    selection = cut_workspace / "segment_detection/segment_selection.json"
    reference = selection.with_name("exact_source_pose_reference.json")
    metrics = read(phase)["metrics"]
    shutil.copyfile(metrics["sourcePoseReferencePath"], reference)
    evidence_path = selection.with_name("pending-foot-evidence.json")
    evidence = metrics["sourceFootSupportEvidence"]
    bake.write_json_atomic(evidence_path, evidence)
    manifest = read(selection)
    manifest.update(
        selectedSpan={"startSeconds": 0, "endSeconds": duration},
        exactSourcePhaseValidation={
            **metrics, "sourcePoseReferencePath": str(reference), "sourcePoseReferencePromoted": True,
        },
        connectedExactCutReview={
            **pin(review), "productionCheckpoint": pin(checkpoint), "phaseReceipt": pin(phase),
            "clockSha256": bake.file_sha256(clock_path), "pendingFootEvidence": pin(evidence_path),
        },
    )
    bake.write_json_atomic(selection, manifest)
    request = bake.BakeAndRankRequest(
        candidates_json=contract_json, workspace=workspace,
        body_model_root=workspace / "body_models",
        reuse_reconstruction_cache=False,
    )
    return candidate, request, cut, selection, evidence_path, reference, contract


class ReachedExclusiveReconstruction(Exception):
    pass


def stop_before_gpu(invoke):
    assert invoke.__name__ == "invoke_reconstruction"
    assert invoke.__code__.co_filename.endswith("pipeline.py")
    raise ReachedExclusiveReconstruction


def test_exact_producer_reaches_exclusive_and_reproduces_old_cycle(exact_cut, monkeypatch):
    candidate, request, cut, selection, evidence_path, reference, contract = exact_cut
    manifests = read(selection)
    evidence = read(evidence_path)
    pose = bake.load_verified_source_pose_reference(reference, cut)
    real_producer = support.produce_pending_foot_reconstruction_stage
    observed = []

    def capture(*args, **kwargs):
        stage = real_producer(*args, **kwargs)
        observed.append(stage)
        return stage

    monkeypatch.setattr(support, "produce_pending_foot_reconstruction_stage", capture)
    with pytest.raises(ReachedExclusiveReconstruction):
        bake.generate_candidate_motion(
            candidate, request=request, prepared_video_path=cut,
            run_reconstruction_exclusive=stop_before_gpu,
        )
    plan = observed[0]["footReconstructionHypotheses"]
    assert plan["sourceManifestSha256"] == bake.file_sha256(selection)
    assert plan["optionalSupportObservation"] == "missing"
    assert plan["sourceApproval"] is plan["geometryApproval"] is plan["acceptanceEligible"] is False
    assert all({row["hypothesis"] for row in foot["windows"]} == {"stance_unresolved"}
               for foot in plan["feet"].values())
    with pytest.raises(ValueError, match="unresolved stance"):
        monkeypatch.setattr(support, "produce_pending_foot_reconstruction_stage",
                            lambda *args, **kwargs: {**observed[0], "footReconstructionHypotheses": {
                                **plan, "sourceManifestSha256": "0" * 64}})
        bake.generate_candidate_motion(candidate, request=request, prepared_video_path=cut,
                                       run_reconstruction_exclusive=stop_before_gpu)

    connected = manifests["connectedExactCutReview"]
    connected.pop("pendingFootEvidence")
    stage_path = evidence_path.with_name("legacy-stage.json")
    bake.write_json_atomic(stage_path, {"evidence": evidence})
    connected["pendingSupport"] = pin(stage_path)
    bake.write_json_atomic(selection, manifests)
    stage = real_producer(
        cut.parent.parent, cut, contract, evidence, pose,
        source_pose_reference={"sourceVideoSha256": bake.file_sha256(cut), "pose": pose},
        contract_status=bake.body_support_contract_evidence_status(
            contract, evidence, source_pose=pose, selected_video_path=cut,
        ), steps=[],
    )
    assert support._reconstruction_only_pending_support_is_valid(
        stage, selected_video=cut, source_pose_reference_path=reference, contract=contract,
    )
    bake.write_json_atomic(stage_path, stage)
    connected["pendingSupport"] = pin(stage_path)
    bake.write_json_atomic(selection, manifests)
    with pytest.raises(ValueError, match="reconstruction-only entry validation"):
        bake.generate_candidate_motion(candidate, request=request, prepared_video_path=cut,
                                       run_reconstruction_exclusive=stop_before_gpu)


@pytest.mark.parametrize("target, reason", [
    ("manifest", "connected_review_does_not_cover_full_cut"),
    ("evidence", "connected_review_input_changed"),
    ("repinned_evidence", "connected_pending_foot_evidence_not_from_phase"),
    ("video", "selected_segment_bytes_changed_since_source_selection"),
    ("clock", "connected_review_clock_changed"),
    ("contract", "source_selection_target_or_contract_mismatch"),
    ("observed", "differs from retained evidence"),
    ("relocated_video", "selected_segment_bytes_changed_since_source_selection"),
    ("relocated_clock", "connected_selected_cut_clock_mapping_changed"),
    ("checkpoint", "connected_production_checkpoint_changed"),
])
def test_exact_raw_entry_rejects_tamper(exact_cut, target, reason):
    candidate, request, cut, selection, evidence_path, _, _ = exact_cut
    manifest = read(selection)
    kwargs = {}
    if target == "manifest":
        clock = read(bake.source_frame_clock_path_for_video(cut))
        manifest["selectedSpan"]["endSeconds"] -= 1 / clock["outputFps"]
        bake.write_json_atomic(selection, manifest)
    elif target == "checkpoint":
        connected = manifest["connectedExactCutReview"]
        record = read(Path(connected["productionCheckpoint"]["path"]))
        record["payload"]["passed"] = False
        changed = selection.with_name("changed-checkpoint.json")
        bake.write_json_atomic(changed, record)
        connected["productionCheckpoint"] = pin(changed)
        bake.write_json_atomic(selection, manifest)
    elif target.startswith("relocated_"):
        original = cut
        cut = cut.with_name("relocated.mp4")
        shutil.copyfile(original, cut)
        sidecar = bake.rebind_existing_source_frame_clock_for_video_copy(
            source_video_path=original, output_video_path=cut, transform="byte_identical_copy",
        )
        assert sidecar is not None
        if target == "relocated_video":
            with cut.open("ab") as stream:
                stream.write(b"foreign bytes")
        else:
            clock = read(sidecar)
            clock["outputPtsVerification"]["originPtsSec"] += 1
            bake.write_json_atomic(sidecar, clock)
        manifest["selectedSegmentPath"] = str(cut)
        bake.write_json_atomic(selection, manifest)
    elif target == "video":
        with cut.open("ab") as stream:
            stream.write(b"changed")
    elif target == "clock":
        with bake.source_frame_clock_path_for_video(cut).open("ab") as stream:
            stream.write(b" ")
    elif target == "contract":
        manifest["exerciseMotionContract"]["groundContactMode"] = "intermittent"
        bake.write_json_atomic(selection, manifest)
    elif target == "observed":
        kwargs["source_foot_support_evidence"] = {
            **read(evidence_path), "supportContacts": [{"source": "observed"}],
        }
    else:
        evidence = read(evidence_path)
        evidence["sourceVideoSha256"] = "0" * 64
        bake.write_json_atomic(evidence_path, evidence)
        if target == "repinned_evidence":
            manifest["connectedExactCutReview"]["pendingFootEvidence"] = pin(evidence_path)
            manifest["exactSourcePhaseValidation"]["sourceFootSupportEvidence"] = evidence
            bake.write_json_atomic(selection, manifest)
    with pytest.raises(ValueError, match=reason):
        bake.generate_candidate_motion(candidate, request=request, prepared_video_path=cut,
                                       run_reconstruction_exclusive=stop_before_gpu, **kwargs)
