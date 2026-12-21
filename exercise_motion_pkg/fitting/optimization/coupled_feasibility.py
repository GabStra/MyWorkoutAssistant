"""Preserve measured physical feasibility during coupled fit proposals."""

import numpy as np

# Numerical tolerance for the *proposal model*, in units of each contact's
# limit. Actual nonlinear trial and final production thresholds are unchanged.
MATERIAL_MODEL_NORM_TOLERANCE = 1e-6
# Search-only interior for a qualified source excursion ratio. Final source
# validation continues to use its original exact 0.85 threshold.
KNEE_EXCURSION_SEARCH_INTERIOR = 1e-4
SOURCE_HEADING_SEARCH_INTERIOR = .001
COUPLED_VECTOR_KEYS = frozenset((
    '_materialVectors', '_trajectoryVector', '_jointContactVectors', '_canonicalStanceVectors',
    '_sourceSupportPathVectors', '_canonicalPoseVectors',
))


def inferred_scene_rotation_contacts_allowed(names, fit_pinned, source_pinned, authorities):
    """Allow placement search only when every pin belongs to inferred soles."""
    fit_pinned = np.asarray(fit_pinned, dtype=bool)
    source_pinned = np.asarray(source_pinned, dtype=bool)
    if (fit_pinned.ndim != 2 or fit_pinned.shape != source_pinned.shape
            or fit_pinned.shape[1] != len(names)):
        raise ValueError('inferred placement contact coverage is malformed')
    covered = np.zeros_like(fit_pinned)
    for authority in authorities:
        episode = getattr(authority, 'material_episode', None)
        if not isinstance(episode, dict) or episode.get('worldXyzObserved') is not False:
            continue
        side = authority.joint_name.removesuffix('_ankle')
        foot_name = side + '_foot'
        frames = np.asarray(authority.fit_frames, dtype=int)
        if (np.any(frames < 0) or np.any(frames >= len(fit_pinned))
                or authority.joint_name != side + '_ankle'):
            raise ValueError('inferred placement contact authority is malformed')
        if foot_name in names and np.any(fit_pinned[frames, names.index(foot_name)]):
            return False
        for joint_name in (authority.joint_name, foot_name):
            if joint_name in names:
                covered[frames, names.index(joint_name)] = True
    return not np.any((fit_pinned | source_pinned) & ~covered)


def coupled_joint_and_canonical_margins(points, targets, pinned, dense_points, names, execution,
                                        *, canonical_vectors_out=None):
    """Use the final stored joint-contact and dense canonical-pose limits."""
    from exercise_motion_pkg.fit_projection import KEYFRAME_CONTACT_LIMIT_METERS
    from exercise_motion_pkg.fitting.contacts.canonical_evidence import canonical_pose_margins

    points = np.asarray(points, dtype=float)
    targets = np.asarray(targets, dtype=float)
    pinned = np.asarray(pinned)
    dense_points = np.asarray(dense_points, dtype=float)
    if (points.ndim != 3 or points.shape[-1] != 3 or targets.shape != points.shape
            or pinned.shape != points.shape[:2] or pinned.dtype != bool
            or dense_points.ndim != 3 or dense_points.shape[1:] != points.shape[1:]
            or len(names) != points.shape[1] or not np.isfinite(points).all()
            or not np.isfinite(targets).all() or not np.isfinite(dense_points).all()):
        raise ValueError('joint contact or canonical trajectory authority is malformed')
    result = {}
    if np.any(pinned):
        result['jointContact'] = 1. - np.linalg.norm((points - targets)[pinned], axis=-1) / KEYFRAME_CONTACT_LIMIT_METERS
    if isinstance(execution, dict):
        allowed = {'arms': {'mirrored', 'unconstrained'},
                   'legs': {'mirrored', 'unconstrained'},
                   'torso': {'sagittal', 'support_aligned', 'unconstrained'}}
        pose = {name: execution[name] for name in allowed if name in execution}
        if any(value not in allowed[name] for name, value in pose.items()):
            raise ValueError('canonical execution mode is invalid')
        if any(value != 'unconstrained' for value in pose.values()):
            vectors = [] if canonical_vectors_out is not None else None
            result['canonicalPose'] = canonical_pose_margins(
                dense_points, names, pose, vectors_out=vectors).ravel() / KEYFRAME_CONTACT_LIMIT_METERS
            if vectors is not None:
                canonical_vectors_out.append(vectors[0].reshape(-1, 3) / KEYFRAME_CONTACT_LIMIT_METERS)
    return result


def coupled_source_support_margins(points, constraint, *, vectors_out=None):
    """Use the final source-relative path and travel gates in the joint model."""
    from exercise_motion_pkg.fit_constraints import (
        _source_support_relative_fit_evidence, _source_support_relative_fit_pairs,
        _projected_source_support_delta,
    )

    evidence = _source_support_relative_fit_evidence(points, constraint)
    if not evidence['available']:
        return None
    path_limit = float(evidence['maximumRmsBodyRatio'])
    travel_limit = float(evidence['minimumTravelRetentionRatio'])
    path = float(evidence['relativePathRmsBodyRatio'])
    retention = evidence['minimumRelevantTravelRetentionRatio']
    if (not np.isfinite([path_limit, travel_limit, path]).all()
            or min(path_limit, travel_limit) <= 0.
            or (retention is not None and not np.isfinite(float(retention)))):
        raise ValueError('source support trajectory evidence is malformed')
    # Keep every relevant support/axis row in the local model. Collapsing
    # them to the currently smallest retention before differentiation hides
    # the next-worst side when the active minimum changes during a step.
    # The minimum of these rows is exactly the unchanged production gate.
    source_spans = evidence.get('sourceTravelRatiosBySupport') or {}
    retentions = evidence.get('travelRetentionRatiosBySupport') or {}
    minimum_source = float(evidence['minimumSourceTravelRelativeDistanceRatio'])
    if source_spans.keys() != retentions.keys() or not np.isfinite(minimum_source):
        raise ValueError('source support trajectory coverage is malformed')
    travel_rows = []
    for support in sorted(source_spans):
        spans = np.asarray(source_spans[support], dtype=float)
        ratios = np.asarray(retentions[support], dtype=float)
        if (spans.ndim != 1 or spans.shape != ratios.shape
                or not np.isfinite(spans).all() or not np.isfinite(ratios).all()):
            raise ValueError('source support trajectory axes are malformed')
        travel_rows.extend((ratios[spans >= minimum_source] / travel_limit - 1.).tolist())
    if not travel_rows:
        travel_rows = [1.]
    if retention is not None and not np.isclose(
            min(travel_rows), float(retention) / travel_limit - 1., rtol=0., atol=1e-10):
        raise ValueError('source support travel rows differ from final gate')
    if vectors_out is not None and evidence['materialMotion']:
        # The final gate derives material motion from observations; the
        # optional fit-prior flag must not suppress its validation vector.
        pairs = _source_support_relative_fit_pairs({
            **constraint, 'supportRelativeMaterialMotion': True})
        if not pairs:
            raise ValueError('source support path vector authority unavailable')
        projection = constraint['projection']
        errors = [(_projected_source_support_delta(points, observation, projection)
                   - _projected_source_support_delta(points, reference, projection)
                   - (np.asarray(observation['sourceDelta'], float)
                      - np.asarray(reference['sourceDelta'], float)))
                  for reference, observation in pairs]
        vector = np.asarray(errors, float).ravel() / (
            float(constraint['normalization']) * path_limit * np.sqrt(len(errors)))
        if not np.isclose(1. - np.linalg.norm(vector), 1. - path / path_limit,
                          rtol=0., atol=1e-8):
            raise ValueError('source support path vector differs from final gate')
        vectors_out.append(vector[None, :])
    return np.r_[1. - path / path_limit if evidence['materialMotion'] else 1., travel_rows]


def coupled_canonical_shoe_margins(payload, sampling_rig, dense_points, cursors, dense_axes):
    """Use native rendered-shoe symmetry rows from the playback owner."""
    from exercise_motion_pkg.foot_geometry import canonical_material_shoe_evidence
    from exercise_motion_pkg.rig_coordinates import PLAYBACK_CONTACT_LIMIT_METERS

    if (payload.get('canonicalExecution') or {}).get('legs') != 'mirrored':
        return None
    # Without a native material-frame binding, final serialization owns the
    # orientation; do not pretend input-frame axes describe a proposed pose.
    if 'materialFrames' not in sampling_rig:
        return None
    rows = {}
    evidence = canonical_material_shoe_evidence(
        {**payload, 'fixedRig': sampling_rig}, dense_points, cursors,
        _sampled_side_axes=dense_axes, dense_margins_out=rows)
    if not evidence.get('required') or not rows:
        raise ValueError('canonical rendered-shoe geometry is unavailable')
    return np.concatenate([np.asarray(rows[key], dtype=float) for key in sorted(rows)]) / PLAYBACK_CONTACT_LIMIT_METERS


def _coupled_playback_candidate(payload, sampling_rig, key_points, targets):
    names = list(sampling_rig['jointNames'])
    key_points, targets = np.asarray(key_points, float), np.asarray(targets, float)
    frames = payload.get('frames') or []
    if (key_points.shape != (len(frames), len(names), 3) or targets.shape != key_points.shape
            or not np.isfinite(key_points).all() or not np.isfinite(targets).all()):
        raise ValueError('coupled playback candidate is malformed')
    return {**payload, 'fixedRig': sampling_rig, 'frames': [
        {**frame, 'joints': dict(zip(names, points.tolist())),
         'supportContactReferenceJoints': dict(zip(names, anchor.tolist()))}
        for frame, points, anchor in zip(frames, key_points, targets)]}


def _cached_verified_dense_review_rows(payload, candidate, source_review_cache):
    """Cache verified dense sole-review rows per immutable fit payload."""
    if source_review_cache is None:
        return None
    if source_review_cache.get('payload') is not payload:
        source_review_cache.clear()
        source_review_cache['payload'] = payload
    if 'rows' not in source_review_cache:
        from copy import deepcopy
        from exercise_motion_pkg.fitting.contacts.sole_support import _dense_sole_review_timeline_rows
        from exercise_motion_pkg.support_contacts import motion_space_support_evidence
        source_evidence = deepcopy(motion_space_support_evidence(candidate))
        source_review_cache['rows'] = _dense_sole_review_timeline_rows(
            source_evidence, candidate, source_evidence.get('stationarySoleIntervalReview') or {})
    return source_review_cache['rows']


def coupled_shoe_orientation_margins(payload, sampling_rig, key_points, targets,
                                     dense_points, cursors, *, source_review_cache=None):
    """Use the final stored and dense sole-orientation validator's signed rows."""
    from exercise_motion_pkg.fitting.contacts.support_measurements import validate_supported_shoe_orientation

    # The playback evidence owner consumes the serialized coordinate shape.
    sampling_view = {**sampling_rig, 'coordinates': np.asarray(
        sampling_rig['coordinates'], dtype=float).tolist()}
    candidate = _coupled_playback_candidate(payload, sampling_view, key_points, targets)
    verified_rows = _cached_verified_dense_review_rows(payload, candidate, source_review_cache)
    rows = []
    report = validate_supported_shoe_orientation(
        candidate, points=np.concatenate((key_points, dense_points)),
        cursors=np.r_[np.arange(len(key_points), dtype=float), cursors],
        signed_margins_out=rows,
        _verified_dense_review_rows=verified_rows)
    if report.get('required') and not rows:
        raise ValueError('shoe orientation restoration authority unavailable')
    return np.asarray(rows, dtype=float) if rows else None


def coupled_dense_joint_contact_margins(payload, sampling_rig, key_points, targets, dense_points, cursors,
                                        *, source_review_cache=None):
    """Resolve dense joint contacts through playback's actual binding owner."""
    from exercise_motion_pkg.fitting.contacts.sole_support import materialize_stationary_sole_support
    from exercise_motion_pkg.contact_constraints import interpolated_contact_mask
    from exercise_motion_pkg.shoe_geometry import foot_scale_from_pose
    from exercise_motion_pkg.rig_coordinates import PLAYBACK_CONTACT_LIMIT_METERS
    from exercise_motion_pkg.fitting.contacts.playback_binding import bind_playback_pins
    from exercise_motion_pkg.fitting.contacts.observed_pins import observed_contact_pins

    names = list(sampling_rig['jointNames'])
    key_points, dense_points, cursors = np.asarray(key_points, float), np.asarray(dense_points, float), np.asarray(cursors, float)
    candidate = _coupled_playback_candidate(payload, sampling_rig, key_points, targets)
    frames = candidate['frames']
    if (dense_points.shape != (len(cursors), len(names), 3)
            or not np.isfinite(dense_points).all() or not np.isfinite(cursors).all()):
        raise ValueError('dense contact candidate is malformed')
    verified_rows = _cached_verified_dense_review_rows(payload, candidate, source_review_cache)
    evidence = materialize_stationary_sole_support(
        candidate, _verified_dense_review_rows=verified_rows)
    tracks = sampling_rig.get('contactFootTracks')
    if isinstance(tracks, dict) and tracks.get('version') == 2:
        evidence['_nativeFootMaterialTracks'] = tracks
        evidence['_nativeFootScale'] = float(foot_scale_from_pose(key_points[0], names))
        evidence['nativeFootGeometry'] = payload.get('nativeFootGeometry')
    binding, error = bind_playback_pins(
        candidate, sampling_rig, evidence, observed_contact_pins(names, len(sampling_rig['coordinates']), evidence))
    if error is not None:
        raise ValueError(f'dense playback contact binding unavailable: {error.get("reason")}')
    first = np.floor(cursors).astype(int)
    last = np.ceil(cursors).astype(int) % len(frames)
    if np.any(first < 0) or np.any(first >= len(frames)):
        raise ValueError('dense contact clock is outside candidate')
    active = interpolated_contact_mask(binding['pinned'], first, last, binding['anchorIds'])
    error = np.linalg.norm(dense_points - binding['anchors'][first], axis=-1)
    indices = tuple(map(tuple, np.argwhere(active)))
    return 1. - error[active] / PLAYBACK_CONTACT_LIMIT_METERS, indices


def coupled_canonical_stance_margins(payload, sampling_rig, key_points, targets,
                                      dense_points, cursors, dense_axes, *, vectors_out=None):
    """Use canonical stance's exact sampled pivot, floor and drift limits."""
    from exercise_motion_pkg.fit_projection import KEYFRAME_CONTACT_LIMIT_METERS
    from exercise_motion_pkg.fitting.contacts.canonical_evidence import canonical_execution_policy_evidence

    if (payload.get('canonicalExecution') or {}).get('stance') != 'stationary_bilateral':
        return None
    candidate = _coupled_playback_candidate(payload, sampling_rig, key_points, targets)
    rows = {}
    vectors = {} if vectors_out is not None else None
    evidence = canonical_execution_policy_evidence(
        candidate, dense_points, sample_positions=cursors, side_axes=dense_axes,
        dense_margins_out=rows, dense_vectors_out=vectors)
    stance = evidence.get('stationaryBilateralStance') or {}
    selected = [np.asarray(rows[key], dtype=float) for key in sorted(rows)
                if key.startswith('canonicalStance:')]
    if not selected or not stance.get('fitContactMaskAvailable') or not stance.get('bothToePivotsPinnedByFitPolicy'):
        raise ValueError('canonical stance authority is unavailable')
    compatibility = stance.get('compatibility')
    if not (compatibility is True or isinstance(compatibility, dict) and compatibility.get('passed') is True):
        raise ValueError('canonical stance is incompatible with support authority')
    result = np.concatenate(selected) / KEYFRAME_CONTACT_LIMIT_METERS
    if vectors_out is not None:
        keys = [key for key in sorted(rows) if key.startswith('canonicalStance:')]
        if sorted(vectors) != keys:
            raise ValueError('canonical stance vector coverage differs')
        value = np.concatenate([vectors[key] for key in keys]) / KEYFRAME_CONTACT_LIMIT_METERS
        if not np.allclose(1. - np.linalg.norm(value, axis=1), result, rtol=0., atol=1e-8):
            raise ValueError('canonical stance vectors differ from measured margins')
        vectors_out.append(value)
    return result


def coupled_inferred_timing_margins(weights, baseline_active):
    """Protect a local inferred contact hypothesis from disappearing as a shortcut.

    This does not claim that timing was observed or prevent a separate,
    explicitly evaluated episode hypothesis from being considered.
    """
    weights = np.asarray(weights, dtype=float)
    active = np.asarray(baseline_active)
    if (weights.ndim != 1 or active.shape != weights.shape or active.dtype != bool
            or not np.isfinite(weights).all() or np.any(weights < 0.) or np.any(weights > 1.)
            or not np.any(active)):
        raise ValueError('inferred timing hypothesis is malformed')
    return np.where(active, 2. * weights - 1., 1.)


def coupled_source_target_directions(rig, coordinates, target, *, jacobian=None):
    """Produce source-target and root-travel directions in the current rig chart.

    These are search directions, not source-fidelity claims or acceptance;
    the joint material, support and temporal constraints still govern trials.
    """
    from scipy.ndimage import gaussian_filter1d

    coordinates = np.asarray(coordinates, dtype=float)
    target = np.asarray(target, dtype=float)
    points = np.asarray(rig.decode(coordinates), dtype=float)
    if (coordinates.ndim != 2 or points.shape != target.shape or points.ndim != 3
            or points.shape[0] != coordinates.shape[0] or points.shape[-1] != 3
            or not np.isfinite(coordinates).all() or not np.isfinite(target).all()
            or not np.isfinite(points).all()):
        raise ValueError('source-target restoration direction is malformed')
    jacobian = rig.fk_jacobian(coordinates) if jacobian is None else jacobian
    if jacobian.shape != (points.size, coordinates.size):
        raise ValueError('source-target rig Jacobian has incompatible dimensions')
    residual = (target - points).ravel()
    gradient = np.asarray(jacobian.T @ residual).reshape(-1)
    diagonal = np.asarray(jacobian.power(2).sum(axis=0)).ravel()
    gradient = (gradient / np.maximum(diagonal, 1e-6)).reshape(coordinates.shape)
    gradient = gaussian_filter1d(gradient, .7, axis=0, mode='nearest')
    root = target[:, rig.root] - points[:, rig.root]
    root -= np.mean(root, axis=0, keepdims=True)
    root = gaussian_filter1d(root, .7, axis=0, mode='nearest')
    root -= np.mean(root, axis=0, keepdims=True)
    root_direction = np.zeros_like(coordinates)
    root_direction[:, :3] = root
    result = []
    for label, direction in (('source_target', gradient), ('source_root_travel', root_direction)):
        maximum = float(np.max(np.abs(direction), initial=0.))
        if maximum > 1e-10:
            result.append((label, direction / maximum))
    return result


def coupled_source_headroom_direction(rig, coordinates, target, pinned, *, jacobian=None):
    """Seek 3-D fit headroom while locally preserving pinned joint positions.

    This is only a search direction; source rays, native sole geometry,
    support and final trajectory evidence are still checked on every trial.
    """
    from scipy.sparse import eye, vstack
    from scipy.sparse.linalg import lsmr

    coordinates = np.asarray(coordinates, dtype=float)
    points = np.asarray(rig.decode(coordinates), dtype=float)
    target, pinned = np.asarray(target, dtype=float), np.asarray(pinned, dtype=bool)
    if (coordinates.ndim != 2 or points.shape != target.shape or points.ndim != 3
            or points.shape[0] != len(coordinates) or points.shape[2] != 3
            or pinned.shape != points.shape[:2] or not np.isfinite(points).all()
            or not np.isfinite(coordinates).all() or not np.isfinite(target).all()):
        raise ValueError('source headroom direction authority is malformed')
    jacobian = (rig.fk_jacobian(coordinates) if jacobian is None else jacobian).tocsr()
    if jacobian.shape != (points.size, coordinates.size):
        raise ValueError('source headroom rig Jacobian dimensions differ')
    active_rows = np.flatnonzero(np.repeat(pinned.reshape(-1), 3))
    system = vstack((jacobian, 3. * jacobian[active_rows],
                     .01 * eye(coordinates.size)), format='csr')
    residual = np.r_[(target - points).ravel(), np.zeros(len(active_rows) + coordinates.size)]
    direction = lsmr(system, residual, atol=1e-5, btol=1e-5, maxiter=300)[0]
    maximum = float(np.max(np.abs(direction), initial=0.))
    if not np.isfinite(maximum):
        raise ValueError('source headroom direction is non-finite')
    return None if maximum <= 1e-10 else direction.reshape(coordinates.shape) / maximum


def coupled_source_support_direction(rig, coordinates, constraint, pinned, *, jacobian=None):
    """Seek the observed support-relative path while retaining planted joints.

    This constructs a search direction only; the full nonlinear source,
    material, support, anatomy and playback checks still decide acceptance.
    """
    from scipy.sparse import eye, vstack
    from scipy.sparse.linalg import lsmr
    from exercise_motion_pkg.fit_constraints import (
        _source_support_relative_fit_jacobian, _source_support_relative_fit_rows,
    )

    coordinates = np.asarray(coordinates, dtype=float)
    points = np.asarray(rig.decode(coordinates), dtype=float)
    pinned = np.asarray(pinned, dtype=bool)
    if (coordinates.ndim != 2 or points.ndim != 3 or points.shape[0] != len(coordinates)
            or points.shape[2] != 3 or pinned.shape != points.shape[:2]
            or not np.isfinite(coordinates).all() or not np.isfinite(points).all()):
        raise ValueError('source-support restoration direction is malformed')
    residual = _source_support_relative_fit_rows(points, constraint)
    if not len(residual):
        return None
    jacobian = rig.fk_jacobian(coordinates) if jacobian is None else jacobian
    if jacobian.shape != (points.size, coordinates.size):
        raise ValueError('source-support rig Jacobian dimensions differ')
    source_jacobian = _source_support_relative_fit_jacobian(
        constraint, frame_count=len(coordinates), joint_count=points.shape[1],
        rig=rig, coordinates=coordinates, fk_jacobian=jacobian)
    if source_jacobian.shape != (len(residual), coordinates.size):
        raise ValueError('source-support residual and Jacobian coverage differs')
    foot_joints = [i for i, name in enumerate(rig.names)
                   if name in ('left_ankle', 'left_foot', 'right_ankle', 'right_foot')]
    rows = [frame * points.shape[1] * 3 + joint * 3 + axis
            for frame in range(len(coordinates)) for joint in foot_joints
            if pinned[frame, joint] for axis in range(3)]
    foot_jacobian = jacobian.tocsr()[rows, :]
    system = vstack((source_jacobian, 3. * foot_jacobian,
                     .01 * eye(coordinates.size)), format='csr')
    target = np.r_[-residual, np.zeros(len(rows) + coordinates.size)]
    direction = lsmr(system, target, atol=1e-5, btol=1e-5, maxiter=300)[0]
    maximum = float(np.max(np.abs(direction), initial=0.))
    if not np.isfinite(maximum):
        raise ValueError('source-support restoration direction is non-finite')
    return None if maximum <= 1e-10 else direction.reshape(coordinates.shape) / maximum


def coupled_canonical_contact_direction(rig, coordinates, execution, targets, pinned,
                                        material_corrections, *, jacobian=None,
                                        source_projection=None, sole_axes=None, sole_normals=None):
    """Joint pose/contact direction with locally stable rendered foot frames.

    This is an FK-linearized search chart, not a contact or source observation.
    Full native playback and the original source gates still validate every step.
    """
    from scipy.spatial.transform import Rotation
    from exercise_motion_pkg.fit_geometry import canonical_bilateral_reference

    coordinates = np.asarray(coordinates, dtype=float)
    points = np.asarray(rig.decode(coordinates), dtype=float)
    targets = np.asarray(targets, dtype=float)
    pinned = np.asarray(pinned, dtype=bool)
    count, width = coordinates.shape
    names = list(rig.names)
    if (points.shape != (count, len(names), 3) or targets.shape != points.shape
            or pinned.shape != points.shape[:2] or not np.isfinite(coordinates).all()
            or not np.isfinite(points).all() or not np.isfinite(targets).all()):
        raise ValueError('canonical contact direction authority is malformed')
    required = ('left_ankle', 'right_ankle', 'left_foot', 'right_foot')
    if not all(name in names for name in required) or not np.any(pinned):
        return None
    if not isinstance(execution, dict) or not any(
            execution.get(key) in ('mirrored', 'sagittal', 'support_aligned')
            for key in ('legs', 'torso')):
        return None
    corrections = {side: np.asarray(material_corrections.get(side), dtype=float)
                   for side in ('left', 'right')}
    if any(value.shape != (count, 3) or not np.isfinite(value).all()
           for value in corrections.values()):
        raise ValueError('canonical contact material corrections are malformed')
    align_sole = source_projection is not None
    if align_sole:
        source_projection = np.asarray(source_projection, dtype=float)
        if (source_projection.shape != (2, 3) or not np.isfinite(source_projection).all()
                or not isinstance(sole_axes, dict) or not isinstance(sole_normals, dict)):
            raise ValueError('canonical sole alignment authority is malformed')
        for side in ('left', 'right'):
            axis = np.asarray(sole_axes.get(side), dtype=float)
            normal = np.asarray(sole_normals.get(side), dtype=float)
            if (axis.shape != (count, 3) or normal.shape != (3,)
                    or not np.isfinite(axis).all() or not np.isfinite(normal).all()
                    or np.linalg.norm(normal) < 1e-8):
                raise ValueError('canonical sole alignment basis is malformed')
    jacobian = (rig.fk_jacobian(coordinates) if jacobian is None else jacobian).tocsr()
    if jacobian.shape != (points.size, coordinates.size):
        raise ValueError('canonical contact rig Jacobian dimensions differ')
    canonical = canonical_bilateral_reference(points, names, execution)
    joint_names = ('pelvis', 'spine1', 'spine2', 'spine3', 'neck', 'head',
                   'left_hip', 'right_hip', 'left_knee', 'right_knee',
                   'left_ankle', 'right_ankle', 'left_foot', 'right_foot',
                   'left_shoulder', 'right_shoulder')
    joints = [names.index(name) for name in joint_names if name in names]
    feet = [names.index(side + '_foot') for side in ('left', 'right')]
    world = rig.global_rotations(coordinates)
    angular = np.zeros((count, 2, 3, width))
    step = 1e-5
    for component in range(width):
        probe = coordinates.copy()
        probe[:, component] += step
        changed = rig.global_rotations(probe)
        for side, joint in enumerate(feet):
            angular[:, side, :, component] = Rotation.from_matrix(
                changed[joint] @ np.swapaxes(world[joint], -1, -2)).as_rotvec() / step
    direction = np.zeros_like(coordinates)
    for frame in range(count):
        rows, desired, weights = [], [], []
        for joint in joints:
            rows.extend(frame * len(names) * 3 + joint * 3 + axis for axis in range(3))
            desired.extend(canonical[frame, joint] - points[frame, joint])
            weights.extend([1.] * 3)
        relative = []
        columns = slice(frame * width, (frame + 1) * width)
        for side in ('left', 'right'):
            ankle, foot = (names.index(side + '_' + part) for part in ('ankle', 'foot'))
            for joint in (ankle, foot):
                if pinned[frame, joint]:
                    rows.extend(frame * len(names) * 3 + joint * 3 + axis for axis in range(3))
                    desired.extend(targets[frame, joint] - points[frame, joint])
                    weights.extend([3.] * 3)
            rows.extend(frame * len(names) * 3 + foot * 3 + axis for axis in range(3))
            desired.extend(-corrections[side][frame])
            weights.extend([3.] * 3)
            ankle_rows = [frame * len(names) * 3 + ankle * 3 + axis for axis in range(3)]
            foot_rows = [frame * len(names) * 3 + foot * 3 + axis for axis in range(3)]
            relative.append((jacobian[foot_rows, columns] - jacobian[ankle_rows, columns]).toarray())
        matrix = jacobian[rows, columns].toarray() * np.asarray(weights)[:, None]
        rhs = np.asarray(desired) * np.asarray(weights)
        if align_sole:
            angular_rows, angular_targets, ray_rows = [], [], []
            for side_index, side in enumerate(('left', 'right')):
                ankle, foot = (names.index(side + '_' + part) for part in ('ankle', 'foot'))
                if not (pinned[frame, ankle] and pinned[frame, foot]):
                    continue
                forward = points[frame, foot] - points[frame, ankle]
                forward /= max(np.linalg.norm(forward), 1e-12)
                lateral = np.asarray(sole_axes[side][frame], dtype=float)
                up = np.cross(lateral, forward)
                up /= max(np.linalg.norm(up), 1e-12)
                normal = np.asarray(sole_normals[side], dtype=float).copy()
                normal /= np.linalg.norm(normal)
                angular_rows.append(angular[frame, side_index])
                angular_targets.extend(np.cross(up, normal))
                projected = source_projection @ forward
                if np.linalg.norm(projected) > 1e-8:
                    perpendicular = np.array([-projected[1], projected[0]]) / np.linalg.norm(projected)
                    ray_rows.append(perpendicular @ source_projection @ relative[side_index])
            if angular_rows:
                matrix = np.vstack((matrix, 5. * np.vstack(angular_rows)))
                rhs = np.r_[rhs, 5. * np.asarray(angular_targets)]
            if ray_rows:
                matrix = np.vstack((matrix, 100. * np.vstack(ray_rows)))
                rhs = np.r_[rhs, np.zeros(len(ray_rows))]
        else:
            # The original direction holds rendered foot frames locally fixed.
            matrix = np.vstack((matrix, 100. * angular[frame].reshape(6, width),
                                100. * np.vstack(relative)))
            rhs = np.r_[rhs, np.zeros(12)]
        direction[frame] = np.linalg.solve(
            matrix.T @ matrix + 1e-3 * np.eye(width), matrix.T @ rhs)
    maximum = float(np.max(np.abs(direction), initial=0.))
    if not np.isfinite(maximum):
        raise ValueError('canonical contact direction is non-finite')
    return None if maximum <= 1e-10 else direction / maximum


def coupled_key_material_corrections(snapshot, frame_count):
    """Average actual keyframe material error vectors by side and clock."""
    material = snapshot.get('material')
    vectors = snapshot.get('materialVectors')
    if not isinstance(material, dict) or not isinstance(vectors, dict) or material.keys() != vectors.keys():
        raise ValueError('material correction authority is malformed')
    sums = {side: np.zeros((frame_count, 3)) for side in ('left', 'right')}
    counts = {side: np.zeros(frame_count, dtype=int) for side in sums}
    for identity, (_, limit, _) in material.items():
        side, clock, cursor, _, _ = identity
        if clock != 'keyframe':
            continue
        frame = int(round(cursor))
        if side not in sums or abs(cursor - frame) > 1e-9 or not 0 <= frame < frame_count:
            raise ValueError('material correction clock or side is malformed')
        vector = np.asarray(vectors[identity], dtype=float) * float(limit)
        if vector.shape != (3,) or not np.isfinite(vector).all():
            raise ValueError('material correction vector is malformed')
        sums[side][frame] += vector
        counts[side][frame] += 1
    return {side: sums[side] / np.maximum(counts[side][:, None], 1) for side in sums}


def coupled_native_marker_direction(rig, coordinates, snapshot, pinned, targets,
                                    projection, *, jacobian=None):
    """Use native sole-marker lever arms to guide a coupled contact proposal."""
    from scipy.spatial.transform import Rotation

    q, pinned, targets = np.asarray(coordinates, float), np.asarray(pinned, bool), np.asarray(targets, float)
    points = np.asarray(rig.decode(q), float)
    projection = np.asarray(projection, float)
    count, width = q.shape
    names = list(rig.names)
    if (points.shape != (count, len(names), 3) or pinned.shape != points.shape[:2]
            or targets.shape != points.shape or projection.shape != (2, 3)
            or not np.isfinite(points).all() or not np.isfinite(targets).all()
            or not np.isfinite(projection).all()):
        raise ValueError('native marker direction authority is malformed')
    material, vectors, markers = (snapshot.get(key) for key in ('material', 'materialVectors', 'materialPoints'))
    if not all(isinstance(value, dict) for value in (material, vectors, markers)) or not (
            material.keys() == vectors.keys() == markers.keys()):
        raise ValueError('native marker direction coverage differs')
    by_frame = [[] for _ in range(count)]
    for identity, (_, limit, _) in material.items():
        side, clock, cursor, mode, _ = identity
        if clock != 'keyframe' or mode != 'stationary':
            continue
        frame = int(round(cursor))
        if side not in ('left', 'right') or abs(cursor - frame) > 1e-9 or not 0 <= frame < count:
            raise ValueError('native marker direction identity is malformed')
        marker, error = np.asarray(markers[identity], float), np.asarray(vectors[identity], float) * limit
        if marker.shape != (3,) or error.shape != (3,) or not np.isfinite(marker).all() or not np.isfinite(error).all():
            raise ValueError('native marker direction sample is malformed')
        by_frame[frame].append((side, marker, error))
    if not any(by_frame):
        return None
    jacobian = (rig.fk_jacobian(q) if jacobian is None else jacobian).tocsr()
    if jacobian.shape != (points.size, q.size):
        raise ValueError('native marker rig Jacobian dimensions differ')
    feet = [names.index(side + '_foot') for side in ('left', 'right')]
    world = rig.global_rotations(q)
    angular = np.zeros((count, 2, 3, width))
    for component in range(width):
        probe = q.copy()
        probe[:, component] += 1e-5
        changed = rig.global_rotations(probe)
        for side, joint in enumerate(feet):
            angular[:, side, :, component] = Rotation.from_matrix(
                changed[joint] @ np.swapaxes(world[joint], -1, -2)).as_rotvec() / 1e-5
    direction = np.zeros_like(q)
    for frame, samples in enumerate(by_frame):
        if not samples:
            continue
        columns = slice(frame * width, (frame + 1) * width)
        matrices, desired = [], []
        for side, marker, error in samples:
            side_index = ('left', 'right').index(side)
            ankle, foot = (names.index(side + '_' + part) for part in ('ankle', 'foot'))
            ankle_rows = [frame * len(names) * 3 + ankle * 3 + axis for axis in range(3)]
            foot_rows = [frame * len(names) * 3 + foot * 3 + axis for axis in range(3)]
            ankle_j = jacobian[ankle_rows, columns].toarray()
            foot_j = jacobian[foot_rows, columns].toarray()
            lever = marker - points[frame, ankle]
            cross = np.array([[0., -lever[2], lever[1]],
                              [lever[2], 0., -lever[0]],
                              [-lever[1], lever[0], 0.]])
            matrices.append(5. * (ankle_j - cross @ angular[frame, side_index]))
            desired.extend(-5. * error)
            for joint, rows in ((ankle, ankle_j), (foot, foot_j)):
                if pinned[frame, joint]:
                    matrices.append(3. * rows)
                    desired.extend(3. * (targets[frame, joint] - points[frame, joint]))
            ray = projection @ (points[frame, foot] - points[frame, ankle])
            if np.linalg.norm(ray) > 1e-8:
                perpendicular = np.array([-ray[1], ray[0]]) / np.linalg.norm(ray)
                matrices.append((100. * perpendicular @ projection @ (foot_j - ankle_j))[None, :])
                desired.append(0.)
        matrix, rhs = np.vstack(matrices), np.asarray(desired)
        direction[frame] = np.linalg.solve(matrix.T @ matrix + 1e-3 * np.eye(width), matrix.T @ rhs)
    maximum = float(np.max(np.abs(direction), initial=0.))
    if not np.isfinite(maximum):
        raise ValueError('native marker direction is non-finite')
    return None if maximum <= 1e-10 else direction / maximum


def coupled_support_chain_direction(rig, coordinates, surface, support_rows, pinned, *,
                                    material_corrections=None, jacobian=None,
                                    support_region='root'):
    """Move the inferred support chain while locally compensating planted feet.

    This is only an FK-linearized search direction. Native material, source,
    anatomy and playback constraints must independently accept any trial.
    """
    from scipy.ndimage import gaussian_filter1d

    coordinates = np.asarray(coordinates, dtype=float)
    pinned = np.asarray(pinned, dtype=bool)
    points = np.asarray(rig.decode(coordinates), dtype=float)
    normal = np.asarray(surface.get('normal'), dtype=float)
    count, width = coordinates.shape
    if (points.ndim != 3 or points.shape[0] != count or points.shape[2] != 3
            or not np.isfinite(coordinates).all() or not np.isfinite(points).all()
            or pinned.shape != points.shape[:2] or len(support_rows) != count
            or normal.shape != (3,) or not np.isfinite(normal).all()
            or abs(np.linalg.norm(normal) - 1.) > 1e-6):
        raise ValueError('support-chain direction authority is malformed')
    distance = np.zeros(count, dtype=float)
    for frame, row in enumerate(support_rows):
        value = row.get('minimumSignedDistance')
        if row.get('active') is True and value is not None:
            distance[frame] = float(value)
    if not np.isfinite(distance).all():
        raise ValueError('support-chain signed distances are malformed')
    distance = gaussian_filter1d(distance, .7, mode='nearest')
    desired = -distance[:, None] * normal
    jacobian = (rig.fk_jacobian(coordinates) if jacobian is None else jacobian).tocsr()
    joint_count = points.shape[1]
    if jacobian.shape != (points.size, coordinates.size):
        raise ValueError('support-chain rig Jacobian dimensions differ')
    foot_joints = [index for index, name in enumerate(rig.names)
                   if name in ('left_ankle', 'left_foot', 'right_ankle', 'right_foot')]
    if support_region == 'root':
        supported_joints = [rig.root]
    elif support_region == 'upper_back':
        required = ('left_shoulder', 'right_shoulder', 'neck')
        if not all(name in rig.names for name in required):
            return None
        supported_joints = [rig.names.index(name) for name in required]
    else:
        raise ValueError('unsupported support-chain region')
    corrections = {} if material_corrections is None else material_corrections
    if (not isinstance(corrections, dict) or any(
            side not in ('left', 'right') or np.asarray(value).shape != (count, 3)
            or not np.isfinite(value).all() for side, value in corrections.items())):
        raise ValueError('support-chain material corrections are malformed')
    corrections = {side: np.asarray(corrections.get(side, np.zeros((count, 3))), dtype=float)
                   for side in ('left', 'right')}
    direction = np.zeros_like(coordinates)
    for frame in range(count):
        anchors = [joint for joint in foot_joints if pinned[frame, joint]]
        joints = supported_joints + anchors
        rows = np.array([frame * joint_count * 3 + joint * 3 + axis
                         for joint in joints for axis in range(3)])
        columns = slice(frame * width, (frame + 1) * width)
        local = jacobian[rows, columns].toarray()
        weights = np.repeat([1.] * len(supported_joints) + [3.] * len(anchors), 3)
        local *= weights[:, None]
        anchor_targets = [-corrections[rig.names[joint].split('_', 1)[0]][frame]
                          for joint in anchors]
        target = np.concatenate([np.tile(desired[frame], len(supported_joints)),
                                 *anchor_targets]) * weights
        direction[frame] = local.T @ np.linalg.solve(
            local @ local.T + np.eye(len(target)) * 1e-4, target)
    maximum = float(np.max(np.abs(direction), initial=0.))
    return None if maximum <= 1e-10 else direction / maximum


def coupled_temporal_margins(points, reference, *, fps, jerk_limit):
    """Signed keyframe jerk and per-joint shake limits used by the fitter."""
    points, reference = np.asarray(points, float), np.asarray(reference, float)
    fps, jerk_limit = float(fps), float(jerk_limit)
    if (points.ndim != 3 or points.shape[-1] != 3 or len(points) < 4
            or reference.shape != points.shape or not np.isfinite(points).all()
            or not np.isfinite(reference).all() or not np.isfinite(fps) or fps <= 0.
            or not np.isfinite(jerk_limit) or jerk_limit <= 0.):
        raise ValueError('temporal feasibility authority is malformed')
    baseline_acceleration = np.sqrt(np.mean(np.diff(reference, n=2, axis=0) ** 2, axis=(0, 2)))
    limits = np.maximum(baseline_acceleration * 1.2, .003 * (30. / fps) ** 2)
    acceleration = np.sqrt(np.mean(np.diff(points, n=2, axis=0) ** 2, axis=(0, 2)))
    jerk = float(np.sqrt(np.mean(np.diff(points, n=3, axis=0) ** 2)))
    return np.r_[1. - jerk / jerk_limit, 1. - acceleration / limits]


def coupled_discontinuity_margins(points, names, *, root_joint, fps, reference_tracks):
    """Use the final source-relative discontinuity detector's signed rows."""
    from exercise_motion_pkg.motion_metrics import track_discontinuity_metrics

    points = np.asarray(points, dtype=float)
    if (points.ndim != 3 or points.shape[1:] != (len(names), 3)
            or not np.isfinite(points).all() or root_joint not in names):
        raise ValueError('discontinuity restoration authority is malformed')
    tracks = {name: points[:, index] for index, name in enumerate(names)}
    height = float(np.median(np.linalg.norm(np.ptp(points, axis=1), axis=-1)))
    signed = {}
    result = track_discontinuity_metrics(
        tracks, root_joint=root_joint, fps=fps, body_height=height,
        reference_tracks=reference_tracks, reference_fps=fps,
        constraint_out=signed, constraints_only=True)
    if not result.get('available') or not signed:
        raise ValueError('discontinuity restoration evidence unavailable')
    if reference_tracks is not None and not all(row['referenceEnabled'] for row in signed.values()):
        raise ValueError('discontinuity source reference unavailable')
    # Both absolute and source-relative events cause the final severe verdict.
    return np.concatenate([np.r_[row['absolute'], row['introduced']] / .01
                           for row in signed.values()])


def coupled_source_foot_margins(points, constraint, *, sampling_rig):
    """Use the production source-camera foot-direction evidence per side."""
    from exercise_motion_pkg.fit_observations import _source_foot_pose_constraint, _source_foot_ray_fit_evidence

    bound = _source_foot_pose_constraint(constraint, sampling_rig=sampling_rig)
    evidence = _source_foot_ray_fit_evidence(points, bound)
    by_side = evidence.get('bySide')
    if not isinstance(by_side, dict) or not by_side:
        raise ValueError('source foot direction authority is unavailable')
    values = {}
    for side, row in sorted(by_side.items()):
        if isinstance(row, dict) and row.get('available') is False and row.get('observationCount') == 0:
            continue
        if not isinstance(row, dict) or row.get('available') is not True:
            raise ValueError('source foot direction side is unavailable')
        if row.get('degenerateObservationCount') != 0:
            raise ValueError('source foot direction includes degenerate observations')
        error = float(row['absoluteAngularResidualP95Degrees'])
        limit = float(row['headingToleranceDegrees'])
        if not np.isfinite([error, limit]).all() or error < 0. or limit <= 0.:
            raise ValueError('source foot direction evidence is malformed')
        values[side] = 1. - error / limit
    if not values:
        raise ValueError('source foot direction has no observed side')
    return values, evidence


def coupled_knee_excursion_margins(points, reference, names, *, interior=0.):
    """Use the qualified source guard, optionally seeking a search interior."""
    from exercise_motion_pkg.anatomy_constraints import ARTICULATIONS, angles
    from exercise_motion_pkg.fit_observations import SUPPORT_ARTICULATION_MINIMUM_PRESERVED_RATIO

    points, reference = np.asarray(points, dtype=float), np.asarray(reference, dtype=float)
    interior = float(interior)
    if (points.shape != reference.shape or points.ndim != 3
            or points.shape[1:] != (len(names), 3) or not np.isfinite(points).all()
            or not np.isfinite(reference).all() or not np.isfinite(interior) or interior < 0.):
        raise ValueError('knee excursion restoration authority is malformed')
    margins = {}
    for label, a, b, c, _ in ARTICULATIONS:
        if not label.endswith('_knee') or not {a, b, c}.issubset(names):
            continue
        indexes = [names.index(joint) for joint in (a, b, c)]
        source_angles = angles(*(reference[:, index] for index in indexes))
        source_range = float(np.ptp(source_angles))
        if source_range <= np.deg2rad(20.):
            continue
        candidate_angles = angles(*(points[:, index] for index in indexes))
        ratio = float(np.ptp(candidate_angles) / source_range)
        margins[label] = ratio / SUPPORT_ARTICULATION_MINIMUM_PRESERVED_RATIO - 1. - interior
    return margins


def coupled_support_margins(snapshot):
    rows = []
    for clock in ('keySupport', 'denseSupport'):
        for row in snapshot[clock]:
            clearance = row['minimumTorsoClearance']
            # No finite intersection means the torso is clear, not a penetration.
            rows.append(1. if clearance is None else 1. + float(clearance) / .002)
            if row['active']:
                distance = row['minimumSignedDistance']
                if distance is None:
                    raise ValueError('active support has no finite footprint distance')
                rows.append(1. - abs(float(distance)) / .002)
            else:
                rows.append(1.)
    return np.asarray(rows, dtype=float)


def coupled_margin_groups(snapshot, *, physical_scales=None):
    """Return signed, normalized native rows using fixed reference scales."""
    groups = {'support': coupled_support_margins(snapshot), 'material': [], 'physical': []}
    for error, limit, _strict in snapshot['material'].values():
        if not np.isfinite([error, limit]).all() or limit <= 0.:
            raise ValueError('invalid native material margin')
        groups['material'].append(1. - error / limit)
    if physical_scales is None:
        physical_scales = {}
        for label, values in snapshot['physical'].items():
            values = np.asarray(values, dtype=float)
            if not np.isfinite(values).all():
                raise ValueError('invalid physical margin')
            physical_scales[label] = max(float(np.max(np.abs(values), initial=0.)), .001)
    if physical_scales.keys() != snapshot['physical'].keys():
        raise ValueError('physical margin coverage changed')
    for label, values in snapshot['physical'].items():
        scale = float(physical_scales[label])
        values = np.asarray(values, dtype=float).reshape(-1)
        if not np.isfinite(values).all() or not np.isfinite(scale) or scale <= 0.:
            raise ValueError('invalid physical margin or scale')
        groups['physical'].extend((values / scale).tolist())
    return {name: np.asarray(values, dtype=float) for name, values in groups.items()}, physical_scales


def coupled_minimax_step(margins, jacobians, lower, upper, *,
                         material_vectors=None, material_jacobian=None,
                         trajectory_vector=None, trajectory_jacobian=None,
                         extra_norm_models=None, soft_families=(), deadline=None,
                         objective_mode='fair'):
    """Joint affine restoration with one bounded worst violation per family.

    Returns only a proposal; nonlinear playback and all existing acceptance
    checks must evaluate the exact proposed state. Previously feasible groups
    have zero slack, while infeasible groups cannot worsen their worst row in
    the local model. This permits individual rows to trade places during a
    coupled restoration rather than freezing every initially passing row.
    """
    from scipy.optimize import linprog
    from scipy.sparse import csr_matrix, hstack, vstack
    from time import monotonic

    if not margins or margins.keys() != jacobians.keys():
        raise ValueError('restoration margin families are mismatched')
    lower, upper = np.asarray(lower, float), np.asarray(upper, float)
    if (lower.ndim != 1 or upper.shape != lower.shape or not np.isfinite(lower).all()
            or not np.isfinite(upper).all() or np.any(lower > 0.) or np.any(upper < 0.)):
        raise ValueError('restoration bounds must contain the initial state')
    families = list(margins)
    if objective_mode not in ('fair', 'balanced', 'heading_interior'):
        raise ValueError('restoration objective mode is invalid')
    soft_families = frozenset(soft_families)
    if not soft_families <= set(families) or soft_families == set(families):
        raise ValueError('restoration soft family coverage is malformed')
    baseline = {}
    blocks, rhs = [], []
    for index, name in enumerate(families):
        values = np.asarray(margins[name], float).reshape(-1)
        jac = np.asarray(jacobians[name], float)
        if (jac.shape != (values.size, lower.size) or not np.isfinite(values).all()
                or not np.isfinite(jac).all()):
            raise ValueError('restoration rows or Jacobian are malformed')
        maximum = max(0., -float(np.min(values, initial=0.)))
        baseline[name] = maximum
        slack = np.zeros((len(values), len(families) + 1))
        slack[:, index] = -1.
        blocks.append(hstack((-csr_matrix(jac), csr_matrix(slack)), format='csr'))
        rhs.append(values)
    # Minimize the largest remaining fraction of any initially failed family;
    # this avoids sacrificing one family merely to improve another by more.
    for index, name in enumerate(families):
        if baseline[name] > 0. and name not in soft_families:
            fair = np.zeros((1, lower.size + len(families) + 1))
            fair[0, lower.size + index] = 1. / baseline[name]
            fair[0, -1] = -1.
            blocks.append(csr_matrix(fair))
            rhs.append(np.zeros(1))
    objective = np.r_[np.zeros(lower.size),
                      [1e-6 / max(baseline[n], 1.) for n in families], 1.]
    vectors = None if material_vectors is None else np.asarray(material_vectors, dtype=float)
    vector_jac = None if material_jacobian is None else np.asarray(material_jacobian, dtype=float)
    if vectors is not None or vector_jac is not None:
        if ('material' not in families or vectors is None or vector_jac is None
                or vectors.shape != (len(margins['material']), 3)
                or vector_jac.shape != (len(vectors), 3, lower.size)
                or not np.isfinite(vectors).all() or not np.isfinite(vector_jac).all()
                or not np.allclose(1. - np.linalg.norm(vectors, axis=1),
                                   margins['material'], rtol=0., atol=1e-8)):
            raise ValueError('material vector model differs from measured contact rows')
    trajectory = None if trajectory_vector is None else np.asarray(trajectory_vector, dtype=float)
    trajectory_jac = None if trajectory_jacobian is None else np.asarray(trajectory_jacobian, dtype=float)
    if trajectory is not None or trajectory_jac is not None:
        if ('trajectoryFit' not in families or trajectory is None or trajectory_jac is None
                or trajectory.ndim != 1 or trajectory_jac.shape != (len(trajectory), lower.size)
                or np.asarray(margins['trajectoryFit']).shape != (1,)
                or not np.isfinite(trajectory).all() or not np.isfinite(trajectory_jac).all()
                or not np.allclose(1. - np.linalg.norm(trajectory), margins['trajectoryFit'],
                                   rtol=0., atol=1e-8)):
            raise ValueError('trajectory vector model differs from measured fit row')
    extra_models = {}
    for family, model in (extra_norm_models or {}).items():
        if family in ('material', 'trajectoryFit') or family not in families or len(model) != 2:
            raise ValueError('extra vector model family is malformed')
        values, jac = (np.asarray(item, dtype=float) for item in model)
        if (values.ndim != 2 or values.shape[0] != len(margins[family])
                or jac.shape != (*values.shape, lower.size)
                or not np.isfinite(values).all() or not np.isfinite(jac).all()
                or not np.allclose(1. - np.linalg.norm(values, axis=1),
                                   margins[family], rtol=0., atol=1e-8)):
            raise ValueError(f'{family} vector model differs from measured rows')
        extra_models[family] = (values, jac)
    bounds = list(zip(lower, upper)) + [
        (0., None if n in soft_families else baseline[n]) for n in families] + [(0., 1.)]
    if vectors is not None and trajectory is not None:
        from exercise_motion_pkg.coupled_smooth_minimax import smooth_minimax_step
        norm_models = {'material': (vectors, vector_jac),
                       'trajectoryFit': (trajectory[None, :], trajectory_jac[None, :, :]),
                       **extra_models}
        proposal_margins = margins
        if objective_mode == 'heading_interior':
            proposal_margins = {
                name: np.asarray(rows) - SOURCE_HEADING_SEARCH_INTERIOR
                if name.startswith('sourceFoot:') else rows
                for name, rows in margins.items()}
        smooth = smooth_minimax_step(
            proposal_margins, jacobians, lower, upper, baseline=baseline,
            soft_families=soft_families, norm_models=norm_models, deadline=deadline,
            objective_mode='balanced' if objective_mode == 'heading_interior' else objective_mode)
        if smooth is not None:
            if objective_mode == 'heading_interior':
                smooth['objectiveMode'] = objective_mode
            return smooth
    if objective_mode != 'fair':
        return {'status': 'not_solved', 'message': 'balanced norm model unavailable or did not converge',
                'baseline': baseline}
    cut_count = 0
    trajectory_cut_count = 0
    extra_cut_counts = {family: 0 for family in extra_models}
    # Supporting half-spaces of the actual affine XYZ norm are added until
    # every material sample satisfies its modeled family slack. This keeps
    # tangential vector motion that a scalar-norm derivative cannot represent.
    for cut_round in range(24):
        if deadline is not None and monotonic() >= deadline:
            raise TimeoutError('coupled material-vector model deadline exceeded')
        result = linprog(objective, A_ub=vstack(blocks, format='csr'), b_ub=np.concatenate(rhs),
                         bounds=bounds, method='highs')
        if not result.success:
            return {'status': 'not_solved', 'message': str(result.message), 'baseline': baseline}
        added = False
        violations = np.empty(0)
        if vectors is not None:
            values = vectors + np.einsum('nck,k->nc', vector_jac, result.x[:lower.size])
            lengths = np.linalg.norm(values, axis=1)
            slack_index = lower.size + families.index('material')
            violations = lengths - (1. + result.x[slack_index])
            offending = np.flatnonzero(violations > MATERIAL_MODEL_NORM_TOLERANCE)
            if len(offending):
                directions = values[offending] / lengths[offending, None]
                coefficients = np.einsum('nc,nck->nk', directions, vector_jac[offending])
                cuts = np.zeros((len(offending), len(objective)))
                cuts[:, :lower.size] = coefficients
                cuts[:, slack_index] = -1.
                blocks.append(csr_matrix(cuts))
                rhs.append(1. - np.einsum('nc,nc->n', directions, vectors[offending]))
                cut_count += len(offending)
                added = True
        if trajectory is not None:
            value = trajectory + trajectory_jac @ result.x[:lower.size]
            length = float(np.linalg.norm(value))
            slack_index = lower.size + families.index('trajectoryFit')
            if length > 1. + result.x[slack_index] + MATERIAL_MODEL_NORM_TOLERANCE:
                direction = value / length
                cut = np.zeros((1, len(objective)))
                cut[0, :lower.size] = direction @ trajectory_jac
                cut[0, slack_index] = -1.
                blocks.append(csr_matrix(cut))
                rhs.append(np.asarray([1. - direction @ trajectory]))
                trajectory_cut_count += 1
                added = True
        for family, (vectors_value, vectors_jac) in extra_models.items():
            values = vectors_value + np.einsum('nck,k->nc', vectors_jac, result.x[:lower.size])
            lengths = np.linalg.norm(values, axis=1)
            slack_index = lower.size + families.index(family)
            offending = np.flatnonzero(
                lengths - (1. + result.x[slack_index]) > MATERIAL_MODEL_NORM_TOLERANCE)
            if len(offending):
                directions = values[offending] / lengths[offending, None]
                cuts = np.zeros((len(offending), len(objective)))
                cuts[:, :lower.size] = np.einsum('nc,nck->nk', directions, vectors_jac[offending])
                cuts[:, slack_index] = -1.
                blocks.append(csr_matrix(cuts))
                rhs.append(1. - np.einsum('nc,nc->n', directions, vectors_value[offending]))
                extra_cut_counts[family] += len(offending)
                added = True
        if not added:
            break
    else:
        return {'status': 'not_solved', 'message': 'vector norm cuts did not converge',
                'baseline': baseline, 'materialCutCount': cut_count,
                'trajectoryCutCount': trajectory_cut_count, 'extraCutCounts': extra_cut_counts,
                'materialCutRounds': 24,
                'materialMaximumNormalizedViolation': float(np.max(violations, initial=0.))}
    return {'status': 'proposal', 'step': np.asarray(result.x[:lower.size]),
            'baseline': baseline, 'modeled': dict(zip(families, result.x[lower.size:-1])),
            'materialCutCount': cut_count, 'trajectoryCutCount': trajectory_cut_count,
            'extraCutCounts': extra_cut_counts}


def coupled_restoration_backtrack(initial, direction, baseline, evaluate, *,
                                  fractions=(1., .5, .25, .125, .0625),
                                  tolerance=1e-8, soft_families=(), proposal_filter=None):
    """Check real nonlinear family deficits before retaining any proposal.

    ``evaluate`` must evaluate the complete same-state constraints and return
    ``(family_margins, independent_checks_passed)``. This routine is a local
    restoration selector, not final candidate validation.
    """
    initial, direction = np.asarray(initial, float), np.asarray(direction, float)
    if (initial.shape != direction.shape or not np.isfinite(initial).all()
            or not np.isfinite(direction).all() or not callable(evaluate)):
        raise ValueError('restoration trial is malformed')
    expected = {name: np.asarray(values, float).reshape(-1) for name, values in baseline.items()}
    soft_families = frozenset(soft_families)
    if not soft_families <= set(expected) or soft_families == set(expected):
        raise ValueError('restoration soft family coverage is malformed')
    if not expected or any(not np.isfinite(value).all() for value in expected.values()):
        raise ValueError('restoration baseline is malformed')
    deficits = {name: max(0., -float(np.min(value, initial=0.)))
                for name, value in expected.items()}
    attempts = []
    for fraction in fractions:
        fraction = float(fraction)
        if not np.isfinite(fraction) or not 0. < fraction <= 1.:
            raise ValueError('restoration fraction is invalid')
        trial = initial + fraction * direction
        groups, checks_passed = evaluate(trial)
        if type(checks_passed) is not bool or not isinstance(groups, dict) or groups.keys() != expected.keys():
            raise ValueError('restoration evaluation is malformed')
        measured = {}
        for name, original in expected.items():
            value = np.asarray(groups[name], float).reshape(-1)
            if value.shape != original.shape or not np.isfinite(value).all():
                raise ValueError('restoration evaluation coverage changed')
            measured[name] = max(0., -float(np.min(value, initial=0.)))
        nonregressing = all(measured[name] <= value + tolerance * max(1., value)
                            for name, value in deficits.items() if name not in soft_families)
        improved = any(measured[name] < value - tolerance * max(1., value)
                       for name, value in deficits.items() if name not in soft_families)
        attempts.append({'fraction': fraction, 'deficits': measured,
                         'previouslyPassingIndependentChecksPreserved': checks_passed})
        if checks_passed and nonregressing and improved:
            if proposal_filter is not None:
                meets_search_target = proposal_filter(groups)
                attempts[-1]['searchTargetImproved'] = meets_search_target
                if not meets_search_target:
                    continue
            return {'status': 'proposal', 'state': trial, 'attempts': attempts}
    return {'status': 'no_improving_proposal', 'state': initial.copy(), 'attempts': attempts}


def coupled_surface_restoration(initial, layout, evaluate, *, deadline=None, evaluate_support=None):
    """Propose a bounded inferred-surface fit, then recheck the full state.

    Pose, timing and material anchors remain unchanged during this block. The
    evaluator and nonlinear backtrack still enforce every existing family.
    """
    from scipy.optimize import least_squares
    from time import monotonic

    initial = np.asarray(initial, dtype=float)
    baseline, independent = evaluate(initial)
    baseline = {key: np.asarray(value, float).reshape(-1) for key, value in baseline.items()
                if key not in COUPLED_VECTOR_KEYS}
    if not independent or not {'support', 'relaxedSupport'} <= baseline.keys():
        return {'status': 'unavailable', 'state': initial.copy()}
    if min(np.min(baseline[key], initial=0.) for key in ('support', 'relaxedSupport')) >= 0.:
        return {'status': 'not_needed', 'state': initial.copy()}
    start, stop = layout.pose_size, layout.timing_start
    if stop - start != 8:
        raise ValueError('inferred surface state dimensions differ')
    initial_surface = initial[start:stop].copy()
    lower, upper = layout.bounds()
    radius = np.array([.08, .08, .08, .15, .15, .15, .08, .08])
    bounds = (np.maximum(lower[start:stop], initial_surface - radius),
              np.minimum(upper[start:stop], initial_surface + radius))
    residual_size = len(baseline['support']) + len(baseline['relaxedSupport']) + 8
    if evaluate_support is None:
        def evaluate_support(value):
            return evaluate(value, derivative=True)[0]

    def residual(surface):
        if deadline is not None and monotonic() >= deadline:
            raise TimeoutError('inferred surface restoration deadline exceeded')
        trial = initial.copy()
        trial[start:stop] = surface
        try:
            groups = evaluate_support(trial)
            return np.r_[np.minimum(groups['support'], 0.),
                         np.minimum(groups['relaxedSupport'], 0.),
                         .001 * (surface - initial_surface)]
        except (ValueError, KeyError, TypeError):
            return np.full(residual_size, 100.)

    result = least_squares(residual, initial_surface, bounds=bounds, max_nfev=12,
                           diff_step=1e-4, ftol=1e-3, xtol=1e-3, gtol=1e-3)
    proposal = initial.copy()
    proposal[start:stop] = result.x

    def measure(value):
        groups, checks = evaluate(value)
        return {key: rows for key, rows in groups.items()
                if key not in COUPLED_VECTOR_KEYS}, checks

    selected = coupled_restoration_backtrack(
        initial, proposal - initial, baseline, measure, fractions=(1., .5, .25, .125),
        soft_families=('relaxedSupport',))
    current = selected['state'].copy()
    polish = []
    columns = np.arange(start, stop)
    for _ in range(4):
        if deadline is not None and monotonic() >= deadline:
            break
        current_groups, _ = measure(current)
        exact = current_groups['support']
        if np.min(exact, initial=0.) >= 0.:
            break
        derivatives = []
        for column in columns:
            if deadline is not None and monotonic() >= deadline:
                break
            probe = current.copy()
            amount = min(1e-4, float(upper[column] - current[column]))
            if amount <= 0.:
                amount = max(-1e-4, float(lower[column] - current[column]))
            if amount == 0.:
                raise ValueError('inferred surface variable has no differentiable room')
            probe[column] += amount
            values = evaluate_support(probe)
            derivatives.append((np.asarray(values['support']) - exact) / amount)
        if len(derivatives) != len(columns):
            break
        step = coupled_minimax_step(
            {'support': exact}, {'support': np.column_stack(derivatives)},
            np.maximum(-.01, lower[columns] - current[columns]),
            np.minimum(.01, upper[columns] - current[columns]), deadline=deadline)
        if step['status'] != 'proposal':
            break
        delta = np.zeros_like(current)
        delta[columns] = step['step']
        candidate = coupled_restoration_backtrack(
            current, delta, current_groups, measure, soft_families=('relaxedSupport',))
        polish.append({key: value for key, value in candidate.items() if key != 'state'})
        if candidate['status'] != 'proposal':
            break
        current = candidate['state'].copy()
    # A sequence of individually safe steps must also improve the original
    # complete hard-family baseline, not merely its last intermediate state.
    final = coupled_restoration_backtrack(
        initial, current - initial, baseline, measure, fractions=(1.,),
        soft_families=('relaxedSupport',))
    return {**final, 'surfaceEvaluations': int(result.nfev), 'minimaxPolish': polish}


def coupled_restoration_iteration(initial, directions, lower, upper, evaluate, *,
                                  evaluate_derivative=None, evaluate_support_derivative=None,
                                  support_only_columns=(), deadline=None, step_size=1e-4,
                                  soft_families=(), state_bounds=None):
    """Linearize a complete coupled state, propose and remeasure a joint step.

    The evaluator owns row identities, scale and independent production gates.
    A deadline or malformed/changed row aborts without adopting a partial step.
    """
    from time import monotonic

    initial = np.asarray(initial, float).reshape(-1)
    directions = np.asarray(directions, float)
    lower, upper = np.asarray(lower, float), np.asarray(upper, float)
    if (directions.ndim != 2 or directions.shape[0] != initial.size
            or directions.shape[1] != lower.size or lower.shape != upper.shape
            or not np.isfinite(directions).all() or not np.isfinite(initial).all()
            or not np.isfinite(step_size) or step_size <= 0.):
        raise ValueError('coupled restoration chart is malformed')

    if evaluate_derivative is not None and not callable(evaluate_derivative):
        raise ValueError('coupled restoration derivative evaluator is malformed')
    state_lower = state_upper = None
    if state_bounds is not None:
        state_lower, state_upper = (np.asarray(value, float).reshape(-1) for value in state_bounds)
        if (state_lower.shape != initial.shape or state_upper.shape != initial.shape
                or np.isnan(state_lower).any() or np.isnan(state_upper).any()
                or np.any(state_lower > initial) or np.any(state_upper < initial)):
            raise ValueError('coupled restoration state bounds are malformed')

    def bounded_step(step):
        if state_lower is None:
            return step
        delta = directions @ step
        fractions = [1.]
        positive, negative = delta > 0., delta < 0.
        if np.any(positive):
            fractions.append(float(np.min((state_upper[positive] - initial[positive]) / delta[positive])))
        if np.any(negative):
            fractions.append(float(np.min((state_lower[negative] - initial[negative]) / delta[negative])))
        fraction = min(fractions)
        return step if fraction >= 1. else step * max(0., np.nextafter(fraction, 0.))

    def measured(value, *, derivative=False, with_vectors=False):
        state_value = np.asarray(value, float)
        if deadline is not None and monotonic() >= deadline:
            raise TimeoutError('coupled restoration deadline exceeded')
        callback = evaluate_derivative if derivative and evaluate_derivative is not None else evaluate
        groups, checks = callback(value)
        if not isinstance(groups, dict) or type(checks) is not bool:
            raise ValueError('coupled restoration evaluation is malformed')
        vectors = groups.get('_materialVectors')
        if vectors is not None:
            vectors = np.asarray(vectors, float).reshape(-1, 3)
            if not np.isfinite(vectors).all():
                raise ValueError('coupled restoration material vectors are malformed')
        trajectory = groups.get('_trajectoryVector')
        if trajectory is not None:
            trajectory = np.asarray(trajectory, float).reshape(-1)
            if not np.isfinite(trajectory).all():
                raise ValueError('coupled restoration trajectory vector is malformed')
        extra = {}
        for key, family in (('_jointContactVectors', 'jointContact'),
                            ('_canonicalPoseVectors', 'canonicalPose'),
                            ('_canonicalStanceVectors', 'canonicalStance'),
                            ('_sourceSupportPathVectors', 'sourceSupportPath')):
            if key in groups:
                value = np.asarray(groups[key], float)
                if value.ndim != 2 or not np.isfinite(value).all():
                    raise ValueError(f'coupled restoration {family} vectors are malformed')
                extra[family] = value
        result = {key: np.asarray(rows, float).reshape(-1) for key, rows in groups.items()
                  if key not in COUPLED_VECTOR_KEYS}
        if state_lower is not None:
            finite_lower, finite_upper = np.isfinite(state_lower), np.isfinite(state_upper)
            result['stateBounds'] = np.r_[state_value[finite_lower] - state_lower[finite_lower],
                                          state_upper[finite_upper] - state_value[finite_upper]]
        return (result, checks, vectors, trajectory, extra) if with_vectors else (result, checks)

    baseline, _, material_vectors, trajectory_vector, extra_vectors = measured(initial, with_vectors=True)
    columns = {key: [] for key in baseline}
    vector_columns = []
    trajectory_columns = []
    extra_columns = {key: [] for key in extra_vectors}
    support_only_set = frozenset(int(c) for c in support_only_columns)
    for column in range(directions.shape[1]):
        # A one-sided derivative also supports variables at their actual bound.
        amount = min(step_size, upper[column]) if upper[column] > 0. else max(-step_size, lower[column])
        if amount == 0.:
            raise ValueError('coupled restoration direction has no feasible step')
        trial_state = initial + amount * directions[:, column]
        if column in support_only_set and evaluate_support_derivative is not None:
            if deadline is not None and monotonic() >= deadline:
                raise TimeoutError('coupled restoration deadline exceeded')
            partial = evaluate_support_derivative(trial_state)
            if not isinstance(partial, dict):
                raise ValueError('coupled restoration support-only evaluation is malformed')
            if state_lower is not None:
                finite_lower, finite_upper = np.isfinite(state_lower), np.isfinite(state_upper)
                partial = {**partial, 'stateBounds': np.r_[
                    trial_state[finite_lower] - state_lower[finite_lower],
                    state_upper[finite_upper] - trial_state[finite_upper]]}
            for key in baseline:
                if key in partial:
                    val = np.asarray(partial[key], float).reshape(-1)
                    if val.shape != baseline[key].shape:
                        raise ValueError('coupled restoration support-only row coverage changed')
                    columns[key].append((val - baseline[key]) / amount)
                else:
                    columns[key].append(np.zeros_like(baseline[key]))
            if material_vectors is not None:
                vector_columns.append(np.zeros_like(material_vectors))
            if trajectory_vector is not None:
                trajectory_columns.append(np.zeros_like(trajectory_vector))
            for family, value in extra_vectors.items():
                extra_columns[family].append(np.zeros_like(value))
            continue
        values, _, vectors, trajectory, extra = measured(
            trial_state, derivative=True, with_vectors=True)
        if values.keys() != baseline.keys():
            raise ValueError('coupled restoration families changed')
        for key in baseline:
            if values[key].shape != baseline[key].shape:
                raise ValueError('coupled restoration row coverage changed')
            columns[key].append((values[key] - baseline[key]) / amount)
        if material_vectors is not None:
            if vectors is None or vectors.shape != material_vectors.shape:
                raise ValueError('coupled restoration material vector coverage changed')
            vector_columns.append((vectors - material_vectors) / amount)
        elif vectors is not None:
            raise ValueError('coupled restoration material vector authority changed')
        if trajectory_vector is not None:
            if trajectory is None or trajectory.shape != trajectory_vector.shape:
                raise ValueError('coupled restoration trajectory vector coverage changed')
            trajectory_columns.append((trajectory - trajectory_vector) / amount)
        elif trajectory is not None:
            raise ValueError('coupled restoration trajectory vector authority changed')
        if extra.keys() != extra_vectors.keys():
            raise ValueError('coupled restoration extra vector authority changed')
        for family, value in extra_vectors.items():
            if extra[family].shape != value.shape:
                raise ValueError(f'coupled restoration {family} vector coverage changed')
            extra_columns[family].append((extra[family] - value) / amount)
    jacobians = {key: np.column_stack(value) for key, value in columns.items()}
    material_jacobian = (np.stack(vector_columns, axis=-1)
                         if material_vectors is not None else None)
    trajectory_jacobian = (np.column_stack(trajectory_columns)
                           if trajectory_vector is not None else None)
    extra_models = {key: (value, np.stack(extra_columns[key], axis=-1))
                    for key, value in extra_vectors.items()}
    trust_trials = []
    mode = 'balanced' if material_vectors is not None and trajectory_vector is not None else 'fair'
    attempts = [(radius, mode) for radius in (1., .25, .0625)]
    heading_rows = [rows for key, rows in baseline.items() if key.startswith('sourceFoot:')]
    # Leave room for percentile rank changes without modifying the measured gate.
    if (mode == 'balanced' and heading_rows and all(np.min(rows) >= 0. for rows in heading_rows)
            and any(np.min(rows) < SOURCE_HEADING_SEARCH_INTERIOR for rows in heading_rows)):
        attempts.insert(0, (1., 'heading_interior'))
    for radius, mode in attempts:
        def solve(model_jacobians, mode):
            return coupled_minimax_step(
                baseline, model_jacobians, lower * radius, upper * radius,
                material_vectors=material_vectors, material_jacobian=material_jacobian,
                trajectory_vector=trajectory_vector, trajectory_jacobian=trajectory_jacobian,
                extra_norm_models=extra_models, soft_families=soft_families, deadline=deadline,
                objective_mode=mode)

        proposal = solve(jacobians, mode)
        if proposal['status'] != 'proposal' and mode == 'balanced':
            mode = 'fair'
            proposal = solve(jacobians, mode)
        if proposal['status'] != 'proposal':
            trust_trials.append({'radiusFraction': radius, 'objectiveMode': mode, 'status': proposal['status'],
                                 **{key: proposal[key] for key in (
                                     'message', 'materialCutCount', 'materialCutRounds',
                                     'materialMaximumNormalizedViolation',
                                     'trajectoryCutCount', 'extraCutCounts')
                                    if key in proposal}})
            continue
        proposal = {**proposal, 'step': bounded_step(proposal['step'])}
        # Refine any hard-family model disproved by the actual full trial.
        # Secants guide search only; exact backtracking remains authoritative.
        original_proposal = proposal
        refined_jacobians = {key: value.copy() for key, value in jacobians.items()}
        refinements = 0
        source_refinements = 0
        refined_families = set()
        for _ in range(3):
            step = proposal['step']
            squared = float(step @ step)
            if squared <= 1e-18:
                break
            actual, _ = measured(initial + directions @ step)
            changed = False
            source_changed = False
            for key in baseline:
                if key in soft_families or not baseline[key].size:
                    continue
                predicted = baseline[key] + refined_jacobians[key] @ step
                threshold = min(0., float(np.min(baseline[key])))
                offending = (actual[key] < threshold - 1e-8) & (predicted > actual[key] + 1e-8)
                if not np.any(offending):
                    continue
                refined_jacobians[key][offending] += (
                    (actual[key][offending] - predicted[offending])[:, None]
                    * step[None, :] / squared)
                changed = True
                source_changed |= key.startswith('sourceFoot:')
                refined_families.add(key)
            if not changed:
                break
            refined = solve(refined_jacobians, mode)
            if refined['status'] != 'proposal':
                break
            proposal = {**refined, 'step': bounded_step(refined['step'])}
            refinements += 1
            source_refinements += int(source_changed)
        def gains_heading_headroom(rows):
            gains = [float(np.min(rows[key]) - np.min(baseline[key]))
                     for key in baseline if key.startswith('sourceFoot:')]
            return min(gains) >= -1e-8 and max(gains) > 1e-8

        proposal_filter = gains_heading_headroom if mode == 'heading_interior' else None
        chosen = coupled_restoration_backtrack(
            initial, directions @ proposal['step'], baseline, measured,
            soft_families=soft_families, proposal_filter=proposal_filter)
        if chosen['status'] != 'proposal' and refinements:
            fallback = coupled_restoration_backtrack(
                initial, directions @ original_proposal['step'], baseline, measured,
                soft_families=soft_families, proposal_filter=proposal_filter)
            if fallback['status'] == 'proposal':
                chosen, proposal = fallback, original_proposal
        if chosen['status'] != 'proposal' and mode == 'balanced':
            fair = solve(jacobians, 'fair')
            if fair['status'] == 'proposal':
                fair = {**fair, 'step': bounded_step(fair['step'])}
                fallback = coupled_restoration_backtrack(
                    initial, directions @ fair['step'], baseline, measured,
                    soft_families=soft_families)
                if fallback['status'] == 'proposal':
                    chosen, proposal = fallback, fair
        trust_trials.append({'radiusFraction': radius, 'objectiveMode': mode, 'status': chosen['status'],
                             'sourceFootSecantRefinements': source_refinements,
                             'constraintSecantRefinements': refinements,
                             'refinedFamilies': sorted(refined_families),
                             'attempts': chosen['attempts']})
        if chosen['status'] == 'proposal':
            return {**chosen, 'model': {key: value for key, value in proposal.items() if key != 'step'},
                    'directionCount': int(directions.shape[1]), 'trustTrials': trust_trials}
    return {'status': 'no_improving_proposal', 'state': initial.copy(),
            'directionCount': int(directions.shape[1]), 'trustTrials': trust_trials}


def coupled_feasibility_snapshot(*, layout, state, rig, sampling_rig, cursors,
                                 cyclic, reference, anatomy_reference, fps,
                                 direction_authority, support_mask, temporal_checks,
                                 policy_failures, support_only=False):
    """Measure actual keyframe/playback bench, material feet and anatomy rows."""
    from exercise_motion_pkg.body_surface_geometry import check_native_torso_surface_contact_clearance
    from exercise_motion_pkg.contact_interpolation import native_material_playback_residuals
    from exercise_motion_pkg.fit_projection import KEYFRAME_CONTACT_LIMIT_METERS
    from exercise_motion_pkg.anatomy_constraints import validate_physical_motion
    from exercise_motion_pkg.rig_coordinates import PLAYBACK_CONTACT_LIMIT_METERS
    from exercise_motion_pkg.kinematic_policy import PLAYBACK_FLOOR_LIMIT_METERS
    from exercise_motion_pkg.rig_sampling import sample_rig
    from exercise_motion_pkg.coupled_support_state import sampled_support_activation

    coordinates, surface, activation = layout.unpack(state)
    if (not isinstance(sampling_rig, dict)
            or list(sampling_rig.get('jointNames') or ()) != list(rig.names)
            or not np.array_equal(np.asarray(sampling_rig.get('coordinates'), dtype=float), coordinates)
            or not np.array_equal(np.asarray(sampling_rig.get('offsets'), dtype=float), rig.offsets)):
        raise ValueError('coupled guard sampling rig differs from the selected state')
    binary = (activation >= .5).astype(float)
    cursors = np.asarray(cursors, dtype=float)
    keys, key_axes = sample_rig(sampling_rig, np.arange(layout.frame_count, dtype=float),
                                wrap=cyclic, return_side_axes=True)
    dense, dense_axes = sample_rig(sampling_rig, cursors, wrap=cyclic, return_side_axes=True)
    if not np.allclose(keys, rig.decode(coordinates), rtol=0., atol=1e-7):
        raise ValueError('coupled guard stored poses differ from production playback')
    sampled_active, _ = sampled_support_activation(binary, cursors, cyclic=cyclic)
    sampled_weights, _ = sampled_support_activation(activation, cursors, cyclic=cyclic)
    binding = layout.source_torso_binding
    key_relaxed_rows = []
    key_support = check_native_torso_surface_contact_clearance(
        keys, rig.names, surface, np.flatnonzero(binary).tolist(), torso_binding=binding,
        relaxed_activation=activation, relaxed_rows_out=key_relaxed_rows)
    dense_relaxed_rows = []
    dense_support = check_native_torso_surface_contact_clearance(
        dense, rig.names, surface, np.flatnonzero(sampled_active).tolist(), torso_binding=binding,
        relaxed_activation=sampled_weights, relaxed_rows_out=dense_relaxed_rows)
    support = {'keySupport': key_support['frames'], 'denseSupport': dense_support['frames'],
               'keyRelaxedRows': key_relaxed_rows[0], 'denseRelaxedRows': dense_relaxed_rows[0],
               'keyPoints': keys}
    if support_only:
        return support

    tracks = sampling_rig.get('contactFootTracks')
    material = {}
    material_vectors = {}
    material_points = {}
    if tracks is not None and (not isinstance(tracks, dict) or tracks.get('version') != 2):
        raise ValueError('coupled guard material contact authority is unsupported')
    if isinstance(tracks, dict) and tracks.get('version') == 2:
        fractional = ~np.isclose(cursors, np.rint(cursors), atol=1e-9, rtol=0.)
        rows = []
        geometry = sampling_rig.get('_nativeFootGeometryForSampling')
        foot_scale = sampling_rig.get('_nativeFootScaleForSampling')
        native_material_playback_residuals(
            keys, rig.names, rig.offsets, tracks, np.arange(layout.frame_count, dtype=float),
            wrap=False, key_side_axes=key_axes, native_geometry=geometry,
            foot_scale=foot_scale, sample_rows_out=rows)
        native_material_playback_residuals(
            dense[fractional], rig.names, rig.offsets, tracks, cursors[fractional],
            wrap=cyclic, fractional_side_axes={side: axes[fractional]
                                              for side, axes in dense_axes.items()},
            native_geometry=geometry, foot_scale=foot_scale, sample_rows_out=rows)
        for row in rows:
            mode, clock = row['mode'], row['clock']
            if mode not in {'stationary', 'verticalOnly'} or clock not in {'keyframe', 'playback'}:
                raise ValueError('coupled guard encountered unsupported material contact')
            limit = (PLAYBACK_FLOOR_LIMIT_METERS if mode == 'verticalOnly'
                     else KEYFRAME_CONTACT_LIMIT_METERS if clock == 'keyframe'
                     else PLAYBACK_CONTACT_LIMIT_METERS)
            identity = (row['side'], clock, float(row['cursor']), mode, str(row['anchorId']))
            if identity in material:
                raise ValueError('coupled guard material row identity is duplicated')
            material[identity] = (float(np.linalg.norm(row['vector'])), float(limit), mode == 'stationary')
            material_vectors[identity] = np.asarray(row['vector'], dtype=float) / limit
            material_points[identity] = np.asarray(row['materialPoint'], dtype=float)
        if not material:
            raise ValueError('coupled guard has no material contact proof')

    physical_margins = {}
    validate_physical_motion(
        keys, rig.names, reference=reference, anatomy_reference=anatomy_reference,
        fps=fps, direction_authority=direction_authority, support_mask=support_mask,
        signed_margins_out=physical_margins)
    temporal = temporal_checks(keys)
    if not isinstance(temporal, dict) or any(type(value) is not bool for value in temporal.values()):
        raise ValueError('coupled guard temporal checks are malformed')
    failures = policy_failures(keys, coordinates)
    if not isinstance(failures, set) or any(not isinstance(value, str) for value in failures):
        raise ValueError('coupled guard source-policy failures are malformed')
    return {**support, 'keyAxes': key_axes,
            'densePoints': dense, 'denseAxes': dense_axes,
            'material': material, 'materialVectors': material_vectors, 'materialPoints': material_points,
            'physical': physical_margins, 'temporal': temporal,
            'policyFailures': failures}


def coupled_feasibility_preserved(before, after):
    """Fail closed if any previously passing measured constraint regresses."""
    for label in ('keySupport', 'denseSupport'):
        left, right = before.get(label), after.get(label)
        if not isinstance(left, list) or not isinstance(right, list) or len(left) != len(right):
            return False, f'{label}_coverage_changed'
        for previous, trial in zip(left, right):
            if previous.get('frameIndex') != trial.get('frameIndex'):
                return False, f'{label}_clock_changed'
            if previous.get('clearancePassed') is True and trial.get('clearancePassed') is not True:
                return False, f'{label}_clearance_regressed'
            if (previous.get('active') is True and previous.get('contactWithinFiniteFootprint') is True
                    and (trial.get('active') is not True
                         or trial.get('contactWithinFiniteFootprint') is not True)):
                return False, f'{label}_contact_regressed'
    old_material, new_material = before.get('material'), after.get('material')
    if not isinstance(old_material, dict) or not isinstance(new_material, dict) or old_material.keys() != new_material.keys():
        return False, 'material_contact_coverage_changed'
    for identity, (old_error, limit, strict) in old_material.items():
        new_error, new_limit, new_strict = new_material[identity]
        if limit != new_limit or strict != new_strict or not np.isfinite([old_error, new_error, limit]).all():
            return False, 'material_contact_authority_changed'
        passed = old_error < limit if strict else old_error <= limit
        trial_passed = new_error < limit if strict else new_error <= limit
        if passed and not trial_passed:
            return False, 'material_contact_regressed'
    old_physical, new_physical = before.get('physical'), after.get('physical')
    if not isinstance(old_physical, dict) or not isinstance(new_physical, dict) or old_physical.keys() != new_physical.keys():
        return False, 'physical_constraint_coverage_changed'
    for label, old_values in old_physical.items():
        old, new = np.asarray(old_values, dtype=float), np.asarray(new_physical[label], dtype=float)
        if old.shape != new.shape or np.isnan(old).any() or np.isnan(new).any():
            return False, 'physical_constraint_values_invalid'
        if np.any((old >= 0.) & (new < 0.)):
            return False, f'physical_constraint_regressed:{label}'
    old_temporal, new_temporal = before.get('temporal'), after.get('temporal')
    if not isinstance(old_temporal, dict) or not isinstance(new_temporal, dict) or old_temporal.keys() != new_temporal.keys():
        return False, 'temporal_constraint_coverage_changed'
    if any(value is True and new_temporal[key] is not True for key, value in old_temporal.items()):
        return False, 'temporal_constraint_regressed'
    old_failures, new_failures = before.get('policyFailures'), after.get('policyFailures')
    if not isinstance(old_failures, set) or not isinstance(new_failures, set):
        return False, 'source_policy_coverage_changed'
    if not new_failures <= old_failures:
        return False, 'source_policy_regressed'
    return True, None
