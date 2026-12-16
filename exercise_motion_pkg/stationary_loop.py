"""Producer-only proposal for a cyclic hinge with two continuously planted shoes."""
import numpy as np
from scipy.sparse import eye, diags, csr_matrix
from scipy.sparse.linalg import splu
from scipy.spatial.transform import Rotation
from time import monotonic

from .contact_interpolation import _solve_knee
from .native_material_frames import material_axes
from .supported_contact_rig import _material_frame, _material_points, _shortest_rotations
from .loop_seam import seam_closure_acceptance_score


def _plant(rig, values, axes, chains, source, source_world):
    """Match the original barycentric anchors with exact two-bone IK."""
    world = rig.global_rotations(values)
    points = rig.decode(values)
    result = values.copy()
    for side, (chain, episode) in chains.items():
        hip, knee, ankle, foot = chain
        basis, lengths = _material_frame(source[:, ankle], source[:, foot], axes[side])
        # Choose an actual representative orientation, not an averaged matrix.
        sample = np.argmin(np.linalg.norm(basis - np.median(basis, axis=0), axis=(1, 2)))
        normal = basis[sample] @ episode['soleNormalLocalMeters']
        level = _shortest_rotations(np.asarray([episode['surfaceNormal']]), normal[None])[0]
        offset = level @ basis[sample] @ episode['materialOffsetLocalMeters']
        target = episode['targetWorld'] - offset * (lengths[sample] / episode['referenceLengthMeters'])
        goal = np.broadcast_to(target, points[:, ankle].shape)
        hinge = _solve_knee(points[:, hip], points[:, knee], points[:, ankle], goal,
                            np.linalg.norm(rig.offsets[knee]), np.linalg.norm(rig.offsets[ankle]), side)
        thigh = _shortest_rotations(hinge - points[:, hip], points[:, knee] - points[:, hip])
        shin = _shortest_rotations(goal - hinge, points[:, ankle] - points[:, knee])
        parent = world[rig.parents[knee]]
        for joint, rotation in ((knee, thigh @ world[knee]), (ankle, shin @ world[ankle]),
                                (foot, np.broadcast_to(level @ source_world[foot][sample], world[foot].shape))):
            start = rig.slots[joint]
            result[:, start:start+3] = Rotation.from_matrix(
                parent.transpose(0, 2, 1) @ rotation).as_rotvec()
            parent = rotation
    return result


def _full_sole_chains(rig, values, tracks):
    from .controlled_motion import _leg_plant_chain

    count = len(values)
    if (count < 5 or not isinstance(tracks, dict) or tracks.get('version') != 2
            or getattr(rig, 'material_frames', None) is None):
        return None
    chains = {}
    for side in ('left', 'right'):
        chain = _leg_plant_chain(rig, side)
        track = tracks.get(side) or {}
        episodes = track.get('episodes') or []
        if not chain or len(episodes) != 1 or not np.all(track.get('active', False)):
            return None
        episode = episodes[0]
        if (episode.get('startFrame') != 0 or episode.get('endFrame') != count-1
                or episode.get('mode') != 'stationary' or episode.get('regionRole') != 'full_sole'
                or episode.get('worldXyzObserved') is not False
                or any(episode.get(k) is None for k in ('targetWorld', 'soleNormalLocalMeters',
                                                         'referenceLengthMeters', 'materialOffsetLocalMeters'))):
            return None
        chains[side] = chain, episode

    return chains


def cyclic_stance_seed(rig, values, tracks, *, execution, pinned, targets,
                       fps, scale, jerk_limit, deadline):
    """Fit a continuous bilateral stance in a local rotation chart, before LS.

    This is only a proposal. Do not transport an asymmetric or mobile stance,
    change time, move material anchors, or infer pins from the solution.
    """
    from .controlled_motion import (KEYFRAME_CONTACT_LIMIT_METERS, _sampling_payload,
                                    canonical_bilateral_reference)
    if (not isinstance(execution, dict) or execution.get('stance') != 'stationary_bilateral'
            or execution.get('legs') != 'mirrored' or execution.get('torso') != 'sagittal'):
        return None
    chains = _full_sole_chains(rig, values, tracks)
    if not chains:
        return None
    anchors = []
    for chain, episode in chains.values():
        if not np.all(pinned[:, chain[2]]) or not np.allclose(
                episode['surfaceNormal'], [0., 1., 0.], atol=1e-10, rtol=0.):
            return None
        anchors.append(np.asarray(episode['targetWorld'], dtype=float))
    left, right = anchors
    axis = right - left
    if not np.isfinite(axis).all() or abs(axis[1]) > 1e-10 or np.linalg.norm(axis) < 1e-8:
        return None
    axis /= np.linalg.norm(axis)
    midpoint = (left + right) / 2
    source = rig.decode(values)
    hip_l, hip_r = (chains[side][0][0] for side in ('left', 'right'))
    lateral = source[:, hip_r] - source[:, hip_l]
    width = np.linalg.norm(lateral, axis=1)
    if not np.isfinite(width).all() or np.min(width) < 1e-8:
        return None
    lateral /= width[:, None]
    # Require a stationary body plane already consistent with stance.
    if np.min(lateral @ axis) < np.cos(np.deg2rad(2.)):
        return None
    restore_axis = _shortest_rotations(np.broadcast_to(axis, lateral.shape), lateral)
    count = len(values)
    rotations = Rotation.from_rotvec(values[:, 3:].reshape(-1, 3)).as_matrix().reshape(count, -1, 3, 3)
    origin = rotations[0]
    chart = values.copy()
    chart[:, 3:] = Rotation.from_matrix(
        (origin.transpose(0, 2, 1) @ rotations).reshape(-1, 3, 3)).as_rotvec().reshape(count, -1)
    if np.max(np.abs(np.diff(chart[:, 3:], axis=0))) > np.pi / 2:
        return None
    sampling = _sampling_payload(rig, values)
    axes = material_axes(sampling, np.arange(count), coordinates=values)
    world = rig.global_rotations(values)
    shoes = source.copy()
    def reflect(v):
        return v - 2 * (v @ axis) * axis

    headings = []
    for (_, _, ankle, foot), _ in chains.values():
        heading = np.mean(source[:, foot] - source[:, ankle], axis=0)
        heading[1] = 0.
        headings.append(heading)
    common = (headings[0] + reflect(headings[1])) / 2
    if np.linalg.norm(common) < 1e-8:
        return None
    for (side, ((_, _, ankle, foot), _)), before, after in zip(
            chains.items(), headings, (common, reflect(common))):
        yaw = _shortest_rotations(after[None], before[None])[0]
        world[foot] = yaw @ world[foot]
        axes[side] = axes[side] @ yaw.T
        shoes[:, foot] = source[:, ankle] + (source[:, foot] - source[:, ankle]) @ yaw.T

    # Periodic third differences include both sides of the wrap. Factor
    # once per smoothing scale for all root and local angular channels.
    identity = eye(count, format='csc')
    d3 = (identity - identity[np.roll(np.arange(count), 1)]) ** 3
    normal = (d3.T @ d3).tocsc()
    root = rig.slots[rig.root]
    for strength in (1., 4., 16., 64., 256., 1024.):
        if monotonic() >= deadline:
            return None
        weight = strength * (fps / 30.) ** 6
        trial = splu((identity + weight * normal).tocsc()).solve(chart)
        local = Rotation.from_rotvec(trial[:, 3:].reshape(-1, 3)).as_matrix().reshape(rotations.shape)
        trial[:, 3:] = Rotation.from_matrix(
            (origin @ local).reshape(-1, 3, 3)).as_rotvec().reshape(count, -1)
        trial[:, root:root+3] = Rotation.from_matrix(
            restore_axis @ Rotation.from_rotvec(trial[:, root:root+3]).as_matrix()).as_rotvec()
        trial[:, :3] -= ((trial[:, :3] - midpoint) @ axis)[:, None] * axis
        try:
            trial = _plant(rig, trial, axes, chains, shoes, world)
        except ValueError:
            continue
        pose = rig.decode(trial)
        if not np.isfinite(pose).all():
            continue
        if np.mean(np.diff(pose, n=3, axis=0)**2) > jerk_limit**2:
            continue
        if seam_closure_acceptance_score(pose, rig.names, scale=scale) > 1.:
            continue
        pin_error = float(np.max(np.linalg.norm((pose - targets)[pinned], axis=1)))
        symmetry = canonical_bilateral_reference(pose, rig.names, execution)
        if (pin_error > KEYFRAME_CONTACT_LIMIT_METERS or
                np.max(np.linalg.norm(pose - symmetry, axis=2)) > KEYFRAME_CONTACT_LIMIT_METERS):
            continue
        return trial, {'strength': weight, 'maxPinErrorMeters': pin_error,
                       'maxJointShiftMeters': float(np.max(np.linalg.norm(pose - source, axis=2)))}
    return None


def stationary_loop_proposal(rig, values, tracks, *, fps, scale, jerk_limit, deadline):
    """Generate a bounded alternative only for a failing, fully planted wrap."""
    from .controlled_motion import (_sampling_payload, _dense_cyclic_root_samples,
                                    _worst_dense_root_sample, ROOT_CONTACT_REPAIR_MAX_CORRECTION_METERS)
    from .rig_playback import PLAYBACK_CONTACT_LIMIT_METERS, sample_rig_coordinates

    count = len(values)
    chains = _full_sole_chains(rig, values, tracks)
    if not chains:
        return None

    def root_excess(q):
        return _worst_dense_root_sample(_dense_cyclic_root_samples(
            q[:, :3], count=count, fps=fps, scale=scale)[2])['excess']

    source = rig.decode(values)
    if np.mean(np.diff(source, n=3, axis=0)**2) <= jerk_limit**2 or root_excess(values) <= 0:
        return None
    baseline = seam_closure_acceptance_score(source, rig.names, scale=scale)
    # Interior jerk and two wrap-curvature stencils have separate units.
    # Preserve discontinuous rotation charts rather than averaging across pi.
    identity = eye(count, format='csc')
    d = diags([-1., 3., -3., 1.], [0, 1, 2, 3], shape=(count-3, count))
    seam = csr_matrix(([1., -2., 1., 1., -2., 1.],
                       ([0, 0, 0, 1, 1, 1], [count-2, count-1, 0, count-1, 0, 1])), shape=(2, count))
    wrap = seam.T @ seam
    skipped = np.max(np.abs(np.diff(values[:, 3:], axis=0)), axis=0) > np.pi/2
    sampling = _sampling_payload(rig, values)
    source_world = rig.global_rotations(values)
    key_axes = material_axes(sampling, np.arange(count), coordinates=values)
    best = None
    for strength in (8., 16., 32., 64.):
        system = identity + strength * (d.T @ d)
        roots = splu((system + .2 * wrap).tocsc()).solve(values[:, :3])
        for bend in (.125, .25, .5, 1.):
            if monotonic() >= deadline:
                return best
            trial = values.copy()
            trial[:, :3] = roots
            trial[:, 3:] = splu((system + bend * wrap).tocsc()).solve(values[:, 3:])
            trial[:, 3:][:, skipped] = values[:, 3:][:, skipped]
            # Smoothing a rotation vector component-wise can yaw a sagittal
            # hip axis. Preserve the original lateral direction exactly.
            left, right = (chains[side][0][0] for side in ('left', 'right'))
            hips = rig.decode(trial)
            align = _shortest_rotations(source[:, right] - source[:, left],
                                        hips[:, right] - hips[:, left])
            root = rig.slots[rig.root]
            trial[:, root:root+3] = Rotation.from_matrix(
                align @ Rotation.from_rotvec(trial[:, root:root+3]).as_matrix()).as_rotvec()
            try:
                trial = _plant(rig, trial, key_axes, chains, source, source_world)
            except ValueError:
                continue
            points = rig.decode(trial)
            change = float(np.max(np.linalg.norm(points - source, axis=2)))
            if (not np.isfinite(change) or change > ROOT_CONTACT_REPAIR_MAX_CORRECTION_METERS
                    or (best is not None and change >= best[1])
                    or np.mean(np.diff(points, n=3, axis=0)**2) > jerk_limit**2
                    or seam_closure_acceptance_score(points, rig.names, scale=scale) > min(1., baseline)
                    or root_excess(trial) > 0):
                continue
            # The raw FK gate is independent of the contact-aware sampler.
            cursors = np.arange(0., count, .25)
            dense = sample_rig_coordinates(dict(sampling, coordinates=trial), cursors, wrap=True)
            xyz = rig.decode(dense)
            axes = material_axes(sampling, cursors, wrap=True, coordinates=dense)
            if all(np.max(np.linalg.norm(_material_points(
                    xyz[:, chain[2]], xyz[:, chain[3]], axes[side], episode)
                    - episode['targetWorld'], axis=1)) < PLAYBACK_CONTACT_LIMIT_METERS
                   for side, (chain, episode) in chains.items()):
                best = trial, change
    return best
