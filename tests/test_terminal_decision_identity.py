from pathlib import Path

import pytest

from exercise_motion_pkg import bake_and_rank as bake


class _Request:
    """Request double: every quality setting is None, workspace is real."""

    def __init__(self, workspace: Path):
        self.workspace = workspace
        self.body_model_root = None
        self.llama_cpp_model = None
        self.llama_cpp_mmproj = None
        self.authoritative_exercise_motion_context = None

    def __getattr__(self, name):
        return None


def _identity(tmp_path: Path, selection: dict) -> str | None:
    ranked = bake.RankedCandidate(
        exercise_index=0, candidate_rank=0, exercise_id="ex", exercise_name="Bench",
        exercise_slug="ex", candidate={"videoId": "vid"},
    )
    workspace = tmp_path / ranked.workspace_slug
    (workspace / "source").mkdir(parents=True, exist_ok=True)
    (workspace / "source" / "source.mp4").write_bytes(b"parent-source")
    (workspace / "segment_detection").mkdir(exist_ok=True)
    (workspace / "segment_detection" / "segment_selection.json").write_text(
        __import__("json").dumps(selection), encoding="utf-8")
    return bake.candidate_decision_identity(ranked, _Request(tmp_path))


def test_identity_ignores_remeasured_durations_but_not_evidence(tmp_path):
    base = {"candidateSourceWindow": {"startSeconds": 28.0, "endSeconds": 42.0},
            "sourceCutRenderSeconds": 21.5, "sourceCutVlmSeconds": 115.9,
            "ranking": {"visualIntegrity": {"sceneDetection": {"analysisElapsedSeconds": 1.1}}}}
    remeasured = {**base, "sourceCutRenderSeconds": 17.2, "sourceCutVlmSeconds": 41.7,
                  "ranking": {"visualIntegrity": {"sceneDetection": {"analysisElapsedSeconds": 1.3}}}}
    changed = {**base, "candidateSourceWindow": {"startSeconds": 30.0, "endSeconds": 42.0}}
    assert _identity(tmp_path, base) == _identity(tmp_path, remeasured)
    assert _identity(tmp_path, base) != _identity(tmp_path, changed)


def test_pre_reconstruction_rejection_without_selected_cut_has_an_identity(tmp_path):
    assert _identity(tmp_path, {"candidateSourceWindow": {"startSeconds": 1.0, "endSeconds": 2.0}}) is not None


@pytest.mark.parametrize("module", ["fit_runtime.py", "wave_admission.py"])
def test_terminal_identity_tracks_runtime_dependencies(tmp_path, monkeypatch, module):
    monkeypatch.setattr(bake, "__file__", str(tmp_path / "bake_and_rank.py"))
    runtime = tmp_path / module
    runtime.write_text("before")
    original = _identity(tmp_path, {})
    assert original and _identity(tmp_path, {}) == original
    runtime.write_text("changed")
    assert _identity(tmp_path, {}) != original
