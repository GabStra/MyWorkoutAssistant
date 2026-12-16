from pathlib import Path

from exercise_motion_pkg import bake_and_rank as bake
from exercise_motion_pkg.stage_cache import (
    cache_key, cache_key_with_components, changed_key_components, record_key_components,
)


def test_component_key_equals_the_original_key_and_names_what_changed(tmp_path):
    file = tmp_path / "a.py"
    file.write_text("x")
    settings = {"video": "v", "source_foot_support_evidence": None, "mode": "gvhmr"}
    key, components = cache_key_with_components(settings, [file])
    assert key == cache_key(settings, [file])
    changed_key, changed = cache_key_with_components(
        {**settings, "source_foot_support_evidence": {"status": "passed"}}, [file])
    assert changed_key != key
    assert changed_key_components(components, changed) == ["settings:source_foot_support_evidence"]
    file.write_text("y")
    assert changed_key_components(components, cache_key_with_components(settings, [file])[1]) == [
        f"inputs:{file.resolve()}"]


def test_recorded_calls_report_the_components_that_missed(tmp_path):
    log = tmp_path / "generation_key_components.jsonl"
    _, first = cache_key_with_components({"evidence": None}, [])
    _, second = cache_key_with_components({"evidence": {"status": "passed"}}, [])
    assert record_key_components(log, "k1", first, hit=False) == []
    assert record_key_components(log, "k2", second, hit=False) == ["settings:evidence"]
    for index in range(10):
        record_key_components(log, f"k{index}", second, hit=True)
    assert len(log.read_text().splitlines()) == 6  # bounded


def test_generation_support_evidence_only_when_the_bake_would_pass_it(tmp_path, monkeypatch):
    evidence = {"sourceVideoSha256": "x"}
    results = iter([(evidence, {"status": "passed"}), (evidence, {"status": "pending_inference"}),
                    (evidence, {"status": "insufficient_evidence"}), (None, {"status": "not_required"})])
    monkeypatch.setattr(bake, "preflight_candidate_body_support", lambda *a, **k: next(results))
    ask = lambda: bake.generation_support_evidence_for_cut(tmp_path, {}, None, selected_video_path=tmp_path)
    assert ask() is evidence and ask() is evidence and ask() is None and ask() is None


def test_unavailable_preflight_falls_back_to_no_evidence(tmp_path, monkeypatch):
    def fail(*_a, **_k):
        raise RuntimeError("An early RECONSTRUCTION pass attempted an uncached source VLM request.")
    monkeypatch.setattr(bake, "preflight_candidate_body_support", fail)
    assert bake.generation_support_evidence_for_cut(tmp_path, {}, None, selected_video_path=tmp_path) is None


def test_stage_miss_reasons_are_distinguished(tmp_path):
    from exercise_motion_pkg.stage_cache import diagnose_stage_miss, load_stage, save_stage

    checkpoint, output = tmp_path / "stage.json", tmp_path / "out.bin"
    assert diagnose_stage_miss(checkpoint, "k") == "checkpoint_missing"
    output.write_bytes(b"one")
    save_stage(checkpoint, "k", {"paths": [str(output)]}, [output])
    assert load_stage(checkpoint, "k") is not None
    assert diagnose_stage_miss(checkpoint, "other") == "key_changed"
    output.write_bytes(b"two")
    assert diagnose_stage_miss(checkpoint, "k") == "output_changed"
    output.unlink()
    assert diagnose_stage_miss(checkpoint, "k") == "output_missing"
    checkpoint.write_text("{not json")
    assert diagnose_stage_miss(checkpoint, "k") == "checkpoint_unreadable"
