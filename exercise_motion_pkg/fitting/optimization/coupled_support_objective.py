"""Couple the production pose objective to an inferred finite support."""

import numpy as np
from scipy.sparse import csr_matrix, hstack, vstack


def coupled_pose_component_blocks(rig, *, prioritize_feet=False):
    """Keep shared root motion and bilateral joint pairs in each pose block."""
    root = rig.root
    root_components = list(range(3))
    if root in rig.slots:
        root_components.extend(range(rig.slots[root], rig.slots[root] + 3))
    active_by_name = {rig.names[joint]: joint for joint in rig.active if joint != root}
    visited, groups = set(), []
    for joint in rig.active:
        if joint == root or joint in visited:
            continue
        name = rig.names[joint]
        if name.startswith('left_'):
            other_name = 'right_' + name[5:]
        elif name.startswith('right_'):
            other_name = 'left_' + name[6:]
        else:
            other_name = None
        members = [joint]
        if other_name in active_by_name and active_by_name[other_name] not in visited:
            members.append(active_by_name[other_name])
        visited.update(members)
        names = [rig.names[item] for item in members]
        components = list(root_components)
        for item in members:
            components.extend(range(rig.slots[item], rig.slots[item] + 3))
        priority = int(not (prioritize_feet and any(
            name.endswith(('_foot', '_ankle')) for name in names)))
        groups.append((priority, names, components))
    groups.sort(key=lambda group: group[0])
    blocks = [(names, components) for _, names, components in groups]
    if prioritize_feet:
        # A supported torso and both planted feet share their ancestor chains.
        # Move those chains in the same trial before refining individual pairs.
        chain_joints = set()
        for name in ('left_foot', 'right_foot', 'neck', 'left_shoulder', 'right_shoulder'):
            if name not in rig.names:
                continue
            joint = rig.names.index(name)
            while joint >= 0:
                chain_joints.add(joint)
                joint = rig.parents[joint]
        members = [joint for joint in rig.active if joint in chain_joints and joint != root]
        components = list(root_components)
        for joint in members:
            components.extend(range(rig.slots[joint], rig.slots[joint] + 3))
        if members:
            blocks.insert(0, ([rig.names[joint] for joint in members], components))
    return blocks or [([], root_components)]


class CoupledSupportObjective:
    """Reduced pose directions plus a surface and bounded contact timing.

    One inferred contact frame is fixed on for this candidate; callers may
    consider other anchors. This is not a source observation or acceptance.
    """

    def __init__(self, *, layout, initial_state, pose_basis, anchor_frame,
                 payload, source_audit, rig, pose_residual, pose_jacobian,
                 playback_sampler, cursors, cyclic, support_weight, deadline=None,
                 pose_support_mask=None, activation_preference_meters=0.,
                 bind_state=None):
        self.layout = layout
        self.initial_state = layout._validate(initial_state).copy()
        self.pose_basis = np.asarray(pose_basis, dtype=float)
        if (self.pose_basis.ndim != 2 or self.pose_basis.shape[0] != layout.pose_size
                or not self.pose_basis.shape[1] or not np.isfinite(self.pose_basis).all()):
            raise ValueError('coupled pose basis is malformed')
        start, end = layout.contract['cycleFrameRange']
        if type(anchor_frame) is not int or not start <= anchor_frame <= end:
            raise ValueError('inferred support anchor is outside the verified cycle')
        self.anchor_column = layout.timing_start + anchor_frame
        if self.initial_state[self.anchor_column] != 1.:
            raise ValueError('inferred support anchor must be fully active')
        if not callable(pose_residual) or not callable(pose_jacobian) or not callable(playback_sampler):
            raise ValueError('coupled objective requires production callbacks')
        self.payload, self.source_audit, self.rig = payload, source_audit, rig
        self.pose_residual, self.pose_jacobian = pose_residual, pose_jacobian
        if bind_state is not None and not callable(bind_state):
            raise ValueError('coupled material state binding is invalid')
        if layout.material_anchors and bind_state is None:
            raise ValueError('inferred material anchors require a state binding')
        self.bind_state = bind_state
        self.playback_sampler, self.cursors, self.cyclic = playback_sampler, np.asarray(cursors), cyclic
        self.weight = float(support_weight)
        if not np.isfinite(self.weight) or self.weight <= 0.:
            raise ValueError('support objective weight must be positive')
        self.deadline = deadline
        self.activation_preference_meters = float(activation_preference_meters)
        if not np.isfinite(self.activation_preference_meters) or self.activation_preference_meters < 0.:
            raise ValueError('inferred support activation preference is invalid')
        self.pose_support_mask = None if pose_support_mask is None else np.asarray(pose_support_mask)
        if (self.pose_support_mask is not None
                and (self.pose_support_mask.dtype != bool
                     or self.pose_support_mask.shape != (layout.pose_size,))):
            raise ValueError('torso support coordinate mask is malformed')
        self.latent_columns = np.asarray([column for column in range(layout.pose_size, layout.size)
                                          if column != self.anchor_column], dtype=int)
        self.pose_columns = self.pose_basis.shape[1]
        self.size = self.pose_columns + len(self.latent_columns)
        self.initial = np.r_[np.zeros(self.pose_columns), self.initial_state[self.latent_columns]]
        self.last_residual_variables = None
        self.last_residual_cost = None
        self.last_jacobian_state = None
        self.last_jacobian_cost = None
        lower, upper = layout.bounds()
        self.bounds = (np.r_[np.full(self.pose_columns, -np.inf), lower[self.latent_columns]],
                       np.r_[np.full(self.pose_columns, np.inf), upper[self.latent_columns]])

    def state(self, variables):
        variables = np.asarray(variables, dtype=float)
        if (variables.shape != (self.size,) or not np.isfinite(variables).all()
                or np.any(variables < self.bounds[0]) or np.any(variables > self.bounds[1])):
            raise ValueError('coupled optimizer variables are malformed or out of bounds')
        state = self.initial_state.copy()
        state[:self.layout.pose_size] += self.pose_basis @ variables[:self.pose_columns]
        state[self.latent_columns] = variables[self.pose_columns:]
        return self.layout._validate(state)

    def support_rows(self, state, *, key_rows=None, dense_rows=None):
        if self.bind_state is not None:
            self.bind_state(state)
        options = dict(payload=self.payload, source_audit=self.source_audit,
                       rig=self.rig, torso_binding=self.layout.source_torso_binding)
        if key_rows is None:
            key = self.layout.support_residual(state, **options)
        else:
            from exercise_motion_pkg.fitting.contacts.inferred_support import inferred_support_coverage_margin
            key_arr = np.asarray(key_rows, dtype=float)
            if key_arr.shape != (self.layout.frame_count, 4) or not np.isfinite(key_arr).all():
                raise ValueError('reused key support rows are malformed')
            _, _, activation = self.layout.unpack(state)
            margin, _ = inferred_support_coverage_margin(
                self.payload, activation, source_audit=self.source_audit,
                fit_contract=self.layout.contract)
            key = np.r_[key_arr.ravel(), max(-margin, 0.)]
        if dense_rows is None:
            dense = self.layout.dense_support_residual(
                state, **options, cursors=self.cursors, cyclic=self.cyclic,
                playback_sampler=self.playback_sampler)[:-1]
        else:
            dense = np.asarray(dense_rows, dtype=float)
            if dense.shape != (len(self.cursors), 4) or not np.isfinite(dense).all():
                raise ValueError('reused dense support rows are malformed')
            dense = dense.ravel()
        start, end = self.layout.contract['cycleFrameRange']
        weights = state[self.layout.timing_start + start:self.layout.timing_start + end + 1]
        preference = self.activation_preference_meters * (1. - weights)
        return np.r_[key, dense, preference]  # coverage is shared, not a second prior

    def residual(self, variables):
        state = self.state(variables)
        if self.bind_state is not None:
            self.bind_state(state)
        pose = state[:self.layout.pose_size]
        rows = np.r_[np.asarray(self.pose_residual(pose), dtype=float).reshape(-1),
                     self.weight * self.support_rows(state)]
        self.last_residual_variables = np.asarray(variables, dtype=float).copy()
        self.last_residual_cost = .5 * float(rows @ rows)
        return rows

    def jacobian(self, variables):
        from time import monotonic
        from scipy.sparse import lil_matrix

        state = self.state(variables)
        if self.bind_state is not None:
            self.bind_state(state)
        # SciPy calls the supplied Jacobian at its initial and accepted
        # iterates, after evaluating the residual at that exact point.
        if (self.last_residual_variables is not None
                and np.array_equal(self.last_residual_variables, np.asarray(variables))):
            self.last_jacobian_state = state.copy()
            self.last_jacobian_cost = self.last_residual_cost
        pose = state[:self.layout.pose_size]
        # When the reduced pose basis has far fewer columns than the full rig
        # (e.g. 42 vs 4,599), probing pose_residual directly along pose_basis
        # avoids building the huge full-rig Jacobian only to project it down.
        if self.pose_columns <= 128 and self.pose_columns * 8 < self.layout.pose_size:
            base_pose = np.asarray(self.pose_residual(pose), dtype=float).reshape(-1)
            pose_cols = []
            for direction in self.pose_basis.T:
                if self.deadline is not None and monotonic() >= self.deadline:
                    raise TimeoutError('coupled pose directional Jacobian deadline exceeded')
                step = 1e-6 / max(1., float(np.max(np.abs(direction))))
                plus_pose = pose + step * direction
                pose_cols.append((np.asarray(self.pose_residual(plus_pose), dtype=float).reshape(-1) - base_pose) / step)
            upper_pose = csr_matrix(np.column_stack(pose_cols))
        else:
            pose_jacobian = csr_matrix(self.pose_jacobian(pose))
            if pose_jacobian.shape[1] != self.layout.pose_size:
                raise ValueError('production pose Jacobian width differs from the rig')
            upper_pose = pose_jacobian @ self.pose_basis
        options = dict(payload=self.payload, source_audit=self.source_audit,
                       rig=self.rig, torso_binding=self.layout.source_torso_binding)
        key = self.layout.support_jacobian(
            state, **options, columns=self.latent_columns, deadline=self.deadline)
        dense = self.layout.dense_support_jacobian(
            state, **options, cursors=self.cursors, cyclic=self.cyclic,
            playback_sampler=self.playback_sampler, columns=self.latent_columns,
            deadline=self.deadline)[:-1]
        start, end = self.layout.contract['cycleFrameRange']
        preference = lil_matrix((end - start + 1, len(self.latent_columns)), dtype=float)
        for output, column in enumerate(self.latent_columns):
            frame = int(column) - self.layout.timing_start
            if start <= frame <= end:
                preference[frame - start, output] = -self.activation_preference_meters
        latent = vstack((key, dense, preference), format='csr')
        base_support = self.support_rows(state)
        directions = []
        for direction in self.pose_basis.T:
            if self.deadline is not None and monotonic() >= self.deadline:
                raise TimeoutError('coupled support directional Jacobian deadline exceeded')
            if (self.pose_support_mask is not None
                    and not np.any(direction[self.pose_support_mask])):
                directions.append(np.zeros(latent.shape[0]))
                continue
            step = 1e-6 / max(1., float(np.max(np.abs(direction))))
            plus = state.copy()
            plus[:self.layout.pose_size] += step * direction
            directions.append((self.support_rows(plus) - base_support) / step)
        support_pose = csr_matrix(np.column_stack(directions))
        upper = hstack((upper_pose,
                        csr_matrix((upper_pose.shape[0], len(self.latent_columns)))), format='csr')
        lower = hstack((support_pose, latent), format='csr') * self.weight
        result = vstack((upper, lower), format='lil')
        # Material placement changes both the pose residual and the actual
        # playback sampler, so differentiate the complete bound callback.
        for index, column in enumerate(self.latent_columns):
            if column < self.layout.timing_end:
                continue
            output = self.pose_columns + index
            step = 1e-5
            current = float(variables[output])
            high = min(step, self.bounds[1][output] - current)
            low = min(step, current - self.bounds[0][output])
            if high > 0. and low > 0.:
                amount = min(high, low)
                plus, minus = np.asarray(variables).copy(), np.asarray(variables).copy()
                plus[output] += amount; minus[output] -= amount
                derivative = (self.residual(plus) - self.residual(minus)) / (2. * amount)
            elif high > 0. or low > 0.:
                amount = high if high > 0. else -low
                trial = np.asarray(variables).copy(); trial[output] += amount
                derivative = (self.residual(trial) - self.residual(variables)) / amount
            else:
                raise ValueError('inferred material anchor has no differentiable room')
            result[:, output] = np.asarray(derivative).reshape(-1, 1)
        if self.bind_state is not None:
            self.residual(variables)
        return result.tocsr()

    def solve(self, max_evaluations):
        from exercise_motion_pkg.fit_constraints import solve_trajectory

        initial_rows = self.residual(self.initial)
        # A supplied Jacobian needs only the shape; no coloring pattern is used.
        pattern = csr_matrix((len(initial_rows), self.size), dtype=bool)
        solved = solve_trajectory(
            self.residual, self.initial, pattern, max_evaluations,
            local_jacobian=self.jacobian, bounds=self.bounds)
        return solved, self.state(solved.x)
