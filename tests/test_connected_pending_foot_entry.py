"""Replays the retained production cut without submitting GPU or observer work."""

import json
import shutil
from pathlib import Path

import pytest

from exercise_motion_pkg import bake_and_rank as bake
from exercise_motion_pkg import source_support_stage as support
from exercise_motion_pkg.source_frame_clock import (
    full_cut_interval_matches_clock,
    load_verified_source_frame_clock,
)
from exercise_motion_pkg.wave_pipeline import _reconstruction_only_pending_support_is_valid


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "build/exercise_motion/weighted-vest-squat-source/replacement-screen"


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


def prepare(workspace):
    source = SOURCE / "fDCZJagAB_I-194-266.mp4"
    phase = SOURCE / "exact-source-pose/segment_detection/exact_source_phase_validation.json"
    review = SOURCE / "v2924-production-qualification/semantic-equipment.json"
    checkpoint = next(review.parent.glob("source-review-cache/*/checkpoint.json"))
    contract_json = SOURCE.parent / "normal-source-review/contract-generation.json"
    contract = read(contract_json)["contract"]
    candidate = bake.RankedCandidate(
        0, 0, "weighted-vest-squat", contract["exerciseName"], "weighted-vest-squat",
        {"id": "fDCZJagAB_I", "exerciseMotionContract": contract},
    )
    cut_workspace = workspace / candidate.workspace_slug
    cut = cut_workspace / "input/selected_segment.mp4"
    cut.parent.mkdir(parents=True)
    shutil.copyfile(source, cut)
    bake.rebind_existing_source_frame_clock_for_video_copy(
        source_video_path=source, output_video_path=cut, transform="byte_identical_copy",
    )
    clock_path = bake.source_frame_clock_path_for_video(cut)
    clock = load_verified_source_frame_clock(clock_path, expected_video_path=cut)
    assert clock["exactOrdinalInterval"]["sourceOrdinals"] == list(range(194, 267))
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
        body_model_root=ROOT / "third_party/GVHMR/inputs/checkpoints/body_models",
        reuse_reconstruction_cache=False,
    )
    return candidate, request, cut, selection, evidence_path, reference, contract


@pytest.fixture
def exact_cut(tmp_path):
    if not (SOURCE / "fDCZJagAB_I-194-266.mp4").is_file():
        pytest.skip("Retained E3 source is not installed")
    return prepare(tmp_path)


class ReachedExclusiveReconstruction(Exception):
    pass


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

    def stop_before_gpu(invoke):
        assert invoke.__name__ == "invoke_reconstruction"
        assert invoke.__code__.co_filename.endswith("pipeline.py")
        raise ReachedExclusiveReconstruction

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
        bake.generate_candidate_motion(candidate, request=request, prepared_video_path=cut)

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
    assert _reconstruction_only_pending_support_is_valid(
        stage, selected_video=cut, source_pose_reference_path=reference, contract=contract,
    )
    bake.write_json_atomic(stage_path, stage)
    connected["pendingSupport"] = pin(stage_path)
    bake.write_json_atomic(selection, manifests)
    with pytest.raises(ValueError, match="reconstruction-only entry validation"):
        bake.generate_candidate_motion(candidate, request=request, prepared_video_path=cut)


@pytest.mark.parametrize("target", [
    "manifest", "evidence", "repinned_evidence", "video", "clock", "contract", "observed",
    "relocated_video", "relocated_clock",
])
def test_exact_raw_entry_rejects_tamper(exact_cut, target):
    candidate, request, cut, selection, evidence_path, _, _ = exact_cut
    manifest = read(selection)
    kwargs = {}
    if target == "manifest":
        clock = read(bake.source_frame_clock_path_for_video(cut))
        manifest["selectedSpan"]["endSeconds"] -= 1 / clock["outputFps"]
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
        kwargs["source_foot_support_evidence"] = read(SOURCE / "v2931-support-only/support.json")["evidence"]
    else:
        evidence = read(evidence_path)
        evidence["sourceVideoSha256"] = "0" * 64
        bake.write_json_atomic(evidence_path, evidence)
        if target == "repinned_evidence":
            manifest["connectedExactCutReview"]["pendingFootEvidence"] = pin(evidence_path)
            manifest["exactSourcePhaseValidation"]["sourceFootSupportEvidence"] = evidence
            bake.write_json_atomic(selection, manifest)
    with pytest.raises(ValueError, match="Exact connected cut is not cleared|differs from retained evidence"):
        bake.generate_candidate_motion(candidate, request=request, prepared_video_path=cut, **kwargs)
