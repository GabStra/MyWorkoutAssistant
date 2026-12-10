from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

import pytest
from PIL import Image

from exercise_motion_pkg import bake_and_rank as bake
from exercise_motion_pkg.source_review_authority import SOURCE_REVIEW_AUTHORITY_VERSION


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(64 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _retained_fixture(tmp_path: Path):
    retained = tmp_path / "retained"
    detection = retained / "segment_detection"
    inputs = retained / "input"
    detection.mkdir(parents=True)
    inputs.mkdir()
    source = retained / "source" / "source.mp4"
    source.parent.mkdir()
    source.write_bytes(b"retained original source")
    selected = inputs / "selected_segment.mp4"
    selected.write_bytes(b"exact approved interval")
    contract = {
        "schemaVersion": 1,
        "exerciseName": "Test Movement",
        "advisoryText": "Perform the defined movement through its full range.",
        "completionMode": "distinct_end_state",
        "movementType": "repetition",
        "definingAction": "Squat down and return to standing.",
        "groundContactMode": "continuous",
        "motionContext": {"exerciseDefinition": {"review": {
            "approvedAtUtc": "2026-10-27T09:15:00+02:00",
        }}},
    }
    ranking_payload = {
        "sourceCutOriginalVideoSha256": _sha(source),
        "sourceCutOriginalVideoSha256After": _sha(source),
        "sourceCutOriginalVideoPath": str(source.resolve()),
        "sourceCutReviewVideoSha256": _sha(source),
        "sourceCutReviewVideoSha256After": _sha(source),
        "sourceCutReviewVideoPath": str(source.resolve()),
        "sourceReviewAuthorityVersion": SOURCE_REVIEW_AUTHORITY_VERSION,
        "selectedCandidateId": "A",
        "selected_section_start_seconds": 1.0,
        "selected_section_end_seconds": 3.0,
    }
    selection = {
        "role": "pre_reconstruction_validated_source_cut",
        "sourceSelectionPolicyVersion": bake.SOURCE_SELECTION_POLICY_VERSION,
        "sourcePrepReason": "pre_reconstruction_source_window_choice",
        "preReconstructionSourceValidationEnabled": True,
        "sourceVideoPath": str(source.resolve()),
        "selectedSegmentPath": str(selected.resolve()),
        "selectedSegmentSha256": _sha(selected),
        "exerciseName": "Test Movement",
        "exerciseMotionContractEnabled": True,
        "exerciseMotionContract": contract,
        "selectedSpan": {"startSeconds": 1.0, "endSeconds": 3.0, "confidence": 0.95},
        "selectedSpanInOriginalSource": {"startSeconds": 1.0, "endSeconds": 3.0, "confidence": 0.95},
        "sourceCutRanking": {
            "score": 0.5,
            "rawResponse": "structured approval retained",
            "reasons": ["source_candidate_scorecard_passed"],
            "payload": ranking_payload,
        },
        "exactSourcePhaseValidation": {
            "passed": True,
            "required": False,
            "validationPolicyVersion": bake.EXACT_SOURCE_PHASE_VALIDATION_POLICY_VERSION,
        },
    }
    selection_path = detection / "segment_selection.json"
    selection_path.write_text(json.dumps(selection), encoding="utf-8")
    phase = {
        "metrics": {
            "passed": True,
            "required": False,
            "validationPolicyVersion": bake.EXACT_SOURCE_PHASE_VALIDATION_POLICY_VERSION,
            "sourceVideoPath": str(selected.resolve()),
        }
    }
    (detection / "exact_source_phase_validation.json").write_text(json.dumps(phase), encoding="utf-8")
    (detection / "exact_source_pose_reference.json").write_text(json.dumps({"pose": {"frames": []}}), encoding="utf-8")
    reference = {
        "schemaVersion": 1,
        "workspace": str(retained.resolve()),
        "videoId": "video-1",
        "exerciseId": "exercise-1",
        "exerciseName": "Test Movement",
        "sourceVideoSha256": _sha(source),
        "segmentSelectionSha256": _sha(selection_path),
        "selectedSegmentSha256": _sha(selected),
        "exerciseMotionContractSha256": bake.exercise_motion_contract_prompt_sha256(contract),
    }
    return retained, contract, reference


def _patch_existing_authority(monkeypatch):
    monkeypatch.setattr(bake, "source_cut_ranking_has_vlm_approval", lambda _ranking: True)
    monkeypatch.setattr(bake, "cached_source_selection_matches_validation_mode", lambda *a, **k: True)
    monkeypatch.setattr(
        bake,
        "pre_reconstruction_source_interval_authority",
        lambda **_kwargs: {"authoritative": True, "reason": "fixture_current"},
    )


def _candidate_for_retained(retained: Path, reference: dict):
    return bake.RankedCandidate(
        exercise_index=0,
        candidate_rank=0,
        exercise_id="exercise-1",
        exercise_name="Test Movement",
        exercise_slug="test-movement",
        candidate={
            "videoId": "video-1",
            "videoPath": str((retained / "source" / "source.mp4").resolve()),
            "retainedSourceInterval": reference,
        },
    )


def _set_saved_contract(retained: Path, contract: dict, reference: dict) -> None:
    selection_path = retained / "segment_detection" / "segment_selection.json"
    selection = json.loads(selection_path.read_text(encoding="utf-8"))
    selection["exerciseMotionContract"] = contract
    selection_path.write_text(json.dumps(selection), encoding="utf-8")
    reference["segmentSelectionSha256"] = _sha(selection_path)
    reference["exerciseMotionContractSha256"] = bake.exercise_motion_contract_prompt_sha256(contract)


@pytest.mark.parametrize(
    ("attempt_mode", "expected_interval"),
    [
        (None, None),
        (bake.TERMINAL_SETTLE_TRIM_ATTEMPT_MODE, (8.0, 10.2)),
    ],
)
def test_prepare_candidate_input_video_keeps_unverified_hint_out_of_boundary_discovery(
    tmp_path: Path, monkeypatch, attempt_mode, expected_interval,
):
    """A routing hint cannot clip a later return phase before discovery."""
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source through 10.67 seconds")
    candidate_data = {
        "videoPath": str(source),
        "sourceWindowHint": {
            "startSeconds": 8.0,
            "endSeconds": 10.2,
            "score": 0.95,
        },
    }
    if attempt_mode is not None:
        candidate_data["sourceWindowAttemptMode"] = attempt_mode
    candidate = bake.RankedCandidate(
        exercise_index=0,
        candidate_rank=0,
        exercise_id="movement",
        exercise_name="Movement",
        exercise_slug="movement",
        candidate=candidate_data,
    )
    request = bake.BakeAndRankRequest(
        candidates_json=tmp_path / "candidates.json",
        workspace=tmp_path / "workspace",
        body_model_root=None,
        pre_reconstruction_source_validation=False,
        detect_source_segment=True,
    )
    monkeypatch.setattr(bake, "copy_or_download_candidate_source", lambda *_a, **_k: source)
    trims = []

    def fake_trim_video(**kwargs):
        trims.append((kwargs["start_seconds"], kwargs["end_seconds"]))
        output = Path(kwargs["output_path"])
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"hint-only clip")
        return output

    monkeypatch.setattr(bake, "trim_video", fake_trim_video)
    observed_detection_inputs = []
    direct_hint_intervals = []

    def fake_trim_ranked_hint(**kwargs):
        direct_hint_intervals.append((
            kwargs["source_chunk_hint"].start_seconds,
            kwargs["source_chunk_hint"].end_seconds,
        ))
        output = Path(kwargs["candidate_workspace"]) / "input" / "selected_segment.mp4"
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"authoritative retry interval")
        return output

    monkeypatch.setattr(bake, "trim_ranked_source_chunk_hint", fake_trim_ranked_hint)

    def fake_detect_exercise_segment(**kwargs):
        observed_detection_inputs.append(Path(kwargs["video_path"]))
        raise RuntimeError("controlled stop after inspecting discovery input")

    monkeypatch.setattr(bake, "detect_exercise_segment", fake_detect_exercise_segment)
    monkeypatch.setattr(
        bake,
        "write_source_chunk_hint_segment_fallback",
        lambda **_kwargs: pytest.fail("unverified hint must not replace failed full-source discovery"),
    )
    if expected_interval is None:
        with pytest.raises(RuntimeError, match="controlled stop"):
            bake.prepare_candidate_input_video(
                candidate,
                request=request,
                source_cut_caption_images=lambda **_kwargs: "{}",
            )
        assert len(observed_detection_inputs) == 1
        assert observed_detection_inputs[0] == source
        assert trims == []
        assert direct_hint_intervals == []
    else:
        selected = bake.prepare_candidate_input_video(
            candidate,
            request=request,
            source_cut_caption_images=lambda **_kwargs: "{}",
        )
        assert selected.read_bytes() == b"authoritative retry interval"
        assert observed_detection_inputs == []
        assert direct_hint_intervals == [expected_interval]


def test_cached_hinted_discovery_requires_current_context_but_exact_paths_do_not(tmp_path):
    data = {"sourceWindowHint": {"startSeconds": 8.0, "endSeconds": 10.2}}
    candidate = bake.RankedCandidate(
        exercise_index=0, candidate_rank=0, exercise_id="movement",
        exercise_name="Movement", exercise_slug="movement", candidate=data,
    )
    request = bake.BakeAndRankRequest(
        candidates_json=tmp_path / "candidates.json", workspace=tmp_path / "workspace",
        body_model_root=None, detect_source_segment=True,
    )
    assert not bake.cached_discovery_context_is_current({}, candidate, request)
    assert bake.cached_discovery_context_is_current(
        {"sourceDiscoveryContextVersion": bake.SOURCE_DISCOVERY_CONTEXT_VERSION}, candidate, request)
    data["sourceWindowAttemptMode"] = bake.TERMINAL_SETTLE_TRIM_ATTEMPT_MODE
    assert bake.cached_discovery_context_is_current({}, candidate, request)
    data.pop("sourceWindowAttemptMode")
    assert bake.cached_discovery_context_is_current(
        {}, candidate, replace(request, detect_source_segment=False))


def test_prepare_rediscovers_old_cached_hinted_cut(tmp_path, monkeypatch):
    from exercise_motion_pkg import source_frame_clock

    source = tmp_path / "source.mp4"
    source.write_bytes(b"complete source")
    candidate = bake.RankedCandidate(
        exercise_index=0, candidate_rank=0, exercise_id="movement",
        exercise_name="Movement", exercise_slug="movement",
        candidate={"videoPath": str(source), "sourceWindowHint": {
            "startSeconds": 8.0, "endSeconds": 10.2, "score": 0.95}},
    )
    request = bake.BakeAndRankRequest(
        candidates_json=tmp_path / "candidates.json", workspace=tmp_path / "workspace",
        body_model_root=None, detect_source_segment=True, reuse_reconstruction_cache=True,
        pre_reconstruction_source_validation=False,
    )
    workspace = request.workspace / candidate.workspace_slug
    selected = workspace / "input" / "selected_segment.mp4"
    selected.parent.mkdir(parents=True)
    selected.write_bytes(b"old short cut")
    source_frame_clock.source_frame_clock_path_for_video(selected).write_text("{}")
    selection = workspace / "segment_detection" / "segment_selection.json"
    selection.parent.mkdir(parents=True)
    selection.write_text(json.dumps({
        "selectedSegmentSourceVideoSha256": source_frame_clock.sha256_file(source),
    }))
    monkeypatch.setattr(bake, "copy_or_download_candidate_source", lambda *_a, **_k: source)
    monkeypatch.setattr(source_frame_clock, "load_verified_source_frame_clock", lambda *_a, **_k: {})
    monkeypatch.setattr(bake, "cached_source_selection_matches_validation_mode", lambda *_a, **_k: True)
    monkeypatch.setattr(bake, "cached_source_selection_meets_minimum_duration", lambda *_a, **_k: True)
    seen = []
    def detect(**kwargs):
        seen.append(kwargs["video_path"])
        raise RuntimeError("reached fresh discovery")
    monkeypatch.setattr(bake, "detect_exercise_segment", detect)
    with pytest.raises(RuntimeError, match="reached fresh discovery"):
        bake.prepare_candidate_input_video(
            candidate, request=request, source_cut_caption_images=lambda **_kwargs: "{}")
    assert seen == [source]


def test_retained_interval_reuses_exact_cut_without_downloading_or_redetecting(tmp_path, monkeypatch):
    _retained, contract, reference = _retained_fixture(tmp_path)
    _patch_existing_authority(monkeypatch)
    monkeypatch.setattr(bake, "exercise_motion_contract_from_candidate", lambda _candidate: contract)
    monkeypatch.setattr(bake, "copy_or_download_candidate_source", lambda *a, **k: pytest.fail("source download unexpectedly ran"))
    monkeypatch.setattr(
        bake,
        "validate_exact_source_with_cached_gpu_handoff",
        lambda **kwargs: {"passed": True, "metrics": {"passed": True}},
    )
    monkeypatch.setattr(bake, "promote_and_require_exact_source_phase_validation", lambda **_kwargs: None)
    candidate = bake.RankedCandidate(
        exercise_index=0,
        candidate_rank=0,
        exercise_id="exercise-1",
        exercise_name="Test Movement",
        exercise_slug="test-movement",
        candidate={"videoId": "video-1", "videoPath": str((_retained / "source" / "source.mp4").resolve()), "retainedSourceInterval": reference},
    )
    request = bake.BakeAndRankRequest(
        candidates_json=tmp_path / "candidates.json",
        workspace=tmp_path / "bake",
        body_model_root=None,
        pre_reconstruction_source_validation=True,
    )

    selected = bake.prepare_candidate_input_video(candidate, request=request)

    assert selected == request.workspace / candidate.workspace_slug / "input" / "selected_segment.mp4"
    assert selected.read_bytes() == b"exact approved interval"
    receipt = json.loads((selected.parent.parent / "segment_detection" / "segment_selection.json").read_text())
    assert receipt["selectedSegmentPath"] == str(selected.resolve())
    imported = json.loads((selected.parent.parent / "segment_detection" / "retained_source_interval_import.json").read_text())
    assert imported["videoId"] == "video-1"


def test_retained_interval_imports_authoritative_embedded_phase_evidence(tmp_path, monkeypatch):
    retained, contract, reference = _retained_fixture(tmp_path)
    _patch_existing_authority(monkeypatch)
    (retained / "segment_detection" / "exact_source_phase_validation.json").unlink()
    candidate = _candidate_for_retained(retained, reference)
    destination = tmp_path / "imported"

    selected = bake.materialize_retained_source_interval(
        candidate, candidate_workspace=destination, exercise_motion_contract=contract,
    )

    phase = json.loads((destination / "segment_detection" / "exact_source_phase_validation.json").read_text())
    assert phase["passed"] is True
    assert phase["validationPolicyVersion"] == bake.EXACT_SOURCE_PHASE_VALIDATION_POLICY_VERSION
    assert phase["sourceVideoPath"] == str(selected.resolve())
    assert not (retained / "segment_detection" / "exact_source_phase_validation.json").exists()


def test_retained_interval_hash_mismatch_stays_unresolved(tmp_path, monkeypatch):
    _retained, contract, reference = _retained_fixture(tmp_path)
    _patch_existing_authority(monkeypatch)
    reference["selectedSegmentSha256"] = "0" * 64
    candidate = bake.RankedCandidate(
        exercise_index=0,
        candidate_rank=0,
        exercise_id="exercise-1",
        exercise_name="Test Movement",
        exercise_slug="test-movement",
        candidate={"videoId": "video-1", "videoPath": str((_retained / "source" / "source.mp4").resolve()), "retainedSourceInterval": reference},
    )

    with pytest.raises(ValueError, match="approved segment bytes changed"):
        bake.materialize_retained_source_interval(
            candidate,
            candidate_workspace=tmp_path / "bake" / candidate.workspace_slug,
            exercise_motion_contract=contract,
        )


def test_retained_interval_candidate_video_must_match_approved_original(tmp_path, monkeypatch):
    retained, contract, reference = _retained_fixture(tmp_path)
    _patch_existing_authority(monkeypatch)
    different_source = tmp_path / "different-source.mp4"
    different_source.write_bytes(b"different video under same candidate id")
    candidate = bake.RankedCandidate(
        exercise_index=0,
        candidate_rank=0,
        exercise_id="exercise-1",
        exercise_name="Test Movement",
        exercise_slug="test-movement",
        candidate={
            "videoId": "video-1",
            "videoPath": str(different_source),
            "retainedSourceInterval": reference,
        },
    )

    with pytest.raises(ValueError, match="prepared candidate source video does not match"):
        bake.materialize_retained_source_interval(
            candidate,
            candidate_workspace=tmp_path / "bake" / candidate.workspace_slug,
            exercise_motion_contract=contract,
        )


def test_retained_interval_self_import_preserves_original_selection_receipt(tmp_path, monkeypatch):
    retained, contract, reference = _retained_fixture(tmp_path)
    _patch_existing_authority(monkeypatch)
    candidate = bake.RankedCandidate(
        exercise_index=0,
        candidate_rank=0,
        exercise_id="exercise-1",
        exercise_name="Test Movement",
        exercise_slug="test-movement",
        candidate={
            "videoId": "video-1",
            "videoPath": str((retained / "source" / "source.mp4").resolve()),
            "retainedSourceInterval": reference,
        },
    )
    selection_path = retained / "segment_detection" / "segment_selection.json"
    original_receipt = selection_path.read_bytes()
    original_receipt_sha = _sha(selection_path)

    selected = bake.materialize_retained_source_interval(
        candidate,
        candidate_workspace=retained,
        exercise_motion_contract=contract,
    )

    assert selected == retained / "input" / "selected_segment.mp4"
    assert selection_path.read_bytes() == original_receipt
    assert _sha(selection_path) == original_receipt_sha == reference["segmentSelectionSha256"]


def test_retained_interval_accepts_timezone_equivalent_contract_approval(tmp_path, monkeypatch):
    retained, saved_contract, reference = _retained_fixture(tmp_path)
    _patch_existing_authority(monkeypatch)
    current_contract = deepcopy(saved_contract)
    current_contract["motionContext"]["exerciseDefinition"]["review"]["approvedAtUtc"] = (
        "2026-10-27T07:15:00Z"
    )

    selected = bake.materialize_retained_source_interval(
        _candidate_for_retained(retained, reference),
        candidate_workspace=tmp_path / "new-bake" / "test-movement",
        exercise_motion_contract=current_contract,
    )

    assert selected.read_bytes() == b"exact approved interval"


def test_retained_interval_rejects_changed_motion_contract_pattern(tmp_path, monkeypatch):
    retained, saved_contract, reference = _retained_fixture(tmp_path)
    _patch_existing_authority(monkeypatch)
    changed_contract = deepcopy(saved_contract)
    changed_contract["definingAction"] = "Pull the bar to the chest while standing."

    with pytest.raises(ValueError, match="reviewed exercise configuration no longer matches"):
        bake.materialize_retained_source_interval(
            _candidate_for_retained(retained, reference),
            candidate_workspace=tmp_path / "new-bake" / "test-movement",
            exercise_motion_contract=changed_contract,
        )


def test_retained_interval_accepts_only_provenance_header_change(tmp_path, monkeypatch):
    retained, saved_contract, reference = _retained_fixture(tmp_path)
    _patch_existing_authority(monkeypatch)
    saved_contract["source"] = "llm"
    saved_contract["advisoryText"] = "Source: llm\nComplete: Squat down and return to standing."
    _set_saved_contract(retained, saved_contract, reference)

    current_contract = deepcopy(saved_contract)
    current_contract["source"] = "reused_candidate_contract"
    current_contract["advisoryText"] = (
        "Source: reused candidate contract\nComplete: Squat down and return to standing."
    )

    assert bake.exercise_motion_contract_prompt_sha256(current_contract) != reference[
        "exerciseMotionContractSha256"
    ]
    assert bake.exercise_motion_contract_prompt_identity_matches(saved_contract, current_contract)

    pose_wording = deepcopy(saved_contract)
    pose_wording["validStartState"] = "Standing with the bar across the upper back."
    pose_wording["advisoryText"] = (
        "Source: Standing with the bar across the upper back.\n"
        "Complete: Squat down and return to standing."
    )
    pose_wording_without_header = deepcopy(pose_wording)
    pose_wording_without_header["advisoryText"] = "Complete: Squat down and return to standing."
    assert not bake.exercise_motion_contract_prompt_identity_matches(
        pose_wording,
        pose_wording_without_header,
    )

    selected = bake.materialize_retained_source_interval(
        _candidate_for_retained(retained, reference),
        candidate_workspace=tmp_path / "new-bake" / "test-movement",
        exercise_motion_contract=current_contract,
    )
    assert selected.read_bytes() == b"exact approved interval"


def _exact_child_clearance(retained: Path, contract: dict, reference: dict) -> dict:
    selection_path = retained / "segment_detection" / "segment_selection.json"
    evidence = {
        "authority": "exact_child_semantic_review",
        "candidateId": "D-RETN-1",
        "exerciseName": "Test Movement",
        "exerciseMotionContractPromptSha256":
            bake.exercise_motion_contract_prompt_sha256(contract),
    }
    return {
        "status": "cleared",
        "authority": "exact_child_semantic_review",
        "authorizedCandidateId": "D-RETN-1",
        "confirmedCandidateId": "D-RETN-1",
        "selectedSegmentSha256": reference["selectedSegmentSha256"],
        "sourceManifestSha256": _sha(selection_path),
        "sourceManifestPath": str(selection_path.resolve()),
        "selectedSegmentPath": str(
            (retained / "input" / "selected_segment.mp4").resolve()
        ),
        "sourceCutOriginalVideoSha256": reference["sourceVideoSha256"],
        "sourceCutOriginalVideoPath": str(
            (retained / "source" / "source.mp4").resolve()
        ),
        "reviewedExerciseName": "Test Movement",
        "exerciseMotionContractSha256":
            bake.exercise_motion_contract_prompt_sha256(contract),
        "sourceCutChildSemanticReviewEvidence": evidence,
        "sourceCutChildSemanticReviewEvidenceSha256": hashlib.sha256(
            bake.canonical_json_text(evidence).encode("utf-8")
        ).hexdigest(),
    }


@pytest.mark.parametrize(
    "mutation",
    [
        "missing", "manifest", "selected_bytes", "source", "wrong_child",
        "wrong_contract", "wrong_exercise", "parent_scorecard",
    ],
)
def test_retained_child_import_requires_fresh_child_clearance_bindings(
    tmp_path, monkeypatch, mutation,
):
    retained, contract, reference = _retained_fixture(tmp_path)
    _patch_existing_authority(monkeypatch)
    monkeypatch.setattr(bake, "source_cut_ranking_has_vlm_approval", lambda _ranking: False)
    clearance = _exact_child_clearance(retained, contract, reference)
    if mutation == "missing":
        clearance = {"status": "needs_source_review"}
    elif mutation == "manifest":
        clearance["sourceManifestSha256"] = "0" * 64
    elif mutation == "selected_bytes":
        clearance["selectedSegmentSha256"] = "0" * 64
    elif mutation == "source":
        clearance["sourceCutOriginalVideoSha256"] = "0" * 64
    elif mutation == "wrong_child":
        clearance["sourceCutChildSemanticReviewEvidence"]["candidateId"] = "PARENT"
        clearance["sourceCutChildSemanticReviewEvidenceSha256"] = hashlib.sha256(
            bake.canonical_json_text(
                clearance["sourceCutChildSemanticReviewEvidence"]
            ).encode("utf-8")
        ).hexdigest()
    elif mutation == "wrong_contract":
        clearance["exerciseMotionContractSha256"] = "0" * 64
    elif mutation == "wrong_exercise":
        clearance["reviewedExerciseName"] = "Different Movement"
    elif mutation == "parent_scorecard":
        clearance["authority"] = "source_scorecard_pass"
        clearance["sourceCutChildSemanticReviewEvidence"]["authority"] = (
            "source_scorecard_pass"
        )
    monkeypatch.setattr(
        bake, "source_selection_clearance_for_workspace",
        lambda *args, **kwargs: clearance,
    )

    with pytest.raises(ValueError, match="no current direct scorecard or exact-child clearance"):
        bake.materialize_retained_source_interval(
            _candidate_for_retained(retained, reference),
            candidate_workspace=tmp_path / "imported-child",
            exercise_motion_contract=contract,
        )


def test_retained_child_import_accepts_exact_child_clearance_without_direct_scorecard(
    tmp_path, monkeypatch,
):
    retained, contract, reference = _retained_fixture(tmp_path)
    _patch_existing_authority(monkeypatch)
    monkeypatch.setattr(bake, "source_cut_ranking_has_vlm_approval", lambda _ranking: False)
    clearance = _exact_child_clearance(retained, contract, reference)
    monkeypatch.setattr(
        bake, "source_selection_clearance_for_workspace",
        lambda *args, **kwargs: clearance,
    )

    selected = bake.materialize_retained_source_interval(
        _candidate_for_retained(retained, reference),
        candidate_workspace=tmp_path / "imported-child",
        exercise_motion_contract=contract,
    )

    assert selected.read_bytes() == b"exact approved interval"


def test_staged_resolver_child_import_binds_saved_and_runtime_contract_hashes_separately(
    tmp_path, monkeypatch,
):
    retained, saved_contract, reference = _retained_fixture(tmp_path)
    _patch_existing_authority(monkeypatch)
    monkeypatch.setattr(bake, "source_cut_ranking_has_vlm_approval", lambda _ranking: False)
    request = bake.BakeAndRankRequest(
        candidates_json=tmp_path / "candidates.json",
        workspace=tmp_path / "bake",
        body_model_root=None,
        pre_reconstruction_source_validation=True,
        exercise_motion_contract_enabled=True,
    )
    candidate = _candidate_for_retained(retained, reference)
    candidate.candidate["exerciseMotionContract"] = saved_contract
    serialized_contract = deepcopy(saved_contract)
    serialized_contract["contractPolicyVersion"] = bake.EXERCISE_MOTION_CONTRACT_POLICY_VERSION
    serialized_contract.update(
        status="generated",
        source="llm",
        youtubeQueryAliases=["test movement"],
        definingAction="Squat down and return to standing.",
        completionMode="distinct_end_state",
        movementType="repetition",
        groundContactMode="continuous",
    )
    serialized_contract["motionContext"] = None
    monkeypatch.setattr(
        bake, "exercise_motion_contract_from_candidate",
        lambda _candidate: serialized_contract,
    )
    monkeypatch.setattr(
        bake, "exercise_motion_contract_is_usable",
        lambda contract, **kwargs: isinstance(contract, dict)
        and contract.get("status") == "generated",
    )
    monkeypatch.setattr(
        bake, "exercise_motion_action_definition_review_reason", lambda _contract: None,
    )
    monkeypatch.setattr(bake, "exercise_motion_contract_prompt_identity_matches", lambda *_args: True)
    monkeypatch.setattr(
        bake, "validate_exact_source_with_cached_gpu_handoff",
        lambda **_kwargs: {"passed": True, "metrics": {"passed": True}},
    )
    monkeypatch.setattr(bake, "promote_and_require_exact_source_phase_validation", lambda **_kwargs: None)
    resolver = bake.build_exercise_motion_contract_resolver(
        request=request, caption_images=None,
    )
    runtime_contract = resolver(candidate)
    assert runtime_contract["exerciseMotionContractStatus"] == "reused_candidate_contract"
    assert bake.exercise_motion_contract_prompt_sha256(runtime_contract) != (
        reference["exerciseMotionContractSha256"]
    )
    assert runtime_contract["definingAction"] == saved_contract["definingAction"]
    assert runtime_contract["groundContactMode"] == saved_contract["groundContactMode"]

    clearance = _exact_child_clearance(retained, runtime_contract, reference)
    clearance["exerciseMotionContractSha256"] = reference["exerciseMotionContractSha256"]
    clearance["sourceCutChildSemanticReviewEvidence"][
        "exerciseMotionContractPromptSha256"
    ] = bake.exercise_motion_contract_prompt_sha256(runtime_contract)
    clearance["sourceCutChildSemanticReviewEvidenceSha256"] = hashlib.sha256(
        bake.canonical_json_text(
            clearance["sourceCutChildSemanticReviewEvidence"]
        ).encode("utf-8")
    ).hexdigest()
    monkeypatch.setattr(
        bake, "source_selection_clearance_for_workspace",
        lambda *args, **kwargs: clearance,
    )

    selected = bake.prepare_candidate_input_video(
        candidate, request=request, source_cut_caption_images=lambda **_kwargs: None,
        exercise_motion_contract_resolver=resolver,
    )

    assert selected.read_bytes() == b"exact approved interval"
    assert candidate.candidate["retainedSourceInterval"] == reference

    bad_saved_hash = deepcopy(clearance)
    bad_saved_hash["exerciseMotionContractSha256"] = "0" * 64
    monkeypatch.setattr(
        bake, "source_selection_clearance_for_workspace",
        lambda *args, **kwargs: bad_saved_hash,
    )
    with pytest.raises(ValueError, match="no current direct scorecard or exact-child clearance"):
        bake.prepare_candidate_input_video(
            _candidate_for_retained(retained, deepcopy(reference)),
            request=request,
            source_cut_caption_images=lambda **_kwargs: None,
            exercise_motion_contract_resolver=resolver,
        )

    bad_runtime_hash = deepcopy(clearance)
    bad_runtime_hash["sourceCutChildSemanticReviewEvidence"][
        "exerciseMotionContractPromptSha256"
    ] = reference["exerciseMotionContractSha256"]
    bad_runtime_hash["sourceCutChildSemanticReviewEvidenceSha256"] = hashlib.sha256(
        bake.canonical_json_text(
            bad_runtime_hash["sourceCutChildSemanticReviewEvidence"]
        ).encode("utf-8")
    ).hexdigest()
    monkeypatch.setattr(
        bake, "source_selection_clearance_for_workspace",
        lambda *args, **kwargs: bad_runtime_hash,
    )
    with pytest.raises(ValueError, match="no current direct scorecard or exact-child clearance"):
        bake.materialize_retained_source_interval(
            _candidate_for_retained(retained, reference),
            candidate_workspace=tmp_path / "bad-runtime",
            exercise_motion_contract=runtime_contract,
        )

    changed_contract = deepcopy(runtime_contract)
    changed_contract["groundContactMode"] = "none"
    monkeypatch.setattr(bake, "exercise_motion_contract_prompt_identity_matches", lambda *_args: False)
    monkeypatch.setattr(
        bake, "exercise_motion_contract_prompt_identity_matches", lambda *_args: False,
    )
    monkeypatch.setattr(
        bake, "source_selection_clearance_for_workspace",
        lambda *args, **kwargs: clearance,
    )
    with pytest.raises(ValueError, match="reviewed exercise configuration no longer matches"):
        bake.materialize_retained_source_interval(
            _candidate_for_retained(retained, reference),
            candidate_workspace=tmp_path / "changed-requirement",
            exercise_motion_contract=changed_contract,
        )


def test_retained_interval_rejects_semantic_advisory_change_after_provenance_header(
    tmp_path,
    monkeypatch,
):
    retained, saved_contract, reference = _retained_fixture(tmp_path)
    _patch_existing_authority(monkeypatch)
    saved_contract["source"] = "llm"
    saved_contract["advisoryText"] = "Source: llm\nComplete: Squat down and return to standing."
    _set_saved_contract(retained, saved_contract, reference)

    changed_contract = deepcopy(saved_contract)
    changed_contract["source"] = "reused_candidate_contract"
    changed_contract["advisoryText"] = (
        "Source: reused candidate contract\nComplete: Jump and land on one foot."
    )

    assert not bake.exercise_motion_contract_prompt_identity_matches(saved_contract, changed_contract)
    with pytest.raises(ValueError, match="reviewed exercise configuration no longer matches"):
        bake.materialize_retained_source_interval(
            _candidate_for_retained(retained, reference),
            candidate_workspace=tmp_path / "new-bake" / "test-movement",
            exercise_motion_contract=changed_contract,
        )


def test_retained_interval_rejects_saved_contract_receipt_tampering(tmp_path, monkeypatch):
    retained, saved_contract, reference = _retained_fixture(tmp_path)
    _patch_existing_authority(monkeypatch)
    selection_path = retained / "segment_detection" / "segment_selection.json"
    selection = json.loads(selection_path.read_text(encoding="utf-8"))
    selection["exerciseMotionContract"]["definingAction"] = "Tampered approved motion pattern."
    selection_path.write_text(json.dumps(selection), encoding="utf-8")
    reference["segmentSelectionSha256"] = _sha(selection_path)

    with pytest.raises(ValueError, match="saved approved exercise configuration receipt changed"):
        bake.materialize_retained_source_interval(
            _candidate_for_retained(retained, reference),
            candidate_workspace=tmp_path / "new-bake" / "test-movement",
            exercise_motion_contract=saved_contract,
        )


def test_retained_structured_evidence_reuses_only_exact_approved_request(tmp_path, monkeypatch):
    from exercise_motion_pkg import source_evidence
    from exercise_motion_pkg.stage_cache import save_stage

    retained, contract, reference = _retained_fixture(tmp_path)
    candidate_workspace = tmp_path / "new-bake" / "test-movement"
    imported = candidate_workspace / "segment_detection" / "retained_source_interval_import.json"
    imported.parent.mkdir(parents=True)
    imported.write_text(json.dumps({
        "sourceWorkspace": str(retained.resolve()),
        "sourceVideoSha256": reference["sourceVideoSha256"],
        "segmentSelectionSha256": reference["segmentSelectionSha256"],
        "selectedSegmentSha256": reference["selectedSegmentSha256"],
        "exerciseMotionContractSha256": reference["exerciseMotionContractSha256"],
    }), encoding="utf-8")
    source = retained / "input" / "selected_segment.mp4"
    monkeypatch.setattr(
        bake,
        "final_output_source_video_window",
        lambda _item: (source, bake.DetectionWindow(index=0, start_seconds=0.0, end_seconds=2.0)),
    )

    sheets = []
    for group in ("uniform", "motion"):
        sheet_dir = retained / "review" / group
        sheet_dir.mkdir(parents=True)
        sheet = sheet_dir / "contact_sheet_01.jpg"
        Image.new("RGB", (16, 16), color=(120, 30, 80)).save(sheet)
        sheet_sha = _sha(sheet)
        (sheet_dir / "contact_sheet_evidence.json").write_text(json.dumps({
            "sheets": {sheet.name: {
                "sha256": sheet_sha,
                "frames": [{"number": 1, "timestampSeconds": 0.5}],
            }},
        }), encoding="utf-8")
        sheets.append(sheet)
    frame_inventory = source_evidence.evidence_inventory({
        "uniform": [sheets[0]], "motion": [sheets[1]],
    })
    prompt = "Review this exact retained source interval against the bound exercise contract."
    raw = json.dumps({"observations": []})
    source_review_dir = retained / "source-review-cache" / "retained-approval"
    source_review_dir.mkdir(parents=True)
    (source_review_dir / "source_evidence_prompt.txt").write_text(prompt, encoding="utf-8")
    validation = {
        "reviewStatus": "passed",
        "sourceEvidencePolicyVersion": source_evidence.POLICY_VERSION,
        "sourceIntervalSeconds": [0.0, 2.0],
        "exerciseMotionContract": contract,
        "frameInventory": frame_inventory,
        "uniformContactSheetPaths": [str(sheets[0])],
        "motionContactSheetPaths": [str(sheets[1])],
        "gates": {"structuredEvidence": {"reviewStatus": "passed", "rawResponse": raw}},
    }
    save_stage(source_review_dir / "checkpoint.json", "retained-approval", validation, sheets)
    item = bake.ReviewItem(
        exercise_index=0,
        candidate_rank=0,
        loop_index=0,
        exercise_name="Test Movement",
        candidate_title="Retained candidate",
        candidate_workspace=candidate_workspace,
        preview_html_path=tmp_path / "preview.html",
        skeleton_path=tmp_path / "skeleton.json",
        review_video_path=tmp_path / "review.webm",
        duration_sec=2.0,
        loop_start_seconds=0.0,
        loop_end_seconds=2.0,
        candidate={"retainedSourceInterval": reference},
    )

    reused = bake._retained_structured_source_evidence(
        item,
        source_interval=bake.DetectionWindow(index=0, start_seconds=0.0, end_seconds=2.0),
        exercise_motion_contract=contract,
        prompt=prompt,
        uniform_sheet_paths=[sheets[0]],
        motion_sheet_paths=[sheets[1]],
        frame_inventory=frame_inventory,
    )

    assert reused == (raw, {"observations": []})

    # Separate retained stages may carry the same approval with different JSON
    # whitespace. That is one judgment, so reuse remains safe and avoids a
    # repeated model question.
    duplicate_dir = retained / "source-review-cache" / "duplicate-approval"
    duplicate_dir.mkdir(parents=True)
    (duplicate_dir / "source_evidence_prompt.txt").write_text(prompt, encoding="utf-8")
    duplicate = json.loads(json.dumps(validation))
    duplicate["gates"]["structuredEvidence"]["rawResponse"] = json.dumps(
        {"observations": []}, indent=2,
    )
    save_stage(duplicate_dir / "checkpoint.json", "duplicate-approval", duplicate, sheets)
    reused_duplicate = bake._retained_structured_source_evidence(
        item,
        source_interval=bake.DetectionWindow(index=0, start_seconds=0.0, end_seconds=2.0),
        exercise_motion_contract=contract,
        prompt=prompt,
        uniform_sheet_paths=[sheets[0]],
        motion_sheet_paths=[sheets[1]],
        frame_inventory=frame_inventory,
    )
    assert reused_duplicate is not None
    assert json.loads(reused_duplicate[0]) == {"observations": []}

    # A corrupted duplicate is incomplete and cannot poison the intact approval.
    malformed_dir = retained / "source-review-cache" / "malformed-approval"
    malformed_dir.mkdir(parents=True)
    (malformed_dir / "source_evidence_prompt.txt").write_text(prompt, encoding="utf-8")
    malformed = json.loads(json.dumps(validation))
    malformed["gates"]["structuredEvidence"]["rawResponse"] = "not json"
    save_stage(malformed_dir / "checkpoint.json", "malformed-approval", malformed, sheets)
    assert bake._retained_structured_source_evidence(
        item,
        source_interval=bake.DetectionWindow(index=0, start_seconds=0.0, end_seconds=2.0),
        exercise_motion_contract=contract,
        prompt=prompt,
        uniform_sheet_paths=[sheets[0]],
        motion_sheet_paths=[sheets[1]],
        frame_inventory=frame_inventory,
    ) is not None

    # Different parsed judgments remain ambiguous and are not reused.
    conflict_dir = retained / "source-review-cache" / "conflicting-approval"
    conflict_dir.mkdir(parents=True)
    (conflict_dir / "source_evidence_prompt.txt").write_text(prompt, encoding="utf-8")
    conflicting = json.loads(json.dumps(validation))
    conflicting["gates"]["structuredEvidence"]["rawResponse"] = json.dumps({"observations": [{"verdict": "unsupported"}]})
    save_stage(conflict_dir / "checkpoint.json", "conflicting-approval", conflicting, sheets)
    assert bake._retained_structured_source_evidence(
        item,
        source_interval=bake.DetectionWindow(index=0, start_seconds=0.0, end_seconds=2.0),
        exercise_motion_contract=contract,
        prompt=prompt,
        uniform_sheet_paths=[sheets[0]],
        motion_sheet_paths=[sheets[1]],
        frame_inventory=frame_inventory,
    ) is None
    assert bake._retained_structured_source_evidence(
        item,
        source_interval=bake.DetectionWindow(index=0, start_seconds=0.0, end_seconds=2.0),
        exercise_motion_contract=contract,
        prompt=prompt + " changed",
        uniform_sheet_paths=[sheets[0]],
        motion_sheet_paths=[sheets[1]],
        frame_inventory=frame_inventory,
    ) is None


def test_two_scale_review_reaggregates_retained_source_evidence_without_model_call(tmp_path, monkeypatch):
    from exercise_motion_pkg import source_evidence
    from exercise_motion_pkg.stage_cache import save_stage

    retained, contract, reference = _retained_fixture(tmp_path)
    contract.update({
        "status": "generated",
        "completionMode": "representative_cycle",
        "actionDefinitionStatus": "defined",
        "definingAction": "Move through the test movement.",
    })
    selection_path = retained / "segment_detection" / "segment_selection.json"
    selection = json.loads(selection_path.read_text(encoding="utf-8"))
    selection["exerciseMotionContract"] = contract
    selection_path.write_text(json.dumps(selection), encoding="utf-8")
    reference["segmentSelectionSha256"] = _sha(selection_path)
    reference["exerciseMotionContractSha256"] = bake.exercise_motion_contract_prompt_sha256(contract)
    reference["selectedSegmentSha256"] = _sha(retained / "input" / "selected_segment.mp4")
    source = retained / "input" / "selected_segment.mp4"
    candidate_workspace = tmp_path / "new-bake" / "test-movement"
    imported_path = candidate_workspace / "segment_detection" / "retained_source_interval_import.json"
    imported_path.parent.mkdir(parents=True)
    imported_path.write_text(json.dumps({
        "sourceWorkspace": str(retained.resolve()),
        "sourceVideoSha256": reference["sourceVideoSha256"],
        "segmentSelectionSha256": reference["segmentSelectionSha256"],
        "selectedSegmentSha256": reference["selectedSegmentSha256"],
        "exerciseMotionContractSha256": reference["exerciseMotionContractSha256"],
    }), encoding="utf-8")
    monkeypatch.setattr(
        bake,
        "final_output_source_video_window",
        lambda _item: (source, bake.DetectionWindow(index=0, start_seconds=0.0, end_seconds=2.0)),
    )

    sheets = []
    for group in ("uniform", "motion"):
        sheet_dir = retained / "review" / group
        sheet_dir.mkdir(parents=True)
        sheet = sheet_dir / "contact_sheet_01.jpg"
        Image.new("RGB", (32, 16), color=(120, 30, 80)).save(sheet)
        sheet_sha = _sha(sheet)
        (sheet_dir / "contact_sheet_evidence.json").write_text(json.dumps({
            "sheets": {sheet.name: {
                "sha256": sheet_sha,
                "frames": [
                    {"number": 1, "timestampSeconds": 0.5},
                    {"number": 2, "timestampSeconds": 1.5},
                ],
            }},
        }), encoding="utf-8")
        sheets.append(sheet)
    frame_inventory = source_evidence.evidence_inventory({
        "uniform": [sheets[0]], "motion": [sheets[1]],
    })
    requirements = source_evidence.source_requirements(contract, [])
    uniform_ids = [frame["id"] for frame in frame_inventory if frame["sampling"] == "uniform"]
    action_ids = ["uniform:1", "uniform:2"]
    observations = []
    for requirement in requirements:
        ids = uniform_ids if requirement["id"] == "clean_interval" else action_ids
        observations.append({
            "requirementId": requirement["id"],
            "verdict": "supported",
            "evidenceFrameIds": ids,
        })
    raw = json.dumps({"observations": observations})
    prompt = source_evidence.evidence_prompt(
        requirements,
        frame_inventory,
        allow_cyclic_phase_order=source_evidence.permits_cyclic_phase_order(contract),
        cycle_choices=None,
        semantic_labels=True,
    )
    source_review_dir = retained / "source-review-cache" / "retained-approval"
    source_review_dir.mkdir(parents=True)
    (source_review_dir / "source_evidence_prompt.txt").write_text(prompt, encoding="utf-8")
    validation = {
        "reviewStatus": "passed",
        "sourceEvidencePolicyVersion": source_evidence.POLICY_VERSION,
        "sourceIntervalSeconds": [0.0, 2.0],
        "exerciseMotionContract": contract,
        "frameInventory": frame_inventory,
        "uniformContactSheetPaths": [str(sheets[0])],
        "motionContactSheetPaths": [str(sheets[1])],
        "gates": {"structuredEvidence": {"reviewStatus": "passed", "rawResponse": raw}},
    }
    save_stage(source_review_dir / "checkpoint.json", "retained-approval", validation, sheets)
    item = bake.ReviewItem(
        exercise_index=0, candidate_rank=0, loop_index=0,
        exercise_name="Test Movement", candidate_title="Retained candidate",
        candidate_workspace=candidate_workspace, preview_html_path=tmp_path / "preview.html",
        skeleton_path=tmp_path / "skeleton.json", review_video_path=tmp_path / "review.webm",
        duration_sec=2.0, loop_start_seconds=0.0, loop_end_seconds=2.0,
        candidate={"retainedSourceInterval": reference},
    )
    monkeypatch.setattr(bake, "final_output_motion_contact_sheets", lambda *_args, **_kwargs: [sheets[1]])
    monkeypatch.setattr(
        bake,
        "resolve_two_scale_exercise_motion_contract",
        lambda *_args, **_kwargs: (contract, None, None),
    )
    model_calls = []

    result = bake._validate_two_scale_source_uncached(
        item,
        uniform_sheet_paths=[sheets[0]],
        output_dir=tmp_path / "new-review",
        caption_images=lambda **kwargs: model_calls.append(kwargs) or pytest.fail("model review unexpectedly ran"),
        exercise_motion_contract=contract,
        source_interval=bake.DetectionWindow(index=0, start_seconds=0.0, end_seconds=2.0),
    )

    assert result["reviewStatus"] == "passed"
    assert result["sourceEvidenceReuse"]["reparsedUnderCurrentPolicy"] is True
    assert source_evidence.aggregate_evidence(
        result["gates"]["structuredEvidence"]["response"], requirements, frame_inventory,
    )["reviewStatus"] == "passed"
    assert model_calls == []


def test_source_motion_identity_approval_metadata_and_only_missing_capability_enrichment(tmp_path):
    from exercise_motion_pkg.definition_ingestion import _has_trusted_explicit_definition
    _, saved, _ = _retained_fixture(tmp_path)
    saved["requiredPhases"] = ["Lower", "Return"]
    saved["variantQualifiers"] = ["With the implement"]
    saved["groundContactMode"] = "continuous"
    saved["handRelationship"] = "rigid_pair"
    saved["implementSupportMode"] = "hands_only"
    saved["observableMotionSpec"] = {"primaryAxis": "vertical"}
    definition = saved["motionContext"]["exerciseDefinition"]
    definition.update(definingAction=saved["definingAction"], completionMode="return_to_start",
                      requiredPhases=saved["requiredPhases"])
    definition["review"].update(status="approved", reviewArtifactSha256="a" * 64,
                                proposalContractSha256="b" * 64)
    saved["motionContext"]["requiredAccessories"] = [
        {"id": "bench-id", "type": "ACCESSORY", "name": "Bench"}]
    current = deepcopy(saved)
    current["motionContext"]["exerciseDefinition"]["review"].update(
        approvedAtUtc="2026-11-11T10:00:00Z", reviewArtifactSha256="c" * 64,
        proposalContractSha256="d" * 64)
    current["motionContext"]["requiredAccessories"][0]["capabilities"] = ["BENCH"]
    assert bake.exercise_motion_contract_prompt_identity_matches(saved, current)
    assert _has_trusted_explicit_definition(current["motionContext"])
    assert bake.exercise_motion_contract_prompt_sha256(saved) != bake.exercise_motion_contract_prompt_sha256(current)
    for key, value in (
        ("definingAction", "Jump"), ("requiredPhases", ["Leave ground", "Land"]),
        ("variantQualifiers", ["One leg"]), ("completionMode", "alternating_pair"),
        ("groundContactMode", "none"), ("handRelationship", "independent"),
        ("implementSupportMode", "rack"), ("observableMotionSpec", {"primaryAxis": "horizontal"}),
    ):
        changed = deepcopy(current)
        changed[key] = value
        assert not bake.exercise_motion_contract_prompt_identity_matches(saved, changed), key
    for key, value in (("id", "other-bench"), ("type", "CABLE")):
        changed = deepcopy(current)
        changed["motionContext"]["requiredAccessories"][0][key] = value
        assert not bake.exercise_motion_contract_prompt_identity_matches(saved, changed)
    explicit = deepcopy(saved)
    explicit["motionContext"]["requiredAccessories"][0]["capabilities"] = []
    assert not bake.exercise_motion_contract_prompt_identity_matches(explicit, current)
    explicit["motionContext"]["requiredAccessories"][0]["capabilities"] = ["INCLINE_BENCH"]
    assert not bake.exercise_motion_contract_prompt_identity_matches(explicit, current)
    for status in ("pending", "withdrawn"):
        changed = deepcopy(current)
        changed["motionContext"]["exerciseDefinition"]["review"]["status"] = status
        assert not bake.exercise_motion_contract_prompt_identity_matches(saved, changed)
        assert not _has_trusted_explicit_definition(changed["motionContext"])


def test_retained_interval_explicit_relocation_verifies_bytes_clock_and_lineage(tmp_path, monkeypatch):
    import shutil
    from exercise_motion_pkg import source_frame_clock
    retained, contract, reference = _retained_fixture(tmp_path)
    _patch_existing_authority(monkeypatch)
    original = retained / "input" / "selected_segment.mp4"
    relocated = tmp_path / "durable" / "same-cut.mp4"
    relocated.parent.mkdir()
    shutil.copy2(original, relocated)
    original.write_bytes(b"a different later source cut")
    selection_path = retained / "segment_detection" / "segment_selection.json"
    receipt_before = selection_path.read_bytes()
    rows = [{"outputFrameIndex": 0, "sourceFrameIndex": 10, "sourceTimeSec": 1.}]
    monkeypatch.setattr(source_frame_clock, "load_verified_source_frame_clock",
                        lambda *a, **k: {"sourceVideoSha256": reference["sourceVideoSha256"], "frames": rows})
    monkeypatch.setattr(bake, "load_verified_source_pose_reference", lambda *a: {"verified": True})
    monkeypatch.setattr(bake, "rebind_existing_source_frame_clock_for_video_copy",
                        lambda **k: source_frame_clock.source_frame_clock_path_for_video(k["output_video_path"]))
    monkeypatch.setattr(source_frame_clock, "recover_materialized_cut_clock", lambda **k: {"frames": rows})
    authority_calls = []
    monkeypatch.setattr(bake, "pre_reconstruction_source_interval_authority",
                        lambda **k: authority_calls.append(k["candidate_workspace"]) or {"authoritative": True})
    candidate = _candidate_for_retained(retained, reference)
    result = bake.materialize_retained_source_interval(
        candidate, candidate_workspace=tmp_path / "new", exercise_motion_contract=contract,
        relocated_segment_path=relocated)
    assert result.read_bytes() == b"exact approved interval"
    assert authority_calls == [tmp_path / "new"]
    assert selection_path.read_bytes() == receipt_before
    assert original.read_bytes() == b"a different later source cut"
    wrong = tmp_path / "wrong.mp4"
    wrong.write_bytes(b"not the selected source bytes")
    with pytest.raises(ValueError, match="approved segment bytes changed"):
        bake.materialize_retained_source_interval(
            candidate, candidate_workspace=tmp_path / "wrong-import", exercise_motion_contract=contract,
            relocated_segment_path=wrong)
    monkeypatch.setattr(source_frame_clock, "recover_materialized_cut_clock", lambda **k: {"frames": []})
    with pytest.raises(ValueError, match="exposure lineage differs"):
        bake.materialize_retained_source_interval(
            candidate, candidate_workspace=tmp_path / "bad-lineage", exercise_motion_contract=contract,
            relocated_segment_path=relocated)

    monkeypatch.setattr(source_frame_clock, "load_verified_source_frame_clock",
                        lambda *a, **k: {"sourceVideoSha256": "0" * 64, "frames": rows})
    with pytest.raises(ValueError, match="clock names another original source"):
        bake.materialize_retained_source_interval(
            candidate, candidate_workspace=tmp_path / "wrong-clock", exercise_motion_contract=contract,
            relocated_segment_path=relocated)

@pytest.mark.parametrize('review_parent', [False, True])
def test_retained_interval_uses_review_video_clock_and_verified_parent(tmp_path, monkeypatch, review_parent):
    retained, contract, reference = _retained_fixture(tmp_path)
    _patch_existing_authority(monkeypatch)
    parent = retained / 'source' / 'parent_chunk.mp4'
    parent.write_bytes(b'known reviewed parent chunk')
    selection_path = retained / 'segment_detection' / 'segment_selection.json'
    selection = json.loads(selection_path.read_text())
    selection.update(selectedSegmentSourceVideoPath=str(parent.resolve()),
                     selectedSegmentSourceVideoSha256=_sha(parent),
                     selectedSpan={'startSeconds': 1., 'endSeconds': 3.},
                     selectedSpanInOriginalSource={'startSeconds': 11., 'endSeconds': 13.})
    ranking = selection['sourceCutRanking']['payload']
    if review_parent:
        ranking.update(sourceCutReviewVideoPath=str(parent.resolve()),
                       sourceCutReviewVideoSha256=_sha(parent),
                       sourceCutReviewVideoSha256After=_sha(parent))
    else:
        ranking.update(selected_section_start_seconds=11., selected_section_end_seconds=13.)
    selection_path.write_text(json.dumps(selection))
    reference['segmentSelectionSha256'] = _sha(selection_path)
    candidate = _candidate_for_retained(retained, reference)
    assert bake.materialize_retained_source_interval(
        candidate, candidate_workspace=retained, exercise_motion_contract=contract)
    parent.write_bytes(b'changed parent bytes')
    with pytest.raises(ValueError, match='parent video changed|reviewed source video changed'):
        bake.materialize_retained_source_interval(
            candidate, candidate_workspace=retained, exercise_motion_contract=contract)
