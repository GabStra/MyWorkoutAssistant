"""Bounded full-row trajectory steps in dependency-derived temporal windows.

This is a proposal generator, not an acceptance gate. In particular a lower
least-squares cost is not evidence of physical feasibility.
"""
from time import monotonic

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.optimize import least_squares, linprog, minimize
from scipy.sparse import csr_matrix


class UnreachableCoupledPose(ValueError):
    """A trial cannot be sampled with the production contact constraints."""


def dense_admission_margins(key_points, dense_points, cursors, names, reference,
                            *, fps, direction_authority, cyclic, prepared_hinge=None):
    """Use the production hinge and loop owners on the actual sampled clock."""
    from exercise_motion_pkg.anatomy_constraints import body_scale, hinge_direction_events
    from exercise_motion_pkg.fitting.anatomy.playback_references import playback_reference_samples

    keys = np.asarray(key_points, dtype=float)
    dense = np.asarray(dense_points, dtype=float)
    cursor = np.asarray(cursors, dtype=float)
    reference = np.asarray(reference, dtype=float)
    authority = np.asarray(direction_authority, dtype=bool)
    count = len(keys)
    expected = np.arange((count if cyclic else count - 1) * 4 + (not cyclic)) / 4.
    if (count < 2 or keys.shape != reference.shape or authority.shape != keys.shape[:2]
            or dense.shape != (len(cursor), *keys.shape[1:])
            or not np.isfinite([fps]).all() or fps <= 0
            or not np.isfinite(cursor).all() or cursor.shape != expected.shape
            or not np.allclose(cursor, expected, rtol=0., atol=1e-9) or np.any(cursor < 0)
            or np.any(cursor >= count if cyclic else cursor > count - 1)):
        raise ValueError('coupled admission clock or source reference is malformed')
    first = np.floor(cursor).astype(int)
    # Playback keeps an exact key on that key's authority; only fractional
    # samples require authority from both enclosing keys.
    last = np.ceil(cursor).astype(int)
    last = last % count if cyclic else np.minimum(last, count - 1)
    source, _ = playback_reference_samples(reference, first, last, cursor - first, names)
    hinges = {}
    hinge_direction_events(
        dense, names, source, fps=fps * 4.,
        direction_authority=authority[first] & authority[last],
        constraint_out=hinges, prepared=prepared_hinge)
    rows = [np.asarray(hinges[name], dtype=float) for name in sorted(hinges)]
    if cyclic:
        from exercise_motion_pkg.loop_seam import loop_motion_constraint_rows
        scale = body_scale(dense, names)
        temporal, _ = loop_motion_constraint_rows(
            keys, names, reference, fps=fps, scale=scale)
        rows.append(np.asarray(temporal, dtype=float).ravel())
        # Playback checks root continuity across two rendered cycles, including
        # both seam stencils, using the dense clock and its own body scale.
        if 'pelvis' not in names:
            raise ValueError('coupled root continuity requires pelvis')
        root = np.concatenate((dense[:, names.index('pelvis')],) * 2, axis=0)
        acceleration = np.linalg.norm(np.diff(root, n=2, axis=0), axis=-1)
        rows.append(.05 * scale - acceleration * (fps * 4. / 30.) ** 2)
    return np.concatenate(rows) if rows else np.empty(0, dtype=float)


def bilateral_sole_constraints(sole, fraction, *, floor_limit, contact_limit):
    """Keep both feet in the same nonlinear-replayed constraint system."""
    if not 0. <= fraction <= 1.:
        raise ValueError('constraint progress fraction must be in [0, 1]')
    rows, limits = [], []
    for side in ('left', 'right'):
        block = np.asarray(sole['constraints'][side], dtype=float)
        if block.ndim != 2 or block.shape[1] != 2 or not np.isfinite(block).all():
            raise ValueError('sole constraints must contain finite penetration and support rows')
        metrics = sole['metrics'][side]
        penetration = float(metrics['maximumPenetrationMeters'])
        support = float(metrics['maximumSupportErrorMeters'])
        if not np.isfinite([penetration, support, floor_limit, contact_limit]).all():
            raise ValueError('sole constraint limits must be finite')
        cap = np.asarray([
            max(floor_limit, penetration - fraction * max(penetration - floor_limit, 0.)),
            max(contact_limit, support - fraction * max(support - contact_limit, 0.)),
        ])
        rows.append(block.ravel())
        limits.append(np.broadcast_to(cap, block.shape).ravel())
    return np.concatenate(rows), np.concatenate(limits)


def active_window_basis(pattern, residual, frame_count, coordinate_width, *,
                        cyclic=False, translation_radius=.01,
                        rotation_radius=.04):
    """One smooth, dynamically located direction per coordinate component.

    Activity is capped *only for window selection*: a single stiff row must
    not erase the windows of smaller hard physical failures. All objective
    rows, including source fidelity and currently inactive inequalities, are
    still evaluated and differentiated by the solver. There are no anatomical
    or exercise-name branches.
    """
    pattern = csr_matrix(pattern, dtype=bool)
    residual = np.asarray(residual, dtype=float).reshape(-1)
    if pattern.shape != (residual.size, frame_count * coordinate_width):
        raise ValueError("residual dependency dimensions do not match trajectory")
    if not np.all(np.isfinite(residual)):
        raise ValueError("nonfinite baseline residual")
    if min(translation_radius, rotation_radius) <= 0:
        raise ValueError("step radii must be positive")
    activity = np.asarray(
        pattern.T @ np.minimum(np.abs(residual), 1.)).reshape(
            frame_count, coordinate_width)
    activity = gaussian_filter1d(
        activity, 1., axis=0, mode="wrap" if cyclic else "nearest")
    peaks = activity.max(axis=0)
    components = np.flatnonzero(peaks > 0.)
    basis = np.zeros((frame_count * coordinate_width, len(components)))
    for column, component in enumerate(components):
        # Keep a small shared-trajectory component: a locally active source
        # or contact row may require moving a common ancestor outside its peak.
        window = .05 + .95 * activity[:, component] / peaks[component]
        radius = translation_radius if component < 3 else rotation_radius
        basis[np.arange(frame_count) * coordinate_width + component, column] = (
            radius * window)
    return basis


def full_row_window_jacobian(residual, coordinates, basis, *, step=1e-4):
    """Differentiate every nonlinear row, not a passing support surrogate."""
    coordinates = np.asarray(coordinates, dtype=float).reshape(-1)
    base = np.asarray(residual(coordinates), dtype=float).reshape(-1)
    jacobian = np.empty((base.size, basis.shape[1]))
    for column in range(basis.shape[1]):
        jacobian[:, column] = (
            np.asarray(residual(coordinates + step * basis[:, column])) - base
        ) / step
    return jacobian


def solve_active_windows(residual, initial, pattern, *, frame_count,
                         coordinate_width, cyclic=False, max_rounds=2,
                         max_nfev=4, trial_guard=None):
    """Refresh compact windows only after a bounded nonlinear accepted step.

    A caller's guard can reject regressions in actual physical measurements.
    Final production validation remains mandatory even when this returns a
    cost-improving proposal. Rejected proposals are retained in the receipt.
    """
    started = monotonic()
    coordinates = np.asarray(initial, dtype=float).reshape(-1).copy()
    rows = np.asarray(residual(coordinates), dtype=float)
    receipt = {"rounds": [], "acceptedSteps": 0}
    for _ in range(max_rounds):
        basis = active_window_basis(
            pattern, rows, frame_count, coordinate_width, cyclic=cyclic)
        if not basis.shape[1]:
            break
        anchor = coordinates.copy()
        cost = .5 * float(rows @ rows)
        jacobian_seconds = 0.
        jacobian_count = 0

        def fun(z):
            return residual(anchor + basis @ z)

        def jac(z):
            nonlocal jacobian_seconds, jacobian_count
            moment = monotonic()
            result = full_row_window_jacobian(
                residual, anchor + basis @ z, basis)
            jacobian_seconds += monotonic() - moment
            jacobian_count += 1
            return result

        solved = least_squares(
            fun, np.zeros(basis.shape[1]), jac=jac, bounds=(-1., 1.),
            max_nfev=max_nfev, method="trf", tr_solver="lsmr",
            ftol=None, xtol=None, gtol=1e-6)
        trial = anchor + basis @ solved.x
        trial_rows = np.asarray(residual(trial), dtype=float)
        trial_cost = .5 * float(trial_rows @ trial_rows)
        guard = {} if trial_guard is None else trial_guard(anchor, trial)
        accepted = bool(np.isfinite(trial_cost) and trial_cost < cost
                        and guard.get("passed", True))
        receipt["rounds"].append({
            "columns": basis.shape[1], "baselineCost": cost,
            "trialCost": trial_cost, "accepted": accepted, "guard": guard,
            "jacobianSeconds": jacobian_seconds,
            "jacobianCount": jacobian_count, "nfev": solved.nfev,
            "maximumCoordinateStep": float(np.max(np.abs(trial - anchor))),
            "trialCoordinates": trial.tolist(),
        })
        if not accepted:
            break
        coordinates, rows = trial, trial_rows
        receipt["acceptedSteps"] += 1
    receipt["wallSeconds"] = monotonic() - started
    return coordinates, receipt


def solve_active_constraint_step(residual, initial, basis, constraint_values,
                                 limits, *, jacobian=None, step=1e-4,
                                 proximal=1e-6):
    """Box-constrained SQP proposal with exact nonlinear physical acceptance.

    ``constraint_values`` are physical errors (lower is better), not weighted
    objective rows. Limits remain caller-owned. A failed subproblem or failed
    nonlinear replay returns the unchanged anchor and captures the rejection.
    """
    started = monotonic()
    anchor = np.asarray(initial, dtype=float).reshape(-1).copy()
    rows = np.asarray(residual(anchor), dtype=float)
    physical = np.asarray(constraint_values(anchor), dtype=float)
    limits = np.asarray(limits, dtype=float)
    if physical.shape != limits.shape:
        raise ValueError("physical constraints and limits must agree")
    if not np.all(np.isfinite(np.r_[rows, physical, limits])):
        raise ValueError("nonfinite constraint model")
    moment = monotonic()
    if jacobian is None:
        jacobian = full_row_window_jacobian(residual, anchor, basis, step=step)
    physical_jacobian = np.column_stack([
        (np.asarray(constraint_values(anchor + step * basis[:, column]))
         - physical) / step for column in range(basis.shape[1])])
    derivative_seconds = monotonic() - moment
    # Normalize the quadratic globally, never reweight physical/source rows.
    scale = max(1., float(rows @ rows))
    hessian = (jacobian.T @ jacobian) / scale
    gradient = (jacobian.T @ rows) / scale
    # A proximal term makes underdetermined directions well behaved. A near
    # zero value leaves the objective flat (stiff rows dominate ``scale``) and
    # lets the QP wander in the linearization's null space, which the nonlinear
    # replay then rejects. Callers passing a larger proximal get a minimum-norm
    # feasible step whose linearization stays accurate.
    hessian += np.eye(basis.shape[1]) * float(proximal)
    constraint_scale = np.maximum(np.maximum(np.abs(physical), np.abs(limits)), 1e-3)
    a = physical_jacobian / constraint_scale[:, None]
    b = (limits - physical) / constraint_scale
    # SLSQP can spend its entire budget on an impossible local chart. This
    # checks only the bounded linearization; it is not a claim that the
    # nonlinear movement itself is infeasible.
    feasibility = linprog(
        np.zeros(basis.shape[1]), A_ub=a, b_ub=b,
        bounds=[(-1., 1.)] * basis.shape[1], method='highs')
    if feasibility.status == 2:
        return anchor, {
            'accepted': False, 'subproblemSuccess': False,
            'subproblemStep': None, 'subproblemMessage': str(feasibility.message),
            'reason': 'bounded_linearization_infeasible',
            'linearFeasibilityStatus': int(feasibility.status),
            'linearMaximumViolation': float(np.max(-b, initial=0.)),
            'before': physical.tolist(), 'limits': limits.tolist(),
            'baselineCost': .5 * float(rows @ rows), 'trials': [],
            'derivativeSeconds': derivative_seconds,
            'wallSeconds': monotonic() - started,
        }
    def quadratic_step(bound, seed):
        return minimize(
            lambda z: .5 * z @ hessian @ z + gradient @ z,
            seed, jac=lambda z: hessian @ z + gradient,
            bounds=[(-1., 1.)] * basis.shape[1],
            constraints=[{"type": "ineq", "fun": lambda z: bound - a @ z,
                          "jac": lambda z: -a}],
            method="SLSQP", options={"maxiter": 500, "ftol": 1e-9})

    solved = quadratic_step(b, np.zeros(basis.shape[1]))
    receipt = {
        "derivativeSeconds": derivative_seconds,
        "subproblemStep": (np.asarray(solved.x, dtype=float).tolist()
                           if solved.x is not None else None),
        "subproblemSuccess": bool(solved.success),
        "subproblemMessage": str(solved.message),
        "linearMaximumViolation": float(np.max(a @ solved.x - b, initial=0.)),
        "before": physical.tolist(), "limits": limits.tolist(),
        "baselineCost": .5 * float(rows @ rows), "trials": [],
        "accepted": False,
    }
    result = anchor
    if solved.success and receipt["linearMaximumViolation"] <= 1e-7:
        # Reuse this linearization for at most two measured nonlinear-error
        # reserve corrections. Tighten predictions; never relax actual limits.
        reserve = np.zeros_like(b)
        for correction in range(3):
            trial = anchor + basis @ solved.x
            try:
                actual = np.asarray(constraint_values(trial), dtype=float)
            except UnreachableCoupledPose:
                receipt['trials'].append({
                    'correction': correction, 'accepted': False,
                    'reason': 'unreachable_contact_pose',
                    'coordinates': trial.tolist(),
                })
                break
            trial_rows = np.asarray(residual(trial), dtype=float)
            cost = .5 * float(trial_rows @ trial_rows)
            accepted = bool(np.all(np.isfinite(actual)) and np.isfinite(cost)
                            and np.all(actual <= limits + 1e-8)
                            and cost < receipt["baselineCost"])
            receipt["trials"].append({
                "correction": correction, "physical": actual.tolist(),
                "cost": cost, "accepted": accepted,
                "coordinates": trial.tolist(),
            })
            if accepted:
                result = trial
                receipt["accepted"] = True
                break
            if not np.all(np.isfinite(actual)):
                break
            if correction == 2:
                break
            prediction = physical + physical_jacobian @ solved.x
            reserve = np.maximum(
                reserve, 1.1 * np.maximum(actual - prediction, 0.) / constraint_scale)
            solved = quadratic_step(b - reserve, solved.x)
            if not solved.success or np.max(
                    a @ solved.x - (b - reserve), initial=0.) > 1e-7:
                receipt["correctionFailure"] = str(solved.message)
                break
    receipt["wallSeconds"] = monotonic() - started
    return result, receipt


# ---------------------------------------------------------------------------
# Temporally coupled phase-transition solver
# ---------------------------------------------------------------------------
#
# A genuine foot-support repair is not a per-frame nudge: moving a single
# keyframe from a legitimate source heel-up pivot to a forced-flat sole leaves
# the production sampler (Hermite/SLERP between adjacent keyframes) dipping the
# rendered shoe through the floor between the two frames, and the independent
# keyframe correction leaves a large knee discontinuity across the boundary.
#
# The primitives below distribute a correction smoothly *across* a phase
# transition instead of snapping one keyframe:
#
#   * ``temporal_bump_basis`` builds several overlapping smooth temporal knots
#     per active coordinate component (a Gaussian partition of a frame window)
#     so the solver can shape the ramp, not just translate a single frame.
#   * ``temporal_second_difference`` measures the correction curvature used as a
#     hard smoothness limit, so an accepted step cannot introduce the large
#     per-frame knee step that a per-frame IK produces.
#   * ``solve_temporally_coupled`` hard-constrains the caller's physical
#     measurements (sole floor registration at keys/subframes/seam), any caller
#     preservation rows (e.g. source pivot anchors), and the correction
#     smoothness, then accepts only a nonlinear-replayed feasible step.
#
# These are general: there are no exercise-name branches, no per-pose hardcoded
# windows, and no change to the production acceptance gate. The final all-check
# validation remains mandatory even when a step is accepted here.


def temporal_bump_basis(activity, frame_count, coordinate_width, *,
                        frames=None, components=None, sigma=1.5, knot_step=1,
                        cyclic=False, translation_radius=.02,
                        rotation_radius=.12, taper=None, min_activity=1e-9):
    """Overlapping smooth temporal knots over a phase-transition window.

    ``activity`` is a (frame_count x coordinate_width) non-negative map (for
    example ``pattern.T @ |residual|``). One Gaussian bump column is emitted per
    requested component per knot center inside ``frames``; the bumps overlap so
    the solver can distribute a correction across the whole transition while
    each individual knot stays smooth.

    ``taper`` optionally maps a frame index to an amplitude in [0, 1]; it is the
    mechanism that *preserves* a source-owned anchor phase (e.g. a heel-up
    pivot) by damping the basis on those frames without removing the ability to
    ramp on the adjacent flat-onset frames.
    """
    activity = np.asarray(activity, dtype=float)
    if activity.shape != (frame_count, coordinate_width):
        raise ValueError("activity dimensions do not match trajectory")
    if not np.all(np.isfinite(activity)):
        raise ValueError("nonfinite activity")
    if sigma <= 0. or min(translation_radius, rotation_radius) <= 0.:
        raise ValueError("basis width and radii must be positive")
    if knot_step < 1:
        raise ValueError("knot_step must be a positive integer")
    if components is None:
        components = np.flatnonzero(activity.max(axis=0) > min_activity)
    else:
        components = np.asarray(components, dtype=int)
        if np.any((components < 0) | (components >= coordinate_width)):
            raise ValueError("component index out of range")
    if frames is None:
        frames = np.flatnonzero(activity.max(axis=1) > min_activity)
    frames = np.asarray(sorted(set(int(frame) for frame in frames)), dtype=int)
    if frames.size == 0:
        return np.zeros((frame_count * coordinate_width, 0))
    # Place knot centers on the actual active frames (so disjoint failing
    # windows, e.g. a start window and a seam window, each get their own knots
    # rather than spreading across a quiet pivot between them).
    centers = frames[::max(1, int(knot_step))]
    if centers.size == 0:
        centers = np.array([int(frames[0])], dtype=int)
    elif centers[-1] != frames[-1]:
        centers = np.r_[centers, frames[-1]]
    if taper is None:
        amplitude = np.ones(frame_count)
    else:
        amplitude = np.asarray([float(taper(frame)) for frame in range(frame_count)],
                               dtype=float)
        amplitude = np.clip(amplitude, 0., 1.)
    coordinates = np.arange(frame_count)
    columns = []
    meta = []
    for component in components:
        radius = translation_radius if component < 3 else rotation_radius
        for center in centers:
            distance = np.abs(coordinates - center)
            if cyclic:
                distance = np.minimum(distance, frame_count - distance)
            bump = np.exp(-0.5 * (distance / sigma) ** 2)
            bump *= amplitude
            column = np.zeros((frame_count, coordinate_width))
            column[:, component] = radius * bump
            columns.append(column.reshape(-1))
            meta.append({"component": int(component), "center": int(center)})
    if not columns:
        return np.zeros((frame_count * coordinate_width, 0))
    return np.column_stack(columns)


def temporal_second_difference(change, *, cyclic=False):
    """Second difference of a (frames x width) per-frame correction."""
    change = np.asarray(change, dtype=float)
    if change.shape[0] < 3:
        return np.zeros((0, change.shape[1]))
    if cyclic:
        triples = np.roll(change, 1, axis=0) - 2. * change + np.roll(change, -1, axis=0)
        return triples
    return change[2:] - 2. * change[1:-1] + change[:-2]


def _component_limits(coordinate_width, translation_limit, rotation_limit):
    limits = np.empty(coordinate_width, dtype=float)
    limits[:3] = translation_limit
    limits[3:] = rotation_limit
    return limits


def directional_derivative_check(residual, coordinates, basis, *, step=1e-4,
                                 relative_tolerance=0.05):
    """Compare forward and central finite differences on every basis column.

    The compact Jacobian is only useful if it is a real derivative of every
    nonlinear row, not of a passing surrogate. This returns per-column relative
    disagreement so a caller can prove the localized basis has nonzero
    derivatives on the actual failing rows before trusting a proposal.
    """
    coordinates = np.asarray(coordinates, dtype=float).reshape(-1)
    base = np.asarray(residual(coordinates), dtype=float).reshape(-1)
    report = {
        "columns": int(basis.shape[1]),
        "nonzeroColumns": 0,
        "maximumRelativeRowError": 0.,
        "p99RelativeRowError": 0.,
        "relativeNormError": 0.,
        "withinTolerance": False,
    }
    if not basis.shape[1]:
        return report
    forward = np.empty((base.size, basis.shape[1]))
    central = np.empty((base.size, basis.shape[1]))
    for column in range(basis.shape[1]):
        direction = basis[:, column]
        forward[:, column] = (
            np.asarray(residual(coordinates + step * direction)) - base) / step
        high = (np.asarray(residual(coordinates + step * direction)) - base) / step
        low = (base - np.asarray(residual(coordinates - step * direction))) / step
        central[:, column] = .5 * (high + low)
    norms = np.linalg.norm(central, axis=0)
    report["nonzeroColumns"] = int(np.count_nonzero(norms > 0.))
    scale = np.maximum(np.linalg.norm(central, axis=1, keepdims=True), 1e-12)
    relative = np.abs(forward - central) / scale
    report["maximumRelativeRowError"] = float(np.max(relative, initial=0.))
    report["p99RelativeRowError"] = (float(np.percentile(relative, 99))
                                     if relative.size else 0.)
    denominator = max(float(np.linalg.norm(central)), 1e-12)
    report["relativeNormError"] = float(np.linalg.norm(forward - central) / denominator)
    report["withinTolerance"] = bool(
        report["nonzeroColumns"] == basis.shape[1]
        and report["p99RelativeRowError"] <= relative_tolerance)
    return report


def solve_temporally_coupled(residual, initial, pattern, *, frame_count,
                             coordinate_width, physical, limits,
                             preserve=None, preserve_limits=None,
                             frames=None, components=None, sigma=1.5,
                             knot_step=1, cyclic=False,
                             translation_radius=.02, rotation_radius=.12,
                             smoothness_limit_translation=.004,
                             smoothness_limit_rotation=.02, taper=None,
                             max_rounds=2, step=1e-4, proximal=1e-3):
    """Bounded temporally coupled constrained step over a phase transition.

    Hard constraints (all nonlinear-replayed before acceptance):
      * ``physical(values)``      -> sole floor registration errors (caller).
      * ``preserve(values)``      -> source pivot/phase preservation (caller).
      * correction second-difference -> temporal smoothness of the *change*.

    The smoothness bound is what distinguishes a genuine temporal coupling from
    independent per-frame keyframe edits: it forbids the large single-interval
    knee step that a per-frame IK leaves at a pivot->flat boundary. Nothing here
    relaxes ``physical``/``preserve`` limits; a step is accepted only when the
    real nonlinear replay satisfies every limit and the full objective cost
    strictly decreases.
    """
    started = monotonic()
    anchor = np.asarray(initial, dtype=float).reshape(-1).copy()
    # Smoothness bounds the *total* correction from the original anchor, so a
    # multi-round solve cannot accumulate a sharp step even when each round
    # individually respects the curvature limit.
    flat_original = anchor.reshape(frame_count, coordinate_width)
    receipt = {"rounds": [], "acceptedSteps": 0, "wallSeconds": 0.}
    current = anchor
    for _ in range(max_rounds):
        rows = np.asarray(residual(current), dtype=float)
        activity = np.asarray(
            csr_matrix(pattern, dtype=bool).T @ np.minimum(np.abs(rows), 1.)
        ).reshape(frame_count, coordinate_width)
        basis = temporal_bump_basis(
            activity, frame_count, coordinate_width, frames=frames,
            components=components, sigma=sigma, knot_step=knot_step,
            cyclic=cyclic, translation_radius=translation_radius,
            rotation_radius=rotation_radius, taper=taper)
        receipt["basisColumns"] = int(basis.shape[1])
        if not basis.shape[1]:
            break
        round_anchor = current.copy()
        component_limit = _component_limits(
            coordinate_width, smoothness_limit_translation,
            smoothness_limit_rotation)

        def combined(values):
            reshaped = np.asarray(values, dtype=float).reshape(
                frame_count, coordinate_width)
            parts = [np.asarray(physical(reshaped.reshape(-1)), dtype=float)]
            if preserve is not None:
                parts.append(np.asarray(preserve(reshaped.reshape(-1)), dtype=float))
            change = reshaped - flat_original
            curvature = temporal_second_difference(change, cyclic=cyclic)
            if curvature.size:
                parts.append(curvature.reshape(-1))
            return np.concatenate(parts) if len(parts) > 1 else parts[0]

        # Assemble the matching limit vector from the known part sizes.
        base_physical = np.asarray(physical(current), dtype=float)
        limit_parts = [np.asarray(limits, dtype=float)]
        if base_physical.size != limit_parts[0].size:
            raise ValueError("physical constraints and limits must agree")
        if preserve is not None:
            base_preserve = np.asarray(preserve(current), dtype=float)
            if preserve_limits is None:
                raise ValueError("preserve rows require preserve_limits")
            base_preserve_limit = np.asarray(preserve_limits, dtype=float)
            if base_preserve.size != base_preserve_limit.size:
                raise ValueError("preserve rows and limits must agree")
            limit_parts.append(base_preserve_limit)
        curvature_rows = max(frame_count - 2, 0) if not cyclic else frame_count
        if curvature_rows > 0 and frame_count >= 3:
            limit_parts.append(np.tile(component_limit, (curvature_rows,)))
        combined_limits = np.concatenate(limit_parts)

        try:
            proposal, sub = solve_active_constraint_step(
                residual, round_anchor, basis, combined, combined_limits,
                step=step, proximal=proximal)
        except UnreachableCoupledPose:
            receipt['rounds'].append({
                'accepted': False, 'reason': 'unreachable_baseline_or_derivative_probe',
                'basisColumns': int(basis.shape[1]),
            })
            break
        sub["basisColumns"] = int(basis.shape[1])
        # A first-order QP step can be wildly nonlinear (e.g. a foot floating
        # above the floor has a zero-gradient penetration row, so the QP lowers
        # it straight through the floor). If the full step is rejected, backtrack
        # its magnitude until the *actual* nonlinear replay satisfies every hard
        # limit and still lowers the objective. This is a trust-region safeguard,
        # not a relaxation: the same limits are re-measured at each trial.
        if (not sub.get("accepted") and sub.get("subproblemStep") is not None
                and sub.get("subproblemSuccess")):
            step_vector = np.asarray(sub["subproblemStep"], dtype=float)
            baseline_cost = .5 * float(rows @ rows)
            sub["backtracking"] = []
            for alpha in (.5, .25, .125, .0625, .03125, .015625):
                trial = round_anchor + basis @ (alpha * step_vector)
                try:
                    actual = np.asarray(combined(trial), dtype=float)
                except UnreachableCoupledPose:
                    sub['backtracking'].append({
                        'alpha': alpha, 'feasible': False,
                        'reason': 'unreachable_contact_pose',
                    })
                    continue
                trial_cost = .5 * float(
                    np.asarray(residual(trial), dtype=float) @
                    np.asarray(residual(trial), dtype=float))
                feasible = bool(np.all(np.isfinite(actual))
                                and np.all(actual <= combined_limits + 1e-8)
                                and trial_cost < baseline_cost)
                sub["backtracking"].append({
                    "alpha": alpha, "feasible": feasible,
                    "maximumViolation": float(np.max(
                        actual - combined_limits, initial=0.)),
                    "cost": trial_cost})
                if feasible:
                    sub["accepted"] = True
                    sub["acceptedAlpha"] = alpha
                    proposal = trial
                    break
        receipt["rounds"].append(sub)
        if not sub.get("accepted"):
            break
        current = proposal
        receipt["acceptedSteps"] += 1
    receipt["wallSeconds"] = monotonic() - started
    return current, receipt
