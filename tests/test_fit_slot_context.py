"""Fit admission uses the same session and lock across both import paths."""
from contextlib import contextmanager

import pytest

from exercise_motion_pkg import fit_cache, fit_runtime
from exercise_motion_pkg.contracts import fit_budget
from exercise_motion_pkg.infrastructure import fit_slots


def test_fit_context_and_slot_aliases_share_admission(monkeypatch):
    assert fit_runtime.fit_input_key is fit_cache.fit_input_key
    assert fit_runtime.fit_time_budget is fit_budget.fit_time_budget
    assert fit_runtime.retained_interval_minimum_budget_seconds is fit_budget.retained_interval_minimum_budget_seconds
    for name in ("FitSlotTimeout", "SpeculativePrefetchAbandoned", "cpu_fit_slot",
                 "current_fit_session", "fit_should_yield_for_priority"):
        assert getattr(fit_runtime, name) is getattr(fit_slots, name)
    admissions = []

    @contextmanager
    def permit(*, priority, timeout_seconds):
        admissions.append((priority, timeout_seconds))
        yield

    monkeypatch.setattr(fit_slots, "cpu_resource_slot", permit)
    monkeypatch.setattr(fit_slots, "cpu_fit_slot_limit", lambda: 1)
    with fit_runtime.candidate_fit_session(budget_seconds=10) as session:
        assert fit_slots.current_fit_session() is session
        with fit_runtime.cpu_fit_slot():
            with pytest.raises(fit_runtime.FitSlotTimeout):
                with fit_slots.cpu_fit_slot(timeout_seconds=0):
                    pytest.fail("A single lane cannot be acquired twice")
        with fit_slots.cpu_fit_slot():
            pass
    assert fit_slots.current_fit_session() is None
    assert len(admissions) == 2
    assert all(not priority and 0 < timeout <= 10 for priority, timeout in admissions)
