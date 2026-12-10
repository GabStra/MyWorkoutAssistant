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
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation


_CENTERLINE_SAGITTAL_JOINTS = ('spine1', 'spine2', 'spine3', 'neck', 'head')
_BILATERAL_LEG_PREFIXES = ('knee', 'ankle', 'foot')
_BILATERAL_ARM_PREFIXES = ('shoulder', 'elbow', 'wrist', 'hand')


def _rig_offsets_mirror_symmetric(rig, tolerance=1e-3):
    """True when left/right FixedRig bone offsets mirror across local X = 0."""
    offsets = np.asarray(rig.offsets, dtype=float)
    names = list(rig.names)
    checked = 0
    for name in names:
        if not name.startswith('left_'):
            continue
        other = 'right_' + name[5:]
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


class CoupledSmoothBasis:
    """Smooth temporal + symmetry-aware coordinate parameterization for FixedRig."""

    def __init__(self, rig, initial_coordinates, *, cyclic, execution=None,
                 mirror_arms=False, harmonics=5):
        self.rig = rig
        self.names = list(rig.names)
        self.width = int(rig.width)
        self.initial_coordinates = np.asarray(initial_coordinates, dtype=float).copy()
        self.frame_count = len(self.initial_coordinates)
        self.cyclic = bool(cyclic)
        self.execution = dict(execution or {})

        symmetric_rig = _rig_offsets_mirror_symmetric(rig)
        self.sagittal_torso = bool(
            symmetric_rig
            and self.execution.get('torso') in {'sagittal', 'support_aligned'}
            and rig.root in rig.slots
        )
        self.mirrored_legs = bool(
            symmetric_rig and self.execution.get('legs') == 'mirrored'
        )
        self.mirrored_arms = bool(
            symmetric_rig and (self.execution.get('arms') == 'mirrored' or mirror_arms)
        )

        # Build world sagittal reference frame R_sag = [lat0, up0, fwd0] (det = +1).
        self.R_sag = np.eye(3, dtype=float)
        self.lat_offset = 0.0
        if self.sagittal_torso:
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
        if self.mirrored_legs and 'left_foot' in slot_by_name and 'right_foot' in slot_by_name:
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
                ql = q[:, spec['left']:spec['left'] + 3]
                qr = q[:, spec['right']:spec['right'] + 3]
                qr_mir = np.column_stack((qr[:, 0], -qr[:, 1], -qr[:, 2]))
                ch[:, col:col + 3] = 0.5 * (ql + qr_mir)
                col += 3
            elif kind == 'foot_roll':
                ch[:, col] = 0.0
                col += 1
            else:
                s, sz = spec['start'], spec['size']
                ch[:, col:col + sz] = q[:, s:s + sz]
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
    from .render_geometry import native_torso_shell_geometry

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
    from .body_surface_geometry import (
        check_native_torso_surface_contact_clearance,
        evaluate_contact_patch,
    )
    from .controlled_motion import (
        ANATOMY_FIT_MARGIN,
        ARTICULATIONS,
        SUPPORT_ARTICULATION_MINIMUM_PRESERVED_RATIO,
        _source_foot_pose_constraint,
        _source_support_relative_fit_rows,
        angles,
        body_relative_points,
    )
    from .coupled_feasibility import coupled_source_support_margins
    from .equipment_constraints import grip_residual
    from .foot_geometry import foot_scale_from_pose, shoe_vertices
    from .material_region_support import shoe_triangles
    from .native_foot_geometry import native_foot_marker_world
    from .native_material_frames import material_axes
    from .support_geometry import _NATIVE_SHOE_SOLE_RING_VERTICES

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

    from .anatomical_repair import repair_residuals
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
            limit_h = np.deg2rad(8.0)
            for ih, ik, ia, ref_n, valid_h in knee_hinge_refs:
                uc = pts[valid_h, ih] - pts[valid_h, ik]
                vc = pts[valid_h, ia] - pts[valid_h, ik]
                nc = np.cross(uc, vc)
                nc /= np.maximum(np.linalg.norm(nc, axis=-1, keepdims=True), 1e-12)
                dot_h = np.clip(np.sum(nc * ref_n[valid_h], axis=-1), -1.0, 1.0)
                ang_h = np.arccos(dot_h)
                parts.append(np.maximum(0.0, ang_h - limit_h) * 180.0)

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
