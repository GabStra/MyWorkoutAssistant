"""Bounded local restoration on the serialized, projected material trajectory."""

import json
from time import perf_counter

import numpy as np
from scipy.optimize import linprog
from scipy.sparse import csc_matrix, csr_matrix, hstack
from scipy.spatial.transform import Rotation


def operand_restoration_prediction(delta, margins, jacobian, *, norm_constraints,
                                   rms_constraints, temporal_constraints):
    """Evaluate vector/branch models without linearizing selected margins.

    All arguments use the complete production row ordering. The caller owns
    the chart derivative; the detector owns temporal branch selection. This
    is a local model, never a substitute for serialized nonlinear acceptance.
    """
    predicted = np.asarray(margins + jacobian @ delta, dtype=float).copy()
    ids, vectors, derivative = norm_constraints
    affine = vectors + np.asarray(derivative @ delta).reshape(vectors.shape)
    lengths = np.linalg.norm(affine[:, :3], axis=1)
    predicted[ids] = np.minimum(affine[:, 4] - lengths, lengths - affine[:, 3])
    for residual, derivative, limit, row in rms_constraints:
        predicted[row] = limit - np.linalg.norm(residual + derivative @ delta)
    for ids, operands, derivative, scales in temporal_constraints:
        rows, _ = operands.evaluate(operands.vector() + derivative @ delta)
        # Production stores one full time column per joint, not time-major.
        predicted[ids] = rows.T.ravel() / scales
    if not np.isfinite(predicted).all():
        raise ValueError("nonfinite operand restoration prediction")
    return predicted


def branch_aware_restoration_direction(predict, groups, lower, upper, *,
                                      deadline, max_iterations=80):
    """Bounded nonlinear family contraction on an operand-preserving model.

    Unlike a scalar-margin SOCP, this recomputes norms and OR branches inside
    each optimizer evaluation. A reduced basis is allowed but must be
    explicitly reported by its caller; failure is not global infeasibility.
    """
    from scipy.optimize import minimize
    from time import monotonic

    lower, upper = np.asarray(lower), np.asarray(upper)
    if (lower.ndim != 1 or lower.shape != upper.shape
            or not np.isfinite(lower).all() or not np.isfinite(upper).all()
            or np.any(lower > 0) or np.any(upper < 0)):
        raise ValueError("restoration bounds must contain the origin")
    baseline = np.asarray(predict(np.zeros(len(lower))))
    if not np.array_equal(np.sort(np.concatenate(groups)), np.arange(len(baseline))):
        raise ValueError("restoration families must partition the complete oracle")
    deficits = np.maximum(-baseline, 0)
    bounds = np.array([(deficits[g].sum(), deficits[g].max()) for g in groups])
    calls = 0

    class Deadline(Exception):
        pass

    def constraints(value):
        nonlocal calls
        if monotonic() >= deadline:
            raise Deadline
        calls += 1
        negative = np.maximum(-predict(value[:-1]), 0)
        actual = np.array([(negative[g].sum(), negative[g].max()) for g in groups])
        # Scaling affects conditioning only. Zero-baseline families retain
        # their exact zero allowance and cannot trade against failing ones.
        return ((value[-1] * bounds - actual) / np.maximum(bounds, 1.)).ravel()

    try:
        result = minimize(
            lambda value: value[-1], np.r_[np.zeros(len(lower)), 1.],
            method="SLSQP", bounds=list(zip(np.r_[lower, 0.], np.r_[upper, 1.])),
            constraints={"type": "ineq", "fun": constraints},
            options={"maxiter": max_iterations, "ftol": 1e-8})
        violation = float(np.maximum(-constraints(result.x), 0).max())
        return dict(step=result.x[:-1], contraction=float(result.x[-1]),
                    success=bool(result.success), message=str(result.message),
                    modelConstraintViolation=violation, evaluations=calls,
                    admitted=False)
    except Deadline:
        return dict(step=None, success=False, message="deadline",
                    evaluations=calls, admitted=False)


def branch_aware_native_restoration(chart, oracle, state, directions, groups, *,
                                    temporal_operands, deadline, max_iterations=2):
    """Source-oracle joint solve with fresh directional vector derivatives.

    Only the declared subspace is probed, in both directions. Each retained
    step is serialized and preserves every family's sum and maximum deficit.
    No internal success bypasses coarse, independent dense or visual admission.
    """
    from time import monotonic

    state = np.array(state, dtype=float, copy=True)
    directions = np.asarray(directions, dtype=float)
    if (directions.ndim != 2 or directions.shape[0] != state.size
            or not directions.shape[1] or not np.isfinite(directions).all()):
        raise ValueError("invalid native operand direction basis")
    report = dict(admitted=False, basisDimension=directions.shape[1],
                  variables=state.size, iterations=[])

    def evaluate(value):
        payload = json.loads(json.dumps(chart.materialize(value*chart.limits),
                                        sort_keys=True, allow_nan=False))
        margins, (ids, vectors), rms = oracle(payload)
        return payload, margins, ids, vectors, rms, list(temporal_operands())

    payload, margins, ids, vectors, rms, temporal = evaluate(state)
    for iteration in range(max_iterations):
        if monotonic() >= deadline or np.all(margins >= 0):
            break
        columns, norm_columns = [], []
        rms_columns = [[] for _ in rms]
        temporal_columns = [[] for _ in temporal]
        for column in directions.T:
            if monotonic() >= deadline:
                report["reason"] = "incomplete_directional_model"
                break
            epsilon = 1e-4
            positive = state + epsilon*column.reshape(state.shape)
            negative = state - epsilon*column.reshape(state.shape)
            if np.any(abs(positive) > 1.) or np.any(abs(negative) > 1.):
                raise ValueError("central operand probes cross chart bounds")
            plus, minus = evaluate(positive), evaluate(negative)
            if (not np.array_equal(plus[2], ids) or not np.array_equal(minus[2], ids)
                    or len(plus[4]) != len(rms) or len(minus[4]) != len(rms)
                    or len(plus[5]) != len(temporal) or len(minus[5]) != len(temporal)):
                raise ValueError("native operand row identity changed")
            columns.append((plus[1]-minus[1])/(2*epsilon))
            norm_columns.append(((plus[3]-minus[3])/(2*epsilon)).ravel())
            for block, (_, limit, row) in enumerate(rms):
                if plus[4][block][1:] != (limit, row) or minus[4][block][1:] != (limit, row):
                    raise ValueError("source RMS authority changed")
                rms_columns[block].append((plus[4][block][0]-minus[4][block][0])/(2*epsilon))
            for block, (row_ids, operand, scales) in enumerate(temporal):
                positive_rows, positive_operand, positive_scales = plus[5][block]
                negative_rows, negative_operand, negative_scales = minus[5][block]
                if (not np.array_equal(positive_rows, row_ids)
                        or not np.array_equal(negative_rows, row_ids)
                        or not np.array_equal(positive_scales, scales)
                        or not np.array_equal(negative_scales, scales)
                        or positive_operand.names != operand.names
                        or negative_operand.names != operand.names
                        or positive_operand.fps != operand.fps
                        or negative_operand.fps != operand.fps
                        or not np.array_equal(positive_operand.reference, operand.reference)
                        or not np.array_equal(negative_operand.reference, operand.reference)):
                    raise ValueError("temporal operand authority changed")
                temporal_columns[block].append(
                    (positive_operand.vector()-negative_operand.vector())/(2*epsilon))
        if len(columns) != directions.shape[1]:
            break
        jacobian = np.column_stack(columns)
        norm_jacobian = np.column_stack(norm_columns)
        rms_model = [(r, np.column_stack(j), limit, row)
                     for (r, limit, row), j in zip(rms, rms_columns)]
        temporal_model = [(row_ids, operand, np.column_stack(j), scales)
                          for (row_ids, operand, scales), j in zip(temporal, temporal_columns)]

        def predict(delta):
            return operand_restoration_prediction(
                delta, margins, jacobian, norm_constraints=(ids, vectors, norm_jacobian),
                rms_constraints=rms_model, temporal_constraints=temporal_model)

        np.testing.assert_allclose(predict(np.zeros(directions.shape[1])), margins,
                                   rtol=0., atol=1e-10)
        # An inscribed coefficient box guarantees every model trial remains
        # inside the native chart, even when directions are not orthogonal.
        activity = np.abs(directions).sum(axis=1)
        active = activity > 0
        radius = min(1., float(np.min(
            (1.-abs(state.ravel()[active]))/activity[active]))) if active.any() else 0.
        solved = branch_aware_restoration_direction(
            predict, groups, np.full(directions.shape[1], -radius),
            np.full(directions.shape[1], radius), deadline=deadline)
        step = solved.pop("step")
        record = dict(model=solved, trials=[])
        report["iterations"].append(record)
        if step is None:
            break
        best = None
        old_deficit = np.maximum(-margins, 0)
        for gain in (1., .5, .25, .125):
            if monotonic() >= deadline:
                break
            trial_state = state + (directions @ (gain*step)).reshape(state.shape)
            trial = evaluate(trial_state)
            deficit = np.maximum(-trial[1], 0)
            regressed = [index for index, group in enumerate(groups)
                         if deficit[group].sum() > old_deficit[group].sum()+1e-8
                         or deficit[group].max() > old_deficit[group].max()+1e-8]
            eligible = bool(not regressed and deficit.sum() < old_deficit.sum()-1e-10)
            record["trials"].append(dict(
                gain=gain, regressedFamilyIndices=regressed,
                failed=int((trial[1] < 0).sum()), sum=float(deficit.sum()),
                worst=float(deficit.max()), eligible=eligible))
            if eligible and (best is None or deficit.sum() < best[0]):
                best = (deficit.sum(), trial_state, trial)
        if best is None:
            report["reason"] = "no_family_safe_step"
            break
        _, state, (payload, margins, ids, vectors, rms, temporal) = best
    report["sampledFeasible"] = bool(np.all(margins >= 0))
    return payload, report


def recompile_material_phase_keys(owner, previous, current, *, body):
    """Keep the authoritative wire curve synchronized with changed pose keys.

    Preserve the existing rate *offsets*, not stale polynomial coefficients.
    Unsupported curve representations fail closed instead of silently ignoring
    the requested key edit. An unchanged key set retains the exact track.
    """
    from .material_phase_playback import (
        compile_periodic_body_phase, compile_periodic_object_phase,
        periodic_body_phase_rate_offsets, sample_phase_track,
    )

    track = owner.get("materialPhaseTrack")
    unchanged = np.array_equal(previous, current) if body else previous == current
    if track is None or unchanged:
        return
    if track.get("version") != 1 or track.get("cyclic") is not True:
        raise ValueError("key mutation requires a cyclic v1 material phase")
    if body:
        rates = periodic_body_phase_rate_offsets(track, previous)
        owner["materialPhaseTrack"] = compile_periodic_body_phase(
            current, rates, track["sourceBinding"])
    else:
        count = len(previous)
        nominal = compile_periodic_object_phase(
            previous, np.zeros((count, 6)), track["sourceBinding"])
        actual_keys, velocity = sample_phase_track(
            track, np.arange(count), wrap=True, count=count, width=7, with_velocity=True)
        expected_keys, nominal_velocity = sample_phase_track(
            nominal, np.arange(count), wrap=True, count=count, width=7, with_velocity=True)
        if (not np.allclose(actual_keys[:, :3], expected_keys[:, :3], atol=1e-10, rtol=0.)
                or not np.allclose(Rotation.from_quat(actual_keys[:, 3:]).as_matrix(),
                                   Rotation.from_quat(expected_keys[:, 3:]).as_matrix(),
                                   atol=1e-10, rtol=0.)):
            raise ValueError("object phase does not represent its retained pose keys")
        owner["materialPhaseTrack"] = compile_periodic_object_phase(
            current, velocity - nominal_velocity, track["sourceBinding"])


def construct_named_two_grip_keys(payload, rig, supporting_coordinates, pose_prior, *,
                                  arm_depth_shift=None, fixed_object_poses=False,
                                  object_depth_axis=None, object_depth_limit=0.,
                                  release_shoulders=False, iterations=14):
    """Construct two-grip keys on a retained support trajectory.

    Arm segment directions come from the supplied prior, not the old arm
    trajectory. Close the signed material chord using fixed-length arm FK;
    recover each rigid pose from that chord with the reference roll gauge.
    This constructs motion keys, not observations or fractional constraints.
    """
    from .equipment_constraints import equipment_attachment_points, sample_shared_object_contacts
    from .supported_contact_rig import _shortest_rotations

    coordinates = np.array(supporting_coordinates, dtype=float, copy=True)
    pose_prior = np.array(pose_prior, dtype=float, copy=True)
    shared = payload["equipmentConstraints"]["sharedObject"]
    named = shared["inferredGrasp"]["contacts"]
    endpoints = tuple(named)
    if len(endpoints) != 2:
        raise ValueError("two named material grips are required")
    local = np.asarray([shared["localContacts"][name] for name in endpoints], dtype=float)
    chord = local[1] - local[0]
    distance = np.linalg.norm(chord)
    if not distance > 1e-9:
        raise ValueError("degenerate rigid grip chord")
    cols = []
    shoulder_cols = set()
    for endpoint in endpoints:
        side = named[endpoint]["side"]
        shoulder, elbow, wrist, hand = [rig.names.index(f"{side}_{part}")
                                       for part in ("shoulder", "elbow", "wrist", "hand")]
        if release_shoulders:
            slot = rig.slots[shoulder]
            shoulder_cols.update(range(slot, slot+3))
        if arm_depth_shift is not None:
            pose_prior[:, elbow] += arm_depth_shift
        # Fit fixed-length segment directions from proximal to distal. The
        # retained first pose sets the otherwise underdetermined axial gauge.
        for parent, joint in ((shoulder, elbow), (elbow, wrist), (wrist, hand)):
            if rig.parents[joint] != parent or joint not in rig.slots:
                raise ValueError("unsupported named material grip chain")
            slot = rig.slots[joint]
            coords = slice(slot, slot+3)
            coordinates[:, coords] = supporting_coordinates[0, coords]
            rotations = rig.global_rotations(coordinates)
            desired = pose_prior[:, joint] - pose_prior[:, parent]
            actual = rotations[joint] @ rig.offsets[joint]
            world = _shortest_rotations(desired, actual) @ rotations[joint]
            local_frame = np.swapaxes(rotations[parent], 1, 2) @ world
            coordinates[:, coords] = Rotation.from_matrix(local_frame).as_rotvec()
            cols.extend(range(slot, slot+3))

    cols.extend(sorted(shoulder_cols))
    # Lock shoulder controls at key zero: production uses its shoulder width
    # to scale all palm cages, which otherwise couples every key here.
    ranks = None
    def palms_at(values, *, reject_invalid=False):
        points = rig.decode(values)

        def exact(positions):
            palms = equipment_attachment_points(payload, positions, rig.names)
            return np.stack([palms[name] for name in endpoints], axis=1)

        def singular(error):
            return str(error) in {"degenerate inferred hand direction", "unresolved inferred hand bend plane"}

        try:
            return exact(points)
        except ValueError as exc:
            if not reject_invalid or not singular(exc):
                raise
        # A singular trial must not erase the valid proposals at other keys.
        result = np.full((len(points), 2, 3), np.nan)
        for i in range(len(points)):
            try:
                result[i:i+1] = exact(points[i:i+1])
            except ValueError as exc:
                if not singular(exc):
                    raise
        return result

    targets = None
    if fixed_object_poses:
        contacts = sample_shared_object_contacts(shared, np.arange(len(coordinates)), wrap=True)
        targets = np.stack([contacts[name] for name in endpoints], axis=1)
    if object_depth_axis is not None:
        object_depth_axis = np.asarray(object_depth_axis, dtype=float)
        if (targets is None or object_depth_axis.shape != (len(coordinates), 3)
                or not np.allclose(np.linalg.norm(object_depth_axis, axis=1), 1.)
                or not np.isfinite(object_depth_limit) or object_depth_limit <= 0):
            raise ValueError("invalid contact construction object depth authority")
    depth = np.zeros(len(coordinates))

    def residual(palms, displacement):
        if targets is not None:
            error = palms - targets
            if object_depth_axis is not None:
                error -= (displacement[:, None] * object_depth_axis)[:, None, :]
            return error.reshape(len(palms), 6)
        return (np.linalg.norm(palms[:, 1] - palms[:, 0], axis=1) - distance)[:, None]

    history = []
    for _ in range(iterations):
        error = residual(palms_at(coordinates), depth)
        norm = np.linalg.norm(error, axis=1)
        history.append(float(norm.max()))
        if norm.max() < 1e-8:
            break
        jacobian = np.empty((*error.shape, len(cols)))
        probe = 1e-5
        for index, col in enumerate(cols):
            trial = coordinates.copy()
            start = int(col in shoulder_cols)
            trial[start:, col] += probe
            difference = residual(palms_at(trial, reject_invalid=True), depth) - error
            invalid = ~np.isfinite(difference).all(axis=1)
            if invalid.any():
                trial[invalid, col] -= 2 * probe
                backward = error - residual(palms_at(trial, reject_invalid=True), depth)
                difference[invalid] = backward[invalid]
            if start:
                difference[0] = 0.
            jacobian[:, :, index] = np.where(np.isfinite(difference), difference, 0.) / probe
        if object_depth_axis is not None:
            depth_column = -np.tile(object_depth_axis, (1, 2)) * distance
            jacobian = np.concatenate((jacobian, depth_column[:, :, None]), axis=2)
        singular = np.linalg.svd(jacobian, compute_uv=False)
        ranks = np.sum(singular > 1e-5 * singular[:, :1], axis=1)
        delta = (-np.linalg.pinv(jacobian, rcond=1e-5) @ error[:, :, None]).squeeze(2)
        delta *= np.minimum(1., .15 / np.maximum(np.linalg.norm(delta, axis=1, keepdims=True), 1e-12))
        updated = np.zeros(len(coordinates), dtype=bool)
        for gain in (1., .5, .25, .125):
            trial = coordinates.copy()
            trial[:, cols] += gain*delta[:, :len(cols)]
            trial_depth = depth if object_depth_axis is None else np.clip(
                depth + gain * distance * delta[:, -1], -object_depth_limit, object_depth_limit)
            trial_error = residual(palms_at(trial, reject_invalid=True), trial_depth)
            take = ~updated & (np.linalg.norm(trial_error, axis=1) < norm)
            coordinates[take] = trial[take]
            depth[take] = trial_depth[take]
            updated |= take
        if not updated.any():
            break
    palms = palms_at(coordinates)
    error = residual(palms, depth)
    proof = dict(contactResidualHistory=history,
                 maximumContactResidualMeters=float(np.linalg.norm(error, axis=1).max()),
                 maximumObjectDepthChangeMeters=float(abs(depth).max()),
                 worstContactKey=int(np.argmax(np.linalg.norm(error, axis=1))),
                 lastLinearizedContactRanks=None if ranks is None else ranks.tolist())
    if proof["maximumContactResidualMeters"] >= 1e-8:
        return coordinates, None, proof
    if fixed_object_poses:
        if object_depth_axis is not None:
            return coordinates, [
                {**pose, "translation": (np.asarray(pose["translation"]) + d * axis).tolist()}
                for pose, d, axis in zip(shared["poses"], depth, object_depth_axis, strict=True)
            ], proof
        return coordinates, shared["poses"], proof
    reference = Rotation.from_quat([pose["quaternionXYZW"] for pose in shared["poses"]])
    palm_chord = palms[:, 1] - palms[:, 0]
    rotation = Rotation.from_matrix(_shortest_rotations(palm_chord, reference.apply(chord))) * reference
    translation = palms.mean(axis=1) - rotation.apply(local.mean(axis=0))
    poses = [{"translation": t.tolist(), "quaternionXYZW": r.tolist()}
             for t, r in zip(translation, rotation.as_quat(), strict=True)]
    return coordinates, poses, proof


def close_material_arm_samples(payload, rig, coordinates, targets, swivel, *,
                               alternate_flex=False):
    """Analytic palm closure on decoded samples, not on serialized cubics.

    Flex the distal assembly about its bend normal, then align the resulting
    shoulder-to-palm vector with the target and swivel about that vector.
    The distal rotation carries the hand cage exactly until the bend plane
    degenerates or reverses. Reject such branches by replaying the consumer.
    The caller owns source/pose bounds and must validate the compiled curve.
    """
    from .equipment_constraints import displayed_equipment_joints, equipment_attachment_points
    from .supported_contact_rig import _shortest_rotations

    coordinates = np.asarray(coordinates, dtype=float)
    points = rig.decode(coordinates)
    frames = rig.global_rotations(coordinates)
    palms = equipment_attachment_points(payload, points, rig.names)
    first = payload["frames"][0]["joints"]
    width = np.linalg.norm(np.asarray(first["left_shoulder"]) - first["right_shoulder"])
    displayed = displayed_equipment_joints(points, rig.names, width)
    proposals = coordinates.copy()
    contacts = payload["equipmentConstraints"]["sharedObject"]["inferredGrasp"]["contacts"]
    for name, binding in contacts.items():
        s, e, w = [rig.names.index(f"{binding['side']}_{part}")
                   for part in ("shoulder", "elbow", "wrist")]
        if rig.parents[e] != s or rig.parents[w] != e:
            raise ValueError("material closure requires a directly connected arm")
        start, bend, wrist = displayed[:, [s, e, w]].transpose(1, 0, 2)
        upper = bend - start
        axis = np.cross(upper, wrist - bend)
        size = np.linalg.norm(axis, axis=1)
        if np.any(size <= 1e-4):
            raise ValueError("degenerate material arm axis")
        axis /= size[:, None]
        distal = palms[name] - bend
        wanted = np.asarray(targets[name], dtype=float) - start
        distance = np.linalg.norm(wanted, axis=1)
        twist = np.broadcast_to(np.asarray(swivel[name], float), distance.shape)
        a = np.sum(upper * distal, axis=1)
        b = np.sum(upper * np.cross(axis, distal), axis=1)
        radius = np.hypot(a, b)
        rhs = (distance**2 - np.sum(upper**2 + distal**2, axis=1)) / 2
        if (not np.isfinite(wanted).all() or not np.isfinite(twist).all()
                or np.any(distance <= 1e-10) or np.any(radius <= 1e-12)
                or np.any(np.abs(rhs) > radius + 1e-12)):
            raise ValueError("material palm target outside flex reach")
        center = np.arctan2(b, a)
        half = np.arccos(np.clip(rhs / radius, -1, 1))
        angles = (np.stack((center + half, center - half), axis=1) + np.pi) % (2*np.pi) - np.pi
        order = np.argsort(np.abs(angles), axis=1)
        branch = alternate_flex[name] if isinstance(alternate_flex, dict) else alternate_flex
        if type(branch) is not bool:
            raise ValueError("material flex branch must be explicit")
        angle = np.take_along_axis(angles, order[:, int(branch), None], axis=1)
        flex = Rotation.from_rotvec(axis * angle)
        moved = upper + flex.apply(distal)
        align = _shortest_rotations(wanted, moved)
        spin = Rotation.from_rotvec(wanted * (twist / distance)[:, None]).as_matrix()
        proximal = spin @ align @ frames[e]
        distal_frame = spin @ align @ flex.as_matrix() @ frames[w]
        for joint, parent_frame, frame in ((e, frames[s], proximal), (w, proximal, distal_frame)):
            slot = rig.slots[joint]
            proposals[:, slot:slot+3] = Rotation.from_matrix(
                np.swapaxes(parent_frame, -1, -2) @ frame).as_rotvec()
    closed = equipment_attachment_points(payload, rig.decode(proposals), rig.names)
    if any(not np.allclose(closed[name], targets[name], atol=1e-8, rtol=0) for name in contacts):
        raise ValueError("material arm branch changes the inferred palm frame")
    return proposals


def compile_closed_material_arm_phase(payload, rig, swivel, *, match_tangents=True,
                                      close_support=False, alternate_flex=False):
    """Retract both material grips at native keys, optionally matching their tangents.

    This constructs one periodic wire curve, not a runtime IK correction.
    Contact is exact at keys only; the interpolated curve still needs a
    fractional contact and collision replay. Non-arm tracks are unchanged.
    """
    from scipy.interpolate import CubicSpline

    from .equipment_constraints import sample_shared_object_contacts
    from .material_phase_playback import (
        compile_periodic_body_phase,
        periodic_body_phase_rate_offsets,
        sample_phase_track,
    )

    fixed = payload["fixedRig"]
    q = np.asarray(fixed["coordinates"], dtype=float)
    track = fixed["materialPhaseTrack"]
    shared = payload["equipmentConstraints"]["sharedObject"]
    contacts = shared["inferredGrasp"]["contacts"]
    keys = np.arange(len(q), dtype=float)
    rates = periodic_body_phase_rate_offsets(track, q)
    swivel_curves = {
        name: CubicSpline(np.arange(len(q) + 1), np.r_[values, values[0]], bc_type="periodic")
        for name in contacts
        for values in (np.broadcast_to(swivel[name], keys.shape),)
    }

    def retract(samples, coordinates):
        if close_support:
            from .rig_playback import _native_sampling_rig, sample_rig_pose_coordinates
            coordinates = sample_rig_pose_coordinates(
                _native_sampling_rig(payload), samples, wrap=True)
        return close_material_arm_samples(
            payload, rig, coordinates, sample_shared_object_contacts(shared, samples, wrap=True),
            {name: curve(samples) for name, curve in swivel_curves.items()},
            alternate_flex=alternate_flex,
        )

    closed = retract(keys, q)
    if match_tangents:
        epsilon = 1e-4
        samples = np.r_[keys - epsilon, keys + epsilon]
        wire = sample_phase_track(track, samples, wrap=True, count=len(q),
                                  width=3 + (q.shape[1] - 3) // 3 * 4)
        coordinates = np.column_stack((wire[:, :3], Rotation.from_quat(
            wire[:, 3:].reshape(-1, 4)).as_rotvec().reshape(len(samples), -1)))
        nearby = retract(samples, coordinates)
        nominal = compile_periodic_body_phase(closed, np.zeros_like(q), track["sourceBinding"])
        _, nominal_velocity = sample_phase_track(
            nominal, keys, wrap=True, count=len(q), width=wire.shape[1], with_velocity=True)
        slots = (range(3, q.shape[1], 3) if close_support else {
            rig.slots[rig.names.index(f"{binding['side']}_{part}")]
            for binding in contacts.values() for part in ("elbow", "wrist")})
        if close_support:
            before, after = np.split(nearby[:, :3], 2)
            rates[:, :3] = (after - before) / (2 * epsilon) - nominal_velocity[:, :3]
        for slot in slots:
            columns = slice(slot, slot + 3)
            before, after = np.split(nearby[:, columns], 2)
            angular = (Rotation.from_rotvec(after) * Rotation.from_rotvec(before).inv()
                       ).as_rotvec() / (2 * epsilon)
            rates[:, columns] = angular - nominal_velocity[:, columns]
    return closed, compile_periodic_body_phase(closed, rates, track["sourceBinding"])


class ContactConsistentTrajectory:
    """Whole-body/object key and rate chart on a fixed registered material binding.

    All coordinates remain independent inputs to the composed retraction. The
    output is a stored curve, never an extra runtime correction or an admission.
    """

    def __init__(self, payload, rig, *, object_depth_axis=None):
        from copy import deepcopy
        from .material_phase_playback import (
            compile_periodic_body_phase, compile_periodic_object_phase,
            periodic_body_phase_rate_offsets, sample_phase_track, source_binding,
            validate_rigid_object_phase,
        )

        if not (payload.get("loop") or {}).get("enabled"):
            raise ValueError("contact-consistent chart requires a periodic source")
        self.payload, self.rig = deepcopy(payload), rig
        self.binding = source_binding(payload)
        self.q = np.asarray(payload["fixedRig"]["coordinates"], dtype=float)
        fixed = self.payload["fixedRig"]
        if "materialPhaseTrack" not in fixed:
            fixed["materialPhaseTrack"] = compile_periodic_body_phase(
                self.q, np.zeros_like(self.q), self.binding)
        self.body_rates = periodic_body_phase_rate_offsets(fixed["materialPhaseTrack"], self.q)
        shared = self.payload["equipmentConstraints"]["sharedObject"]
        self.contacts = tuple(shared["inferredGrasp"]["contacts"])
        if len(self.contacts) != 2:
            raise ValueError("contact-consistent chart requires two named material grips")
        self.poses = deepcopy(shared["poses"])
        self.count, self.body_width = self.q.shape
        nominal = compile_periodic_object_phase(
            self.poses, np.zeros((self.count, 6)), self.binding)
        track = shared.get("materialPhaseTrack", nominal)
        if "materialPhaseTrack" in shared:
            validate_rigid_object_phase(self.payload)
        self.object_rates = (
            sample_phase_track(track, np.arange(self.count), wrap=True,
                               count=self.count, width=7, with_velocity=True)[1]
            - sample_phase_track(nominal, np.arange(self.count), wrap=True,
                                 count=self.count, width=7, with_velocity=True)[1])
        from .source_coupled_inference import _inferred_forefoot_episodes
        tracks = fixed.get("contactFootTracks") or {}
        self.support_keys = {
            side: np.asarray(sorted({
                key for episode in _inferred_forefoot_episodes(tracks.get(side, {}))
                for key in range(episode["startFrame"], episode["endFrame"] + 1)
            }), dtype=int)
            for side in ("left", "right")
        } if tracks.get("version") == 2 else {}
        self.depth_axis = None if object_depth_axis is None else np.asarray(object_depth_axis, float)
        if self.depth_axis is not None and (
                self.depth_axis.shape != (3,) or not np.isfinite(self.depth_axis).all()
                or not np.isclose(np.linalg.norm(self.depth_axis), 1.)):
            raise ValueError("object depth requires a registered unit camera null direction")
        assumptions = shared.get("modelAssumptions") or {}
        depth_limit = float(assumptions.get("depthErrorMeters", 0.)) if self.depth_axis is not None else 0.
        pose_assumptions = assumptions.get("poseAssumptions") or []
        twist_limit = min((float(p.get("rotationErrorRadians", 0.)) for p in pose_assumptions), default=0.)
        if not np.isfinite([depth_limit, twist_limit]).all() or min(depth_limit, twist_limit) < 0:
            raise ValueError("invalid registered object pose uncertainty")
        self.uncertainty_start = 2 * self.body_width + 12 + len(self.contacts) + 3 * len(self.support_keys)
        self.initial = np.zeros((self.count, 2 * self.body_width + 12 + len(self.contacts)
                                 + 3 * len(self.support_keys) + 2))
        self.limits = np.r_[np.full(3, .035), np.full(self.body_width - 3, .45),
                            np.full(3, .02), np.full(self.body_width - 3, .6),
                            np.full(3, .035), np.full(3, .45),
                            np.full(3, .02), np.full(3, .6),
                            np.full(len(self.contacts), .6),
                            np.full(3 * len(self.support_keys), .3),
                            depth_limit, min(np.pi, twist_limit)]

    def materialize(self, controls, *, branch=None):
        from copy import deepcopy
        from .material_phase_playback import compile_periodic_body_phase, compile_periodic_object_phase

        controls = np.asarray(controls, dtype=float).reshape(self.initial.shape)
        if not np.isfinite(controls).all() or np.any(abs(controls) > self.limits + 1e-12):
            raise ValueError("contact-consistent controls outside the bounded chart")
        out = deepcopy(self.payload)
        w = self.body_width
        if self.support_keys:
            from .source_coupled_inference import (
                _rotate_foot_track_keys, _validate_foot_orientation_tracks,
            )
            tracks = out["fixedRig"]["contactFootTracks"]
            original = self.payload["fixedRig"]["contactFootTracks"]
            start = 2*w + 12 + len(self.contacts)
            for index, (side, keys) in enumerate(self.support_keys.items()):
                if not len(keys):
                    continue
                angles = controls[keys, start+3*index:start+3*index+3]
                track = tracks[side]
                directions, axes = _rotate_foot_track_keys(
                    np.asarray(track["directions"])[keys], np.asarray(track["sideAxes"])[keys],
                    angles)
                for key, direction, axis in zip(keys, directions, axes, strict=True):
                    track["directions"][key] = direction
                    track["sideAxes"][key] = axis
            _validate_foot_orientation_tracks(original, tracks)
        q = self.q.copy()
        q[:, :3] += controls[:, :3]
        q[:, 3:] = (Rotation.from_rotvec(controls[:, 3:w].reshape(-1, 3))
                    * Rotation.from_rotvec(q[:, 3:].reshape(-1, 3))).as_rotvec().reshape(self.count, -1)
        out["fixedRig"]["coordinates"] = q.tolist()
        out["fixedRig"]["materialPhaseTrack"] = compile_periodic_body_phase(
            q, self.body_rates + controls[:, w:2*w], self.binding)
        shared = out["equipmentConstraints"]["sharedObject"]
        delta = controls[:, 2*w:2*w+6]
        for pose, change in zip(shared["poses"], delta, strict=True):
            pose["translation"] = (np.asarray(pose["translation"]) + change[:3]).tolist()
            pose["quaternionXYZW"] = (
                Rotation.from_rotvec(change[3:]) * Rotation.from_quat(pose["quaternionXYZW"])
            ).as_quat().tolist()
        from .source_coupled_inference import _roll_about_grip_line
        translations = np.asarray([pose["translation"] for pose in shared["poses"]])
        rotations = Rotation.from_quat([pose["quaternionXYZW"] for pose in shared["poses"]])
        if self.depth_axis is not None:
            translations += controls[:, self.uncertainty_start, None] * self.depth_axis
        translations, rotations = _roll_about_grip_line(
            translations, rotations, [shared["localContacts"][name] for name in self.contacts],
            controls[:, self.uncertainty_start+1])
        for pose, translation, rotation in zip(shared["poses"], translations,
                                                rotations.as_quat(), strict=True):
            pose.update(translation=translation.tolist(), quaternionXYZW=rotation.tolist())
        shared["materialPhaseTrack"] = compile_periodic_object_phase(
            shared["poses"], self.object_rates + controls[:, 2*w+6:2*w+12], self.binding)
        # The displayed hand cage depends on key-zero shoulder width. Refresh
        # that shared geometry before evaluating any key or fractional palm.
        for frame, points in zip(out["frames"], self.rig.decode(q), strict=True):
            frame["joints"] = dict(zip(self.rig.names, points.tolist(), strict=True))
        swivel = dict(zip(self.contacts, controls[:, 2*w+12:2*w+12+len(self.contacts)].T,
                          strict=True))
        closed, phase = compile_closed_material_arm_phase(
            out, self.rig, swivel, close_support=True,
            alternate_flex=False if branch is None else branch)
        out["fixedRig"].update(coordinates=closed.tolist(), materialPhaseTrack=phase)
        from .source_coupled_inference import _publish_native_candidate_keys
        _publish_native_candidate_keys(out, self.rig, self.q, closed)
        out.update(accepted=False, promotable=False, diagnosticOnly=True)
        from .controlled_motion import invalidate_changed_controlled_motion_receipt
        return invalidate_changed_controlled_motion_receipt(out)


class NativeMaterialKeyTrajectory:
    """Direct native keys: contact is measured, not enforced by pose retraction."""

    def __init__(self, candidate, rig, *, inferred_contact_axes=False):
        fixed = candidate["fixedRig"]
        shared = candidate["equipmentConstraints"]["sharedObject"]
        if "materialPhaseTrack" in fixed or "materialPhaseTrack" in shared:
            raise ValueError("native key search requires a phase-free seed")
        self.seed = json.dumps(candidate, sort_keys=True, allow_nan=False)
        self.rig = rig
        self.coordinates = np.asarray(fixed["coordinates"], dtype=float)
        self.count, self.width = self.coordinates.shape
        if len(shared["poses"]) != self.count:
            raise ValueError("native body and object keys must share the registered clock")
        self.limits = np.r_[np.full(3, .035), np.full(self.width - 3, .45),
                            np.full(3, .035), np.full(3, .45)]
        self.contact_axis_keys = []
        if inferred_contact_axes:
            from .source_coupled_inference import _inferred_forefoot_episodes

            tracks = fixed.get("contactFootTracks") or {}
            if tracks.get("version") == 2:
                for side in ("left", "right"):
                    keys = sorted({
                        key for episode in _inferred_forefoot_episodes(tracks.get(side, {}))
                        for key in range(episode["startFrame"], episode["endFrame"] + 1)
                    })
                    if keys:
                        self.contact_axis_keys.append((side, keys))
            self.limits = np.r_[self.limits, np.full(3 * len(self.contact_axis_keys), .45)]

    def materialize(self, controls):
        from .source_coupled_inference import _publish_native_candidate_keys

        changes = np.asarray(controls, float).reshape(self.count, len(self.limits))
        candidate = json.loads(self.seed)
        coordinates = self.coordinates.copy()
        coordinates[:, :3] += changes[:, :3]
        rotation_changes = changes[:, 3:self.width].reshape(self.count, -1, 3)
        changed = np.any(rotation_changes != 0., axis=-1)
        if changed.any():
            # Identity composition is mathematically exact but a quaternion /
            # logarithm round-trip is not byte-exact. Rewriting untouched keys
            # pollutes otherwise sparse full-oracle derivatives with noise.
            rotations = coordinates[:, 3:].reshape(self.count, -1, 3).copy()
            rotations[changed] = (
                Rotation.from_rotvec(rotation_changes[changed])
                * Rotation.from_rotvec(rotations[changed])
            ).as_rotvec()
            coordinates[:, 3:] = rotations.reshape(self.count, -1)
        shared = candidate["equipmentConstraints"]["sharedObject"]
        for pose, change in zip(shared["poses"], changes[:, self.width:self.width+6], strict=True):
            if change.any():
                pose["translation"] = (np.asarray(pose["translation"]) + change[:3]).tolist()
                pose["quaternionXYZW"] = (
                    Rotation.from_rotvec(change[3:]) * Rotation.from_quat(pose["quaternionXYZW"])
                ).as_quat().tolist()
        _publish_native_candidate_keys(candidate, self.rig, self.coordinates, coordinates)
        if self.contact_axis_keys:
            from .source_coupled_inference import (
                _rotate_foot_track_keys, _validate_foot_orientation_tracks)

            original = json.loads(self.seed)["fixedRig"]["contactFootTracks"]
            tracks = candidate["fixedRig"]["contactFootTracks"]
            for index, (side, keys) in enumerate(self.contact_axis_keys):
                start = self.width + 6 + 3 * index
                angles = changes[keys, start:start+3]
                changed_keys = np.any(angles != 0., axis=1)
                if not changed_keys.any():
                    continue
                selected = np.asarray(keys)[changed_keys]
                directions, lateral = _rotate_foot_track_keys(
                    np.asarray(original[side]["directions"])[selected],
                    np.asarray(original[side]["sideAxes"])[selected],
                    angles[changed_keys])
                for key, direction, axis in zip(selected, directions, lateral, strict=True):
                    tracks[side]["directions"][key] = direction
                    tracks[side]["sideAxes"][key] = axis
            _validate_foot_orientation_tracks(original, tracks)
        return candidate


def periodic_cardinal_controls(key_count, knot_count):
    """Partition of unity on the unchanged periodic clock (including the seam)."""
    if not 1 <= knot_count <= key_count:
        raise ValueError("invalid periodic control count")
    clock = np.arange(key_count) * knot_count / key_count
    left = np.floor(clock).astype(int)
    fraction = clock - left
    basis = np.zeros((key_count, knot_count))
    basis[np.arange(key_count), left] += 1. - fraction
    basis[np.arange(key_count), (left + 1) % knot_count] += fraction
    return basis


class PeriodicNativeControlChart:
    """Picklable knot-domain adapter; expands before the native owning map."""

    def __init__(self, native, knot_count):
        self.native = native
        self.basis = periodic_cardinal_controls(native.count, knot_count)
        self.count = knot_count
        # Normalize at the knot boundary. Scale AFTER expansion, exactly as
        # the serial caller does; distributing the scale changes FP bytes.
        self.limits = np.ones_like(native.limits)

    def materialize(self, controls):
        return self.native.materialize((self.basis @ np.asarray(controls).reshape(
            self.count, len(self.limits))) * self.native.limits)


def native_family_retention(initial, proposed, identity, *, tolerance=1e-10):
    """Non-trading construction filter, independent of weighted search energy."""
    initial, proposed = np.asarray(initial), np.asarray(proposed)
    if initial.shape != proposed.shape or not np.isfinite(proposed).all():
        raise ValueError("invalid native retention rows")
    regressions = []
    cursor = 0
    for subdivisions, offset, family, count in identity[2]:
        old = initial[cursor:cursor + count]
        new = proposed[cursor:cursor + count]
        cursor += count
        if not count:
            continue
        old_deficit, new_deficit = np.maximum(-old, 0.), np.maximum(-new, 0.)
        regression = (new_deficit.sum() > old_deficit.sum() + tolerance
                      or new_deficit.max() > old_deficit.max() + tolerance
                      or np.any(new[old >= 0.] < -tolerance))
        if family.startswith(("source_", "conditioned_source")):
            regression |= np.any(new < np.minimum(old, 0.) - tolerance)
        if regression:
            regressions.append((subdivisions, offset, family))
    if cursor != len(initial):
        raise ValueError("incomplete native retention identity")
    return not regressions, regressions


def simultaneous_native_collocation(chart, oracle, *, knot_count, deadline,
                                    max_evaluations=12, derivative_workers=1,
                                    constraint_first=False):
    """Nonlinear whole-cycle construction with all body/object/support owners.

    Periodic controls reduce differentiation cost, not the oracle's row set.
    No contact retraction or sequential body/object repair is performed. Every
    residual call serializes and evaluates actual production geometry, including
    temporal branches. Family balancing is only a search policy: this function
    never admits a trajectory, and reports regressions instead of hiding them.
    """
    if constraint_first:
        # Share the signed-row/vector/RMS restoration owner. Differentiating
        # clipped hinge residuals would erase the slack and tangent of passing
        # constraints, even though final replay still detects their violation.
        reduced = PeriodicNativeControlChart(chart, knot_count)
        candidate, report = full_coordinate_operand_restoration(
            reduced, oracle, np.zeros((reduced.count, len(reduced.limits))),
            deadline=deadline, max_iterations=max_evaluations,
            workers=derivative_workers, constraint_first=True)
        report.update(controlKnots=reduced.count, nativeKeyCount=chart.count,
                      channelsPerKey=len(chart.limits),
                      constructionPolicy="signed_operand_constraint_first")
        return candidate, report

    from scipy.optimize import least_squares
    from time import monotonic, process_time
    from .render_geometry import GeometryDependencyCache, geometry_dependency_scope

    reduced = PeriodicNativeControlChart(chart, knot_count)
    width = len(chart.limits)
    zero = np.zeros(knot_count * width)
    calls = 0
    best = None
    best_score = float("inf")
    history = []
    initial = None
    identity = None
    scales = None
    cache = GeometryDependencyCache()
    last_value = last_result = None
    phases = dict(materializeSeconds=0., serializeSeconds=0., oracleSeconds=0.)
    jacobians, trials = [], []
    main_cpu_started = process_time()

    class Deadline(Exception):
        pass

    def materialize(value):
        started = perf_counter()
        payload = reduced.materialize(value.reshape(knot_count, width))
        middle = perf_counter()
        payload = json.loads(json.dumps(payload, sort_keys=True, allow_nan=False))
        phases["materializeSeconds"] += middle-started
        phases["serializeSeconds"] += perf_counter()-middle
        return payload

    def residual(value, *, retain=True):
        nonlocal calls, best, best_score, initial, identity, scales
        nonlocal last_value, last_result
        if monotonic() >= deadline:
            raise Deadline
        if last_value is None or not np.array_equal(last_value, value):
            with geometry_dependency_scope(cache):
                payload = materialize(value)
                started = perf_counter()
                last_result = oracle(payload)
                phases["oracleSeconds"] += perf_counter()-started
            calls += 1
            last_value = value.copy()
        margins = np.asarray(last_result[0], dtype=float)
        current_identity = oracle.row_identity()
        if not np.isfinite(margins).all():
            raise ValueError("nonfinite simultaneous collocation margins")
        if initial is None:
            initial = margins.copy()
            identity = current_identity
            scales = np.empty_like(margins)
            cursor = 0
            for _, _, _, count in identity[2]:
                rows = margins[cursor:cursor + count]
                # Normalize family energy without erasing any passing row.
                # A nonzero floor leaves initially feasible families protected
                # by the residual as soon as a trial violates them.
                scale = max(float(np.linalg.norm(np.minimum(rows, 0.))), .1)
                scales[cursor:cursor + count] = scale
                cursor += count
            if cursor != len(margins):
                raise ValueError("incomplete simultaneous collocation row layout")
        elif current_identity != identity or margins.shape != initial.shape:
            raise ValueError("simultaneous collocation row identity changed")
        result = np.minimum(margins, 0.) / scales
        score = float(result @ result)
        eligible, regressions = native_family_retention(initial, margins, identity)
        if retain:
            trials.append(dict(energy=score, eligible=eligible,
                               regressedFamilies=regressions))
        if retain and eligible and score < best_score:
            best, best_score = value.copy(), score
            history.append(dict(call=calls, energy=score,
                                failedRows=int(np.count_nonzero(margins < 0))))
        return result

    def derivative(value):
        started = perf_counter()
        baseline = residual(value, retain=False)
        jacobian = np.empty((len(baseline), len(value)))
        record = dict(workers=derivative_workers, completedColumns=0)
        jacobians.append(record)
        try:
            if derivative_workers > 1:
                flat, signature = _native_probe_values(oracle, *last_result, True)
                for column, difference in complete_native_derivatives(
                        reduced, oracle, value.reshape(knot_count, width),
                        flat, signature, deadline=deadline, workers=derivative_workers,
                        include_operands=True, probe_step=1e-5,
                        probe_bound_threshold=1.-1e-5, residual_scales=scales,
                        diagnostics=record):
                    jacobian[:, column] = difference[:len(baseline)].toarray().ravel()
                    record["completedColumns"] += 1
                if record["completedColumns"] != len(value):
                    raise Deadline
            else:
                for column in range(len(value)):
                    probe = 1e-5 if value[column] < 1. - 1e-5 else -1e-5
                    moved = value.copy()
                    moved[column] += probe
                    jacobian[:, column] = (residual(moved, retain=False) - baseline) / probe
                    record["completedColumns"] += 1
        finally:
            record["wallSecondsIncludingSpawn"] = perf_counter()-started
        return jacobian

    started = monotonic()
    # Establish a checked baseline even when the remaining budget is too small
    # for a Jacobian. Expired callers must not receive an unmeasured success.
    residual(zero)
    message = "evaluation limit"
    success = False
    optimizer_started = monotonic()
    try:
        result = least_squares(
            residual, zero, jac=derivative, bounds=(-1., 1.), max_nfev=max_evaluations,
            method="trf", tr_solver="lsmr", ftol=1e-6, xtol=1e-6, gtol=1e-6)
        message, success = str(result.message), bool(result.success)
    except Deadline:
        message = "deadline; retained lowest measured search energy"
    optimizer_seconds = monotonic()-optimizer_started
    candidate = materialize(best)
    final = np.asarray(oracle(candidate)[0])
    if oracle.row_identity() != identity:
        raise ValueError("final simultaneous collocation row identity changed")
    return candidate, dict(
        admitted=False, optimizerSuccess=success, message=message,
        controlKnots=knot_count, variables=len(zero),
        nativeKeyCount=chart.count, channelsPerKey=width,
        calls=calls, seconds=monotonic()-started, history=history,
        oracleCallsTotal=calls + 1 + sum(
            record.get("oracleCalls", 0) + len(record.get("initializers", []))
            for record in jacobians),
        optimizerWallSeconds=optimizer_seconds,
        optimizerOutsideJacobianSeconds=max(
            0., optimizer_seconds-sum(r["wallSecondsIncludingSpawn"] for r in jacobians)),
        mainProcessCpuSeconds=process_time()-main_cpu_started,
        mainProcessPhases=phases, jacobians=jacobians, trials=trials,
        initialFailedRows=int(np.count_nonzero(initial < 0)),
        finalFailedRows=int(np.count_nonzero(final < 0)),
        initialEnergy=history[0]["energy"], finalEnergy=best_score,
        regressedOriginalFloors=int(np.count_nonzero(
            final < np.minimum(initial, 0.) - 1e-10)),
        controls=best.reshape(knot_count, width).tolist(),
        limitation="Periodic reduced chart; optimizer success is not feasibility. "
                   "Requires independent same-byte source and physical admission.")


def _joint_norm_phase_one(margins, jacobian, norm_ids, vectors, derivatives,
                          bounds, buffer, deadline):
    """Outer-approximate affine upper norm balls; never accept an open cone.

    Lower norm bounds use a conservative supporting plane at the current
    vector. Passing rows have no elasticity. Failed rows share one phase-I
    slack, followed by lexicographic L1 travel minimization. Cut convergence
    only certifies this affine model, not the nonlinear serialized trajectory.
    """
    from time import monotonic
    from scipy.optimize import OptimizeResult
    from scipy.sparse import eye, vstack

    n = jacobian.shape[1]
    elastic = (margins < 0.).astype(float)
    scalar = np.flatnonzero(~np.isin(np.arange(len(margins)), norm_ids))
    step_bound = np.max(abs(np.asarray(bounds[:-1], float)), axis=1)
    # Exact redundancy test inside this affine model's trust box. All rows
    # remain in the nonlinear oracle; no sampled locality assumption is used.
    necessary = (margins[scalar] - buffer[scalar]
                 <= abs(jacobian[scalar]) @ step_bound)
    scalar = scalar[necessary]
    matrix = hstack((-jacobian[scalar], -elastic[scalar, None]), format="csr")
    rhs = margins[scalar] - buffer[scalar]
    lengths = np.linalg.norm(vectors[:, :3], axis=1)
    normals = vectors[:, :3] / np.maximum(lengths[:, None], 1e-300)
    lower_gradient = derivatives[:, 3] - np.einsum(
        "ij,ijk->ik", normals, derivatives[:, :3])
    lower_rhs = lengths - vectors[:, 3] - buffer[norm_ids]
    lower_active = (vectors[:, 3] + abs(derivatives[:, 3]) @ step_bound
                    + buffer[norm_ids] > 0.)
    matrix = vstack((matrix, hstack((
        csr_matrix(lower_gradient[lower_active]),
        -elastic[norm_ids[lower_active], None]))), format="csr")
    rhs = np.r_[rhs, lower_rhs[lower_active]]
    # At zero the zero supporting normal still imposes upper + slack >= 0.
    cut_indices = np.arange(len(norm_ids))
    identity = eye(n, format="csr")
    for iteration in range(32):
        chosen = derivatives[cut_indices]
        gradients = np.einsum("ij,ijk->ik", normals, chosen[:, :3]) - chosen[:, 4]
        upper_rhs = (vectors[cut_indices, 4]
                     - np.einsum("ij,ij->i", normals, vectors[cut_indices, :3])
                     - buffer[norm_ids[cut_indices]] - 1e-8)
        matrix = vstack((matrix, hstack((
            csr_matrix(gradients), -elastic[norm_ids[cut_indices], None]))), format="csr")
        rhs = np.r_[rhs, upper_rhs]
        remaining = deadline - monotonic()
        if remaining <= 0:
            break
        fit = linprog(np.r_[np.zeros(n), 1.], A_ub=matrix, b_ub=rhs,
                      bounds=bounds, method="highs-ipm",
                      options={"time_limit": remaining,
                               "primal_feasibility_tolerance": 1e-9,
                               "dual_feasibility_tolerance": 1e-9})
        fit["normCutIterations"] = iteration + 1
        if not fit.success:
            return fit
        remaining = deadline - monotonic()
        if remaining <= 0:
            break
        minimal = linprog(
            np.r_[np.zeros(n), np.ones(n)],
            A_ub=vstack((
                hstack((matrix[:, :n], csr_matrix((len(rhs), n)))),
                hstack((identity, -identity)),
                hstack((-identity, -identity))), format="csr"),
            b_ub=np.r_[rhs - matrix[:, n].toarray().ravel() * fit.x[-1],
                        np.zeros(2 * n)],
            bounds=bounds[:-1] + [(0., None)] * n,
            method="highs-ipm", options={"time_limit": remaining,
                                        "primal_feasibility_tolerance": 1e-9,
                                        "dual_feasibility_tolerance": 1e-9})
        # A numerically inconsistent fixed optimum in the secondary LP does
        # not invalidate a solved primary model. Keep its direction and still
        # separate every cone; never report secondary failure as infeasibility.
        fit["minimalMovementStatus"] = int(minimal.status)
        if minimal.success:
            fit.x[:-1] = minimal.x[:n]
        moved = vectors + np.einsum("ijk,k->ij", derivatives, fit.x[:-1])
        lengths = np.linalg.norm(moved[:, :3], axis=1)
        excess = lengths - moved[:, 4] + buffer[norm_ids] - elastic[norm_ids] * fit.x[-1]
        # Solve slightly inside the affine ball: LP feasibility tolerance
        # must not turn a boundary model into an exact-oracle violation.
        cut_indices = np.flatnonzero(excess > -1e-9)
        if not len(cut_indices):
            fit["normCutIterations"] = iteration + 1
            return fit
        normals = moved[cut_indices, :3] / np.maximum(lengths[cut_indices, None], 1e-300)
    return OptimizeResult(success=False, status=1,
                          message="affine norm cut budget exhausted; no certified direction")


def _native_oracle_values(margins, norms, envelopes):
    """Validate and flatten complete oracle operands, preserving every reduction."""
    margins = np.asarray(margins, float)
    ids, vectors = norms
    ids, vectors = np.array(ids, dtype=int), np.array(vectors, dtype=float)
    envelopes = [(np.array(r, dtype=float), float(limit), int(row))
                 for r, limit, row in envelopes]
    signature = (margins.shape, tuple(ids), tuple((r.shape, limit, row)
                                                 for r, limit, row in envelopes))
    if (margins.ndim != 1 or not margins.size or not np.isfinite(margins).all()
            or vectors.shape != (len(ids), 5) or not np.isfinite(vectors).all()):
        raise ValueError("invalid all-key oracle")
    lengths = np.linalg.norm(vectors[:, :3], axis=1)
    if not np.allclose(margins[ids], np.minimum(vectors[:, 4]-lengths,
                                              lengths-vectors[:, 3]), atol=1e-10):
        raise ValueError("all-key material vectors differ from production rows")
    for residual, limit, row in envelopes:
        if (residual.ndim != 1 or not residual.size or not np.isfinite(residual).all()
                or not np.isclose(margins[row], limit-np.linalg.norm(residual),
                                  atol=1e-10, rtol=1e-10)):
            raise ValueError("all-key RMS vector differs from production row")
    return margins, ids, vectors, envelopes, signature


_native_probe_context = None
_native_probe_initialization_report = None


def _native_operand_probe_values(oracle, margins):
    """Bind unreduced detector inputs to their exact production rows.

    Candidate geometry and stature belong in the differentiated vector.
    Names, reference observations, row placement and clock are authority,
    and must not silently change between finite-difference evaluations.
    """
    import hashlib

    blocks = list(oracle.restoration_operands())
    values, signatures = [], []
    for ids, operand, scales in blocks:
        ids = np.asarray(ids, dtype=int)
        scales = np.asarray(scales, dtype=float)
        vector = np.asarray(operand.vector(), dtype=float)
        rows, labels = operand.evaluate()
        reconstructed = np.asarray(rows).T.ravel() / scales
        if (ids.ndim != 1 or len(np.unique(ids)) != len(ids)
                or np.any(ids < 0) or np.any(ids >= len(margins))
                or not np.isfinite(scales).all() or np.any(scales <= 0)
                or vector.ndim != 1 or not np.isfinite(vector).all()
                or reconstructed.shape != ids.shape
                or not np.array_equal(reconstructed, margins[ids])):
            raise ValueError("detector operands differ from production rows")
        reference = operand.reference
        reference_identity = None
        if reference is not None:
            reference = np.asarray(reference)
            reference_identity = (reference.shape, reference.dtype.str,
                                  hashlib.sha256(reference.tobytes()).hexdigest())
        signatures.append((
            type(operand).__module__, type(operand).__qualname__,
            tuple(ids), scales.shape, scales.tobytes(), vector.shape,
            tuple(operand.names), float(operand.fps), tuple(labels),
            reference_identity))
        values.append(vector)
    all_ids = np.concatenate([np.asarray(ids) for ids, _, _ in blocks]) if blocks else []
    if len(np.unique(all_ids)) != len(all_ids):
        raise ValueError("overlapping detector operand rows")
    return values, tuple(signatures)


def _native_probe_values(oracle, margins, norms, envelopes, include_operands):
    margins, _, vectors, envelopes, signature = _native_oracle_values(
        margins, norms, envelopes)
    extra = []
    if include_operands:
        extra, operand_signature = _native_operand_probe_values(oracle, margins)
        signature = (signature, operand_signature)
    if hasattr(oracle, "row_identity"):
        signature = (signature, oracle.row_identity())
    values = np.concatenate((margins, vectors.ravel(),
                             *(r for r, _, _ in envelopes), *extra))
    return values, signature


def _initialize_native_probe(chart, oracle, state, baseline, signature, deadline,
                             include_operands=False, probe_step=1e-4,
                             residual_scales=None, probe_bound_threshold=.999):
    """Spawn initializer: no source cache or mutable closure is shared."""
    global _native_probe_context, _native_probe_initialization_report
    from time import process_time
    import os

    started, cpu_started = perf_counter(), process_time()
    from .render_geometry import GeometryDependencyCache, geometry_dependency_scope
    cache = GeometryDependencyCache()
    with geometry_dependency_scope(cache):
        payload = json.loads(json.dumps(chart.materialize(state * chart.limits),
                                        sort_keys=True, allow_nan=False))
        margins, norms, envelopes = oracle(payload)
    values, actual = _native_probe_values(
        oracle, margins, norms, envelopes, include_operands)
    if actual != signature or not np.array_equal(values, baseline):
        raise ValueError("isolated all-key baseline differs from parent oracle")
    _native_probe_context = (chart, oracle, state, baseline, signature, deadline,
                             include_operands, cache, probe_step, residual_scales,
                             probe_bound_threshold)
    _native_probe_initialization_report = dict(
        pid=os.getpid(), wallSeconds=perf_counter()-started,
        cpuSeconds=process_time()-cpu_started, oracleCalls=1)


def _complete_native_probe(column):
    from time import monotonic, process_time

    global _native_probe_initialization_report
    from .render_geometry import geometry_dependency_scope
    (chart, oracle, state, baseline, signature, deadline, include_operands,
     cache, probe_step, residual_scales, probe_bound_threshold) = _native_probe_context
    metrics = dict(initializer=_native_probe_initialization_report, oracleCalls=0)
    _native_probe_initialization_report = None
    if monotonic() >= deadline:
        return column, None, metrics
    started, cpu_started = perf_counter(), process_time()
    test = state.copy()
    step = probe_step if state.flat[column] < probe_bound_threshold else -probe_step
    test.flat[column] += step
    with geometry_dependency_scope(cache):
        payload = chart.materialize(test * chart.limits)
        materialized = perf_counter()
        payload = json.loads(json.dumps(payload, sort_keys=True, allow_nan=False))
        serialized = perf_counter()
        margins, norms, envelopes = oracle(payload)
        evaluated = perf_counter()
    values, actual = _native_probe_values(
        oracle, margins, norms, envelopes, include_operands)
    if actual != signature:
        raise ValueError("isolated all-key production row identity changed")
    # One-column CSR carries a pointer for every output row across IPC and
    # retains that dense pointer array for every pending model column. CSC
    # carries two pointers without changing any derivative value.
    derivative = (values-baseline)/step
    if residual_scales is not None:
        count = len(residual_scales)
        derivative[:count] = (
            np.minimum(values[:count], 0.) - np.minimum(baseline[:count], 0.)
        ) / residual_scales / step
    metrics.update(oracleCalls=1, wallSeconds=perf_counter()-started,
                   cpuSeconds=process_time()-cpu_started,
                   materializeSeconds=materialized-started,
                   serializeSeconds=serialized-materialized,
                   oracleSeconds=evaluated-serialized,
                   operandSeconds=perf_counter()-evaluated)
    return column, csc_matrix(derivative[:, None]), metrics


def complete_native_derivatives(chart, oracle, state, baseline, signature, *,
                                deadline, workers, columns=None, include_operands=False,
                                probe_step=1e-4, residual_scales=None,
                                probe_bound_threshold=.999, diagnostics=None):
    """Bounded process batches of the entire serialized production oracle.

    No numeric zeros or time windows define independence. Nonlocal geometry,
    branch selection, medians, RMS and seam reductions execute in every probe.
    Outstanding work is limited to one task per worker, including at deadline.
    """
    from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
    from multiprocessing import get_context
    from time import monotonic

    if type(workers) is not int or workers < 1:
        raise ValueError("positive derivative worker count required")
    if not np.isfinite(probe_step) or not 0 < probe_step < 1:
        raise ValueError("finite derivative probe step within (0, 1) required")
    if not np.isfinite(probe_bound_threshold) or not 0 <= probe_bound_threshold <= 1:
        raise ValueError("finite normalized probe bound threshold required")
    if residual_scales is not None:
        residual_scales = np.asarray(residual_scales, dtype=float)
        if (residual_scales.ndim != 1 or not len(residual_scales)
                or len(residual_scales) > len(baseline)
                or not np.isfinite(residual_scales).all()
                or np.any(residual_scales <= 0)):
            raise ValueError("positive finite residual scales required")
    order = iter(range(state.size) if columns is None else columns)
    with ProcessPoolExecutor(
            max_workers=workers, mp_context=get_context("spawn"),
            initializer=_initialize_native_probe,
            initargs=(chart, oracle, state, baseline, signature, deadline,
                      include_operands, probe_step, residual_scales,
                      probe_bound_threshold)) as pool:
        pending = set()
        exhausted = False
        while pending or not exhausted:
            while len(pending) < workers and not exhausted:
                column = next(order, None)
                if column is None or monotonic() >= deadline:
                    exhausted = True
                    break
                pending.add(pool.submit(_complete_native_probe, column))
            if not pending:
                break
            done, pending = wait(pending, return_when=FIRST_COMPLETED)
            for future in done:
                column, derivative, metrics = future.result()
                if diagnostics is not None:
                    initializer = metrics.pop("initializer")
                    if initializer is not None:
                        diagnostics.setdefault("initializers", []).append(initializer)
                    for name, value in metrics.items():
                        diagnostics[name] = diagnostics.get(name, 0) + value
                if derivative is not None:
                    yield column, derivative


_operand_prediction_context = None


class _AffineOperandPrediction:
    """Cache affine transport, not detector decisions or nonlinear geometry.

    A coordinate difference changes one sparse column of the transported
    operands. Repeating every full matrix-vector product for that difference
    is unnecessary. Detectors still run on the complete changed operand vector.
    """

    def __init__(self, margins, jacobian, *, norm_constraints,
                 rms_constraints, temporal_constraints):
        from scipy.sparse import vstack

        ids, vectors, derivative = norm_constraints
        self.norm_ids = ids
        self.norm_shape = vectors.shape
        self.rms = [(len(residual), limit, row)
                    for residual, _, limit, row in rms_constraints]
        self.temporal = [(ids, operand, scales, len(operand.vector()))
                         for ids, operand, _, scales in temporal_constraints]
        self.row_count = len(margins)
        self.base = np.concatenate((
            margins, vectors.ravel(),
            *(residual for residual, _, _, _ in rms_constraints),
            *(operand.vector() for _, operand, _, _ in temporal_constraints)))
        self.derivative = vstack((
            jacobian, derivative,
            *(derivative for _, derivative, _, _ in rms_constraints),
            *(derivative for _, _, derivative, _ in temporal_constraints)),
            format="csc")
        self.derivative.sum_duplicates()

    def transport(self, delta):
        return self.base + self.derivative @ delta

    def evaluate(self, values):
        predicted = values[:self.row_count].copy()
        start = self.row_count
        end = start + int(np.prod(self.norm_shape))
        vectors = values[start:end].reshape(self.norm_shape)
        lengths = np.linalg.norm(vectors[:, :3], axis=1)
        predicted[self.norm_ids] = np.minimum(
            vectors[:, 4] - lengths, lengths - vectors[:, 3])
        start = end
        for count, limit, row in self.rms:
            end = start + count
            predicted[row] = limit - np.linalg.norm(values[start:end])
            start = end
        for ids, operand, scales, count in self.temporal:
            end = start + count
            rows, _ = operand.evaluate(values[start:end])
            predicted[ids] = rows.T.ravel() / scales
            start = end
        if start != len(values) or not np.isfinite(predicted).all():
            raise ValueError("invalid transported operand prediction")
        return predicted

    def coordinate_prediction(self, transported, index, step):
        moved = transported.copy()
        start, end = self.derivative.indptr[index:index+2]
        moved[self.derivative.indices[start:end]] += (
            step * self.derivative.data[start:end])
        return self.evaluate(moved)

    def __call__(self, delta):
        return self.evaluate(self.transport(delta))

    @staticmethod
    def _detector_identity(operand, values, transport, scales):
        from .render_geometry import _geometry_value_key
        # Compare the entire affine map, including remote calibration columns.
        # Equal sampled outputs alone do not establish this equivalence.
        return (type(operand), _geometry_value_key(vars(operand)),
                _geometry_value_key(values), _geometry_value_key(scales),
                transport.shape, transport.indptr.tobytes(),
                transport.indices.tobytes(), transport.data.tobytes())

    def curvature_guards(self, floors):
        from scipy.sparse import vstack

        values, derivatives = [], []
        seen = set()
        start = (self.row_count + int(np.prod(self.norm_shape))
                 + sum(count for count, _, _ in self.rms))
        for ids, operand, scales, count in self.temporal:
            end = start+count
            if hasattr(operand, "curvature_guard_operands"):
                current, _ = operand.evaluate()
                unscaled = (floors[ids]*scales).reshape(current.T.shape).T
                transport = self.derivative[start:end].tocsc()
                identity = self._detector_identity(
                    operand, operand.vector(), transport, unscaled)
                if identity in seen:
                    start = end
                    continue
                seen.add(identity)
                guards, operator = operand.curvature_guard_operands(unscaled)
                if len(guards):
                    values.append(guards)
                    derivatives.append(operator @ self.derivative[start:end])
            start = end
        if not values:
            return None
        return np.vstack(values), vstack(derivatives, format="csr")

    def detector_guard_planes(self, delta, rows, *, deadline):
        """Relinearize violated detector rows at a finite transported step.

        These are local cuts, not globally valid supporting planes across OR
        branches. Every resulting proposal must pass the complete nonlinear
        operand model and the serialized geometry oracle.
        """
        from time import monotonic

        rows = np.asarray(rows, dtype=int)
        values = self.transport(delta)
        gradients = np.zeros((len(rows), len(delta)))
        covered = np.zeros(len(rows), dtype=bool)
        computed = {}
        start = (self.row_count + int(np.prod(self.norm_shape))
                 + sum(count for count, _, _ in self.rms))
        for ids, operand, scales, count in self.temporal:
            end = start + count
            positions = {int(row): index for index, row in enumerate(ids)}
            chosen = [index for index, row in enumerate(rows) if int(row) in positions]
            if chosen:
                local = np.array([positions[int(rows[index])] for index in chosen])
                transport = self.derivative[start:end].tocsc()
                identity = (self._detector_identity(
                    operand, values[start:end], transport, scales), local.tobytes())
                if identity in computed:
                    gradients[chosen] = computed[identity]
                    covered[chosen] = True
                    start = end
                    continue
                for column in np.flatnonzero(np.diff(transport.indptr)):
                    if monotonic() >= deadline:
                        raise TimeoutError("finite-step detector cut deadline")
                    a, b = transport.indptr[column:column+2]
                    plus, minus = values[start:end].copy(), values[start:end].copy()
                    change = 1e-6*transport.data[a:b]
                    plus[transport.indices[a:b]] += change
                    minus[transport.indices[a:b]] -= change
                    positive, _ = operand.evaluate(plus)
                    negative, _ = operand.evaluate(minus)
                    gradients[chosen, column] = (
                        (positive-negative).T.ravel()[local]/scales[local]/2e-6)
                covered[chosen] = True
                computed[identity] = gradients[chosen].copy()
            start = end
        if not covered.all() or not np.isfinite(gradients).all():
            raise ValueError("finite-step guard requires complete detector rows")
        return self.evaluate(values)[rows]-gradients @ delta, gradients

    def detector_jacobian(self, *, deadline):
        """Differentiate complete detector inputs, never saved scalar margins.

        Closure is defined by the full operand transport columns. In particular,
        a frame-zero or calibration control can reach every time sample. Only
        columns identically zero in this transport are skipped; no time-window
        or detector-row sparsity is inferred from sampled output values.
        """
        from time import monotonic
        from scipy.sparse import lil_matrix

        cached = getattr(self, "_detector_jacobian", None)
        if cached is not None:
            return cached
        result = self.derivative[:self.row_count].tolil()
        computed = {}
        start = (self.row_count + int(np.prod(self.norm_shape))
                 + sum(count for count, _, _ in self.rms))
        for ids, operand, scales, count in self.temporal:
            end = start + count
            transport = self.derivative[start:end].tocsc()
            values = self.base[start:end]
            identity = self._detector_identity(operand, values, transport, scales)
            if identity in computed:
                result[ids] = computed[identity]
                start = end
                continue
            block = lil_matrix((len(ids), transport.shape[1]))
            # Re-evaluate global reductions and branch decisions on both sides.
            # This remains a local proposal; exact nonlinear replay is mandatory.
            for column in np.flatnonzero(np.diff(transport.indptr)):
                if monotonic() >= deadline:
                    raise TimeoutError("full detector derivative deadline")
                a, b = transport.indptr[column:column+2]
                moved = values.copy()
                step = 1e-6
                moved[transport.indices[a:b]] += step*transport.data[a:b]
                plus, _ = operand.evaluate(moved)
                moved = values.copy()
                moved[transport.indices[a:b]] -= step*transport.data[a:b]
                minus, _ = operand.evaluate(moved)
                slope = ((plus-minus).T.ravel()/scales)/(2*step)
                if slope.shape != (len(ids),) or not np.isfinite(slope).all():
                    raise ValueError("invalid full detector derivative")
                block[:, column] = slope.reshape(-1, 1)
            result[ids] = block
            computed[identity] = block
            start = end
        if start != len(self.base):
            raise ValueError("incomplete detector operand closure")
        self._detector_jacobian = result.tocsr()
        return self._detector_jacobian


def _initialize_operand_prediction(predict):
    global _operand_prediction_context
    _operand_prediction_context = predict


def _restoration_merit(rows):
    deficit = np.maximum(-rows, 0.)
    return .5*float(deficit @ deficit)


def constrained_operand_direction(predict, protected, lower, upper, *, seconds,
                                  restore_source=False):
    """Constrained vector/RMS step with complete detector replay by the caller.

    Detector tangents are rebuilt through the complete transported operands.
    They remain a local proposal, not certification of detector branches or
    nonlinear geometry; serialized replay remains authoritative.

    ``restore_source`` includes failed source rows in the common feasibility
    contraction instead of merely protecting their existing deficit. This is
    an internal search policy: it does not change any original margin or gate.
    """
    from .coupled_solver_execution import conic_restoration_direction
    from time import monotonic

    started = monotonic()
    margins = predict.base[:predict.row_count]
    derivative = predict.derivative.tocsr()
    try:
        jacobian = predict.detector_jacobian(deadline=started+seconds)
    except TimeoutError:
        return dict(step=np.zeros_like(lower), usable=False, diagnostics=dict(
            status="DetectorDerivativeDeadline", primalViolation=float("inf"),
            detectorDerivativeSeconds=monotonic()-started))
    detector_seconds = monotonic()-started
    floor = np.zeros(len(margins))
    if not restore_source:
        floor[protected] = np.minimum(margins[protected], 0.)
    mask = np.zeros(len(margins), dtype=bool)
    if not restore_source:
        mask[protected] = True
    start = predict.row_count
    end = start + int(np.prod(predict.norm_shape))
    vectors = predict.base[start:end].reshape(predict.norm_shape).copy()
    norms = derivative[start:end]
    vectors[:, 3] += floor[predict.norm_ids]
    vectors[:, 4] -= floor[predict.norm_ids]
    envelopes = []
    start = end
    for count, limit, row in predict.rms:
        end = start + count
        envelopes.append((predict.base[start:end], derivative[start:end],
                          limit-floor[row], row))
        start = end
    # A proof over the whole affine trust box, not sampled numerical sparsity.
    # Zero constant scalar rows are also redundant and otherwise degenerate.
    width = np.maximum(abs(lower), abs(upper))
    scalar_bound = abs(jacobian) @ width
    scalar = np.setdiff1d(np.flatnonzero(margins-floor < scalar_bound),
                         predict.norm_ids)
    travel = np.asarray(abs(norms) @ width).reshape(-1, 5)
    lengths = np.linalg.norm(vectors[:, :3], axis=1)
    movement = np.linalg.norm(travel[:, :3], axis=1)
    safe = ((lengths+movement <= vectors[:, 4]-travel[:, 4])
            & (np.maximum(0., lengths-movement) >= vectors[:, 3]+travel[:, 3]))
    selected = np.unique(np.r_[scalar, predict.norm_ids[~safe],
                               np.array([row for _, _, row in predict.rms], dtype=int)])
    detector_rows = np.unique(np.concatenate(
        [ids for ids, _, _, _ in predict.temporal])) if predict.temporal else np.array([], dtype=int)
    guard_margins, guard_gradients, refinements = [], [], []
    model_floor = np.minimum(margins, 0.)
    curvature_guards = predict.curvature_guards(model_floor)
    for refinement in range(5):
        result = conic_restoration_direction(
            margins-floor, jacobian, mask, selected, predict.norm_ids,
            vectors, norms, lower, upper,
            seconds=max(1e-6, started+seconds-monotonic()),
            rms_envelopes=envelopes,
            affine_soc_guards=curvature_guards,
            exact_guard_planes=(np.concatenate(guard_margins), np.vstack(guard_gradients))
            if guard_margins else None,
            restoration_groups=[np.array([row]) for row in selected
                                if margins[row]-floor[row] < 0 and not mask[row]])
        step = np.asarray(result.get("step", []))
        diagnostics = result["diagnostics"]
        if (diagnostics["status"] not in ("Solved", "AlmostSolved")
                or diagnostics["primalViolation"] > 1e-7
                or step.shape != lower.shape or not np.isfinite(step).all()):
            break
        predicted = predict(step)
        violated = detector_rows[predicted[detector_rows] < model_floor[detector_rows]-1e-10]
        refinements.append(dict(
            violatedDetectorRows=violated.tolist(),
            maximumDetectorRegression=float(np.max(
                model_floor[detector_rows]-predicted[detector_rows], initial=0.))))
        if not len(violated):
            break
        if refinement == 4 or monotonic() >= started+seconds:
            diagnostics["status"] = "NonlinearDetectorModelRejected"
            break
        try:
            intercept, gradient = predict.detector_guard_planes(
                step, violated, deadline=started+seconds)
        except TimeoutError:
            diagnostics["status"] = "FiniteStepDetectorDeadline"
            break
        guard_margins.append(intercept-model_floor[violated])
        guard_gradients.append(gradient)
    result["diagnostics"].update(
        fullRows=len(margins), selectedRows=len(selected),
        retainedCones=int(np.count_nonzero(~safe)),
        temporalModel="full_operand_central_derivative_with_nonlinear_replay",
        detectorDerivativeSeconds=detector_seconds,
        curvatureGuardCones=0 if curvature_guards is None else len(curvature_guards[0]),
        finiteStepRefinements=refinements)
    # An unconverged primal is not a direction: in particular MaxTime can
    # return controls outside the trust box by orders of magnitude.
    diagnostics = result["diagnostics"]
    step = np.asarray(result.get("step", []))
    valid = (diagnostics["status"] in ("Solved", "AlmostSolved")
             and diagnostics["primalViolation"] <= 1e-7
             and step.shape == lower.shape and np.isfinite(step).all()
             and np.all(step >= lower-1e-7) and np.all(step <= upper+1e-7))
    result["usable"] = bool(valid)
    if not valid:
        result["step"] = np.zeros_like(lower)
    return result


def _operand_gradient_chunk(arguments):
    """Finite differences of the nonlinear operand model, not scalar tangents."""
    from time import monotonic

    indices, delta, baseline, lower, upper, deadline = arguments
    gradient = np.zeros(len(indices))
    predict = _operand_prediction_context
    transported = predict.transport(delta) if isinstance(predict, _AffineOperandPrediction) else None
    for offset, index in enumerate(indices):
        if monotonic() >= deadline:
            return None
        positive_room, negative_room = upper[index]-delta[index], delta[index]-lower[index]
        step = min(1e-6, positive_room) if positive_room >= negative_room else -min(1e-6, negative_room)
        if step == 0.:
            continue
        if transported is None:
            moved = delta.copy()
            moved[index] += step
            rows = predict(moved)
        else:
            rows = predict.coordinate_prediction(transported, index, step)
        gradient[offset] = (_restoration_merit(rows)-baseline)/step
    return indices, gradient


def full_coordinate_operand_restoration(chart, oracle, state, *, deadline,
                                        workers=1, max_iterations=2,
                                        initial_radius=.025, model_seconds=120.,
                                        trace=None, initial_model=None,
                                        constraint_first=False):
    """Refresh every serialized-map coordinate and replay nonlinear detectors.

    The bounded inner solve operates on vector operands, including detector
    branch reselection. Squared violation is a globalization merit only.
    Feasibility requires every exact row; no optimizer status grants admission.
    """
    from scipy.optimize import minimize
    from time import monotonic
    from concurrent.futures import ProcessPoolExecutor
    from multiprocessing import get_context

    state = np.array(state, dtype=float, copy=True)
    if (type(workers) is not int or workers < 1
            or state.shape != (chart.count, len(chart.limits))
            or not np.isfinite(state).all() or np.any(abs(state) > 1.)
            or not 0. < initial_radius <= 1. or not np.isfinite(model_seconds)
            or model_seconds <= 0):
        raise ValueError("invalid full-coordinate restoration bounds")
    report = dict(algorithm="refreshed_full_coordinate_operand_restoration",
                  variables=state.size, admitted=False, iterations=[])
    identity = None

    def evaluate(value):
        nonlocal identity
        payload = json.loads(json.dumps(chart.materialize(value*chart.limits),
                                        sort_keys=True, allow_nan=False))
        margins, norms, rms = oracle(payload)
        flat, signature = _native_probe_values(oracle, margins, norms, rms, True)
        if identity is not None and signature != identity:
            raise ValueError("full-coordinate oracle authority changed")
        identity = signature
        return payload, np.asarray(margins), norms, rms, oracle.restoration_operands(), flat

    def rank(rows):
        deficit = np.maximum(-rows, 0.)
        return (bool(np.any(rows < 0.)), float(deficit.max()), float(deficit.sum()))

    current = evaluate(state)
    best, best_state = current, state.copy()
    radius = initial_radius
    for iteration in range(max_iterations):
        if monotonic() >= deadline:
            break
        generation = (oracle.generate_constraints(current[0])
                      if hasattr(oracle, "generate_constraints") else None)
        if generation is not None:
            report.setdefault("constraintGeneration", []).append(generation)
            if generation["addedGrids"]:
                # Expanded rows invalidate derivatives AND comparisons against
                # old merits. Re-evaluate both retained states on one contract.
                identity = None
                current = evaluate(state)
                best = evaluate(best_state)
                if rank(current[1]) < rank(best[1]):
                    best, best_state = current, state.copy()
                initial_model = None
        if np.all(current[1] >= 0.):
            break
        payload, margins, (ids, vectors), rms, operands, baseline = current
        protected = (np.asarray(oracle.source_constraint_rows(), dtype=int)
                     if hasattr(oracle, "source_constraint_rows")
                     else np.array([], dtype=int))
        if (protected.ndim != 1 or np.any(protected < 0)
                or np.any(protected >= len(margins))):
            raise ValueError("invalid protected source constraint rows")
        # Failed source constraints may improve during restoration, but may
        # not worsen. Passing source constraints retain their actual gates,
        # not their incidental positive clearance. Apply to best-state
        # selection too: otherwise rejected trials can escape via the return.
        source_floor = np.minimum(margins[protected], 0.)
        started = monotonic()
        reused = iteration == 0 and initial_model is not None
        if reused:
            cached_baseline, derivative = initial_model
            if (not np.array_equal(cached_baseline, baseline)
                    or derivative.shape != (len(baseline), state.size)
                    or not np.isfinite(derivative.data).all()):
                raise ValueError("cached full operand model differs from current oracle")
            derivative = derivative.tocsr()
            completed = state.size
        else:
            columns = dict(complete_native_derivatives(
                chart, oracle, state, baseline, identity, deadline=deadline,
                workers=workers, include_operands=True))
            completed = len(columns)
            if set(columns) == set(range(state.size)):
                derivative = hstack([columns[c] for c in range(state.size)], format="csr")
            del columns
        record = dict(probedColumns=completed, reusedModel=reused,
                      derivativeSeconds=monotonic()-started, trials=[])
        report["iterations"].append(record)
        if completed != state.size:
            report["reason"] = "incomplete_full_coordinate_model"
            break
        sizes = [len(margins), vectors.size, *(len(r) for r, _, _ in rms),
                 *(len(o.vector()) for _, o, _ in operands)]
        edges = np.cumsum([0, *sizes])
        blocks = [derivative[a:b] for a, b in zip(edges[:-1], edges[1:])]
        rms_model = [(r, blocks[i+2], limit, row)
                     for i, (r, limit, row) in enumerate(rms)]
        operand_model = [(row_ids, operand, blocks[i+2+len(rms)], scales)
                         for i, (row_ids, operand, scales) in enumerate(operands)]

        predict = _AffineOperandPrediction(
            margins=margins, jacobian=blocks[0],
            norm_constraints=(ids, vectors, blocks[1]),
            rms_constraints=rms_model, temporal_constraints=operand_model)

        np.testing.assert_allclose(predict(np.zeros(state.size)), margins, atol=1e-10, rtol=0.)
        if trace is not None:
            trace("model", iteration, dict(state=state.copy(), derivative=derivative,
                  baseline=baseline, sizes=sizes, payload=payload))
        old_merit = _restoration_merit(margins)
        accepted = False
        for contraction in range(3):
            if monotonic() >= deadline:
                break
            lower = np.maximum(-radius, -1.-state.ravel())
            upper = np.minimum(radius, 1.-state.ravel())
            model_deadline = min(deadline, monotonic()+model_seconds)
            model_best = [old_merit, np.zeros(state.size)]
            evaluations = 0

            class ModelDeadline(Exception):
                pass

            def objective(delta):
                nonlocal evaluations
                if monotonic() >= model_deadline:
                    raise ModelDeadline
                evaluations += 1
                value = _restoration_merit(predict(delta))
                return value

            def retain_iterate(delta):
                value = _restoration_merit(predict(delta))
                if value < model_best[0]:
                    model_best[:] = [value, delta.copy()]

            # Numerical gradients here differentiate the cheap operand model,
            # not thousands of expensive geometry/oracle calls per line search.
            # No assumed sparsity or reduced direction basis drops coordinates.
            gradient_evaluations = 0
            pool = ProcessPoolExecutor(
                max_workers=workers, mp_context=get_context("spawn"),
                initializer=_initialize_operand_prediction, initargs=(predict,))

            def gradient(delta):
                nonlocal gradient_evaluations
                base = objective(delta)
                result = np.empty(state.size)
                chunks = [chunk for chunk in np.array_split(np.arange(state.size), workers)
                          if len(chunk)]
                for answer in pool.map(
                        _operand_gradient_chunk,
                        [(chunk, delta, base, lower, upper, model_deadline) for chunk in chunks]):
                    if answer is None:
                        raise ModelDeadline
                    indices, values = answer
                    result[indices] = values
                    gradient_evaluations += len(indices)
                return result

            try:
                if constraint_first:
                    solved = constrained_operand_direction(
                        predict, protected, lower, upper,
                        seconds=max(1e-6, model_deadline-monotonic()))
                    record.setdefault("constrainedModels", []).append(solved["diagnostics"])
                    if solved["usable"]:
                        retain_iterate(solved["step"])
                    message = solved["diagnostics"]["status"]
                else:
                    solved = minimize(
                        objective, np.zeros(state.size), method="L-BFGS-B",
                        bounds=list(zip(lower, upper)),
                        callback=retain_iterate, jac=gradient,
                        options=dict(maxiter=40, maxfun=50*(state.size+1),
                                     ftol=1e-10, gtol=1e-7, eps=1e-6, maxls=10))
                    retain_iterate(solved.x)
                    message = str(solved.message)
            except ModelDeadline:
                message = "operand_model_deadline"
            finally:
                pool.shutdown(wait=True, cancel_futures=True)
            direction = model_best[1]
            record.setdefault("models", []).append(dict(
                radius=radius, evaluations=evaluations,
                gradientEvaluations=gradient_evaluations, message=message,
                predictedMerit=model_best[0]))
            if not np.any(direction) and message == "operand_model_deadline":
                report["reason"] = "no_completed_operand_optimizer_iterate"
                break
            for gain in (1., .5, .25, .125):
                if monotonic() >= deadline:
                    break
                delta = gain*direction
                predicted_decrease = old_merit-_restoration_merit(predict(delta))
                if predicted_decrease <= 1e-12:
                    continue
                trial_state = state+delta.reshape(state.shape)
                from .contact_interpolation import ContactFootIKUnreachable
                try:
                    trial = evaluate(trial_state)
                except ContactFootIKUnreachable as error:
                    record["trials"].append(dict(
                        gain=gain, radius=radius, eligible=False,
                        reason="unreachable_contact_ik", evidence=error.evidence()))
                    continue
                actual_decrease = old_merit-_restoration_merit(trial[1])
                ratio = actual_decrease/predicted_decrease
                source_nonregression = bool(np.all(trial[1][protected] >= source_floor))
                physical_nonregression = bool(
                    not constraint_first or np.all(trial[1] >= np.minimum(margins, 0.)))
                eligible = bool(actual_decrease > 0 and ratio >= .1
                                and source_nonregression and physical_nonregression)
                if (source_nonregression and physical_nonregression
                        and rank(trial[1]) < rank(best[1])):
                    best, best_state = trial, trial_state.copy()
                record["trials"].append(dict(
                    gain=gain, radius=radius, ratio=ratio, eligible=eligible,
                    sourceNonregression=source_nonregression,
                    physicalNonregression=physical_nonregression,
                    failedRows=int(np.count_nonzero(trial[1] < 0)),
                    worstViolation=rank(trial[1])[1]))
                if trace is not None:
                    trace("trial", iteration, dict(state=trial_state, payload=trial[0],
                                                   margins=trial[1]))
                if eligible:
                    state, current = trial_state, trial
                    radius *= gain
                    if ratio < .25:
                        radius *= .5
                    elif ratio > .75 and gain == 1.:
                        radius = min(.25, 2.*radius)
                    accepted = True
                    break
            if accepted:
                break
            radius *= .25
        if not accepted:
            report.setdefault("reason", "no_ratio_qualified_operand_step")
            break
    # Replay the selected bytes, not a stale trial or model approximation.
    replay = evaluate(best_state)
    if replay[0] != best[0] or not np.array_equal(replay[1], best[1]):
        raise ValueError("selected full-coordinate candidate replay changed")
    report.update(sampledFeasible=bool(np.all(replay[1] >= 0.)),
                  failedRows=int(np.count_nonzero(replay[1] < 0)),
                  worstViolation=rank(replay[1])[1])
    return replay[0], report


def all_key_native_restoration(chart, measure, *, deadline, max_iterations,
                               norm_constraints, rms_constraints, progress=None, trace=None,
                               parallel_oracle=None, derivative_workers=1,
                               initial_state=None, initial_radius=.1, family_groups=None):
    """Full native-key phase-I search; internal iterates are never admission.

    Every axis at every key is independent. Exact numerical zeros are stored
    sparsely, without assuming locality or coloring unrelated time owners.
    A ratio-tested L1 violation merit allows temporary boundary crossings.
    Original production rows and vector/RMS limits remain the final contract.
    """
    from time import monotonic
    from scipy.sparse import hstack, csr_matrix
    from .coupled_solver_execution import conic_restoration_direction
    # Fail before any costly oracle columns if the selected runtime does not
    # provide the optional cone solver.
    import clarabel  # noqa: F401

    if type(derivative_workers) is not int or derivative_workers < 1:
        raise ValueError("positive derivative worker count required")
    if derivative_workers > 1 and parallel_oracle is None:
        raise ValueError("parallel derivatives require an isolated complete oracle")
    state = (np.zeros((chart.count, len(chart.limits))) if initial_state is None
             else np.array(initial_state, dtype=float, copy=True))
    if (state.shape != (chart.count, len(chart.limits)) or not np.isfinite(state).all()
            or np.any(abs(state) > 1.) or not np.isfinite(initial_radius)
            or not 0. < initial_radius <= 1.):
        raise ValueError("invalid all-key continuation state or trust radius")
    calls = 0
    identity = None

    def evaluate(value):
        nonlocal calls, identity
        payload = json.loads(json.dumps(chart.materialize(value * chart.limits),
                                        sort_keys=True, allow_nan=False))
        margins = measure(payload)
        margins, ids, vectors, envelopes, signature = _native_oracle_values(
            margins, norm_constraints(), rms_constraints())
        if identity is not None and signature != identity:
            raise ValueError("all-key production row identity changed")
        identity = signature
        calls += 1
        return payload, margins, ids, vectors, envelopes

    payload, margins, ids, vectors, envelopes = evaluate(state)
    groups = None if family_groups is None else list(family_groups())
    if groups is not None:
        flattened = np.concatenate(groups) if groups else np.array([], dtype=int)
        if not np.array_equal(np.sort(flattened), np.arange(len(margins))):
            raise ValueError("restoration families must partition the complete oracle")
    report = dict(algorithm="serialized_all_key_conic_restoration", admitted=False,
                  variables=state.size, temporalKnots=chart.count,
                  channels=state.shape[1], derivativeWorkers=derivative_workers,
                  derivativeMethod="complete_oracle_finite_difference", iterations=[])
    radius = initial_radius
    for iteration in range(max_iterations):
        if np.all(margins >= 0.) or monotonic() >= deadline:
            break
        started = monotonic()
        columns, vector_columns = [], []
        rms_columns = [[] for _ in envelopes]
        if parallel_oracle is not None and derivative_workers > 1:
            baseline = np.concatenate((margins, vectors.ravel(),
                                       *(r for r, _, _ in envelopes)))
            blocks = [len(margins), vectors.size, *(r.size for r, _, _ in envelopes)]
            edges = np.cumsum([0, *blocks])
            completed = {}
            for column, derivative in complete_native_derivatives(
                    chart, parallel_oracle, state, baseline, identity,
                    deadline=deadline, workers=derivative_workers):
                completed[column] = derivative
                calls += 1
                if progress is not None:
                    progress(dict(iteration=iteration, columns=len(completed),
                                  requiredColumns=state.size, calls=calls))
            for column in sorted(completed):
                derivative = completed[column]
                columns.append(derivative[edges[0]:edges[1]])
                vector_columns.append(derivative[edges[1]:edges[2]])
                for block in range(len(envelopes)):
                    rms_columns[block].append(derivative[edges[block+2]:edges[block+3]])
            if len(completed) != state.size:
                report["reason"] = "incomplete_all_key_jacobian"
        for column in range(state.size if parallel_oracle is None or derivative_workers == 1 else 0):
            if monotonic() >= deadline:
                report["reason"] = "incomplete_all_key_jacobian"
                break
            test = state.copy()
            step = 1e-4 if state.flat[column] < .999 else -1e-4
            test.flat[column] += step
            _, moved, _, moved_vectors, moved_envelopes = evaluate(test)
            columns.append(csr_matrix(((moved-margins)/step)[:, None]))
            vector_columns.append(csr_matrix(((moved_vectors-vectors)/step).reshape(-1, 1)))
            for block, (residual, _, _) in enumerate(moved_envelopes):
                rms_columns[block].append(csr_matrix(
                    ((residual-envelopes[block][0])/step)[:, None]))
            if progress is not None:
                progress(dict(iteration=iteration, columns=len(columns),
                              requiredColumns=state.size, calls=calls))
        record = dict(probedColumns=len(columns), completeJacobian=len(columns) == state.size,
                      derivativeSeconds=monotonic()-started, trials=[],
                      workerBaselineEvaluationsUpperBound=(
                          derivative_workers if parallel_oracle is not None
                          and derivative_workers > 1 else 0))
        report["iterations"].append(record)
        if len(columns) != state.size:
            break
        jacobian = hstack(columns, format="csr")
        norm_jacobian = hstack(vector_columns, format="csr")
        rms_jacobians = [hstack(block, format="csr") for block in rms_columns]
        record["derivativeStorageBytes"] = sum(
            matrix.data.nbytes + matrix.indices.nbytes + matrix.indptr.nbytes
            for matrix in [jacobian, norm_jacobian, *rms_jacobians])
        if trace is not None:
            trace("model", iteration, dict(state=state.copy(), order=np.arange(state.size),
                  margins=margins.copy(), jacobian=jacobian, norm_ids=ids,
                  vectors=vectors, norm_jacobian=norm_jacobian,
                  rms_envelopes=envelopes, rms_jacobians=rms_jacobians))
        merit = np.maximum(-margins, 0.).sum()
        accepted = False
        for _ in range(4):
            remaining = deadline-monotonic()
            if remaining <= 0.:
                break
            result = conic_restoration_direction(
                margins, jacobian, np.zeros(len(margins), dtype=bool),
                np.arange(len(margins)), ids, vectors, norm_jacobian,
                np.maximum(-radius, -1.-state.ravel()),
                np.minimum(radius, 1.-state.ravel()),
                rms_envelopes=[(r, j, limit, row)
                               for (r, limit, row), j in zip(envelopes, rms_jacobians)],
                restoration_rows=np.arange(len(margins)), restoration_groups=groups,
                seconds=min(60. if groups is not None else 30., remaining),
                max_iterations=200 if groups is not None else 100)
            direction = result.get("step")
            record["conicDiagnostics"] = result["diagnostics"]
            if direction is None or not np.isfinite(direction).all():
                radius *= .25
                continue
            direction = np.clip(direction, np.maximum(-radius, -1.-state.ravel()),
                                np.minimum(radius, 1.-state.ravel()))
            best = None
            for gain in (1., .5, .25, .125):
                if monotonic() >= deadline:
                    break
                delta = gain*direction
                predicted = margins + jacobian @ delta
                affine = vectors + (norm_jacobian @ delta).reshape(-1, 5)
                lengths = np.linalg.norm(affine[:, :3], axis=1)
                predicted[ids] = np.minimum(affine[:, 4]-lengths, lengths-affine[:, 3])
                for (r, limit, row), j in zip(envelopes, rms_jacobians):
                    predicted[row] = limit-np.linalg.norm(r+j @ delta)
                predicted_decrease = merit-np.maximum(-predicted, 0.).sum()
                if predicted_decrease <= 1e-10:
                    continue
                trial = state + delta.reshape(state.shape)
                candidate, actual, _, actual_vectors, actual_envelopes = evaluate(trial)
                decrease = merit-np.maximum(-actual, 0.).sum()
                ratio = decrease/predicted_decrease
                eligible = bool(decrease > 1e-10 and ratio >= .1)
                family_regressions = []
                if groups is not None:
                    for index, group in enumerate(groups):
                        before = np.maximum(-margins[group], 0.)
                        after = np.maximum(-actual[group], 0.)
                        if (after.sum() > before.sum()+1e-8
                                or after.max() > before.max()+1e-8):
                            family_regressions.append(index)
                    eligible = eligible and not family_regressions
                record["trials"].append(dict(gain=gain, radius=radius, ratio=float(ratio),
                    violationSum=float(np.maximum(-actual, 0.).sum()),
                    failedRows=int(np.count_nonzero(actual < 0.)),
                    newlyFailedRows=int(np.count_nonzero((margins >= 0.) & (actual < 0.))),
                    regressedFamilyIndices=family_regressions,
                    eligibleInternalStep=eligible, acceptedInternalStep=False))
                if trace is not None:
                    trace("trial", iteration, dict(gain=gain, payload=candidate,
                                                   state=trial.copy(), margins=actual.copy()))
                # Oracle trials are cheap compared with a complete derivative.
                # Do not stop at the first adequate ratio when a shorter step
                # removes more actual violation on the same immutable model.
                if eligible and (best is None or decrease > best[0]):
                    best = (decrease, trial, candidate, actual, actual_vectors,
                            actual_envelopes, ratio, gain, len(record["trials"])-1)
            if best is not None:
                _, state, payload, margins, vectors, envelopes, ratio, gain, chosen = best
                record["trials"][chosen]["acceptedInternalStep"] = True
                accepted = True
                radius *= gain
                if ratio < .25:
                    radius *= .5
                elif ratio > .75 and gain == 1.:
                    radius = min(.25, radius*2.)
            if accepted:
                break
            radius *= .25
        record["acceptedInternalStep"] = accepted
        if not accepted:
            report["reason"] = "bounded_restoration_trials_exhausted"
            break
    report.update(calls=calls, sampledFeasible=bool(np.all(margins >= 0.)),
                  failedRows=int(np.count_nonzero(margins < 0.)),
                  worstViolation=float(np.maximum(-margins, 0.).max()))
    return payload, report


def joint_native_feasibility(chart, measure, *, deadline, knot_count=8,
                             max_iterations=3, progress=None, norm_constraints=None,
                             trace=None, all_keys=False, rms_constraints=None,
                             parallel_oracle=None, derivative_workers=1,
                             initial_state=None, initial_radius=.1, family_groups=None):
    """Bounded sequential LP on *all* native body/object axes together.

    Every measured margin is a separate inequality, including source and
    temporal rows. The sole phase-I objective is the common violation slack;
    no residual family can buy feasibility by trading against another family.
    Positive slack, a partial Jacobian, and optimizer success are never
    admission. The caller must independently replay serialized output.

    Cardinal controls span the entire episode, unlike witness-local repairs.
    This is a reduced temporal search space, NOT an infeasibility certificate.
    """
    if all_keys:
        return all_key_native_restoration(
            chart, measure, deadline=deadline, max_iterations=max_iterations,
            norm_constraints=norm_constraints, rms_constraints=rms_constraints,
            progress=progress, trace=trace, parallel_oracle=parallel_oracle,
            derivative_workers=derivative_workers, initial_state=initial_state,
            initial_radius=initial_radius, family_groups=family_groups)
    if initial_state is not None or initial_radius != .1:
        raise ValueError("continuation state requires all-key restoration")
    from time import monotonic
    from scipy.sparse import eye, vstack
    basis = periodic_cardinal_controls(chart.count, min(chart.count, knot_count))
    width = len(chart.limits)
    state = np.zeros((basis.shape[1], width))
    shape = None
    calls = 0
    norm_ids = None
    latest_vectors = None

    def evaluate(value):
        nonlocal shape, calls, norm_ids, latest_vectors
        # Differentiate the actual wire round trip, not an unpublished FK pose.
        payload = json.loads(json.dumps(
            chart.materialize((basis @ value) * chart.limits),
            sort_keys=True, allow_nan=False))
        rows = np.asarray(measure(payload), dtype=float)
        if rows.ndim != 1 or not len(rows) or not np.isfinite(rows).all():
            raise ValueError("invalid joint feasibility oracle")
        if shape is not None and rows.shape != shape:
            raise ValueError("joint feasibility row identity changed")
        shape = rows.shape
        if norm_constraints is not None:
            ids, data = norm_constraints()
            ids, data = np.asarray(ids, dtype=int), np.asarray(data, dtype=float)
            if (data.shape != (len(ids), 5) or not np.isfinite(data).all()
                    or len(np.unique(ids)) != len(ids)
                    or np.any(ids < 0) or np.any(ids >= len(rows))
                    or np.any(data[:, 3] > data[:, 4])
                    or (norm_ids is not None and not np.array_equal(ids, norm_ids))):
                raise ValueError("joint norm identity/domain changed")
            lengths = np.linalg.norm(data[:, :3], axis=1)
            if not np.allclose(rows[ids], np.minimum(
                    data[:, 4] - lengths, lengths - data[:, 3]), atol=1e-10, rtol=1e-10):
                raise ValueError("joint norm vectors do not match serialized margins")
            norm_ids, latest_vectors = ids.copy(), data.copy()
        calls += 1
        return payload, rows

    payload, margins = evaluate(state)
    vectors = latest_vectors
    report = dict(algorithm="serialized_joint_sequential_lp", admitted=False,
                  temporalKnots=basis.shape[1], channels=width,
                  variables=state.size, iterations=[])
    radius = .1
    cached_state = cached_jacobian = cached_norm_jacobian = None
    guard_buffer = np.zeros_like(margins)
    for iteration in range(max_iterations):
        worst = float(np.maximum(-margins, 0.).max())
        if worst == 0. or monotonic() >= deadline:
            break
        record = dict(baselineWorstViolation=worst, radius=radius, trials=[])
        record["maximumProtectedModelBuffer"] = float(guard_buffer.max())
        # Interleave temporal owners, so interruption does not masquerade as
        # evidence from a complete body/object Jacobian.
        order = np.arange(state.size).reshape(state.shape).T.ravel()
        if cached_state is not None and np.array_equal(state, cached_state):
            jacobian = cached_jacobian
            norm_jacobian = cached_norm_jacobian
            record.update(probedColumns=0, completeJacobian=True, reusedJacobian=True)
        else:
            columns = []
            norm_columns = []
            complete = True
            for column in order:
                if monotonic() >= deadline:
                    complete = False
                    break
                test = state.copy()
                step = 1e-3 if state.flat[column] <= 0.999 else -1e-3
                test.flat[column] += step
                try:
                    _, moved = evaluate(test)
                except ValueError:
                    test.flat[column] -= 2 * step
                    step = -step
                    _, moved = evaluate(test)
                columns.append(csr_matrix(((moved - margins) / step)[:, None]))
                if vectors is not None:
                    norm_columns.append((latest_vectors - vectors) / step)
                if progress is not None:
                    progress(dict(iteration=iteration, columns=len(columns),
                                  requiredColumns=state.size, calls=calls))
            record.update(probedColumns=len(columns), completeJacobian=complete)
            if not complete:
                report["iterations"].append(record)
                report["reason"] = "incomplete_joint_jacobian"
                break
            # Retain exact zeros sparsely; never infer locality from a few probes.
            jacobian = hstack(columns, format="csr")
            norm_jacobian = np.stack(norm_columns, axis=-1) if norm_columns else None
            cached_state, cached_jacobian = state.copy(), jacobian
            cached_norm_jacobian = norm_jacobian
            if trace is not None:
                trace("model", iteration, dict(
                    state=state.copy(), order=order.copy(), margins=margins.copy(),
                    jacobian=jacobian.copy(), norm_ids=norm_ids,
                    vectors=vectors, norm_jacobian=norm_jacobian))
        worst_indices = np.argsort(margins)[:8]
        record["worstRowSensitivity"] = [
            dict(row=int(row), margin=float(margins[row]),
                 maximumAbsoluteDerivative=float(abs(jacobian.getrow(row)).max()))
            for row in worst_indices]
        ordered_state = state.ravel()[order]
        # Elasticity belongs only to currently failing rows. Passing source,
        # support and temporal constraints remain an explicit feasible region.
        elastic = (margins < 0.).astype(float)
        inequalities = hstack((-jacobian, -elastic[:, None]), format="csr")
        objective = np.r_[np.zeros(state.size), 1.]
        bounds = list(zip(np.maximum(-radius, -1. - ordered_state),
                          np.minimum(radius, 1. - ordered_state), strict=True)) + [(0., None)]
        remaining = deadline - monotonic()
        if remaining <= 0:
            report["reason"] = "joint_deadline_before_linear_solve"
            report["iterations"].append(record)
            break
        if vectors is not None:
            fit = _joint_norm_phase_one(
                margins, jacobian, norm_ids, vectors, norm_jacobian,
                bounds, guard_buffer, deadline)
            record["normCutIterations"] = fit.get("normCutIterations", 0)
        else:
            fit = linprog(objective, A_ub=inequalities, b_ub=margins - guard_buffer,
                          bounds=bounds, method="highs", options={"time_limit": remaining})
        record.update(linearStatus=int(fit.status), linearMessage=fit.message)
        if not fit.success:
            report["iterations"].append(record)
            break
        record["linearSlack"] = float(fit.x[-1])
        # A phase-I LP otherwise chooses arbitrary box corners in null axes.
        # Lexicographically minimize control travel at the *same* optimum
        # slack, rather than adding a weight that changes feasibility priority.
        remaining = deadline - monotonic()
        if remaining > 0 and vectors is None:
            identity = eye(state.size, format="csr")
            movement_rows = vstack((
                hstack((identity, -identity)),
                hstack((-identity, -identity))), format="csr")
            minimal = linprog(
                np.r_[np.zeros(state.size), np.ones(state.size)],
                A_ub=vstack((
                    hstack((-jacobian, csr_matrix(jacobian.shape))),
                    movement_rows), format="csr"),
                b_ub=np.r_[margins - guard_buffer + elastic * fit.x[-1],
                            np.zeros(2 * state.size)],
                bounds=bounds[:-1] + [(0., None)] * state.size,
                method="highs", options={"time_limit": remaining})
            record["minimalMovementStatus"] = int(minimal.status)
            if minimal.success:
                fit.x[:-1] = minimal.x[:state.size]
        delta = np.empty(state.size)
        delta[order] = fit.x[:-1]
        accepted = False
        measured_curvature = np.zeros_like(margins)
        for gain in (1., .5, .25, .125):
            if monotonic() >= deadline:
                break
            trial = state + gain * delta.reshape(state.shape)
            try:
                candidate, actual = evaluate(trial)
            except ValueError as exc:
                record["trials"].append(dict(gain=gain, invalid=str(exc)))
                continue
            violation = float(np.maximum(-actual, 0.).max())
            if trace is not None:
                trace("trial", iteration, dict(
                    gain=gain, payload=candidate, state=trial.copy(),
                    margins=actual.copy()))
            predicted = margins + gain * (jacobian @ fit.x[:-1])
            if vectors is not None:
                affine = vectors + gain * np.einsum(
                    "ijk,k->ij", norm_jacobian, fit.x[:-1])
                lengths = np.linalg.norm(affine[:, :3], axis=1)
                predicted[norm_ids] = np.minimum(
                    affine[:, 4] - lengths, lengths - affine[:, 3])
            newly_failed = np.flatnonzero((margins >= 0.) & (actual < 0.))
            measured_curvature = np.maximum(
                measured_curvature,
                np.where(margins >= 0., np.maximum(predicted - actual, 0.) / gain**2, 0.))
            record["trials"].append(dict(
                gain=gain, worstViolation=violation,
                failedRows=int(np.count_nonzero(actual < 0)),
                newlyFailedRows=newly_failed.tolist(),
                maximumLinearizationError=float(np.max(abs(actual - predicted)))))
            if violation < worst and not len(newly_failed):
                state, margins, payload = trial, actual, candidate
                vectors = latest_vectors
                accepted = True
                break
        record["acceptedInternalStep"] = accepted
        report["iterations"].append(record)
        if accepted:
            guard_buffer = np.zeros_like(margins)
        else:
            # Measured second-order correction is a proposal safeguard, not a
            # certified remainder bound. Every retry still needs exact replay.
            guard_buffer = np.maximum(guard_buffer, measured_curvature) * .25**2
            radius *= .25
        if radius < 1e-5:
            break
    report.update(calls=calls, worstViolation=float(np.maximum(-margins, 0.).max()),
                  failedRows=int(np.count_nonzero(margins < 0)),
                  sampledFeasible=bool(np.all(margins >= 0.)))
    return payload, report


def adaptive_swept_margin_intervals(sample, key_count, speed_bounds, *, max_depth=7):
    """Cover every periodic interval for each signed clearance row.

    ``sample(cursor)`` returns one margin per fixed collision identity.
    ``speed_bounds[key, row]`` must conservatively bound its absolute rate
    in margin units per key, including both moving shapes. Sampled finite
    differences are not valid bounds. Use positive infinity for an unknown
    bound: the row is probed but cannot be certified. Returns non-certified leaves as
    (key, row, start, end, witness_cursor, witness_margin, lower_bound).
    A nonnegative witness on such a leaf is unresolved, not a pass.
    """
    bounds = np.asarray(speed_bounds, dtype=float)
    if (key_count < 1 or max_depth < 0 or bounds.ndim != 2
            or bounds.shape[0] != key_count or bounds.shape[1] == 0
            or np.isnan(bounds).any() or np.any(bounds < 0)):
        raise ValueError("invalid swept margin rate bounds")
    cache = {}

    def at(cursor):
        cursor %= key_count
        if cursor not in cache:
            values = np.asarray(sample(cursor), dtype=float).copy()
            if values.shape != bounds.shape[1:] or not np.isfinite(values).all():
                raise ValueError("invalid swept margin sample")
            cache[cursor] = values
        return cache[cursor]

    leaves = []
    for key, rates in enumerate(bounds):
        stack = [(float(key), float(key + 1), 0, np.arange(len(rates)))]
        while stack:
            start, end, depth, rows = stack.pop()
            center = (start + end) / 2
            cursors = (start, center, end)
            samples = np.stack([at(cursor)[rows] for cursor in cursors])
            minima = samples.min(axis=0)
            radius = rates[rows] * (end - start) / 4
            lower = minima - radius
            # The nearest sample is at most a quarter interval away.
            # Subdivide mixed leaves, but keep a witness for an entire
            # negative leaf rather than flooding the chart with its samples.
            unresolved = lower < 0
            splits = unresolved & (samples.max(axis=0) + radius >= 0) & (depth < max_depth)
            for idx in np.flatnonzero(unresolved & ~splits):
                witness = int(samples[:, idx].argmin())
                leaves.append((key, int(rows[idx]), start, end, cursors[witness],
                               float(minima[idx]), float(lower[idx])))
            if np.any(splits):
                active = rows[splits]
                stack.extend(((center, end, depth + 1, active),
                              (start, center, depth + 1, active)))
    return leaves


def scan_periodic_nonhand_clearance(payload, *, max_depth=3, speed_bounds=None):
    """Replay exact non-hand and object-floor rows on the native cyclic clock.

    Returns row labels and non-certified leaves, never a production verdict.
    In the absence of geometry bounds all spans remain unresolved unless an
    actual negative sample refutes clearance. Batched sampling ensures arm
    surfaces are constructed from one common playback scope.
    """
    from .equipment_constraints import sampled_nonhand_object_clearance
    from .rig_playback import _native_sampling_rig, sample_rig

    if max_depth < 0:
        raise ValueError("invalid swept margin depth")
    key_count = len(payload["frames"])
    subdivision = 2 ** (max_depth + 1)
    cursors = np.arange(key_count * subdivision) / subdivision
    points = sample_rig(_native_sampling_rig(payload), cursors, wrap=True)
    margins = sampled_nonhand_object_clearance(
        payload, points, payload["jointNames"], cursors, wrap=True, exact_distances=True)
    labels = tuple(margins)
    values = np.column_stack([margins[label] for label in labels])
    bounds = (np.full((key_count, len(labels)), np.inf) if speed_bounds is None
              else np.column_stack([speed_bounds[label] for label in labels]))
    leaves = adaptive_swept_margin_intervals(
        lambda cursor: values[round(cursor * subdivision)],
        key_count, bounds, max_depth=max_depth)
    return labels, leaves


def family_feasibility_step(margins, jacobian, families, *, lexicographic):
    """Propose a bounded step from normalized signed rows.

    Every row constrains a family's worst deficit. Lexicographic restoration
    minimizes the worst family first, then the sum of family deficits among
    equally good steps. Neither objective is an acceptance test.
    """
    margins = np.asarray(margins, dtype=float)
    jacobian = np.asarray(jacobian, dtype=float)
    _, groups = np.unique(families, return_inverse=True)
    columns = jacobian.shape[1]
    family_count = int(groups.max()) + 1
    selector = csr_matrix((np.ones(len(groups)), (np.arange(len(groups)), groups)),
                          shape=(len(groups), family_count))
    inequalities = hstack((-csr_matrix(jacobian), -selector), format="csr")
    bounds = [(-1., 1.)] * columns + [(0., None)] * family_count
    weights = np.r_[np.zeros(columns), np.ones(family_count)]
    worst = None
    if lexicographic:
        primary = linprog(np.r_[np.zeros(columns), 1.],
                          A_ub=np.column_stack((-jacobian, -np.ones(len(groups)))),
                          b_ub=margins, bounds=bounds[:columns] + [(0., None)], method="highs")
        if not primary.success:
            raise ValueError(f"family primary restoration failed: {primary.message}")
        worst = float(primary.x[-1])
        bounds[columns:] = [(0., worst + 1e-8)] * family_count
    fit = linprog(weights, A_ub=inequalities, b_ub=margins, bounds=bounds, method="highs")
    if not fit.success:
        raise ValueError(f"family restoration failed: {fit.message}")
    return fit.x[:columns], {"linearWorst": float(fit.x[columns:].max()),
                             "linearFamilySum": float(fit.fun), "primaryBound": worst}


def coupled_phase_one_step(materialize, measure, controls, directions, *, probe=.01,
                           retain_one_sided=False, protect_feasible=False,
                           stop_probing=None, control_bounds=None, protect_rows=None,
                           direction_groups=None, trial_guard=None):
    """Restore signed, pre-scaled margins on the composed playback map.

    The caller owns contact closure through materialize. The finite secant
    model is global in row space, even for directions touching one key.
    With protect_feasible, the directional subproblem grants slack only to
    failing rows and rejects new failures on nonlinear replay.
    stop_probing is checked between secant pairs. control_bounds limits the
    absolute accumulated controls of nonlinear replay trials.
    direction_groups interleaves control families before a bounded probe run,
    preventing an early large family from consuming every available probe.
    """
    controls = np.asarray(controls, dtype=float)
    directions = np.asarray(directions, dtype=float)
    if (not 0 < probe <= 1 or directions.ndim != 2 or directions.shape[1:] != controls.shape
            or not np.isfinite(controls).all() or not np.isfinite(directions).all()):
        raise ValueError("invalid phase-I direction chart")
    if control_bounds is not None:
        control_bounds = np.broadcast_to(np.asarray(control_bounds, dtype=float), controls.shape)
        if not np.isfinite(control_bounds).all() or np.any(np.abs(controls) > control_bounds):
            raise ValueError("invalid phase-I control bounds")

    shape = None

    def checked_margins(proposal):
        margins = np.asarray(measure(proposal), dtype=float)
        if (margins.ndim != 1 or not margins.size or not np.isfinite(margins).all()
                or (shape is not None and margins.shape != shape)):
            raise ValueError("invalid phase-I margins")
        return margins

    def evaluate(x):
        return checked_margins(materialize(x))

    base = evaluate(controls)
    shape = base.shape
    guarded = (base >= 0.) & (
        np.ones(shape, dtype=bool) if protect_feasible else
        np.zeros(shape, dtype=bool) if protect_rows is None else
        np.broadcast_to(np.asarray(protect_rows, dtype=bool), shape))
    probe_order = list(range(len(directions)))
    if direction_groups is not None:
        if len(direction_groups) != len(directions):
            raise ValueError("phase-I direction groups must cover every direction")
        groups = {}
        for index, group in enumerate(direction_groups):
            groups.setdefault(group, []).append(index)
        probe_order = [indices[depth] for depth in range(max(map(len, groups.values()), default=0))
                       for indices in groups.values() if depth < len(indices)]
    columns, one_sided, valid, probed_indices, coefficient_bounds = [], [], [], [], []
    directional_model = retain_one_sided or protect_feasible or protect_rows is not None

    def probe_ray(point):
        try:
            proposal = materialize(point)
        except ValueError:
            return None
        return checked_margins(proposal)

    for index in probe_order:
        direction = directions[index]
        if stop_probing is not None and stop_probing():
            break
        if not direction.any():
            continue
        forward = probe_ray(controls + probe * direction)
        backward = probe_ray(controls - probe * direction)
        has_forward, has_backward = forward is not None, backward is not None
        if not (has_forward and has_backward) and (
                not directional_model or not (has_forward or has_backward)):
            continue
        forward_slope = (forward - base) / probe if has_forward else np.zeros_like(base)
        backward_slope = (base - backward) / probe if has_backward else np.zeros_like(base)
        columns.append((forward_slope + backward_slope) / (has_forward + has_backward))
        one_sided.append((forward_slope, backward_slope))
        coefficient_bounds.append((-float(has_backward), float(has_forward)))
        valid.append(direction)
        probed_indices.append(index)
    if not columns:
        return controls, {"reason": "no_valid_probe"}, None
    jacobian = np.column_stack(columns)
    control_map = np.asarray(valid).T
    inequalities = np.column_stack((-jacobian, -np.ones(len(base))))
    rhs = base
    if control_bounds is not None:
        # Direction coefficients have individual trust boxes, but overlapping
        # directions share absolute controls. Constrain their sum in the model,
        # rather than discarding every nonlinear backtrack near a bound.
        bounded_map = np.vstack((control_map, -control_map))
        bounded_rhs = np.r_[control_bounds - controls, control_bounds + controls]
        inequalities = np.vstack((
            inequalities, np.column_stack((bounded_map, np.zeros(len(bounded_rhs))))))
        rhs = np.r_[rhs, bounded_rhs]
    fit = linprog(np.r_[np.zeros(len(columns)), 1.],
                  A_ub=inequalities,
                  b_ub=rhs, bounds=coefficient_bounds + [(0., None)],
                  method="highs")
    report = {"linearStatus": fit.message, "validDirections": len(columns),
              "before": float(max(0., -base.min())), "trials": [],
              "probedDirectionIndices": probed_indices}
    if not fit.success:
        return controls, report, None
    # For any |d| <= 1, any nonnegative weights of sum <= 1 give
    # t >= -w·g - ||w·J||_1. Normalize explicitly before certifying.
    # Keep the existing conservative lower bound over the larger coefficient
    # box; bound multipliers are not physical margin rows.
    dual = np.maximum(0., -fit.ineqlin.marginals[:len(base)])
    dual /= max(1., dual.sum())
    bound = float(-dual @ base - np.abs(dual @ jacobian).sum())
    report.update(linearSlack=float(fit.x[-1]), linearSlackLowerBound=max(0., bound))
    certificate = dict(margins=base, jacobian=jacobian, multipliers=dual,
                       directions=np.asarray(valid), coefficient_box=np.array([-1., 1.]))
    step = fit.x[:-1] @ certificate["directions"]
    if directional_model:
        # Split signed coefficients so each ray uses its own sampled branch.
        # The L1 pair bound keeps the same per-axis trust radius. This is a
        # proposal model, not a certificate for a nonlinear branch switch.
        forward, backward = np.asarray(one_sided).transpose(1, 2, 0)
        n = len(columns)
        failed = base < 0.
        slack_rows = ~guarded
        constraint = np.column_stack((-forward, backward, -slack_rows.astype(float)))
        pair_bounds = np.column_stack((np.eye(n), np.eye(n), np.zeros(n)))
        directional_constraints = np.vstack((constraint, pair_bounds))
        directional_rhs = np.r_[base, np.ones(n)]
        if control_bounds is not None:
            directional_constraints = np.vstack((
                directional_constraints,
                np.column_stack((bounded_map, -bounded_map,
                                 np.zeros(len(bounded_rhs))))))
            directional_rhs = np.r_[directional_rhs, bounded_rhs]
        directional_chart = np.column_stack((forward, -backward))
        if failed.any():
            active = directional_chart[failed]
            deficit = -base[failed]
            projection = active @ np.linalg.lstsq(active, deficit, rcond=1e-6)[0]
            # The free column span is optimistic: ray signs, bounds and
            # already-feasible inequalities can only reduce its authority.
            report["failedRowSpan"] = {
                "rows": int(failed.sum()),
                "relativeUnspannedDeficit": float(
                    np.linalg.norm(deficit - projection) / np.linalg.norm(deficit)),
                "rowsWithoutIndividualAuthority": int(np.count_nonzero(
                    np.maximum(0., np.maximum(forward[failed], -backward[failed])).sum(axis=1)
                    < deficit)),
                "largestUnspannedRows": [
                    {"row": int(np.flatnonzero(failed)[index]),
                     "deficit": float(deficit[index]),
                     "unspannedResidual": float((deficit - projection)[index])}
                    for index in np.argsort(abs(deficit - projection))[-32:][::-1]
                ],
            }
        directional = linprog(
            np.r_[np.full(2*n, 1e-8), 1.],
            A_ub=directional_constraints, b_ub=directional_rhs,
            bounds=([(0., upper) for _, upper in coefficient_bounds]
                    + [(0., -lower) for lower, _ in coefficient_bounds]
                    + [(0., None)]), method="highs")
        if directional.success:
            step = (directional.x[:n] - directional.x[n:2*n]) @ certificate["directions"]
            report["directionalLinearSlack"] = float(directional.x[-1])
        elif guarded.any():
            return controls, report, certificate
    for gain in (1., .5, .25, .125, .0625):
        trial = controls + gain * step
        if control_bounds is not None and np.any(np.abs(trial) > control_bounds):
            report["trials"].append({"gain": gain, "invalid": "outside control bounds"})
            continue
        try:
            measured = evaluate(trial)
        except ValueError as exc:
            report["trials"].append({"gain": gain, "invalid": str(exc)})
            continue
        violation = float(max(0., -measured.min()))
        regressions = int(np.count_nonzero((base >= 0.) & (measured < -1e-10)))
        report["trials"].append({"gain": gain, "violation": violation,
                                 "newlyFailedRows": regressions})
        if violation < report["before"] - 1e-8 and not np.any(guarded & (measured < -1e-10)):
            if trial_guard is not None and not trial_guard(trial):
                report["trials"][-1]["independentGuardRejected"] = True
                continue
            return trial, report, certificate
    return controls, report, certificate


def periodic_local_weights(keys, center, period, radius):
    """Compact C2 envelope; a wrapped window is one control, not two."""
    distance = (np.asarray(keys) - center + period / 2) % period - period / 2
    return np.maximum(0., 1. - (distance / radius)**2)**3


def phase_local_parameter_directions(keys, center, period, radius, limits, columns):
    """Local finite-probe directions in a caller's serialized parameter chart.

    The caller maps material witnesses to key/rate columns and measures their
    response through playback. No contact-imposed joint position is assumed.
    """
    columns = np.asarray(columns, dtype=int)
    limits = np.asarray(limits, dtype=float)
    weight = periodic_local_weights(keys, center, period, radius)
    axes = np.eye(len(limits))[columns] * limits
    return (weight[None, :, None] * axes[:, None, :]).reshape(
        len(columns), len(weight) * len(limits))


def reclose_two_link_socket(rig, coordinates, chain, goal, terminal_frame, rows):
    """Move a fixed-length chain to a world socket without changing its pole branch."""
    from scipy.spatial.transform import Rotation

    from .contact_interpolation import _solve_knee
    from .supported_contact_rig import _shortest_rotations

    if not np.any(rows):
        return
    parent, upper, lower, terminal = chain
    if [rig.parents[joint] for joint in chain[1:]] != list(chain[:-1]):
        raise ValueError("socket closure requires a directly connected chain")
    points = rig.decode(coordinates[rows])
    world = rig.global_rotations(coordinates[rows])
    start, pole, end = points[:, [parent, upper, lower]].transpose(1, 0, 2)
    target = goal[rows]
    bend = _solve_knee(start, pole, end, target,
                       *np.linalg.norm(rig.offsets[[upper, lower]], axis=1),
                       rig.names[upper].split("_")[0])
    first = _shortest_rotations(bend - start, pole - start) @ world[upper]
    second = _shortest_rotations(target - bend, end - pole) @ world[lower]
    for joint, parent_frame, frame in ((upper, world[parent], first),
                                       (lower, first, second),
                                       (terminal, second, terminal_frame[rows])):
        slot = rig.slots[joint]
        coordinates[rows, slot:slot+3] = Rotation.from_matrix(
            np.swapaxes(parent_frame, -1, -2) @ frame).as_rotvec()


def source_relative_training_rows(points, conditioned_target, training, *, root_index):
    """Return separate root-travel and articulation priors, not admission evidence.

    The reconstruction is a conditioned inference. Neither its blind rows
    nor their placement contribute to the fitted translation gauge.
    """
    points = np.asarray(points, dtype=float)
    target = np.asarray(conditioned_target, dtype=float)
    training = np.asarray(training, dtype=bool)
    if (points.ndim != 3 or points.shape[-1] != 3 or points.shape != target.shape
            or training.shape != (len(points),) or not training.any()
            or not 0 <= root_index < points.shape[1]):
        raise ValueError("invalid registered source-relative training geometry")
    error = points[training] - target[training]
    if not np.isfinite(error).all():
        raise ValueError("nonfinite registered source-relative training geometry")
    root = error[:, root_index]
    travel = root - root.mean(axis=0)
    articulation = np.delete(error - root[:, None], root_index, axis=1)
    return travel, articulation


def material_key_nullspace(jacobians, residuals, active_rows, *, rcond=1e-7):
    """Particular closure step and projector for each independent pose key.

    The projector allows a coupled trajectory objective to use only freedoms
    left by the active material rows. Callers must remeasure nonlinear closure
    after stepping, including inactive inequalities and native interpolation.
    """
    jacobians = np.asarray(jacobians, dtype=float)
    residuals = np.asarray(residuals, dtype=float)
    active_rows = np.asarray(active_rows, dtype=bool)
    if jacobians.ndim != 3 or jacobians.shape[:2] != residuals.shape or (
            active_rows.shape != residuals.shape):
        raise ValueError("material key row layout mismatch")
    if not 0. < rcond < 1. or not (np.isfinite(jacobians).all() and np.isfinite(residuals).all()):
        raise ValueError("invalid material key linearization")
    width = jacobians.shape[-1]
    particular = np.zeros((len(jacobians), width))
    projectors = np.broadcast_to(np.eye(width), (len(jacobians), width, width)).copy()
    for key, active in enumerate(active_rows):
        if not active.any():
            continue
        u, s, vh = np.linalg.svd(jacobians[key, active], full_matrices=False)
        keep = s > s.max(initial=0.) * rcond
        basis = vh[keep]
        particular[key] = -basis.T @ ((u[:, keep].T @ residuals[key, active]) / s[keep])
        projectors[key] -= basis.T @ basis
    return particular, projectors


def source_stationarity_signed_rows(candidate):
    """Exact proposal rows from the independently evaluated pre-render gate."""
    from .bake_and_rank import source_confirmed_support_stationarity_metrics

    report = source_confirmed_support_stationarity_metrics(
        candidate, candidate.get("sourceFootSupportEvidence"),
        pre_correction_plane=candidate.get("sourceContactSequenceCorrection"))
    rows = {}
    if report["required"]:
        rows[("coverage",)] = 1. if report["evaluated"] else -1.
    for side, details in report["sides"].items():
        for index, interval in enumerate(details["intervals"]):
            identity = (side, index, interval["startFrame"], interval["endFrame"],
                        interval["sourceJointName"], interval["evaluatedJointName"])
            # Keep unevaluated intervals identifiable without inventing motion.
            rows[(*identity, "evaluated")] = 1. if interval["evaluated"] else 0.
            for name, margin in interval.get("stationarityMarginsBodyRatio", {}).items():
                rows[(*identity, name)] = margin
            floor = interval.get("floorErrorBodyRatio")
            if floor is not None:
                rows[(*identity, "floor")] = .06 - floor
        for group in details["anchorGroups"]:
            rows[(side, group["jointName"], group["anchorGroupId"],
                  group["airborneEpoch"], "anchorSpread")] = group["marginBodyRatio"]
    return rows


def _source_stationarity_evaluator():
    """Share canonical source rows across both clocks for one candidate."""
    identities = None
    evaluated_candidate, values = None, None

    def evaluate(candidate):
        nonlocal identities, evaluated_candidate, values
        if candidate is evaluated_candidate:
            return values
        support = source_stationarity_signed_rows(candidate)
        if identities is None:
            identities = tuple(support)
        elif tuple(support) != identities:
            raise ValueError("projected trial changed source stationarity row identity")
        evaluated_candidate = candidate
        values = np.asarray(list(support.values()), dtype=float)
        return values

    return evaluate


def source_clock_times(source_times, cursors, *, wrap_interval=None):
    """Map fractional playback cursors to measured source time.

    The unobserved last-to-first interval must be supplied by the playback
    contract; never infer it by resampling the observed source timestamps.
    """
    times = np.asarray(source_times, dtype=float)
    cursors = np.asarray(cursors, dtype=float)
    if (times.ndim != 1 or len(times) < 2 or not np.isfinite(times).all()
            or np.any(np.diff(times) <= 0.) or not np.isfinite(cursors).all()):
        raise ValueError("invalid source clock or playback cursors")
    if wrap_interval is None:
        if np.any((cursors < 0.) | (cursors > len(times)-1)):
            raise ValueError("nonloop cursor outside source clock")
        return np.interp(cursors, np.arange(len(times)), times)
    if not np.isfinite(wrap_interval) or wrap_interval <= 0.:
        raise ValueError("invalid playback wrap interval")
    end = times[-1] + wrap_interval
    return (np.interp(cursors % len(times), np.arange(len(times)+1), np.r_[times, end])
            + np.floor(cursors / len(times)) * (end-times[0]))


def projected_restoration_step(chart, initial, directions, measure, holdout, *,
                               include_source_stationarity=False, serialize_phase=True):
    """Model signed margins with directional secants and bounded exact replays.

    Directions are physical control increments; the box bounds the sum of
    their absolute coefficients. The common slack diagnoses incompatible or
    locally immovable rows. It is not an acceptance waiver. Holdout rows
    are evaluated on the seed and exact proposals, never on derivative probes.
    """
    if include_source_stationarity:
        # Source qualification uses the canonical key/exposure lineage, not
        # either collocation grid. Keep the same rows on both exact replays.
        stationarity = _source_stationarity_evaluator()

        def append_stationarity(evaluate):
            return lambda candidate: np.concatenate((evaluate(candidate), stationarity(candidate)))

        measure = append_stationarity(measure)
        holdout = append_stationarity(holdout)

    def replay(controls):
        return json.loads(json.dumps(chart.materialize(
            controls, close_contacts=True, serialize_phase=serialize_phase), allow_nan=False))

    def rows(evaluate, candidate, shape=None):
        margins = np.asarray(evaluate(candidate), dtype=float)
        if (margins.ndim != 1 or not margins.size or not np.isfinite(margins).all()
                or (shape is not None and margins.shape != shape)):
            raise ValueError("projected margins must be finite and retain row identity")
        return margins

    started = perf_counter()
    seed = replay(initial)
    baseline = rows(measure, seed)
    validation = rows(holdout, seed)
    branch = getattr(chart, "projection_branch", None)
    seed_branch = branch(seed) if branch is not None else None
    branch_crossings = 0

    def replay_on_chart(controls):
        nonlocal branch_crossings
        candidate = replay(controls)
        if branch is not None and branch(candidate) != seed_branch:
            branch_crossings += 1
            raise ValueError("projected trial crossed the seed's mirror branch")
        return candidate

    columns = []
    for direction in directions:
        for probe_size in (.125, .015625):
            try:
                positive = replay_on_chart(initial + probe_size * direction)
                negative = replay_on_chart(initial - probe_size * direction)
            except ValueError:
                continue
            # A central difference hides adverse even responses.
            fit_positive = rows(measure, positive, baseline.shape)
            fit_negative = rows(measure, negative, baseline.shape)
            columns.append(((fit_positive - baseline) / probe_size,
                            (fit_negative - baseline) / probe_size, direction))
            break
    report = dict(directions=len(columns), worstBefore=float(baseline.min()),
                  holdoutBefore=float(validation.min()), seedMirrorBranch=seed_branch,
                  probeMirrorBranchCrossings=branch_crossings,
                  worstRowBefore=int(baseline.argmin()),
                  holdoutWorstRowBefore=int(validation.argmin()),
                  probeSeconds=perf_counter() - started)
    if not columns:
        return seed, report
    # Protect every row already feasible. Restore failed rows without making
    # any of them worse, while minimizing the maximum remaining violation.
    gains = np.column_stack([column[0] for column in columns]
                            + [column[1] for column in columns])
    ones = np.ones(len(baseline))
    constraints = np.vstack((
        np.column_stack((-gains, np.zeros_like(ones))),
        np.column_stack((-gains, -ones)),
        np.r_[np.ones(gains.shape[1]), 0.],
    ))
    lp_started = perf_counter()
    fit = linprog(np.r_[np.full(gains.shape[1], 1e-6), 1.],
                  A_ub=constraints, b_ub=np.r_[np.maximum(baseline, 0), baseline, 1.],
                  bounds=(0, None), method="highs")
    immovable = np.flatnonzero((baseline < 0) & (np.max(np.abs(gains), axis=1) < 1e-8))
    report.update(linearStatus=fit.message, immovableFailedRows=len(immovable),
                  firstImmovableRows=immovable[:32].tolist(),
                  worstRowMaxDirectionalGain=float(np.max(gains[baseline.argmin()])),
                  linearSolveSeconds=perf_counter() - lp_started)
    if not fit.success:
        return seed, report
    protection_duals = np.asarray(fit.ineqlin.marginals[:len(baseline)])
    blocking = np.flatnonzero(protection_duals < -1e-8)
    ranked = blocking[np.argsort(protection_duals[blocking], kind="stable")]
    report["bindingProtectionRows"] = ranked[:16].tolist()
    report["predictedWorstViolation"] = float(fit.x[-1])
    signed_weights = fit.x[:-1]
    predicted_gain = gains @ signed_weights
    coefficients = fit.x[:len(columns)] - fit.x[len(columns):-1]
    if not np.any(coefficients):
        return seed, report
    step = sum(value * column[2] for value, column
               in zip(coefficients, columns, strict=True))
    report["trials"] = trials = []
    tolerance = 1e-7
    for scale in (1., .125, .015625):
        trial_started = perf_counter()
        trial = {"scale": scale}
        trials.append(trial)
        try:
            candidate = replay_on_chart(initial + scale * step)
            after = rows(measure, candidate, baseline.shape)
            held = rows(holdout, candidate, validation.shape)
        except ValueError as exc:
            trial["proposalError"] = str(exc)
            trial["seconds"] = perf_counter() - trial_started
            continue
        margins = dict(worstAfter=float(after.min()), holdoutAfter=float(held.min()))
        trial.update(margins, worstRow=int(after.argmin()), holdoutWorstRow=int(held.argmin()),
                     seconds=perf_counter() - trial_started)
        fit_slack = after - np.minimum(baseline, 0)
        holdout_slack = held - np.minimum(validation, 0)
        # A floating-point allowance for an already failed row must not
        # convert any passing row into a failure at the admission boundary.
        fit_crossings = np.flatnonzero((baseline >= 0.) & (after < 0.))
        held_crossings = np.flatnonzero((validation >= 0.) & (held < 0.))
        if fit_crossings.size or held_crossings.size:
            trial["newFailedRows"] = fit_crossings.tolist()
            trial["newFailedHoldoutRows"] = held_crossings.tolist()
        if fit_slack.min() < -tolerance:
            row = int(fit_slack.argmin())
            trial.update(worstProtectionRow=row, protectionSlack=float(fit_slack[row]),
                         predictedProtectionSlack=float(
                             max(baseline[row], 0.) + scale * predicted_gain[row]))
        if holdout_slack.min() < -tolerance:
            row = int(holdout_slack.argmin())
            trial.update(holdoutWorstProtectionRow=row,
                         holdoutProtectionSlack=float(holdout_slack[row]))
        trial["mirrorBranch"] = seed_branch
        report.update(margins)
        if (after.min() > baseline.min() + tolerance
                and not (fit_crossings.size or held_crossings.size)
                and fit_slack.min() >= -tolerance
                and holdout_slack.min() >= -tolerance):
            report["restoredStep"] = True
            return candidate, report
    return seed, report
