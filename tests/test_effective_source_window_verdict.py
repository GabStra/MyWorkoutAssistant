from pathlib import Path

import pytest

from exercise_motion_pkg import bake_and_rank as bake


def _call(tmp_path: Path, *, hint, start=28.0, end=42.0, contract=None):
    video = tmp_path / "source.mp4"
    video.write_bytes(b"same-source-bytes")
    ranked = bake.RankedCandidate(
        exercise_index=0, candidate_rank=0, exercise_id="ex", exercise_name="Bench",
        exercise_slug="ex", candidate={"videoId": "vid"},
    )
    return bake.choose_pre_reconstruction_source_cut_or_reject(
        ranked_candidate=ranked,
        candidate_workspace=tmp_path / "bake" / "cand",
        source_video_path=video,
        detection_source_video_path=video,
        source_window=bake.DetectionWindow(index=0, start_seconds=start, end_seconds=end),
        detection_source_offset_seconds=0.0,
        source_chunk_hint=hint,
        caption_images=lambda *a, **k: "",
        exercise_motion_contract=contract or {"exerciseName": "Bench"},
    )


def _hint(start, end):
    return bake.SourceChunkHint(start_seconds=start, end_seconds=end, score=0.9)


def test_deterministic_rejection_is_replayed_for_alias_hint_without_rework(tmp_path, monkeypatch):
    calls = []

    def reject(**kwargs):
        calls.append(kwargs["source_chunk_hint"])
        raise bake.SourceCandidateRejected(
            "Exact source video contains multiple people in frame.",
            reason_tags=("source_multiple_people_detected",), evidence={"posePrefilter": {}},
        )

    monkeypatch.setattr(bake, "_choose_pre_reconstruction_source_cut_or_reject_uncached", reject)
    with pytest.raises(bake.SourceCandidateRejected):
        _call(tmp_path, hint=_hint(0.756, 10.756))
    with pytest.raises(bake.SourceCandidateRejected) as replay:
        _call(tmp_path, hint=_hint(4.004, 7.507))
    assert len(calls) == 1
    assert "duplicate_effective_source_window" in replay.value.reason_tags
    assert "source_multiple_people_detected" in replay.value.reason_tags


def test_different_effective_interval_or_contract_is_still_validated(tmp_path, monkeypatch):
    calls = []

    def reject(**kwargs):
        calls.append(kwargs["source_window"].start_seconds)
        raise bake.SourceCandidateRejected("x", reason_tags=("source_cut_rejected",))

    monkeypatch.setattr(bake, "_choose_pre_reconstruction_source_cut_or_reject_uncached", reject)
    for kwargs in ({}, {"start": 30.0}, {"contract": {"exerciseName": "Other"}}):
        with pytest.raises(bake.SourceCandidateRejected):
            _call(tmp_path, hint=None, **kwargs)
    assert len(calls) == 3


@pytest.mark.parametrize("error", [
    RuntimeError("vlm timeout"),
    bake.SourceCandidateRejected("no evidence", reason_tags=("source_person_count_evidence_invalid",)),
])
def test_transient_or_evidence_failures_are_not_recorded(tmp_path, monkeypatch, error):
    calls = []

    def fail(**kwargs):
        calls.append(1)
        raise error

    monkeypatch.setattr(bake, "_choose_pre_reconstruction_source_cut_or_reject_uncached", fail)
    for _ in range(2):
        with pytest.raises(type(error)):
            _call(tmp_path, hint=None)
    assert len(calls) == 2
