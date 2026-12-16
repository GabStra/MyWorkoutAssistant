"""Bounded execution regressions. No motion fit, source capture or GPU work."""
import json
import os
from pathlib import Path
import pickle
import subprocess
import sys
from time import monotonic

import numpy as np
import pytest
from scipy.sparse import csr_matrix

from exercise_motion_pkg.coupled_solver_execution import (
    SolverEvidence, atomic_pickle, measured_least_squares, run_owned_process,
    supervise_observed_solve,
)


def _read(path):
    with path.open("rb") as stream:
        return pickle.load(stream)


def test_native_phase_direction_moves_coupled_controls_without_retargeting_anchors():
    from types import SimpleNamespace
    from exercise_motion_pkg.coupled_trajectory_initialization import _native_phase_local_direction

    problem = SimpleNamespace(
        count=9, width=6, pose_size=54, fps=30., cyclic=False,
        observations={"sourceTimesSec": np.arange(9) / 30.})
    active = np.ones(55, dtype=bool)
    jac = np.zeros((2, len(active)))
    jac[0, 4*6:5*6] = 2.
    jac[1] = -1.
    result = _native_phase_local_direction(
        problem, active, np.array([-1., 1.]), csr_matrix(jac), np.ones(len(active)))
    np.testing.assert_array_equal(result[4*6:5*6], 1.)
    np.testing.assert_array_equal(result[:6], 0.)
    assert 0. < result[3*6] < 1.
    assert result[-1] == 0.


def test_family_ranked_restoration_skips_aggregate_only_improvement(tmp_path, monkeypatch):
    import scipy.optimize as optimize
    from exercise_motion_pkg.coupled_solver_execution import restore_feasibility

    def margins(x):
        return np.array([np.interp(x[0], [0., .05, .1], row)
                         for row in ([-.08, -.01, -.01], [-.09, -.12, -.02])])

    monkeypatch.setattr(optimize, "linprog", lambda *args, **kwargs:
                        optimize.OptimizeResult(success=True, status=0,
                                                x=np.array([.05, 0., 0., 0.]), fun=0.))
    result = restore_feasibility(
        margins, np.zeros(1), (-np.ones(1), np.ones(1)), None,
        monotonic()+10., SolverEvidence(tmp_path), max_nfev=2, family_width=2)
    assert result is None
    best = _read(tmp_path / "best-family-restoration.pkl")
    assert not best["admitted"]
    assert best["iteration"] == 0
    events = [json.loads(line) for line in (tmp_path / "phases.jsonl").read_text().splitlines()]
    assert any(row["event"] == "trial_rejected" for row in events)
    assert _read(tmp_path / "restoration.pkl")["kind"] == "initial"
    assert not (tmp_path / "checkpoint.pkl").exists()


@pytest.mark.parametrize("baseline_family, trial_family, selected", [
    (-.001, -.00105, True),
    (-.001, -.0012, False),
    (0., -.00001, False),
])
def test_coarse_contact_seed_cannot_admit_or_hide_dense_family_regression(
        tmp_path, monkeypatch, baseline_family, trial_family, selected):
    from exercise_motion_pkg import coupled_solver_execution as execution
    from exercise_motion_pkg import coupled_trajectory_initialization as initialization

    start = np.array([0.])
    proposed = np.array([.2])
    dense_start = np.array([[-.7, baseline_family], [0., 0.]])
    dense_trial = np.array([[-.2, trial_family], [0., 0.]])

    class Problem:
        hard_margin_difference_replay = None

        def hard_contract_margins(self, value, *, subdivisions):
            if subdivisions == 4:
                return np.array([[0.]])
            assert subdivisions == 64
            return np.array(dense_trial) if value[0] else dense_start

    def time_out_after_progress(*args, **kwargs):
        execution.atomic_pickle(
            args[5].directory / "restoration.pkl", {"value": proposed, "kind": "iteration"})
        raise TimeoutError

    monkeypatch.setattr(initialization, "_observed_sparsity", lambda *a, **k: (None, None))
    monkeypatch.setattr(execution, "restore_feasibility", time_out_after_progress)
    evidence = SolverEvidence(tmp_path)
    evidence.checkpoint(start, "prepared_initial")
    result = initialization._coarse_contact_seed(
        Problem(), start, np.ones(1), np.array([True]), dense_start,
        monotonic() + 1., evidence, expand=lambda value: value, hard_subdivisions=64)
    np.testing.assert_array_equal(result, proposed if selected else start)
    np.testing.assert_array_equal(_read(tmp_path / "checkpoint.pkl")["value"], start)


def test_support_first_preserves_dense_rows_and_leaves_other_controls_for_full_solve(
        tmp_path, monkeypatch):
    from types import SimpleNamespace
    from exercise_motion_pkg import coupled_solver_execution as execution
    from exercise_motion_pkg import coupled_trajectory_initialization as initialization

    start = np.zeros(7)
    base = np.array([[-.7, 0.]])

    def margins(value, *, subdivisions):
        assert value[3:].tolist() == [0.] * 4
        if subdivisions == 4:
            return np.array([[0.]])
        assert subdivisions == 64
        return (np.array([[-.1, -.001]]) if value[0] == .2
                else np.array([[-.4, 0.]]) if value[0] == .1 else base)

    problem = SimpleNamespace(
        joints=[0], rig=SimpleNamespace(names=["left_wrist"]), count=1, pose_size=6,
        anchor_end=6, hard_contract_margins=margins, hard_margin_difference_replay=None,
    )

    def proposal_only(proposal_margins, reduced, *args, trial_guard, **kwargs):
        assert len(reduced) == 3
        unsafe, safe = np.array([.2, 0., 0.]), np.array([.1, 0., 0.])
        assert proposal_margins(unsafe).item() == 0.
        assert not trial_guard(unsafe)
        assert trial_guard(safe)
        raise TimeoutError

    monkeypatch.setattr(initialization, "_observed_sparsity", lambda *a, **k: (None, None))
    monkeypatch.setattr(execution, "restore_feasibility", proposal_only)
    evidence = SolverEvidence(tmp_path)
    evidence.checkpoint(start, "prepared_initial")
    result = initialization._support_first_restoration(
        problem, start, np.ones(7), np.ones(7, dtype=bool), base, monotonic() + 1.,
        evidence, subdivisions=64,
    )
    np.testing.assert_array_equal(result, [.1, 0., 0., 0., 0., 0., 0.])
    np.testing.assert_array_equal(_read(tmp_path / "checkpoint.pkl")["value"], start)


def test_conic_chart_box_preserves_overlapping_corrections(tmp_path):
    pytest.importorskip("clarabel")
    from exercise_motion_pkg.coupled_solver_execution import (
        bounded_conic_restoration, conic_restoration_direction,
    )

    # First chart coordinate is pinned by two protected rows. The two
    # directions must cancel there to spend the second coordinate's budget.
    basis = np.array([[1., 1.], [0., .25]])
    limits = np.array([1., .5])
    margins = np.array([0., 0., -1.])
    full_jacobian = np.array([[1., 0.], [-1., 0.], [0., 1.]])

    def solve(mapping, lo, hi, **kwargs):
        fit = conic_restoration_direction(
            margins, csr_matrix(full_jacobian @ mapping), margins >= 0,
            np.arange(3), np.empty(0, dtype=int), np.empty((0, 5)),
            np.empty((0, 5, 2)), lo, hi, **kwargs)
        assert fit["diagnostics"]["status"] == "Solved"
        assert fit["diagnostics"]["primalViolation"] < 1e-8
        return mapping @ fit["step"]

    direct = solve(np.eye(2), -limits, limits)
    mapped = solve(basis, None, None, chart_box=(basis, -limits, limits))
    conservative_cap = np.min(limits / np.abs(basis).sum(axis=1))
    separate = solve(basis, np.full(2, -conservative_cap), np.full(2, conservative_cap))
    np.testing.assert_allclose(direct, [0., .5], atol=1e-8)
    np.testing.assert_allclose(mapped, direct, atol=1e-8)
    np.testing.assert_allclose(separate, [0., .125], atol=1e-8)

    # Give the protected rows a narrow positive margin so this replay is
    # independent of roundoff at an exact zero in the nonlinear filter.
    margins[:2] = 1e-5
    derivative = full_jacobian @ basis
    result = bounded_conic_restoration(
        np.zeros(2), lambda value: margins + derivative @ value,
        lambda value: dict(base=value, margins=margins, identity="fixed",
                           jacobian=csr_matrix(derivative), row_layout=[("all", 3)],
                           norm_rows=np.empty(0, dtype=int),
                           norm_vectors=np.empty((0, 5)), norm_jacobian=np.empty((0, 5, 2))),
        identity=lambda: "fixed", expected_identity="fixed",
        bounds=(-np.inf, np.inf), deadline=monotonic()+10,
        evidence=SolverEvidence(tmp_path), trial_guard=lambda _: True,
        radius=1., max_bases=1, max_trials=1,
        chart_trust_box=lambda _, radius: (basis, -radius*limits, radius*limits))
    assert len(result["accepted"]) == 1
    assert abs(result["value"][1]) > 1.  # No second coefficient-space contraction.
    np.testing.assert_allclose((basis @ result["value"])[1], .5, atol=1e-8)


def test_sparse_family_regression_vetoes_aggregate_progress(tmp_path):
    from exercise_motion_pkg.coupled_solver_execution import bounded_nonlinear_acceptance
    result = bounded_nonlinear_acceptance(
        np.zeros(1), np.array([-10., -.01]), np.array([False, False]),
        lambda radius: np.array([radius]),
        lambda step: np.array([-10.+step[0], -.01]),
        lambda x: np.array([-10.+x[0], -.01-x[0]*.001]),
        identity=lambda: "fixed", expected_identity="fixed",
        deadline=monotonic()+10., evidence=SolverEvidence(tmp_path),
        radius=.1, max_trials=1, row_layout=[("grip", 1), ("seam", 1)])
    assert result is None
    record = _read(tmp_path / "bounded-trial-0.pkl")
    assert record["actualReduction"] > 0.
    assert record["familyRegressions"] == ["seam"]


@pytest.mark.parametrize("protected_failure,budget,expected", [
    (False, .1, True), (False, .001, False), (True, .1, False)])
def test_coupled_tradeoff_filter_preserves_hard_rows(tmp_path, protected_failure, budget, expected):
    from exercise_motion_pkg.coupled_solver_execution import bounded_nonlinear_acceptance
    before = np.array([-10., -.01, .01])
    def rows(x):
        return before + np.array([2*x[0], -.001*x[0],
                                  -x[0] if protected_failure else 0.])
    result = bounded_nonlinear_acceptance(
        np.zeros(1), before, before >= 0,
        lambda radius: np.array([radius]), rows, rows,
        identity=lambda: "fixed", expected_identity="fixed",
        deadline=monotonic()+10., evidence=SolverEvidence(tmp_path),
        radius=.1, max_trials=1,
        row_layout=[("grip", 1), ("seam", 1), ("hard", 1)],
        failed_family_tradeoff=budget)
    assert (result is not None) is expected
    if result is not None:
        assert result["familyRegressions"] == ["seam"]
        assert result["nonlinearTradeoffFilter"]["passed"]
        assert not result["admitted"]


def test_tradeoff_progress_is_not_dominated_by_large_unit_family(tmp_path):
    from exercise_motion_pkg.coupled_solver_execution import bounded_nonlinear_acceptance
    before = np.array([-1000., -.01, 1.])
    def rows(x):
        return before + np.array([-x[0], .01*x[0], 0.])
    result = bounded_nonlinear_acceptance(
        np.zeros(1), before, before >= 0, lambda radius: np.array([radius]),
        rows, rows, identity=lambda: "fixed", expected_identity="fixed",
        deadline=monotonic()+10., evidence=SolverEvidence(tmp_path),
        radius=.1, max_trials=1, failed_family_tradeoff=.1,
        row_layout=[("many_large_unit_rows", 1), ("sparse_seam", 1), ("hard", 1)])
    assert result is not None
    assert np.maximum(-result["margins"], 0).sum() > np.maximum(-before, 0).sum()
    assert result["reductionMetric"] == "normalized_family_mean"
    assert not result["admitted"]


@pytest.mark.parametrize("tradeoff", [0., .1])
def test_conic_family_caps_prevent_sparse_deficit_trade(tradeoff):
    pytest.importorskip("clarabel")
    from exercise_motion_pkg.coupled_solver_execution import conic_restoration_direction
    result = conic_restoration_direction(
        np.array([-10., -.01]), csr_matrix([[2.], [-.001]]),
        np.array([False, False]), np.arange(2), np.array([], dtype=int),
        np.empty((0, 5)), np.empty((0, 5, 1)), np.array([0.]), np.array([.1]),
        row_layout=[("grip", 1), ("seam", 1)], failed_family_tradeoff=tradeoff)
    assert result["diagnostics"]["status"] == "Solved"
    if tradeoff:
        assert result["step"][0] > .09
    else:
        assert abs(result["step"][0]) < 1e-6


@pytest.mark.parametrize("use_rms", [False, True])
def test_joint_source_cones_pay_for_off_axis_residual_in_restoration(use_rms):
    pytest.importorskip("clarabel")
    from exercise_motion_pkg.coupled_solver_execution import conic_restoration_direction

    # The second observation can overtake the baseline peak; its off-axis
    # increase is invisible to the first derivative of total squared error.
    vectors = np.array([[2., 0., 0., -2., 2.], [1., 0., 0., -2., 2.]])
    gradients = np.zeros((2, 5, 2))
    gradients[0, 0, 1] = -1.
    gradients[1, 1, 0] = 1.
    envelope = (vectors[:, :2].ravel(), gradients[:, :2].reshape(4, 2), np.sqrt(5.))
    result = conic_restoration_direction(
        np.array([-3., 0., 1.]), csr_matrix([[1., 0.], [0., 1.], [0., 0.]]),
        np.array([False, True, True]), np.arange(3), np.array([1, 2]),
        vectors, gradients, np.zeros(2), np.array([2., .5]),
        rms_envelope=envelope if use_rms else None)

    assert result["diagnostics"]["status"] == "Solved"
    assert result["diagnostics"]["primalViolation"] < 1e-8
    assert result["step"][0] == pytest.approx(np.sqrt(1.75 if use_rms else 3.))


def test_family_basis_spans_coupled_controls_without_claiming_feasibility():
    from exercise_motion_pkg.coupled_solver_execution import restoration_block_basis

    jacobian = csr_matrix([[1., 1., 0.], [0., 1., 1.], [0., 0., 0.]])
    basis = restoration_block_basis(np.array([-1., -2., 1.]), jacobian,
                                   [("arm_object", 1), ("root_leg", 1), ("guard", 1)])
    assert basis.shape == (3, 2)
    assert np.max(np.sum(abs(basis), axis=1)) <= 1. + 1e-15
    assert np.all(np.linalg.norm(jacobian[:2] @ basis, axis=1) > 0)
    assert np.all(np.linalg.norm(basis, axis=1) > 0)
    with pytest.raises(ValueError):
        restoration_block_basis(np.ones(3), jacobian, [("all", 3)])


def test_protected_model_contraction_checks_full_norm_and_variable_bound():
    from decimal import Decimal
    from exercise_motion_pkg.coupled_solver_execution import contract_protected_model

    # Exact binary floats: a solver proposal just outside a changing SOC bound.
    step = np.array([np.nextafter(1., np.inf)])
    protected = np.array([True, True, False])
    def predict(d):
        length = np.linalg.norm([d[0], 0., 0.])
        return np.array([(.5+.5*d[0])-length, 0., -2.+d[0]])

    exact = Decimal(".5") - Decimal(".5")*Decimal.from_float(step[0])
    assert exact < 0
    contracted, count = contract_protected_model(step, predict, protected)
    assert count == 1
    assert np.array_equal(contracted, step*.5)
    assert np.all(predict(contracted)[protected] >= 0.)
    assert predict(contracted)[2] > predict(np.zeros(1))[2]
    # A boundary with no feasible nonzero point is not silently accepted.
    original, count = contract_protected_model(
        step, lambda d: np.array([-d[0]**2]), np.array([True]))
    assert count is None
    assert np.array_equal(original, step)


@pytest.mark.parametrize("mode", [
    "fresh", "stale", "veto", "identity", "timeout", "approximate", "approximate_veto",
    "recover_numerical", "accurate_small_step"])
def test_bounded_conic_fresh_base_and_fail_closed(tmp_path, mode, monkeypatch):
    pytest.importorskip("clarabel")
    from exercise_motion_pkg.coupled_solver_execution import bounded_conic_restoration
    if mode.startswith("approximate"):
        import exercise_motion_pkg.coupled_solver_execution as execution
        original = execution.conic_restoration_direction
        def approximate(*args, **kwargs):
            result = original(*args, **kwargs)
            result["diagnostics"]["status"] = "AlmostSolved"
            return result
        monkeypatch.setattr(execution, "conic_restoration_direction", approximate)
    if mode == "recover_numerical":
        import exercise_motion_pkg.coupled_solver_execution as execution
        original = execution.conic_restoration_direction
        attempts = 0

        def fail_first(*args, **kwargs):
            nonlocal attempts
            attempts += 1
            result = original(*args, **kwargs)
            if attempts == 1:
                result["diagnostics"]["status"] = "InsufficientProgress"
            return result

        monkeypatch.setattr(execution, "conic_restoration_direction", fail_first)

    bases = []
    def separate(x):
        return np.array([x[0]**2-1., 2.-x[0], 3.-x[0]])

    def linearize(x):
        bases.append(x.copy())
        center = np.array([.2]) if mode == "stale" else x.copy()
        return dict(base=center, margins=separate(center),
                    identity="source-hash-and-all-row-ids",
                    jacobian=csr_matrix([[2*center[0]], [-1.], [-1.]]),
                    norm_rows=np.array([], dtype=int),
                    norm_vectors=np.empty((0, 5)),
                    norm_jacobian=np.empty((0, 5, 1)),
                    row_layout=[("deficit", 1), ("protected-samples", 2)])

    def run():
        return bounded_conic_restoration(
            [.2], separate, linearize,
            identity=lambda: "wrong" if mode == "identity" else "source-hash-and-all-row-ids",
            expected_identity="source-hash-and-all-row-ids",
            bounds=([0.], [2.]), deadline=monotonic()+(-1 if mode == "timeout" else 10),
            evidence=SolverEvidence(tmp_path), trial_guard=lambda x: "veto" not in mode,
            max_bases=2, radius=.001 if mode == "accurate_small_step" else .1)

    if mode in ("identity", "stale"):
        with pytest.raises(ValueError, match="identity|stale"):
            run()
    elif mode == "timeout":
        with pytest.raises(TimeoutError):
            run()
    else:
        result = run()
        assert not result["admitted"]
        if "veto" in mode:
            assert not result["accepted"]
            assert not (tmp_path / "checkpoint.pkl").exists()
        else:
            assert len(result["accepted"]) == len(bases) == 2
            assert bases[1][0] > bases[0][0]
            assert np.all(result["margins"][1:] >= 0)
            assert result["margins"][0] > separate([.2])[0]
            assert _read(tmp_path / "checkpoint.pkl")["admitted"] is False
            if mode == "accurate_small_step":
                first = result["accepted"][0]
                assert first["actualReduction"] < .01 * -separate([.2])[0]
                assert first["ratio"] >= .75
            if mode == "recover_numerical":
                assert "bounded_proposal_retry" in (
                    tmp_path / "conic-base-0" / "phases.jsonl").read_text()


@pytest.mark.parametrize("nonlinear_loss", [False, True])
def test_conic_source_boundary_roundoff_is_only_model_tolerance(
        tmp_path, monkeypatch, nonlinear_loss):
    import exercise_motion_pkg.coupled_solver_execution as execution

    monkeypatch.setattr(execution, "conic_restoration_direction", lambda *args, **kwargs:
                        {"step": np.array([.1]), "diagnostics": {"status": "AlmostSolved"}})

    def separate(x):
        return np.array([x[0] - 1., -1e-12 if nonlinear_loss and x[0] else 0.])

    def linearize(x):
        return dict(base=x, margins=separate(x), identity="same",
                    jacobian=csr_matrix([[1.], [-1e-11]]),
                    norm_rows=np.array([1]),
                    norm_vectors=np.array([[1., 0., 0., -1., 1.]]),
                    norm_jacobian=np.array([[[1e-11], [0.], [0.], [0.], [0.]]]),
                    row_layout=[("deficit", 1), ("source", 1)])

    result = execution.bounded_conic_restoration(
        [0.], separate, linearize, identity=lambda: "same", expected_identity="same",
        bounds=([-1.], [1.]), deadline=monotonic()+10,
        evidence=SolverEvidence(tmp_path), trial_guard=lambda _: True,
        radius=.1, max_bases=1, max_trials=1)
    assert len(result["accepted"]) == int(not nonlinear_loss)
    assert not result["admitted"]
    assert result["value"][0] == (.0 if nonlinear_loss else .1)


def test_conic_refines_nonlinear_protection_before_contracting_box(tmp_path, monkeypatch):
    import exercise_motion_pkg.coupled_solver_execution as execution

    def boundary_proposal(current, *args, **kwargs):
        return {"step": np.array([current[1]]), "diagnostics": {"status": "Solved"}}

    monkeypatch.setattr(execution, "conic_restoration_direction", boundary_proposal)

    def separate(x):
        return np.array([x[0] - 1., .1 - x[0] - .2*x[0]**2])

    def linearize(x):
        return dict(base=x, margins=separate(x), identity="same",
                    jacobian=csr_matrix([[1.], [-1. - .4*x[0]]]),
                    norm_rows=np.empty(0, dtype=int), norm_vectors=np.empty((0, 5)),
                    norm_jacobian=np.empty((0, 5, 1)),
                    row_layout=[("deficit", 1), ("protected", 1)])

    checked = []
    result = execution.bounded_conic_restoration(
        [0.], separate, linearize, identity=lambda: "same", expected_identity="same",
        bounds=([-1.], [1.]), deadline=monotonic()+10,
        evidence=SolverEvidence(tmp_path), trial_guard=lambda x: not checked.append(x),
        radius=.2, max_bases=1, max_trials=2)
    assert len(checked) == len(result["accepted"]) == 1
    assert result["accepted"][0]["radius"] == .2
    assert .09 < result["value"][0] < .1
    assert result["margins"][1] >= 0. and not result["admitted"]


def test_conic_refines_zero_slack_with_feasible_directional_cut(tmp_path):
    from exercise_motion_pkg.coupled_solver_execution import bounded_conic_restoration

    def separate(x):
        return np.array([x[0] - 1., x[1] - x[0]**2])

    def linearize(x):
        return dict(base=x, margins=separate(x), identity="same",
                    jacobian=csr_matrix([[1., 0.], [-2.*x[0], 1.]]),
                    norm_rows=np.empty(0, dtype=int), norm_vectors=np.empty((0, 5)),
                    norm_jacobian=np.empty((0, 5, 2)),
                    row_layout=[("deficit", 1), ("protected", 1)])

    checked = []
    result = bounded_conic_restoration(
        [0., 0.], separate, linearize, identity=lambda: "same", expected_identity="same",
        bounds=([-1., -1.], [1., 1.]), deadline=monotonic()+10,
        evidence=SolverEvidence(tmp_path), trial_guard=lambda x: not checked.append(x),
        radius=.1, max_bases=1, max_trials=2)
    assert len(checked) == len(result["accepted"]) == 1
    assert result["value"][0] > .09
    assert result["margins"][1] >= 0. and not result["admitted"]


def test_bounded_nonlinear_acceptance_protects_rows_and_invalidates_model(tmp_path):
    from exercise_motion_pkg.coupled_solver_execution import bounded_nonlinear_acceptance

    base = np.zeros(1)
    def separate(x):
        return np.array([x[0]-1., .01-x[0]**2])
    result = bounded_nonlinear_acceptance(
        base, separate(base), np.array([False, True]),
        lambda radius: np.array([radius]),
        lambda step: np.array([step[0]-1., .01]), separate,
        identity=lambda: "reference", expected_identity="reference",
        deadline=monotonic()+10, evidence=SolverEvidence(tmp_path), radius=.4)
    assert result is not None
    assert result["radius"] < .4
    assert np.all(result["margins"][1:] >= 0)
    assert result["actualReduction"] > 0
    assert result["requiresRelinearization"] and not result["admitted"]
    np.testing.assert_array_equal(base, [0.])
    assert _read(tmp_path / "bounded-trial-0.pkl")["protectedFailures"].tolist() == [1]
    with pytest.raises(ValueError, match="identity changed"):
        bounded_nonlinear_acceptance(
            base, separate(base), [False, True], lambda r: np.array([r]),
            separate, separate, identity=lambda: "changed",
            expected_identity="reference", deadline=monotonic()+10,
            evidence=SolverEvidence(tmp_path))


def test_rejected_ray_reuses_direction_and_rechecks_independent_guard(tmp_path):
    from exercise_motion_pkg.coupled_solver_execution import bounded_nonlinear_acceptance

    boxes = []
    checked = []

    def propose(radius):
        boxes.append(radius)
        return np.array([radius])

    def separate(value):
        return np.array([value[0] - 1., .07 - value[0]**2])

    def guard(value):
        checked.append(value[0])
        return value[0] <= .1

    result = bounded_nonlinear_acceptance(
        np.zeros(1), [-1., .07], [False, True], propose,
        lambda step: np.array([step[0] - 1., .07]), separate,
        identity=lambda: "same", expected_identity="same",
        deadline=monotonic()+10, evidence=SolverEvidence(tmp_path),
        radius=.4, max_trials=3, trial_guard=guard, max_ray_contractions=2)
    assert boxes == [.4]
    assert checked == [.2, .1]
    np.testing.assert_array_equal(result["value"], [.1])
    assert not result["admitted"]


def test_conic_reoptimizes_after_exact_guard_finds_missing_clearance(tmp_path):
    pytest.importorskip("clarabel")
    from scipy.sparse import csr_matrix
    from exercise_motion_pkg.coupled_solver_execution import bounded_conic_restoration

    probes = []

    def separate(value):
        return value - 1.

    def linearize(base):
        return dict(base=base, margins=separate(base), identity="same",
                    jacobian=csr_matrix(np.eye(2)), norm_rows=np.empty(0, dtype=int),
                    norm_vectors=np.empty((0, 5)), norm_jacobian=np.empty((0, 5, 2)),
                    row_layout=(("grip", 1), ("support", 1)))

    def guard(value):
        probes.append(value)
        return value[0] <= .15

    def feedback(base, bounds):
        # A dense clearance sample absent from the model. Reserve the small
        # interior buffer that lets this test distinguish it from solver dust.
        return np.array([.14 - base[0]]), np.array([[-1., 0.]])

    result = bounded_conic_restoration(
        np.zeros(2), separate, linearize, identity=lambda: "same",
        expected_identity="same", bounds=(-1., 1.), deadline=monotonic()+10,
        evidence=SolverEvidence(tmp_path), trial_guard=guard, radius=.4,
        max_bases=1, max_trials=2, exact_guard_cuts=feedback)
    assert len(probes) == 2 and probes[0][0] > .15
    np.testing.assert_allclose(result["value"], [.14, .4], atol=1e-6)
    assert len(result["accepted"]) == 1 and not result["admitted"]


def test_conic_signed_exact_guard_plane_restores_a_failed_witness(tmp_path):
    pytest.importorskip("clarabel")
    from scipy.sparse import csr_matrix
    from exercise_motion_pkg.coupled_solver_execution import conic_restoration_direction

    result = conic_restoration_direction(
        np.array([-1., 1.]), csr_matrix((2, 1)), np.array([False, True]),
        np.arange(2), np.empty(0, dtype=int), np.empty((0, 5)),
        np.empty((0, 5, 1)), np.array([-.2]), np.array([.2]),
        # g·step >= -plane_margin, so this negative margin requires step >= .01.
        exact_guard_planes=(np.array([-.01]), np.array([[1.]])))
    assert result["diagnostics"]["status"] == "Solved"
    assert result["step"][0] >= .01


def test_bounded_nonlinear_acceptance_guard_and_merit_veto(tmp_path):
    from exercise_motion_pkg.coupled_solver_execution import bounded_nonlinear_acceptance

    def separate(x):
        return np.array([-1.+.01*x[0], 1.])
    for guard in (None, lambda x: False):
        assert bounded_nonlinear_acceptance(
            np.zeros(1), separate([0.]), [False, True],
            lambda r: np.array([r]), lambda d: np.array([-1.+d[0], 1.]),
            separate, identity=lambda: "same", expected_identity="same",
            deadline=monotonic()+10, evidence=SolverEvidence(tmp_path),
            max_trials=2, trial_guard=guard) is None


def test_bounded_nonlinear_acceptance_real_conic_curvature(tmp_path):
    pytest.importorskip("clarabel")
    from exercise_motion_pkg.coupled_solver_execution import (
        bounded_nonlinear_acceptance, conic_restoration_direction,
    )

    def separate(x):
        return np.array([x[0]-.5, .005-np.linalg.norm([.004, x[0]**2, 0.])])
    current = separate([0.])
    def propose(radius):
        result = conic_restoration_direction(
            current, csr_matrix([[1.], [0.]]), current >= 0, np.arange(2),
            np.array([1]), np.array([[.004, 0., 0., -.005, .005]]),
            np.zeros((1, 5, 1)), [-radius], [radius])
        assert result["diagnostics"]["status"] == "Solved"
        return result["step"]
    result = bounded_nonlinear_acceptance(
        np.zeros(1), current, current >= 0, propose,
        lambda d: current+np.array([d[0], 0.]), separate,
        identity=lambda: "fixed", expected_identity="fixed",
        deadline=monotonic()+10, evidence=SolverEvidence(tmp_path), max_trials=2)
    assert result is not None and result["radius"] == .025
    assert result["margins"][1] >= 0 and result["actualReduction"] > 0
    assert not result["admitted"]


@pytest.mark.parametrize("allow", [False, True])
def test_norm_restoration_curvature_and_nonlinear_veto(tmp_path, allow):
    from exercise_motion_pkg.coupled_solver_execution import restore_feasibility

    snapshot = None
    def margins(x):
        nonlocal snapshot
        vector = np.array([.004, x[0], 0.])
        snapshot = (np.array([1]), np.array([[*vector, -.005, .005]]))
        return np.array([x[0]-.002, .005-np.linalg.norm(vector)])
    guards = []
    def veto(x):
        guards.append(x.copy())
        return allow
    result = restore_feasibility(
        margins, np.zeros(1), ([-.1], [.1]), None, monotonic()+20,
        SolverEvidence(tmp_path), max_nfev=12, norm_constraints=lambda: snapshot,
        trial_guard=veto)
    assert guards
    if allow:
        assert result is not None and np.all(margins(result) >= 0.)
    else:
        assert result is None
        np.testing.assert_array_equal(_read(tmp_path / "restoration.pkl")["value"], [0.])


def test_norm_spacing_lower_bound_and_variable_object_bound(tmp_path):
    from exercise_motion_pkg.coupled_solver_execution import restore_feasibility

    snapshot = None
    def margins(x):
        nonlocal snapshot
        # A source-object nuisance control changes the permitted spacing;
        # this bound derivative must travel with the production vector.
        data = np.array([[.01, x[0], 0., .009+x[1], .011+x[1]]])
        length = np.linalg.norm(data[:, :3], axis=1)
        snapshot = (np.array([1]), data)
        return np.r_[x[1]-.0005, np.minimum(data[:, 4]-length, length-data[:, 3])]
    result = restore_feasibility(
        margins, np.zeros(2), ([-.01, -.01], [.01, .01]), None,
        monotonic()+20, SolverEvidence(tmp_path), max_nfev=12,
        norm_constraints=lambda: snapshot)
    assert result is not None and np.all(margins(result) >= 0.)


def test_norm_restoration_separates_tangent_false_feasibility(tmp_path):
    from exercise_motion_pkg.coupled_solver_execution import restore_feasibility

    snapshot = None
    def margins(x):
        nonlocal snapshot
        vector = np.array([.004, x[0], 0.])
        snapshot = (np.array([1]), np.array([[*vector, -.005, .005]]))
        return np.array([x[0]-.004, .005-np.linalg.norm(vector)])
    result = restore_feasibility(
        margins, np.zeros(1), ([-.1], [.1]), None, monotonic()+20,
        SolverEvidence(tmp_path), max_nfev=12, norm_constraints=lambda: snapshot)
    assert result is None  # The requested displacement conflicts with the norm.
    events = [json.loads(line) for line in (tmp_path / "phases.jsonl").read_text().splitlines()]
    assert any(e["event"] == "norm_separation" for e in events)
    pending = _read(tmp_path / "pending-linear-direction-0.pkl")
    assert pending["nonlinearEvaluated"] is False
    assert pending["admitted"] is False
    assert pending["iteration"] == 0
    np.testing.assert_array_equal(pending["x"], [0.])
    np.testing.assert_array_equal(pending["step"], pending["solution"][:1])
    assert margins(pending["x"] + pending["step"])[1] < 0.
    checkpoint = _read(tmp_path / "restoration.pkl")["value"]
    assert margins(checkpoint)[1] >= 0.


def test_norm_restoration_identity_change_fails_closed(tmp_path):
    from exercise_motion_pkg.coupled_solver_execution import restore_feasibility

    snapshot = None
    def margins(x):
        nonlocal snapshot
        snapshot = (np.array([1 if x[0] == 0 else 0]),
                    np.array([[.004, 0., 0., -.005, .005]]))
        return np.array([x[0]-.002, .001])
    assert restore_feasibility(
        margins, np.zeros(1), ([-.1], [.1]), None, monotonic()+10,
        SolverEvidence(tmp_path), norm_constraints=lambda: snapshot) is None
    events = [json.loads(line) for line in (tmp_path / "phases.jsonl").read_text().splitlines()]
    assert any(e["event"] == "derivative_domain_error" and "identity" in e["detail"]
               for e in events)


def test_direct_conic_matches_separated_lp_counterexample(tmp_path):
    pytest.importorskip("clarabel")
    from exercise_motion_pkg.coupled_solver_execution import (
        conic_restoration_direction, restore_feasibility,
    )
    snapshot = None
    def margins(x):
        nonlocal snapshot
        vector = np.array([.004, x[0], 0.])
        snapshot = (np.array([1]), np.array([[*vector, -.005, .005]]))
        return np.array([x[0]-.004, .005-np.linalg.norm(vector)])
    current = margins(np.zeros(1))
    ids, vectors = snapshot
    derivatives = np.zeros((1, 5, 1))
    derivatives[0, 1, 0] = 1.
    result = conic_restoration_direction(current, csr_matrix([[1.], [0.]]),
        current >= 0, np.arange(2), ids, vectors, derivatives, [-.1], [.1])
    d = result["diagnostics"]
    assert d["status"] == "Solved"
    assert d["primalViolation"] < 1e-9
    assert d["dualViolation"] < 1e-9
    assert d["stationarityInfinity"] < 1e-8
    assert d["complementarity"] < 1e-8
    # Includes the same 1e-8 deficit interior target as the production LP.
    assert abs(d["objective"] - .001000013) < 1e-9
    assert abs(result["step"][0] - .003) < 1e-8
    warm = conic_restoration_direction(current, csr_matrix([[1.], [0.]]),
        current >= 0, np.arange(2), ids, vectors, derivatives, [-.1], [.1],
        support_steps=[np.zeros(1), result["step"]])
    assert warm["diagnostics"]["success"]
    assert abs(warm["diagnostics"]["objective"]-d["objective"]) < 1e-8
    restore_feasibility(margins, np.zeros(1), ([-.1], [.1]), None,
        monotonic()+20, SolverEvidence(tmp_path), max_nfev=12,
        norm_constraints=lambda: snapshot)
    paths = sorted(tmp_path.glob("pending-linear-direction-*.pkl"),
                   key=lambda p: int(p.stem.rsplit("-", 1)[1]))
    # Compare only the SAME base/trust box; later nonlinear rejections shrink it.
    matching = [_read(path) for path in paths]
    matching = [p for p in matching if p["radius"] == .1
                and np.array_equal(p["x"], [0.])]
    lp = matching[-1]
    assert abs(lp["objective"]-d["objective"]) < 1e-7
    bad = vectors.copy()
    bad[0, 4] += .001
    with pytest.raises(ValueError, match="production margins"):
        conic_restoration_direction(current, csr_matrix([[1.], [0.]]),
            current >= 0, np.arange(2), ids, bad, derivatives, [-.1], [.1])


def test_direct_conic_candidate_dependent_spacing_bounds():
    pytest.importorskip("clarabel")
    from exercise_motion_pkg.coupled_solver_execution import conic_restoration_direction
    current = np.array([-.003, .001])
    vectors = np.array([[.01, 0., 0., .009, .011]])
    derivatives = np.zeros((1, 5, 2))
    derivatives[0, 0, 0] = 1.
    derivatives[0, 3:, 1] = 1.
    result = conic_restoration_direction(current, csr_matrix([[0., 1.], [0., 0.]]),
        current >= 0, np.arange(2), np.array([1]), vectors, derivatives,
        [-.1, -.1], [.1, .1])
    model = vectors+np.einsum("ijk,k->ij", derivatives, result["step"])
    length = np.linalg.norm(model[0, :3])
    assert result["diagnostics"]["status"] == "Solved"
    assert result["step"][1] >= .003-1e-8
    assert result["step"][0] >= .002-1e-8
    assert model[0, 3]-1e-8 <= length <= model[0, 4]+1e-8


def test_retained_production_vector_norm_counterexample(tmp_path):
    """Re-sample retained state, not the overwritten earlier trial/Jacobian."""
    import importlib.util
    directory = (Path(__file__).parents[1] / ".scratch/v2053-astra-movement-plan/"
                 "current-policy-refresh/episode-integration")
    driver = directory / "row_identity_restoration.py"
    if not driver.exists():
        pytest.skip("local retained source evidence is not installed")
    sys.path.insert(0, str(directory))
    try:
        spec = importlib.util.spec_from_file_location("retained_norm_test", driver)
        retained = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(retained)
        problem, _ = retained.prior.retained.prepare()
        with np.load(retained.OUT / "branch-boundary/retained-direction.npz") as saved:
            center, direction = saved["center"], saved["direction"]
        samples = {}
        for scale in (0., -.001, .001, .5):
            problem.hard_contract_margins(center+scale*direction)
            ids, data = problem.hard_norm_constraints
            samples[scale] = data.copy()
        offset = 0
        for label, count in problem.hard_row_layout:
            if label == "attachment:right_wrist":
                break
            offset += count
        row = np.flatnonzero(ids == offset+541).item()
        base = samples[0.][row]
        derivative = (samples[.001][row]-samples[-.001][row])/.002
        scalar = np.linalg.norm(base[:3]) + .5 * (
            base[:3] @ derivative[:3])/np.linalg.norm(base[:3])
        vector = np.linalg.norm((base+.5*derivative)[:3])
        actual = np.linalg.norm(samples[.5][row, :3])
        assert scalar < .005 < vector
        assert actual > .005 and abs(vector-actual) < 2e-6
        # Exercise the real constrained solver with this retained vector model.
        snapshot = None
        def margins(x):
            nonlocal snapshot
            data = base + (10*x[0])*derivative
            length = np.linalg.norm(data[:3])
            snapshot = (np.array([1]), data[None])
            return np.array([x[0]-.05, min(data[4]-length, length-data[3])])
        from exercise_motion_pkg.coupled_solver_execution import restore_feasibility
        assert restore_feasibility(
            margins, np.zeros(1), ([0.], [.1]), None, monotonic()+20,
            SolverEvidence(tmp_path), max_nfev=12,
            norm_constraints=lambda: snapshot) is None
        assert margins(_read(tmp_path / "restoration.pkl")["value"])[1] >= 0.
    finally:
        sys.path.remove(str(directory))


@pytest.mark.parametrize("replay", [False, True])
def test_restoration_sample_identity_separates_hidden_protected_row(tmp_path, replay):
    from contextlib import nullcontext
    from exercise_motion_pkg.coupled_solver_execution import (
        restore_feasibility, restoration_active_rows)

    seed = np.array([-.05, .02, .02, .03])
    if replay:
        seed *= .2
    # Same failing family, two tied protected witnesses, and an omitted row
    # with a stronger slope: the family minimum alone conceals all three.
    slope = np.array([1., -.1, -.1, -2.])
    np.testing.assert_array_equal(
        restoration_active_rows(seed, seed >= 0, (("same_family", 4),)),
        [True, True, True, False])
    trials = []
    def guard(value):
        trials.append(value.copy())
        return True
    assert restore_feasibility(
        lambda value: seed + slope * value[0], np.zeros(1), (-np.ones(1), np.ones(1)),
        None, monotonic()+10, SolverEvidence(tmp_path), max_nfev=3,
        row_layout=(("same_family", 4),), trial_guard=guard,
        difference_replay=nullcontext if replay else None) is None
    events = [json.loads(line) for line in (tmp_path / "phases.jsonl").read_text().splitlines()]
    assert any(e["event"] == "linear_separation" for e in events)
    assert any(e["event"] == "dense_direction_backtrack" for e in events) == replay
    assert any(e["event"] == "retained_local_linearization" for e in events) == replay
    assert trials
    assert all(value[0] <= .015000001 for value in trials)


def test_restoration_unpredicted_branch_is_rejected_without_promotion(tmp_path):
    from exercise_motion_pkg.coupled_solver_execution import restore_feasibility

    def margins(value):
        return np.array([value[0]-.05, .5, 1. if value[0] < .02 else -1.])
    assert restore_feasibility(
        margins, np.zeros(1), (-np.ones(1), np.ones(1)), None,
        monotonic()+10, SolverEvidence(tmp_path), max_nfev=1,
        row_layout=(("deficit_and_branch", 3),), trial_guard=lambda value: True) is None
    np.testing.assert_array_equal(_read(tmp_path / "restoration.pkl")["value"], [0.])
    events = [json.loads(line) for line in (tmp_path / "phases.jsonl").read_text().splitlines()]
    assert any(e["event"] == "dense_separation" and e["protectedFailures"] == 1
               and e["addedRows"] == 1 and e["retainedDenseWitnessRows"] == 1
               for e in events)
    np.testing.assert_array_equal(_read(tmp_path / "last-trial.pkl")["denseWitnessRows"], [2])


def test_selected_colored_csr_matches_full_bounded_differences():
    from scipy.optimize._numdiff import approx_derivative, group_columns
    from scipy.sparse import csr_matrix
    from exercise_motion_pkg.coupled_solver_execution import _colored_csr_difference

    pattern = csr_matrix([[1, 0, 0], [1, 1, 0], [0, 0, 1], [0, 1, 1]])
    center = np.array([1., .3, -.4])
    bounds = (-np.ones(3), np.ones(3))

    def evaluate(x):
        a, b, c = x
        return np.array([a*a, a*b, c*c, b*c])

    groups = group_columns(pattern)
    rows = np.array([0, 2])
    base = evaluate(center)
    full = approx_derivative(evaluate, center, method="2-point", bounds=bounds,
                             sparsity=(pattern, groups))
    selected = _colored_csr_difference(evaluate, center, base, bounds, pattern, groups, rows)
    expected = np.zeros(pattern.shape)
    expected[rows] = full[rows].toarray()
    np.testing.assert_array_equal(selected.toarray(), expected)


def test_adaptive_restoration_differentiates_exact_dense_witness(tmp_path):
    from scipy.sparse import csr_matrix, load_npz
    from exercise_motion_pkg.coupled_solver_execution import restore_feasibility

    probes = []

    def margins(x):
        if 0. < x[0] < 1e-7:
            probes.append(x.copy())
        return np.array([x[0] - .05, .5, .03 - 2*x[0]])

    assert restore_feasibility(
        margins, np.zeros(1), (-np.ones(1), np.ones(1)),
        csr_matrix(np.ones((3, 1))), monotonic()+10,
        SolverEvidence(tmp_path), family_width=1, max_nfev=3) is None
    np.testing.assert_array_equal(_read(tmp_path / "trial-0.pkl")["denseWitnessRows"], [2])
    assert load_npz(tmp_path / "restoration-jacobian-0.npz")[2, 0] == 0.
    assert load_npz(tmp_path / "restoration-jacobian-1.npz")[2, 0] == -2.
    assert len(probes) == 1  # Same colored perturbation supplied both row sets.
    assert not _read(tmp_path / "best-family-restoration.pkl")["admitted"]


def test_adaptive_restoration_does_not_buy_progress_with_family_regression(tmp_path):
    from scipy.sparse import csr_matrix
    from exercise_motion_pkg.coupled_solver_execution import restore_feasibility

    def margins(x):
        return np.array([-.10 + 3*x[0], -.02 - x[0]])

    assert restore_feasibility(
        margins, np.zeros(1), (-np.ones(1), np.ones(1)),
        csr_matrix(np.ones((2, 1))), monotonic()+10,
        SolverEvidence(tmp_path), family_width=2, max_nfev=3) is None
    np.testing.assert_array_equal(_read(tmp_path / "restoration.pkl")["value"], [0.])
    assert not (tmp_path / "checkpoint.pkl").exists()


def test_retained_rejected_trial_sample_protection_counterexample():
    """Optional real-artifact replay: no model generation or invented secants."""
    from scipy.optimize import linprog

    directory = (Path(__file__).parents[1] / ".scratch/v2053-astra-movement-plan/"
                 "current-policy-refresh/episode-integration/cycle-feasibility/"
                 "integrated-inference/bounded-hard-restoration/efficient-chart/row-identity")
    if not (directory / "counterexample-rows.npz").exists():
        pytest.skip("retained local counterexample is not installed")
    with np.load(directory / "counterexample-rows.npz") as rows:
        seed, trial, slope = rows["seed"], rows["trial"], rows["directionDerivative"]
    protected = seed >= 0
    assert np.sum(protected & (trial < 0)) == 7269
    assert np.sum(protected & (seed+slope < 0)) == 7243
    # Maximize travel along the rejected direction. This isolates constraint
    # protection from different restoration merit weighting.
    full = linprog([-1.], A_ub=-slope[protected, None], b_ub=seed[protected],
                   bounds=[(0., 1.)], method="highs")
    assert full.success and full.x[0] < 1.
    assert np.min(seed[protected]+slope[protected]*full.x[0]) >= -1e-9
    layout = json.loads((directory.parent / "preflight.json").read_text())["rowLayout"]
    offset, family_witnesses = 0, []
    for _, count in layout:
        values = seed[offset:offset+count]
        if values.min() >= 0:
            family_witnesses.extend((offset+np.flatnonzero(values == values.min())).tolist())
        offset += count
    family_witnesses = np.asarray(family_witnesses)
    reduced = linprog([-1.], A_ub=-slope[family_witnesses, None],
                      b_ub=seed[family_witnesses], bounds=[(0., 1.)], method="highs")
    assert reduced.success and reduced.x[0] == 1.
    assert np.sum(protected & (seed+slope*reduced.x[0] < -1e-9)) == 7243
    evidence = json.loads((directory / "replay.json").read_text())
    hidden = [row for row in evidence["families"]
              if row["seedMinimum"] < 0 and row["predictedThreats"] > 0]
    assert hidden
    assert sum(row["newlyNegative"] for row in hidden) > 0


def test_restoration_recovered_lp_failure_is_not_final_stop_reason(tmp_path, monkeypatch):
    import scipy.optimize as optimize
    from exercise_motion_pkg.coupled_solver_execution import restore_feasibility

    original = optimize.linprog
    calls = 0
    def fail_once(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return optimize.OptimizeResult(success=False, status=2, message="test local failure")
        return original(*args, **kwargs)
    monkeypatch.setattr(optimize, "linprog", fail_once)
    restore_feasibility(
        lambda value: value-.05, np.zeros(1), (-np.ones(1), np.ones(1)),
        None, monotonic()+10, SolverEvidence(tmp_path), max_nfev=2)
    events = [json.loads(line) for line in (tmp_path / "phases.jsonl").read_text().splitlines()]
    stopped = [e for e in events if e["event"] == "restoration_stopped"][-1]
    assert calls == 2 and stopped["reason"] == "evaluation budget"


def test_restoration_independent_guard_vetoes_seed_and_nonlinear_trial(tmp_path):
    from exercise_motion_pkg.coupled_solver_execution import restore_feasibility

    evidence = SolverEvidence(tmp_path)
    seen = []
    def reject(value):
        seen.append(value.copy())
        return False

    assert restore_feasibility(
        lambda value: np.ones(1), np.zeros(1), (-np.ones(1), np.ones(1)),
        csr_matrix(np.ones((1, 1))), monotonic() + 10, evidence,
        trial_guard=reject) is None
    assert len(seen) == 1
    result = restore_feasibility(
        lambda value: value - .05, np.zeros(1), (-np.ones(1), np.ones(1)),
        csr_matrix(np.ones((1, 1))), monotonic() + 10, evidence,
        max_nfev=1, trial_guard=reject)
    assert result is None
    assert any(value[0] > .04 for value in seen)
    np.testing.assert_array_equal(_read(tmp_path / "restoration.pkl")["value"], [0.])


def test_scipy_real_callback_jacobian_lsmr_and_cleanup(tmp_path):
    import scipy.optimize._lsq.trf as trf

    original = trf.lsmr
    matrix = np.array([[1., 0.], [0., 2.], [1., 1.]])
    target = np.array([.2, -.3])
    evidence = SolverEvidence(tmp_path)
    result = measured_least_squares(
        lambda x: matrix @ (x-target), np.zeros(2), (-np.ones(2), np.ones(2)),
        csr_matrix(np.ones_like(matrix)), monotonic()+10., evidence)
    np.testing.assert_allclose(result.x, target, atol=1e-7)
    np.testing.assert_allclose(result.jac.toarray(), matrix, atol=1e-7)
    assert result.jac.nnz == np.count_nonzero(matrix)
    checkpoint = _read(tmp_path / "checkpoint.pkl")
    assert checkpoint["kind"] == "iteration"
    np.testing.assert_array_equal(checkpoint["value"], result.x)
    events = [json.loads(line) for line in (tmp_path / "phases.jsonl").read_text().splitlines()]
    assert any(e["event"] == "linear_end" and e["iterations"] > 0 for e in events)
    assert evidence.counts["difference_residual"] >= 2
    assert evidence.totals["lsmr"] > 0
    assert trf.lsmr is original


def test_difference_probe_never_replaces_checkpoint_and_hook_restored(tmp_path):
    import scipy.optimize._lsq.trf as trf

    original = trf.lsmr
    initial = np.array([.125, -.25])
    calls = 0

    def fail_during_jacobian(x):
        nonlocal calls
        calls += 1
        if calls == 3:
            raise TimeoutError("stalled differentiation")
        return x-1.

    with pytest.raises(TimeoutError, match="stalled differentiation"):
        measured_least_squares(
            fail_during_jacobian, initial, (-np.ones(2), np.ones(2)),
            csr_matrix(np.ones((2, 2))), monotonic()+10., SolverEvidence(tmp_path))
    checkpoint = _read(tmp_path / "checkpoint.pkl")
    assert checkpoint["kind"] == "initial"
    np.testing.assert_array_equal(checkpoint["value"], initial)
    assert _read(tmp_path / "last-trial.pkl")["kind"] == "unaccepted"
    assert trf.lsmr is original


def test_profile_measures_first_linearization_but_never_evaluates_trial(tmp_path):
    from exercise_motion_pkg.coupled_solver_execution import ProfileComplete

    initial = np.array([-.0, .125])
    seen = []

    def residual(x):
        seen.append(x.copy())
        return x - 1.

    evidence = SolverEvidence(tmp_path)
    with pytest.raises(ProfileComplete):
        measured_least_squares(
            residual, initial, (-np.inf, np.inf),
            csr_matrix(np.ones((2, 2))), monotonic()+10., evidence,
            profile_only=True)
    assert len(seen) == 3  # seed plus two finite differences, never a step
    assert evidence.counts["lsmr"] == 1
    assert evidence.counts["residual"] == 1
    assert evidence.counts["jacobian"] == 1
    assert _read(tmp_path / "checkpoint.pkl")["value"].tobytes() == initial.tobytes()
    assert _read(tmp_path / "checkpoint.pkl")["kind"] == "initial"
    np.testing.assert_array_equal(_read(tmp_path / "last-trial.pkl")["value"], initial)


def test_atomic_checkpoint_failure_preserves_previous(tmp_path):
    path = tmp_path / "checkpoint.pkl"
    atomic_pickle(path, {"value": np.array([.125])})
    before = path.read_bytes()
    with pytest.raises((AttributeError, pickle.PicklingError)):
        atomic_pickle(path, lambda: None)
    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize("failure", ["timeout", "interrupt", "ownership"])
def test_stalled_mock_is_killed_reaped_and_checkpoint_preserved(tmp_path, monkeypatch, failure):
    import exercise_motion_pkg.child_process as ownership
    from exercise_motion_pkg import coupled_solver_execution as execution

    calls = []

    class Process:
        stdin = None
        pid = 123
        returncode = None

        def communicate(self, input, timeout):
            assert input == b"go\n" and 0 <= timeout <= 1.
            if failure == "interrupt":
                raise KeyboardInterrupt
            raise subprocess.TimeoutExpired("owned", timeout)

        def poll(self):
            return self.returncode

        def kill(self):
            calls.append("kill")
            self.returncode = -1

        def wait(self, timeout):
            calls.append("reap")
            return self.returncode

    class Owner:
        def __init__(self, process):
            calls.append("owned")
            if failure == "ownership":
                raise OSError("ownership failed")

        def close(self):
            calls.append("close")

    monkeypatch.setattr(execution.subprocess, "Popen", lambda *a, **k: Process())
    monkeypatch.setattr(ownership, "ChildProcessOwner", Owner)
    if os.name != "nt":
        monkeypatch.setattr(execution.os, "killpg", lambda *a: None)
    path = tmp_path / "checkpoint.pkl"
    atomic_pickle(path, {"value": np.array([-.0, .125])})
    before = path.read_bytes()
    if failure == "timeout":
        assert run_owned_process(["unused"], directory=tmp_path, deadline=monotonic()+1.) == (
            "deadline", -1)
    else:
        with pytest.raises(KeyboardInterrupt if failure == "interrupt" else OSError):
            run_owned_process(["unused"], directory=tmp_path, deadline=monotonic()+1.)
    assert calls == (["owned"] + ([] if failure == "ownership" else ["close"])
                     + ["kill", "reap"])
    assert path.read_bytes() == before


def test_real_stalled_scipy_child_and_descendant_are_reaped(tmp_path):
    from exercise_motion_pkg.process_lock import process_is_running

    # Tiny synthetic least-squares, deliberately blocked *inside* SciPy's LSMR,
    # beyond all objective-entry deadline checks. No motion fitting.
    code = r'''
import sys
assert sys.stdin.buffer.readline() == b"go\n"
import os, subprocess, time
from pathlib import Path
root = Path(sys.argv[1])
descendant = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
(root / "pids.txt").write_text(f"{os.getpid()} {descendant.pid}")
import numpy as np
from scipy.sparse import csr_matrix
import scipy.optimize._lsq.trf as trf
from exercise_motion_pkg.coupled_solver_execution import SolverEvidence, measured_least_squares
def stalled(*args, **kwargs):
    (root / "in-lsmr").write_text("yes")
    time.sleep(60)
trf.lsmr = stalled
measured_least_squares(lambda x: x-1, np.array([.125, -.25]),
    (-np.ones(2)*2, np.ones(2)*2), csr_matrix(np.eye(2)),
    time.monotonic()+60, SolverEvidence(root))
'''
    started = monotonic()
    outcome, _ = run_owned_process(
        [sys.executable, "-c", code, str(tmp_path)],
        directory=tmp_path, deadline=started+5.)
    assert outcome == "deadline"
    assert monotonic()-started < 8.
    assert (tmp_path / "in-lsmr").exists(), (tmp_path / "worker.log").read_text()
    pids = map(int, (tmp_path / "pids.txt").read_text().split())
    assert all(not process_is_running(pid) for pid in pids)
    checkpoint = _read(tmp_path / "checkpoint.pkl")
    assert checkpoint["kind"] == "initial"
    np.testing.assert_array_equal(checkpoint["value"], [.125, -.25])


@pytest.mark.parametrize("coarse_seed", [False, True])
def test_exact_input_checkpoint_before_worker_and_no_prior_overwrite(tmp_path, coarse_seed):
    from types import SimpleNamespace
    import hashlib

    problem = SimpleNamespace(regions=[{"sourceVideoSha256": "source-identity"}],
                              project=lambda x: x, cache=None,
                              tracks={"keep": [1, 2]}, baseline=np.array([.12]))
    initial = np.array([-.0, .125, np.nextafter(1., 2.)])
    bounds = np.ones(3)*2
    result = supervise_observed_solve(
        problem, initial, bounds, monotonic()-1., 2, tmp_path, coarse_seed=coarse_seed)
    saved = _read(tmp_path / "input.pkl")
    assert saved["value"].tobytes() == initial.tobytes()
    assert saved["bounds"].tobytes() == bounds.tobytes()
    assert result[2]["inputSha256"] == hashlib.sha256(
        (tmp_path / "request.pkl").read_bytes()).hexdigest()
    request = _read(tmp_path / "request.pkl")
    assert request[0].regions == problem.regions
    assert request[0].tracks == problem.tracks
    assert request[5:] == ((True,) if coarse_seed else ())
    assert callable(problem.project)  # caller is not mutated
    assert result[0] is None and not result[2]["feasible"]
    before = (tmp_path / "checkpoint.pkl").read_bytes()
    with pytest.raises(ValueError, match="empty"):
        supervise_observed_solve(problem, initial, bounds, monotonic(), 2, tmp_path)
    assert (tmp_path / "checkpoint.pkl").read_bytes() == before


@pytest.mark.parametrize("mode", ["return", "stall", "error"])
def test_supervised_worker_protocol_preserves_exact_checkpoint(tmp_path, monkeypatch, mode):
    """Run the actual worker bootstrap/protocol with a stub, not a motion fit."""
    from types import SimpleNamespace
    from exercise_motion_pkg import coupled_solver_execution as execution

    original_runner = execution.run_owned_process
    code = '''
import sys, time
import exercise_motion_pkg.coupled_trajectory_initialization as owner
from exercise_motion_pkg.coupled_solver_execution import _main
def stub(problem, initial, bounds, deadline, *, subdivisions, evidence, coarse_seed=False):
    with evidence.phase("stub_setup"):
        evidence.event("stub_entered", coarseSeed=coarse_seed)
    if sys.argv[3] == "stall":
        with evidence.phase("stub_stalled"):
            time.sleep(60)
    if sys.argv[3] == "error":
        raise ValueError("deliberate worker failure")
    return None, None, dict(feasible=False, stopReason="test_stub")
owner._solve_observed_trajectory_in_process = stub
_main()
'''

    def run_stub(command, **kwargs):
        return original_runner(
            [sys.executable, "-c", code, *command[-2:], mode],
            **kwargs)

    monkeypatch.setattr(execution, "run_owned_process", run_stub)
    initial = np.array([-.0, np.nextafter(.125, 1.)])
    problem = SimpleNamespace(regions=[{"sourceVideoSha256": "fixture"}],
                              project=lambda x: x, cache=None)
    started = monotonic()
    _, _, report = supervise_observed_solve(
        problem, initial, np.ones(2), started+5., 2, tmp_path,
        coarse_seed=mode == "return")
    assert monotonic()-started < 8.
    assert _read(tmp_path / "checkpoint.pkl")["value"].tobytes() == initial.tobytes()
    events = [json.loads(line) for line in (tmp_path / "phases.jsonl").read_text().splitlines()]
    assert next(event["coarseSeed"] for event in events
                if event["event"] == "stub_entered") == (mode == "return")
    if mode == "stall":
        assert report["stopReason"] == "deadline"
        assert report["admission"] == "not_completed"
        assert report["checkpointKind"] == "input"
        assert report["solverPhaseCounts"]["stub_setup"] == 1
        assert [row["phase"] for row in report["unfinishedSolverPhases"]] == ["stub_stalled"]
        diagnostics = next(event for event in events
                           if event["event"] == "worker_stack_diagnostics")
        assert diagnostics["nativeFaults"]
        if sys.platform == "win32":
            assert not diagnostics["asyncWatchdog"]
        else:
            assert diagnostics["asyncWatchdog"]
            assert "stub" in (tmp_path / "stack.log").read_text()
    elif mode == "return":
        assert report["stopReason"] == "test_stub"
    else:
        assert report["stopReason"] == "worker_failure"
        assert report["workerReturnCode"] != 0
        assert "deliberate worker failure" in (tmp_path / "worker.log").read_text()


def _production_dependency_fixture(cyclic):
    from test_coupled_forefoot_pivot import _build_pivot_payload
    from exercise_motion_pkg.controlled_motion import FixedRig
    from exercise_motion_pkg.joint_plant_initialization import _make_specs
    from exercise_motion_pkg.coupled_trajectory_initialization import ProductionTrajectory
    from exercise_motion_pkg.native_material_frames import freeze_material_frames
    from exercise_motion_pkg.native_foot_geometry import native_foot_bone_frame
    from exercise_motion_pkg.foot_geometry import shoe_vertices
    from exercise_motion_pkg.material_region_support import shoe_triangles

    names, points, tracks, _, native, _, scale, *_ = _build_pivot_payload(9)
    tracks["left"]["episodes"][0].pop("targetWorld")
    tracks["left"]["episodes"][1]["anchorId"] = "inferred-qualified-stationary:left:2:7"
    tracks["left"]["active"] = [True]*8+[False]
    tracks["left"]["anchorIds"] = (
        [tracks["left"]["episodes"][0]["anchorId"]]*2
        + [tracks["left"]["episodes"][1]["anchorId"]]*6 + [None])
    rig = FixedRig(points, names)
    rig.material_frames = freeze_material_frames(
        rig, tracks, {side: np.asarray(tracks[side]["sideAxes"]) for side in ("left", "right")})
    points = rig.decode(rig.initial)
    ankle, foot = points[0, names.index("left_ankle")], points[0, names.index("left_foot")]
    axis = np.asarray(tracks["left"]["sideAxes"][0])
    mesh = shoe_vertices(ankle, foot, axis, None, scale,
                         native_geometry=native["sides"]["left"])
    forward, lateral, up, length = native_foot_bone_frame(ankle, foot, axis)
    for episode in tracks["left"]["episodes"]:
        material = np.asarray(episode["barycentric"]) @ mesh[
            shoe_triangles()[episode["triangleIndex"]]]
        delta = material-ankle
        episode["materialOffsetLocalMeters"] = (
            np.array([delta @ forward, delta @ lateral, delta @ up])
            * episode["referenceLengthMeters"]/length[0]).tolist()
    spec_pins = np.zeros(points.shape[:2], dtype=bool)
    spec_pins[0, [names.index("left_foot"), names.index("right_foot")]] = True
    specs, _ = _make_specs(names, points, spec_pins, points, points, cyclic=cyclic)
    # Exercise global inferred anchor dependencies, two-pose image differences,
    # fractional samples, contact retraction, release and temporal loop stencils.
    cursors = np.array([0., 4.25, 4.5, 8.])
    region = dict(side="left", cursors=cursors, positionsPixels=[[0., 0.], [1., 2.],
                  [2., 3.], [3., 4.]], uncertaintyRadiusPixels=[0.]*4,
                  sourceVideoSha256="synthetic", sourceTimesSec=(cursors/30).tolist())
    problem = ProductionTrajectory(
        rig, rig.initial, specs, np.zeros_like(spec_pins), points,
        project=None, tracks=tracks, geometry=native, scale=scale,
        floor_y=0., cyclic=cyclic, height_episodes=None,
        region_observations=dict(regions=[region], sourceTimesSec=np.arange(9)/30,
                                 projection=np.array([[100., 0., 0.], [0., 100., 0.]])))
    value = np.zeros(problem.anchor_end+problem.texture_vertex_count)
    return problem, value


def test_observed_solver_height_row_uses_one_candidate_key_mean_not_initial_height():
    from exercise_motion_pkg.contact_constraints import height_only_contract_heights
    from exercise_motion_pkg.coupled_trajectory_initialization import _observed_sparsity

    problem, initial = _production_dependency_fixture(False)
    joint = problem.rig.names.index('right_ankle')
    episode = dict(episodeIndex=0, measurable=True, jointIndex=joint, startFrame=2, endFrame=7,
                   fixedHeightMeters=None, heightMeters=100.)
    problem.heights = [episode]
    trial = initial.copy()
    trial[1:problem.pose_size:problem.width] += .005
    margins, q, sampled, _, _, cursors = problem.evaluate(trial, 4)
    expected_mean = height_only_contract_heights(problem.rig.decode(q), {'episodes': [episode]})[0]
    active = (cursors >= 2.) & (cursors <= 7.)
    column = problem.labels.index('ankle_height:0')
    unit, scale = problem.units[column]
    assert unit == 'meters'
    np.testing.assert_allclose(margins[active, column] * scale,
                               1e-5 - abs(sampled[active, joint, 1] - expected_mean))
    sparse = _observed_sparsity(problem, initial, 4, margins.shape[1])
    first_height_row = 8*margins.shape[1] + column
    assert sparse[first_height_row, 7*problem.width + 1]


@pytest.mark.parametrize("cyclic", [False, True])
def test_production_sparsity_against_uncolored_numerical_reference(cyclic):
    from scipy.optimize._numdiff import approx_derivative, group_columns
    from exercise_motion_pkg.coupled_trajectory_initialization import _observed_sparsity

    problem, initial = _production_dependency_fixture(cyclic)
    initial[:problem.pose_size] = np.random.default_rng(42).normal(
        0., 1e-4, problem.pose_size)
    rows = problem.joint_residual(initial, 2)
    pattern = _observed_sparsity(problem, initial, 2, rows.shape[1])
    # Sample every skeletal joint at two keys, each translation axis, plus all
    # nuisance variables. This is a focused audit, not a proof over all states.
    columns = np.unique(np.r_[
        np.arange(3), np.arange(3, problem.width, 3),
        4*problem.width+np.arange(0, problem.width, 3),
        np.arange(problem.pose_size, len(initial))])
    reduced_pattern = pattern[:, columns]
    reduced, stencil = _observed_sparsity(
        problem, initial, 2, rows.shape[1],
        active=np.isin(np.arange(len(initial)), columns), return_coloring_stencil=True)
    np.testing.assert_array_equal(reduced.toarray(), reduced_pattern.toarray())
    np.testing.assert_array_equal(group_columns(stencil), group_columns(reduced_pattern))
    lazy, lazy_colors = _observed_sparsity(
        problem, initial, 2, rows.shape[1],
        active=np.isin(np.arange(len(initial)), columns),
        return_coloring_stencil=True, lazy_rows=True)
    sample_rows = np.arange(0, reduced.shape[0], 3)
    np.testing.assert_array_equal(lazy[sample_rows].toarray(), reduced[sample_rows].toarray())
    np.testing.assert_array_equal(group_columns(lazy_colors), group_columns(stencil))

    def residual(reduced):
        value = initial.copy()
        value[columns] = reduced
        return problem.joint_residual(value, 2).ravel()

    reference = approx_derivative(residual, initial[columns], method="2-point")
    colored = approx_derivative(
        residual, initial[columns], method="2-point", sparsity=reduced_pattern).toarray()
    omitted = reference[reduced_pattern.toarray() == 0]
    np.testing.assert_allclose(omitted, 0., atol=1e-7)
    np.testing.assert_allclose(colored, reference, atol=1e-6, rtol=2e-5)
    # Seven-key neighborhoods couple both keys across all pose/anchor columns,
    # while region_image couples only lower-body/anchor/texture controls (not
    # upper-body joints, so texture weights can share colors with upper-body).
    pose_and_anchor_count = int(np.sum(columns < problem.anchor_end))
    assert len(np.unique(group_columns(reduced_pattern))) == pose_and_anchor_count
    foot_chain = problem._foot_chain_joint_indices()
    foot_region_cols = [
        i for i, col in enumerate(columns)
        if col >= problem.pose_size
        or (col % problem.width) < 3
        or problem.joints[((col % problem.width) - 3) // 3] in foot_chain
    ]
    assert len(np.unique(group_columns(reduced_pattern[:, foot_region_cols]))) == len(foot_region_cols)
    # Also verify the actual production owner can cross the process boundary.
    restored = pickle.loads(pickle.dumps(problem))
    restored.cache = None
    np.testing.assert_array_equal(restored.joint_residual(initial, 2), rows)


def test_serialized_source_region_requires_intact_inferred_correspondence():
    import json
    from copy import deepcopy
    from exercise_motion_pkg.coupled_trajectory_initialization import EpisodeSourceComparison

    problem, initial = _production_dependency_fixture(True)
    comparison = EpisodeSourceComparison.__new__(EpisodeSourceComparison)
    comparison.problem = problem
    points = problem.rig.decode(problem.rig.initial)
    comparison.payload = {
        "fixedRig": problem.payload,
        "nativeFootGeometry": problem.geometry,
        "frames": [{"joints": dict(zip(problem.rig.names, point.tolist()))}
                   for point in points],
    }
    proposal = comparison.materialize(initial, (None, problem.rig.initial))
    payload = json.loads(json.dumps(proposal, default=lambda obj: obj.tolist(), allow_nan=False))
    rows = {}
    comparison._serialized_region_rows(payload, rows)
    assert set(rows) == {("sourceRegion", 0, "image"), ("sourceRegion", 0, "reach")}
    assert np.any(rows["sourceRegion", 0, "image"][1:] < 0.)
    for modified, expected in (("missing", "coverage"), ("clock", "identity"),
                               ("weights", "weights")):
        corrupted = deepcopy(payload)
        receipt = corrupted["episodeRegionCorrespondence"][0]
        if modified == "missing":
            del corrupted["episodeRegionCorrespondence"]
        elif modified == "clock":
            receipt["sourceTimesSec"][0] += .001
        else:
            receipt["shoeVertexWeights"][0] = -.1
        with pytest.raises(ValueError, match=expected):
            comparison._serialized_region_rows(corrupted, {})


def test_observed_snapshot_removes_unused_initializer_closures_without_changing_residual():
    from exercise_motion_pkg.coupled_solver_execution import snapshot_observed_problem

    problem, initial = _production_dependency_fixture(True)

    def forbidden(*args):
        raise AssertionError("initializer-only callback used by observed solver")

    problem.project = forbidden
    for spec in problem.specs:
        spec["projectEmittedPoints"] = forbidden
    expected = problem.joint_residual(initial, 2)
    snapshot = snapshot_observed_problem(problem)
    restored = pickle.loads(pickle.dumps(snapshot))
    np.testing.assert_array_equal(restored.joint_residual(initial, 2), expected)
    assert problem.project is forbidden
    assert all(spec["projectEmittedPoints"] is forbidden for spec in problem.specs)


def test_observed_regions_share_exact_exposure_playback(monkeypatch):
    from exercise_motion_pkg import coupled_trajectory_initialization as owner

    problem, initial = _production_dependency_fixture(True)
    region = problem.regions[0]
    other = {**region, "side": "right", "cursors": region["cursors"][::-1]}
    problem.regions = [region, other]
    initial = np.r_[initial, np.zeros(problem.texture_vertex_count)]
    original = owner._sample_playback_domain
    queries = []

    def record(payload, cursors, **kwargs):
        queries.append(cursors.copy())
        return original(payload, cursors, **kwargs)

    monkeypatch.setattr(owner, "_sample_playback_domain", record)
    batched = problem.region_margins(initial, problem.payload)
    assert len(queries) == 1
    np.testing.assert_array_equal(queries[0], region["cursors"])
    for selected, rows in zip((region, other), batched, strict=True):
        problem.regions = [selected]
        isolated = problem.region_margins(initial, problem.payload)[0]
        np.testing.assert_allclose(rows, isolated, rtol=0., atol=1e-12)


def test_shortest_rotations_vectorized_parity():
    from scipy.spatial.transform import Rotation
    from exercise_motion_pkg.supported_contact_rig import _shortest_rotations

    rng = np.random.default_rng(123)
    src = rng.normal(size=(30, 3))
    tgt = rng.normal(size=(30, 3))
    src[0], tgt[0] = [1., 0., 0.], [1., 0., 0.]
    src[1], tgt[1] = [0., 1., 0.], [0., -1., 0.]
    src[2], tgt[2] = [0., 0., 1.], [0., 1e-13, -1.]
    expected = np.array([
        Rotation.align_vectors((s / np.linalg.norm(s))[None, :],
                               (t / np.linalg.norm(t))[None, :])[0].as_matrix()
        for s, t in zip(src, tgt, strict=True)
    ])
    np.testing.assert_allclose(_shortest_rotations(src, tgt), expected, rtol=0., atol=1e-12)
    assert _shortest_rotations(np.empty((0, 3)), np.empty((0, 3))).shape == (0, 3, 3)
    with pytest.raises(ValueError, match="undefined"):
        _shortest_rotations(np.array([[0., 0., 0.]]), np.array([[1., 0., 0.]]))


def test_evaluate_selected_rows_parity_and_unilateral_material_contact():
    problem, initial = _production_dependency_fixture(True)
    ep = dict(problem.tracks["left"]["episodes"][1])
    ep["primitiveId"] = "wearShoe:right_ankle->right_foot"
    ep["anchorId"] = "inferred-qualified-stationary:right:2:7"
    problem.tracks["right"] = {
        **problem.tracks["left"],
        "active": [i >= ep["startFrame"] and i <= ep["endFrame"] for i in range(problem.count)],
        "anchorIds": [ep["anchorId"] if ep["startFrame"] <= i <= ep["endFrame"] else None
                      for i in range(problem.count)],
        "episodes": [ep],
    }
    problem.tracks["left"] = {
        **problem.tracks["left"],
        "active": [False] * problem.count,
        "anchorIds": [None] * problem.count,
        "episodes": [],
    }
    problem.anchor_groups = []
    problem.anchor_end = problem.pose_size
    value = np.zeros(problem.anchor_end + problem.texture_vertex_count)
    value[:problem.pose_size] = np.random.default_rng(11).normal(0., 1e-3, problem.pose_size)
    with problem.hard_margin_difference_replay():
        base = problem.hard_contract_margins(value, subdivisions=4).ravel()
        width = len(problem.labels)
        left_col = problem.labels.index("left_material_contact")
        right_col = problem.labels.index("right_material_contact")
        # Left has no active episodes so it must not inherit right's residual.
        assert np.all(base[left_col::width] > 0.)
        assert not np.array_equal(base[left_col::width], base[right_col::width])
        trial = value.copy()
        trial[3] += 5e-4
        full = problem.hard_contract_margins(trial, subdivisions=4).ravel()
        rows = np.unique(np.r_[
            np.argmin(base.reshape(-1, width), axis=0) * width + np.arange(width),
            np.arange(0, len(base), 7),
        ])
        selected = problem.evaluate_selected_rows(trial, 4, rows)
        np.testing.assert_allclose(selected[rows], full[rows], rtol=0., atol=1e-13)


def test_hinge_direction_events_sample_indices_parity():
    from exercise_motion_pkg.physical_validation import PreparedHingeContext, hinge_direction_events

    problem, initial = _production_dependency_fixture(True)
    ref = problem.rig.decode(problem.rig.initial)
    pts = ref.copy()
    pts[:, problem.rig.names.index("left_knee"), 2] += 0.05
    prepared = PreparedHingeContext()
    full_margins = {}
    hinge_direction_events(pts, problem.rig.names, ref, fps=30., constraint_out=full_margins, prepared=prepared)
    sample_indices = np.array([1, 4, 7])
    sub_margins = {}
    hinge_direction_events(
        pts[sample_indices], problem.rig.names, ref, fps=30.,
        constraint_out=sub_margins, prepared=prepared, sample_indices=sample_indices)
    assert set(sub_margins) == set(full_margins)
    for label in full_margins:
        np.testing.assert_allclose(sub_margins[label], full_margins[label][sample_indices], rtol=0., atol=1e-14)


def test_colored_csr_difference_unsorted_rows_selective_and_dense_jacobian(tmp_path):
    from scipy.optimize._numdiff import approx_derivative, group_columns
    from exercise_motion_pkg.coupled_solver_execution import _colored_csr_difference, restore_feasibility

    x = np.array([0.1, -0.2, 0.3, 0.05])
    bounds = (np.full(4, -2.), np.full(4, 2.))

    def margins(v):
        return np.array([
            v[0] ** 2 - v[1],
            v[1] + 2. * v[2],
            v[2] ** 2 - 0.1 * v[3],
            float(np.sum(v ** 2) - 0.05),
        ])

    pattern = csr_matrix(np.array([
        [1, 1, 0, 0],
        [0, 1, 1, 0],
        [0, 0, 1, 1],
        [1, 1, 1, 1],
    ], dtype=bool))
    base = margins(x)
    unsorted_rows = np.array([2, 0, 1])
    groups = group_columns(pattern[unsorted_rows].tocsr())
    jac = _colored_csr_difference(
        None, x, base, bounds, pattern, groups, unsorted_rows,
        selective_probe=lambda v, rs: np.where(np.isin(np.arange(4), rs), margins(v), 0.),
    )
    ref = approx_derivative(margins, x, method="2-point", bounds=bounds)
    np.testing.assert_allclose(jac[unsorted_rows].toarray(), ref[unsorted_rows], rtol=0., atol=1e-10)

    def dense_row_jac(center, b, row_ids, bnds):
        handled = np.asarray([r for r in row_ids if r == 3], dtype=int)
        if not handled.size:
            return handled, None
        row3 = approx_derivative(lambda v: margins(v)[3:4], center, method="2-point", bounds=bnds)
        return handled, csr_matrix((row3.ravel(), np.arange(4), [0, 0, 0, 0, 4]), shape=(4, 4))

    restored = restore_feasibility(
        margins, x, bounds, pattern, monotonic() + 10., SolverEvidence(tmp_path),
        max_nfev=15, family_width=4,
        selective_margins=lambda v, rs: np.where(np.isin(np.arange(4), rs), margins(v), 0.),
        dense_row_jacobian=dense_row_jac,
    )
    assert restored is not None and np.all(margins(restored) >= 0.)
