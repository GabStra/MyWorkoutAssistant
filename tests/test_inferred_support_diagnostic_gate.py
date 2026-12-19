"""Diagnostic-only inferred-support bake is opt-in; pending results are returned immediately."""
from __future__ import annotations

from exercise_motion_pkg import bake_and_rank


def test_inferred_support_diagnostic_bake_is_opt_in(monkeypatch):
    monkeypatch.delenv("EXERCISE_MOTION_INFERRED_SUPPORT_DIAGNOSTIC_BAKE", raising=False)
    assert bake_and_rank.inferred_support_diagnostic_bake_enabled() is False
    monkeypatch.setenv("EXERCISE_MOTION_INFERRED_SUPPORT_DIAGNOSTIC_BAKE", "0")
    assert bake_and_rank.inferred_support_diagnostic_bake_enabled() is False
    monkeypatch.setenv("EXERCISE_MOTION_INFERRED_SUPPORT_DIAGNOSTIC_BAKE", "1")
    assert bake_and_rank.inferred_support_diagnostic_bake_enabled() is True
