"""Source foot rays, hinge coordinates and projection residuals."""
from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation
from .fit_geometry import align_vectors
from .anatomy_constraints import ARTICULATIONS
from .sequence_geometry import frame_basis, unit
from .motion_metrics import body_orientation_axes


SUPPORT_ARTICULATION_MINIMUM_PRESERVED_RATIO = .85
# Under required support, contact residuals are ~50× articulation at weight 500;
# raise the soft hinge/head floors so LS cannot invent repair_articulation_distortion.
SUPPORT_ARTICULATION_FIT_WEIGHT = 8000.
# Fit margin below the unchanged 15 degree observed camera-heading gate. The
# gate itself is untouched; the objective keeps headroom so fixing one side
# (for example the keyframe material anchor) cannot push another side over.
SOURCE_FOOT_RAY_FIT_MARGIN_RADIANS = float(np.deg2rad(1.0))
SOURCE_PROJECTION_FIT_WEIGHT = 2.0
# Native toe-only phase is direct source evidence; keep its fit row at the
# existing hard articulation scale while relaxing only the local 3D phase prior.
SOURCE_FOOT_PHASE_FIT_WEIGHT = 500.0


def body_relative_points(points, names):
    axes = body_orientation_axes(points,names)
    basis = frame_basis(axes[:,1],axes[:,0])
    relative = points-points[:,names.index('pelvis'):names.index('pelvis')+1]
    return np.einsum('fji,fkj->fki',basis,relative)


def root_relative_acceleration(points, names):
    root = names.index('pelvis')
    relative = points-points[:, root:root+1]
    return np.sqrt(np.mean(np.diff(relative, n=2, axis=0)**2, axis=(0, 2)))


def hinge_coordinates(points, names, *, basis_points=None):
    """Vectorized version of the final validator's body-local hinge frame.

    ``basis_points`` optionally supplies the torso pose defining the shared body
    frame. When two poses carry the same limb geometry but different torso/arm
    placement (e.g. an initializer baseline versus its source reference), each
    pose must be expressed in one common frame before comparing hinge planes;
    otherwise the per-parent transport mistakes the frame rotation for a limb
    bend change. Limb directions always come from ``points``.
    """
    frame = points if basis_points is None else np.asarray(basis_points, dtype=float)
    if frame.shape != np.shape(points):
        raise ValueError('hinge basis must match the candidate pose shape')
    right = unit(frame[:,names.index('right_shoulder')]-frame[:,names.index('left_shoulder')])
    forward = unit(np.cross(frame[:,names.index('neck')]-frame[:,names.index('pelvis')],right))
    up = unit(np.cross(right,forward))
    basis = np.stack([right,up,forward],axis=1)
    specs = [spec for spec in ARTICULATIONS if spec[0].endswith(('_knee','_elbow'))]
    parent = np.stack([unit(points[:,names.index(a)]-points[:,names.index(h)]) for _,a,h,_,_ in specs],axis=1)
    child = np.stack([unit(points[:,names.index(b)]-points[:,names.index(h)]) for _,_,h,b,_ in specs],axis=1)
    perpendicular = child-parent*np.sum(child*parent,axis=-1,keepdims=True)
    bend = unit(perpendicular)
    return (np.einsum('fai,fhi->fha',basis,parent),
            np.einsum('fai,fhi->fha',basis,bend),np.linalg.norm(perpendicular,axis=-1))


def transported_hinge_dots(source_parent, source_bend, current_parent, current_bend):
    shape = source_parent.shape
    rotation = Rotation.from_rotvec(align_vectors(source_parent.reshape(-1,3),current_parent.reshape(-1,3)))
    transported = rotation.apply(source_bend.reshape(-1,3)).reshape(shape)
    opposite = np.sum(source_parent*current_parent,axis=-1) < -1.+1e-9
    transported[opposite] = source_bend[opposite]
    return np.sum(transported*current_bend,axis=-1)


def _material_foot_ray_observations(observations):
    """Bind source-owned ray calibration identically for initialization and scoring."""
    rays = []
    for row in observations:
        if 'sourceRay' not in row:
            raise ValueError('physical foot ray requires its observed sourceRay')
        bias = float(row.get('materialGaugeBiasRadians') or 0.)
        cosine, sine = np.cos(bias), np.sin(bias)
        rotation = np.asarray([[cosine, -sine], [sine, cosine]])
        observed = {**row, 'targetRay': rotation @ row['sourceRay'],
                    'headingOffsetRadians': bias}
        if row.get('heelPhasePreservation'):
            observed['heelPhasePreservation'] = {
                **row['heelPhasePreservation'],
                'stanceTargetAngleRadians': row['heelPhasePreservation']['stanceTargetAngleRadians']
                    - float(row.get('headingOffsetRadians', 0.)) + bias}
        rays.append(observed)
    return rays


def _source_foot_pose_constraint(constraint, *, sampling_rig=None, playback_payload=None):
    """Bind an explicit raw-fit or actual-playback material pose to observations."""
    result = dict(constraint)
    if sampling_rig is not None and 'materialFrames' in sampling_rig:
        result['_nativeFootObservationRig'] = sampling_rig
        result['_nativeFootObservationWrap'] = bool(sampling_rig.get('_observationWrap', False))
    if playback_payload is not None and 'materialFrames' in (playback_payload.get('fixedRig') or {}):
        result['_nativeFootObservationPayload'] = playback_payload
    if '_nativeFootObservationRig' in result or '_nativeFootObservationPayload' in result:
        result['sourceFootRayObservations'] = _material_foot_ray_observations(
            result.get('sourceFootRayObservations') or [])
    return result


def _source_physical_foot_vectors(constraint, observations, *, projection=None,
                                  sampler=None, obs_indices=None):
    from .native_foot_observations import (
        SourceFootMarkerSampler, playback_foot_markers, projected_foot_vectors)
    if sampler is not None and obs_indices is not None:
        sampling = constraint.get('_nativeFootObservationRig')
        markers = sampler.sample_subset(
            sampling['coordinates'], obs_indices, include_root=False)
        return projected_foot_vectors(markers, constraint['projection'] if projection is None else projection)
    payload = constraint.get('_nativeFootObservationPayload')
    sampling = constraint.get('_nativeFootObservationRig')
    if payload is not None:
        markers = playback_foot_markers(payload, observations)
    elif sampling is not None:
        geometry = (sampling.get('_nativeFootGeometryForSampling')
                    or constraint.get('nativeMarkerGeometry')
                    or (constraint.get('footGeometryPayload') or {}).get('nativeFootGeometry'))
        markers = SourceFootMarkerSampler(sampling, observations, geometry,
            wrap=bool(constraint.get('_nativeFootObservationWrap', False)),
            build_pattern=False).sample(sampling['coordinates'])
    else:
        if 'materialFrames' in ((constraint.get('footGeometryPayload') or {}).get('fixedRig') or {}):
            raise ValueError('new-mode foot observations require an explicit current material pose')
        return None
    return projected_foot_vectors(markers, constraint['projection'] if projection is None else projection)


def _source_projection_fit_rows(candidate, constraint, native_side_axes=None, *, native_sampling_rig=None):
    constraint = _source_foot_pose_constraint(constraint, sampling_rig=native_sampling_rig)
    if not constraint.get('available'):
        return np.empty(0, dtype=float)
    projection = constraint['projection']
    offset = constraint['offset']
    normalization = constraint['normalization']
    weight = constraint['weight']
    rows = []
    point_observations = _source_projection_point_observations(constraint)
    for observation in point_observations:
        left = observation['leftFrame']
        right = observation['rightFrame']
        alpha = observation['alpha']
        point = (candidate[left, observation['jointIndex']] * (1. - alpha)
                 + candidate[right, observation['jointIndex']] * alpha)
        error = projection @ point + offset - observation['sourcePoint']
        confidence_weight = observation.get(
            'fitConfidenceWeight', observation['confidenceWeight'])
        rows.extend((weight * confidence_weight * error / normalization).tolist())
    rows.extend(_source_foot_ray_fit_rows(candidate, constraint).tolist())
    rows.extend(_source_foot_material_heel_fit_rows(candidate, constraint).tolist())
    rows.extend(_source_native_marker_vector_fit_rows(
        candidate, constraint, native_side_axes).tolist())
    return np.asarray(rows, dtype=float)


def _source_native_marker_row_values(candidate, constraint, observations, physical=None):
    """Flattened native heel-to-toe rows for an explicit observation slice.

    Shared by the full fit rows and the sparse physical-foot Jacobian so a
    grouped finite-difference probe can evaluate only the observations its
    pattern touches without duplicating the row formula. ``None`` means the
    physical material pose is unavailable and the caller must use the legacy
    side-axis path.
    """
    if physical is None:
        physical = _source_physical_foot_vectors(constraint, observations)
    if physical is None:
        return None
    return np.asarray([SOURCE_PROJECTION_FIT_WEIGHT * row['confidenceWeight']
                       * (vector[1]-np.asarray(row['sourceHeelToToeVector']))
                       for row, vector in zip(observations, physical)]).ravel()


def _source_native_marker_vector_fit_rows(candidate, constraint, side_axes):
    observations = constraint.get('sourceFootNativeMarkerVectorObservations') or []
    geometry = constraint.get('nativeMarkerGeometry')
    physical_rows = _source_native_marker_row_values(
        candidate, constraint, observations)
    if physical_rows is not None:
        return physical_rows
    if not observations or not isinstance(geometry, dict) or not isinstance(side_axes, dict):
        return np.empty(0, dtype=float)
    from .native_marker_projection import native_heel_toe_image_residual

    projection = np.asarray(constraint['projection'], dtype=float)
    rows = []
    for observation in observations:
        side = observation['motionSide']
        axes = side_axes.get(side)
        if axes is None:
            continue
        left, right, alpha = (
            observation['leftFrame'], observation['rightFrame'], observation['alpha'],
        )
        ankle_index, ball_index = (
            observation['ankleJointIndex'], observation['footJointIndex'],
        )
        ankle = (candidate[left, ankle_index] * (1. - alpha)
                 + candidate[right, ankle_index] * alpha)
        ball = (candidate[left, ball_index] * (1. - alpha)
                + candidate[right, ball_index] * alpha)
        axis = (axes[left] * (1. - alpha) + axes[right] * alpha)
        axis /= max(float(np.linalg.norm(axis)), 1e-12)
        target = np.asarray(observation['sourceHeelToToeVector'], dtype=float)
        fitted = native_heel_toe_image_residual(
            ankle[None, :], ball[None, :], axis[None, :],
            geometry['sides'][side], projection, target[None, :],
        )[0]
        weight = SOURCE_PROJECTION_FIT_WEIGHT * observation['confidenceWeight']
        rows.extend((weight * fitted).tolist())
    return np.asarray(rows, dtype=float)


def _source_projection_point_observations(constraint):
    return [
        *(constraint.get('observations') or []),
        *(constraint.get('sourceFootPointObservations') or []),
    ]


def _source_foot_ray_heading_tolerance_radians():
    """Single shared heading tolerance used by the ray gate and its fit hinge."""
    ankle_tolerances = [limit for label, _, _, _, limit in ARTICULATIONS
                        if label.endswith('_ankle')]
    tolerance = float(min(15., *ankle_tolerances)) if ankle_tolerances else 15.
    return float(np.deg2rad(tolerance))


def _source_foot_ray_hinge_sides(constraint):
    """Sides whose observed camera-heading gate needs a fit hinge row.

    The acceptance gate applies the unchanged 15 degree p95 limit to every
    side that has at least enough observations for a percentile, whether or not
    the target was material-gauge debiased.  A side whose heel is unobserved
    (``source_direction_applicability`` ``not_applicable``) still has observed
    camera rays, so omitting its hinge left the objective unable to reach the
    gate it would be measured against.  The shared residual rows and the
    physical Jacobian layout must select exactly the same sides, so both derive
    them here from observation metadata alone.
    """
    if (constraint.get('_nativeFootObservationRig') is None
            and constraint.get('_nativeFootObservationPayload') is None):
        return []
    if constraint.get('_nativeFootSkipHinge'):
        # The grouped physical-foot Jacobian evaluates a hinge explicitly from
        # the full per-side angle clock; subset probes must not emit a hinge
        # computed from the subset alone.
        return []
    observations = constraint.get('sourceFootRayObservations') or []
    sides = sorted({row.get('sourceSide') for row in observations
                    if row.get('sourceSide') in ('left', 'right')})
    return [side for side in sides
            if sum(row.get('sourceSide') == side for row in observations) >= 3]


def _source_foot_ray_observation_values(candidate, constraint, observations,
                                        physical=None):
    """Per-observation ray fit row and its heading angle (``None`` if degenerate).

    The angle is the exact quantity the bounded p95 hinge consumes. Returning it
    beside the row lets the grouped physical-foot Jacobian refresh a hinge from
    only the observations a probe actually moves.
    """
    if not observations:
        return np.empty(0, dtype=float), []
    projection = constraint['projection']
    weight = constraint.get('sourceFootRayWeight', constraint['weight'])
    if physical is None:
        physical = _source_physical_foot_vectors(constraint, observations)
    rows = []
    angles = []
    for observation_index, observation in enumerate(observations):
        if physical is not None:
            fitted_ray = physical[observation_index, 0]
        else:
            left, right, alpha = (
                observation['leftFrame'], observation['rightFrame'], observation['alpha'],
            )
            ankle_index = observation['ankleJointIndex']
            foot_index = observation['footJointIndex']
            ankle = (candidate[left, ankle_index] * (1. - alpha)
                     + candidate[right, ankle_index] * alpha)
            foot = (candidate[left, foot_index] * (1. - alpha)
                    + candidate[right, foot_index] * alpha)
            fitted_ray = projection @ (foot - ankle)
        length = float(np.linalg.norm(fitted_ray))
        if length <= 1e-9:
            rows.append(0.)
            angles.append(None)
            continue
        target = observation['targetRay']
        cross = float(target[0] * fitted_ray[1] - target[1] * fitted_ray[0])
        dot = float(np.dot(target, fitted_ray))
        angles.append(abs(float(np.arctan2(cross, dot))))
        rows.append(weight * observation['confidenceWeight'] * cross / length)
    return np.asarray(rows, dtype=float), angles


def _source_foot_ray_hinge_row(side_angles):
    """Bounded p95 heading hinge for one gauge-debiased side."""
    values = side_angles or []
    limit = _source_foot_ray_heading_tolerance_radians() - SOURCE_FOOT_RAY_FIT_MARGIN_RADIANS
    return float(SUPPORT_ARTICULATION_FIT_WEIGHT * max(0., (
        float(np.percentile(values, 95)) - limit
        if len(values) >= 3 else 0.)))


def _source_foot_ray_fit_rows(candidate, constraint):
    """Preserve observed ankle-to-toe heading changes without adding contact pins."""
    observations = constraint.get('sourceFootRayObservations') or []
    if not observations:
        return np.empty(0, dtype=float)
    values, angles = _source_foot_ray_observation_values(
        candidate, constraint, observations)
    residuals_by_side = {}
    for observation, angle in zip(observations, angles):
        if angle is not None:
            residuals_by_side.setdefault(observation.get('sourceSide'), []).append(angle)
    rows = list(values)
    # A gauge-debiased side (toe-only clip, source-calibrated constant) must
    # also be convergible inside the objective: the raw tracking rows share
    # one scale with the far stronger material floor rows, so the previous
    # objective could never buy the heading the acceptance gate requires.
    # Append the same bounded p95 hinge the accepted direction guards use,
    # zero inside the unchanged tolerance so the objective and the gate can
    # never disagree inside acceptance.
    for side in _source_foot_ray_hinge_sides(constraint):
        rows.append(_source_foot_ray_hinge_row(residuals_by_side.get(side)))
    return np.asarray(rows, dtype=float)


def _noise_aware_amplitude_assessment(source_magnitude, fitted_magnitude, noise,
                                      minimum_ratio):
    """Apply the unchanged ratio floor where it exceeds the source noise floor."""
    values = np.asarray([source_magnitude, fitted_magnitude, noise, minimum_ratio], dtype=float)
    if not np.isfinite(values).all() or source_magnitude < 0. or noise < 0.:
        return None
    source_magnitude, fitted_magnitude, noise, minimum_ratio = map(float, values)
    resolved = source_magnitude > noise
    ratio = fitted_magnitude / source_magnitude if source_magnitude > 0. else None
    loss = max(0., source_magnitude - fitted_magnitude)
    minimum_magnitude = min(minimum_ratio * source_magnitude,
                            source_magnitude - noise) if resolved else None
    ratio_passed = bool(resolved and fitted_magnitude > 0.
                        and ratio is not None and ratio >= minimum_ratio)
    noise_passed = bool(resolved and fitted_magnitude > 0. and loss <= noise)
    passed = ratio_passed or noise_passed
    return {
        'resolved': resolved,
        'sourceMagnitude': source_magnitude,
        'fittedMagnitude': fitted_magnitude,
        'rawPreservedRatio': ratio,
        'absoluteLoss': loss,
        'measurementNoise': noise,
        'minimumAcceptanceMagnitude': minimum_magnitude,
        'acceptanceBasis': ('ratio_threshold' if ratio_passed else
                            'within_measurement_noise' if noise_passed else
                            'unresolved_source_at_or_below_noise' if not resolved else
                            'below_ratio_and_outside_noise'),
        'passed': passed,
    }


def _source_foot_material_heel_vectors(candidate, constraint, observations, *, projection=None,
                                     normal=(0., 1., 0.)):
    if not observations:
        return np.empty((0, 2), dtype=float)
    physical = _source_physical_foot_vectors(constraint, observations, projection=projection)
    if physical is not None:
        return physical[:, 1]
    from .foot_geometry import sample_material_foot_points
    from .contact_heel_pitch import anatomical_heel_vectors
    projection = constraint['projection'] if projection is None else projection
    result = np.empty((len(observations), 2), dtype=float)
    anatomical = [index for index, row in enumerate(observations)
                  if 'anatomicalMarkerLocalVector' in row]
    if anatomical:
        result[anatomical] = anatomical_heel_vectors(
            candidate, constraint['footGeometryPayload']['jointNames'],
            [observations[index] for index in anatomical], projection=projection, normal=normal)
    native = [index for index in range(len(observations)) if index not in anatomical]
    if native:
        selected = [observations[index] for index in native]
        cursors = [row['leftFrame'] + row['alpha'] for row in selected]
        material = sample_material_foot_points(constraint['footGeometryPayload'], cursors, points=candidate)
        result[native] = [projection @ (material[row['motionSide']]['heel'][index]
                                      - material[row['motionSide']]['toe'][index])
                          for index, row in enumerate(selected)]
    return result


def _source_foot_material_heel_vector_rows(fitted_vectors, observations, *,
                                            physical_axes):
    """Own the heel-image vector row formula for full and sliced evaluation.

    ``physical_axes`` selects the material-pose offset convention: when the
    observation is bound to an explicit material pose the calibrated image
    offset is already carried by the source vector, so it is not applied
    again. Keeping this in one helper lets the sparse Jacobian probe evaluate
    only the observations its pattern touches without duplicating the formula.
    """
    rows = []
    for fitted, observation in zip(fitted_vectors, observations):
        confidence = observation['confidenceWeight']
        target = observation['sourceHeelToToeVector']
        offset = 0. if physical_axes else observation['imageOffset']
        # imageOffset is calibrated as fitted source-frame vector minus the
        # observed vector, so compare against source + offset.
        error = fitted - offset - target
        uncertainty = float(observation.get('sourceNoiseImageUnits', 0.))
        rows.extend((SOURCE_PROJECTION_FIT_WEIGHT * confidence
                     * np.sign(error) * np.maximum(0., np.abs(error) - uncertainty)).tolist())
    return np.asarray(rows, dtype=float)


def _source_foot_material_heel_fit_rows(candidate, constraint):
    """Fit observed heel-to-toe image motion against renderer material geometry."""
    observations = constraint.get('sourceFootHeelImageObservations') or []
    if not observations:
        return np.empty(0, dtype=float)
    fitted_vectors = _source_foot_material_heel_vectors(
        candidate, constraint, observations)
    physical_axes = ('_nativeFootObservationRig' in constraint
                     or '_nativeFootObservationPayload' in constraint)
    vector_rows = _source_foot_material_heel_vector_rows(
        fitted_vectors, observations, physical_axes=physical_axes)
    observation_index = {
        (row['sourceSide'], round(float(row['sourceTime']), 8)): index
        for index, row in enumerate(observations)
    }
    trajectory_by_time = {
        (row['sourceSide'], round(float(row['sourceTime']), 8)): row
        for row in constraint.get('sourceFootHeelTrajectoryObservations') or []
    }
    physical_baselines = None
    events = constraint.get('sourceFootHeelTrajectoryEvents') or []
    if events and physical_axes:
        # Calibration vectors only feed event baselines; skip them when no
        # event row consumes the result.
        calibration = constraint.get('sourceFootHeelCalibrationObservations') or []
        vectors = _source_foot_material_heel_vectors(candidate,constraint,calibration)
        grouped = {}
        for row, vector in zip(calibration,vectors):
            group = row.get('stationaryAnchorGroupId')
            if group is not None:
                grouped.setdefault((row['sourceSide'],group),[]).append(vector)
        physical_baselines = {key:np.median(rows,axis=0) for key,rows in grouped.items()}
    event_rows = []
    for event in events:
        indices = [observation_index[(event['sourceSide'], round(float(time), 8))]
                   for time in event['observationTimes']
                   if (event['sourceSide'], round(float(time), 8)) in observation_index]
        if not indices:
            event_rows.append(0.)
            continue
        physical_baseline = None
        if physical_baselines is not None:
            physical_baseline = physical_baselines.get((event['sourceSide'],event.get('stationaryAnchorGroupId')))
            if physical_baseline is None:
                raise ValueError('physical heel event lacks its observed stationary calibration group')
        lifts = []
        for index in indices:
            key = (event['sourceSide'], round(float(observations[index]['sourceTime']), 8))
            trajectory = trajectory_by_time[key]
            lifts.append(max(0., float((fitted_vectors[index]
                                        - (physical_baseline if physical_baseline is not None else trajectory['baselineFitVector']))
                                       @ trajectory['liftDirection'])))
        lifts = np.asarray(lifts)
        fitted_amplitude = float(np.quantile(lifts, .9))
        fit_evidence = _noise_aware_amplitude_assessment(
            event['sourceExcursionImageUnits'], fitted_amplitude,
            event.get('sourceNoiseImageUnits', 0.), event['fitMinimumRatio'])
        minimum_fit_amplitude = (
            fit_evidence['minimumAcceptanceMagnitude']
            if fit_evidence and fit_evidence['resolved'] else 0.)
        event_rows.append(SOURCE_FOOT_PHASE_FIT_WEIGHT
                          * max(0., minimum_fit_amplitude - fitted_amplitude))
    return np.r_[np.asarray(vector_rows), np.asarray(event_rows)]


def _source_foot_ray_fit_evidence(candidate, constraint, *, physical_vectors=None):
    observations = constraint.get('sourceFootRayObservations') or []
    if not constraint.get('available') or not observations:
        return {
            'available': False, 'passed': None,
            'reason': 'independent_source_foot_ray_unavailable',
            'observationCount': 0, 'gateApplied': False,
            'absoluteAngularResidualP95Degrees': None,
            'headingToleranceDegrees': None,
            'bySide': {side: {'available': False, 'observationCount': 0,
                              'absoluteAngularResidualP95Degrees': None}
                       for side in ('left', 'right')},
        }
    ankle_tolerances = [limit for label, _, _, _, limit in ARTICULATIONS
                        if label.endswith('_ankle')]
    tolerance = float(min(15., *ankle_tolerances)) if ankle_tolerances else 15.
    errors_by_side = {side: [] for side in ('left', 'right')}
    degenerate_by_side = {side: 0 for side in ('left', 'right')}
    projection = np.asarray(constraint.get('projection'), dtype=float)
    if projection.shape != (2, 3) or not np.isfinite(projection).all():
        return {
            'available': False, 'passed': False,
            'reason': 'invalid_source_foot_ray_projection',
            'observationCount': len(observations), 'gateApplied': True,
            'absoluteAngularResidualP95Degrees': None,
            'headingToleranceDegrees': tolerance,
            'bySide': {side: {'available': False, 'observationCount': 0,
                              'absoluteAngularResidualP95Degrees': None}
                       for side in ('left', 'right')},
        }
    physical = (physical_vectors if physical_vectors is not None else
                _source_physical_foot_vectors(constraint, observations))
    for observation_index, observation in enumerate(observations):
        side = observation.get('sourceSide')
        if side not in errors_by_side:
            return {
                'available': False, 'passed': False,
                'reason': 'invalid_source_foot_ray_side',
                'observationCount': len(observations), 'gateApplied': True,
                'absoluteAngularResidualP95Degrees': None,
                'headingToleranceDegrees': tolerance,
                'bySide': {key: {'available': False, 'observationCount': 0,
                                 'absoluteAngularResidualP95Degrees': None}
                           for key in ('left', 'right')},
            }
        left, right, alpha = (
            observation['leftFrame'], observation['rightFrame'], observation['alpha'],
        )
        ankle = (candidate[left, observation['ankleJointIndex']] * (1. - alpha)
                 + candidate[right, observation['ankleJointIndex']] * alpha)
        foot = (candidate[left, observation['footJointIndex']] * (1. - alpha)
                + candidate[right, observation['footJointIndex']] * alpha)
        fitted = (physical[observation_index, 0] if physical is not None
                      else projection @ (foot - ankle))
        target = np.asarray(observation.get('targetRay'), dtype=float)
        if (target.shape != (2,) or not np.isfinite(target).all()
                or np.linalg.norm(target) <= 1e-9):
            return {
                'available': False, 'passed': False,
                'reason': 'invalid_source_foot_ray_target',
                'observationCount': len(observations), 'gateApplied': True,
                'absoluteAngularResidualP95Degrees': None,
                'headingToleranceDegrees': tolerance,
                'bySide': {key: {'available': False, 'observationCount': 0,
                                 'absoluteAngularResidualP95Degrees': None}
                           for key in ('left', 'right')},
            }
        if not np.isfinite(fitted).all() or np.linalg.norm(fitted) <= 1e-9:
            degenerate_by_side[side] += 1
            continue
        angle = np.arctan2(
            target[0] * fitted[1] - target[1] * fitted[0],
            float(np.dot(target, fitted)),
        )
        errors_by_side[side].append(float(np.degrees(angle)))
    all_errors = [value for values in errors_by_side.values() for value in values]
    per_side = {}
    regressions = []
    source_inconsistent_sides = {}
    for side, values in errors_by_side.items():
        absolute = np.abs(np.asarray(values, dtype=float))
        p95 = float(np.percentile(absolute, 95)) if len(absolute) else None
        per_side[side] = {
            'available': bool(len(values)),
            'observationCount': len(values),
            'degenerateObservationCount': degenerate_by_side[side],
            'absoluteAngularResidualP95Degrees': p95,
            'headingToleranceDegrees': tolerance if values else None,
            'passed': (None if not values else
                       bool(degenerate_by_side[side] == 0 and p95 <= tolerance)),
        }
        gauge_rows = [row for row in observations
                      if row.get('sourceSide') == side
                      and 'materialGaugeBiasRadians' in row]
        per_side[side]['gaugeMode'] = (
            'source_material_gauge_debiased' if gauge_rows else 'raw_camera_ray')
        if gauge_rows:
            per_side[side].update({
                'materialGaugeBiasDegrees': float(np.degrees(np.median(
                    [row['materialGaugeBiasRadians'] for row in gauge_rows]))),
                'materialGaugeSampleCount': int(max(
                    int(row.get('materialGaugeSampleCount', len(gauge_rows)))
                    for row in gauge_rows)),
                'materialGaugeDispersionP95Degrees': float(np.median(
                    [float(row.get('materialGaugeDispersionP95Degrees', 0.))
                     for row in gauge_rows])),
            })
        if degenerate_by_side[side]:
            regressions.append({
                'feature': f'{side}_observed_camera_foot_heading',
                'reason': 'projected_foot_ray_degenerate',
                'observationCount': int(degenerate_by_side[side]),
            })
        elif (p95 is not None and p95 > tolerance
                and per_side[side].get('materialGaugeDispersionP95Degrees', 0.) > tolerance):
            # Source-only evidence: after the best constant offset this side's camera
            # rays disagree with the source's own 3-D foot pose by more than the
            # tolerance, so no rigid foot yaw satisfies both. The fit still follows
            # the rays; the failure is attributed to the source and reported.
            per_side[side]['passed'] = None
            source_inconsistent_sides[side] = {
                'reason': 'source_ray_gauge_dispersion_exceeds_heading_tolerance',
                'absoluteAngularResidualP95Degrees': p95,
                'materialGaugeDispersionP95Degrees': per_side[side][
                    'materialGaugeDispersionP95Degrees'],
                'headingToleranceDegrees': tolerance,
            }
        elif p95 is not None and p95 > tolerance:
            regressions.append({
                'feature': f'{side}_observed_camera_foot_heading',
                'p95ChangeDegrees': p95,
                'toleranceDegrees': tolerance,
            })
    absolute_errors = np.abs(np.asarray(all_errors, dtype=float))
    any_observation = bool(all_errors or any(degenerate_by_side.values()))
    passed = bool(any_observation and not regressions)
    return {
        'available': bool(all_errors),
        'passed': passed if any_observation else None,
        'reason': (None if all_errors and not regressions else
                   'projected_foot_ray_degenerate' if any(degenerate_by_side.values()) else
                   'observed_camera_foot_heading_exceeds_limit' if regressions else
                   'projected_foot_ray_degenerate'),
        'observationCount': int(sum(len(values) for values in errors_by_side.values())
                                + sum(degenerate_by_side.values())),
        'gateApplied': any_observation,
        'absoluteAngularResidualP95Degrees': (
            float(np.percentile(absolute_errors, 95)) if len(absolute_errors) else None),
        'headingToleranceDegrees': tolerance,
        'bySide': per_side,
        'regressions': regressions,
        'sourceSideMapping': constraint.get('sourceFootRaySideMapping') or {},
        'sourceInconsistentSides': source_inconsistent_sides,
        'excludedBySide': constraint.get('sourceFootRayExcludedBySide') or {},
        'endpointKind': 'native_material_toe' if physical is not None else 'rig_foot_joint',
        'headingOffsetDegreesBySide': {
            side: float(np.degrees(np.median([
                row['headingOffsetRadians'] for row in observations
                if row['sourceSide'] == side
            ])))
            for side in ('left', 'right')
            if any(row['sourceSide'] == side for row in observations)
        },
        'absoluteAngularResidualRmsDegrees': (
            float(np.sqrt(np.mean(np.square(all_errors)))) if all_errors else None),
        'absoluteAngularResidualMedianDegrees': (
            float(np.median(absolute_errors)) if len(absolute_errors) else None),
    }


def canonical_stance_heading_target(points, names, execution, contact_targets):
    """Align the model hip plane with the declared symmetric stationary stance."""
    required = {'stance': 'stationary_bilateral', 'legs': 'mirrored', 'torso': 'sagittal'}
    if any((execution or {}).get(key) != mode for key, mode in required.items()):
        return points, {'required': False, 'applied': False}
    lateral = points[:, names.index('right_hip')] - points[:, names.index('left_hip')]
    lateral = lateral.copy()
    lateral[:, 1] = 0.
    toe_axis = np.median(contact_targets[:, names.index('right_foot')]
                         - contact_targets[:, names.index('left_foot')], axis=0)
    toe_axis[1] = 0.
    if (not np.isfinite(lateral).all() or not np.isfinite(toe_axis).all()
            or np.any(np.linalg.norm(lateral, axis=1) <= 1e-8)
            or np.linalg.norm(toe_axis) <= 1e-8):
        return points, {'required': True, 'applied': False,
                        'reason': 'stationary_toe_heading_unavailable'}
    up = np.broadcast_to([0., 1., 0.], lateral.shape)
    basis = frame_basis(up, lateral)
    fixed_basis = frame_basis(np.array([0., 1., 0.]), toe_axis)
    root = points[:, names.index('pelvis')]
    local = np.einsum('fji,fnj->fni', basis, points - root[:, None, :])
    corrected = np.einsum('ji,fni->fnj', fixed_basis, local) + root[:, None, :]
    toe_midpoint = np.median((contact_targets[:, names.index('left_foot')]
                              + contact_targets[:, names.index('right_foot')]) / 2., axis=0)
    hip_midpoint = (corrected[:, names.index('left_hip')]
                    + corrected[:, names.index('right_hip')]) / 2.
    direction = toe_axis / np.linalg.norm(toe_axis)
    lateral_shift = np.einsum('fi,i->f', toe_midpoint - hip_midpoint, direction)[:, None] * direction
    corrected += lateral_shift[:, None, :]
    return corrected, {'required': True, 'applied': True,
                       'authority': 'canonical_model_stationary_toe_pair',
                       'maximumLateralShiftMeters': float(np.max(np.linalg.norm(lateral_shift, axis=1))),
                       'preserves': 'pelvis_world_y_and_local_articulation'}
