"""An evidence-exhausted cut must advance or park; it must never fall back to the legacy bake."""
import json

import pytest

from exercise_motion_pkg import bake_and_rank as bake
from exercise_motion_pkg import wave_pipeline as wave


def _state(failure_reason, attempts=()):
    return {"status": "retry_required",
            "source": {"failureReason": failure_reason, "attempts": list(attempts)}}


def test_exhausted_evidence_is_not_an_infrastructure_retry():
    state = _state("source_evidence_exhausted")
    assert wave.wave_retry_disposition(state) == "next_source"
    assert wave._progress_outcome_is_terminal("retry_required", "next_source")
    # Unknown reasons still fall back to infrastructure (the guard that hid this defect).
    assert wave.wave_retry_disposition(_state("something_unmapped")) == "retry_infrastructure"


class _Session:
    def __init__(self, request): pass
    def set_candidate_deadline(self, *a, **k): pass
    def caption_images(self, **k): return "{}"
    def close(self, **k): pass
    def run_without_llama_overlap(self, operation): return operation()


def _wave_item(tmp_path, count):
    candidates = [bake.RankedCandidate(
        exercise_index=0, candidate_rank=i, exercise_id="rdl", exercise_name="Dumbbell Romanian Deadlift",
        exercise_slug="rdl", candidate={"videoId": f"alias-{i}", "title": f"Alias {i}"})
        for i in range(count)]
    request = bake.BakeAndRankRequest(
        candidates_json=tmp_path / "candidates.json", workspace=tmp_path / "rdl",
        body_model_root=None, fallback_candidates=0, max_final_output_rejections=0)
    return candidates, wave.StagedWaveItem("rdl", "Dumbbell Romanian Deadlift", request)


def _patch(monkeypatch, tmp_path, candidates, stage_calls):
    cut = tmp_path / "rdl" / "selected.mp4"
    cut.parent.mkdir(parents=True, exist_ok=True)
    cut.write_bytes(b"one exact cut")
    monkeypatch.setattr(wave, "LazyLlamaCppVisionSession", _Session)
    monkeypatch.setattr(wave, "_wave_candidates_for_item", lambda _item: candidates)
    monkeypatch.setattr(wave, "build_exercise_motion_contract_resolver", lambda **_k: None)
    monkeypatch.setattr(wave, "first_attempt_readiness_assessment",
                        lambda *_a, **_k: {"eligible": True, "portfolioSize": len(candidates)})
    monkeypatch.setattr(wave, "evaluate_source_candidate_gate", lambda *_a, **_k: {"passed": True})
    monkeypatch.setattr(wave, "prepare_candidate_input_video", lambda *_a, **_k: cut)
    monkeypatch.setattr(wave, "review_prepared_source", lambda *_a, **_k: None)
    monkeypatch.setattr(bake, "load_pre_reconstruction_exact_source_phase_metrics",
                        lambda _w: {"sourceFootSupportEvidence": {}})
    monkeypatch.setattr(bake, "load_verified_source_pose_reference", lambda *_a: None)

    def stage(workspace, selected_video, **_kwargs):
        stage_calls.append(str(workspace))
        first = len(stage_calls) == 1
        return {
            "evidence": {}, "contractStatus": {"failures": ["required_both_feet_support_unobserved"]},
            "refreshed": False, "persisted": True, "readiness": {"passed": False},
            "contradiction": False, "timelineError": None, "contractInsufficient": True,
            "cutDisposition": {"status": "evidence_exhausted", "reused": not first,
                               "reasons": ["required_both_feet_support_unobserved"], "cutKey": "cut-1"},
        }
    monkeypatch.setattr(wave, "observe_source_support_stage", stage)
    monkeypatch.setattr(wave, "generate_candidate_motion",
                        lambda *_a, **_k: pytest.fail("exhausted evidence reached reconstruction"))
    monkeypatch.setattr(wave, "run_bake_and_rank_pipeline",
                        lambda *_a, **_k: pytest.fail("exhausted evidence fell back to the legacy bake"))


def test_wave_with_only_reused_exhausted_cuts_parks_with_named_blockers_and_resumes_quietly(
        tmp_path, monkeypatch):
    stage_calls = []
    candidates, item = _wave_item(tmp_path, 2)
    _patch(monkeypatch, tmp_path, candidates[1:], stage_calls)
    # Round 1: the first alias establishes the exhausted disposition (not reused) -> bounded review.
    report = wave.run_staged_bake_wave([item], workspace=tmp_path / "wave", wave_id="r1")
    first = report["items"][0]
    assert first["source"]["failureReason"] == "source_review_incomplete"

    # Round 2 (resume): the same cut through another alias is reused-exhausted.
    candidates2, item2 = _wave_item(tmp_path, 2)
    _patch(monkeypatch, tmp_path, candidates2[1:], stage_calls)
    report = wave.run_staged_bake_wave([item2], workspace=tmp_path / "wave", wave_id="r2")
    second = report["items"][0]
    assert second["source"]["failureReason"] == "source_evidence_exhausted"
    assert second["source"]["blockers"][0]["cutKey"] == "cut-1"
    assert second["source"]["blockers"][0]["reasons"] == ["required_both_feet_support_unobserved"]
    assert wave.wave_retry_disposition(second) == "next_source"

    # Resume once more: nothing is re-reviewed.
    calls_before = len(stage_calls)
    candidates3, item3 = _wave_item(tmp_path, 2)
    _patch(monkeypatch, tmp_path, candidates3[1:], stage_calls)
    report = wave.run_staged_bake_wave([item3], workspace=tmp_path / "wave", wave_id="r3")
    assert len(stage_calls) == calls_before
    assert wave.wave_retry_disposition(report["items"][0]) != "retry_infrastructure"


@pytest.mark.parametrize("reason", [
    "source_turn_attempt_budget", "source_turn_deadline", "source_attempt_history_exhausted",
    "no_source_candidates_available", "source_candidates_already_processed",
])
def test_every_exhaustion_outcome_parks_instead_of_rerunning_the_legacy_bake(reason):
    exhausted = {"status": "failed", "failureReason": reason, "noNewWork": True}
    assert wave.wave_retry_disposition({"source": exhausted}) == "source_work_parked"
    assert wave._progress_outcome_is_terminal("retry_required", "source_work_parked")


def test_infrastructure_retry_is_reserved_for_errors_or_unproven_exhaustion():
    # An error, or a budget reason without a proof that nothing ran, is not an exhaustion.
    assert wave.wave_retry_disposition({"source": {
        "failureReason": "source_attempt_history_exhausted", "noNewWork": True,
        "error": "RuntimeError: boom"}}) == "retry_infrastructure"
    assert wave.wave_retry_disposition(
        {"source": {"failureReason": "source_turn_attempt_budget"}}) == "retry_infrastructure"


def test_aliases_of_an_exhausted_cut_do_not_spend_the_distinct_attempt_budget(tmp_path, monkeypatch):
    stage_calls = []
    candidates, item = _wave_item(tmp_path, 4)
    _patch(monkeypatch, tmp_path, candidates, stage_calls)
    report = wave.run_staged_bake_wave([item], workspace=tmp_path / "wave", wave_id="budget")
    source = report["items"][0]["source"]
    attempts = source["attempts"]
    assert [a.get("attemptRefunded", False) for a in attempts] == [False, True, True, True]
    assert source["turn"]["attemptsUsed"] == 1, source["turn"]


def test_refunded_aliases_stay_refunded_when_the_next_turn_reconciles_attempted_keys(tmp_path, monkeypatch):
    stage_calls = []
    candidates, item = _wave_item(tmp_path, 4)
    _patch(monkeypatch, tmp_path, candidates, stage_calls)
    wave.run_staged_bake_wave([item], workspace=tmp_path / "wave", wave_id="turn-1")
    ledger = json.loads((tmp_path / "rdl" / "source_turn_budget.json").read_text(encoding="utf-8"))
    assert ledger["sourceTurnAttemptsUsed"] == 1 and len(ledger["sourceTurnRefundedAttemptKeys"]) == 3

    # The next turn reloads four attempted keys; only the unrefunded one may be charged.
    candidates2, item2 = _wave_item(tmp_path, 4)
    _patch(monkeypatch, tmp_path, candidates2[3:], stage_calls)
    report = wave.run_staged_bake_wave([item2], workspace=tmp_path / "wave", wave_id="turn-2")
    assert report["items"][0]["source"]["turn"]["attemptsUsed"] == 1


@pytest.mark.parametrize("alternate", [False, True])
def test_one_cut_miss_prefers_fresh_footage_but_keeps_exact_fallback(tmp_path, monkeypatch, alternate):
    from dataclasses import replace

    candidates, item = _wave_item(tmp_path, 3)
    item = replace(item, allow_alternate_video_discovery=True, source_review_turn_id="same-turn")
    first, second, fresh = candidates
    second = replace(second, candidate={**first.candidate, "sourceWindowAttemptIndex": 1})
    eligible = [first, second]
    _patch(monkeypatch, tmp_path, eligible, [])
    calls = []

    def reject(candidate, **kwargs):
        calls.append(candidate.workspace_slug)
        if candidate is second:
            raise bake.SourceCandidateRejected("same cut", reason_tags=["duplicate_effective_source_window"],
                                               evidence={"duplicateOfAttemptKey": "first-cut"})
        raise bake.SourceCandidateRejected("transition", reason_tags=["source_cut_scene_transition", "source_cut_review_required"])

    monkeypatch.setattr(wave, "prepare_candidate_input_video", reject)
    state = wave.run_staged_bake_wave([item], workspace=tmp_path / "wave", wave_id="one")["items"][0]
    assert wave.wave_retry_disposition(state) == "continue_source"
    assert state["source"]["requestAlternateVideo"] and calls == [first.workspace_slug]
    if alternate:
        another = replace(fresh, candidate={**fresh.candidate, "sourceWindowAttemptIndex": 1})
        eligible.extend([fresh, another])
    resumed = wave.run_staged_bake_wave([item], workspace=tmp_path / "resume", wave_id="two")["items"][0]
    expected = [first, fresh, second, another] if alternate else [first, second]
    assert calls == [candidate.workspace_slug for candidate in expected]
    assert resumed["source"]["turn"]["attemptsUsed"] == (3 if alternate else 1)
    assert not resumed["source"].get("requestAlternateVideo")


def test_alternate_discovery_requires_a_cut_verdict():
    from types import SimpleNamespace

    candidate = SimpleNamespace(video_id="original")
    attempt = {"videoId": "original", "status": "needs_source_review", "reasonTags": ["source_cut_review_required"]}
    assert not wave._needs_alternate_video(attempt, [candidate])
    attempt.update(reasonTags=["source_cut_scene_transition"],
                   evidence={"deterministicConfirmationAttempts": [{"error": "execution failed"}]})
    assert not wave._needs_alternate_video(attempt, [candidate])
