"""Transient/pending failures must not discard sibling windows; infrastructure faults stop the attempt."""
from __future__ import annotations

import pytest

import exercise_motion_pkg.bake_and_rank as bake_and_rank_module


def _candidate(window_start: float):
    return bake_and_rank_module.RankedCandidate(
        0, 0, "squat", "Squat", "squat",
        {
            "videoId": "same-video",
            "title": f"window-{window_start}",
            "sourceWindowHint": {"startSeconds": window_start, "endSeconds": window_start + 4.0},
        },
    )


def test_reprioritize_keeps_sibling_windows_after_pending_or_infrastructure_failure():
    failed = _candidate(0.0)
    siblings = [_candidate(4.0), _candidate(8.0)]
    for failed_result in (
        {"reconstructionAttempted": True, "status": "pending_support_inference"},
        {"reconstructionAttempted": True, "failureOwner": "infrastructure"},
        {"reconstructionAttempted": True, "processingRetryPolicy": "retry_transient"},
    ):
        kept = bake_and_rank_module.reprioritize_candidates_after_failure(
            list(siblings), failed_candidate=failed, failed_result=failed_result)
        assert [item.title for item in kept] == ["window-4.0", "window-8.0"]
    dropped = bake_and_rank_module.reprioritize_candidates_after_failure(
        list(siblings), failed_candidate=failed,
        failed_result={"reconstructionAttempted": True, "status": "rejected_raw_reconstruction_validation"})
    assert dropped == []


def test_candidate_loop_stops_after_infrastructure_failure(tmp_path, monkeypatch):
    candidates = [_candidate(0.0), _candidate(4.0), _candidate(8.0)]
    processed = []

    def fake_process(active_candidate, **_kwargs):
        processed.append(active_candidate.title)
        return {
            "status": "failed",
            "failureOwner": "infrastructure",
            "processingRetryPolicy": "retry_transient",
            "candidate": active_candidate.candidate,
            "failures": [{"reason": "candidate_failed", "failureOwner": "infrastructure"}],
        }

    monkeypatch.setattr(bake_and_rank_module, "process_ranked_candidate", fake_process)
    result = bake_and_rank_module.process_ranked_candidates_until_final_selection(
        candidates,
        request=bake_and_rank_module.BakeAndRankRequest(
            candidates_json=tmp_path / "candidates.json",
            workspace=tmp_path / "build",
            body_model_root=None,
            fallback_candidates=4,
        ),
        preview_baker=lambda *args, **kwargs: [],
        effective_ranker=None,
        support_dominance_classifier=None,
    )
    _, _, _, _, _, _, _, _, timings = result
    assert processed == ["window-0.0"]
    assert timings["stopReason"] == "infrastructure_failure"
