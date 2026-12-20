import json
from types import SimpleNamespace

from exercise_motion_pkg import bake_and_rank as bake


def test_endpoint_failure_reuses_exact_pose_to_find_correct_transition(tmp_path, monkeypatch):
    reference = tmp_path / "pose.json"
    reference.write_text(json.dumps({"pose": {"frames": [
        {"sourceTimeSec": index * 0.2, "joints": {"left_wrist": [0.4, 0.5, 0.0]}}
        for index in range(20)
    ]}}))
    monkeypatch.setattr(bake, "propose_source_cut", lambda **kwargs: [SimpleNamespace(
        start_seconds=1.0, end_seconds=2.5, policy="distinct_end_state",
        confidence=0.8, stats={},
    )])
    candidate = {"candidateId": "PARENT", "startSeconds": 10.0, "endSeconds": 14.0}
    validation = {
        "sourcePoseReferencePath": str(reference),
        "sourcePoseEndpointContractValidation": {
            "available": True, "passed": False,
            "blockingMismatches": [{"endpoint": "end", "field": "handHeight"}],
        },
    }
    repairs = bake.exact_pose_single_cycle_refinement_candidates(
        candidate, validation, exercise_motion_contract={"completionMode": "distinct_end_state"},
    )
    assert [(r["startSeconds"], r["endSeconds"]) for r in repairs] == [(11.0, 12.5)]
    # A repaired child cannot recursively consume the confirmation budget.
    assert not bake.exact_pose_single_cycle_refinement_candidates(
        repairs[0], validation, exercise_motion_contract={"completionMode": "distinct_end_state"},
    )


def test_partial_return_phase_rejects_proposal_without_parent_pose_coverage(tmp_path, monkeypatch):
    reference = tmp_path / "parent-pose.json"
    reference.write_text(json.dumps({"pose": {"frames": [
        {"sourceTimeSec": index * 0.1, "joints": {
            "left_shoulder": [0.4, 0.3, 0.0], "right_shoulder": [0.6, 0.3, 0.0],
            "left_hip": [0.4, 0.5, 0.0], "right_hip": [0.6, 0.5, 0.0],
            "left_knee": [0.4, 0.7, 0.0], "right_knee": [0.6, 0.7, 0.0],
            "left_ankle": [0.4, 0.9, 0.0], "right_ankle": [0.6, 0.9, 0.0],
        }}
        for index in range(30)
    ]}}))
    monkeypatch.setattr(bake, "propose_source_cut", lambda **kwargs: [SimpleNamespace(
        start_seconds=2.8, end_seconds=4.8, policy="return_to_start",
        confidence=0.8, stats={},
    )])
    candidate = {"candidateId": "PARENT", "startSeconds": 2.0, "endSeconds": 5.5}
    validation = {
        "sourcePoseReferencePath": str(reference),
        "reason": "source_pose_one_way_partial_repetition_phase",
    }
    repairs = bake.exact_pose_single_cycle_refinement_candidates(
        candidate, validation, exercise_motion_contract={"completionMode": "return_to_start"},
    )
    assert repairs == []


def test_failed_cut_dedup_keeps_boundary_repairs():
    failed = {"startSeconds": 1.0, "endSeconds": 4.0, "passed": False,
              "failureClass": "pose_confirmed_incomplete"}
    assert bake.source_cut_repeats_failed_window(
        {"startSeconds": 1.02, "endSeconds": 4.02}, [failed],
    )
    assert not bake.source_cut_repeats_failed_window(
        {"startSeconds": 1.0, "endSeconds": 5.0,
         "chunking": {"strategy": "exact_pose_return_expansion"}}, [failed],
    )
    assert not bake.source_cut_repeats_failed_window(
        {"startSeconds": 1.02, "endSeconds": 4.02},
        [{**failed, "failureClass": "validation_execution_failed"}],
    )
    assert not bake.source_cut_repeats_failed_window(
        {"startSeconds": 1.0, "endSeconds": 4.03}, [failed],
    )
    assert not bake.source_cut_repeats_failed_window(
        {"startSeconds": 1.02, "endSeconds": 4.02},
        [{**failed, "failureClass": "complete_phase_other_gate_failed", "validation": {
            "sourcePoseEndpointContractValidation": {"blockingMismatches": [
                {"endpoint": "end", "field": "handHeight"},
            ]},
        }}],
    )


def test_failed_source_windows_do_not_disqualify_whole_video():
    for status in ("skipped_source_gate", "skipped_pre_reconstruction_source_validation"):
        assert bake.source_family_failure_stage({"status": status}) is None


def test_exact_confirmation_skips_duplicate_failed_interval(tmp_path, monkeypatch):
    video = tmp_path / "source.mp4"
    video.write_bytes(b"retained-source")
    candidates = [
        {"candidateId": "A", "startSeconds": 1.0, "endSeconds": 4.0},
        {"candidateId": "B", "startSeconds": 1.02, "endSeconds": 4.02},
    ]
    monkeypatch.setattr(bake, "source_cut_deterministic_confirmation_candidates", lambda _: candidates)
    monkeypatch.setattr(bake, "source_cut_return_phase_expansion_candidates", lambda *args, **kwargs: [])
    monkeypatch.setattr(bake, "materialize_source_cut_candidate_for_exact_validation",
                        lambda **kwargs: (video, "reused"))
    validations = []

    def validate(**kwargs):
        validations.append(kwargs["source_video_path"])
        return {"required": True, "passed": False,
                "reason": "source_pose_no_complete_repetition_cycle"}

    monkeypatch.setattr(bake, "validate_exact_source_with_cached_gpu_handoff", validate)
    rejected, _ = bake.select_exact_pose_confirmed_source_cut(
        bake.LoopRanking(score=0.95, reasons=[], payload={}),
        detection_source_video_path=video, exercise_name="Movement",
        exercise_motion_contract={}, caption_images=lambda **kwargs: "",
        output_dir=tmp_path / "review",
    )
    assert len(validations) == 1
    assert rejected.score == 0.0
    assert rejected.payload["sourceCutDuplicateConfirmationWindowCount"] == 1


def test_family_convergence_counts_verified_cuts_in_both_schedulers(tmp_path, monkeypatch):
    from exercise_motion_pkg import source_frame_clock

    names = ["first", "copy", "missing", "stale", "distinct", "remaining"]
    candidates = [
        bake.RankedCandidate(0, 0, "exercise", "Exercise", "exercise",
                             {"videoId": "video", "sourceWindowAttemptKey": name})
        for name in names
    ]
    processed = []

    def process(candidate, **kwargs):
        name = bake.ranked_candidate_attempt_key(candidate)
        processed.append(name)
        return {
            "status": "rejected_source_support_contract",
            "candidateWorkspace": str(tmp_path / name),
            "sourceFootSupportEvidence": {"sourceVideoSha256": name},
            "failures": [{"reason": "source_support_contract_insufficient_evidence"}],
            **bake.source_window_attempt_manifest(candidate),
        }

    def verified_clock(path, *, expected_video_path):
        name = expected_video_path.parents[1].name
        if name == "missing":
            raise FileNotFoundError(path)
        start = 204 if name in {"first", "copy"} else 34
        return {
            "sourceVideoSha256": "parent",
            "outputVideoSha256": "previous" if name == "stale" else name,
            "frames": [{"sourceFrameIndex": start}, {"sourceFrameIndex": start + 65}],
        }

    monkeypatch.setattr(bake, "process_ranked_candidate", process)
    monkeypatch.setattr(source_frame_clock, "load_verified_source_frame_clock", verified_clock)
    request = bake.BakeAndRankRequest(
        candidates_json=tmp_path / "candidates.json", workspace=tmp_path, body_model_root=None,
        fallback_candidates=len(names), candidate_workers=2,
    )
    kwargs = dict(request=request, preview_baker=None, support_dominance_classifier=None)
    *_, timings = bake.process_ranked_candidates_until_final_selection(
        candidates, effective_ranker=None, **kwargs,
    )
    assert processed == names[:-1]
    assert timings["blockedSourceFamilies"][0]["failedSourceWindowAttemptKeys"] == ["distinct", "first"]
    processed.clear()
    bake.process_ranked_candidates_for_selection(candidates, **kwargs)
    assert processed == names[:-1]
