"""Levenberg-Marquardt on the normal equations. Pure numerics: no rig, pose or contact knowledge.

Trial steps evaluate only the residual; the Jacobian is built once per accepted step.
"""
from __future__ import annotations

from typing import Callable

import numpy as np

Vector = Callable[[np.ndarray], np.ndarray]


def levenberg_marquardt(residual: Vector, jacobian: Vector, x0: np.ndarray, budget: int, *,
                        should_stop: Callable[[], bool] = lambda: False,
                        ftol: float = 1e-4, xtol: float = 1e-6) -> tuple[np.ndarray, float, int]:
    """Minimise 0.5*|r|^2. ``budget`` caps residual evaluations (initial one included), like ``max_nfev``.

    ``should_stop`` is polled before every trial (wall-clock deadline); the best accepted x is returned.
    Returns (x, cost, evaluations). Rejected trial steps cost an evaluation; the damping adapts.
    """
    x, r = x0.copy(), residual(x0)
    cost, evaluations, damping = 0.5 * float(r @ r), 1, 1e-3
    jac = jacobian(x)
    gradient, normal = jac.T @ r, jac.T @ jac
    while evaluations < budget and not should_stop():
        step = -np.linalg.solve(normal + damping * (np.diag(np.diag(normal)) + 1e-9 * np.eye(len(x))), gradient)
        trial_r = residual(x + step)
        evaluations += 1
        trial_cost = 0.5 * float(trial_r @ trial_r)
        if not trial_cost < cost:
            damping *= 4.0
            if damping > 1e12:
                break
            continue
        converged = cost - trial_cost < ftol * cost or np.linalg.norm(step) < xtol * (xtol + np.linalg.norm(x))
        x, r, cost, damping = x + step, trial_r, trial_cost, damping / 3.0
        jac = jacobian(x)
        gradient, normal = jac.T @ r, jac.T @ jac
        if converged:
            break
    return x, cost, evaluations
