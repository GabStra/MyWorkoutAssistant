"""Progressive Levenberg-Marquardt over a low-dimensional temporal cosine basis.

Unknowns are basis coefficients per rig parameter column; the Jacobian is analytic. Stages grow the
basis (coarse -> fine) and warm-start from the previous stage. ``budget`` caps residual evaluations
per stage (legacy ``max_nfev`` semantics, never divided or lowered); the reported count is the sum.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from exercise_motion_v2.contracts import Contact, FitResult, PoseTrack, digest
from exercise_motion_v2.fit import canonical, normal, objective, rig as rigmod
from exercise_motion_v2.fit.arm_wrap import arm_wrap_seed
from exercise_motion_v2.fit.deadline import Deadline
from exercise_motion_v2.fit.lm import levenberg_marquardt
from exercise_motion_v2.fit.objective import Weights
from exercise_motion_v2.fit.support import Support

DEFAULT_BUDGET = 480          # legacy evaluationBudget of the fixed-rig stage
DEFAULT_STAGES = (4, 8)   # basis functions per parameter column, coarse to fine
CONTACT_GAP_M = 0.02


def cosine_basis(frames: int, count: int) -> np.ndarray:
    """(frames, count) orthonormal-ish cosine basis; count is capped by the frame count."""
    count = min(count, frames)
    s = (np.arange(frames) + 0.5) / frames
    return np.cos(np.pi * np.outer(s, np.arange(count)))


def contacts_from_observed(pose: PoseTrack, surface="floor", max_gap_m=CONTACT_GAP_M) -> tuple[Contact, ...]:
    """One Contact per run of source-observed contact frames (>=2 frames)."""
    out = []
    for joint, flags in (pose.observed_contact or {}).items():
        padded = np.concatenate([[0], np.asarray(flags, dtype=int), [0]])
        edges = np.flatnonzero(np.diff(padded))
        for start, stop in zip(edges[::2], edges[1::2]):
            if stop - start >= 2:
                out.append(Contact(joint, surface, int(start), int(stop - 1), max_gap_m))
    return tuple(out)


@dataclass(frozen=True)
class Problem:
    """Everything a residual evaluation needs besides the unknowns."""
    rig: rigmod.Rig
    pose: PoseTrack
    contacts: tuple[Contact, ...]
    support: Support
    weights: Weights
    constraints: objective.Constraints
    fps: float


def _terms(coeffs: np.ndarray, basis: np.ndarray, prob: Problem):
    """All objective terms for basis coefficients ``coeffs``; each is (residual, lazy Jacobian)."""
    params = basis @ coeffs.reshape(basis.shape[1], -1)
    kin = objective.Kinematics(rigmod.forward(params, prob.rig),
                               lambda: rigmod.joint_jacobian(params, prob.rig), params.shape[1])
    w, rig, c = prob.weights, prob.rig, prob.constraints
    return [objective.data_term(kin, prob.pose.joints, prob.pose.confidence, w),
            objective.smoothness_term(kin, w),
            objective.contact_term(kin, prob.contacts, rig.names, prob.support.surfaces, prob.support.clearance, w),
            objective.mirror_term(kin, rig.parents, rigmod.mirror_pairs(rig), w),
            objective.bend_term(kin, c, w), objective.span_term(kin, c, w), objective.sagittal_term(kin, c, w), objective.settling_term(kin, c, prob.fps, w)]


def _residual(coeffs, basis, prob):
    return np.concatenate([t[0] for t in _terms(coeffs, basis, prob)])


def _row_groups(coeffs, basis, prob):
    return [group for term in _terms(coeffs, basis, prob) for group in term[1]()]


def _jacobian(coeffs, basis, prob):
    return normal.dense_jacobian(_row_groups(coeffs, basis, prob), basis, prob.rig.dof)


def _normal(coeffs, residual, basis, prob):
    return normal.normal_equations(_row_groups(coeffs, basis, prob), residual, basis, prob.rig.dof)


def _project(params, basis):
    return np.linalg.lstsq(basis, params, rcond=None)[0]


_STAGES: dict[str, tuple] = {}  # a retry repeats the earlier stages exactly, so their results are kept


def _stage_key(params0, count, prob: Problem, budget) -> str:
    return digest(params0, count, budget, prob.rig.lengths, prob.pose.joints, prob.pose.confidence,
                  repr((prob.rig.names, prob.contacts, prob.weights, sorted(prob.support.clearance.items()))),
                  *[np.asarray(v) for _, v in sorted(prob.support.surfaces.items())])


def _solve_stage(params0, count, prob: Problem, budget, deadline: Deadline | None):
    key = _stage_key(params0, count, prob, budget)
    if key in _STAGES:
        return _STAGES[key]
    basis = cosine_basis(params0.shape[0], count)
    x, cost, evaluations = levenberg_marquardt(
        lambda c: _residual(c, basis, prob), lambda c, r: _normal(c, r, basis, prob),
        _project(params0, basis).ravel(), budget, should_stop=deadline.expired if deadline else (lambda: False))
    result = basis @ x.reshape(basis.shape[1], -1), cost, evaluations
    if not (deadline and deadline.expired()):  # a stage cut short by the clock is not the stage's result
        while len(_STAGES) >= 8:
            _STAGES.pop(next(iter(_STAGES)))
        _STAGES[key] = result
    return result


def _problem(pose, support, weights):
    support = support or Support()
    rig = rigmod.build_rig(pose.joints, pose.joint_names)
    contacts = contacts_from_observed(pose) if support.contacts is None else tuple(support.contacts)
    fps = 1.0 / float(np.median(np.diff(pose.times_s))) if len(pose.times_s) > 1 else 30.0
    return Problem(rig, pose, contacts, support, weights or Weights(),
                   objective.build_constraints(pose.joints, rig.names, rig.parents, fps), fps)


def evaluate_seed(pose: PoseTrack, joints: np.ndarray, support: Support | None) -> FitResult:
    """Score an initialized rigid pose with the solver objective, before any LM iterations."""
    prob = _problem(pose, support, None)
    params = rigmod.observed_params(joints, prob.rig)
    if not np.allclose(rigmod.forward(params, prob.rig), joints, atol=1e-9, rtol=0):
        raise ValueError("initialized joints do not match the source rig")
    residual = _residual(params.ravel(), np.eye(len(params)), prob)
    return FitResult(joints=joints, params=params, contacts=prob.contacts,
                     objective=float(0.5 * residual @ residual), evaluations=0, budget=DEFAULT_BUDGET)


def fit_pose_track(pose: PoseTrack, support: Support | None = None, *, budget: int = DEFAULT_BUDGET,
                   stages: tuple[int, ...] = DEFAULT_STAGES, weights: Weights | None = None,
                   mirror_strength: float = 0.0, deadline: Deadline | None = None, cyclic: bool = True) -> FitResult:
    """Fit rigid-bone joints to ``pose`` under ``support`` (default: observed-contact evidence, floor at 0).

    ``budget`` is never lowered; ``deadline`` only stops early and the best finite stage is returned.
    ``mirror_strength`` > 0 applies optional canonical mirroring after the fit.

    No objective term crosses the loop seam, so a ``cyclic`` fit follows a reference whose arms end away from
    where they began. The arm closure that initialization applies is applied to the fit as well.
    ``params`` stay as solved, before mirroring and closure."""
    prob = _problem(pose, support, weights)
    rig, contacts = prob.rig, prob.contacts
    params, evaluations, cost = rigmod.observed_params(pose.joints, rig), 0, np.inf
    for count in stages:
        if deadline and evaluations and deadline.expired():
            break
        candidate, stage_cost, used = _solve_stage(params, count, prob, budget, deadline)
        evaluations += used
        if not (np.isfinite(stage_cost) and stage_cost <= cost):
            break  # recovery: a finer basis must not worsen the objective; keep the last good stage
        params, cost = candidate, stage_cost
    if not np.isfinite(cost):
        raise RuntimeError("fit produced no finite stage; refuse to return unverified joints")
    joints = canonical.mirror_blend(rigmod.forward(params, rig), rigmod.mirror_pairs(rig), mirror_strength,
                                    rig.root, (rig.names.index("left_hip"), rig.names.index("right_hip")))
    closed = arm_wrap_seed(joints, rig.names, pose.joints, fps=prob.fps, cyclic=cyclic, observed=pose.observed_joints)
    joints = joints if closed is None else closed
    return FitResult(joints=joints, params=params, contacts=contacts,
                     objective=cost, evaluations=evaluations, budget=budget)
