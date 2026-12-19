import time

import pytest

from exercise_motion_pkg import reconstruction_runner as runner
from exercise_motion_pkg.bake_and_rank import (
    _candidate_processing_exception_metadata,
    incomplete_source_cut_requires_same_source_recovery,
    source_window_completeness_state,
)


def _state(reason):
    return source_window_completeness_state({"candidateFullRepetitionPhaseCompletenessMetrics": {
        "required": True, "passed": False, "reason": reason}})


@pytest.mark.parametrize("reason", ["source_phase_missing_sample_coverage",
                                    "source_phase_missing_exposure_pose_coverage"])
def test_pose_coverage_gap_is_uncertain_and_does_not_force_recovery(reason):
    assert _state(reason) == "uncertain"
    assert not incomplete_source_cut_requires_same_source_recovery(_state(reason))


def test_observed_phase_failures_stay_hard_failures():
    assert _state("source_phase_one_way_partial") == "partial"
    assert _state("source_phase_no_return") == "invalid"


def test_infrastructure_failures_are_not_candidate_verdicts():
    for exc in (RuntimeError("Warm GVHMR worker is not ready (ready.json missing): x"),
                PermissionError(13, "denied"),
                RuntimeError("RECONSTRUCTION conversion requires torch and smplx in the active environment")):
        metadata = _candidate_processing_exception_metadata(exc, "reconstruction")
        assert metadata["failureOwner"] == "infrastructure"
        assert metadata["processingRetryPolicy"] == "retry_transient"
    assert "failureOwner" not in _candidate_processing_exception_metadata(ValueError("bad"), "reconstruction")


def test_worker_readiness_waits_through_a_supervisor_restart(tmp_path, monkeypatch):
    monkeypatch.delenv("EXERCISE_MOTION_RECONSTRUCTION_LAZY_START", raising=False)
    monkeypatch.setattr(runner, "WARM_WORKER_READY_GRACE_SECONDS", 5.0)
    monkeypatch.setattr(runner, "assert_warm_worker_heartbeat", lambda path: None)
    import threading

    threading.Timer(0.5, lambda: (tmp_path / "ready.json").write_text("{}")).start()
    started = time.perf_counter()
    runner.ensure_warm_worker_ready(tmp_path, timeout_seconds=10.0, deadline=None)
    assert 0.4 < time.perf_counter() - started < 4.0


def test_worker_readiness_names_the_owning_cause_after_the_grace(tmp_path, monkeypatch):
    monkeypatch.delenv("EXERCISE_MOTION_RECONSTRUCTION_LAZY_START", raising=False)
    monkeypatch.setattr(runner, "WARM_WORKER_READY_GRACE_SECONDS", 0.2)
    (tmp_path / "ready.json").write_text("{}")
    (tmp_path / "stop").write_text("stop")
    with pytest.raises(RuntimeError, match=r"not ready \(stop present\)"):
        runner.ensure_warm_worker_ready(tmp_path, timeout_seconds=10.0, deadline=None)
