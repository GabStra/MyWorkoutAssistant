"""Real SciPy trials and differentiation must have separate authority."""
import json
import pickle
from time import monotonic

import numpy as np
import pytest
from scipy.sparse import csr_matrix

from exercise_motion_pkg.coupled_solver_execution import (
    InitialFeasibilityRequired, SolverEvidence, measured_least_squares,
    restore_feasibility,
)


def test_real_scipy_rejects_trials_but_differentiates_outside_domain(tmp_path):
    seen = []

    def residual(x):
        seen.append(x.copy())
        return x - np.array([1., .5])

    result = measured_least_squares(
        residual, np.zeros(2), (-np.inf, np.inf), csr_matrix(np.eye(2)),
        monotonic()+10., SolverEvidence(tmp_path), max_nfev=15,
        trial_feasible=lambda x: bool(x[0] <= 0.))
    np.testing.assert_array_equal(result.x, np.zeros(2))
    np.testing.assert_allclose(result.jac.toarray(), np.eye(2))
    assert any(x[0] > 0. for x in seen)
    checkpoint = pickle.loads((tmp_path / "checkpoint.pkl").read_bytes())
    np.testing.assert_array_equal(checkpoint["value"], np.zeros(2))
    events = [json.loads(s) for s in (tmp_path / "phases.jsonl").read_text().splitlines()]
    assert any(e["event"] == "trial_rejected" for e in events)


def test_real_scipy_accepts_only_valid_progress(tmp_path):
    accepted = []

    class Evidence(SolverEvidence):
        def checkpoint(self, value, kind, **metadata):
            accepted.append(value.copy())
            super().checkpoint(value, kind, **metadata)

    result = measured_least_squares(
        lambda x: x-np.ones(2), np.zeros(2), (-np.inf, np.inf),
        csr_matrix(np.eye(2)), monotonic()+10., Evidence(tmp_path), max_nfev=25,
        trial_feasible=lambda x: bool(x[0] <= .25))
    assert 0. < result.x[0] <= .25
    assert len(accepted) > 1
    assert all(x[0] <= .25 for x in accepted)


def test_invalid_seed_does_not_replace_checkpoint(tmp_path):
    path = tmp_path / "checkpoint.pkl"
    path.write_bytes(b"retained checkpoint")
    with pytest.raises(InitialFeasibilityRequired):
        measured_least_squares(
            lambda x: x, np.ones(2), (-np.inf, np.inf),
            csr_matrix(np.eye(2)), monotonic()+10., SolverEvidence(tmp_path),
            trial_feasible=lambda x: False)
    assert path.read_bytes() == b"retained checkpoint"


def test_restoration_protects_satisfied_rows_and_uses_separate_checkpoint(tmp_path):
    path = tmp_path / "checkpoint.pkl"
    path.write_bytes(b"retained checkpoint")
    # x >= 0 and y <= 0 are already satisfied; y >= -1 needs restoration.
    margins = lambda x: np.array([x[0], -x[1], x[1]+1.])
    restored = restore_feasibility(
        margins, np.array([.1, -2.]), (-np.inf, np.inf),
        csr_matrix([[1, 0], [0, 1], [0, 1]]),
        monotonic()+10., SolverEvidence(tmp_path))
    assert restored is not None
    assert np.all(margins(restored) >= 0.)
    assert path.read_bytes() == b"retained checkpoint"
    assert (tmp_path / "restoration.pkl").exists()


def test_bounded_restoration_never_promotes_a_partial_or_rejected_step(tmp_path):
    path = tmp_path / "checkpoint.pkl"
    path.write_bytes(b"last accepted")
    # Restoration wants positive x, but a satisfied contact row protects x <= 0.
    # This synthetic conflict tests selection, not feasibility of any movement.
    restored = restore_feasibility(
        lambda x: np.array([-x[0], x[0]-1., 1.+x[1]]),
        np.zeros(2), (-np.inf, np.inf),
        csr_matrix([[1, 0], [1, 0], [0, 1]]),
        monotonic()+10., SolverEvidence(tmp_path), max_nfev=12)
    assert restored is None
    assert path.read_bytes() == b"last accepted"
    checkpoint = pickle.loads((tmp_path / "restoration.pkl").read_bytes())
    assert checkpoint["value"][0] <= 0.
    events = [json.loads(s) for s in (tmp_path / "phases.jsonl").read_text().splitlines()]
    assert events[-1]["event"] == "restoration_stopped"
    assert events[-1]["feasible"] is False
    rejected = [e for e in events if e["event"] == "restoration_protected_rejection"]
    assert all(e["worstRows"] == [0] and e["margins"][0] < 0. for e in rejected)
    assert any(e["event"] == "linear_direction" for e in events)


def test_restoration_follows_feasible_protected_boundary(tmp_path):
    margins = lambda x: np.array([-x[0], x[0]+x[1]-1.])
    restored = restore_feasibility(
        margins, np.zeros(2), (-np.inf, np.inf),
        csr_matrix([[1, 0], [1, 1]]),
        monotonic()+10., SolverEvidence(tmp_path))
    assert restored is not None
    assert np.all(margins(restored) >= 0.)
    assert abs(restored[0]) < 1e-8
    assert restored[1] >= 1.


def test_linearized_restoration_still_rejects_nonlinear_boundary_crossing(tmp_path):
    # Tangency is not nonlinear feasibility: y >= x² at the origin.
    margins = lambda x: np.array([x[1]-x[0]**2, x[0]-1.])
    restored = restore_feasibility(
        margins, np.zeros(2), (-np.inf, np.inf),
        csr_matrix([[1, 1], [1, 0]]),
        monotonic()+10., SolverEvidence(tmp_path), max_nfev=3)
    assert restored is None
    saved = pickle.loads((tmp_path/"restoration.pkl").read_bytes())["value"]
    assert margins(saved)[0] >= 0.
    events = [json.loads(row) for row in (tmp_path/"phases.jsonl").read_text().splitlines()]
    assert any(row["event"] == "restoration_protected_rejection" for row in events)


def test_active_set_separates_omitted_nonlinear_row(tmp_path):
    # Initially distant with zero derivative, hence absent from the local LP.
    margins = lambda x: np.array([.001-x[0]**2, x[0]-.2])
    restored = restore_feasibility(
        margins, np.zeros(1), (-np.inf, np.inf), csr_matrix([[1], [1]]),
        monotonic()+10., SolverEvidence(tmp_path), max_nfev=3)
    assert restored is None
    saved = pickle.loads((tmp_path/"restoration.pkl").read_bytes())["value"]
    assert margins(saved)[0] >= 0.
    events = [json.loads(row) for row in (tmp_path/"phases.jsonl").read_text().splitlines()]
    assert any(e["event"] == "dense_separation" and e["addedRows"] == 1
               and e["protectedFailures"] == 1 for e in events)
    from scipy.sparse import load_npz
    jacobian = load_npz(tmp_path/"restoration-jacobian-0.npz")
    assert jacobian.shape == (2, 1)
    np.testing.assert_allclose(jacobian.toarray(), [[0.], [1.]], atol=1e-6)


def test_restoration_domain_error_is_rejected_not_promoted(tmp_path):
    def margins(x):
        if x[0] > .05:
            raise ValueError("outside playback domain")
        return np.array([x[0]-.2])
    restored = restore_feasibility(
        margins, np.zeros(1), (-np.inf, np.inf), csr_matrix([[1]]),
        monotonic()+10., SolverEvidence(tmp_path), max_nfev=2)
    assert restored is None
    saved = pickle.loads((tmp_path/"restoration.pkl").read_bytes())["value"]
    assert saved[0] <= .05
    events = [json.loads(row) for row in (tmp_path/"phases.jsonl").read_text().splitlines()]
    assert any(e["event"] == "trial_domain_rejection" for e in events)


def test_omitted_linear_boundary_is_separated_without_shrinking(tmp_path):
    # The protected row starts beyond 1% of linear reach, but is crossed by
    # the first LP. A satisfied discontinuous row must not be blamed for this
    # already predicted failure (the retained knee's reliability sentinel).
    def margins(x):
        return np.array([.0011-x[0], x[0]+x[1]-.15,
                         np.pi if x[1] < .05 else .15])

    restore_feasibility(
        margins, np.zeros(2), (-np.inf, np.inf),
        csr_matrix([[1, 0], [1, 1], [0, 1]]),
        monotonic()+10., SolverEvidence(tmp_path), max_nfev=2)
    events = [json.loads(row) for row in (tmp_path/"phases.jsonl").read_text().splitlines()]
    separated = [e for e in events if e["event"] == "linear_separation"]
    directions = [e for e in events if e["event"] == "linear_direction"]
    assert separated and separated[0]["addedRows"] == 1
    assert len(directions) == 2
    assert directions[0]["radius"] == directions[1]["radius"] == .1
    assert not any(e["event"] == "restoration_protected_rejection" for e in events)
    saved = pickle.loads((tmp_path/"restoration.pkl").read_bytes())["value"]
    assert margins(saved)[0] >= 0.
    assert margins(saved)[2] >= 0.
