from time import monotonic
from types import SimpleNamespace

import numpy as np
import pytest
from scipy.sparse import eye

from exercise_motion_pkg import coupled_trajectory_initialization as trajectory
from exercise_motion_pkg.fit_runtime import candidate_fit_session, fit_input_key


def test_timed_out_root_seed_is_rechecked_before_use(tmp_path, monkeypatch):
    monkeypatch.setenv("EXERCISE_MOTION_SOLVER_CACHE", "on")
    initial, bounds = np.zeros(2), np.ones(2)
    problem = SimpleNamespace(
        project=lambda x: x, cache=None, specs=[{"projectEmittedPoints": lambda x: x}],
        pins=np.array([False, True]), floor=0.)
    projection = ("source", {"left": []}, np.array([True, False]))
    calls = []

    def interrupted(residual, start, **kwargs):
        calls.append(tuple(start))
        residual(np.array([.5, .25]))
        residual(np.array([.1, .1]))  # A later, worse iterate must not replace the best.
        raise TimeoutError

    monkeypatch.setattr(trajectory, "least_squares", interrupted)

    def attempt(target, deadline):
        key = trajectory._trajectory_progress_key(problem, initial, bounds, projection)
        _, report = trajectory._bounded_feasibility(
            initial, bounds, lambda x: x - target, eye(2), deadline=deadline, progress_key=key)
        assert not report["feasible"] and report["stopReason"] == "deadline"
        return report["warmStart"]

    with candidate_fit_session(tmp_path) as session:
        first = attempt(1., monotonic() + 10.)
        assert first["saved"] and not first["loaded"]
        assert session.path.is_file()
    with candidate_fit_session(tmp_path) as session:
        assert attempt(1., monotonic() + 10.)["used"]
        assert calls == [(0., 0.), (.5, .25)]
        assert not attempt(1., monotonic() - 1.)["used"]
        assert len(calls) == 2
        # The same vector can have worse margins on re-evaluation.
        _, result = trajectory._bounded_feasibility(
            initial, bounds, lambda x: -x - .1, eye(2), deadline=monotonic() + 10.,
            progress_key=first["key"])
        assert result["warmStart"]["loaded"] and not result["warmStart"]["used"]
        assert calls[-1] == (0., 0.)

        record = session.trajectories[first["key"]]
        for values in ([.3, .25], [2., .25], [float("nan"), .25], [.9]):
            record["values"] = values
            if values != [.3, .25]:  # First mutation retains the old checksum.
                record["digest"] = fit_input_key([first["key"], values])
            assert not attempt(1., monotonic() + 10.)["loaded"]
            record = session.trajectories[first["key"]]


def test_root_progress_is_bound_to_source_constraints_and_cache_policy(tmp_path, monkeypatch):
    monkeypatch.setenv("EXERCISE_MOTION_SOLVER_CACHE", "on")
    initial, bounds = np.zeros(2), np.ones(2)
    problem = SimpleNamespace(project=lambda x: x, cache=None, specs=[], cyclic=True)
    projection = ("source", {"left": []}, np.array([True, False]))
    key = trajectory._trajectory_progress_key
    with candidate_fit_session(tmp_path):
        expected = key(problem, initial, bounds, projection)
        assert expected
        assert key(problem, initial, bounds, ("other", *projection[1:])) != expected
        assert key(problem, initial, bounds, (*projection[:2], ~projection[2])) != expected
        assert key(problem, initial, bounds * .5, projection) != expected
        problem.cyclic = False
        assert key(problem, initial, bounds, projection) != expected
        monkeypatch.setenv("EXERCISE_MOTION_SOLVER_CACHE", "off")
        assert key(problem, initial, bounds, projection) is None


def test_zero_violation_skips_jacobian_and_rechecks_seed_on_retry(tmp_path, monkeypatch):
    monkeypatch.setenv("EXERCISE_MOTION_SOLVER_CACHE", "on")
    solves = []

    def solve(residual, start, **kwargs):
        solves.append(tuple(start))
        residual(np.array([.5]))
        pytest.fail("A Jacobian after exact feasibility can consume the remaining deadline")

    monkeypatch.setattr(trajectory, "least_squares", solve)
    for retry in (False, True):
        with candidate_fit_session(tmp_path):
            calls = []

            def margins(value):
                calls.append(float(value[0]))
                return value - .5

            value, report = trajectory._bounded_feasibility(
                np.zeros(1), np.ones(1), margins, eye(1), deadline=monotonic() + 10.,
                progress_key="exact")
            assert report["feasible"] and value[0] == .5
            assert report["warmStart"]["used"] is retry
            assert calls == [0., .5]
    assert solves == [(0.,)]
