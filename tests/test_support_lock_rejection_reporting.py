"""Regression tests for support-repair rejection reporting attribution.

Selection retains a support-repair artifact only when both the baseline
safety gate and the source-confirmed repair gate pass (see
``prefer_baseline_safe_support_lock_artifacts``). The v1103 woodchopper
manifest showed the reporting loop mislabeling a repair-gate rejection
(safety gate ``passed: true``) as ``support_lock_baseline_safety_failed``
while never serializing the deciding repair-gate metrics. These tests pin
the corrected attribution without changing either gate's checks.
"""

from exercise_motion_pkg.bake_and_rank import (
    support_lock_repair_rejection_reasons,
)


def test_repair_gate_failure_is_not_misattributed_to_safety_gate():
    safety_gate = {"passed": True, "rejectionReasons": []}
    repair_gate = {
        "passed": False,
        "rejectionReasons": ["left_source_confirmed_support_slides"],
    }
    reasons = support_lock_repair_rejection_reasons(safety_gate, repair_gate)
    assert reasons == ["source_confirmed_support_unrepaired"]
    assert "support_lock_baseline_safety_failed" not in reasons


def test_safety_gate_failure_keeps_legacy_tag():
    safety_gate = {"passed": False, "rejectionReasons": ["pelvis_moved"]}
    repair_gate = {"passed": True, "rejectionReasons": []}
    reasons = support_lock_repair_rejection_reasons(safety_gate, repair_gate)
    assert reasons == ["support_lock_baseline_safety_failed"]


def test_both_gate_failures_report_safety_first_and_repair_second():
    safety_gate = {"passed": False, "rejectionReasons": ["pelvis_moved"]}
    repair_gate = {
        "passed": False,
        "rejectionReasons": ["right_source_confirmed_support_slides"],
    }
    reasons = support_lock_repair_rejection_reasons(safety_gate, repair_gate)
    assert reasons == [
        "support_lock_baseline_safety_failed",
        "source_confirmed_support_unrepaired",
    ]


def test_missing_or_passing_gates_fall_back_to_historical_tag():
    # Unreachable under selection invariants (dropped repair artifacts always
    # fail at least one gate); pins the conservative fallback so reporting
    # never silently drops a rejection record.
    assert support_lock_repair_rejection_reasons(
        {"passed": True}, {"passed": True}
    ) == ["support_lock_baseline_safety_failed"]
    assert support_lock_repair_rejection_reasons({"passed": True}, None) == [
        "support_lock_baseline_safety_failed"
    ]
