"""Physical source-foot observables for the explicit full-FK material contract.

Raw fitting samples and already corrected playback poses have separate entry
points so a caller cannot silently combine corrected joints with raw axes.
"""
import numpy as np
from scipy.optimize._numdiff import approx_derivative, group_columns
from scipy.sparse import csr_matrix

from exercise_motion_pkg.periodic_phase import compile_periodic_body_phase, periodic_body_phase_rate_offsets
from exercise_motion_pkg.native_foot_geometry import _normalized_side, native_foot_marker_world
from exercise_motion_pkg.material_axes import material_axes, validate_material_frames
from exercise_motion_pkg.rig_coordinates import decode_rig, sample_rig_coordinates


def foot_markers_from_pose(points, names, side_axes, observations, native_geometry):
    """Use supplied actual pose/axes, one sample per observation, without sampling.

    For playback, supply the points AND axes returned by the same contact sampler.
    The resulting arrays preserve observation order and use world coordinates.
    """
    points = np.asarray(points, dtype=float)
    count = len(observations)
    if points.shape != (count, len(names), 3) or not np.isfinite(points).all():
        raise ValueError('foot observation points must match observations and joint names')
    if not isinstance(side_axes, dict) or not isinstance(native_geometry, dict):
        raise ValueError('physical foot observations require actual axes and native geometry')
    result = {key: np.empty((count, 3)) for key in ('ankle', 'toe', 'heel')}
    for side in ('left', 'right'):
        indices = [i for i, row in enumerate(observations) if row.get('motionSide') == side]
        if not indices:
            continue
        ankle_name, foot_name = f'{side}_ankle', f'{side}_foot'
        if ankle_name not in names or foot_name not in names:
            raise ValueError('physical foot observation chain is missing')
        ankle, foot = names.index(ankle_name), names.index(foot_name)
        for i in indices:
            row = observations[i]
            if (row.get('ankleJointIndex', ankle) != ankle
                    or row.get('footJointIndex', foot) != foot):
                raise ValueError('physical foot observation side/joint mapping disagrees')
        axes = np.asarray(side_axes.get(side), dtype=float)
        if axes.shape != (count, 3) or not np.isfinite(axes).all():
            raise ValueError('physical foot observation axes must match the actual pose')
        geometry = _normalized_side((native_geometry.get('sides') or {}).get(side))
        if geometry is None:
            raise ValueError('physical foot observation native side geometry is invalid')
        result['ankle'][indices] = points[indices, ankle]
        heel, toe = native_foot_marker_world(
            points[indices, ankle], points[indices, foot], axes[indices], geometry)
        result['heel'][indices], result['toe'][indices] = heel, toe
    if any(row.get('motionSide') not in ('left', 'right') for row in observations):
        raise ValueError('physical foot observation motionSide is invalid')
    return result


def projected_foot_vectors(markers, projection):
    """Return (N, 2, 2): [toe-minus-ankle, heel-minus-toe] image vectors.

    Camera translation cancels. No weights, target calibration or acceptance
    policy are applied here; the existing fit and gate owners retain them.
    """
    projection = np.asarray(projection, dtype=float)
    if projection.shape != (2, 3) or not np.isfinite(projection).all():
        raise ValueError('foot observation projection must be finite 2 by 3')
    return np.stack(((markers['toe'] - markers['ankle']) @ projection.T,
                     (markers['heel'] - markers['toe']) @ projection.T), axis=1)


def playback_foot_markers(payload, observations, *, wrap=None):
    """Observe the actual contact-corrected playback pose and returned axes."""
    from exercise_motion_pkg.rig_sampling import _native_sampling_rig, sample_rig
    wrap = bool((payload.get('loop') or {}).get('enabled')) if wrap is None else wrap
    sampler = SourceFootMarkerSampler(payload['fixedRig'], observations,
                                      payload['nativeFootGeometry'], wrap=wrap,
                                      build_pattern=False)
    if not observations:
        return {key: np.empty((0, 3)) for key in ('ankle', 'toe', 'heel')}
    points, axes = sample_rig(_native_sampling_rig(payload), sampler.cursors,
                              wrap=wrap, return_side_axes=True)
    return foot_markers_from_pose(points, payload['jointNames'], axes, observations,
                                  payload['nativeFootGeometry'])


class SourceFootMarkerSampler:
    """Raw-q physical markers and their actual fractional/seam dependencies."""
    def __init__(self, rig, observations, native_geometry, *, wrap=False, build_pattern=True, build_groups=True):
        if validate_material_frames(rig) is None:
            raise ValueError('physical foot sampling requires materialFrames; legacy belongs to caller')
        self.rig, self.observations = dict(rig), tuple(dict(row) for row in observations)
        self.geometry, self.wrap = native_geometry, bool(wrap)
        self.base_coordinates = np.array(rig['coordinates'], dtype=float, copy=True)
        self._phase_rate_offsets = None
        self._fast_cache = None
        self.shape = self.base_coordinates.shape
        count, width = self.shape
        cursors = []
        for row in self.observations:
            left, right, alpha = row.get('leftFrame'), row.get('rightFrame'), row.get('alpha')
            if (type(left) is not int or type(right) is not int
                    or not 0 <= left < count or not 0 <= right < count
                    or not isinstance(alpha, (int, float)) or not np.isfinite(alpha)
                    or not 0 <= alpha <= 1):
                raise ValueError('physical foot observation clock is invalid')
            following = (left + 1) % count if wrap else min(left + 1, count - 1)
            if right not in (left, following) or (right == left and alpha != 0):
                raise ValueError('physical foot observation clock is not adjacent')
            cursors.append(left + alpha)
        self.cursors = np.asarray(cursors)
        self.pattern = self.groups = None
        if not build_pattern:
            return
        names = rig['jointNames']
        rotation_slots = {names.index(name): 3 + 3*i
                          for i, name in enumerate(rig['rotationJointNames'])}
        rows, columns = [], []
        for index, (row, cursor) in enumerate(zip(self.observations, self.cursors)):
            side = row.get('motionSide')
            if side not in ('left', 'right') or f'{side}_foot' not in names:
                raise ValueError('physical foot observation side is invalid')
            slots = {0, 1, 2}
            joint = names.index(f'{side}_foot')
            while joint >= 0:
                if joint in rotation_slots:
                    slots.update(range(rotation_slots[joint], rotation_slots[joint]+3))
                joint = rig['parents'][joint]
            if rig.get('materialPhaseTrack') is not None:
                # The periodic C2 base couples every key on this chain.
                stencil = np.arange(count)
            else:
                stencil = int(np.floor(cursor)) + np.arange(-1, 3)
                stencil = stencil % count if wrap else np.clip(stencil, 0, count-1)
            for frame in np.unique(stencil):
                for slot in slots:
                    for component in range(4):
                        rows.append(index*4 + component)
                        columns.append(int(frame)*width + slot)
        self.pattern = csr_matrix((np.ones(len(rows)), (rows, columns)),
                                  shape=(len(self.observations)*4, count*width))
        if build_groups:
            self.groups = group_columns(self.pattern)

    def _ensure_fast_cache(self):
        if self._fast_cache is not None:
            return self._fast_cache
        from scipy.spatial.transform import Rotation
        from exercise_motion_pkg.rig_interpolation import INTERPOLATION, LEGACY_INTERPOLATION, hermite_samples, limited_tangents
        from exercise_motion_pkg.material_axes import _world_rotations_subset
        from exercise_motion_pkg.rig_coordinates import sample_rig_coordinates

        rig = self.rig
        interp_mode = rig.get('interpolation')
        if ('materialPhaseTrack' in rig or not self.observations
                or interp_mode not in (INTERPOLATION, LEGACY_INTERPOLATION)):
            self._fast_cache = False
            return False
        binding = validate_material_frames(rig)
        names = list(rig['jointNames'])
        parents = rig['parents']
        offsets = rig['offsets']
        rot_names = list(rig['rotationJointNames'])
        rot_slots = {names.index(n): i for i, n in enumerate(rot_names)}
        count = self.shape[0]
        smooth_limiter = interp_mode == INTERPOLATION

        positions = np.mod(self.cursors, count) if self.wrap else np.clip(self.cursors, 0., count - 1.)
        first = np.floor(positions).astype(int)
        last = (first + 1) % count if self.wrap else np.minimum(first + 1, count - 1)
        alpha = positions - first

        active_sides = tuple(sorted({row.get('motionSide') for row in self.observations}))
        side_info = {}
        needed = set()
        foot_joints = []
        for side in active_sides:
            if side not in ('left', 'right'):
                self._fast_cache = False
                return False
            ankle_name, foot_name = f'{side}_ankle', f'{side}_foot'
            if ankle_name not in names or foot_name not in names:
                self._fast_cache = False
                return False
            ankle, foot = names.index(ankle_name), names.index(foot_name)
            geometry = _normalized_side((self.geometry.get('sides') or {}).get(side))
            if geometry is None:
                self._fast_cache = False
                return False
            side_key = f'{side}_ankle->{side}_foot'
            if side_key not in binding['referenceBoneSides']:
                self._fast_cache = False
                return False
            for j in (ankle, foot):
                cur = j
                while cur >= 0 and cur not in needed:
                    needed.add(cur)
                    cur = int(parents[cur])
            foot_joints.append(foot)
            side_info[side] = (ankle, foot, geometry, side_key)

        needed_order = [j for j in rig['order'] if j in needed]
        needed_slots = sorted(rot_slots[j] for j in needed_order if j in rot_slots)
        local_slot_by_joint = {j: needed_slots.index(rot_slots[j]) for j in needed_order if j in rot_slots}
        global_slot_cols = np.asarray([3 + 3 * s for s in needed_slots], dtype=int)

        base_roots = self.base_coordinates[:, :3].copy()
        base_root_tangents = limited_tangents(base_roots, wrap=self.wrap, quaternion=False,
                                              smooth_limiter=smooth_limiter)
        n_rot = len(rot_names)
        base_rotvecs = self.base_coordinates[:, 3:].reshape(count, n_rot, 3)[:, needed_slots, :]
        base_quats = Rotation.from_rotvec(base_rotvecs.reshape(-1, 3)).as_quat().reshape(
            count, len(needed_slots), 4)
        base_quat_tangents = limited_tangents(base_quats, wrap=self.wrap, quaternion=True,
                                              smooth_limiter=smooth_limiter)

        # Precompute immutable reference local side axes for all observations once,
        # avoiding the 32-entry global cache thrashing across per-group subsets.
        reference = np.asarray(binding['referenceCoordinates'], dtype=float)
        reference_rig = {**rig, 'coordinates': reference}
        reference_rig.pop('materialPhaseTrack', None)
        ref_sampled = sample_rig_coordinates(reference_rig, positions, wrap=self.wrap)
        ref_world = _world_rotations_subset(rig, ref_sampled, foot_joints)
        ref_local_by_side = {}
        from exercise_motion_pkg.material_axes import calibrated_reference_bone_sides
        calibrated_sides = calibrated_reference_bone_sides(rig, binding)
        for side, (_, foot, _, side_key) in side_info.items():
            source_arr = np.asarray(calibrated_sides[side_key], dtype=float)
            sampled_side = hermite_samples(
                source_arr, first, last, alpha, wrap=self.wrap, smooth_limiter=smooth_limiter)
            local = np.einsum('fji,fj->fi', ref_world[foot], sampled_side)
            for episode in binding.get('stationaryLocalBindings', {}).get(side_key, []):
                active = np.zeros(len(reference), dtype=bool)
                active[episode['activeFrames']] = True
                in_ep = (positions >= episode['startFrame']) & (positions <= episode['endFrame'])
                if self.wrap and episode['startFrame'] == 0 and episode['endFrame'] == len(reference) - 1:
                    in_ep |= (positions >= episode['endFrame']) & (positions < len(reference))
                eligible = in_ep & active[first] & (active[last] | (alpha == 0.))
                local[eligible] = episode['localSideAxis']
            ref_local_by_side[side] = local

        obs_sides = np.asarray([row.get('motionSide') for row in self.observations], dtype=object)
        cache = {
            'first': first, 'last': last, 'alpha': alpha,
            'smooth_limiter': smooth_limiter,
            'side_info': side_info, 'obs_sides': obs_sides,
            'needed_order': needed_order, 'needed_slots': needed_slots,
            'parents': parents, 'offsets': offsets,
            'local_slot_by_joint': local_slot_by_joint,
            'global_slot_cols': global_slot_cols,
            'base_roots': base_roots, 'base_root_tangents': base_root_tangents,
            'base_rotvecs': base_rotvecs, 'base_quats': base_quats,
            'base_quat_tangents': base_quat_tangents,
            'ref_local_by_side': ref_local_by_side,
        }
        self._fast_cache = cache
        return cache

    def sample_subset(self, coordinates, obs_indices, *, include_root=True):
        """Fast raw-FK marker evaluation for a subset of observations."""
        obs_idx = np.asarray(obs_indices, dtype=int)
        if not obs_idx.size:
            return {key: np.empty((0, 3)) for key in ('ankle', 'toe', 'heel')}
        values = np.asarray(coordinates, dtype=float).reshape(self.shape)
        if not np.isfinite(values).all():
            raise ValueError('physical foot sample coordinates must be finite')
        cache = self._ensure_fast_cache()
        if not cache:
            full = self.sample(values)
            return {key: full[key][obs_idx] for key in ('ankle', 'toe', 'heel')}

        from scipy.spatial.transform import Rotation
        from exercise_motion_pkg.rig_interpolation import limited_tangents

        first = cache['first'][obs_idx]
        last = cache['last'][obs_idx]
        alpha = cache['alpha'][obs_idx]
        smooth = cache['smooth_limiter']
        t1 = alpha[:, None]
        t2 = t1 * t1
        t3 = t2 * t1
        h00 = 2 * t3 - 3 * t2 + 1
        h10 = t3 - 2 * t2 + t1
        h01 = -2 * t3 + 3 * t2
        h11 = t3 - t2

        n_obs = len(obs_idx)
        if include_root:
            roots_src = values[:, :3]
            if np.array_equal(roots_src, cache['base_roots']):
                root_tangents = cache['base_root_tangents']
            else:
                root_tangents = limited_tangents(
                    roots_src, wrap=self.wrap, quaternion=False, smooth_limiter=smooth)
            roots = (h00 * roots_src[first] + h10 * root_tangents[first]
                     + h01 * roots_src[last] + h11 * root_tangents[last])
        else:
            roots = np.zeros((n_obs, 3), dtype=float)

        needed_slots = cache['needed_slots']
        n_slots = len(needed_slots)
        n_rot = (self.shape[1] - 3) // 3
        rotvecs = values[:, 3:].reshape(self.shape[0], n_rot, 3)[:, needed_slots, :]
        changed = np.any(rotvecs != cache['base_rotvecs'], axis=-1)
        if np.any(changed):
            quats = cache['base_quats'].copy()
            cf, cs = np.nonzero(changed)
            quats[cf, cs] = Rotation.from_rotvec(rotvecs[cf, cs]).as_quat()
            changed_slots = np.unique(cs)
            quat_tangents = cache['base_quat_tangents'].copy()
            quat_tangents[:, changed_slots] = limited_tangents(
                quats[:, changed_slots], wrap=self.wrap, quaternion=True, smooth_limiter=smooth)
        else:
            quats = cache['base_quats']
            quat_tangents = cache['base_quat_tangents']

        a = quats[first]
        b = quats[last]
        ma = quat_tangents[first]
        mb = quat_tangents[last]
        sign = np.where(np.sum(a * b, axis=-1, keepdims=True) < 0., -1., 1.)
        b = b * sign
        mb = mb * sign
        interp_q = (h00[:, None] * a + h10[:, None] * ma
                    + h01[:, None] * b + h11[:, None] * mb)
        interp_q /= np.maximum(np.linalg.norm(interp_q, axis=-1, keepdims=True), 1e-12)

        rot_mats = Rotation.from_quat(interp_q.reshape(-1, 4)).as_matrix().reshape(n_obs, n_slots, 3, 3)
        identity = np.broadcast_to(np.eye(3), (n_obs, 3, 3))
        parents = cache['parents']
        offsets = cache['offsets']
        slot_by_joint = cache['local_slot_by_joint']
        matrices = {}
        points = {}
        for joint in cache['needed_order']:
            parent = parents[joint]
            local = rot_mats[:, slot_by_joint[joint]] if joint in slot_by_joint else identity
            matrices[joint] = local if parent < 0 else matrices[parent] @ local
            if parent < 0:
                points[joint] = roots
            else:
                points[joint] = points[parent] + np.einsum('fij,j->fi', matrices[joint], offsets[joint])

        result = {key: np.empty((n_obs, 3)) for key in ('ankle', 'toe', 'heel')}
        obs_sides = cache['obs_sides'][obs_idx]
        for side, (ankle, foot, geometry, _) in cache['side_info'].items():
            local_pos = np.flatnonzero(obs_sides == side)
            if not local_pos.size:
                continue
            orig_pos = obs_idx[local_pos]
            w_mat = matrices[foot][local_pos]
            local_axis = cache['ref_local_by_side'][side][orig_pos]
            axis = np.einsum('fij,fj->fi', w_mat, local_axis)
            forward = np.einsum('fij,j->fi', w_mat, offsets[foot])
            forward /= np.maximum(np.linalg.norm(forward, axis=1, keepdims=True), 1e-12)
            axis -= forward * np.sum(axis * forward, axis=1, keepdims=True)
            length = np.linalg.norm(axis, axis=1, keepdims=True)
            if np.any(length < 1e-8):
                raise ValueError('materialFrames sampled side is degenerate')
            axes = axis / length
            ankle_pts = points[ankle][local_pos]
            foot_pts = points[foot][local_pos]
            result['ankle'][local_pos] = ankle_pts
            heel, toe = native_foot_marker_world(ankle_pts, foot_pts, axes, geometry)
            result['heel'][local_pos], result['toe'][local_pos] = heel, toe
        return result

    def sample(self, coordinates):
        """Sample RAW FK only; never run contact correction or infer material axes."""
        values = np.asarray(coordinates, dtype=float).reshape(self.shape)
        if not np.isfinite(values).all():
            raise ValueError('physical foot sample coordinates must be finite')
        if not self.observations:
            return {key: np.empty((0, 3)) for key in ('ankle', 'toe', 'heel')}
        rig = {**self.rig, 'coordinates': values}
        phase = rig.get('materialPhaseTrack')
        if phase is not None and not np.array_equal(values, self.base_coordinates):
            if self._phase_rate_offsets is None:
                self._phase_rate_offsets = periodic_body_phase_rate_offsets(phase, self.base_coordinates)
            rig['materialPhaseTrack'] = compile_periodic_body_phase(
                values, self._phase_rate_offsets, phase['sourceBinding'])
        sampled = sample_rig_coordinates(rig, self.cursors, wrap=self.wrap)
        points = decode_rig(rig, sampled)
        axes = material_axes(rig, self.cursors, wrap=self.wrap, coordinates=sampled)
        return foot_markers_from_pose(points, rig['jointNames'], axes,
                                      self.observations, self.geometry)

    def vectors(self, coordinates, projection):
        return projected_foot_vectors(self.sample(coordinates), projection)

    def jacobian(self, coordinates, projection):
        """Coordinate Jacobian of flattened (N,2,2) vectors, before fit weights."""
        values = np.asarray(coordinates, dtype=float).reshape(self.shape)
        if not self.observations:
            return csr_matrix((0, values.size))
        if self.pattern is None:
            prepared = SourceFootMarkerSampler(self.rig, self.observations,
                                                self.geometry, wrap=self.wrap)
            self.pattern, self.groups = prepared.pattern, prepared.groups
        return csr_matrix(approx_derivative(
            lambda q: self.vectors(q, projection).ravel(), values.ravel(),
            method='3-point', abs_step=1e-6, sparsity=(self.pattern, self.groups)))
