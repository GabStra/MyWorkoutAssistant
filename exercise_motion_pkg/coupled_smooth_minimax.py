"""Working-set solution of a coupled restoration model with native norms."""

import numpy as np


def smooth_minimax_step(margins, jacobians, lower, upper, *, baseline,
                        soft_families, norm_models, deadline=None, objective_mode='fair'):
    """Solve the complete affine and vector-norm model, or return no proposal.

    The working set is only a solver optimization: every omitted row is
    rechecked before a proposal is returned. Production still validates the
    complete nonlinear state and its independent gates.
    """
    from contextlib import nullcontext
    from time import monotonic
    from scipy.optimize import minimize

    try:
        from threadpoolctl import threadpool_limits
    except ImportError:
        threadpool_limits = None

    families = list(margins)
    n, f = len(lower), len(families)
    blocks, offsets = [], []
    for i, key in enumerate(families):
        values = np.asarray(margins[key], float).reshape(-1)
        extra = np.zeros((len(values), f + 1))
        extra[:, i] = 1.
        offsets.append(values)
        blocks.append(np.column_stack((jacobians[key], extra)))
        if baseline[key] > 0. and key not in soft_families:
            row = np.zeros(n + f + 1)
            row[n + i], row[-1] = -1. / baseline[key], 1.
            offsets.append(np.zeros(1))
            blocks.append(row[None, :])
    offset, matrix = np.concatenate(offsets), np.vstack(blocks)
    norms = [(families.index(key), np.asarray(v, float), np.asarray(j, float))
             for key, (v, j) in norm_models.items()]

    def values(x):
        rows = [offset + matrix @ x]
        for index, vector, jac in norms:
            actual = vector + np.einsum('nck,k->nc', jac, x[:n])
            rows.append(1. - np.linalg.norm(actual, axis=1) + x[n + index])
        return np.concatenate(rows)

    def derivatives(x):
        rows = [matrix]
        for index, vector, jac in norms:
            actual = vector + np.einsum('nck,k->nc', jac, x[:n])
            length = np.linalg.norm(actual, axis=1)
            gradient = -np.einsum('nc,nck->nk', actual / np.maximum(length[:, None], 1e-12), jac)
            extra = np.zeros((len(actual), f + 1))
            extra[:, index] = 1.
            rows.append(np.column_stack((gradient, extra)))
        return np.vstack(rows)

    groups, start = [], 0
    for rows in offsets:
        groups.append(np.arange(start, start + len(rows)))
        start += len(rows)
    for _, vector, _ in norms:
        groups.append(np.arange(start, start + len(vector)))
        start += len(vector)
    x0 = np.r_[np.zeros(n), [baseline[k] for k in families], 1.]
    if objective_mode == 'fair':
        objective = np.r_[np.zeros(n), [1e-6 / max(baseline[k], 1.) for k in families], 1.]
    elif objective_mode == 'balanced':
        objective = np.r_[np.zeros(n), [1. / baseline[k] if baseline[k] > 1e-8
                                      and k not in soft_families else 0. for k in families], 1e-6]
    else:
        raise ValueError('coupled restoration objective mode is invalid')
    bounds = list(zip(lower, upper)) + [
        (0., None if key in soft_families else baseline[key]) for key in families] + [(0., 1.)]
    active = set()
    with threadpool_limits(limits=1, user_api='blas') if threadpool_limits else nullcontext():
        initial = values(x0)
        for group in groups:
            active.update(group[np.argsort(initial[group])[:16]].tolist())
        current = x0
        for outer in range(12):
            if deadline is not None and monotonic() >= deadline:
                raise TimeoutError('coupled smooth model deadline exceeded')
            selected = np.array(sorted(active), dtype=int)

            def check_deadline(_):
                if deadline is not None and monotonic() >= deadline:
                    raise TimeoutError('coupled smooth model deadline exceeded')

            result = minimize(lambda x: objective @ x, current, jac=lambda x: objective,
                              bounds=bounds,
                              constraints=[{'type': 'ineq',
                                            'fun': lambda x: values(x)[selected],
                                            'jac': lambda x: derivatives(x)[selected]}],
                              method='SLSQP', callback=check_deadline,
                              options={'maxiter': 250, 'ftol': 1e-8})
            current = result.x
            measured = values(current)
            if not np.isfinite(current).all() or not np.isfinite(measured).all():
                return None
            additions = set()
            for group in groups:
                violated = group[measured[group] < -1e-7]
                additions.update(violated[np.argsort(measured[violated])[:16]].tolist())
            additions -= active
            if not additions:
                if not result.success or np.min(measured, initial=0.) < -1e-7:
                    return None
                return {'status': 'proposal', 'step': np.asarray(current[:n]),
                        'baseline': baseline,
                        'modeled': dict(zip(families, current[n:-1])),
                        'modelSolver': 'smooth_working_set', 'modelRounds': outer + 1,
                        'objectiveMode': objective_mode,
                        'modelMinimumMargin': float(np.min(measured, initial=0.))}
            active.update(additions)
    return None
