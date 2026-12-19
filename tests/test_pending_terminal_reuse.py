from pathlib import Path

import pytest

from exercise_motion_pkg import bake_and_rank as bake
from exercise_motion_pkg import source_support_stage as sss


def _candidate(tmp_path):
    workspace = tmp_path / "bake" / "cand"
    video = workspace / "input" / "selected_segment.mp4"
    video.parent.mkdir(parents=True)
    video.write_bytes(b"cut-bytes")
    return workspace, video


@pytest.mark.parametrize("pending,expected", [
    ({"materialInference": {"status": "unavailable", "reason": "raw_source_clock_mismatch"}}, True),
    ({"diagnosticBakeStarted": True, "diagnosticArtifactCount": 2, "diagnosticFitOutcomes": [{"budgetLimited": False}]}, True),
    ({"diagnosticBakeStarted": True, "diagnosticArtifactCount": 2}, False),
    ({"diagnosticBakeStarted": True, "diagnosticArtifactCount": 1, "diagnosticFitOutcomes": [{"budgetLimited": True}]}, False),
    ({"diagnosticBakeStarted": True, "diagnosticArtifactCount": 0}, False),
    ({"materialInference": {"status": "inferred"}}, False),
    (None, False),
])
def test_pending_terminal_requires_a_definitive_outcome(pending, expected):
    assert bake.pending_inference_is_terminal(pending) is expected


def test_terminal_pending_cut_is_reused_until_a_dependency_changes(tmp_path, monkeypatch):
    workspace, video = _candidate(tmp_path)
    contract = {"groundContactMode": "continuous"}
    pending_stage = {"reconstructionOnlyPendingInference": True, "steps": [], "readiness": {}}
    monkeypatch.setattr(sss, "_observe_source_support_stage_impl", lambda *a, **k: dict(pending_stage))
    first = sss.observe_source_support_stage(workspace, video, contract=contract)
    assert "cutDisposition" not in first  # nothing is terminal before the pending outcome ran

    bake.record_pending_inference_terminal_disposition(
        workspace, video, contract,
        {"materialInference": {"status": "unavailable", "reason": "raw_source_clock_mismatch"}})
    reused = sss.observe_source_support_stage(workspace, video, contract=contract)["cutDisposition"]
    assert reused["status"] == "pending_inference_terminal" and reused["reused"] is True
    assert reused["reasons"] == ["raw_source_clock_mismatch"]

    # New evidence for the same cut (a landmark receipt) or a different contract reopens it.
    landmarks = video.parent / "foot_landmarks"
    landmarks.mkdir()
    (landmarks / f"{sss.support_dependency_fingerprint(workspace, video, contract)[0]}.json").write_text("{}")
    assert "cutDisposition" not in sss.observe_source_support_stage(workspace, video, contract=contract)
    assert "cutDisposition" not in sss.observe_source_support_stage(
        workspace, video, contract={"groundContactMode": "intermittent"})


def test_non_terminal_pending_outcome_records_nothing(tmp_path):
    workspace, video = _candidate(tmp_path)
    bake.record_pending_inference_terminal_disposition(
        workspace, video, {}, {"materialInference": {"status": "inferred"}})
    assert not (tmp_path / "bake" / "source-review-cache").exists()


def test_new_answer_calibrates_only_the_side_it_observes():
    evidence = {"footPatchEvidence": {"feet": {
        "left": {"reason": "no_observed_stance_calibration"},
        "right": {"reason": "no_observed_stance_calibration"}}}}
    left_only = {"leftFoot": "stationary_full_sole", "leftFootSurface": "ground", "rightFoot": "unknown"}
    assert sss._answer_supplies_missing_stance_calibration(evidence, left_only)
    assert not sss._answer_supplies_missing_stance_calibration(evidence, {"leftFoot": "unknown", "rightFoot": "unknown"})
    calibrated = {"footPatchEvidence": {"feet": {"left": {"reason": None}, "right": {}}}}
    assert not sss._answer_supplies_missing_stance_calibration(calibrated, left_only)
