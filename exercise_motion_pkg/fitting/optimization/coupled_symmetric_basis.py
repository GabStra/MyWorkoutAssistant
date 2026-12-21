"""Generic smooth, symmetry- and cycle-preserving coupled support solver.

Constructs a low-dimensional smooth temporal basis (periodic Fourier for cyclic
loops, smooth cosine basis for open clips) respecting declared bilateral
symmetry (``canonicalExecution``) and shared rigid-bar grip without hardcoding
exercise names. Jointly optimizes pose modes, an inferred finite support
surface, and inferred sole material anchors against the exact production
geometry, contact, source-trajectory, knee-envelope, and heading owners.

This module produces a *proposal* state packed into ``CoupledSupportState``;
final production validation and ``validate_rig_playback`` on the serialized
candidate retain sole acceptance authority.
"""

from __future__ import annotations

from time import monotonic

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

from exercise_motion_pkg.batched_least_squares import (
    ground_pool_enabled, least_squares_pooled_fd, single_thread_numerics, smooth_probe_pool)

_CENTERLINE_SAGITTAL_JOINTS = ('spine1', 'spine2', 'spine3', 'neck', 'head')
_BILATERAL_LEG_PREFIXES = ('knee', 'ankle', 'foot')
_BILATERAL_ARM_PREFIXES = ('shoulder', 'elbow', 'wrist', 'hand')


def _rig_offsets_mirror_symmetric(rig, tolerance=1e-3, prefixes=None):
    """True when left/right FixedRig bone offsets mirror across local X = 0."""
    offsets = np.asarray(rig.offsets, dtype=float)
    names = list(rig.names)
    allowed = None if prefixes is None else tuple(prefixes)
    checked = 0
    for name in names:
        if not name.startswith('left_'):
            continue
        suffix = name[5:]
        if allowed is not None and suffix not in allowed:
            continue
        other = 'right_' + suffix
        if other not in names:
            return False
        left_vec = offsets[names.index(name)]
        right_vec = offsets[names.index(other)]
        mirrored = np.array([-right_vec[0], right_vec[1], right_vec[2]], dtype=float)
        if float(np.linalg.norm(left_vec - mirrored)) > tolerance:
            return False
        checked += 1
    return checked > 0


def _temporal_basis(frame_count, harmonics, *, cyclic):
    """Return (frame_count, M) smooth temporal basis and cursor evaluator."""
    n = int(frame_count)
    k_max = max(1, min(int(harmonics), max(1, (n - 1) // 2)))

    def eval_at(cursors):
        c = np.asarray(cursors, dtype=float)
        if cyclic:
            theta = 2.0 * np.pi * c / float(n)
            cols = [np.ones_like(c)]
            for k in range(1, k_max + 1):
                cols.append(np.cos(k * theta))
                cols.append(np.sin(k * theta))
            return np.column_stack(cols)
        # Type-II DCT smooth cosine basis for open clips (zero endpoint slope).
        denom = float(max(n - 1, 1))
        cols = [np.ones_like(c)]
        for k in range(1, 2 * k_max + 1):
            cols.append(np.cos(np.pi * k * c / denom))
        return np.column_stack(cols)

    return eval_at(np.arange(n, dtype=float)), eval_at


def _unwrap_rotvec_sequence(rotvecs):
    """Unwrap 2*pi axis-angle discontinuities across consecutive frames."""
    out = np.asarray(rotvecs, dtype=float).copy()
    if out.ndim != 2 or out.shape[1] != 3 or len(out) < 2:
        return out
    two_pi = 2.0 * np.pi
    for idx in range(1, len(out)):
        prev = out[idx - 1]
        cur = out[idx]
        norm = float(np.linalg.norm(cur))
        if norm <= 1e-8:
            continue
        unit = cur / norm
        best = cur
        best_dist = float(np.linalg.norm(cur - prev))
        for k in (-2, -1, 1, 2):
            cand = cur + (two_pi * k) * unit
            dist = float(np.linalg.norm(cand - prev))
            if dist < best_dist:
                best = cand
                best_dist = dist
        out[idx] = best
    return out


class CoupledSmoothBasis:
    """Smooth temporal + symmetry-aware coordinate parameterization for FixedRig."""

    def __init__(self, rig, initial_coordinates, *, cyclic, execution=None,
                 mirror_arms=False, harmonics=5, sagittal_frame=None, allow_foot_roll=True):
        self.rig = rig
        self.names = list(rig.names)
        self.width = int(rig.width)
        self.initial_coordinates = np.asarray(initial_coordinates, dtype=float).copy()
        self.frame_count = len(self.initial_coordinates)
        self.cyclic = bool(cyclic)
        self.execution = dict(execution or {})

        legs_symmetric = _rig_offsets_mirror_symmetric(
            rig, prefixes=('hip', 'knee', 'ankle', 'foot'),
        )
        arms_symmetric = _rig_offsets_mirror_symmetric(
            rig, prefixes=('collar', 'shoulder', 'elbow', 'wrist', 'hand'),
        )
        self.sagittal_torso = bool(
            legs_symmetric
            and self.execution.get('torso') in {'sagittal', 'support_aligned'}
            and rig.root in rig.slots
        )
        self.mirrored_legs = bool(
            legs_symmetric and self.execution.get('legs') == 'mirrored'
        )
        self.mirrored_arms = bool(
            arms_symmetric and (self.execution.get('arms') == 'mirrored' or mirror_arms)
        )

        # Build world sagittal reference frame R_sag = [lat0, up0, fwd0] (det = +1).
        self.R_sag = np.eye(3, dtype=float)
        self.lat_offset = 0.0
        if sagittal_frame is not None:
            r_sag_in, lat_off_in = sagittal_frame
            self.R_sag = np.asarray(r_sag_in, dtype=float).reshape(3, 3)
            self.lat_offset = float(lat_off_in)
        elif self.sagittal_torso:
            root_slot = rig.slots[rig.root]
            pel_rot = Rotation.from_rotvec(
                self.initial_coordinates[:, root_slot:root_slot + 3]
            ).as_matrix()
            lat0 = np.median(pel_rot[:, :, 0], axis=0)
            lat0[1] = 0.0
            lat_norm = float(np.linalg.norm(lat0))
            if lat_norm > 1e-6:
                lat0 /= lat_norm
                up0 = np.array([0.0, 1.0, 0.0], dtype=float)
                fwd0 = np.cross(up0, lat0)
                fwd0 /= max(float(np.linalg.norm(fwd0)), 1e-12)
                if float(np.dot(fwd0, np.mean(pel_rot[:, :, 2], axis=0))) < 0.0:
                    fwd0 = -fwd0
                R_sag = np.column_stack((lat0, up0, fwd0))
                if float(np.linalg.det(R_sag)) < 0.0:
                    lat0 = -lat0
                    R_sag = np.column_stack((lat0, up0, fwd0))
                self.R_sag = R_sag
                self.lat_offset = float(
                    np.median((self.initial_coordinates[:, :3] @ self.R_sag)[:, 0])
                )
            else:
                self.sagittal_torso = False

        self.F, self.eval_basis = _temporal_basis(
            self.frame_count, harmonics, cyclic=self.cyclic
        )
        self.mode_count = int(self.F.shape[1])

        # Enumerate spatial channels and tag each channel's anatomical group so
        # block-sparse Jacobian assembly skips unrelated evaluations.
        # Groups: 'torso', 'legs', 'arms'
        self.channels = []  # list of dicts describing encode/decode
        self.channel_groups = []

        if self.sagittal_torso:
            self.channels.append({'kind': 'pelvis_sagittal_trans'})  # 2 cols: up, fwd
            self.channel_groups.extend(['torso', 'torso'])
            self.channels.append({'kind': 'pelvis_sagittal_pitch'})  # 1 col: pitch
            self.channel_groups.append('torso')
        else:
            self.channels.append({'kind': 'raw_slice', 'start': 0, 'size': 3})
            self.channel_groups.extend(['torso'] * 3)
            if rig.root in rig.slots:
                s = rig.slots[rig.root]
                self.channels.append({'kind': 'raw_slice', 'start': s, 'size': 3})
                self.channel_groups.extend(['torso'] * 3)

        slot_by_name = {self.names[j]: rig.slots[j] for j in rig.active if j != rig.root}
        visited = set()
        for j in rig.active:
            if j == rig.root:
                continue
            name = self.names[j]
            if name in visited:
                continue
            slot = slot_by_name[name]
            is_leg = any(name.endswith('_' + suffix) for suffix in _BILATERAL_LEG_PREFIXES)
            is_arm = any(name.endswith('_' + suffix) for suffix in _BILATERAL_ARM_PREFIXES)
            if (name.startswith('left_')
                    and ('right_' + name[5:]) in slot_by_name
                    and ((is_leg and self.mirrored_legs) or (is_arm and self.mirrored_arms))):
                rname = 'right_' + name[5:]
                rslot = slot_by_name[rname]
                visited.add(name)
                visited.add(rname)
                group = 'legs' if is_leg else 'arms'
                self.channels.append({'kind': 'mirrored_pair', 'left': slot, 'right': rslot})
                self.channel_groups.extend([group] * 3)
            elif name.startswith('right_') and ('left_' + name[6:]) in slot_by_name and (
                (is_leg and self.mirrored_legs) or (is_arm and self.mirrored_arms)
            ):
                continue
            elif self.sagittal_torso and name in _CENTERLINE_SAGITTAL_JOINTS:
                visited.add(name)
                self.channels.append({'kind': 'sagittal_joint', 'slot': slot})
                self.channel_groups.append('torso')
            else:
                visited.add(name)
                group = 'legs' if is_leg else ('arms' if is_arm else 'torso')
                self.channels.append({'kind': 'raw_slice', 'start': slot, 'size': 3})
                self.channel_groups.extend([group] * 3)

        # When legs are mirrored, allow an independent 1-DOF roll twist around
        # each foot's ankle->foot bone axis so both rendered shoes flatten onto
        # the floor even when referenceBoneSides carried asymmetric source roll,
        # while keeping left/right foot joint positions 100% mirror-symmetric.
        self.foot_roll_slots = []
        if allow_foot_roll and self.mirrored_legs and 'left_foot' in slot_by_name and 'right_foot' in slot_by_name:
            for side in ('left', 'right'):
                fi = self.names.index(side + '_foot')
                bone_dir = np.asarray(rig.offsets[fi], dtype=float)
                bnorm = float(np.linalg.norm(bone_dir))
                if bnorm > 1e-8:
                    self.foot_roll_slots.append((slot_by_name[side + '_foot'], bone_dir / bnorm))
                    self.channels.append({'kind': 'foot_roll', 'slot': slot_by_name[side + '_foot'], 'axis': bone_dir / bnorm})
                    self.channel_groups.append('legs')

        self.spatial_count = len(self.channel_groups)
        self.base_coeffs = self.encode(self.initial_coordinates)

    def encode(self, coordinates):
        """Project (frame_count, width) coordinates to (mode_count, spatial_count)."""
        q = np.asarray(coordinates, dtype=float)
        ch = np.zeros((len(q), self.spatial_count), dtype=float)
        col = 0
        root_slot = self.rig.slots.get(self.rig.root, 3)
        for spec in self.channels:
            kind = spec['kind']
            if kind == 'pelvis_sagittal_trans':
                t_loc = q[:, :3] @ self.R_sag
                ch[:, col] = t_loc[:, 1]
                ch[:, col + 1] = t_loc[:, 2]
                col += 2
            elif kind == 'pelvis_sagittal_pitch':
                R_p = Rotation.from_rotvec(q[:, root_slot:root_slot + 3]).as_matrix()
                R_rel = np.einsum('ij,njk->nik', self.R_sag.T, R_p)
                ch[:, col] = np.unwrap(np.arctan2(R_rel[:, 2, 1], R_rel[:, 1, 1]))
                col += 1
            elif kind == 'sagittal_joint':
                ch[:, col] = q[:, spec['slot']]
                col += 1
            elif kind == 'mirrored_pair':
                ql = _unwrap_rotvec_sequence(q[:, spec['left']:spec['left'] + 3])
                qr = _unwrap_rotvec_sequence(q[:, spec['right']:spec['right'] + 3])
                qr_mir = np.column_stack((qr[:, 0], -qr[:, 1], -qr[:, 2]))
                ch[:, col:col + 3] = 0.5 * (ql + qr_mir)
                col += 3
            elif kind == 'foot_roll':
                ch[:, col] = 0.0
                col += 1
            else:
                s, sz = spec['start'], spec['size']
                vals = q[:, s:s + sz]
                if s > 0 and sz == 3:
                    vals = _unwrap_rotvec_sequence(vals)
                ch[:, col:col + sz] = vals
                col += sz
        coeffs, _, _, _ = np.linalg.lstsq(self.F, ch, rcond=None)
        return coeffs

    def decode(self, coeffs, *, cursors=None):
        """Decode (mode_count, spatial_count) coefficients into FixedRig coordinates."""
        basis = self.F if cursors is None else self.eval_basis(cursors)
        ch = basis @ np.asarray(coeffs, dtype=float)
        n = len(ch)
        out = np.zeros((n, self.width), dtype=float)
        col = 0
        root_slot = self.rig.slots.get(self.rig.root, 3)
        for spec in self.channels:
            kind = spec['kind']
            if kind == 'pelvis_sagittal_trans':
                t_loc = np.column_stack((np.full(n, self.lat_offset), ch[:, col], ch[:, col + 1]))
                out[:, :3] = t_loc @ self.R_sag.T
                col += 2
            elif kind == 'pelvis_sagittal_pitch':
                rv = np.column_stack((ch[:, col], np.zeros(n), np.zeros(n)))
                R_pitch = Rotation.from_rotvec(rv).as_matrix()
                R_new = np.einsum('ij,njk->nik', self.R_sag, R_pitch)
                out[:, root_slot:root_slot + 3] = Rotation.from_matrix(R_new).as_rotvec()
                col += 1
            elif kind == 'sagittal_joint':
                out[:, spec['slot']] = ch[:, col]
                col += 1
            elif kind == 'mirrored_pair':
                v = ch[:, col:col + 3]
                out[:, spec['left']:spec['left'] + 3] = v
                out[:, spec['right']:spec['right'] + 3] = np.column_stack(
                    (v[:, 0], -v[:, 1], -v[:, 2])
                )
                col += 3
            elif kind == 'foot_roll':
                # Post-rotate around the local bone axis (does not move the leaf foot joint!).
                s = spec['slot']
                axis = spec['axis']
                angle = ch[:, col]
                if np.any(np.abs(angle) > 1e-12):
                    R_base = Rotation.from_rotvec(out[:, s:s + 3]).as_matrix()
                    R_twist = Rotation.from_rotvec(angle[:, None] * axis[None, :]).as_matrix()
                    out[:, s:s + 3] = Rotation.from_matrix(np.einsum('nij,njk->nik', R_base, R_twist)).as_rotvec()
                col += 1
            else:
                s, sz = spec['start'], spec['size']
                out[:, s:s + sz] = ch[:, col:col + sz]
                col += sz
        return out


def initial_compact_support_surface(points, names, torso_binding, cycle_range):
    """Initialize a finite support centered on the upper-back cycle band.

    Covers the median upper-back contact band across the active cycle so every
    initial active frame intersects the finite footprint while avoiding an
    oversized flat table that blocks hip flexion.
    """
    from exercise_motion_pkg.render_geometry import native_torso_shell_geometry

    geometry = native_torso_shell_geometry(points, names, binding=torso_binding)
    back = np.asarray(geometry['upperBackQuads'], dtype=float).reshape(len(points), -1, 3)
    start, end = int(cycle_range[0]), int(cycle_range[1])
    active_back = back[start:end + 1]
    centers = np.mean(active_back, axis=1)
    central = np.median(centers, axis=0)
    anchor = start + int(np.argmin(np.linalg.norm(centers - central, axis=1)))
    # Cover the active upper-back center sweep plus a compact pad margin so
    # every active frame has a finite intersection on initialization.
    xz_min = np.min(centers[:, (0, 2)], axis=0)
    xz_max = np.max(centers[:, (0, 2)], axis=0)
    center_xz = 0.5 * (xz_min + xz_max)
    center = np.array([
        float(center_xz[0]),
        float(np.min(active_back[anchor - start, :, 1])),
        float(center_xz[1]),
    ], dtype=float)
    sweep_half = 0.5 * (xz_max - xz_min)
    half_extents = np.clip(sweep_half + 0.05, 0.08, 0.22)
    surface = {
        'center': center,
        'normal': np.array([0., 1., 0.], dtype=float),
        'axisU': np.array([1., 0., 0.], dtype=float),
        'halfExtents': half_extents,
    }
    return anchor, surface


def _unpack_surface_vector(vec):
    rot = Rotation.from_rotvec(vec[3:6]).as_matrix()
    return {
        'center': vec[:3].tolist(),
        'normal': rot[:, 1].tolist(),
        'axisU': rot[:, 0].tolist(),
        'halfExtents': vec[6:8].tolist(),
    }


def _knee_hinge_residuals(pts, knee_hinge_refs):
    parts = []
    limit_h = np.deg2rad(8.0)
    for ih, ik, ia, ref_n, valid_h in knee_hinge_refs:
        uc = pts[valid_h, ih] - pts[valid_h, ik]
        vc = pts[valid_h, ia] - pts[valid_h, ik]
        nc = np.cross(uc, vc)
        nc /= np.maximum(np.linalg.norm(nc, axis=-1, keepdims=True), 1e-12)
        dot_h = np.clip(np.sum(nc * ref_n[valid_h], axis=-1), -1.0, 1.0)
        ang_h = np.arccos(dot_h)
        parts.append(np.maximum(0.0, ang_h - limit_h) * 180.0)
    return parts


def solve_coupled_smooth_proposal(
    *,
    layout,
    initial_state,
    rig,
    payload,
    source_audit,
    cyclic,
    cursors,
    floor_y,
    fit_contact_pinned,
    source_projection_constraint,
    trajectory_fit_target,
    trajectory_fit_limit,
    gate_articulation_reference,
    support_articulation_reference,
    equipment,
    production_sampling_rig,
    bind_material_state,
    material_tracks=None,
    foot_scale=None,
    anatomy_reference=None,
    direction_authority=None,
    fps=30.0,
    hold_weights=None,
    settling_limit=None,
    deadline=None,
    harmonics=5,
    max_nfev=35,
):
    """Jointly optimize smooth (symmetric/cyclic) pose, compact bench, and anchors.

    Uses a block-sparse, GPU-batched analytical/FD Jacobian so:
      - all torso-mode perturbations evaluate native torso clearance in ONE
        batched CUDA pass on the GPU,
      - surface perturbations reuse the precomputed torso mesh and skip foot/pose,
      - leg-mode perturbations reuse the cached torso clearance (0 ms).
    """
    from exercise_motion_pkg.body_surface_geometry import (
        check_native_torso_surface_contact_clearance,
        evaluate_contact_patch,
    )
    from exercise_motion_pkg.kinematic_policy import ANATOMY_FIT_MARGIN
    from exercise_motion_pkg.anatomy_constraints import ARTICULATIONS, angles
    from exercise_motion_pkg.fit_observations import (
        SUPPORT_ARTICULATION_MINIMUM_PRESERVED_RATIO, _source_foot_pose_constraint,
        body_relative_points,
    )
    from exercise_motion_pkg.fit_constraints import _source_support_relative_fit_rows
    from exercise_motion_pkg.coupled_feasibility import coupled_source_support_margins
    from exercise_motion_pkg.equipment_constraints import grip_residual
    from exercise_motion_pkg.shoe_geometry import foot_scale_from_pose, shoe_vertices
    from exercise_motion_pkg.shoe_regions import shoe_triangles
    from exercise_motion_pkg.native_foot_geometry import native_foot_marker_world
    from exercise_motion_pkg.material_axes import material_axes
    from exercise_motion_pkg.render_geometry import NATIVE_SHOE_SOLE_RING_VERTICES as _NATIVE_SHOE_SOLE_RING_VERTICES

    started = monotonic()
    initial_state = layout._validate(initial_state).copy()
    init_q, init_surface, init_act = layout.unpack(initial_state)
    names = list(rig.names)
    count = layout.frame_count
    execution = payload.get('canonicalExecution') or {}
    mirror_arms = bool(
        isinstance(equipment, dict)
        and equipment.get('handRelationship') == 'rigid_pair'
        and equipment.get('distanceSource') == 'body_supported_rigid_bar_evidence'
        and execution.get('legs') == 'mirrored'
        and execution.get('torso') in {'sagittal', 'support_aligned'}
        and execution.get('arms') != 'unconstrained'
    )

    basis = CoupledSmoothBasis(
        rig, init_q, cyclic=cyclic, execution=execution,
        mirror_arms=mirror_arms, harmonics=harmonics,
    )
    # Solve torso + legs + bench first (arms do not affect feet, bench, or
    # support-relative trajectory); then solve mirrored/rigid-bar arms in a
    # fast dedicated pass (~0.5 s) so Jacobian width stays minimal.
    active_spatial = [i for i, g in enumerate(basis.channel_groups) if g in {'torso', 'legs'}]
    arm_spatial = [i for i, g in enumerate(basis.channel_groups) if g == 'arms']
    n_pose = basis.mode_count * len(active_spatial)

    state_lower, state_upper = layout.bounds()
    surf_start, surf_stop = layout.pose_size, layout.timing_start
    mat_start, mat_stop = layout.timing_end, layout.size
    n_surf = surf_stop - surf_start
    n_mat = mat_stop - mat_start

    # Compact bench initialization inside contract bounds.
    s0 = initial_state[surf_start:surf_stop].copy()
    s0[6:8] = np.clip(s0[6:8], 0.06, 0.11)

    c_active0 = basis.base_coeffs[:, active_spatial].copy()
    # Evaluate BOTH sides for native shoe orientation / roll even when mirrored_legs
    # is True, because referenceBoneSides can carry asymmetric source twist.
    pinned_sides = []
    for side in ('left', 'right'):
        ai = names.index(side + '_ankle') if (side + '_ankle') in names else -1
        fi = names.index(side + '_foot') if (side + '_foot') in names else -1
        if ai >= 0 and fi >= 0 and np.any(fit_contact_pinned[:, ai]):
            pinned_sides.append((side, ai, fi, np.flatnonzero(fit_contact_pinned[:, ai])))
    active_sides = pinned_sides

    # Decision vector: [pose_coeffs (n_pose), surface (8)].
    # Inferred material anchors are solved in closed form from the exact native
    # contact patch point (triangleIndex + barycentric) after pose convergence.
    x0 = np.r_[c_active0.ravel(), s0]
    lb = np.full_like(x0, -np.inf)
    ub = np.full_like(x0, np.inf)
    lb[n_pose:n_pose + n_surf] = state_lower[surf_start:surf_stop]
    ub[n_pose:n_pose + n_surf] = state_upper[surf_start:surf_stop]
    # Bound bench tilt <= ~32 deg and compact extents <= 0.35 m for physical plausibility.
    lb[n_pose + 3:n_pose + 6] = np.maximum(lb[n_pose + 3:n_pose + 6], -0.56)
    ub[n_pose + 3:n_pose + 6] = np.minimum(ub[n_pose + 3:n_pose + 6], 0.56)
    ub[n_pose + 6:n_pose + 8] = np.minimum(ub[n_pose + 6:n_pose + 8], 0.35)
    x0 = np.clip(x0, lb + 1e-7, ub - 1e-7)

    # Precompute static reference quantities.
    torso_binding = layout.source_torso_binding
    active_frames = np.flatnonzero(init_act >= 0.5).tolist()
    cursors_arr = np.asarray(cursors, dtype=float)
    foot_geom_sides = (payload.get('nativeFootGeometry') or {}).get('sides') or {}
    init_pts = rig.decode(init_q)
    resolved_foot_scale = (
        float(foot_scale) if foot_scale is not None and np.isfinite(float(foot_scale)) and float(foot_scale) > 0.
        else float(foot_scale_from_pose(init_pts[0], names))
    )
    triangles = shoe_triangles()

    # Map each pinned side to its native material episode (triangleIndex + barycentric)
    # so both the optimization residual and final anchor alignment match
    # _native_foot_material_contact_residuals exactly.
    side_material_episodes = {}
    if isinstance(material_tracks, dict):
        for side in ('left', 'right'):
            track = material_tracks.get(side)
            if not isinstance(track, dict):
                continue
            for ep in track.get('episodes') or ():
                if (isinstance(ep, dict) and ep.get('mode') == 'stationary'
                        and ep.get('regionRole') == 'full_sole'
                        and 'triangleIndex' in ep and 'barycentric' in ep):
                    side_material_episodes[side] = {
                        'wholeClip': ep.get('startFrame') == 0 and ep.get('endFrame') == count - 1,
                        'anchorId': ep.get('anchorId'),
                        'primitiveId': ep['primitiveId'],
                        'triangleIndex': int(ep['triangleIndex']),
                        'barycentric': np.asarray(ep['barycentric'], dtype=float),
                        'surfaceNormal': np.asarray(ep['surfaceNormal'], dtype=float),
                        'planeOffsetMeters': float(ep['planeOffsetMeters']),
                    }
                    break

    # Precompute source knee envelope bounds (per knee) and elbow articulation refs.
    knee_refs = []
    elbow_refs = []
    ref_for_artic = support_articulation_reference if support_articulation_reference is not None else gate_articulation_reference
    if gate_articulation_reference is not None:
        ref_pts = np.asarray(gate_articulation_reference, dtype=float)
        for label, a, b, c, _ in ARTICULATIONS:
            if label.endswith('_knee') and {a, b, c}.issubset(names):
                ia, ib, ic = names.index(a), names.index(b), names.index(c)
                ref_ang = angles(ref_pts[:, ia], ref_pts[:, ib], ref_pts[:, ic])
                knee_refs.append((label, ia, ib, ic, float(np.min(ref_ang)), float(np.max(ref_ang)), float(np.ptp(ref_ang))))
    if ref_for_artic is not None:
        eref_pts = np.asarray(ref_for_artic, dtype=float)
        for label, a, b, c, _ in ARTICULATIONS:
            if label.endswith('_elbow') and {a, b, c}.issubset(names):
                ia, ib, ic = names.index(a), names.index(b), names.index(c)
                ref_ang = angles(eref_pts[:, ia], eref_pts[:, ib], eref_pts[:, ic])
                elbow_refs.append((label, ia, ib, ic, ref_ang, float(np.ptp(ref_ang))))

    # Precompute calibrated sourceFootRay targets (from fixed source constraint!).
    base_sampling = production_sampling_rig(init_q)
    bound_spc = _source_foot_pose_constraint(source_projection_constraint, sampling_rig=base_sampling)
    proj = np.asarray(source_projection_constraint['projection'], dtype=float) if source_projection_constraint.get('available') else None
    ray_targets = {}
    for row in bound_spc.get('sourceFootRayObservations') or ():
        side = row.get('motionSide')
        if side in ('left', 'right') and 'targetRay' in row:
            ray_targets.setdefault(side, []).append(
                (int(row['leftFrame']), int(row['rightFrame']), float(row['alpha']),
                 np.asarray(row['targetRay'], dtype=float))
            )

    has_support_rel = bool(source_projection_constraint.get('supportRelativeObservations'))
    has_grip = bool(isinstance(equipment, dict) and equipment.get('handRelationship') == 'rigid_pair' and equipment.get('available'))
    target_pts = None if trajectory_fit_target is None else np.asarray(trajectory_fit_target, dtype=float)
    target_lim = float(trajectory_fit_limit) if trajectory_fit_limit and trajectory_fit_limit > 0 else 0.02

    # Base sampling rig template for fast native material axes (no deepcopy per eval).
    template_sampling = dict(base_sampling)
    torso_col_indices = [idx for idx, sp in enumerate(active_spatial) if basis.channel_groups[sp] == 'torso']
    leg_col_indices = [idx for idx, sp in enumerate(active_spatial) if basis.channel_groups[sp] == 'legs']
    torso_leg_indices = torso_col_indices + leg_col_indices

    # Precompute exact body-relative settling weights & normalization matching
    # controlled_motion.weighted_settling_speed identically.
    settling_hw = None
    settling_denom = 1.0
    if hold_weights is not None and settling_limit is not None and float(settling_limit) > 0.:
        hw = np.asarray(hold_weights, dtype=float)
        if hw.ndim == 3 and hw.shape[0] == count - 1:
            settling_hw = hw
            settling_denom = float(np.sqrt(max(float(np.sum(hw)) * 3.0, 1.0)))
        elif hw.ndim == 2 and hw.shape[0] == count - 1:
            settling_hw = hw[:, :, None]
            settling_denom = float(np.sqrt(max(float(np.sum(hw)) * 3.0, 1.0)))
        elif hw.ndim == 1 and len(hw) == count - 1:
            settling_hw = hw[:, None, None]
            settling_denom = float(np.sqrt(max(float(np.sum(hw)) * len(names) * 3.0, 1.0)))

    def unpack_x(x):
        coeffs = basis.base_coeffs.copy()
        coeffs[:, active_spatial] = x[:n_pose].reshape(basis.mode_count, len(active_spatial))
        q = basis.decode(coeffs)
        surf_vec = x[n_pose:n_pose + n_surf]
        state = initial_state.copy()
        state[:layout.pose_size] = q.ravel()
        state[surf_start:surf_stop] = surf_vec
        return coeffs, q, surf_vec, state

    from exercise_motion_pkg.fitting.anatomy.repair_residuals import repair_residuals
    anatomy_margin = max(float(ANATOMY_FIT_MARGIN) * 10.0, 0.001)

    # Precompute reference knee hinge plane normals for fast (<0.5 ms) hinge-direction guard.
    knee_hinge_refs = []
    if support_articulation_reference is not None:
        sref = np.asarray(support_articulation_reference, dtype=float)
        for side in ('left', 'right'):
            if all(f'{side}_{p}' in names for p in ('hip', 'knee', 'ankle')):
                ih, ik, ia = (names.index(f'{side}_{p}') for p in ('hip', 'knee', 'ankle'))
                u0 = sref[:, ih] - sref[:, ik]
                v0 = sref[:, ia] - sref[:, ik]
                n0 = np.cross(u0, v0)
                nn0 = np.linalg.norm(n0, axis=-1, keepdims=True)
                valid_h = (nn0[:, 0] > 1e-6)
                if np.any(valid_h):
                    knee_hinge_refs.append((ih, ik, ia, n0 / np.maximum(nn0, 1e-12), valid_h))

    # Flat index partition of x for block-sparse GPU-batched Jacobian assembly.
    n_sp = len(active_spatial)
    torso_x_indices = [m * n_sp + idx for m in range(basis.mode_count) for idx in torso_col_indices]
    leg_x_indices = [m * n_sp + idx for m in range(basis.mode_count) for idx in leg_col_indices]
    surf_x_indices = list(range(n_pose, n_pose + n_surf))

    def _torso_res_from_arrays(distances, clearance):
        # Target 0.6 mm interior inside the 2.0 mm hard limit so every keyframe
        # and dense quarter-frame clears ±2.0 mm with wide margin.
        b_clear = np.where(np.isfinite(clearance), np.minimum(0.0, clearance + 0.0006), 0.0) * 8000.0
        b_gap = np.where(np.isfinite(distances), np.maximum(0.0, np.abs(distances) - 0.0006), 0.05) * 8000.0
        return np.concatenate((b_clear, b_gap))

    def _eval_foot_block(q, pts):
        if not active_sides:
            return np.empty(0, dtype=float)
        f_parts = []
        rig_view = {**template_sampling, 'coordinates': q}
        axes = material_axes(rig_view, np.arange(count, dtype=float), wrap=cyclic, coordinates=q)
        for side, ai, fi, frames_idx in active_sides:
            ank = pts[frames_idx, ai]
            ft = pts[frames_idx, fi]
            ank_mean = np.mean(ank, axis=0, keepdims=True)
            f_parts.append(((ank - ank_mean) * 5500.0).ravel())
            side_g = foot_geom_sides.get(side)
            if side_g is not None and side in axes:
                side_ax = axes[side][frames_idx]
                vec = ft - ank
                fwd = vec / np.maximum(np.linalg.norm(vec, axis=1, keepdims=True), 1e-9)
                lat = side_ax - fwd * np.sum(side_ax * fwd, axis=1, keepdims=True)
                lat /= np.maximum(np.linalg.norm(lat, axis=1, keepdims=True), 1e-9)
                ep = side_material_episodes.get(side)
                if ep is not None:
                    shoes = shoe_vertices(
                        ank, ft, lat, None, resolved_foot_scale,
                        native_geometry=side_g,
                    )
                    normal = ep['surfaceNormal']
                    plane_offset = ep['planeOffsetMeters']
                    sole_verts = shoes[:, _NATIVE_SHOE_SOLE_RING_VERTICES]
                    f_parts.append(((np.einsum('fvc,c->fv', sole_verts, normal) - plane_offset) * 2000.0).ravel())
                    f_parts.append(np.minimum(np.min(shoes @ normal - plane_offset, axis=1), 0.) * 2500.0)
                    prim = ep['primitiveId']
                    mat_pt = evaluate_contact_patch(
                        {prim: {'vertices': shoes, 'triangles': triangles}},
                        {'primitiveId': prim, 'points': [{'triangleIndex': ep['triangleIndex'], 'barycentric': ep['barycentric'].tolist()}]},
                    )[:, 0]
                    f_parts.append(((mat_pt - np.mean(mat_pt, axis=0, keepdims=True)) * 3500.0).ravel())
                    # Canonical playback measures pivot drift from the first
                    # sample, not the episode centroid. Keep both objectives:
                    # opposite deviations from the mean can double the drift.
                    if (execution.get('stance') == 'stationary_bilateral'
                            and len(frames_idx) == count and ep['wholeClip']):
                        f_parts.append(((mat_pt - mat_pt[0]) * 5500.0).ravel())
                else:
                    heel, toe = native_foot_marker_world(ank, ft, side_ax, side_g)
                    if floor_y is not None:
                        f_parts.append((heel[:, 1] - float(floor_y)) * 1800.0)
                        f_parts.append((toe[:, 1] - float(floor_y)) * 1800.0)
                    f_parts.append(((toe - np.mean(toe, axis=0, keepdims=True)) * 2200.0).ravel())
                    f_parts.append(((heel - np.mean(heel, axis=0, keepdims=True)) * 1800.0).ravel())
                f_parts.append(side_ax[:, 1] * 1200.0)
                if proj is not None and side in ray_targets:
                    _, toe = native_foot_marker_world(ank, ft, side_ax, side_g)
                    v3 = toe - ank
                    v2 = v3 @ proj.T
                    v2n = v2 / np.maximum(np.linalg.norm(v2, axis=-1, keepdims=True), 1e-9)
                    tgt_mean = np.mean([r[3] for r in ray_targets[side]], axis=0)
                    tgt_mean /= max(float(np.linalg.norm(tgt_mean)), 1e-9)
                    sin_err = v2n[:, 0] * tgt_mean[1] - v2n[:, 1] * tgt_mean[0]
                    f_parts.append(sin_err * 40.0)
            else:
                f_parts.append(((ft - np.mean(ft, axis=0, keepdims=True)) * 1500.0).ravel())
        return np.concatenate(f_parts)

    def _eval_pose_rest_block(pts):
        parts = []
        # 3. Exact sourceSupportTrajectory (2-D path RMS + minimum travel retention!).
        if has_support_rel:
            parts.append(_source_support_relative_fit_rows(pts, source_projection_constraint) * 6.0)
            ss_margins = coupled_source_support_margins(pts, source_projection_constraint)
            if ss_margins is not None and len(ss_margins) >= 1:
                parts.append(np.maximum(0.0, 0.15 - ss_margins[:1]) * 120.0)
                if len(ss_margins) > 1:
                    parts.append(np.maximum(0.0, 0.18 - ss_margins[1:]) * 140.0)

        # 4. Exact trajectoryFitTarget RMS: strong hinge above 85% of hard limit + mild pull inside.
        if target_pts is not None:
            diff = (pts - target_pts).ravel()
            rms_ratio = float(np.linalg.norm(diff)) / (target_lim * np.sqrt(pts.size))
            weight_rms = 18.0 + (220.0 * max(0.0, rms_ratio - 0.85))
            parts.append(diff / (target_lim * np.sqrt(pts.size)) * weight_rms)

        # 5. Exact anatomy (spine deviation, torso bend, span variation) & knee hinge margins!
        if anatomy_reference is not None:
            anat_err, _ = repair_residuals(
                pts, names, reference=anatomy_reference, margin=anatomy_margin,
            )
            parts.append(anat_err.ravel() * 3500.0)
        if knee_hinge_refs:
            parts.extend(_knee_hinge_residuals(pts, knee_hinge_refs))

        # 6. Source knee envelope & excursion preservation.
        if knee_refs:
            tol_rad = np.deg2rad(1.0)
            for _, ia, ib, ic, ref_min, ref_max, ref_rng in knee_refs:
                cand_ang = angles(pts[:, ia], pts[:, ib], pts[:, ic])
                parts.append(np.maximum(0.0, (ref_min - tol_rad) - cand_ang) * 80.0)
                parts.append(np.maximum(0.0, cand_ang - (ref_max + tol_rad)) * 80.0)
                if ref_rng > np.deg2rad(20.0):
                    min_rng = SUPPORT_ARTICULATION_MINIMUM_PRESERVED_RATIO * ref_rng * 1.03
                    parts.append(np.array([max(0.0, min_rng - float(np.ptp(cand_ang))) * 80.0]))

        # 7. Exact body-relative settling velocity residual (exact Gauss-Newton Hessian!).
        if settling_hw is not None:
            rel = body_relative_points(pts, names)
            v_settle = (np.diff(rel, axis=0) * float(fps) * settling_hw).ravel() / settling_denom
            spd = float(np.linalg.norm(v_settle))
            s_lim = float(settling_limit)
            w_settle = 50.0 + 3500.0 * max(0.0, spd / s_lim - 0.88)
            parts.append(v_settle * w_settle)

        # 8. Mild jerk regularization.
        parts.append(np.diff(pts, n=3, axis=0).ravel() * 30.0)
        return np.concatenate(parts)

    # Stage 1a: fast keyframe solve (73 frames) for coarse convergence,
    # Stage 1b: full dense 4x quarter-frame polish (292 frames) for zero subframe bench gaps.
    dense_active = list(range(len(cursors_arr)))
    best = {'cost': np.inf, 'x': x0.copy(), 'evals': 0}

    def run_stage(x_start, eval_cursors, eval_active, stage_nfev, stage_deadline):
        n_eval_f = len(eval_active)
        stage_evals = [0]

        def eval_all(x):
            coeffs, q, surf_vec, _ = unpack_x(x)
            pts = rig.decode(q)
            f_res = _eval_foot_block(q, pts)
            surf_dict = _unpack_surface_vector(surf_vec)
            pts_eval = pts if eval_cursors is None else rig.decode(basis.decode(coeffs, cursors=eval_cursors))
            dists, clears, mesh = check_native_torso_surface_contact_clearance(
                pts_eval, names, surf_dict, eval_active,
                torso_binding=torso_binding, return_arrays=True,
            )
            t_res = _torso_res_from_arrays(dists, clears)
            r_res = _eval_pose_rest_block(pts)
            res = np.concatenate((f_res, t_res, r_res))
            return res, f_res, t_res, r_res, pts_eval, mesh

        def stage_residual(x):
            if stage_deadline is not None and monotonic() >= stage_deadline:
                raise TimeoutError('coupled smooth proposal deadline exceeded')
            stage_evals[0] += 1
            res, _, _, _, _, _ = eval_all(x)
            cost = 0.5 * float(np.dot(res, res))
            if cost < best['cost']:
                best['cost'] = cost
                best['x'] = x.copy()
            return res

        def stage_jac(x):
            if stage_deadline is not None and monotonic() >= stage_deadline:
                raise TimeoutError('coupled smooth proposal deadline exceeded')
            r0, f0, t0, rest0, pts_eval0, mesh0 = eval_all(x)
            n_f0, n_t0 = len(f0), len(t0)
            m_res = len(r0)
            n_var = len(x)
            J = np.zeros((m_res, n_var), dtype=float)
            surf_dict0 = _unpack_surface_vector(x[n_pose:n_pose + n_surf])

            def step_for(j):
                h = 1e-4 * max(1.0, abs(float(x[j])))
                if x[j] + h > ub[j]:
                    h = -h
                return h

            # 1. Batch ALL torso pose perturbations into ONE single GPU clearance call!
            if torso_x_indices:
                pts_batch = []
                torso_steps = []
                torso_fr = []
                for j in torso_x_indices:
                    h = step_for(j)
                    xp = x.copy()
                    xp[j] += h
                    coeffs_p, q_p, _, _ = unpack_x(xp)
                    pts_p = rig.decode(q_p)
                    pts_eval_p = pts_p if eval_cursors is None else rig.decode(basis.decode(coeffs_p, cursors=eval_cursors))
                    pts_batch.append(pts_eval_p)
                    torso_steps.append((j, h))
                    torso_fr.append((_eval_foot_block(q_p, pts_p), _eval_pose_rest_block(pts_p)))
                big_pts = np.concatenate(pts_batch, axis=0)
                big_dists, big_clears, _ = check_native_torso_surface_contact_clearance(
                    big_pts, names, surf_dict0, list(range(len(big_pts))),
                    torso_binding=torso_binding, return_arrays=True,
                )
                for k, ((j, h), (fp, rp)) in enumerate(zip(torso_steps, torso_fr)):
                    s0_i, s1_i = k * n_eval_f, (k + 1) * n_eval_f
                    tp = _torso_res_from_arrays(big_dists[s0_i:s1_i], big_clears[s0_i:s1_i])
                    J[:n_f0, j] = (fp - f0) / h
                    J[n_f0:n_f0 + n_t0, j] = (tp - t0) / h
                    J[n_f0 + n_t0:, j] = (rp - rest0) / h

            # 2. Leg pose perturbations: torso clearance is IDENTICAL (0 ms!).
            for j in leg_x_indices:
                h = step_for(j)
                xp = x.copy()
                xp[j] += h
                _, q_p, _, _ = unpack_x(xp)
                pts_p = rig.decode(q_p)
                fp = _eval_foot_block(q_p, pts_p)
                rp = _eval_pose_rest_block(pts_p)
                J[:n_f0, j] = (fp - f0) / h
                J[n_f0 + n_t0:, j] = (rp - rest0) / h

            # 3. Surface perturbations: foot & pose are IDENTICAL (0 ms!) and torso mesh is REUSED!
            for j in surf_x_indices:
                h = step_for(j)
                xp = x.copy()
                xp[j] += h
                surf_p = _unpack_surface_vector(xp[n_pose:n_pose + n_surf])
                dp, cp, _ = check_native_torso_surface_contact_clearance(
                    pts_eval0, names, surf_p, eval_active,
                    torso_binding=torso_binding, return_arrays=True,
                    _precomputed_mesh=mesh0,
                )
                tp = _torso_res_from_arrays(dp, cp)
                J[n_f0:n_f0 + n_t0, j] = (tp - t0) / h

            return J

        init_r = stage_residual(x_start)
        init_c = 0.5 * float(np.dot(init_r, init_r))
        best['cost'] = init_c
        best['x'] = x_start.copy()
        try:
            sol = least_squares(
                stage_residual, x_start, jac=stage_jac, bounds=(lb, ub),
                max_nfev=int(stage_nfev), ftol=1e-4, xtol=1e-4,
            )
            best['evals'] += int(sol.nfev)
            return sol.x, init_c, float(sol.cost), int(sol.nfev)
        except TimeoutError:
            best['evals'] += int(stage_evals[0])
            return best['x'].copy(), init_c, float(best['cost']), int(stage_evals[0])

    # Always reserve 5.0 s for Stage 2 (arms/grip/elbow) when needed.
    arm_reserve = 5.0 if (has_grip and arm_spatial) else 0.0
    stage1_deadline = (None if deadline is None
                       else max(monotonic() + 5.0, deadline - arm_reserve))
    half_deadline = (None if stage1_deadline is None
                     else min(stage1_deadline, monotonic() + 0.52 * max(5.0, stage1_deadline - monotonic())))
    x_mid, init_cost, mid_cost, nfev1 = run_stage(
        x0, None, active_frames, max(24, int(max_nfev * 0.60)), half_deadline,
    )
    if stage1_deadline is None or monotonic() + 3.0 < stage1_deadline:
        x_opt, _, final_cost, nfev2 = run_stage(
            x_mid, cursors_arr, dense_active, max(16, int(max_nfev * 0.40)), stage1_deadline,
        )
    else:
        x_opt, final_cost, nfev2 = x_mid, mid_cost, 0

    coeffs, q_opt, surf_opt, state_opt = unpack_x(x_opt)

    # Stage 2 (fast, ~0.8 s): optimize mirrored/rigid-bar arm modes for exact grip spacing,
    # source elbow articulation preservation, settling, and trajectory fidelity.
    arm_nfev = 0
    if (has_grip or elbow_refs) and arm_spatial:
        a0 = coeffs[:, arm_spatial].ravel()
        arm_indices = [i for i, nm in enumerate(names)
                       if any(nm.endswith('_' + s) for s in _BILATERAL_ARM_PREFIXES)]

        def arm_residual(a):
            c_try = coeffs.copy()
            c_try[:, arm_spatial] = a.reshape(basis.mode_count, len(arm_spatial))
            pts_try = rig.decode(basis.decode(c_try))
            a_parts = []
            if has_grip:
                a_parts.append(grip_residual(pts_try, names, equipment).ravel() * 500.0)
            if elbow_refs:
                for _, ia, ib, ic, ref_ang, ref_rng in elbow_refs:
                    cand_ang = angles(pts_try[:, ia], pts_try[:, ib], pts_try[:, ic])
                    a_parts.append((cand_ang - ref_ang) * 18.0)
                    if ref_rng > np.deg2rad(10.0):
                        min_rng = SUPPORT_ARTICULATION_MINIMUM_PRESERVED_RATIO * ref_rng * 1.15
                        a_parts.append(np.array([max(0.0, min_rng - float(np.ptp(cand_ang))) * 120.0]))
            if target_pts is not None and arm_indices:
                a_parts.append(((pts_try[:, arm_indices] - target_pts[:, arm_indices]) * 18.0).ravel())
            if anatomy_reference is not None:
                arm_anat, _ = repair_residuals(
                    pts_try, names, reference=anatomy_reference, margin=anatomy_margin,
                )
                a_parts.append(arm_anat.ravel() * 3500.0)
            if settling_hw is not None:
                rel_try = body_relative_points(pts_try, names)
                v_s = (np.diff(rel_try, axis=0) * float(fps) * settling_hw).ravel() / settling_denom
                spd_s = float(np.linalg.norm(v_s))
                w_s = 50.0 + 3500.0 * max(0.0, spd_s / float(settling_limit) - 0.88)
                a_parts.append(v_s * w_s)
            if arm_indices:
                a_parts.append((np.diff(pts_try[:, arm_indices], n=3, axis=0) * 40.0).ravel())
            return np.concatenate(a_parts)

        try:
            arm_sol = least_squares(arm_residual, a0, max_nfev=20, diff_step=1e-4, ftol=1e-4, xtol=1e-4)
            arm_nfev = int(arm_sol.nfev)
            coeffs[:, arm_spatial] = arm_sol.x.reshape(basis.mode_count, len(arm_spatial))
            q_opt = basis.decode(coeffs)
            state_opt[:layout.pose_size] = q_opt.ravel()
        except (ValueError, np.linalg.LinAlgError):
            pass

    # Closed-form exact alignment of inferred material anchor targets to the
    # optimized native contact patch point (triangleIndex + barycentric) so
    # keyframe and dense playback material contact starts at ~0.0 mm!
    if n_mat > 0 and active_sides:
        pts_opt = rig.decode(q_opt)
        rig_view = {**template_sampling, 'coordinates': q_opt}
        axes_opt = material_axes(rig_view, np.arange(count, dtype=float), wrap=cyclic, coordinates=q_opt)
        for idx, anchor_item in enumerate(layout.material_anchors):
            side = anchor_item['side']
            ai = names.index(side + '_ankle')
            fi = names.index(side + '_foot')
            frames_idx = np.flatnonzero(fit_contact_pinned[:, ai])
            side_g = foot_geom_sides.get(side)
            if len(frames_idx) and side_g is not None and side in axes_opt:
                ank = pts_opt[frames_idx, ai]
                ft = pts_opt[frames_idx, fi]
                side_ax = axes_opt[side][frames_idx]
                ep = side_material_episodes.get(side)
                if ep is not None:
                    vec = ft - ank
                    fwd = vec / np.maximum(np.linalg.norm(vec, axis=1, keepdims=True), 1e-9)
                    lat = side_ax - fwd * np.sum(side_ax * fwd, axis=1, keepdims=True)
                    lat /= np.maximum(np.linalg.norm(lat, axis=1, keepdims=True), 1e-9)
                    shoes = shoe_vertices(
                        ank, ft, lat, None, resolved_foot_scale,
                        native_geometry=side_g,
                    )
                    prim = ep['primitiveId']
                    mat_pt = evaluate_contact_patch(
                        {prim: {'vertices': shoes, 'triangles': triangles}},
                        {'primitiveId': prim, 'points': [{'triangleIndex': ep['triangleIndex'], 'barycentric': ep['barycentric'].tolist()}]},
                    )[:, 0]
                    target_mean = np.mean(mat_pt, axis=0)
                else:
                    _, toe = native_foot_marker_world(ank, ft, side_ax, side_g)
                    target_mean = np.mean(toe, axis=0)
                normal = np.asarray(anchor_item['surfaceNormal'], dtype=float)
                ref = np.eye(3)[np.argmin(np.abs(normal))]
                first = np.cross(normal, ref); first /= np.linalg.norm(first)
                second = np.cross(normal, first)
                delta = target_mean - np.asarray(anchor_item['targetWorld'], dtype=float)
                d0 = float(np.clip(delta @ first, state_lower[mat_start + 2 * idx], state_upper[mat_start + 2 * idx]))
                d1 = float(np.clip(delta @ second, state_lower[mat_start + 2 * idx + 1], state_upper[mat_start + 2 * idx + 1]))
                state_opt[mat_start + 2 * idx] = d0
                state_opt[mat_start + 2 * idx + 1] = d1

    state_opt = layout._validate(state_opt)
    bind_material_state(state_opt)
    return state_opt, {
        'status': 'completed',
        'elapsedSeconds': round(monotonic() - started, 3),
        'nfev': int(nfev1 + nfev2),
        'armNfev': int(arm_nfev),
        'initialCost': float(init_cost),
        'finalCost': float(final_cost),
        'harmonics': int(harmonics),
        'modeCount': int(basis.mode_count),
        'spatialChannels': int(len(active_spatial)),
        'variableCount': int(len(x0)),
        'sagittalTorso': basis.sagittal_torso,
        'mirroredLegs': basis.mirrored_legs,
        'mirroredArms': basis.mirrored_arms,
    }


def solve_coupled_ground_smooth_proposal(
    *,
    initial_coordinates,
    rig,
    payload,
    cyclic,
    floor_y,
    inferred_anchor_authorities,
    native_foot_tracks,
    source_projection_constraint,
    trajectory_fit_target,
    trajectory_fit_limit,
    gate_articulation_reference,
    support_articulation_reference,
    production_sampling_rig,
    foot_scale=None,
    anatomy_reference=None,
    fps=30.0,
    hold_weights=None,
    settling_limit=None,
    deadline=None,
    harmonics=8,
    max_nfev=15,
):
    """Smooth periodic/cosine coupled ground-contact proposal for FixedRig.

    Optimizes pelvis and leg channels jointly in ``CoupledSmoothBasis``
    (preserving unilateral asymmetry when not declared mirrored) against:
      - IK reach envelope (catching ``ContactFootIKUnreachable``),
      - qualified inferred stationary ankle episodes (stored + 4x dense),
      - native height-only material shoe residuals (``verticalOnly``),
      - rendered shoe floor penetration & joint floor clearance (4x dense),
      - observed camera foot heading (``sourceFootRay`` via ``SourceFootMarkerSampler``),
      - trajectory RMS, anatomy, knee hinge/excursion, settling, and smoothness.
    """
    from exercise_motion_pkg.fitting.anatomy.repair_residuals import repair_residuals
    from exercise_motion_pkg.contact_sampling import ContactFootIKUnreachable
    from exercise_motion_pkg.contact_interpolation import native_height_material_plane_residuals
    from exercise_motion_pkg.kinematic_policy import ANATOMY_FIT_MARGIN
    from exercise_motion_pkg.anatomy_constraints import ARTICULATIONS, angles, body_scale
    from exercise_motion_pkg.fit_observations import (
        SUPPORT_ARTICULATION_MINIMUM_PRESERVED_RATIO, _source_foot_pose_constraint,
        body_relative_points,
    )
    from exercise_motion_pkg.shoe_geometry import foot_scale_from_pose, shoe_vertices
    from exercise_motion_pkg.native_foot_observations import SourceFootMarkerSampler, projected_foot_vectors
    from exercise_motion_pkg.quarter_frame_playback import seam_velocity_excess
    from exercise_motion_pkg.rig_coordinates import PLAYBACK_CONTACT_LIMIT_METERS
    from exercise_motion_pkg.kinematic_policy import PLAYBACK_FLOOR_LIMIT_METERS
    from exercise_motion_pkg.rig_sampling import sample_rig
    from exercise_motion_pkg.render_geometry import NATIVE_SHOE_SOLE_RING_VERTICES as _NATIVE_SHOE_SOLE_RING_VERTICES

    started = monotonic()
    q0 = np.asarray(initial_coordinates, dtype=float).reshape(-1, rig.width)
    count = len(q0)
    names = list(rig.names)
    execution = payload.get('canonicalExecution') or {}
    basis = CoupledSmoothBasis(
        rig, q0, cyclic=cyclic, execution=execution,
        mirror_arms=False, harmonics=harmonics,
    )
    leg_and_pelvis = {
        'pelvis', 'left_hip', 'left_knee', 'left_ankle', 'left_foot',
        'right_hip', 'right_knee', 'right_ankle', 'right_foot',
    }
    slot_owner = {slot: names[j] for j, slot in rig.slots.items()}
    active_spatial = []
    col = 0
    for spec in basis.channels:
        kind = spec['kind']
        if kind == 'pelvis_sagittal_trans':
            active_spatial.extend((col, col + 1))
            col += 2
        elif kind in ('pelvis_sagittal_pitch', 'foot_roll'):
            active_spatial.append(col)
            col += 1
        elif kind == 'sagittal_joint':
            col += 1
        elif kind == 'mirrored_pair':
            if slot_owner.get(spec['left']) in leg_and_pelvis:
                active_spatial.extend((col, col + 1, col + 2))
            col += 3
        else:
            s, sz = spec['start'], spec['size']
            if s == 0 or slot_owner.get(s) in leg_and_pelvis:
                active_spatial.extend(range(col, col + sz))
            col += sz

    if not active_spatial:
        return q0.copy(), {'status': 'no_active_spatial_channels', 'nfev': 0, 'elapsedSeconds': 0.0}

    c_active0 = basis.base_coeffs[:, active_spatial].copy()
    x0 = c_active0.ravel()

    base_sampling = dict(production_sampling_rig(q0))
    if isinstance(native_foot_tracks, dict) and native_foot_tracks.get('version') == 2:
        base_sampling['contactFootTracks'] = native_foot_tracks
    base_sampling['_observationWrap'] = bool(cyclic)

    bound_spc = _source_foot_pose_constraint(source_projection_constraint, sampling_rig=base_sampling)
    ray_obs = bound_spc.get('sourceFootRayObservations') or []
    ray_sampler = None
    ray_target_rays = None
    ray_conf = None
    ray_side_masks = {}
    proj = None
    if ray_obs and bound_spc.get('available') and base_sampling.get('materialFrames') is not None:
        proj = np.asarray(bound_spc['projection'], dtype=float)
        ray_sampler = SourceFootMarkerSampler(
            base_sampling, ray_obs, payload.get('nativeFootGeometry'),
            wrap=bool(cyclic), build_pattern=False,
        )
        ray_target_rays = np.asarray([obs['targetRay'] for obs in ray_obs], dtype=float)
        ray_conf = np.asarray([obs['confidenceWeight'] for obs in ray_obs], dtype=float)
        ray_side_masks = {
            side: np.asarray([obs.get('sourceSide') == side for obs in ray_obs], dtype=bool)
            for side in ('left', 'right')
        }

    init_pts = rig.decode(q0)
    resolved_foot_scale = (
        float(foot_scale) if foot_scale is not None and np.isfinite(float(foot_scale)) and float(foot_scale) > 0.
        else float(foot_scale_from_pose(init_pts[0], names))
    )
    foot_geom_sides = (payload.get('nativeFootGeometry') or {}).get('sides') or {}
    span = count if cyclic else count - 1
    dense_cursors = np.arange(span * 4 + int(not cyclic), dtype=float) / 4.0

    # Precompute stationary ankle episodes (both key and dense sample masks).
    ankle_episodes = []
    for auth in (inferred_anchor_authorities or ()):
        if auth.joint_name not in names:
            continue
        ji = names.index(auth.joint_name)
        fit_frames = np.asarray(auth.fit_frames, dtype=int)
        if not len(fit_frames):
            continue
        f_lo, f_hi = int(fit_frames.min()), int(fit_frames.max())
        dense_idx = np.flatnonzero((dense_cursors >= f_lo - 1e-9) & (dense_cursors <= f_hi + 1e-9))
        ankle_episodes.append((auth.joint_name, ji, fit_frames, dense_idx))

    has_vertical_only = (
        isinstance(native_foot_tracks, dict)
        and native_foot_tracks.get('version') == 2
        and any(
            str(ep.get('mode')) == 'verticalOnly'
            for side in ('left', 'right')
            for ep in ((native_foot_tracks.get(side) or {}).get('episodes') or ())
        )
    )
    floor_sides = [
        (side, names.index(f'{side}_ankle'), names.index(f'{side}_foot'))
        for side in ('left', 'right')
        if f'{side}_ankle' in names and f'{side}_foot' in names and side in foot_geom_sides
    ]

    knee_hinge_refs = []
    if support_articulation_reference is not None:
        sref = np.asarray(support_articulation_reference, dtype=float)
        for side in ('left', 'right'):
            if all(f'{side}_{p}' in names for p in ('hip', 'knee', 'ankle')):
                ih, ik, ia = (names.index(f'{side}_{p}') for p in ('hip', 'knee', 'ankle'))
                u0 = sref[:, ih] - sref[:, ik]
                v0 = sref[:, ia] - sref[:, ik]
                n0 = np.cross(u0, v0)
                nn0 = np.linalg.norm(n0, axis=-1, keepdims=True)
                valid_h = nn0[:, 0] > 1e-6
                if np.any(valid_h):
                    knee_hinge_refs.append((ih, ik, ia, n0 / np.maximum(nn0, 1e-12), valid_h))

    knee_refs = []
    if gate_articulation_reference is not None:
        ref_pts = np.asarray(gate_articulation_reference, dtype=float)
        for label, a, b, c, _ in ARTICULATIONS:
            if label.endswith('_knee') and {a, b, c}.issubset(names):
                ia, ib, ic = names.index(a), names.index(b), names.index(c)
                ref_ang = angles(ref_pts[:, ia], ref_pts[:, ib], ref_pts[:, ic])
                knee_refs.append((ia, ib, ic, float(np.min(ref_ang)), float(np.max(ref_ang)), float(np.ptp(ref_ang))))

    target_pts = None if trajectory_fit_target is None else np.asarray(trajectory_fit_target, dtype=float)
    target_lim = float(trajectory_fit_limit) if trajectory_fit_limit and trajectory_fit_limit > 0. else 0.02
    anatomy_margin = max(float(ANATOMY_FIT_MARGIN) * 10.0, 0.001)

    settling_hw = None
    settling_denom = 1.0
    if hold_weights is not None and settling_limit is not None and float(settling_limit) > 0.:
        hw = np.asarray(hold_weights, dtype=float)
        if hw.ndim == 3 and hw.shape[0] == count - 1:
            settling_hw = hw
            settling_denom = float(np.sqrt(max(float(np.sum(hw)) * 3.0, 1.0)))
        elif hw.ndim == 2 and hw.shape[0] == count - 1:
            settling_hw = hw[:, :, None]
            settling_denom = float(np.sqrt(max(float(np.sum(hw)) * 3.0, 1.0)))
        elif hw.ndim == 1 and len(hw) == count - 1:
            settling_hw = hw[:, None, None]
            settling_denom = float(np.sqrt(max(float(np.sum(hw)) * len(names) * 3.0, 1.0)))

    eval_count = [0]
    best = {'cost': np.inf, 'x': x0.copy()}
    r_len = [None]

    def eval_pure(x):
        """Side-effect-free residual: ``(residual, tracked)``; the bookkeeping lives in ``record``."""
        if deadline is not None and monotonic() >= deadline:
            raise TimeoutError('coupled ground smooth proposal deadline exceeded')
        coeffs = basis.base_coeffs.copy()
        coeffs[:, active_spatial] = x.reshape(basis.mode_count, len(active_spatial))
        q = basis.decode(coeffs)
        pts = rig.decode(q)
        sampling = {**base_sampling, 'coordinates': q}
        reach_out = {}
        try:
            dense_pts, dense_axes = sample_rig(
                sampling, dense_cursors, wrap=bool(cyclic), return_side_axes=True,
                _contact_reach_out=reach_out,
            )
        except ContactFootIKUnreachable:
            if r_len[0] is None:
                raise
            return np.full(r_len[0], 1e4, dtype=float), False   # unreachable: never a ranked candidate

        parts = []
        if reach_out.get('active') is not None and np.any(reach_out['active']):
            rm = reach_out['margins'][reach_out['active']]
            parts.append(np.maximum(0.0, 0.002 - rm).ravel() * 12000.0)
        else:
            parts.append(np.zeros(1, dtype=float))

        for _, ji, fit_frames, dense_idx in ankle_episodes:
            ank_k = pts[fit_frames, ji]
            ank_d = dense_pts[dense_idx, ji] if len(dense_idx) else ank_k
            ank_mean = np.mean(ank_d, axis=0, keepdims=True)
            parts.append(((ank_k - ank_mean) * 6000.0).ravel())
            if len(dense_idx):
                parts.append(((ank_d - ank_mean) * 4000.0).ravel())

        if has_vertical_only and payload.get('nativeFootGeometry') is not None:
            nh_res = native_height_material_plane_residuals(
                dense_pts, names, native_foot_tracks, dense_cursors,
                side_axes=dense_axes, native_geometry=payload['nativeFootGeometry'],
                foot_scale=resolved_foot_scale, wrap=bool(cyclic),
            )
            nh_mag = np.linalg.norm(nh_res, axis=-1)
            parts.append((nh_res * 3500.0).ravel())
            parts.append((np.maximum(0.0, nh_mag - 0.0010) * 12000.0).ravel())

        if floor_y is not None:
            for side, ai, fi in floor_sides:
                if side not in dense_axes:
                    continue
                side_g = foot_geom_sides[side]
                ank_d = dense_pts[:, ai]
                ft_d = dense_pts[:, fi]
                s_ax = dense_axes[side]
                vec = ft_d - ank_d
                fwd = vec / np.maximum(np.linalg.norm(vec, axis=1, keepdims=True), 1e-9)
                lat = s_ax - fwd * np.sum(s_ax * fwd, axis=1, keepdims=True)
                lat /= np.maximum(np.linalg.norm(lat, axis=1, keepdims=True), 1e-9)
                shoes = shoe_vertices(ank_d, ft_d, lat, None, resolved_foot_scale, native_geometry=side_g)
                lowest_y = np.min(shoes[:, :, 1], axis=1)
                parts.append(np.maximum(0.0, (float(floor_y) - 0.0010) - lowest_y) * 10000.0)
                parts.append(np.maximum(0.0, (float(floor_y) - 0.0010) - ft_d[:, 1]) * 8000.0)
                parts.append(np.maximum(0.0, (float(floor_y) - 0.0010) - ank_d[:, 1]) * 8000.0)

        if ray_sampler is not None:
            markers = ray_sampler.sample(q)
            fitted_rays = projected_foot_vectors(markers, proj)[:, 0]
            ray_lens = np.linalg.norm(fitted_rays, axis=-1)
            safe_lens = np.maximum(ray_lens, 1e-9)
            cross = ray_target_rays[:, 0] * fitted_rays[:, 1] - ray_target_rays[:, 1] * fitted_rays[:, 0]
            dot = np.sum(ray_target_rays * fitted_rays, axis=-1)
            ray_angles = np.abs(np.arctan2(cross, dot))
            # Constrain each side independently: pooled rays can hide a sparse stance.
            parts.append(ray_conf * (cross / safe_lens) * 25.0)
            parts.append(np.maximum(0.0, ray_angles - np.deg2rad(12.0)) * 250.0)
            for mask in ray_side_masks.values():
                s_angs = ray_angles[mask]
                if len(s_angs) >= 3:
                    p95 = float(np.percentile(s_angs, 95))
                    parts.append(np.array([max(0.0, p95 - np.deg2rad(13.5)) * 1200.0]))

        if target_pts is not None:
            diff = (pts - target_pts).ravel()
            rms_ratio = float(np.linalg.norm(diff)) / (target_lim * np.sqrt(pts.size))
            w_rms = 12.0 + 250.0 * max(0.0, rms_ratio - 0.80)
            parts.append(diff / (target_lim * np.sqrt(pts.size)) * w_rms)

        if anatomy_reference is not None:
            anat_err, _ = repair_residuals(pts, names, reference=anatomy_reference, margin=anatomy_margin)
            parts.append(anat_err.ravel() * 3500.0)

        parts.extend(_knee_hinge_residuals(pts, knee_hinge_refs))

        tol_rad = np.deg2rad(1.0)
        for ia, ib, ic, ref_min, ref_max, ref_rng in knee_refs:
            cand_ang = angles(pts[:, ia], pts[:, ib], pts[:, ic])
            parts.append(np.maximum(0.0, (ref_min - tol_rad) - cand_ang) * 80.0)
            parts.append(np.maximum(0.0, cand_ang - (ref_max + tol_rad)) * 80.0)
            if ref_rng > np.deg2rad(20.0):
                min_rng = SUPPORT_ARTICULATION_MINIMUM_PRESERVED_RATIO * ref_rng * 1.03
                parts.append(np.array([max(0.0, min_rng - float(np.ptp(cand_ang))) * 80.0]))

        if settling_hw is not None:
            rel = body_relative_points(pts, names)
            v_settle = (np.diff(rel, axis=0) * float(fps) * settling_hw).ravel() / settling_denom
            spd = float(np.linalg.norm(v_settle))
            s_lim = float(settling_limit)
            w_settle = 50.0 + 18000.0 * max(0.0, spd / s_lim - 0.88)
            parts.append(v_settle * w_settle)
            parts.append(np.array([max(0.0, spd / s_lim - 0.94) * 6000.0]))

        if cyclic and count >= 4:
            pts_d3 = np.diff(np.concatenate([pts[-2:], pts, pts[:2]], axis=0), n=3, axis=0)
        else:
            pts_d3 = np.diff(pts, n=3, axis=0)
        parts.append(pts_d3.ravel() * 45.0)
        if cyclic and len(dense_pts) >= 3:
            dense_root_d2 = np.diff(
                np.concatenate([dense_pts[-1:, rig.root], dense_pts[:, rig.root], dense_pts[:1, rig.root]], axis=0),
                n=2, axis=0,
            )
            parts.append(dense_root_d2.ravel() * 200.0)

        return np.concatenate(parts), True

    def record(x, res, tracked):
        eval_count[0] += 1
        if not tracked:
            return
        cost = 0.5 * float(np.dot(res, res))
        if cost < best['cost']:
            best['cost'] = cost
            best['x'] = np.array(x, copy=True)

    def eval_residual(x):
        res, tracked = eval_pure(x)
        record(x, res, tracked)
        return res

    r0 = eval_residual(x0)
    r_len[0] = len(r0)
    init_cost = 0.5 * float(np.dot(r0, r0))
    nfev_used = 0
    timed_out = False
    try:
        # Opt-in: evaluate the finite-difference probes in the shared pool (one owner of parallelism).
        pooled = ground_pool_enabled()
        with single_thread_numerics(pooled):
            sol = least_squares_pooled_fd(
                eval_residual, eval_pure, record, x0, bounds=(x0 - 0.6, x0 + 0.6),
                diff_step=1e-4, pool=smooth_probe_pool(len(x0)) if pooled else None,
                max_nfev=int(max_nfev), ftol=1e-4, xtol=1e-4,
                tr_options={'initial_trust_radius': 0.1},
            )
        nfev_used = int(sol.nfev)
        x_best = best['x'] if best['cost'] < sol.cost else sol.x
    except TimeoutError:
        timed_out = True
        nfev_used = int(eval_count[0])
        x_best = best['x']

    coeffs_opt = basis.base_coeffs.copy()
    coeffs_opt[:, active_spatial] = x_best.reshape(basis.mode_count, len(active_spatial))
    q_opt = basis.decode(coeffs_opt)
    pts_opt = rig.decode(q_opt)

    # Check if cyclic upper-body seam continuity still needs Fourier smoothing.
    non_active_cols = [i for i in range(basis.spatial_count) if i not in set(active_spatial)]
    if cyclic and count >= 4 and non_active_cols:
        sc = float(body_scale(pts_opt, names))
        if seam_velocity_excess(pts_opt, fps=float(fps), scale=sc) > 0.:
            coeffs_opt[:, non_active_cols] = basis.base_coeffs[:, non_active_cols]
            q_opt = basis.decode(coeffs_opt)
            pts_opt = rig.decode(q_opt)

    # Stage 2: Fast upper-body polish if body-relative settling speed exceeds 96%
    # of limit. Optimizing non-active columns leaves pelvis/legs/contacts/rays exact.
    timed_out |= deadline is not None and monotonic() >= deadline
    if not timed_out and settling_hw is not None and non_active_cols:
        rel_chk = body_relative_points(pts_opt, names)
        v_chk = (np.diff(rel_chk, axis=0) * float(fps) * settling_hw).ravel() / settling_denom
        s_lim = float(settling_limit)
        if float(np.linalg.norm(v_chk)) > 0.96 * s_lim:
            upper_indices = [
                j for j, jname in enumerate(names)
                if jname not in leg_and_pelvis
            ]
            u0 = coeffs_opt[:, non_active_cols].ravel().copy()
            best_u = {'cost': np.inf, 'x': u0.copy()}

            def upper_settling_residual(u):
                if deadline is not None and monotonic() >= deadline:
                    raise TimeoutError('ground upper-body polish deadline exceeded')
                c_try = coeffs_opt.copy()
                c_try[:, non_active_cols] = u.reshape(basis.mode_count, len(non_active_cols))
                pts_try = rig.decode(basis.decode(c_try))
                u_parts = []
                rel_try = body_relative_points(pts_try, names)
                v_u = (np.diff(rel_try, axis=0) * float(fps) * settling_hw).ravel() / settling_denom
                spd_u = float(np.linalg.norm(v_u))
                w_u = 50.0 + 18000.0 * max(0.0, spd_u / s_lim - 0.88)
                u_parts.append(v_u * w_u)
                u_parts.append(np.array([max(0.0, spd_u / s_lim - 0.94) * 6000.0]))
                if target_pts is not None and upper_indices:
                    u_parts.append(((pts_try[:, upper_indices] - target_pts[:, upper_indices]) * 15.0).ravel())
                if anatomy_reference is not None:
                    u_anat, _ = repair_residuals(
                        pts_try, names, reference=anatomy_reference, margin=anatomy_margin,
                    )
                    u_parts.append(u_anat.ravel() * 3500.0)
                if upper_indices:
                    if cyclic and count >= 4:
                        u_d3 = np.diff(
                            np.concatenate([pts_try[-2:, upper_indices], pts_try[:, upper_indices], pts_try[:2, upper_indices]], axis=0),
                            n=3, axis=0,
                        )
                    else:
                        u_d3 = np.diff(pts_try[:, upper_indices], n=3, axis=0)
                    u_parts.append(u_d3.ravel() * 40.0)
                res_u = np.concatenate(u_parts)
                cost_u = 0.5 * float(np.dot(res_u, res_u))
                if cost_u < best_u['cost']:
                    best_u['cost'] = cost_u
                    best_u['x'] = u.copy()
                return res_u

            try:
                u_sol = least_squares(
                    upper_settling_residual, u0, bounds=(u0 - 0.5, u0 + 0.5),
                    max_nfev=12, diff_step=1e-4, ftol=1e-4, xtol=1e-4,
                )
                u_best = best_u['x'] if best_u['cost'] < u_sol.cost else u_sol.x
                coeffs_opt[:, non_active_cols] = u_best.reshape(basis.mode_count, len(non_active_cols))
                q_opt = basis.decode(coeffs_opt)
                pts_opt = rig.decode(q_opt)
            except TimeoutError:
                # Keep the complete ground proposal, never a partial upper-body probe.
                timed_out = True
            except (ValueError, np.linalg.LinAlgError):
                pass

    # Check clearance of the core gates to report whether TRF polish is needed.
    all_clear = True
    try:
        sampling_opt = {**base_sampling, 'coordinates': q_opt}
        dense_opt, dense_axes_opt = sample_rig(
            sampling_opt, dense_cursors, wrap=bool(cyclic), return_side_axes=True,
        )
        for _, ji, fit_frames, dense_idx in ankle_episodes:
            ank_k = pts_opt[fit_frames, ji]
            ank_d = dense_opt[dense_idx, ji] if len(dense_idx) else ank_k
            ank_mean = np.mean(ank_d, axis=0, keepdims=True)
            if float(np.max(np.linalg.norm(ank_k - ank_mean, axis=1))) > 0.00048:
                all_clear = False
            if len(dense_idx) and float(np.max(np.linalg.norm(ank_d - ank_mean, axis=1))) > PLAYBACK_CONTACT_LIMIT_METERS - 0.0002:
                all_clear = False
        if has_vertical_only and payload.get('nativeFootGeometry') is not None:
            nh_opt = native_height_material_plane_residuals(
                dense_opt, names, native_foot_tracks, dense_cursors,
                side_axes=dense_axes_opt, native_geometry=payload['nativeFootGeometry'],
                foot_scale=resolved_foot_scale, wrap=bool(cyclic),
            )
            if float(np.max(np.linalg.norm(nh_opt, axis=-1), initial=0.0)) > PLAYBACK_FLOOR_LIMIT_METERS - 0.0001:
                all_clear = False
        if floor_y is not None:
            for side, ai, fi in floor_sides:
                if side not in dense_axes_opt:
                    continue
                ank_d = dense_opt[:, ai]
                ft_d = dense_opt[:, fi]
                s_ax = dense_axes_opt[side]
                vec = ft_d - ank_d
                fwd = vec / np.maximum(np.linalg.norm(vec, axis=1, keepdims=True), 1e-9)
                lat = s_ax - fwd * np.sum(s_ax * fwd, axis=1, keepdims=True)
                lat /= np.maximum(np.linalg.norm(lat, axis=1, keepdims=True), 1e-9)
                shoes = shoe_vertices(ank_d, ft_d, lat, None, resolved_foot_scale, native_geometry=foot_geom_sides[side])
                if float(floor_y) - float(np.min(shoes[:, :, 1])) > PLAYBACK_FLOOR_LIMIT_METERS - 0.0001:
                    all_clear = False
        if ray_sampler is not None:
            markers_opt = ray_sampler.sample(q_opt)
            fitted_opt = projected_foot_vectors(markers_opt, proj)[:, 0]
            cross_opt = ray_target_rays[:, 0] * fitted_opt[:, 1] - ray_target_rays[:, 1] * fitted_opt[:, 0]
            dot_opt = np.sum(ray_target_rays * fitted_opt, axis=-1)
            ang_opt = np.abs(np.arctan2(cross_opt, dot_opt))
            for mask in ray_side_masks.values():
                s_angs = ang_opt[mask]
                if len(s_angs) >= 3 and float(np.percentile(s_angs, 95)) > np.deg2rad(14.8):
                    all_clear = False
        if settling_hw is not None:
            rel_opt = body_relative_points(pts_opt, names)
            v_settle_opt = (np.diff(rel_opt, axis=0) * float(fps) * settling_hw).ravel() / settling_denom
            if float(np.linalg.norm(v_settle_opt)) > 0.98 * float(settling_limit):
                all_clear = False
    except (ContactFootIKUnreachable, ValueError, KeyError, TypeError):
        all_clear = False

    return q_opt, {
        'status': 'deadline' if timed_out else 'completed',
        'elapsedSeconds': round(monotonic() - started, 3),
        'nfev': int(nfev_used),
        'evalCount': int(eval_count[0]),
        'initialCost': float(init_cost),
        'finalCost': float(best['cost']),
        'harmonics': int(harmonics),
        'modeCount': int(basis.mode_count),
        'spatialChannels': int(len(active_spatial)),
        'variableCount': int(len(x0)),
        'allMarginsClear': bool(all_clear),
        'sagittalTorso': basis.sagittal_torso,
        'mirroredLegs': basis.mirrored_legs,
        'mirroredArms': basis.mirrored_arms,
    }


def detect_forefoot_pivot_motion(
    points,
    names,
    floor_y,
    *,
    min_pitch_range_deg: float = 5.0,
    min_ankle_rise_m: float = 0.015,
    max_foot_floor_clearance_m: float = 0.10,
) -> dict:
    """Detect repetitive forefoot-pivot / heel-raise kinematics without exercise names."""
    if floor_y is None or not np.isfinite(float(floor_y)):
        return {'detected': False, 'reason': 'floor_unavailable', 'sides': [], 'bySide': {}}
    pts = np.asarray(points, dtype=float)
    if pts.ndim != 3 or len(pts) < 4:
        return {'detected': False, 'reason': 'insufficient_frames', 'sides': [], 'bySide': {}}
    floor = float(floor_y)
    by_side = {}
    sides = []
    for side in ('left', 'right'):
        a_name, f_name = f'{side}_ankle', f'{side}_foot'
        if a_name not in names or f_name not in names:
            continue
        ai, fi = names.index(a_name), names.index(f_name)
        ank, ft = pts[:, ai], pts[:, fi]
        vec = ank - ft
        horiz = np.maximum(np.linalg.norm(vec[:, [0, 2]], axis=-1), 1e-6)
        pitch_deg = np.degrees(np.arctan2(vec[:, 1], horiz))
        pitch_range_deg = float(np.ptp(pitch_deg))
        ankle_rise_m = float(np.ptp(ank[:, 1]))
        foot_clearance_m = float(np.min(ft[:, 1]) - floor)
        ok = (
            pitch_range_deg >= float(min_pitch_range_deg)
            and ankle_rise_m >= float(min_ankle_rise_m)
            and abs(foot_clearance_m) <= float(max_foot_floor_clearance_m)
        )
        by_side[side] = {
            'pitchRangeDeg': round(pitch_range_deg, 2),
            'ankleVerticalRangeMm': round(ankle_rise_m * 1000.0, 2),
            'footMinClearanceMm': round(foot_clearance_m * 1000.0, 2),
            'detected': bool(ok),
        }
        if ok:
            sides.append(side)
    return {'detected': bool(sides), 'sides': sides, 'bySide': by_side}


def _select_leg_pelvis_spatial_columns(basis, rig):
    """Partition CoupledSmoothBasis columns into pelvis/legs vs upper-body controls."""
    names = list(rig.names)
    leg_and_pelvis = {
        'pelvis', 'left_hip', 'left_knee', 'left_ankle', 'left_foot',
        'right_hip', 'right_knee', 'right_ankle', 'right_foot',
    }
    slot_owner = {slot: names[j] for j, slot in rig.slots.items()}
    active_spatial = []
    col = 0
    for spec in basis.channels:
        kind = spec['kind']
        if kind == 'pelvis_sagittal_trans':
            active_spatial.extend((col, col + 1))
            col += 2
        elif kind in ('pelvis_sagittal_pitch', 'foot_roll'):
            active_spatial.append(col)
            col += 1
        elif kind == 'sagittal_joint':
            col += 1
        elif kind == 'mirrored_pair':
            if slot_owner.get(spec['left']) in leg_and_pelvis:
                active_spatial.extend((col, col + 1, col + 2))
            col += 3
        else:
            s, sz = spec['start'], spec['size']
            if s == 0 or slot_owner.get(s) in leg_and_pelvis:
                active_spatial.extend(range(col, col + sz))
            col += sz
    active_set = set(active_spatial)
    non_active_cols = [i for i in range(basis.spatial_count) if i not in active_set]
    return active_spatial, non_active_cols, leg_and_pelvis


def _build_ray_sampler_context(
    payload, q0, production_sampling_rig, source_projection_constraint, cyclic,
    *, native_foot_tracks=None,
):
    """Initialize SourceFootMarkerSampler and target camera rays when available."""
    from exercise_motion_pkg.fit_observations import _source_foot_pose_constraint
    from exercise_motion_pkg.native_foot_observations import SourceFootMarkerSampler

    base_sampling = (dict(production_sampling_rig(q0))
                     if production_sampling_rig is not None else {})
    if isinstance(native_foot_tracks, dict) and native_foot_tracks.get('version') == 2:
        base_sampling['contactFootTracks'] = native_foot_tracks
    if base_sampling:
        base_sampling['_observationWrap'] = bool(cyclic)
    ray_sampler = ray_target_rays = ray_conf = proj = None
    ray_side_masks = {}
    if source_projection_constraint is not None and production_sampling_rig is not None:
        bound_spc = _source_foot_pose_constraint(source_projection_constraint, sampling_rig=base_sampling)
        ray_obs = bound_spc.get('sourceFootRayObservations') or []
        if ray_obs and bound_spc.get('available') and base_sampling.get('materialFrames') is not None:
            proj = np.asarray(bound_spc['projection'], dtype=float)
            ray_sampler = SourceFootMarkerSampler(
                base_sampling, ray_obs, payload.get('nativeFootGeometry'),
                wrap=bool(cyclic), build_pattern=False,
            )
            ray_target_rays = np.asarray([obs['targetRay'] for obs in ray_obs], dtype=float)
            ray_conf = np.asarray([obs['confidenceWeight'] for obs in ray_obs], dtype=float)
            ray_side_masks = {
                side: np.asarray([obs.get('sourceSide') == side for obs in ray_obs], dtype=bool)
                for side in ('left', 'right')
            }
    return base_sampling, ray_sampler, ray_target_rays, ray_conf, ray_side_masks, proj


def _upper_body_smooth_polish(
    *, basis, coeffs_opt, non_active_cols, leg_and_pelvis, rig, names,
    target_pts, anatomy_reference, anatomy_margin, cyclic, count,
    deadline=None, max_nfev=10, fps=30.0, hold_weights=None,
    settling_limit=None, joint_range_targets=None,
    articulation_excursion_targets=None,
):
    """Run fast Stage-2 upper-body smoothing while holding pelvis/leg coeffs fixed."""
    from exercise_motion_pkg.fitting.anatomy.repair_residuals import repair_residuals
    from exercise_motion_pkg.anatomy_constraints import angles
    from exercise_motion_pkg.fit_constraints import weighted_settling_speed
    from exercise_motion_pkg.fitting.anatomy.motion_geometry import positional_spans

    if not non_active_cols:
        return coeffs_opt
    upper_indices = [j for j, jname in enumerate(names) if jname not in leg_and_pelvis]
    if not upper_indices:
        return coeffs_opt
    hw_arr = None if hold_weights is None else np.asarray(hold_weights, dtype=float)
    has_hold_settling = bool(
        hw_arr is not None and settling_limit is not None and np.any(hw_arr > 0.)
    )
    tgt_spans_all = None if target_pts is None else positional_spans(target_pts, rig.root)
    u0 = coeffs_opt[:, non_active_cols].ravel().copy()
    best_u = {'cost': np.inf, 'x': u0.copy()}

    def res_fn(u):
        if deadline is not None and monotonic() >= deadline:
            raise TimeoutError('upper body smooth polish deadline')
        c_try = coeffs_opt.copy()
        c_try[:, non_active_cols] = u.reshape(basis.mode_count, len(non_active_cols))
        pts_try = rig.decode(basis.decode(c_try))
        u_parts = []
        if target_pts is not None:
            u_parts.append(((pts_try[:, upper_indices] - target_pts[:, upper_indices]) * 18.0).ravel())
        if anatomy_reference is not None:
            u_anat, _ = repair_residuals(pts_try, names, reference=anatomy_reference, margin=anatomy_margin)
            u_parts.append(u_anat.ravel() * 3000.0)
        if has_hold_settling:
            settle_u = float(weighted_settling_speed(pts_try, names, float(fps), hw_arr))
            u_parts.append(np.array([max(0.0, settle_u - float(settling_limit) * 0.92) * 40000.0]))
        if joint_range_targets and tgt_spans_all is not None:
            cur_spans_all = positional_spans(pts_try, rig.root)
            for ji, tgt_r in joint_range_targets:
                u_parts.append(np.array([max(0.0, 0.93 * tgt_r - float(cur_spans_all[ji])) * 3000.0]))
        if articulation_excursion_targets:
            for ia, ib, ic, tgt_ptp in articulation_excursion_targets:
                cur_ptp = float(np.ptp(angles(pts_try[:, ia], pts_try[:, ib], pts_try[:, ic])))
                u_parts.append(np.array([max(0.0, 0.90 * tgt_ptp - cur_ptp) * 800.0]))
        if cyclic and count >= 4:
            u_d3 = np.diff(
                np.concatenate([pts_try[-2:, upper_indices], pts_try[:, upper_indices], pts_try[:2, upper_indices]], axis=0),
                n=3, axis=0,
            )
        else:
            u_d3 = np.diff(pts_try[:, upper_indices], n=3, axis=0)
        u_parts.append(u_d3.ravel() * 15.0)
        res_u = np.concatenate(u_parts)
        cost_u = 0.5 * float(np.dot(res_u, res_u))
        if cost_u < best_u['cost']:
            best_u['cost'] = cost_u
            best_u['x'] = u.copy()
        return res_u

    try:
        u_sol = least_squares(
            res_fn, u0, bounds=(u0 - 0.5, u0 + 0.5),
            max_nfev=int(max_nfev), diff_step=1e-4, ftol=1e-4, xtol=1e-4,
        )
        u_best = best_u['x'] if best_u['cost'] < u_sol.cost else u_sol.x
        out = coeffs_opt.copy()
        out[:, non_active_cols] = u_best.reshape(basis.mode_count, len(non_active_cols))
        return out
    except (TimeoutError, ValueError, np.linalg.LinAlgError):
        if np.isfinite(best_u['cost']):
            out = coeffs_opt.copy()
            out[:, non_active_cols] = best_u['x'].reshape(basis.mode_count, len(non_active_cols))
            return out
        return coeffs_opt


def _apply_pivot_offset(q, x_vec, basis, feet_midpoint, pelvis_slot):
    """Apply the fitted lateral shift and pivot yaw in place after decoding."""
    q[:, :3] += float(x_vec[-2]) * basis.R_sag[:, 0][None, :]
    dyaw = float(x_vec[-1])
    if abs(dyaw) > 1e-12:
        R_y = Rotation.from_rotvec(np.array([0., dyaw, 0.], dtype=float))
        q[:, :3] = feet_midpoint[None, :] + R_y.apply(q[:, :3] - feet_midpoint[None, :])
        q[:, pelvis_slot:pelvis_slot + 3] = (
            R_y * Rotation.from_rotvec(q[:, pelvis_slot:pelvis_slot + 3])
        ).as_rotvec()


def solve_coupled_forefoot_pivot_proposal(
    *,
    initial_coordinates,
    rig,
    payload,
    floor_y,
    source_joints=None,
    cyclic=False,
    harmonics=8,
    max_nfev=18,
    foot_scale=None,
    trajectory_fit_target=None,
    trajectory_fit_limit=None,
    source_projection_constraint=None,
    production_sampling_rig=None,
    deadline=None,
    gate_articulation_reference=None,
    native_foot_tracks=None,
    fps=30.0,
    anatomy_reference=None,
    source_approval=False,
    hold_weights=None,
    settling_limit=None,
    contact_stiffness_schedule=(0.1, 1.0),
):
    """Fit coherent closed-chain forefoot-pivot leg motion inside CoupledSmoothBasis.

    Uses a single geometrically consistent foot elevation curve against the rigid
    shoe forefoot-to-ankle lever arm so ankle height and foot pitch never fight
    each other. Preserves explicit source-approval provenance.
    """
    from exercise_motion_pkg.fitting.anatomy.repair_residuals import repair_residuals
    from exercise_motion_pkg.contact_sampling import ContactFootIKUnreachable
    from exercise_motion_pkg.contact_interpolation import native_material_playback_residuals, refresh_contact_foot_tracks
    from exercise_motion_pkg.anatomy_constraints import ARTICULATIONS, angles
    from exercise_motion_pkg.kinematic_policy import ANATOMY_FIT_MARGIN
    from exercise_motion_pkg.fit_constraints import weighted_settling_speed
    from exercise_motion_pkg.shoe_geometry import foot_scale_from_pose, shoe_vertices
    from exercise_motion_pkg.native_foot_geometry import validated_native_foot_geometry
    from exercise_motion_pkg.native_foot_observations import projected_foot_vectors
    from exercise_motion_pkg.fitting.anatomy.motion_geometry import positional_spans
    from exercise_motion_pkg.rig_coordinates import PLAYBACK_CONTACT_LIMIT_METERS
    from exercise_motion_pkg.kinematic_policy import PLAYBACK_FLOOR_LIMIT_METERS
    from exercise_motion_pkg.rig_sampling import _native_sampling_rig, sample_rig

    started = monotonic()
    q0 = np.asarray(initial_coordinates, dtype=float).reshape(-1, rig.width)
    count = len(q0)
    names = list(rig.names)
    pts0 = rig.decode(q0)

    geom = validated_native_foot_geometry(payload.get('nativeFootGeometry'))
    if geom is None:
        return q0.copy(), {'status': 'unavailable', 'reason': 'native_foot_geometry_missing', 'sourceApproval': bool(source_approval)}
    geom_sides = geom.get('sides') or {}
    sides = [s for s in ('left', 'right') if s in geom_sides and f'{s}_ankle' in names and f'{s}_foot' in names]
    if not sides:
        return q0.copy(), {'status': 'unavailable', 'reason': 'foot_joints_missing', 'sourceApproval': bool(source_approval)}

    execution = payload.get('canonicalExecution') or {}
    mirror_arms = execution.get('arms') == 'mirrored'

    resolved_scale = (
        float(foot_scale) if foot_scale is not None and np.isfinite(float(foot_scale)) and float(foot_scale) > 0.
        else float(foot_scale_from_pose(pts0[0], names))
    )
    keys = np.arange(count, dtype=float)
    span = count if cyclic else count - 1
    dense_cursors = np.arange(span * 4 + int(not cyclic), dtype=float) / 4.0
    if count >= 32:
        stride = max(2, count // 36)
        eval_keys = keys[::stride]
        eval_cursors = np.sort(np.r_[eval_keys, np.clip(eval_keys + 0.5, 0.0, float(span) - 1e-6)])
    else:
        eval_cursors = dense_cursors

    if production_sampling_rig is not None:
        base_sampling = dict(production_sampling_rig(q0))
    else:
        raw_fixed = dict(payload.get('fixedRig') or {})
        full_fixed = {
            'jointNames': list(names),
            'rootJoint': names[rig.root],
            'parents': [int(p) for p in rig.parents],
            'order': [int(i) for i in rig.order],
            'rotationJointNames': [names[j] for j in rig.active],
            'offsets': rig.offsets.tolist(),
            'referenceBoneSides': dict(raw_fixed.get('referenceBoneSides') or {}),
            **raw_fixed,
            'coordinates': q0.tolist(),
        }
        base_sampling = _native_sampling_rig({**payload, 'fixedRig': full_fixed})
    if isinstance(native_foot_tracks, dict) and native_foot_tracks.get('version') == 2:
        base_sampling['contactFootTracks'] = native_foot_tracks
    base_sampling['_observationWrap'] = bool(cyclic)
    raw_sampling_template = {**base_sampling, 'contactFootTracks': None}

    def _refreshed_sampling(q_cur, pts_cur=None):
        pts_eval = rig.decode(q_cur) if pts_cur is None else pts_cur
        _, k_axes = sample_rig(
            {**raw_sampling_template, 'coordinates': q_cur},
            keys, wrap=bool(cyclic), return_side_axes=True,
        )
        tr = refresh_contact_foot_tracks(rig, pts_eval, native_foot_tracks, side_axes=k_axes)
        return {**base_sampling, 'coordinates': q_cur, 'contactFootTracks': tr}, tr, k_axes

    _, axes0 = sample_rig({**base_sampling, 'coordinates': q0}, keys, wrap=bool(cyclic), return_side_axes=True)

    has_native_tracks = bool(
        isinstance(native_foot_tracks, dict)
        and native_foot_tracks.get('version') == 2
        and any((native_foot_tracks.get(s) or {}).get('episodes') for s in sides)
    )
    front_idx = [21, 22]
    src_pts = None if source_joints is None else gaussian_filter1d(np.asarray(source_joints, dtype=float), 1.5, axis=0, mode='nearest')
    pelvis_i = names.index('pelvis')
    lhip_i, rhip_i = names.index('left_hip'), names.index('right_hip')

    def _side_axis(side_name, pts, ai, fi, axes_map):
        if axes_map and side_name in axes_map:
            return axes_map[side_name]
        vec = pts[:, fi] - pts[:, ai]
        fwd = vec / np.maximum(np.linalg.norm(vec, axis=-1, keepdims=True), 1e-9)
        lat = np.cross(fwd, np.array([0., 1., 0.], dtype=float))
        nrm = np.linalg.norm(lat, axis=-1, keepdims=True)
        fallback = np.broadcast_to(np.array([-1., 0., 0.], dtype=float), fwd.shape)
        return np.where(nrm > 1e-9, lat / np.maximum(nrm, 1e-9), fallback)

    side_refs = {}
    for side in sides:
        ai, fi = names.index(f'{side}_ankle'), names.index(f'{side}_foot')
        sh0 = shoe_vertices(
            pts0[:, ai], pts0[:, fi], _side_axis(side, pts0, ai, fi, axes0), None,
            resolved_scale, native_geometry=geom_sides[side],
        )
        front0 = sh0[:, front_idx].mean(axis=1)
        ank0 = pts0[:, ai]
        lever = float(np.median(np.linalg.norm(ank0 - front0, axis=1)))
        theta0 = np.arcsin(np.clip((ank0[:, 1] - float(floor_y)) / max(lever, 1e-6), -0.99, 0.99))
        if src_pts is not None:
            s_ank_y = src_pts[:, ai, 1]
            low_mask = s_ank_y <= np.quantile(s_ank_y, 0.25)
            s_vec = src_pts[:, ai] - src_pts[:, fi]
            s_pitch = np.arctan2(s_vec[:, 1], np.maximum(np.linalg.norm(s_vec[:, [0, 2]], axis=-1), 1e-6))
            dtheta = np.maximum(0.0, s_pitch - float(np.median(s_pitch[low_mask])))
        else:
            low_mask = ank0[:, 1] <= np.quantile(ank0[:, 1], 0.25)
            dtheta = np.maximum(0.0, theta0 - float(np.median(theta0[low_mask])))
        theta_base = float(np.median(theta0[low_mask]))
        theta_target = np.clip(theta_base + dtheta, 0.05, np.deg2rad(55.0))
        front_anchor = np.median(front0[low_mask], axis=0).copy()
        front_anchor[1] = float(floor_y) + 0.001
        ank_y_target = float(floor_y) + lever * np.sin(theta_target)
        ceiling_mm = float((np.sin(np.minimum(theta_base + np.ptp(dtheta), np.pi / 2.0)) - np.sin(theta_base)) * lever * 1000.0)
        side_refs[side] = {
            'ai': ai, 'fi': fi, 'lever': lever,
            'frontAnchor': front_anchor,
            'thetaTarget': theta_target,
            'ankleYTarget': ank_y_target,
            'ceilingRiseMm': ceiling_mm,
        }

    if src_pts is not None:
        lat0 = pts0[0, rhip_i] - pts0[0, lhip_i]
        lat0[1] = 0.0
        lat0 /= max(float(np.linalg.norm(lat0)), 1e-9)
        s_ank_mid = np.mean([src_pts[:, names.index(f'{s}_ankle'), 1] for s in sides], axis=0)
        low_p = s_ank_mid <= np.quantile(s_ank_mid, 0.25)
        s_pelvis_lat = (src_pts[:, pelvis_i] - np.mean([src_pts[:, names.index(f'{s}_foot')] for s in sides], axis=0)) @ lat0
        lat_target = float(pts0[0, pelvis_i] @ lat0) + (s_pelvis_lat - float(np.median(s_pelvis_lat[low_p])))
    else:
        lat0, lat_target = None, None

    _, ray_sampler, ray_target_rays, ray_conf, ray_side_masks, proj = _build_ray_sampler_context(
        payload, q0, production_sampling_rig, source_projection_constraint, cyclic,
        native_foot_tracks=native_foot_tracks,
    )

    knee_refs = []
    ankle_refs = []
    if gate_articulation_reference is not None:
        ref_pts = np.asarray(gate_articulation_reference, dtype=float)
        for label, a, b, c, lim_deg in ARTICULATIONS:
            if label.endswith('_knee') and {a, b, c}.issubset(names):
                ia, ib, ic = names.index(a), names.index(b), names.index(c)
                ref_ang = angles(ref_pts[:, ia], ref_pts[:, ib], ref_pts[:, ic])
                knee_refs.append((ia, ib, ic, float(np.min(ref_ang)), float(np.max(ref_ang))))
            elif label.endswith('_ankle') and {a, b, c}.issubset(names):
                ia, ib, ic = names.index(a), names.index(b), names.index(c)
                ref_ang = angles(ref_pts[:, ia], ref_pts[:, ib], ref_pts[:, ic])
                ankle_refs.append((ia, ib, ic, ref_ang, float(np.deg2rad(max(1.0, float(lim_deg) - 0.8)))))

    target_pts = None if trajectory_fit_target is None else np.asarray(trajectory_fit_target, dtype=float)
    target_lim = float(trajectory_fit_limit) if trajectory_fit_limit and float(trajectory_fit_limit) > 0. else 0.02
    tgt_root_range = (
        float(np.max(np.linalg.norm(target_pts[:, None, rig.root] - target_pts[None, :, rig.root], axis=-1)))
        if target_pts is not None else 0.0
    )
    from exercise_motion_pkg.anatomy_constraints import body_scale
    tgt_pos_spans = (
        positional_spans(target_pts, rig.root)
        if target_pts is not None else np.zeros(len(names), dtype=float)
    )
    tgt_moving_mask = (
        tgt_pos_spans > 0.08 * max(float(body_scale(target_pts, names)), 1e-3)
        if target_pts is not None else np.zeros(len(names), dtype=bool)
    )
    anat_ref = pts0 if anatomy_reference is None else np.asarray(anatomy_reference, dtype=float)
    anat_margin = max(float(ANATOMY_FIT_MARGIN) * 10.0, 0.002) if anatomy_reference is not None else 0.002
    hw_arr = None if hold_weights is None else np.asarray(hold_weights, dtype=float)
    has_hold_settling = bool(
        hw_arr is not None and settling_limit is not None and np.any(hw_arr > 0.)
    )

    # Geometric forefoot-pivot warm-start when initial trajectory under-lifts pelvis relative to observed target excursion.
    q_warm = q0
    feet_midpoint = np.mean(pts0[:, [names.index(f'{s}_foot') for s in sides]], axis=(0, 1))
    if (
        has_native_tracks
        and ray_sampler is not None
        and len(sides) == 2
        and tgt_root_range > 0.04
        and float(np.ptp(pts0[:, pelvis_i, 1])) < 0.5 * tgt_root_range
    ):
        ep_tws = []
        for s in sides:
            eps = (native_foot_tracks.get(s) or {}).get('episodes') or []
            stat_tw = next((ep.get('targetWorld') for ep in eps if ep.get('targetWorld') is not None), None)
            if stat_tw is not None:
                ep_tws.append(np.asarray(stat_tw, dtype=float))
        if len(ep_tws) == 2:
            feet_midpoint = 0.5 * (ep_tws[0] + ep_tws[1])
            try:
                excursions = []
                for s in sides:
                    mask = ray_side_masks.get(s)
                    if mask is not None and np.count_nonzero(mask) >= 4:
                        ang = np.unwrap(np.arctan2(ray_target_rays[mask, 1], ray_target_rays[mask, 0]))
                        edge = max(1, min(4, len(ang) // 8))
                        rest_ang = float(np.median(np.r_[ang[:edge], ang[-edge:]]))
                        ex = np.abs(ang - rest_ang)
                        ex_res = np.interp(np.arange(count, dtype=float), np.linspace(0.0, float(count - 1), len(ex)), ex)
                        excursions.append(ex_res / max(float(ex_res.max()), 1e-6))
                if excursions:
                    phase = np.mean(excursions, axis=0)
                    mat_levers = [
                        float(np.linalg.norm(pts0[0, names.index(f'{s}_ankle')] - tw))
                        for s, tw in zip(sides, ep_tws)
                    ]
                    lever_m = 0.5 * sum(mat_levers)
                    ank_h0 = 0.5 * sum(float(pts0[0, names.index(f'{s}_ankle'), 1]) for s in sides) - float(floor_y)
                    th0 = float(np.arcsin(np.clip(ank_h0 / max(lever_m, 1e-6), 0.05, 0.90)))
                    target_rise = min(
                        0.96 * tgt_root_range,
                        lever_m * (np.sin(min(th0 + np.deg2rad(35.0), np.deg2rad(70.0))) - np.sin(th0)),
                    )
                    amp_rad = float(np.arcsin(np.clip(np.sin(th0) + target_rise / max(lever_m, 1e-6), -0.95, 0.95)) - th0)
                    if amp_rad > np.deg2rad(3.0):
                        q_try = q0.copy()
                        dth = amp_rad * phase
                        g0 = rig.global_rotations(q0)
                        for s in sides:
                            ai, fi = names.index(f'{s}_ankle'), names.index(f'{s}_foot')
                            sl = rig.slots[fi]
                            fv = pts0[0, fi] - pts0[0, ai]
                            fv[1] = 0.0
                            fv_n = float(np.linalg.norm(fv))
                            if fv_n > 1e-9:
                                lat = np.cross(np.array([0., 1., 0.], dtype=float), fv / fv_n)
                                lat /= max(float(np.linalg.norm(lat)), 1e-9)
                                p_rot = g0[rig.parents[fi]]
                                cur_local = Rotation.from_rotvec(q_try[:, sl:sl + 3]).as_matrix()
                                R_w = Rotation.from_rotvec(dth[:, None] * lat[None, :]).as_matrix()
                                new_local = np.swapaxes(p_rot, -1, -2) @ R_w @ p_rot @ cur_local
                                q_try[:, sl:sl + 3] = Rotation.from_matrix(new_local).as_rotvec()
                        k0_pts, k0_axes = sample_rig(
                            {**raw_sampling_template, 'coordinates': q_try},
                            keys, wrap=bool(cyclic), return_side_axes=True,
                        )
                        tr0 = refresh_contact_foot_tracks(rig, k0_pts, native_foot_tracks, side_axes=k0_axes)
                        mat0 = native_material_playback_residuals(
                            k0_pts, names, rig.offsets, tr0, keys, wrap=bool(cyclic),
                            key_side_axes=k0_axes, fractional_side_axes=k0_axes,
                            native_geometry=geom, foot_scale=resolved_scale,
                        ).reshape(count, -1, 3)
                        if mat0.size:
                            q_try[:, :3] -= np.mean(mat0, axis=1)
                        basis_try = CoupledSmoothBasis(
                            rig, q_try, cyclic=bool(cyclic), execution=execution,
                            mirror_arms=mirror_arms, harmonics=harmonics, allow_foot_roll=True,
                        )
                        qp_try = basis_try.decode(basis_try.base_coeffs)
                        sr_try, _, _ = _refreshed_sampling(qp_try)
                        sample_rig(sr_try, eval_cursors, wrap=bool(cyclic))
                        q_warm = q_try
            except (ContactFootIKUnreachable, ValueError, KeyError, TypeError, IndexError):
                q_warm = q0

    basis = CoupledSmoothBasis(
        rig, q_warm, cyclic=bool(cyclic), execution=execution,
        mirror_arms=mirror_arms, harmonics=harmonics, allow_foot_roll=True,
    )
    active_spatial, non_active_cols, leg_and_pelvis = _select_leg_pelvis_spatial_columns(basis, rig)
    if not active_spatial:
        return q0.copy(), {'status': 'no_active_spatial_channels', 'sourceApproval': bool(source_approval)}

    x0_spatial = basis.base_coeffs[:, active_spatial].copy().ravel()
    has_delta_lat = bool(basis.sagittal_torso and has_native_tracks)
    pelvis_slot = rig.slots[pelvis_i]
    x0 = np.r_[x0_spatial, 0.0, 0.0] if has_delta_lat else x0_spatial
    lo_b = np.r_[x0_spatial - 0.8, -0.10, -0.35] if has_delta_lat else (x0_spatial - 0.8)
    hi_b = np.r_[x0_spatial + 0.8, 0.10, 0.35] if has_delta_lat else (x0_spatial + 0.8)
    best = {'cost': np.inf, 'x': x0.copy()}
    eval_count = [0]
    r_len = [None]
    stage1_deadline = None if deadline is None else started + max(2.0, (deadline - started) * 0.78)

    def _decode_pivot_x(x_vec):
        coeffs = basis.base_coeffs.copy()
        spatial_part = x_vec[:-2] if has_delta_lat else x_vec
        coeffs[:, active_spatial] = spatial_part.reshape(basis.mode_count, len(active_spatial))
        q = basis.decode(coeffs)
        if has_delta_lat:
            _apply_pivot_offset(q, x_vec, basis, feet_midpoint, pelvis_slot)
        return q

    stiffness = [1.0]

    def eval_res_pure(x):
        q = _decode_pivot_x(x)
        pts = rig.decode(q)
        parts = []
        if has_native_tracks:
            reach_out = {}
            sr, tr, _ = _refreshed_sampling(q, pts)
            try:
                k_pts, k_axes = sample_rig(
                    sr, eval_cursors, wrap=bool(cyclic),
                    return_side_axes=True, _contact_reach_out=reach_out,
                )
            except ContactFootIKUnreachable:
                if r_len[0] is None:
                    raise
                return np.full(r_len[0], 1e4, dtype=float), False
            if reach_out.get('active') is not None and np.any(reach_out['active']):
                rm = reach_out['margins'][reach_out['active']]
                parts.append(np.maximum(0.0, 0.002 - rm).ravel() * 12000.0)
            mat_res = native_material_playback_residuals(
                k_pts, names, rig.offsets, tr, eval_cursors,
                wrap=bool(cyclic), key_side_axes=k_axes, fractional_side_axes=k_axes,
                native_geometry=geom, foot_scale=resolved_scale,
            )
            if mat_res.size:
                parts.append(mat_res.ravel() * 4000.0 * stiffness[0])
                mat_err = np.linalg.norm(mat_res.reshape(len(eval_cursors), -1, 3), axis=-1)
                parts.append(np.maximum(0.0, mat_err - 0.00032).ravel() * 15000.0 * stiffness[0])
            side_verts = {}
            for side in sides:
                ref = side_refs[side]
                sh = shoe_vertices(
                    k_pts[:, ref['ai']], k_pts[:, ref['fi']],
                    _side_axis(side, k_pts, ref['ai'], ref['fi'], k_axes), None,
                    resolved_scale, native_geometry=geom_sides[side],
                )
                side_verts[side] = sh
                parts.append((np.maximum(0.0, (float(floor_y) + 0.0002) - np.min(sh[:, :, 1], axis=1)) * 8000.0).ravel())
            if len(side_verts) == 2 and 'left' in side_verts and 'right' in side_verts:
                l_hip, r_hip = names.index('left_hip'), names.index('right_hip')
                mid = 0.5 * (k_pts[:, l_hip] + k_pts[:, r_hip])
                lat = k_pts[:, r_hip] - k_pts[:, l_hip]
                lat = lat / np.maximum(np.linalg.norm(lat, axis=1, keepdims=True), 1e-9)
                off = side_verts['right'] - mid[:, None, :]
                refl = side_verts['right'] - 2.0 * np.sum(off * lat[:, None, :], axis=-1, keepdims=True) * lat[:, None, :]
                dmat = np.linalg.norm(side_verts['left'][:, :, None, :] - refl[:, None, :, :], axis=-1)
                shoe_err = np.maximum(np.min(dmat, axis=2).max(axis=1), np.min(dmat, axis=1).max(axis=1))
                parts.append(np.maximum(0.0, shoe_err - 0.0020) * 4000.0 * stiffness[0])
                for j_part in ('knee', 'ankle', 'foot'):
                    l_j, r_j = names.index(f'left_{j_part}'), names.index(f'right_{j_part}')
                    rj_off = k_pts[:, r_j] - mid
                    rj_refl = k_pts[:, r_j] - 2.0 * np.sum(rj_off * lat, axis=-1, keepdims=True) * lat
                    pair_mir_err = np.linalg.norm(k_pts[:, l_j] - rj_refl, axis=-1)
                    parts.append(np.maximum(0.0, pair_mir_err - 0.00032) * 12000.0 * stiffness[0])
        else:
            _, axes = sample_rig({**base_sampling, 'coordinates': q}, keys, wrap=bool(cyclic), return_side_axes=True)
            for side in sides:
                ref = side_refs[side]
                sh = shoe_vertices(
                    pts[:, ref['ai']], pts[:, ref['fi']], _side_axis(side, pts, ref['ai'], ref['fi'], axes), None,
                    resolved_scale, native_geometry=geom_sides[side],
                )
                front = sh[:, front_idx].mean(axis=1)
                parts.append(((front - ref['frontAnchor'][None]) * 60.0).ravel())
                parts.append((np.maximum(0.0, (float(floor_y) + 0.0015) - np.min(sh[:, :, 1], axis=1)) * 1200.0).ravel())
                ank = pts[:, ref['ai']]
                parts.append(((ank[:, 1] - ref['ankleYTarget']) * 30.0).ravel())
                theta_cur = np.arcsin(np.clip((ank[:, 1] - float(floor_y)) / max(ref['lever'], 1e-6), -0.99, 0.99))
                parts.append(((theta_cur - ref['thetaTarget']) * 15.0).ravel())
        if ray_sampler is not None:
            markers = ray_sampler.sample(q)
            fitted_rays = projected_foot_vectors(markers, proj)[:, 0]
            ray_lens = np.linalg.norm(fitted_rays, axis=-1)
            safe_lens = np.maximum(ray_lens, 1e-9)
            cross = ray_target_rays[:, 0] * fitted_rays[:, 1] - ray_target_rays[:, 1] * fitted_rays[:, 0]
            dot = np.sum(ray_target_rays * fitted_rays, axis=-1)
            ray_angles = np.abs(np.arctan2(cross, dot))
            parts.append(ray_conf * (cross / safe_lens) * 2.5)
            parts.append(np.maximum(0.0, ray_angles - np.deg2rad(12.5)) * np.sqrt(ray_conf) * 250.0)
        if target_pts is not None:
            diff = (pts - target_pts).ravel()
            rms_ratio = float(np.linalg.norm(diff)) / (target_lim * np.sqrt(pts.size))
            base_w = 4.0 if has_native_tracks else 10.0
            w_rms = base_w + 300.0 * max(0.0, rms_ratio - 0.85)
            parts.append(diff / (target_lim * np.sqrt(pts.size)) * w_rms)
            if not has_native_tracks:
                p_cur = pts[:, pelvis_i, 1] - pts[:, pelvis_i, 1].mean()
                p_tgt = target_pts[:, pelvis_i, 1] - target_pts[:, pelvis_i, 1].mean()
                parts.append((p_cur - p_tgt) * 120.0)
            if tgt_root_range > 0.04:
                cur_root_range = float(np.max(np.linalg.norm(pts[:, None, rig.root] - pts[None, :, rig.root], axis=-1)))
                parts.append(np.array([max(0.0, 0.94 * tgt_root_range - cur_root_range) * 2000.0]))
            if np.any(tgt_moving_mask):
                cur_pos_spans = positional_spans(pts, rig.root)
                parts.append(np.maximum(0.0, 0.90 * tgt_pos_spans[tgt_moving_mask] - cur_pos_spans[tgt_moving_mask]) * 8000.0)
        if has_hold_settling:
            settle_val = float(weighted_settling_speed(pts, names, float(fps), hw_arr))
            parts.append(np.array([max(0.0, settle_val - float(settling_limit) * 0.92) * 40000.0]))
        tol_k = np.deg2rad(0.9)
        for ia, ib, ic, ref_min, ref_max in knee_refs:
            cand_ang = angles(pts[:, ia], pts[:, ib], pts[:, ic])
            parts.append(np.maximum(0.0, (ref_min - tol_k) - cand_ang) * 150.0)
            parts.append(np.maximum(0.0, cand_ang - (ref_max + tol_k)) * 150.0)
            ref_span = ref_max - ref_min
            if ref_span > 1e-4:
                cand_span = float(np.max(cand_ang)) - float(np.min(cand_ang))
                parts.append(np.array([max(0.0, 0.70 * ref_span - cand_span) * 600.0]))
        for ia, ib, ic, ref_ang, lim_rad in ankle_refs:
            cand_ang = angles(pts[:, ia], pts[:, ib], pts[:, ic])
            parts.append(np.maximum(0.0, np.abs(cand_ang - ref_ang) - lim_rad) * 800.0)
        if lat0 is not None and not has_native_tracks:
            parts.append(((pts[:, pelvis_i] @ lat0 - lat_target) * 8.0).ravel())
        anat_err, _ = repair_residuals(pts, names, reference=anat_ref, margin=anat_margin)
        parts.append(anat_err.ravel() * 400.0)
        if cyclic and count >= 4:
            d3 = np.diff(np.concatenate([pts[-2:], pts, pts[:2]], axis=0), n=3, axis=0)
        else:
            d3 = np.diff(pts, n=3, axis=0)
        parts.append(d3.ravel() * 30.0)
        return np.concatenate(parts), True

    def record_res(x, res, tracked):
        eval_count[0] += 1
        if tracked:
            cost = 0.5 * float(np.dot(res, res))
            if cost < best['cost']:
                best['cost'] = cost
                best['x'] = np.array(x, copy=True)

    def eval_res(x):
        if stage1_deadline is not None and monotonic() >= stage1_deadline:
            raise TimeoutError('forefoot pivot smooth proposal deadline exceeded')
        res, tracked = eval_res_pure(x)
        record_res(x, res, tracked)
        return res

    r0 = eval_res(x0)
    r_len[0] = len(r0)
    nfev_used = 0
    termination = {'solverMessage': 'deadline'}
    try:
        x_best = x0
        nfev_used = 0
        for stage_stiffness in contact_stiffness_schedule:
            stiffness[0] = float(stage_stiffness)
            best['cost'] = float('inf')
            sol = least_squares_pooled_fd(
                eval_res, eval_res_pure, record_res, x_best, bounds=(lo_b, hi_b),
                diff_step=1e-4, pool=smooth_probe_pool(len(x_best)),
                max_nfev=int(max_nfev), ftol=1e-4, xtol=1e-4,
            )
            nfev_used += int(sol.nfev)
            x_best = best['x'] if best['cost'] < sol.cost else sol.x
        termination = {'solverStatus': int(sol.status), 'solverMessage': str(sol.message),
                       'solverOptimality': float(sol.optimality)}
    except TimeoutError:
        nfev_used = int(eval_count[0])
        x_best = best['x']

    coeffs_opt = basis.base_coeffs.copy()
    spatial_best = x_best[:-2] if has_delta_lat else x_best
    coeffs_opt[:, active_spatial] = spatial_best.reshape(basis.mode_count, len(active_spatial))
    upper_joint_ranges = []
    if target_pts is not None:
        tgt_spans_u = positional_spans(target_pts, rig.root)
        scale_u = float(foot_scale_from_pose(pts0[0], names)) * 7.0
        for ji, jname in enumerate(names):
            if jname not in leg_and_pelvis and float(tgt_spans_u[ji]) > 0.1 * scale_u:
                upper_joint_ranges.append((ji, float(tgt_spans_u[ji])))
    if non_active_cols and (mirror_arms or execution.get('torso') == 'sagittal'):
        coeffs_opt = _upper_body_smooth_polish(
            basis=basis, coeffs_opt=coeffs_opt, non_active_cols=non_active_cols,
            leg_and_pelvis=leg_and_pelvis, rig=rig, names=names,
            target_pts=target_pts, anatomy_reference=anat_ref, anatomy_margin=anat_margin,
            cyclic=bool(cyclic), count=count, deadline=deadline, max_nfev=10,
            fps=fps, hold_weights=hw_arr, settling_limit=settling_limit,
            joint_range_targets=upper_joint_ranges,
        )
    q_opt = basis.decode(coeffs_opt)
    if has_delta_lat:
        _apply_pivot_offset(q_opt, x_best, basis, feet_midpoint, pelvis_slot)
    pts_opt = rig.decode(q_opt)
    side_metrics = {}
    if has_native_tracks:
        try:
            sr_opt, tr_opt, _ = _refreshed_sampling(q_opt, pts_opt)
            dense_opt, dense_axes_opt = sample_rig(
                sr_opt, dense_cursors, wrap=bool(cyclic), return_side_axes=True,
            )
            mat_opt = native_material_playback_residuals(
                dense_opt, names, rig.offsets, tr_opt, dense_cursors,
                wrap=bool(cyclic), key_side_axes=dense_axes_opt, fractional_side_axes=dense_axes_opt,
                native_geometry=geom, foot_scale=resolved_scale,
            )
            dense_pts_for_metrics, dense_axes_for_metrics = dense_opt, dense_axes_opt
        except (ContactFootIKUnreachable, ValueError, KeyError, TypeError):
            mat_opt = np.array([1.0], dtype=float)
            dense_pts_for_metrics = pts_opt
            _, dense_axes_for_metrics = sample_rig({**base_sampling, 'coordinates': q_opt}, keys, wrap=bool(cyclic), return_side_axes=True)
    else:
        mat_opt = np.empty(0, dtype=float)
        _, dense_axes_for_metrics = sample_rig({**base_sampling, 'coordinates': q_opt}, keys, wrap=bool(cyclic), return_side_axes=True)
        dense_pts_for_metrics = pts_opt

    for side in sides:
        ref = side_refs[side]
        sh = shoe_vertices(
            dense_pts_for_metrics[:, ref['ai']], dense_pts_for_metrics[:, ref['fi']],
            _side_axis(side, dense_pts_for_metrics, ref['ai'], ref['fi'], dense_axes_for_metrics), None,
            resolved_scale, native_geometry=geom_sides[side],
        )
        front = sh[:, front_idx].mean(axis=1)
        ank = dense_pts_for_metrics[:, ref['ai']]
        side_metrics[side] = {
            'forefootToAnkleLeverMm': round(ref['lever'] * 1000.0, 2),
            'sourcePitchCeilingRiseMm': round(ref['ceilingRiseMm'], 2),
            'achievedAnkleVerticalRangeMm': round(float(np.ptp(ank[:, 1]) * 1000.0), 2),
            'forefootLateralSpanMm': round(float(max(np.ptp(front[:, 0]), np.ptp(front[:, 2])) * 1000.0), 2),
            'minimumShoeClearanceMm': round(float((np.min(sh[:, :, 1]) - float(floor_y)) * 1000.0), 3),
        }

    all_clear = bool(
        side_metrics
        and all(
            m['minimumShoeClearanceMm'] >= -0.45
            and (has_native_tracks or m['forefootLateralSpanMm'] <= 5.0)
            for m in side_metrics.values()
        )
    )
    if all_clear and has_native_tracks:
        if mat_opt.size and float(np.max(np.linalg.norm(mat_opt.reshape(len(dense_cursors), -1, 3), axis=-1))) > PLAYBACK_CONTACT_LIMIT_METERS - 0.00005:
            all_clear = False
    if all_clear and ray_sampler is not None:
        markers_opt = ray_sampler.sample(q_opt)
        fitted_opt = projected_foot_vectors(markers_opt, proj)[:, 0]
        cross_opt = ray_target_rays[:, 0] * fitted_opt[:, 1] - ray_target_rays[:, 1] * fitted_opt[:, 0]
        dot_opt = np.sum(ray_target_rays * fitted_opt, axis=-1)
        ang_opt = np.abs(np.arctan2(cross_opt, dot_opt))
        for mask in ray_side_masks.values():
            s_angs = ang_opt[mask]
            if len(s_angs) >= 3 and float(np.percentile(s_angs, 95)) > np.deg2rad(14.8):
                all_clear = False
    for ia, ib, ic, ref_min, ref_max in knee_refs:
        cand_ang = angles(pts_opt[:, ia], pts_opt[:, ib], pts_opt[:, ic])
        if float(np.min(cand_ang)) < ref_min - np.deg2rad(1.0) or float(np.max(cand_ang)) > ref_max + np.deg2rad(1.0):
            all_clear = False
    if all_clear and target_pts is not None and tgt_root_range > 0.04:
        cur_root_range = float(np.max(np.linalg.norm(pts_opt[:, None, rig.root] - pts_opt[None, :, rig.root], axis=-1)))
        if cur_root_range < 0.905 * tgt_root_range:
            all_clear = False
    if all_clear and has_hold_settling:
        if float(weighted_settling_speed(pts_opt, names, float(fps), hw_arr)) > float(settling_limit):
            all_clear = False
    return q_opt, {
        'status': 'completed',
        'elapsedSeconds': round(monotonic() - started, 3),
        'nfev': int(nfev_used),
        'finalCost': round(float(best['cost']), 4),
        'initialCost': round(0.5 * float(np.dot(r0, r0)), 4),
        **termination,
        'allMarginsClear': all_clear,
        'cyclic': bool(cyclic),
        'sourceApproval': bool(source_approval),
        'pelvisVerticalRangeMm': round(float(np.ptp(pts_opt[:, pelvis_i, 1]) * 1000.0), 2),
        'endpointMaxJointDistanceMm': round(float(np.linalg.norm(pts_opt[0] - pts_opt[-1], axis=-1).max() * 1000.0), 2),
        'bySide': side_metrics,
    }


def solve_coupled_nonfoot_smooth_proposal(
    *,
    initial_coordinates,
    rig,
    payload,
    pinned,
    contact_targets,
    cyclic=True,
    harmonics=10,
    max_nfev=18,
    source_projection_constraint=None,
    production_sampling_rig=None,
    trajectory_fit_target=None,
    trajectory_fit_limit=None,
    gate_articulation_reference=None,
    anatomy_reference=None,
    fps=30.0,
    hold_weights=None,
    settling_limit=None,
    support_articulation_tracks=None,
    deadline=None,
):
    """Smooth symmetric cyclic proposal for pinned non-foot support (e.g. knee/ankle)."""
    from exercise_motion_pkg.fitting.anatomy.repair_residuals import repair_residuals
    from exercise_motion_pkg.anatomy_constraints import ARTICULATIONS, angles, body_scale
    from exercise_motion_pkg.kinematic_policy import ANATOMY_FIT_MARGIN
    from exercise_motion_pkg.fit_observations import SUPPORT_ARTICULATION_MINIMUM_PRESERVED_RATIO
    from exercise_motion_pkg.fit_constraints import weighted_settling_speed
    from exercise_motion_pkg.native_foot_observations import projected_foot_vectors
    from exercise_motion_pkg.fitting.anatomy.motion_geometry import positional_spans
    from exercise_motion_pkg.quarter_frame_playback import seam_velocity_excess
    from exercise_motion_pkg.rig_coordinates import PLAYBACK_CONTACT_LIMIT_METERS
    from exercise_motion_pkg.rig_sampling import sample_rig

    started = monotonic()
    q0 = np.asarray(initial_coordinates, dtype=float).reshape(-1, rig.width)
    count = len(q0)
    names = list(rig.names)
    pts0 = rig.decode(q0)
    execution = payload.get('canonicalExecution') or {}
    mirror_arms = execution.get('arms') == 'mirrored'
    basis = CoupledSmoothBasis(
        rig, q0, cyclic=bool(cyclic), execution=execution,
        mirror_arms=mirror_arms, harmonics=harmonics, allow_foot_roll=False,
    )
    active_spatial, non_active_cols, leg_and_pelvis = _select_leg_pelvis_spatial_columns(basis, rig)
    if not active_spatial:
        return q0.copy(), {'status': 'no_active_spatial_channels', 'nfev': 0, 'allMarginsClear': False}

    base_sampling, ray_sampler, ray_target_rays, ray_conf, ray_side_masks, proj = _build_ray_sampler_context(
        payload, q0, production_sampling_rig, source_projection_constraint, cyclic,
    )

    pinned_arr = np.asarray(pinned, dtype=bool)
    targets_arr = np.asarray(contact_targets, dtype=float)
    span = count if cyclic else count - 1
    dense_cursors = np.arange(span * 4 + int(not cyclic), dtype=float) / 4.0
    pin_entries = []
    for ji in range(len(names)):
        frames_j = np.flatnonzero(pinned_arr[:, ji])
        if not len(frames_j):
            continue
        tgt_frames = targets_arr[frames_j, ji]
        tgt_mean = np.mean(tgt_frames, axis=0)
        if len(frames_j) == count:
            dense_idx = np.arange(len(dense_cursors), dtype=int)
        else:
            dense_idx = np.unique(np.concatenate([
                np.flatnonzero((dense_cursors >= max(0., f - 1e-9)) & (dense_cursors <= min(float(span), f + 1.) + 1e-9))
                for f in frames_j
            ]))
        pin_entries.append((ji, frames_j, tgt_frames, tgt_mean, dense_idx))

    pin_dense_union = (
        np.unique(np.concatenate([e[4] for e in pin_entries if len(e[4])]))
        if any(len(e[4]) for e in pin_entries) else np.empty(0, dtype=int)
    )
    pin_cursors = dense_cursors[pin_dense_union]
    pin_entries = [
        (ji, frames_j, tgt_frames, tgt_mean, np.searchsorted(pin_dense_union, dense_idx))
        for ji, frames_j, tgt_frames, tgt_mean, dense_idx in pin_entries
    ]

    knee_refs = []
    ankle_refs = []
    if gate_articulation_reference is not None:
        ref_pts = np.asarray(gate_articulation_reference, dtype=float)
        for label, a, b, c, lim_deg in ARTICULATIONS:
            if label.endswith('_knee') and {a, b, c}.issubset(names):
                ia, ib, ic = names.index(a), names.index(b), names.index(c)
                ref_ang = angles(ref_pts[:, ia], ref_pts[:, ib], ref_pts[:, ic])
                knee_refs.append((ia, ib, ic, float(np.min(ref_ang)), float(np.max(ref_ang))))
            elif label.endswith('_ankle') and {a, b, c}.issubset(names):
                ia, ib, ic = names.index(a), names.index(b), names.index(c)
                ref_ang = angles(ref_pts[:, ia], ref_pts[:, ib], ref_pts[:, ic])
                ankle_refs.append((ia, ib, ic, ref_ang, float(np.deg2rad(max(1.0, float(lim_deg) - 0.8)))))

    target_pts = None if trajectory_fit_target is None else np.asarray(trajectory_fit_target, dtype=float)
    target_lim = float(trajectory_fit_limit) if trajectory_fit_limit and float(trajectory_fit_limit) > 0. else 0.02
    tgt_root_range = (
        float(np.max(np.linalg.norm(target_pts[:, None, rig.root] - target_pts[None, :, rig.root], axis=-1)))
        if target_pts is not None else 0.0
    )
    from exercise_motion_pkg.anatomy_constraints import body_scale
    tgt_pos_spans = (
        positional_spans(target_pts, rig.root)
        if target_pts is not None else np.zeros(len(names), dtype=float)
    )
    tgt_moving_mask = (
        tgt_pos_spans > 0.08 * max(float(body_scale(target_pts, names)), 1e-3)
        if target_pts is not None else np.zeros(len(names), dtype=bool)
    )
    anat_ref = pts0 if anatomy_reference is None else np.asarray(anatomy_reference, dtype=float)
    anat_margin = max(float(ANATOMY_FIT_MARGIN) * 10.0, 0.001)
    hw_arr = None if hold_weights is None else np.asarray(hold_weights, dtype=float)
    has_hold_settling = bool(
        hw_arr is not None and settling_limit is not None and np.any(hw_arr > 0.)
    )
    lower_joint_ranges = []
    upper_joint_ranges = []
    if target_pts is not None:
        tgt_spans = positional_spans(target_pts, rig.root)
        scale_est = float(body_scale(target_pts, names))
        for ji, jname in enumerate(names):
            tgt_r = float(tgt_spans[ji])
            if tgt_r > 0.1 * scale_est:
                if jname in leg_and_pelvis:
                    lower_joint_ranges.append((ji, tgt_r))
                else:
                    upper_joint_ranges.append((ji, tgt_r))

    lower_art_targets = []
    upper_art_targets = []
    if support_articulation_tracks:
        for _label, (ia, ib, ic), track_ang in support_articulation_tracks:
            tgt_ptp = float(np.ptp(track_ang))
            if tgt_ptp > 1e-6:
                entry = (int(ia), int(ib), int(ic), tgt_ptp)
                if names[int(ib)] in leg_and_pelvis:
                    lower_art_targets.append(entry)
                else:
                    upper_art_targets.append(entry)

    x0 = basis.base_coeffs[:, active_spatial].copy().ravel()
    best = {'cost': np.inf, 'x': x0.copy()}
    eval_count = [0]
    stage1_deadline = None if deadline is None else started + max(2.0, (deadline - started) * 0.78)

    def eval_res_pure(x):
        coeffs = basis.base_coeffs.copy()
        coeffs[:, active_spatial] = x.reshape(basis.mode_count, len(active_spatial))
        q = basis.decode(coeffs)
        pts = rig.decode(q)
        pin_dense_pts = (
            sample_rig({**base_sampling, 'coordinates': q}, pin_cursors, wrap=bool(cyclic))
            if len(pin_cursors) else np.empty((0, len(names), 3), dtype=float)
        )
        parts = []
        for ji, frames_j, tgt_frames, tgt_mean, dense_idx in pin_entries:
            err_k = pts[frames_j, ji] - tgt_frames
            parts.append((err_k * 8000.0).ravel())
            if len(dense_idx):
                err_d = pin_dense_pts[dense_idx, ji] - tgt_mean[None]
                mag_d = np.linalg.norm(err_d, axis=-1)
                parts.append((err_d * 8000.0).ravel())
                parts.append((np.maximum(0.0, mag_d - 0.00035) * 20000.0).ravel())
        if ray_sampler is not None:
            markers = ray_sampler.sample(q)
            fitted_rays = projected_foot_vectors(markers, proj)[:, 0]
            ray_lens = np.linalg.norm(fitted_rays, axis=-1)
            safe_lens = np.maximum(ray_lens, 1e-9)
            cross = ray_target_rays[:, 0] * fitted_rays[:, 1] - ray_target_rays[:, 1] * fitted_rays[:, 0]
            dot = np.sum(ray_target_rays * fitted_rays, axis=-1)
            ray_angles = np.abs(np.arctan2(cross, dot))
            parts.append(ray_conf * (cross / safe_lens) * 0.5)
            parts.append(np.maximum(0.0, ray_angles - np.deg2rad(13.5)) * np.sqrt(ray_conf) * 50.0)
        if target_pts is not None:
            diff = (pts - target_pts).ravel()
            rms_ratio = float(np.linalg.norm(diff)) / (target_lim * np.sqrt(pts.size))
            w_rms = 15.0 + 300.0 * max(0.0, rms_ratio - 0.85)
            parts.append(diff / (target_lim * np.sqrt(pts.size)) * w_rms)
            if tgt_root_range > 0.04:
                cur_root_range = float(np.max(np.linalg.norm(pts[:, None, rig.root] - pts[None, :, rig.root], axis=-1)))
                parts.append(np.array([max(0.0, 0.94 * tgt_root_range - cur_root_range) * 2000.0]))
            if np.any(tgt_moving_mask):
                cur_pos_spans = positional_spans(pts, rig.root)
                parts.append(np.maximum(0.0, 0.90 * tgt_pos_spans[tgt_moving_mask] - cur_pos_spans[tgt_moving_mask]) * 8000.0)
            if lower_joint_ranges:
                cur_spans = positional_spans(pts, rig.root)
                for ji, tgt_r in lower_joint_ranges:
                    parts.append(np.array([max(0.0, 0.93 * tgt_r - float(cur_spans[ji])) * 3000.0]))
        if has_hold_settling:
            settle_val = float(weighted_settling_speed(pts, names, float(fps), hw_arr))
            parts.append(np.array([max(0.0, settle_val - float(settling_limit) * 0.92) * 40000.0]))
        tol_k = np.deg2rad(0.8)
        for ia, ib, ic, ref_min, ref_max in knee_refs:
            cand_ang = angles(pts[:, ia], pts[:, ib], pts[:, ic])
            parts.append(np.maximum(0.0, (ref_min - tol_k) - cand_ang) * 60.0)
            parts.append(np.maximum(0.0, cand_ang - (ref_max + tol_k)) * 60.0)
        for ia, ib, ic, tgt_ptp in lower_art_targets:
            cur_ptp = float(np.ptp(angles(pts[:, ia], pts[:, ib], pts[:, ic])))
            parts.append(np.array([max(0.0, 0.90 * tgt_ptp - cur_ptp) * 800.0]))
        anat_err, _ = repair_residuals(pts, names, reference=anat_ref, margin=anat_margin)
        parts.append(anat_err.ravel() * 2000.0)
        if cyclic and count >= 4:
            pts_d3 = np.diff(np.concatenate([pts[-2:], pts, pts[:2]], axis=0), n=3, axis=0)
        else:
            pts_d3 = np.diff(pts, n=3, axis=0)
        parts.append(pts_d3.ravel() * 15.0)
        if cyclic and count >= 4:
            pts_root_d2 = np.diff(
                np.concatenate([pts[-1:, rig.root], pts[:, rig.root], pts[:1, rig.root]], axis=0),
                n=2, axis=0,
            )
            parts.append(pts_root_d2.ravel() * 30.0)
        return np.concatenate(parts), True

    def record_res(x, res, tracked):
        eval_count[0] += 1
        cost = 0.5 * float(np.dot(res, res))
        if cost < best['cost']:
            best['cost'] = cost
            best['x'] = np.array(x, copy=True)

    def eval_res(x):
        if stage1_deadline is not None and monotonic() >= stage1_deadline:
            raise TimeoutError('coupled nonfoot smooth proposal deadline exceeded')
        res, tracked = eval_res_pure(x)
        record_res(x, res, tracked)
        return res

    r0 = eval_res(x0)
    init_cost = 0.5 * float(np.dot(r0, r0))
    nfev_used = 0
    try:
        sol = least_squares_pooled_fd(
            eval_res, eval_res_pure, record_res, x0, bounds=(x0 - 0.6, x0 + 0.6),
            diff_step=1e-4, pool=smooth_probe_pool(len(x0)),
            max_nfev=int(max_nfev), ftol=1e-4, xtol=1e-4,
            tr_options={'initial_trust_radius': 0.1},
        )
        nfev_used = int(sol.nfev)
        x_best = best['x'] if best['cost'] < sol.cost else sol.x
    except TimeoutError:
        nfev_used = int(eval_count[0])
        x_best = best['x']

    coeffs_opt = basis.base_coeffs.copy()
    coeffs_opt[:, active_spatial] = x_best.reshape(basis.mode_count, len(active_spatial))
    if non_active_cols:
        coeffs_opt = _upper_body_smooth_polish(
            basis=basis, coeffs_opt=coeffs_opt, non_active_cols=non_active_cols,
            leg_and_pelvis=leg_and_pelvis, rig=rig, names=names,
            target_pts=target_pts, anatomy_reference=anat_ref, anatomy_margin=anat_margin,
            cyclic=bool(cyclic), count=count, deadline=deadline, max_nfev=14,
            fps=fps, hold_weights=hw_arr, settling_limit=settling_limit,
            joint_range_targets=upper_joint_ranges,
            articulation_excursion_targets=upper_art_targets,
        )
    q_opt = basis.decode(coeffs_opt)
    pts_opt = rig.decode(q_opt)
    pin_dense_opt = (
        sample_rig({**base_sampling, 'coordinates': q_opt}, pin_cursors, wrap=bool(cyclic))
        if len(pin_cursors) else np.empty((0, len(names), 3), dtype=float)
    )
    max_pin_err = 0.0
    for ji, frames_j, tgt_frames, tgt_mean, dense_idx in pin_entries:
        max_pin_err = max(max_pin_err, float(np.max(np.linalg.norm(pts_opt[frames_j, ji] - tgt_frames, axis=-1))))
        if len(dense_idx):
            max_pin_err = max(max_pin_err, float(np.max(np.linalg.norm(pin_dense_opt[dense_idx, ji] - tgt_mean[None], axis=-1))))
    all_clear = max_pin_err <= PLAYBACK_CONTACT_LIMIT_METERS - 0.00005
    if all_clear and cyclic and count >= 4:
        sc = float(body_scale(pts_opt, names))
        if seam_velocity_excess(pts_opt, fps=float(fps), scale=sc) > 0.:
            all_clear = False
    if all_clear and ray_sampler is not None:
        markers_opt = ray_sampler.sample(q_opt)
        fitted_opt = projected_foot_vectors(markers_opt, proj)[:, 0]
        cross_opt = ray_target_rays[:, 0] * fitted_opt[:, 1] - ray_target_rays[:, 1] * fitted_opt[:, 0]
        dot_opt = np.sum(ray_target_rays * fitted_opt, axis=-1)
        ang_opt = np.abs(np.arctan2(cross_opt, dot_opt))
        for mask in ray_side_masks.values():
            s_angs = ang_opt[mask]
            if len(s_angs) >= 3 and float(np.percentile(s_angs, 95)) > np.deg2rad(14.8):
                all_clear = False
    if all_clear and target_pts is not None and tgt_root_range > 0.04:
        cur_root_range = float(np.max(np.linalg.norm(pts_opt[:, None, rig.root] - pts_opt[None, :, rig.root], axis=-1)))
        if cur_root_range < 0.905 * tgt_root_range:
            all_clear = False
    if all_clear and has_hold_settling:
        if float(weighted_settling_speed(pts_opt, names, float(fps), hw_arr)) > float(settling_limit):
            all_clear = False
    if all_clear and (lower_joint_ranges or upper_joint_ranges):
        opt_spans = positional_spans(pts_opt, rig.root)
        for ji, tgt_r in lower_joint_ranges + upper_joint_ranges:
            if float(opt_spans[ji]) < 0.905 * tgt_r:
                all_clear = False
    if all_clear and (lower_art_targets or upper_art_targets):
        min_art_ratio = float(SUPPORT_ARTICULATION_MINIMUM_PRESERVED_RATIO) + 0.01
        for ia, ib, ic, tgt_ptp in lower_art_targets + upper_art_targets:
            cur_ptp = float(np.ptp(angles(pts_opt[:, ia], pts_opt[:, ib], pts_opt[:, ic])))
            if cur_ptp / tgt_ptp < min_art_ratio:
                all_clear = False
    if all_clear and has_hold_settling:
        if float(weighted_settling_speed(pts_opt, names, float(fps), hw_arr)) > float(settling_limit):
            all_clear = False
    return q_opt, {
        'status': 'completed',
        'elapsedSeconds': round(monotonic() - started, 3),
        'nfev': int(nfev_used),
        'evalCount': int(eval_count[0]),
        'initialCost': float(init_cost),
        'finalCost': float(best['cost']),
        'maxPinContactErrorMeters': float(max_pin_err),
        'allMarginsClear': bool(all_clear),
        'sagittalTorso': basis.sagittal_torso,
        'mirroredLegs': basis.mirrored_legs,
        'mirroredArms': basis.mirrored_arms,
    }
