"""State layout for a trajectory coupled to one inferred finite support."""

from copy import deepcopy

import numpy as np
from scipy.spatial.transform import Rotation

from exercise_motion_pkg.fitting.contacts.inferred_playback import inferred_finite_body_support_residuals
from exercise_motion_pkg.fitting.contacts.inferred_support import (
    inferred_support_coverage_margin, inferred_support_fit_contract,
)


def native_torso_support_coordinate_dependencies(rig):
    """Conservative FixedRig coordinate mask for the native torso shell.

    Include socket-clamp siblings and the dimensions validated while building
    the fixed material binding. Contact-foot IK changes only knee/ankle/foot
    positions; final reachability remains an independent playback constraint.
    """
    from exercise_motion_pkg.fitting.anatomy.fixed_rig import FixedRig

    if not isinstance(rig, FixedRig):
        raise ValueError('torso dependency mask requires FixedRig')
    required = ('pelvis', 'neck', 'left_hip', 'right_hip',
                'left_shoulder', 'right_shoulder', 'left_elbow', 'right_elbow',
                'left_knee', 'right_knee')
    if not all(name in rig.names for name in required):
        raise ValueError('torso dependency mask requires complete material bindings')
    dependencies = required + ('spine1', 'spine2', 'spine3',
                               'left_collar', 'right_collar', 'head')
    rows = np.concatenate([np.arange(3 * rig.names.index(name), 3 * rig.names.index(name) + 3)
                           for name in dependencies if name in rig.names])
    return np.tile(np.any(rig.dependencies[rows], axis=0), len(rig.initial))


def sampled_support_activation(weights, cursors, *, cyclic):
    """Relaxed support on the playback clock and its exact timing Jacobian.

    At binary weights, fractional samples are active only when both enclosing
    keys are active, matching the inferred-geometry verifier. The product at
    fractional samples is only a smooth optimization relaxation, not proof
    that contact occurred or that a fractional solution can be admitted.
    """
    from scipy.sparse import coo_matrix

    weights = np.asarray(weights, dtype=float)
    cursors = np.asarray(cursors, dtype=float)
    count = len(weights) if weights.ndim == 1 else 0
    if (count < 2 or not np.isfinite(weights).all() or np.any(weights < 0.)
            or np.any(weights > 1.) or cursors.ndim != 1 or not np.isfinite(cursors).all()
            or np.any(cursors < 0.)
            or np.any(cursors >= count if cyclic else cursors > count - 1)):
        raise ValueError('inferred support playback clock or weights are invalid')
    nearest = np.rint(cursors).astype(int)
    exact = np.isclose(cursors, nearest, atol=1e-9, rtol=0.)
    first = np.floor(cursors).astype(int)
    first[exact] = nearest[exact] % count if cyclic else nearest[exact]
    last = (first + 1) % count if cyclic else np.minimum(first + 1, count - 1)
    activation = weights[first] * weights[last]
    activation[exact] = weights[first[exact]]
    rows = np.arange(len(cursors))
    fractional = ~exact
    jacobian = coo_matrix((
        np.r_[np.ones(exact.sum()), weights[last[fractional]], weights[first[fractional]]],
        (np.r_[rows[exact], rows[fractional], rows[fractional]],
         np.r_[first[exact], first[fractional], last[fractional]])),
        shape=(len(cursors), count)).tocsr()
    return activation, jacobian


class CoupledSupportState:
    """Pack rig coordinates, one finite surface and bounded contact weights.

    This layout owns no acceptance decision. The source audit and unchanged
    geometry, physical and playback checks remain separate authorities.
    """

    def __init__(self, payload, *, source_audit, fit_contract, coordinate_width,
                 material_anchors=(), material_anchor_limit=0.):
        if not isinstance(fit_contract, dict):
            raise ValueError('inferred support fit contract is missing')
        expected = inferred_support_fit_contract(
            payload, source_audit=source_audit, requirement=fit_contract.get('requirement'))
        if expected != fit_contract:
            raise ValueError('inferred support fit contract does not match source authority')
        if type(coordinate_width) is not int or coordinate_width < 1:
            raise ValueError('rig coordinate width must be a positive integer')
        self._contract = deepcopy(expected)
        self.frame_count = expected['fitFrameCount']
        self.coordinate_width = coordinate_width
        self._joint_names = tuple(payload.get('jointNames') or ())
        self._source_torso_binding = None
        frames = payload.get('frames') or []
        if (self._joint_names and len(frames) == self.frame_count
                and all(isinstance(frame, dict) and isinstance(frame.get('sourceJoints'), dict)
                        for frame in frames)):
            from exercise_motion_pkg.render_geometry import native_torso_material_binding
            try:
                source_points = np.asarray([
                    [frame['sourceJoints'][name] for name in self._joint_names]
                    for frame in payload['frames']], dtype=float)
                self._source_torso_binding = native_torso_material_binding(
                    source_points, list(self._joint_names))
            except (KeyError, TypeError, ValueError):
                # The state can still represent other surfaces, but native
                # torso residuals cannot use a candidate-derived binding.
                self._source_torso_binding = None
        self.pose_size = self.frame_count * coordinate_width
        self.surface_size = 8  # center (3), orientation rotvec (3), half extents (2)
        self.timing_start = self.pose_size + self.surface_size
        self.timing_end = self.timing_start + self.frame_count
        self._material_anchors = deepcopy(list(material_anchors))
        self.material_anchor_limit = float(material_anchor_limit)
        if (not np.isfinite(self.material_anchor_limit) or self.material_anchor_limit < 0.
                or self._material_anchors and self.material_anchor_limit <= 0.):
            raise ValueError('inferred material-anchor bounds are invalid')
        identities = set()
        for item in self._material_anchors:
            if not isinstance(item, dict) or item.get('side') not in ('left', 'right'):
                raise ValueError('inferred material-anchor authority is invalid')
            identity = (item['side'], item.get('anchorId'))
            normal = np.asarray(item.get('surfaceNormal'), dtype=float)
            target = np.asarray(item.get('targetWorld'), dtype=float)
            if (not isinstance(identity[1], str) or not identity[1] or identity in identities
                    or item.get('worldXyzObserved') is not False
                    or normal.shape != (3,) or target.shape != (3,)
                    or not np.isfinite(normal).all() or not np.isfinite(target).all()
                    or not np.isclose(np.linalg.norm(normal), 1., atol=1e-6)):
                raise ValueError('inferred material-anchor authority is invalid')
            identities.add(identity)
        self.size = self.timing_end + 2 * len(self._material_anchors)

    @property
    def contract(self):
        return deepcopy(self._contract)

    @property
    def material_anchors(self):
        return deepcopy(self._material_anchors)

    @property
    def source_torso_binding(self):
        if self._source_torso_binding is None:
            raise ValueError('source-bound native torso binding is unavailable')
        return deepcopy(self._source_torso_binding)

    def bounds(self):
        lower = np.full(self.size, -np.inf)
        upper = np.full(self.size, np.inf)
        extents = self._contract['surfaceHalfExtentBoundsMeters']
        lower[self.pose_size + 6:self.timing_start] = np.nextafter(
            extents['exclusiveMinimum'], np.inf)
        upper[self.pose_size + 6:self.timing_start] = extents['inclusiveMaximum']
        lower[self.timing_start:self.timing_end] = self._contract['activationBounds'][0]
        upper[self.timing_start:self.timing_end] = self._contract['activationBounds'][1]
        lower[self.timing_end:] = -self.material_anchor_limit
        upper[self.timing_end:] = self.material_anchor_limit
        return lower, upper

    def support_jacobian_sparsity(self, *, rig, torso_binding):
        """Return conservative dependencies for keyframe support and coverage.

        This pattern is valid only for FixedRig's frame-local decoder and a
        complete fixed native torso binding. Native body axes use three
        neighboring frames on either side; surface variables are shared.
        Subframe rows require composition with the interpolation dependency.
        """
        from scipy.sparse import lil_matrix
        from exercise_motion_pkg.fitting.anatomy.fixed_rig import FixedRig

        if (not isinstance(rig, FixedRig) or rig.width != self.coordinate_width
                or len(rig.initial) != self.frame_count
                or tuple(rig.names) != self._joint_names):
            raise ValueError('support sparsity requires the matching FixedRig')
        required = {'shoulderWidth', 'upperArmLengths', 'hipWidth', 'thighLengths'}
        if not isinstance(torso_binding, dict) or not required <= torso_binding.keys():
            raise ValueError('support sparsity requires a complete fixed torso binding')
        try:
            widths = np.asarray([torso_binding['shoulderWidth'], torso_binding['hipWidth']], float)
            arms = np.asarray(torso_binding['upperArmLengths'], float)
            thighs = np.asarray(torso_binding['thighLengths'], float)
            if (widths.shape != (2,) or arms.shape != (2,) or thighs.shape != (2,)
                    or not np.isfinite(np.r_[widths, arms, thighs]).all()
                    or np.any(widths <= .0001)):
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError('support sparsity requires a complete fixed torso binding') from None
        self._validate_torso_binding(torso_binding)
        count = self.frame_count
        pattern = lil_matrix((4 * count + 1, self.size), dtype=bool)
        for frame in range(count):
            rows = slice(4 * frame, 4 * frame + 4)
            first = max(0, frame - 3) * self.coordinate_width
            last = min(count, frame + 4) * self.coordinate_width
            pattern[rows, first:last] = True
            pattern[rows, self.pose_size:self.timing_start] = True
            # Whole-shell nonpenetration is independent of activation.
            pattern[4 * frame + 1:4 * frame + 4, self.timing_start + frame] = True
        start, end = self._contract['cycleFrameRange']
        pattern[-1, self.timing_start + start:self.timing_start + end + 1] = True
        return pattern.tocsr()

    def _validate_torso_binding(self, torso_binding):
        expected = self._source_torso_binding
        if not isinstance(torso_binding, dict) or expected is None or torso_binding.keys() != expected.keys():
            raise ValueError('source-bound native torso binding is unavailable or mismatched')
        try:
            for key, value in expected.items():
                supplied = np.asarray(torso_binding[key], dtype=float)
                reference = np.asarray(value, dtype=float)
                if (supplied.shape != reference.shape or not np.isfinite(supplied).all()
                        or not np.allclose(supplied, reference, rtol=0., atol=1e-12)):
                    raise ValueError
        except (TypeError, ValueError):
            raise ValueError('source-bound native torso binding is unavailable or mismatched') from None

    def support_residual(self, values, *, payload, source_audit, rig, torso_binding):
        """Evaluate keyframe native support and the necessary coverage prior.

        The final serialized timing, physical checks and playback still own
        admission; this relaxed numerical objective is not an approval.
        """
        if (rig.width != self.coordinate_width or len(rig.initial) != self.frame_count
                or tuple(rig.names) != self._joint_names):
            raise ValueError('support residual requires the matching rig')
        self._validate_torso_binding(torso_binding)
        coordinates, surface, activation = self.unpack(values)
        rows = inferred_finite_body_support_residuals(
            rig.decode(coordinates), rig.names, surface=surface,
            activation_weights=activation, torso_binding=torso_binding)
        margin, _ = inferred_support_coverage_margin(
            payload, activation, source_audit=source_audit, fit_contract=self.contract)
        return np.r_[rows.ravel(), max(-margin, 0.)]

    def dense_support_residual(self, values, *, payload, source_audit, rig,
                               torso_binding, cursors, cyclic, playback_sampler):
        """Evaluate support on samples supplied by the playback integration.

        The caller must independently bind ``playback_sampler`` to the actual
        ``rig_playback.sample_rig`` context and contact-track authority. This
        method cannot authenticate the callback or grant acceptance.
        """
        x = self._validate(values)
        if (rig.width != self.coordinate_width or len(rig.initial) != self.frame_count
                or tuple(rig.names) != self._joint_names):
            raise ValueError('dense support requires the matching rig')
        self._validate_torso_binding(torso_binding)
        coordinates, surface, weights = self.unpack(x)
        cursors = np.asarray(cursors, dtype=float)
        if (cursors.ndim != 1 or not np.isfinite(cursors).all()
                or len(cursors) < 2 or np.any(cursors < 0.)
                or np.any(cursors >= self.frame_count if cyclic
                          else cursors > self.frame_count - 1)):
            raise ValueError('dense support cursors are invalid')
        step = float(cursors[1] - cursors[0])
        if step <= 0.:
            raise ValueError('dense support requires a complete playback grid')
        subdivisions = round(1. / step)
        offset = float(cursors[0] * subdivisions)
        sample_count = (self.frame_count if cyclic else self.frame_count - 1) * subdivisions
        expected = (np.arange(sample_count + (not cyclic and abs(offset) < 1e-9))
                    + offset) / subdivisions if subdivisions > 0 else np.empty(0)
        if (not 0. <= offset < 1. or len(expected) != len(cursors)
                or not np.allclose(cursors, expected, rtol=0., atol=1e-9)):
            raise ValueError('dense support requires a complete playback grid')
        if not callable(playback_sampler):
            raise ValueError('dense support requires a playback sampler')
        points = np.asarray(playback_sampler(coordinates, cursors, wrap=cyclic), dtype=float)
        if (points.ndim != 3 or points.shape[0] != len(cursors)
                or points.shape[1:] != (len(self._joint_names), 3)
                or not np.isfinite(points).all()):
            raise ValueError('production playback sampler returned malformed points')
        activation, _ = sampled_support_activation(weights, cursors, cyclic=cyclic)
        # Native geometry derives its seven-frame axes from these exact
        # sampled playback points, not from interpolated keyframe axes.
        rows = inferred_finite_body_support_residuals(
            points, self._joint_names, surface=surface,
            activation_weights=activation, torso_binding=torso_binding)
        margin, _ = inferred_support_coverage_margin(
            payload, weights, source_audit=source_audit, fit_contract=self.contract)
        return np.r_[rows.ravel(), max(-margin, 0.)]

    def dense_support_jacobian(self, values, *, payload, source_audit, rig,
                               torso_binding, cursors, cyclic, playback_sampler,
                               columns, deadline=None):
        """Selected dense playback derivatives with exact timing columns.

        The requested subset is kept small by the optimizer/integration layer;
        each probe traverses the actual interpolation and contact-conditioned
        playback path. No decoded-FK surrogate or dense all-coordinate probe is
        used.
        """
        from time import monotonic
        from scipy.sparse import csc_matrix

        x = self._validate(values)
        columns = np.asarray(columns)
        if (columns.ndim != 1 or not np.issubdtype(columns.dtype, np.integer)
                or np.any(columns < 0) or np.any(columns >= self.size)
                or len(np.unique(columns)) != len(columns)):
            raise ValueError('dense support Jacobian columns are invalid')
        lower, upper = self.bounds()
        base = self.dense_support_residual(
            x, payload=payload, source_audit=source_audit, rig=rig,
            torso_binding=torso_binding, cursors=cursors, cyclic=cyclic,
            playback_sampler=playback_sampler)
        result = np.zeros((len(base), len(columns)), dtype=float)
        timing_columns = [int(column) for column in columns
                          if self.timing_start <= column < self.timing_end]
        if timing_columns:
            if deadline is not None and monotonic() >= deadline:
                raise TimeoutError('dense support Jacobian deadline exceeded')
            coordinates, surface, weights = self.unpack(x)
            points = np.asarray(playback_sampler(coordinates, cursors, wrap=cyclic), dtype=float)
            unit_rows = inferred_finite_body_support_residuals(
                points, self._joint_names, surface=surface,
                activation_weights=np.ones(len(cursors)), torso_binding=torso_binding)
            _, activation_jacobian = sampled_support_activation(weights, cursors, cyclic=cyclic)
            margin, coverage_jacobian = inferred_support_coverage_margin(
                payload, weights, source_audit=source_audit, fit_contract=self.contract)
            for output, column in enumerate(columns.astype(int)):
                if not self.timing_start <= column < self.timing_end:
                    continue
                frame = column - self.timing_start
                derivative = np.zeros_like(unit_rows)
                derivative[:, 1:] = unit_rows[:, 1:] * activation_jacobian[:, frame].toarray()
                result[:-1, output] = derivative.ravel()
                if margin < 0.:
                    result[-1, output] = -coverage_jacobian[frame]
        for output, column in enumerate(columns.astype(int)):
            if column >= self.timing_start:
                continue
            if deadline is not None and monotonic() >= deadline:
                raise TimeoutError('dense support Jacobian deadline exceeded')
            step = 1e-5 * max(1., abs(float(x[column])))
            plus, minus = x.copy(), x.copy()
            forward, backward = x[column] + step <= upper[column], x[column] - step >= lower[column]
            if not forward and not backward:
                raise ValueError('dense support variable has no differentiable room')
            if forward:
                plus[column] += step
                high = self.dense_support_residual(
                    plus, payload=payload, source_audit=source_audit, rig=rig,
                    torso_binding=torso_binding, cursors=cursors, cyclic=cyclic,
                    playback_sampler=playback_sampler)
            if backward:
                minus[column] -= step
                low = self.dense_support_residual(
                    minus, payload=payload, source_audit=source_audit, rig=rig,
                    torso_binding=torso_binding, cursors=cursors, cyclic=cyclic,
                    playback_sampler=playback_sampler)
            result[:, output] = ((high - low) / (2. * step) if forward and backward
                                 else (high - base) / step if forward
                                 else (base - low) / step)
        return csc_matrix(result)

    def support_jacobian(self, values, *, payload, source_audit, rig, torso_binding,
                         columns=None, deadline=None):
        """Keyframe support Jacobian; selected columns are returned in order.

        Pose columns with non-overlapping seven-frame dependencies are probed
        together. Surface columns are probed separately; timing columns and
        the coverage hinge use exact derivatives. At the coverage hinge's
        kink the feasible-side zero subgradient is used. Interpolated playback
        rows require their own interpolation derivatives and final checks.
        """
        from time import monotonic
        from scipy.sparse import lil_matrix

        x = self._validate(values)
        pattern = self.support_jacobian_sparsity(rig=rig, torso_binding=torso_binding).tocsc()
        if columns is None:
            columns = np.arange(self.size, dtype=int)
        else:
            columns = np.asarray(columns)
            if (columns.ndim != 1 or not np.issubdtype(columns.dtype, np.integer)
                    or np.any(columns < 0) or np.any(columns >= self.size)
                    or len(np.unique(columns)) != len(columns)):
                raise ValueError('support Jacobian columns are invalid')
            columns = columns.astype(int)
        result = lil_matrix((4 * self.frame_count + 1, len(columns)), dtype=float)
        output_column = {int(column): index for index, column in enumerate(columns)}
        lower, upper = self.bounds()
        base = self.support_residual(
            x, payload=payload, source_audit=source_audit, rig=rig, torso_binding=torso_binding)

        def check_deadline():
            if deadline is not None and monotonic() >= deadline:
                raise TimeoutError('support Jacobian deadline exceeded')

        groups = {}
        for column in columns:
            if column < self.pose_size:
                frame, component = divmod(int(column), self.coordinate_width)
                groups.setdefault((component, frame % 7), []).append(int(column))
            elif column < self.timing_start:
                groups[('surface', int(column))] = [int(column)]
        for group in groups.values():
            check_deadline()
            plus, minus = x.copy(), x.copy()
            steps, directions = {}, {}
            for column in group:
                step = 1e-5 * max(1., abs(float(x[column])))
                forward = x[column] + step <= upper[column]
                backward = x[column] - step >= lower[column]
                if not forward and not backward:
                    raise ValueError('support Jacobian variable has no differentiable room')
                steps[column], directions[column] = step, (forward, backward)
                if forward:
                    plus[column] += step
                if backward:
                    minus[column] -= step
            forward_rows = self.support_residual(
                plus, payload=payload, source_audit=source_audit, rig=rig, torso_binding=torso_binding)
            backward_rows = self.support_residual(
                minus, payload=payload, source_audit=source_audit, rig=rig, torso_binding=torso_binding)
            for column in group:
                indexes = pattern.indices[pattern.indptr[column]:pattern.indptr[column + 1]]
                forward, backward = directions[column]
                if forward and backward:
                    derivative = (forward_rows[indexes] - backward_rows[indexes]) / (2. * steps[column])
                elif forward:
                    derivative = (forward_rows[indexes] - base[indexes]) / steps[column]
                else:
                    derivative = (base[indexes] - backward_rows[indexes]) / steps[column]
                result[indexes, output_column[column]] = derivative.reshape(-1, 1)

        timing_columns = [int(column) for column in columns
                          if self.timing_start <= column < self.timing_end]
        if timing_columns:
            check_deadline()
            coordinates, surface, activation = self.unpack(x)
            unit_rows = inferred_finite_body_support_residuals(
                rig.decode(coordinates), rig.names, surface=surface,
                activation_weights=np.ones(self.frame_count), torso_binding=torso_binding)
            margin, coverage_jacobian = inferred_support_coverage_margin(
                payload, activation, source_audit=source_audit, fit_contract=self.contract)
            for column in timing_columns:
                frame = column - self.timing_start
                index = output_column[column]
                result[4 * frame + 1:4 * frame + 4, index] = unit_rows[frame, 1:].reshape(-1, 1)
                if margin < 0.:
                    result[-1, index] = -coverage_jacobian[frame]
        return result.tocsr()

    def pack(self, coordinates, surface, activation_weights):
        coordinates = np.asarray(coordinates, dtype=float)
        center = np.asarray(surface.get('center'), dtype=float)
        normal = np.asarray(surface.get('normal'), dtype=float)
        axis = np.asarray(surface.get('axisU'), dtype=float)
        extents = np.asarray(surface.get('halfExtents'), dtype=float)
        weights = np.asarray(activation_weights, dtype=float)
        if (coordinates.shape != (self.frame_count, self.coordinate_width)
                or center.shape != (3,) or normal.shape != (3,) or axis.shape != (3,)
                or extents.shape != (2,) or weights.shape != (self.frame_count,)
                or not all(np.isfinite(value).all() for value in
                           (coordinates, center, normal, axis, extents, weights))
                or abs(np.linalg.norm(normal) - 1.) > 1e-5
                or abs(np.linalg.norm(axis) - 1.) > 1e-5
                or abs(float(normal @ axis)) > 1e-5):
            raise ValueError('coupled rig, surface or timing state is malformed')
        orientation = Rotation.from_matrix(
            np.column_stack((axis, normal, np.cross(axis, normal)))).as_rotvec()
        values = np.r_[coordinates.ravel(), center, orientation, extents, weights,
                       np.zeros(2 * len(self._material_anchors))]
        self._validate(values)
        return values

    def _validate(self, values):
        values = np.asarray(values, dtype=float)
        if values.shape != (self.size,) or not np.isfinite(values).all():
            raise ValueError('coupled optimization state has invalid dimensions or values')
        lower, upper = self.bounds()
        if np.any(values < lower) or np.any(values > upper):
            raise ValueError('coupled optimization state is outside its bounds')
        return values

    def unpack(self, values):
        values = self._validate(values)
        orientation = Rotation.from_rotvec(values[self.pose_size + 3:self.pose_size + 6])
        surface = {
            'center': values[self.pose_size:self.pose_size + 3].copy(),
            'normal': orientation.apply([0., 1., 0.]),
            'axisU': orientation.apply([1., 0., 0.]),
            'halfExtents': values[self.pose_size + 6:self.timing_start].copy(),
        }
        return (values[:self.pose_size].reshape(self.frame_count, self.coordinate_width).copy(),
                surface, values[self.timing_start:self.timing_end].copy())

    def replace_coordinates(self, values, coordinates):
        """Retain the solved surface and timing when a pose-only stage changes pose."""
        state = self._validate(values).copy()
        coordinates = np.asarray(coordinates, dtype=float)
        if (coordinates.shape != (self.frame_count, self.coordinate_width)
                or not np.isfinite(coordinates).all()):
            raise ValueError('replacement rig coordinates are malformed')
        state[:self.pose_size] = coordinates.ravel()
        return state

    def material_targets(self, values):
        """Return bounded inferred displacements tangent to each fixed plane."""
        state = self._validate(values)
        displacements = state[self.timing_end:].reshape(-1, 2)
        result = []
        for item, delta in zip(self._material_anchors, displacements):
            normal = np.asarray(item['surfaceNormal'], dtype=float)
            reference = np.eye(3)[np.argmin(np.abs(normal))]
            first = np.cross(normal, reference)
            first /= np.linalg.norm(first)
            second = np.cross(normal, first)
            result.append({**item, 'targetWorld': (
                np.asarray(item['targetWorld'], dtype=float)
                + first * delta[0] + second * delta[1]).tolist()})
        return result

    def rotate_inferred_scene(self, values, rig, angle):
        """Rotate pose, inferred support and inferred sole targets as one state.

        This proposal does not authorize moving observed world anchors; the
        caller must establish that all other world-position authorities permit
        the transform and must validate the complete resulting candidate.
        """
        state = self._validate(values).copy()
        angle = float(angle)
        if not np.isfinite(angle) or not self._material_anchors or rig.root not in rig.slots:
            raise ValueError('inferred scene rotation is unavailable')
        targets = self.material_targets(state)
        normal = np.asarray(targets[0]['surfaceNormal'], dtype=float)
        if any(not np.allclose(item['surfaceNormal'], normal, rtol=0., atol=1e-8)
               or item.get('worldXyzObserved') is not False for item in targets):
            raise ValueError('inferred scene rotation requires a common unobserved support plane')
        pivot = np.mean([item['targetWorld'] for item in targets], axis=0)
        rotation = Rotation.from_rotvec(normal * angle)
        coordinates = state[:self.pose_size].reshape(self.frame_count, self.coordinate_width)
        coordinates[:, :3] = pivot + rotation.apply(coordinates[:, :3] - pivot)
        slot = rig.slots[rig.root]
        coordinates[:, slot:slot + 3] = (
            rotation * Rotation.from_rotvec(coordinates[:, slot:slot + 3])).as_rotvec()
        state[self.pose_size:self.pose_size + 3] = (
            pivot + rotation.apply(state[self.pose_size:self.pose_size + 3] - pivot))
        state[self.pose_size + 3:self.pose_size + 6] = (
            rotation * Rotation.from_rotvec(state[self.pose_size + 3:self.pose_size + 6])).as_rotvec()
        for index, (anchor, target) in enumerate(zip(self._material_anchors, targets)):
            reference = np.eye(3)[np.argmin(np.abs(normal))]
            first = np.cross(normal, reference)
            first /= np.linalg.norm(first)
            second = np.cross(normal, first)
            moved = pivot + rotation.apply(np.asarray(target['targetWorld']) - pivot)
            delta = moved - np.asarray(anchor['targetWorld'])
            if abs(float(delta @ normal)) > 1e-8:
                raise ValueError('rotated inferred target leaves its support plane')
            state[self.timing_end + 2 * index:self.timing_end + 2 * index + 2] = (
                delta @ first, delta @ second)
        return self._validate(state)

    def serialize_hypothesis(self, values, *, payload, source_audit, rig):
        """Bind a binary inferred support to this pose and verify its geometry.

        A caller may retain a rejected hypothesis for diagnosis, but only a
        passing verification can contribute to candidate admission.
        """
        from exercise_motion_pkg.fitting.contacts.inferred_support import inferred_support_candidate_identity
        from exercise_motion_pkg.fitting.contacts.inferred_playback import verify_inferred_support_geometry

        if (rig.width != self.coordinate_width or len(rig.initial) != self.frame_count
                or tuple(rig.names) != self._joint_names):
            raise ValueError('support serialization requires the matching rig')
        coordinates, surface, activation = self.unpack(values)
        if np.any((activation != 0.) & (activation != 1.)):
            raise ValueError('serialized inferred support timing must be binary')
        region, side, source_surface = self._contract['requirement']
        if region != 'upper_back' or 'pelvis' not in self._joint_names:
            raise ValueError('unsupported native body support serialization')
        points = rig.decode(coordinates)
        identity = inferred_support_candidate_identity(payload, points, rig.names)
        normal, axis = surface['normal'], surface['axisU']
        transverse = np.cross(normal, axis)
        center, extents = surface['center'], surface['halfExtents']
        polygon = [center - axis * extents[0] - transverse * extents[1],
                   center + axis * extents[0] - transverse * extents[1],
                   center + axis * extents[0] + transverse * extents[1],
                   center - axis * extents[0] + transverse * extents[1]]
        hypothesis = {
            'kind': 'inferred_support_geometry_hypothesis', 'schemaVersion': 1,
            'status': 'authorized_inference', 'identity': identity,
            'surfaces': [{
                'surfaceId': source_surface,
                'bodyRegion': {'name': region, 'side': side},
                'sourceSurface': source_surface,
                'normal': normal.tolist(), 'planeOffsetMeters': float(center @ normal),
                'polygonMeters': np.asarray(polygon).tolist(),
                'activationWeights': activation.tolist(),
                'contactPoints': [{'jointName': 'pelvis',
                                   'activeFrameIndices': np.flatnonzero(activation).tolist()}],
            }],
        }
        verification = verify_inferred_support_geometry(
            payload, points, rig.names, hypothesis, candidate_identity=identity,
            source_audit=source_audit)
        return hypothesis, verification
