"""Fixed-length rig coordinates, forward kinematics and their sparse derivatives."""
from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation

from ...contracts.kinematic_policy import ANATOMY_FIT_MARGIN
from ...contracts.smpl_joint_names import SMPL_JOINT_NAMES, SMPL_JOINT_PARENTS
from .fit_geometry import project_neck_attachment_values, transported_bone_rotations
from .frame_basis import frame_basis, unit
from .motion_geometry import body_orientation_axes


class FixedRig:
    """One set of offsets; root travel and local rotations are the only variables.

    Hip and collar sockets inherit the pelvis/chest transform. Their offsets
    cannot float independently. Axial twist is not inferred from joint positions.
    """
    def __init__(self, points, names):
        self.names = names
        self.contact_anchor_ids = None
        self.parents = [names.index(SMPL_JOINT_NAMES[SMPL_JOINT_PARENTS[SMPL_JOINT_NAMES.index(n)]] )
                        if n != 'pelvis' else -1 for n in names]
        self.order = [names.index(n) for n in SMPL_JOINT_NAMES]
        self.root = names.index('pelvis')
        self.fixed = {names.index(n) for n in ('left_hip', 'right_hip', 'left_collar', 'right_collar')}
        self.active = [j for j in self.order if j not in self.fixed]
        self.slots = {j: 3+3*i for i,j in enumerate(self.active)}
        self.width = 3+3*len(self.active)
        self.offsets = np.zeros((len(names), 3))
        self.initial = np.zeros((len(points), self.width))
        self.initial[:, :3] = points[:, self.root]
        matrices = {}
        axes = body_orientation_axes(points, names)
        matrices[self.root] = frame_basis(axes[:, 1], axes[:, 0])
        self.initial[:, self.slots[self.root]:self.slots[self.root]+3] = Rotation.from_matrix(matrices[self.root]).as_rotvec()
        for j in self.order[1:]:
            parent = self.parents[j]
            local = np.einsum('fji,fj->fi', matrices[parent], points[:, j]-points[:, parent])
            length = float(np.median(np.linalg.norm(local, axis=1)))
            if j in self.fixed:
                self.offsets[j] = unit(np.median(local, axis=0))*length
                matrices[j] = matrices[parent]
            else:
                self.offsets[j] = [0., length, 0.]
                rotation = transported_bone_rotations(local)
                self.initial[:, self.slots[j]:self.slots[j]+3] = rotation.as_rotvec()
                matrices[j] = matrices[parent]@rotation.as_matrix()
        # Calibrate anatomy, not pose symmetry. Each limb keeps its own local
        # rotations while matching bones share one length for the entire clip.
        for name in names:
            other = name.replace('left_', 'right_', 1)
            if not name.startswith('left_') or other not in names:
                continue
            left, right = names.index(name), names.index(other)
            length = (np.linalg.norm(self.offsets[left])+np.linalg.norm(self.offsets[right]))*.5
            if left in self.fixed:
                # Mirror sockets across the parent's sagittal (local x=0) plane;
                # a source chest twist must not become permanent anatomy.
                reflect = np.array([-1., 1., 1.])
                shared = (self.offsets[left]+self.offsets[right]*reflect)*.5
                self.offsets[left] = shared
                self.offsets[right] = shared*reflect
            self.offsets[left] = unit(self.offsets[left])*length
            self.offsets[right] = unit(self.offsets[right])*length
        # Center the neck attachment in the calibrated chest socket plane.
        # Preserve the head's world direction while rebasing its parent frame.
        self.project_neck_attachment(maximum_lateral_ratio=0.)
        self.material_reference_coordinates = self.initial.copy()
        self.dependencies = np.zeros((len(names)*3, self.width))
        for j in self.order:
            columns = [0, 1, 2]
            ancestor = j
            while ancestor >= 0:
                if ancestor in self.slots:
                    columns.extend(range(self.slots[ancestor], self.slots[ancestor]+3))
                ancestor = self.parents[ancestor]
            self.dependencies[j*3:j*3+3, columns] = 1.

    def project_neck_attachment(self, *, maximum_lateral_ratio):
        """Clamp socket offset analytically, retaining length and head direction."""
        self.initial[:] = project_neck_attachment_values(
            self.initial, self.offsets, self.names, self.active, maximum_lateral_ratio)

    def decode(self, values, *, project_socket=True):
        from ...anatomy_constraints import SOCKET_ALIGNMENT_MAX_LATERAL_RATIO
        # Same analytic socket clamp as sample_rig / export projection so residual,
        # keyframe acceptance, and interpolated playback share one neck attachment.
        values = np.asarray(values, dtype=float)
        if project_socket:
            values = project_neck_attachment_values(
                values, self.offsets, self.names, self.active,
                SOCKET_ALIGNMENT_MAX_LATERAL_RATIO - ANATOMY_FIT_MARGIN)
        points = np.empty((len(values), len(self.names), 3))
        points[:, self.root] = values[:, :3]
        matrices = {}
        rotations = Rotation.from_rotvec(values[:, 3:].reshape(-1,3)).as_matrix().reshape(len(values),len(self.active),3,3)
        identity = np.tile(np.eye(3), (len(values),1,1))
        for j in self.order:
            local = rotations[:, (self.slots[j]-3)//3] if j in self.slots else identity
            parent = self.parents[j]
            matrices[j] = local if parent < 0 else matrices[parent]@local
            if parent >= 0:
                points[:, j] = points[:, parent]+np.einsum('fij,j->fi', matrices[j], self.offsets[j])
        return points

    def global_rotations(self, values, *, project_socket=True):
        """Return the same FK world matrices used by decode for every joint."""
        from ...anatomy_constraints import SOCKET_ALIGNMENT_MAX_LATERAL_RATIO
        values = np.asarray(values, dtype=float)
        if values.ndim == 1:
            values = values[None, :]
        if project_socket:
            values = project_neck_attachment_values(
                values, self.offsets, self.names, self.active,
                SOCKET_ALIGNMENT_MAX_LATERAL_RATIO - ANATOMY_FIT_MARGIN)
        rotations = Rotation.from_rotvec(
            values[:, 3:].reshape(-1, 3)).as_matrix().reshape(
                len(values), len(self.active), 3, 3)
        identity = np.tile(np.eye(3), (len(values), 1, 1))
        world = {}
        for joint in self.order:
            local = rotations[:, (self.slots[joint] - 3) // 3] if joint in self.slots else identity
            parent = self.parents[joint]
            world[joint] = local if parent < 0 else world[parent] @ local
        return world

    def material_side_axes(self, values, source_axes, side):
        """Transport carried model foot-side axes through current rig FK rotation."""
        source_axes = np.asarray(source_axes, dtype=float)
        values = np.asarray(values, dtype=float)
        if values.ndim == 1:
            values = values[None, :]
        foot = self.names.index(f'{side}_foot')
        if source_axes.shape != (len(values), 3) or not np.isfinite(source_axes).all():
            raise ValueError('native material source side axes do not match rig frames')
        initial_world = self.global_rotations(self.material_reference_coordinates)[foot]
        current_world = self.global_rotations(values)[foot]
        local = np.einsum('fji,fj->fi', initial_world, source_axes)
        return np.einsum('fij,fj->fi', current_world, local)

    def fk_jacobian(self, values, *, project_socket=True):
        """Exact ∂decoded points/∂rig coordinates as a frame-block-diagonal
        sparse matrix.

        The chain recursion is the decode itself differentiated: a rotation
        vector ω_j moves every point in joint j's subtree by
        M_parent @ (∂R_j/∂ω_j) @ c where c is the point's offset in joint j's
        frame. ∂R_j/∂ω_j uses central differences on the 3x3 rotation matrices
        (three cheap batched conversions per joint - exact to ~1e-9 and
        decoupled from rotvec convention pitfalls). The neck socket clamp is
        piecewise; frames where it engages differentiate the clamp itself.
        """
        from scipy.sparse import coo_matrix
        from ...anatomy_constraints import SOCKET_ALIGNMENT_MAX_LATERAL_RATIO
        values = np.asarray(values, dtype=float)
        count = len(values)
        clamp_limit = SOCKET_ALIGNMENT_MAX_LATERAL_RATIO - ANATOMY_FIT_MARGIN
        clamped = values
        if project_socket:
            clamped = project_neck_attachment_values(
                values, self.offsets, self.names, self.active, clamp_limit)
        clamp_active = np.any(clamped != values, axis=1) if project_socket else np.zeros(count, dtype=bool)
        step = 1e-6
        rotations = Rotation.from_rotvec(clamped[:, 3:].reshape(-1, 3)).as_matrix().reshape(count, len(self.active), 3, 3)
        rotvecs = clamped[:, 3:].reshape(count, len(self.active), 3)
        d_rotations = np.zeros((count, len(self.active), 3, 3, 3))
        for k in range(3):
            plus = rotvecs.copy()
            minus = rotvecs.copy()
            plus[:, :, k] += step
            minus[:, :, k] -= step
            d_plus = Rotation.from_rotvec(plus.reshape(-1, 3)).as_matrix().reshape(count, len(self.active), 3, 3)
            d_minus = Rotation.from_rotvec(minus.reshape(-1, 3)).as_matrix().reshape(count, len(self.active), 3, 3)
            d_rotations[:, :, :, :, k] = (d_plus - d_minus) / (2. * step)
        descendants = {j: [] for j in self.order}
        for j in self.order:
            ancestor = j
            while ancestor >= 0:
                if ancestor in self.slots:
                    descendants[ancestor].append(j)
                ancestor = self.parents[ancestor]
        row_indices, column_indices, entries = [], [], []
        joints_count = len(self.names)
        # Vectorized over frames: one einsum chain per (active joint,
        # descendant) pair, with index grids assembled as numpy arrays.
        identity = np.eye(3)
        matrices = {}
        points_all = np.empty((count, joints_count, 3))
        points_all[:, self.root] = clamped[:, :3]
        for j in self.order:
            parent = self.parents[j]
            local = (rotations[:, (self.slots[j] - 3) // 3]
                     if j in self.slots else identity[None, :, :])
            matrices[j] = local if parent < 0 else matrices[parent] @ local
            if parent >= 0:
                points_all[:, j] = (points_all[:, parent]
                                    + np.einsum('fij,j->fi', matrices[j], self.offsets[j]))
        frame_base_rows = np.arange(count)[:, None] * joints_count * 3
        frame_base_cols = np.arange(count)[:, None] * self.width
        axis_grid = np.arange(3)
        for j in self.active:
            parent = self.parents[j]
            matrix_parent = (identity if parent < 0 else matrices[parent])
            if matrix_parent.ndim == 2:
                matrix_parent = np.broadcast_to(matrix_parent, (count, 3, 3))
            d_rot = d_rotations[:, (self.slots[j] - 3) // 3]
            slot = self.slots[j]
            moved = [i for i in descendants[j] if not (i == j and parent < 0)]
            if not moved:
                continue
            moved_index = np.asarray(moved)
            # chain[f, i] = o_j + M_j^T (p_i - p_j) for descendants; exactly
            # o_j for i == j (the joint's own point rides on its bone).
            delta = (points_all[:, moved_index] - points_all[:, j][:, None, :])
            local_chain = np.einsum('fmi,fdm->fdi', matrices[j], delta)
            local_chain += self.offsets[j]
            # derivative[f, i, axis, comp] = Mp @ dR[..., comp] @ chain
            derivative = np.einsum(
                'fij,fjmc,fdm->fdic', matrix_parent, d_rot, local_chain)
            rows = (frame_base_rows[:, :, None] + moved_index[None, :, None] * 3 + axis_grid[None, None, :])
            cols = (frame_base_cols.reshape(count, 1, 1) + slot + axis_grid.reshape(1, 1, 3))
            rows = rows[:, :, :, None]
            cols = cols[:, :, None, :]
            row_indices.append(np.broadcast_to(rows, (count, len(moved), 3, 3)).ravel())
            column_indices.append(np.broadcast_to(cols, (count, len(moved), 3, 3)).ravel())
            entries.append(derivative.ravel())
        joint_index = np.asarray(self.order)
        rows = (frame_base_rows[:, :, None] + (joint_index[None, :, None] * 3 + axis_grid[None, None, :]))
        cols = (frame_base_cols.reshape(count, 1, 1) + axis_grid.reshape(1, 1, 3))
        eye = (axis_grid[None, None, :] == axis_grid[None, :, None]).astype(float)
        rows = rows[:, :, :, None]
        cols = cols[:, :, None, :]
        row_indices.append(np.broadcast_to(rows, (count, len(joint_index), 3, 3)).ravel())
        column_indices.append(np.broadcast_to(cols, (count, len(joint_index), 3, 3)).ravel())
        entries.append(np.broadcast_to(eye, (count, len(joint_index), 3, 3)).ravel())
        shape = (count * joints_count * 3, count * self.width)
        jacobian = coo_matrix(
            (np.concatenate(entries),
             (np.concatenate(row_indices), np.concatenate(column_indices))),
            shape=shape).tocsr()
        if not np.any(clamp_active) or not project_socket:
            return jacobian
        # Frames with an engaged neck clamp differentiate the clamp itself:
        # jacobian(original) = jacobian(clamped path) @ clamp_jacobian, where
        # clamp_jacobian is the identity with the active frames' neck/head
        # entries replaced by the clamp's own derivative (it only reads and
        # writes the neck/head rotation vectors).
        neck_slot = self.slots[self.names.index('neck')]
        head_slot = self.slots[self.names.index('head')]
        clamp_columns = list(range(neck_slot, neck_slot + 3)) + list(range(head_slot, head_slot + 3))
        clamped_frames = np.flatnonzero(clamp_active)
        clamp_outputs = np.asarray(clamp_columns, dtype=int)
        base = clamped[clamped_frames][:, clamp_outputs]
        clamp_derivatives = np.empty(
            (len(clamped_frames), len(clamp_outputs), len(clamp_columns)), dtype=float)
        # The socket projection changes only neck/head rotation coordinates.
        # Probe all clamped frames together instead of making six tiny calls per
        # frame and building a dense frame-by-frame identity map.
        for input_index, column in enumerate(clamp_columns):
            probes = values[clamped_frames].copy()
            probes[:, column] += step
            moved = project_neck_attachment_values(
                probes, self.offsets, self.names, self.active, clamp_limit)
            clamp_derivatives[:, :, input_index] = (
                moved[:, clamp_outputs] - base) / step

        # Compose only the changed neck/head columns. The full clamp Jacobian
        # is identity outside these small per-frame blocks, so multiplying by a
        # dense identity-like sparse matrix needlessly scales as frames × rig².
        clamp_derivatives[:, np.arange(len(clamp_outputs)), np.arange(len(clamp_columns))] -= 1.0
        correction_rows = np.broadcast_to(
            np.arange(len(clamped_frames))[:, None, None] * len(clamp_outputs)
            + np.arange(len(clamp_outputs))[None, :, None],
            clamp_derivatives.shape,
        )
        correction_columns = np.broadcast_to(
            clamped_frames[:, None, None] * self.width
            + np.asarray(clamp_columns)[None, None, :],
            clamp_derivatives.shape,
        )
        nonzero = clamp_derivatives != 0.0
        correction = coo_matrix(
            (clamp_derivatives[nonzero],
             (correction_rows[nonzero], correction_columns[nonzero])),
            shape=(len(clamped_frames) * len(clamp_outputs), shape[1]),
        ).tocsr()
        output_columns = (
            clamped_frames[:, None] * self.width + clamp_outputs[None, :]
        ).ravel()
        return jacobian + jacobian[:, output_columns] @ correction
