"""Separate observed articulation from contact-constrained world placement."""
from __future__ import annotations

import numpy as np


def register_contact_placement(points, pinned, root_index, fps, root_reference, *, ground_contacts=None, floor=None, cyclic=False):
    """Register stance anchors together, before freezing them for kinematic fit.

    Unknowns are one translation per frame and one point per observed stance.
    Source-relative limb positions are unchanged. Temporal terms follow the
    independent root reference, preserving flight rather than preferring rest.
    No contact is added across gaps between observed episodes. A cyclic
    payload's stance that continues across the wrap is one physical contact:
    its start and end episodes share a single anchor, while all other repeated
    contacts stay independent.
    """
    from scipy.sparse import bmat, coo_matrix, eye
    from scipy.sparse.linalg import splu

    points = np.asarray(points, dtype=float)
    count = len(points)
    episodes = []
    for joint in range(points.shape[1]):
        bounds = np.flatnonzero(np.diff(np.r_[False, pinned[:, joint], False]))
        episodes.extend((joint, int(start), int(stop)) for start, stop in zip(bounds[::2], bounds[1::2]))
    if not episodes:
        return points.copy(), {'applied': False, 'reason': 'no_stationary_contacts'}
    episode_grounded = [
        bool(floor is not None and ground_contacts is not None
             and np.any(ground_contacts[start:stop, joint]))
        for joint, start, stop in episodes]
    ground_episodes = [index for index, grounded in enumerate(episode_grounded) if grounded]
    anchor_of_episode = list(range(len(episodes)))
    shared_seam_episodes = []
    if cyclic:
        # The first and last samples are adjacent in a loop, so a joint pinned
        # on both sides of the seam is one continuous stance, not two plants.
        # Merge only that seam-contiguous pair and only when its ground state
        # agrees; interior repetitions remain independent anchors.
        for joint in sorted({episode[0] for episode in episodes}):
            joints = [index for index, episode in enumerate(episodes) if episode[0] == joint]
            starts = [index for index in joints if episodes[index][1] == 0]
            stops = [index for index in joints if episodes[index][2] == count]
            for start_index in starts:
                for stop_index in stops:
                    if (start_index != stop_index
                            and episode_grounded[start_index] == episode_grounded[stop_index]):
                        anchor_of_episode[stop_index] = anchor_of_episode[start_index]
                        shared_seam_episodes.append({
                            'jointIndex': int(joint),
                            'episodeFrames': [
                                [episodes[start_index][1], episodes[start_index][2]],
                                [episodes[stop_index][1], episodes[stop_index][2]],
                            ],
                        })
    anchor_slots = sorted(set(anchor_of_episode))
    anchor_column = {slot: index for index, slot in enumerate(anchor_slots)}
    episode_column = [anchor_column[slot] for slot in anchor_of_episode]
    anchor_count = len(anchor_slots)
    if (np.max(abs(np.asarray(root_reference)-points[:, root_index])) < 1e-9
            and all(np.max(np.ptp(points[start:stop, joint], axis=0)) < 1e-9
                    for joint, start, stop in episodes)
            and all(abs(points[episodes[i][1], episodes[i][0], 1]-floor) < 1e-9
                    for i in ground_episodes)):
        # Preserve an already coherent input exactly. Even picometer changes
        # needlessly perturb the nonlinear fit's numerically redundant rotations.
        return points.copy(), {'applied': False, 'reason': 'placement_already_coherent'}
    rows, columns, coefficients, rhs = [], [], [], []

    def append_row(cols, weights, value):
        rows.extend([len(rhs)]*len(cols))
        columns.extend(cols)
        coefficients.extend(weights)
        rhs.append(value)

    reference_correction = np.asarray(root_reference)-points[:, root_index]
    for frame in range(count):
        # In unconstrained flight follow the independent root reference, rather
        # than pulling back toward a known discontinuous placement input.
        append_row([frame], [.2], .2*reference_correction[frame])
    for episode, (joint, start, stop) in enumerate(episodes):
        for frame in range(start, stop):
            append_row([frame, count+episode_column[episode]],
                       [100., -100.], -100.*points[frame, joint])
    temporal_row_start = len(rhs)
    if cyclic and count > 1:
        # Adjacent samples bracket the wrap, so the correction itself must
        # close with the reference's own seam increment. This removes an
        # unpenalized linear translation ramp without flattening genuine root
        # travel, because any reference endpoint step is retained.
        weight = 20.*(fps/30.)
        append_row([0, count-1], [weight, -weight],
                   weight*(reference_correction[0]-reference_correction[-1]))
    for order, stencil in ((2, np.array([1., -2., 1.])), (3, np.array([-1., 3., -3., 1.]))):
        weight = 20.*(fps/30.)**order
        target = np.diff(reference_correction, n=order, axis=0)*weight
        for frame, value in enumerate(target):
            append_row(list(range(frame, frame+order+1)), (stencil*weight).tolist(), value)
    matrix = coo_matrix((coefficients, (rows, columns)), shape=(len(rhs), count+anchor_count)).tocsr()
    rhs = np.asarray(rhs)
    base_matrix, base_rhs = matrix, rhs
    source_jerk = (float(np.sqrt(np.mean(np.diff(root_reference, n=3, axis=0)**2)))
                   if count > 3 else 0.)
    jerk_limit = source_jerk * 1.05 + 1e-7
    # Contact accuracy belongs to the kinematic fit; registration must not
    # buy better anchor alignment by introducing root jitter first.
    for attempt in range(8):
        row_weights = np.ones(len(base_rhs))
        row_weights[temporal_row_start:] = 4. ** attempt
        matrix = base_matrix.multiply(row_weights[:, None]).tocsr()
        rhs = base_rhs * row_weights[:, None]
        # Solve r + A x = b, A.T r = 0 with one sparse factorization for all axes.
        # Long free-flight intervals make iterative least squares converge slowly.
        # The augmented system preserves the same objective without explicitly
        # forming A.T A (which squares the matrix's condition number).
        system = bmat([[eye(matrix.shape[0]), matrix], [matrix.T, None]], format='csc')
        system_rhs = np.vstack([rhs, np.zeros((matrix.shape[1], 3))])
        try:
            solved = splu(system).solve(system_rhs)
        except RuntimeError:
            return points.copy(), {'applied': False, 'reason': 'placement_registration_did_not_converge',
                                   'solver': 'sparse_augmented_lu', 'solverFailure': 'factorization_failed'}
        residual = system @ solved-system_rhs
        scale = float(abs(system).sum(axis=1).max())*np.max(abs(solved))+np.max(abs(system_rhs))
        backward_error = float(np.max(abs(residual))/max(float(scale), np.finfo(float).tiny))
        if not np.isfinite(solved).all() or not np.isfinite(backward_error) or backward_error > 1e-10:
            return points.copy(), {'applied': False, 'reason': 'placement_registration_did_not_converge',
                                   'solver': 'sparse_augmented_lu', 'solverFailure': 'residual_check_failed'}
        translation = solved[matrix.shape[0]:matrix.shape[0]+count]
        if ground_episodes:
            # Eliminate known anchor heights from the vertical solve. A stationary
            # point on an observed floor cannot acquire an arbitrary height after
            # each release. Horizontal anchors and free-flight frames remain free.
            known = np.asarray(sorted({count+episode_column[i] for i in ground_episodes}), dtype=int)
            free = np.ones(matrix.shape[1], dtype=bool)
            free[known] = False
            reduced = matrix[:, free]
            vertical_rhs = rhs[:, 1]-np.asarray(matrix[:, known].sum(axis=1)).ravel()*float(floor)
            vertical_system = bmat([[eye(matrix.shape[0]), reduced], [reduced.T, None]], format='csc')
            vertical_target = np.r_[vertical_rhs, np.zeros(reduced.shape[1])]
            try:
                vertical_solution = splu(vertical_system).solve(vertical_target)
            except RuntimeError:
                return points.copy(), {'applied': False, 'reason': 'placement_registration_did_not_converge',
                                       'solverFailure': 'ground_factorization_failed'}
            vertical_residual = vertical_system@vertical_solution-vertical_target
            vertical_scale = float(abs(vertical_system).sum(axis=1).max())*np.max(abs(vertical_solution))+np.max(abs(vertical_target))
            vertical_error = float(np.max(abs(vertical_residual))/max(float(vertical_scale), np.finfo(float).tiny))
            if not np.isfinite(vertical_solution).all() or not np.isfinite(vertical_error) or vertical_error > 1e-10:
                return points.copy(), {'applied': False, 'reason': 'placement_registration_did_not_converge',
                                       'solverFailure': 'ground_residual_check_failed'}
            translation[:, 1] = vertical_solution[matrix.shape[0]:matrix.shape[0]+count]
            backward_error = max(backward_error, vertical_error)
        root_jerk = (float(np.sqrt(np.mean(np.diff(
            points[:, root_index] + translation, n=3, axis=0)**2))) if count > 3 else 0.)
        if root_jerk <= jerk_limit:
            break
    if root_jerk > jerk_limit:
        return points.copy(), {
            'applied': False, 'reason': 'placement_registration_temporal_conflict',
            'sourceRootJerk': source_jerk, 'registeredRootJerk': root_jerk,
            'rootJerkLimit': jerk_limit, 'temporalSolvePasses': attempt + 1,
        }
    return points+translation[:, None, :], {
        'applied': True, 'policy': 'joint_stance_anchor_registration_v4',
        'temporalSolvePasses': attempt + 1,
        'sourceRootJerk': source_jerk, 'registeredRootJerk': root_jerk,
        'rootJerkLimit': jerk_limit, 'rootTemporalPreserved': root_jerk <= jerk_limit,
        'observedGroundEpisodes': len(ground_episodes),
        'observedEpisodes': len(episodes), 'solver': 'sparse_augmented_lu',
        'cyclic': bool(cyclic), 'sharedSeamAnchors': shared_seam_episodes,
        'independentAnchorCount': anchor_count,
        'solverBackwardError': backward_error,
        'maximumTranslationCorrectionMeters': float(np.linalg.norm(translation, axis=-1).max()),
    }


def contact_consistent_target(target, pinned, anchors, *, root_index=0, root_reference=None):
    """Align each supported pose by translation, using only explicit contacts.

    Reuse a registered root when supplied; contact membership cannot reposition it.
    Otherwise the common displacement preserves articulation. During releases, interpolate
    that displacement rather than constraining the airborne body or adding a
    contact. Contacted points use their independent stance anchors as targets.
    """
    target = np.asarray(target, dtype=float)
    supported = pinned.any(axis=1)
    shift = np.zeros((len(target), 3))
    if root_reference is not None:
        shift = np.asarray(root_reference, dtype=float) - target[:, root_index]
    elif supported.any():
        delta = np.sum((anchors-target)*pinned[:, :, None], axis=1)
        shift[supported] = delta[supported]/pinned.sum(axis=1)[supported, None]
        indices = np.arange(len(target))
        for axis in range(3):
            shift[:, axis] = np.interp(indices, indices[supported], shift[supported, axis])
    grounded = target+shift[:, None, :]
    disagreement = np.linalg.norm((grounded-anchors)[pinned], axis=-1)
    grounded[pinned] = anchors[pinned]
    return grounded, shift, {
        'policy': ('registered_root_contact_target_v2' if root_reference is not None
                   else 'explicit_contact_translation_target_v1'),
        'supportedFrames': int(supported.sum()),
        'maximumPlacementCorrectionMeters': float(np.max(np.linalg.norm(shift, axis=-1), initial=0.)),
        'maximumContactDisagreementAfterTranslationMeters': float(np.max(disagreement, initial=0.)),
    }


def align_registered_contacts_above_floor(points, pinned, foot_indices, floor):
    """Resolve registration's global height gauge without changing articulation.

    Use stationary foot anchors, not an airborne extremity, to establish height.
    Relative support heights remain unchanged; this does not force every foot
    onto the same surface or invent a contact.
    """
    heights = []
    if floor is not None:
        for joint in foot_indices:
            bounds = np.flatnonzero(np.diff(np.r_[False, pinned[:, joint], False]))
            heights.extend(float(np.median(points[start:stop, joint, 1]))
                           for start, stop in zip(bounds[::2], bounds[1::2]))
    shift = max(0., float(floor)-min(heights)) if heights else 0.
    return (points.copy() if shift == 0. else points+np.array([0., shift, 0.])), shift


def root_motion_second_differences(root, fps):
    return np.linalg.norm(np.diff(root, n=2, axis=0), axis=-1) * (fps / 30.) ** 2


ROOT_MOTION_LIMIT_BODY_RATIO = .05


def root_motion_quality(root, fps, scale):
    """Screen abrupt placement changes independently of noisy input motion.

    Constant-speed travel has zero second difference. The 30 Hz normalized
    limit screens rapid changes in translation, not speed, balance, or travel
    direction. This is an animation continuity policy, not a physical force limit.
    """
    root = np.asarray(root, dtype=float)
    if len(root) < 3 or not np.isfinite(root).all() or not np.isfinite(fps) or fps <= 0 or not np.isfinite(scale) or scale <= 0:
        return {'available': False, 'passed': False, 'reason': 'root_motion_unavailable'}
    acceleration = root_motion_second_differences(root, fps)
    limit = ROOT_MOTION_LIMIT_BODY_RATIO * scale
    events = np.flatnonzero(acceleration > limit)+1
    return {'available': True, 'passed': not bool(len(events)),
            'policy': 'root_translation_continuity_v1',
            'maximumSecondDifferenceMetersAt30Hz': float(acceleration.max()),
            'limitMetersAt30Hz': float(limit), 'frames': events.tolist()}


def root_motion_quality_from_payload(payload):
    from exercise_motion_pkg.anatomy_constraints import body_scale

    frames = payload.get('frames') or []
    names = [n for n in payload.get('jointNames', [])
             if all(n in f.get('joints', {}) for f in frames)]
    root = next((n for n in (payload.get('rootJoint'), 'pelvis', 'hips', 'root') if n in names), None)
    if len(frames) < 3 or root is None:
        return {'available': False, 'passed': False, 'reason': 'root_motion_unavailable'}
    points = np.asarray([[f['joints'][n] for n in names] for f in frames], dtype=float)
    return root_motion_quality(points[:, names.index(root)], float(payload.get('fps') or 30.), body_scale(points, names))
