"""Measure declared canonical pose and stance against native playback samples."""
from __future__ import annotations

import numpy as np

from ...render_geometry import NATIVE_SHOE_SOLE_RING_VERTICES
from ...rig_sampling import _native_sampling_rig, sample_rig
from ..anatomy.playback_references import RIG_NUMERICAL_CONSISTENCY_METERS
from .observed_pins import observed_contact_pins


def mirrored_arm_policy_evidence(payload, points=None):
    """Check explicit symmetry on the native path at fixed-rig numerical precision."""
    if (payload.get('canonicalExecution') or {}).get('arms') != 'mirrored':
        return {'required': False, 'passed': True}
    try:
        rig = _native_sampling_rig(payload)
        names = rig['jointNames']
        if points is None:
            count = len(rig['coordinates'])
            cyclic = bool((payload.get('loop') or {}).get('enabled'))
            cursors = np.arange(count * 4 if cyclic else (count - 1) * 4 + 1) / 4
            points = sample_rig(rig, cursors, wrap=cyclic)
        from ..anatomy.fit_geometry import canonical_bilateral_reference
        arm_indices = [names.index(side + '_' + part) for side in ('left', 'right')
                       for part in ('shoulder', 'elbow', 'wrist', 'hand')]
        canonical = canonical_bilateral_reference(points, names, {'arms': 'mirrored'})
        residual = float(np.max(np.linalg.norm((canonical - points)[:, arm_indices], axis=-1)))
    except (KeyError, ValueError, TypeError, IndexError):
        return {'required': True, 'passed': False, 'reason': 'native_mirrored_arm_geometry_unavailable'}
    return {'required': True, 'passed': bool(np.isfinite(residual)
                                           and residual <= RIG_NUMERICAL_CONSISTENCY_METERS),
            'maximumNativeResidualMeters': residual,
            'numericalConsistencyToleranceMeters': RIG_NUMERICAL_CONSISTENCY_METERS}


def canonical_pose_margins(points, names, execution, *, vectors_out=None):
    """Signed dense-pose margins used by canonical playback admission."""
    from ...contracts.articulation_limits import KEYFRAME_CONTACT_LIMIT_METERS
    from ..anatomy.fit_geometry import canonical_bilateral_reference

    points = np.asarray(points, dtype=float)
    reference = canonical_bilateral_reference(points, names, execution)
    vectors = reference - points
    if vectors_out is not None:
        vectors_out.append(vectors)
    return KEYFRAME_CONTACT_LIMIT_METERS - np.linalg.norm(vectors, axis=-1)


def canonical_execution_policy_evidence(payload, points=None, *,
                                        sample_positions=None, side_axes=None,
                                        dense_margins_out=None, dense_vectors_out=None):
    """Verify declared canonical pose and stance targets on dense native samples."""
    if payload.get('canonicalExecutionIntentProblem'):
        return {'required': True, 'passed': False,
                'reason': payload['canonicalExecutionIntentProblem']}
    execution = payload.get('canonicalExecution')
    if execution is None:
        execution = {}
    if not isinstance(execution, dict):
        return {'required': True, 'passed': False,
                'reason': 'canonical_execution_policy_unavailable'}

    allowed = {
        'arms': {'mirrored', 'unconstrained'},
        'legs': {'mirrored', 'unconstrained'},
        'torso': {'sagittal', 'support_aligned', 'unconstrained'},
        'head': {'unconstrained'},
    }
    pose_execution = {}
    for group, valid_modes in allowed.items():
        mode = execution.get(group)
        if mode is None:
            continue
        if mode not in valid_modes:
            return {'required': True, 'passed': False,
                    'reason': 'canonical_execution_mode_invalid', 'group': group}
        pose_execution[group] = mode
    pose_required = any(mode != 'unconstrained' for mode in pose_execution.values())
    stance_mode = execution.get('stance')
    stance_required = stance_mode == 'stationary_bilateral'
    if stance_mode not in (None, 'unconstrained', 'stationary_bilateral'):
        return {'required': True, 'passed': False,
                'reason': 'canonical_stance_mode_invalid'}
    required = pose_required or stance_required
    if not required:
        return {'required': False, 'passed': True}

    pose_report = {'required': pose_required, 'passed': True}
    stance_report = {'required': stance_required, 'passed': True}
    names = list(payload.get('jointNames') or (payload.get('fixedRig') or {}).get('jointNames') or [])
    samples = None
    playback_positions = None
    playback_side_axes = side_axes
    if pose_required or stance_required:
        try:
            if points is None:
                rig = _native_sampling_rig(payload)
                count = len(rig['coordinates'])
                cyclic = bool((payload.get('loop') or {}).get('enabled'))
                playback_positions = np.arange(
                    count * 4 if cyclic else (count - 1) * 4 + 1) / 4
                if (rig.get('contactFootTracks') or {}).get('version') == 2:
                    samples, playback_side_axes = sample_rig(
                        rig, playback_positions, wrap=cyclic, return_side_axes=True)
                else:
                    samples = sample_rig(rig, playback_positions, wrap=cyclic)
            else:
                samples = np.asarray(points, dtype=float)
                if sample_positions is not None:
                    playback_positions = np.asarray(sample_positions, dtype=float).reshape(-1)
                elif len(samples) == len(payload.get('frames') or []):
                    playback_positions = np.arange(len(samples), dtype=float)
                native_tracks = (payload.get('fixedRig') or {}).get('contactFootTracks')
                if (playback_side_axes is None and playback_positions is not None
                        and isinstance(native_tracks, dict)
                        and native_tracks.get('version') == 2):
                    rig = _native_sampling_rig(payload)
                    _, playback_side_axes = sample_rig(
                        rig, playback_positions,
                        wrap=bool((payload.get('loop') or {}).get('enabled')),
                        return_side_axes=True)
            if (not names or samples.ndim != 3 or samples.shape[1:] != (len(names), 3)
                    or not np.isfinite(samples).all()):
                raise ValueError('dense canonical samples are missing or invalid')
        except (KeyError, TypeError, ValueError, IndexError):
            return {'required': True, 'passed': False,
                    'reason': 'canonical_execution_geometry_unavailable',
                    'posePolicy': {'required': pose_required, 'passed': not pose_required},
                    'stationaryBilateralStance': {'required': stance_required,
                                                  'passed': not stance_required}}

    if pose_required:
        try:
            from ...contracts.articulation_limits import KEYFRAME_CONTACT_LIMIT_METERS
            margins = canonical_pose_margins(samples, names, pose_execution)
            residual = KEYFRAME_CONTACT_LIMIT_METERS - margins
            if dense_margins_out is not None:
                if not isinstance(dense_margins_out, dict):
                    raise ValueError('canonical pose margins output must be a mapping')
                for index, name in enumerate(names):
                    dense_margins_out[f'canonicalPose:{name}'] = margins[:, index]
            per_joint = {name: float(np.max(residual[:, index]))
                         for index, name in enumerate(names)}
            maximum = max(per_joint.values(), default=float('inf'))
            pose_report = {
                'required': True,
                'passed': bool(np.isfinite(maximum)
                               and maximum <= KEYFRAME_CONTACT_LIMIT_METERS),
                'modes': pose_execution,
                'checkedJoints': names,
                'perJointMaximumResidualMeters': per_joint,
                'maximumResidualMeters': maximum,
                'toleranceMeters': KEYFRAME_CONTACT_LIMIT_METERS,
            }
        except (KeyError, ValueError, TypeError, IndexError, FloatingPointError):
            pose_report = {'required': True, 'passed': False,
                           'reason': 'canonical_execution_geometry_unavailable',
                           'modes': pose_execution}

    if stance_required:
        # The compatibility classifier is owned by source-contact policy. It
        # may allow estimates when source observations are unknown, but it must
        # veto known incompatible ground/airborne evidence.
        support_evidence = None
        count = len(payload.get('frames') or [])
        try:
            from .stance_masks import (
                canonical_stance_compatibility, fit_contact_mask_from_pins, model_intent_planar_mask,
            )
            from ...support_contacts import motion_space_support_evidence
            if count < 2:
                raise ValueError('stationary stance requires two native frames')
            support_evidence = motion_space_support_evidence(payload)
            compatibility = canonical_stance_compatibility(
                payload, names=names, count=count, support_evidence=support_evidence)
            fit_mask = fit_contact_mask_from_pins(
                payload, names, count, observed_contact_pins(names, count, support_evidence),
                support_evidence=support_evidence)
        except (ImportError, TypeError, ValueError, KeyError, AttributeError):
            compatibility, fit_mask = None, None
        compatibility_passed = (compatibility is True or
                                isinstance(compatibility, dict)
                                and compatibility.get('passed') is True)
        toe_checks = {}
        try:
            from ...contracts.articulation_limits import KEYFRAME_CONTACT_LIMIT_METERS
            if len(samples) < 2:
                raise ValueError('stationary stance requires at least two samples')
            frames = payload.get('frames') or []
            fixed_rig = payload.get('fixedRig') or {}
            native_tracks = fixed_rig.get('contactFootTracks')
            planar_intent = model_intent_planar_mask(
                payload, names, count, native_tracks, support_evidence=support_evidence)
            native_track_present = (
                isinstance(native_tracks, dict) and native_tracks.get('version') == 2)
            material_forefeet = None
            native_observed_frames = {}
            native_stationary_frames = {}
            if native_track_present:
                if (playback_positions is None
                        or len(playback_positions) != len(samples)):
                    raise ValueError('native material stance sample clock is unavailable')
                from ...native_foot_geometry import validated_native_foot_geometry
                if validated_native_foot_geometry(payload.get('nativeFootGeometry')) is None:
                    raise ValueError('native material stance geometry is unavailable')
                from ...shoe_geometry import _sample_material_foot_geometry
                material_geometry = _sample_material_foot_geometry(
                    payload, playback_positions, samples,
                    side_axes_override=playback_side_axes)
                from ...shoe_geometry import foot_scale_from_pose, shoe_vertices
                from ...shoe_regions import shoe_triangles
                from ...body_surface_geometry import evaluate_contact_patch
                native_geometry = validated_native_foot_geometry(
                    payload.get('nativeFootGeometry'))
                if native_geometry is None:
                    raise ValueError('native material stance geometry is unavailable')
                frame_points = np.asarray([
                    [frame['joints'][name] for name in names] for frame in frames
                ], dtype=float)
                scale = float(foot_scale_from_pose(frame_points[0], names))
                if not np.isfinite(scale) or scale <= 0.:
                    raise ValueError('native material stance scale is unavailable')
                scale_count = len(frames)
                first = np.floor(playback_positions).astype(int)
                wrap = bool((payload.get('loop') or {}).get('enabled'))
                last = (first + 1) % scale_count if wrap else np.minimum(first + 1, scale_count - 1)
                first = np.mod(first, scale_count) if wrap else np.clip(first, 0, scale_count - 1)
                # A key belongs to its own episode. At a fractional transition
                # only a proven common material pivot can bridge the two labels.
                last = np.where(playback_positions == np.floor(playback_positions), first, last)
                from ...contact_sampling import _native_episode_by_frame
                from ...contact_interpolation import _same_native_material_geometry
                triangles = shoe_triangles()
                material_forefeet = {}
                for side in ('left', 'right'):
                    values = material_geometry.get(side)
                    if values is None:
                        raise ValueError('native material stance is missing a side')
                    ankle_i, toe_i = names.index(f'{side}_ankle'), names.index(f'{side}_foot')
                    pitches = payload.get('footRestPitchRadians') or {}
                    shoes = shoe_vertices(
                        samples[:, ankle_i], samples[:, toe_i], values['lateral'],
                        float(pitches[side]) if side in pitches else None,
                        scale, orientation=values.get('orientation'),
                        native_geometry=values.get('nativeGeometry'))
                    # A free inferred foot uses the actual rendered forefoot
                    # sole patch, not the skin marker or toe-joint pivot.
                    pivots = np.mean(
                        shoes[:, NATIVE_SHOE_SOLE_RING_VERTICES[-2:]], axis=1)
                    track = native_tracks.get(side) or {}
                    active = np.asarray(track.get('active', ()), dtype=bool)
                    anchor_ids = track.get('anchorIds')
                    if active.shape != (scale_count,):
                        raise ValueError(f'{side} native stance active mask is invalid')
                    if not isinstance(anchor_ids, (list, tuple)) or len(anchor_ids) != scale_count:
                        raise ValueError(f'{side} native stance anchor ids are invalid')
                    active_sample = active[first] & active[last]
                    same_anchor = np.asarray([
                        anchor_ids[a] == anchor_ids[b]
                        for a, b in zip(first, last)
                    ], dtype=bool)
                    active_sample &= same_anchor
                    observed = np.zeros(len(samples), dtype=bool)
                    episode_covered = np.zeros(len(samples), dtype=bool)
                    owners = _native_episode_by_frame(track)
                    for episode in track.get('episodes') or []:
                        start, end = int(episode['startFrame']), int(episode['endFrame'])
                        next_frame = (end + 1) % scale_count
                        following = owners.get(next_frame)
                        same_pivot = (following is not None
                                      and _same_native_material_geometry(episode, following, ignore_role=True)
                                      and np.allclose(episode['targetWorld'], following['targetWorld'],
                                                      atol=1e-6, rtol=0.))
                        within = ((last >= start) & (last <= end)) | (same_pivot & (last == next_frame))
                        rows = (active_sample & (first >= start) & (first <= end) & within
                                & np.asarray([
                                    anchor_ids[a] == episode.get('anchorId')
                                    and anchor_ids[b] == episode.get('anchorId')
                                    for a, b in zip(first, last)
                                ], dtype=bool))
                        selected = np.flatnonzero(rows)
                        if not len(selected):
                            continue
                        mode = episode.get('mode')
                        if mode == 'verticalOnly':
                            # A vertical-only episode still supplies a valid
                            # native forefoot surface pivot. Keep its changing
                            # pitch in the sampled shoe geometry; do not treat
                            # the skin/toe joint as the floor contact.
                            episode_covered[selected] = True
                            continue
                        if mode != 'stationary':
                            raise ValueError(f'{side} native stance episode mode is invalid')
                        primitive = str(episode['primitiveId'])
                        bary_point = evaluate_contact_patch(
                            {primitive: {'vertices': shoes[selected], 'triangles': triangles}},
                            {'primitiveId': primitive, 'points': [{
                                'triangleIndex': int(episode['triangleIndex']),
                                'barycentric': list(episode['barycentric']),
                            }]})[:, 0]
                        if (bary_point.shape != (len(selected), 3)
                                or not np.isfinite(bary_point).all()):
                            raise ValueError(f'{side} native stance episode point is invalid')
                        pivots[selected] = bary_point
                        native_stationary_frames[side] = True
                        if not str(episode['anchorId']).startswith('inferred-'):
                            observed[selected] = True
                        episode_covered[selected] = True
                    if (np.any(active_sample) and not np.all(episode_covered[active_sample])):
                        raise ValueError(f'{side} native stance episode coverage is incomplete')
                    if pivots.shape != (len(samples), 3) or not np.isfinite(pivots).all():
                        raise ValueError(f'{side} native material stance pivots are invalid')
                    material_forefeet[side] = pivots
                    native_observed_frames[side] = int(np.count_nonzero(observed))
            floor = payload.get('renderFloorY')
            if floor is None:
                if material_forefeet is not None:
                    floor = float(np.median(np.stack([
                        material_forefeet[side][:, 1] for side in ('left', 'right')
                    ])))
                    floor_authority = 'estimated_median_bilateral_material_forefoot_plane'
                else:
                    toe_names = [f'{side}_foot' for side in ('left', 'right')]
                    if any(name not in names for name in toe_names):
                        raise KeyError('both toe pivots are required to estimate the floor plane')
                    toe_indices = [names.index(name) for name in toe_names]
                    floor = float(np.median(samples[:, toe_indices, 1]))
                    floor_authority = 'estimated_median_bilateral_toe_plane'
            else:
                if (isinstance(floor, bool) or not isinstance(floor, (int, float))
                        or not np.isfinite(floor)):
                    raise ValueError('explicit renderFloorY must be finite')
                floor = float(floor)
                floor_authority = 'payload_renderFloorY'
            for side in ('left', 'right'):
                name = f'{side}_foot'
                if name not in names:
                    raise KeyError(name)
                pivot = (material_forefeet[side] if material_forefeet is not None
                         else samples[:, names.index(name)])
                split = bool(planar_intent[:, names.index(name)].any())
                drift_delta = pivot - pivot[0]
                drift = np.linalg.norm(drift_delta[:, [0, 2]] if split else drift_delta,
                                       axis=-1)
                planar_toe_drift = 0.
                if split:
                    toe = samples[:, names.index(name), :][:, [0, 2]]
                    planar_toe_drift = float(np.max(np.linalg.norm(toe - toe[0], axis=-1)))
                toe_floor_error = np.abs(pivot[:, 1] - float(floor))
                if dense_margins_out is not None:
                    dense_margins_out[f'canonicalStance:{side}:drift'] = KEYFRAME_CONTACT_LIMIT_METERS - drift
                    dense_margins_out[f'canonicalStance:{side}:floor'] = KEYFRAME_CONTACT_LIMIT_METERS - toe_floor_error
                    if split:
                        dense_margins_out[f'canonicalStance:{side}:planarToe'] = (
                            KEYFRAME_CONTACT_LIMIT_METERS
                            - np.linalg.norm(toe - toe[0], axis=-1))
                if dense_vectors_out is not None:
                    drift_vector = drift_delta.copy()
                    if split:
                        drift_vector[:, 1] = 0.
                    floor_vector = np.zeros_like(drift_delta)
                    floor_vector[:, 1] = pivot[:, 1] - float(floor)
                    dense_vectors_out[f'canonicalStance:{side}:drift'] = drift_vector
                    dense_vectors_out[f'canonicalStance:{side}:floor'] = floor_vector
                    if split:
                        toe_vector = np.zeros_like(drift_delta)
                        toe_vector[:, [0, 2]] = toe - toe[0]
                        dense_vectors_out[f'canonicalStance:{side}:planarToe'] = toe_vector
                observed_frames = native_observed_frames.get(side, 0)
                toe_checks[side] = {
                    'maximumDriftMeters': float(np.max(drift)),
                    'maximumModelPlanarDriftMeters': planar_toe_drift if split else None,
                    'maximumToeFloorErrorMeters': float(np.max(toe_floor_error)),
                    'toleranceMeters': KEYFRAME_CONTACT_LIMIT_METERS,
                    'pivotKind': (
                        'qualified_episode_material_point'
                        if native_stationary_frames.get(side)
                        else 'native_forefoot_sole_patch'
                        if native_track_present else 'legacy_toe_joint'),
                    'geometryAuthority': (
                        'source_native_contact_track' if observed_frames
                        else 'canonical_inferred_native_geometry'
                    ) if native_track_present else 'legacy_payload_geometry',
                    'observedTrackFrameCount': native_observed_frames.get(side, 0),
                    'passed': bool(np.max(drift) <= KEYFRAME_CONTACT_LIMIT_METERS
                                   and planar_toe_drift <= KEYFRAME_CONTACT_LIMIT_METERS
                                   and np.max(toe_floor_error) <= KEYFRAME_CONTACT_LIMIT_METERS),
                }
            fit_mask_valid = (isinstance(fit_mask, np.ndarray)
                              and fit_mask.shape == (count, len(names)))
            fit_toes_pinned = (fit_mask_valid and all(
                bool(np.all(fit_mask[:, names.index(f'{side}_foot')]))
                for side in ('left', 'right')))
            stance_passed = (compatibility_passed and fit_mask_valid
                             and fit_toes_pinned
                             and all(row['passed'] for row in toe_checks.values()))
            stance_report = {
                'required': True,
                'passed': bool(stance_passed),
                'compatibility': compatibility,
                'floorY': floor,
                'floorAuthority': floor_authority,
                'fitContactMaskAvailable': bool(fit_mask_valid),
                'bothToePivotsPinnedByFitPolicy': bool(fit_toes_pinned),
                'toePivots': toe_checks,
            }
        except (KeyError, ValueError, TypeError, IndexError, FloatingPointError):
            stance_report = {
                'required': True, 'passed': False,
                'reason': 'canonical_bilateral_stance_geometry_unavailable',
                'compatibility': compatibility,
                'fitContactMaskAvailable': False,
                'bothToePivotsPinnedByFitPolicy': False,
                'toePivots': toe_checks,
            }

    return {
        'required': True,
        'passed': bool(pose_report.get('passed') is True
                       and stance_report.get('passed') is True),
        'posePolicy': pose_report,
        'stationaryBilateralStance': stance_report,
    }
