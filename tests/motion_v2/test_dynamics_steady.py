"""A simulated loop is accepted only once it has settled, every solve of it succeeded, and it can be run again."""
import pickle
from types import SimpleNamespace

import mujoco
import numpy as np
import pytest

from exercise_motion_v2 import dynamics
from exercise_motion_v2.contracts import SMPL_NAMES
from exercise_motion_v2.dynamics import control, replay
from exercise_motion_v2.dynamics.humanoid import Model, Skeleton
from exercise_motion_v2.dynamics.simulate import DT

from motion_fixtures import standing


def still():
    joints = standing()
    spec = dict(floor_y=0.0, names=list(SMPL_NAMES), joints0=joints[0].tolist(), equipment=[], objects=[])
    model = Model(Skeleton(joints, list(SMPL_NAMES)), 0.0, spec, np.eye(3), dt=DT)
    on = np.array([["heel" in name or "toe" in name or "ball" in name for name, *_ in model.points]] * 6)
    mujoco.mj_kinematics(model.m, model.d)
    q = model.m.qpos0.copy()
    q[1] -= model.surface(model.points_world(model.d), model.pt_r)[0].min() + .001  # soles just on the floor
    return model, dict(Q=np.repeat(q[None], 6, axis=0), on=on)


def test_the_simulation_ends_once_one_cycle_repeats_the_last():
    model, ref = still()
    sim = control.simulate(model, ref, 30, cycles=6, until=(2, 1.0))
    assert sim["fell"] is None and len(sim["cycle_change_m"]) == 1
    sim = control.simulate(model, ref, 30, cycles=4, until=(2, 0.0))  # a bound nothing meets: up to the cap
    assert len(sim["cycle_change_m"]) == 3 and sim["sim_s"] == pytest.approx(4 * sim["period"], abs=2 * DT * 8)


def test_a_solve_that_is_not_solved_counts_as_a_failure(monkeypatch):
    real = control.proxsuite.proxqp.dense.QP

    class Stopped:
        def __init__(self, *size):
            self.qp = real(*size)
            self.settings, self.init = self.qp.settings, self.qp.init

        def solve(self):
            self.qp.solve()  # a usable answer under any other status is still not a solution
            status = control.proxsuite.proxqp.QPSolverOutput.PROXQP_MAX_ITER_REACHED
            self.results = SimpleNamespace(x=self.qp.results.x, info=SimpleNamespace(status=status))

    model, ref = still()
    assert control.simulate(model, ref, 30, cycles=1)["qp_fail"] == 0
    monkeypatch.setattr(control.proxsuite.proxqp.dense, "QP", Stopped)
    assert control.simulate(model, ref, 30, cycles=1)["qp_fail"] == 50  # every control step of 0.2 s at 250 Hz


@pytest.mark.parametrize("fell, changes, steady", [
    (None, [3.0, 0.4], True), (None, [0.4, 3.0], False), (None, [], False), ({"t": 1.0, "why": "com"}, [0.1], False)])
def test_a_motion_still_changing_between_cycles_fails(fell, changes, steady):
    metrics = dict(fell=fell, cycle_change_cm=changes, qp_infeasible_steps=0, worst_penetration_cm=0.0,
                   joint_range_violation_deg=0.0)
    motion = dynamics.Motion(None, None, None, None, None, 0.0, metrics, {})
    assert {c.name: c.passed for c in dynamics.checks(motion)}["physics_steady_state"] is steady


def test_a_recorded_input_is_run_again_as_it_was(monkeypatch):
    spec = dict(objects=[])
    saved = replay.record((np.arange(3), spec), 7)
    spec["objects"].append("written by the run")
    seen = {}
    monkeypatch.setattr(replay, "run_balance", lambda *a, cycles: seen.update(args=a, cycles=cycles))
    replay.replay(saved)
    assert seen["cycles"] == 7 and seen["args"][1] == dict(objects=[])
    assert np.array_equal(seen["args"][0], np.arange(3))
    assert set(pickle.loads(saved)["revision"]) == {"commit", "sources", "mujoco", "proxsuite", "numpy"}
