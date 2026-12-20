from pathlib import Path
from types import SimpleNamespace

import pytest

import exercise_motion_pkg.bake_and_rank as bake
from exercise_motion_pkg import source_work_receipts as swr


@pytest.fixture
def harness(tmp_path, monkeypatch):
    workspace = tmp_path / "bake" / "attempt"
    workspace.mkdir(parents=True)
    state = SimpleNamespace(fresh=0, restored=0, published=0, plan="plan-a", failure=None)

    monkeypatch.setattr(bake, "effective_source_window_verdict_path",
                        lambda **kw: tmp_path / "bake" / "source-review-cache" / "effective-window-verdicts" / "v.json")
    monkeypatch.setattr(bake, "source_selection_plan_components", lambda **kw: None if state.plan is None else {"plan": state.plan})

    def fresh(**kw):
        state.fresh += 1
        if state.failure:
            raise state.failure
        return workspace / "input" / "selected_segment.mp4"

    def publish(*, plan_key, candidate_workspace, ranked_candidate, components=None):
        state.published += 1
        source = candidate_workspace / "a.bin"; source.write_bytes(b"x")
        bundles, _ = bake._selection_receipt_dirs(candidate_workspace)
        swr.publish_bundle(bundles, plan_key, {"a.bin": source}, {})

    def restore(bundle, *, candidate_workspace, kwargs):
        state.restored += 1
        return candidate_workspace / "restored.mp4"

    monkeypatch.setattr(bake, "_choose_pre_reconstruction_source_cut_or_reject_uncached", fresh)
    monkeypatch.setattr(bake, "_publish_selection_bundle", publish)
    monkeypatch.setattr(bake, "_restore_selection_bundle", restore)
    monkeypatch.setattr(bake, "ranked_candidate_attempt_key", lambda ranked: "attempt")
    kwargs = dict(candidate_workspace=workspace, source_video_path=tmp_path / "s.mp4",
                  source_window=None, detection_source_offset_seconds=0.0,
                  ranked_candidate=SimpleNamespace(exercise_name="x"))
    return state, kwargs


def test_equal_plan_is_selected_once_for_every_alias_and_restart(harness):
    state, kwargs = harness
    assert bake.choose_pre_reconstruction_source_cut_or_reject(**kwargs).name == "selected_segment.mp4"
    for _ in range(3):  # aliases and a restart
        assert bake.choose_pre_reconstruction_source_cut_or_reject(**kwargs).name == "restored.mp4"
    assert (state.fresh, state.published, state.restored) == (1, 1, 3)


def test_a_different_plan_still_runs_fresh(harness):
    state, kwargs = harness
    bake.choose_pre_reconstruction_source_cut_or_reject(**kwargs)
    state.plan = "plan-b"
    assert bake.choose_pre_reconstruction_source_cut_or_reject(**kwargs).name == "selected_segment.mp4"
    assert state.fresh == 2


def test_damaged_bundle_recovers_by_selecting_again(harness):
    state, kwargs = harness
    bake.choose_pre_reconstruction_source_cut_or_reject(**kwargs)
    bundles, _ = bake._selection_receipt_dirs(kwargs["candidate_workspace"])
    (bundles / swr.digest_json({"plan": "plan-a"}) / "a.bin").write_bytes(b"damaged")
    bake.choose_pre_reconstruction_source_cut_or_reject(**kwargs)
    assert (state.fresh, state.published) == (2, 2)


def test_transient_failure_is_not_recorded_and_deterministic_rejection_is_replayed(harness, tmp_path):
    state, kwargs = harness
    state.failure = RuntimeError("timeout")
    with pytest.raises(RuntimeError):
        bake.choose_pre_reconstruction_source_cut_or_reject(**kwargs)
    state.failure = None
    bake.choose_pre_reconstruction_source_cut_or_reject(**kwargs)  # not poisoned by the failure
    state.plan = "plan-c"
    state.failure = bake.SourceCandidateRejected("no loop", reason_tags=("source_cut_incomplete_repetition_phase",))
    with pytest.raises(bake.SourceCandidateRejected):
        bake.choose_pre_reconstruction_source_cut_or_reject(**kwargs)
    fresh_before = state.fresh
    with pytest.raises(bake.SourceCandidateRejected) as exc:
        bake.choose_pre_reconstruction_source_cut_or_reject(**kwargs)
    assert state.fresh == fresh_before and "duplicate_effective_source_window" in exc.value.reason_tags


@pytest.mark.parametrize("tag", ["source_cut_review_required", "source_cut_boundary_review_required"])
def test_unresolved_source_review_is_neither_recorded_nor_replayed(harness, tag):
    state, kwargs = harness
    state.failure = bake.SourceCandidateRejected("unresolved", reason_tags=(tag,))
    verdict = bake.effective_source_window_verdict_path(**kwargs)
    with pytest.raises(bake.SourceCandidateRejected):
        bake.choose_pre_reconstruction_source_cut_or_reject(**kwargs)
    assert not verdict.exists()
    bake.write_json_atomic(verdict, {
        "schemaVersion": 1, "message": "old unresolved review", "reasonTags": [tag],
        "planKey": swr.digest_json({"plan": state.plan}),
    })
    state.failure = None
    assert bake.choose_pre_reconstruction_source_cut_or_reject(**kwargs).name == "selected_segment.mp4"
    assert state.fresh == 2


def test_unkeyable_plan_selects_fresh_without_receipts(harness):
    state, kwargs = harness
    state.plan = None
    bake.choose_pre_reconstruction_source_cut_or_reject(**kwargs)
    bake.choose_pre_reconstruction_source_cut_or_reject(**kwargs)
    assert (state.fresh, state.published) == (2, 0)


def test_rejection_replay_requires_the_same_plan_not_just_the_rounded_interval(harness):
    state, kwargs = harness
    state.failure = bake.SourceCandidateRejected("no loop", reason_tags=("source_cut_incomplete_repetition_phase",))
    with pytest.raises(bake.SourceCandidateRejected):
        bake.choose_pre_reconstruction_source_cut_or_reject(**kwargs)      # recorded under plan-a
    state.plan = "plan-b"  # same interval/verdict file, different settings/context/code
    before = state.fresh
    with pytest.raises(bake.SourceCandidateRejected) as exc:
        bake.choose_pre_reconstruction_source_cut_or_reject(**kwargs)
    assert state.fresh == before + 1 and "duplicate_effective_source_window" not in exc.value.reason_tags
    state.plan = None  # unkeyable plans never replay a verdict either
    with pytest.raises(bake.SourceCandidateRejected) as exc:
        bake.choose_pre_reconstruction_source_cut_or_reject(**kwargs)
    assert "duplicate_effective_source_window" not in exc.value.reason_tags


def test_published_selection_records_its_plan_components(tmp_path):
    workspace = tmp_path / "attempt"
    selection = workspace / "segment_detection" / "segment_selection.json"
    selection.parent.mkdir(parents=True)
    selection.write_text("{}", encoding="utf-8")
    bake._record_selection_plan(workspace, "k", {"window": [1, 2]})
    import json
    assert json.loads(selection.read_text(encoding="utf-8"))["selectionPlan"] == {
        "planKey": "k", "components": {"window": [1, 2]}}
