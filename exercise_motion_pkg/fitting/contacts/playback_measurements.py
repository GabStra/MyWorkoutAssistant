"""Independent checks of the poses produced between exported rig samples."""
from __future__ import annotations

from exercise_motion_pkg.rig_sampling import (
    _native_sampling_rig, _project_sampled_sibling_socket, sample_rig, sample_rig_pose_coordinates,
)
from exercise_motion_pkg.rig_coordinates import (
    PLAYBACK_CONTACT_LIMIT_METERS, _decode_rig_coordinate_motion, _decode_rig_matrices,
    _sample_rig_coordinates, decode_rig, native_material_sampling_payload, sample_rig_coordinates,
)

import numpy as np
from scipy.spatial.transform import Rotation

from exercise_motion_pkg.render_geometry import NATIVE_SHOE_SOLE_RING_VERTICES
from exercise_motion_pkg.anatomy_constraints import (
    angles, body_scale, validate_physical_motion, source_hinge_direction_authority,
)
from exercise_motion_pkg.kinematic_policy import PLAYBACK_FLOOR_LIMIT_METERS
from exercise_motion_pkg.sequence_geometry import contact_mask
from exercise_motion_pkg.support_contacts import (
    stationary_target_track, stationary_contact_anchor_ids, observed_ground_contact_mask,
    motion_support_contacts, fit_frame_foot_patch_states_by_side,
)
from exercise_motion_pkg.contact_constraints import (
    interpolated_contact_mask, calibrate_shared_contact_pair, InfeasibleContactCorrection,
    height_only_contact_contract, height_only_contract_heights, height_only_contract_sample_residuals,
)
from exercise_motion_pkg.contact_exposures import contact_frame_bounds

from exercise_motion_pkg.fitting.anatomy.playback_references import (
    PLAYBACK_FLOOR_SOLVER_CLEARANCE_METERS, RIG_NUMERICAL_CONSISTENCY_METERS,
    playback_reference_samples,
)
from exercise_motion_pkg.fitting.contacts.reach_sampling import sample_contact_reach_margins


from exercise_motion_pkg.fitting.contacts.playback_binding import (
    _inferred_flat_sole_ankle_target,
    inferred_full_sole_ankle_episodes,
    rig_contact_targets,
    bind_playback_pins,
)
from exercise_motion_pkg.fitting.contacts.playback_clearance import (
    final_pose_contract_state,
    unanchored_floor_clearance_lift,
    free_joint_floor_clearance_lift,
    native_active_contact_ownership,
    _free_material_sampling_rig,
    free_material_floor_clearance_lift,
)
from exercise_motion_pkg.fitting.contacts.canonical_evidence import (
    mirrored_arm_policy_evidence,
    canonical_pose_margins,
    canonical_execution_policy_evidence,
)


def playback_joint_contact_binding(payload, rig, materialized_support):
    """Keep the original default materialization path for historical callers."""
    pinned = contact_mask(
        payload, rig['jointNames'], len(rig['coordinates']), support_evidence=materialized_support)
    return bind_playback_pins(payload, rig, materialized_support, pinned)


def sample_native_phase_joint_motion(rig, cursors, *, wrap=False):
    """Uncorrected serialized FK positions and world linear/angular rates per key.

    This is the native phase track, not the validator's socket projection or
    post-FK contact solve. Keep the corresponding correction rows independent.
    """
    if 'materialPhaseTrack' not in rig:
        raise ValueError('native phase joint motion requires a material phase track')
    pose, velocity = sample_rig_coordinates(rig, cursors, wrap=wrap, with_velocity=True)
    return _decode_rig_coordinate_motion(rig, pose, velocity)


def _playback_loop_reference_tracks(payload, names):
    """Source/articulation reference tracks for the cyclic intra-clip gate.

    Playback evaluates two consecutive copies of the cycle, so the reference
    is repeated too and closed with the wrap sample (the cyclic value at
    ``2N/fps`` is the first exported frame again). The closing sample keeps
    the reference covering the whole evaluated span at every clip rate;
    without it, the coverage guard silently disabled source-relative
    classification at 24/25/45/50 fps and reintroduced the absolute-only
    false positives. Returns ``None`` when no distinct reference is available,
    which the gate then reports explicitly via ``referenceStatus``.
    """
    frames = payload.get('frames') or []
    if not frames or not names:
        return None
    from exercise_motion_pkg.anatomy_constraints import source_articulation_reference_field
    field = source_articulation_reference_field(frames)
    if field == 'joints':
        return None
    if not all(all(name in (frame.get(field) or {}) for name in names)
               for frame in frames):
        return None
    reference = np.asarray([[frame[field][name] for name in names]
                            for frame in frames], dtype=float)
    if not np.isfinite(reference).all():
        return None
    doubled = np.concatenate((reference, reference, reference[:1]), axis=0)
    return {name: doubled[:, index].tolist() for index, name in enumerate(names)}


def _unreachable_playback(error, *, probe):
    return {
        'passed': False,
        'reason': 'contact_foot_ik_unreachable',
        'physicalReasons': ['contact_foot_ik_unreachable'],
        'contactFootIKUnreachable': {**error.evidence(), 'probe': probe},
        'validationStatusByCheck': {
            'rigSampling': 'failed',
            'contactReachability': 'failed',
            **dict.fromkeys((
                'contactAnchors', 'heelContact', 'floorClearance', 'anatomy',
                'physicalMotion', 'boneLengthVariation', 'velocityContinuity',
                'loopSeam', 'equipment', 'bodySupport', 'shoeOrientation',
            ), 'unverified'),
        },
    }


def _native_height_grid_coverage(stored, sampled, *, shifted):
    """Keep the stored witness mandatory; a shifted grid owns no knot rows."""
    stored_complete = (stored['available']
                       and stored['sampleCount'] == stored['expectedSampleCount'] > 0)
    if shifted and sampled['expectedSampleCount'] == 0:
        return bool(stored_complete and sampled['sampleCount'] == 0), 'no_owned_rows'
    sampled_complete = (sampled['available']
                        and sampled['sampleCount'] == sampled['expectedSampleCount'] > 0)
    return bool(stored_complete and sampled_complete), 'complete' if sampled_complete else 'missing'


def _classify_playback_loop_events(loop_motion, *, knot_count, sample_frame_count, fps,
                                   temporal_constraints, temporal_margins_out):
    """Partition knot events and their margins using the same wrap window."""
    # The metric evaluates on its own grid (never coarser than 30 Hz), so
    # the payload-rate window must not shrink below 1.5 metric samples.
    # Seam owns only the wrap; the first copy is the unique intra-clip set.
    # The split is shared with the reduced-feasibility admission so both
    # owners judge exactly the same events.
    from exercise_motion_pkg.motion_metrics import loop_motion_window
    from exercise_motion_pkg.fitting.anatomy.temporal_metrics import split_loop_motion_events
    seam_events, intra_clip_events, source_explained_events = (
        split_loop_motion_events(
            loop_motion, knot_count=knot_count, fps=fps))
    loop_motion['seamEvents'] = seam_events
    loop_motion['seamEventCount'] = len(seam_events)
    loop_motion['intraClipEvents'] = intra_clip_events
    loop_motion['intraClipEventCount'] = len(intra_clip_events)
    loop_motion['sourceExplainedIntraClipEvents'] = source_explained_events
    loop_motion['sourceExplainedIntraClipEventCount'] = len(source_explained_events)
    loop_motion['seamSevere'] = bool(seam_events)
    loop_motion['intraClipSevere'] = bool(intra_clip_events)
    if temporal_constraints:
        seam_time, tolerance = loop_motion_window(
            sample_frame_count, fps, loop_motion['evaluationFps'])
        for name, constraint in temporal_constraints.items():
            times = constraint['times']
            for branch, mask, margins in (
                    ('seamEvents', abs(times-seam_time) <= tolerance,
                     constraint['absolute']),
                    ('intraClipEvents', times < seam_time-tolerance,
                     constraint['introduced'])):
                temporal_margins_out.update({
                    (branch, name, int(index)): (float(times[index]), float(margins[index]))
                    for index in np.flatnonzero(mask)
                })
    # Seam evidence owns only the wrap. Keep its report self-consistent:
    # severe/events are the seam verdict, while dense intra-clip events are
    # reported separately and reject playback below instead of being
    # misattributed to the loop transition.
    loop_motion['events'] = seam_events
    loop_motion['severe'] = bool(seam_events)


def measure_rig_playback(payload, *, subdivisions=4, dense_margins_out=None,
                          sample_offset=0., temporal_margins_out=None, _prepared_hinge=None,
                          _sample_playback=None, _physical_check=validate_physical_motion):
    """Validate playback on the nominal grid or a separate subframe holdout.

    The offset is measured in sample steps. A shifted holdout does not replace
    nominal admission: stored-knot checks still use the original knot clock.
    """
    if (not isinstance(subdivisions, (int, np.integer)) or subdivisions < 1
            or not np.isfinite(sample_offset) or not 0. <= sample_offset < 1.):
        raise ValueError('invalid playback sampling grid')
    dense_margins = {}
    sample = sample_rig if _sample_playback is None else _sample_playback
    rig=_native_sampling_rig(payload);names=rig['jointNames'];count=len(rig['coordinates']);fps=float(payload['fps'])
    phase = 'materialPhaseTrack' in rig or 'materialPhaseTrack' in (
        (payload.get('equipmentConstraints') or {}).get('sharedObject') or {})
    if phase:
        from exercise_motion_pkg.periodic_phase import validate_rigid_object_phase, validate_source_binding
        try:
            validate_source_binding(payload)
        except (KeyError, TypeError, ValueError) as error:
            return {'passed': False, 'reason': 'invalid_material_phase_source', 'error': str(error)}
        try:
            validate_rigid_object_phase(payload)
        except (KeyError, TypeError, ValueError) as error:
            return {'passed': False, 'reason': 'invalid_material_phase_object', 'error': str(error)}
    from exercise_motion_pkg.fitting.contacts.sole_support import materialize_stationary_sole_support
    verified_sole_review_rows = []
    materialized_support = materialize_stationary_sole_support(
        payload, _verified_dense_review_rows_out=verified_sole_review_rows)
    contact_tracks = rig.get('contactFootTracks')
    if isinstance(contact_tracks, dict) and contact_tracks.get('version') == 2:
        from exercise_motion_pkg.contact_tracks import suppress_native_foot_pins
        from exercise_motion_pkg.shoe_geometry import foot_scale_from_pose
        from exercise_motion_pkg.native_foot_geometry import validated_native_foot_geometry
        materialized_support['_nativeFootMaterialTracks'] = contact_tracks
        materialized_support['_nativeFootScale'] = float(foot_scale_from_pose(
            np.asarray([payload['frames'][0]['joints'][name] for name in names], dtype=float), names))
        materialized_support['nativeFootGeometry'] = validated_native_foot_geometry(
            payload.get('nativeFootGeometry'))
    from exercise_motion_pkg.fitting.contacts.support_readiness import support_contact_readiness
    support_readiness = support_contact_readiness(payload, evidence=materialized_support)
    cyclic=bool((payload.get("loop") or {}).get("enabled"))
    sample_count = (count if cyclic else count - 1) * subdivisions
    cursors = (np.arange(sample_count + (not cyclic and sample_offset == 0.))
               + sample_offset) / subdivisions
    from exercise_motion_pkg.contact_sampling import ContactFootIKUnreachable
    try:
        points, playback_side_axes = sample(
            rig, cursors, wrap=cyclic, return_side_axes=True)
        sampled_keys = (sample(rig, np.arange(count), wrap=cyclic)
                        if sample_offset else points[::subdivisions])
    except ContactFootIKUnreachable as error:
        return _unreachable_playback(error, probe='playback_grid')
    scale=body_scale(points,names)
    originals=np.asarray([[f['joints'][n] for n in names] for f in payload['frames']],dtype=float)
    sample_error=float(np.max(abs(sampled_keys-originals)))
    binding, binding_error = playback_joint_contact_binding(payload, rig, materialized_support)
    if binding_error is not None:
        return binding_error
    pinned, anchors = binding['pinned'], binding['anchors']
    unplaced, fitting_floor = binding['unplaced'], binding['floor']
    anchor_ids = binding['anchorIds']
    placement = payload.get('scenePlacement', {})
    if placement.get('version') == 1:
        rotation = Rotation.from_rotvec(placement['rotationVector'])
        origin = np.asarray(placement['originAfterRotation'])
    first=np.floor(cursors).astype(int);last=np.ceil(cursors).astype(int)%count
    active = interpolated_contact_mask(pinned, first, last, anchor_ids)
    contact_distances = np.linalg.norm(points-anchors[first], axis=-1)
    contact_error = float(np.max(contact_distances[active], initial=0.))
    for column, name in enumerate(names):
        if np.any(active[:, column]):
            dense_margins[f'contact:{name}'] = np.where(
                active[:, column],
                PLAYBACK_CONTACT_LIMIT_METERS - contact_distances[:, column], np.nan)
    frame_contact_error=float(np.max(np.linalg.norm((originals-anchors)[pinned],axis=-1),initial=0.))
    height_contract = height_only_contact_contract(
        unplaced, materialized_support, names, floor=fitting_floor,
        native_tracks=contact_tracks)
    vertical_mask = height_contract['absoluteMask'] | height_contract['relativeMask']
    absolute_mask = height_contract['absoluteMask']
    absolute_active = absolute_mask[first] & absolute_mask[last]
    absolute_errors = np.abs(points[:, :, 1] - anchors[first, :, 1])
    vertical_error_absolute = float(np.max(absolute_errors[absolute_active], initial=0.))
    frame_vertical_error_absolute = float(np.max(np.abs(
        originals[:, :, 1][absolute_mask] - anchors[:, :, 1][absolute_mask]
    ), initial=0.))
    # One shared nuisance height per proven ankle episode.  The scalar is
    # measured on the emitted keyframes and reused unchanged for every
    # qualified subframe, so common placement cancels and per-sample
    # re-centering cannot hide bobbing.
    relative_mask = height_contract['relativeMask']
    episode_index = np.asarray(height_contract['episodeIndex'], dtype=int)
    episode_heights = height_only_contract_heights(originals, height_contract)
    relative_active = ((relative_mask[first] & relative_mask[last])
                       & (episode_index[first] == episode_index[last])
                       & (episode_index[first] >= 0))
    vertical_error_relative = 0.
    if np.any(relative_active):
        episode_at_sample = episode_index[first]
        baseline = np.zeros_like(points[:, :, 1])
        for episode_id, height in episode_heights.items():
            baseline[episode_at_sample == episode_id] = height
        relative_errors = np.abs(points[:, :, 1] - baseline)
        vertical_error_relative = float(np.max(relative_errors[relative_active], initial=0.))
    else:
        relative_errors = np.zeros_like(absolute_errors)
    for label, mask, errors in (
            ('absolute', absolute_active, absolute_errors),
            ('relative', relative_active, relative_errors)):
        for column, name in enumerate(names):
            if mask[:, column].any():
                dense_margins[f'height_only:{label}:{name}'] = np.where(
                    mask[:, column], PLAYBACK_FLOOR_LIMIT_METERS - errors[:, column], np.nan)
    frame_vertical_error_relative = 0.
    if np.any(relative_mask):
        baseline = np.empty_like(originals[:, :, 1])
        for episode_id, height in episode_heights.items():
            baseline[episode_index == episode_id] = height
        frame_vertical_error_relative = float(np.max(np.abs(
            originals[:, :, 1][relative_mask] - baseline[relative_mask]),
            initial=0.))
    vertical_error = max(vertical_error_absolute, vertical_error_relative)
    frame_vertical_error = max(
        frame_vertical_error_absolute, frame_vertical_error_relative)
    from exercise_motion_pkg.heel_contacts import heel_contact_tracks
    from exercise_motion_pkg.heel_contacts import resolved_foot_side_axes
    heel_side_axes = resolved_foot_side_axes(unplaced, names)
    key_material_axes = None
    if 'materialFrames' in rig:
        from exercise_motion_pkg.material_axes import material_axes
        key_material_axes = material_axes(
            rig, np.arange(count), wrap=cyclic if phase else False)
        reference_rig = {**rig, 'coordinates': rig['materialFrames']['referenceCoordinates']}
        reference_rig.pop('materialPhaseTrack', None)
        reference_axes = material_axes(reference_rig, np.arange(count))
        heel_side_axes = ({side: rotation.inv().apply(axes) for side, axes in reference_axes.items()}
                          if placement.get('version') == 1 else reference_axes)
    heel_contacts = heel_contact_tracks(
        unplaced, names, materialized_support, floor=fitting_floor, fps=fps,
        rest_pitches=payload.get('footRestPitchRadians'),
        native_geometry=payload.get('nativeFootGeometry'), side_axes=heel_side_axes)
    if placement.get('version') == 1 and heel_contacts.pairs:
        shape = heel_contacts.targets.shape
        heel_contacts.targets = rotation.apply(heel_contacts.targets.reshape(-1, 3)).reshape(shape) - origin
    heel_distances = np.linalg.norm(
        heel_contacts.residual(points, first, last, side_axes=(
            [playback_side_axes[names[ankle].split('_')[0]] for ankle, _ in heel_contacts.pairs]
            if key_material_axes is not None else None)), axis=-1)
    heel_error = float(np.max(heel_distances, initial=0.))
    heel_active = heel_contacts.active[first] & heel_contacts.active[last]
    for column, (ankle, _) in enumerate(heel_contacts.pairs):
        if heel_active[:, column].any():
            dense_margins[f'heel:{names[ankle]}'] = np.where(
                heel_active[:, column],
                PLAYBACK_CONTACT_LIMIT_METERS - heel_distances[:, column], np.nan)
    heel_frame_error = float(np.max(np.linalg.norm(heel_contacts.residual(originals, side_axes=(
        [key_material_axes[names[ankle].split('_')[0]] for ankle, _ in heel_contacts.pairs]
        if key_material_axes is not None else None)), axis=-1), initial=0.))
    contact_error = max(contact_error, heel_error)
    frame_contact_error = max(frame_contact_error, heel_frame_error)
    floor=payload.get('renderFloorY')
    floor_error=0. if floor is None else max(0.,float(floor)-float(points[:,:,1].min()))
    if floor is not None:
        for column, name in enumerate(names):
            dense_margins[f'floor:{name}'] = (
                PLAYBACK_FLOOR_LIMIT_METERS - (float(floor) - points[:, column, 1]))
    # Match keyframe anatomy authority: torso-bend floors follow the observed
    # articulation reference. For mid-samples, use the more flexed enclosing
    # keyframe so hermite interpolation of a legal hinge is not rejected.
    from exercise_motion_pkg.anatomy_constraints import immutable_articulation_context
    try:
        articulation_context = immutable_articulation_context(payload, names)
    except ValueError:
        return {'passed': False, 'reason': 'fixed_rig_reference_unavailable',
                'physicalReasons': ['fixed_rig_reference_unavailable'], 'physicalEvents': []}
    articulation = articulation_context['reference']
    anatomy_articulation = articulation_context['anatomyReference']
    # The spatial support target is not anatomy authority. The actual stored
    # and dense candidate still face support readiness/geometry checks below.
    physical_margins = {}
    if (articulation.shape == (count, len(names), 3)
            and np.isfinite(articulation).all()):
        alpha = cursors - first
        reference_samples, _ = playback_reference_samples(articulation, first, last, alpha, names)
        _, anatomy_reference_samples = playback_reference_samples(
            anatomy_articulation, first, last, alpha, names)
        sample_pin = interpolated_contact_mask(pinned, first, last, anchor_ids)
        index = {name: i for i, name in enumerate(names)}
        foot_names = ('left_ankle', 'left_foot', 'right_ankle', 'right_foot')
        if all(name in index for name in foot_names):
            foot_idx = [index[name] for name in foot_names]
            support_mask = np.all(sample_pin[:, foot_idx], axis=1)
        else:
            support_mask = None
        physical = _physical_check(
            points, names, reference=reference_samples,
            anatomy_reference=anatomy_reference_samples, fps=fps * subdivisions,
            support_mask=support_mask,
            signed_margins_out=physical_margins,
            _prepared_hinge=_prepared_hinge,
            direction_authority=articulation_context['directionAuthority'][first]
                & articulation_context['directionAuthority'][last])
    else:
        physical = _physical_check(
            points, names, fps=fps * subdivisions, signed_margins_out=physical_margins)
    # Fixed-rig bone lengths are checked via maximumBoneLengthVariationMeters;
    # all source-relative articulation checks use the time-aligned reference.
    from exercise_motion_pkg.anatomy_constraints import SOURCE_RELATIVE_REPAIR_REASONS
    _playback_ignore = {'repair_bone_length_distortion'} | SOURCE_RELATIVE_REPAIR_REASONS
    # Keyframe anatomy is already gated on the exported joints. Hermite can
    # overshoot torso/spine residuals between accepted knots; reject structure
    # only when it also appears on the knot samples themselves.
    _structure_mid_only = {
        'anatomy_spine_deviation',
        'anatomy_torso_bend',
        'anatomy_spine_fold',
        'anatomy_chest_attachment',
        'anatomy_neck_fold',
    }
    knot_frames = set() if sample_offset else set(range(0, len(points), subdivisions))
    knot_mask = np.zeros(len(points), dtype=bool)
    knot_mask[list(knot_frames)] = True
    for label, margin in physical_margins.items():
        if label.split(':', 1)[0] in _structure_mid_only:
            margin = np.where(knot_mask, margin, np.nan)
        dense_margins[f'physical:{label}'] = margin
    physical = dict(physical)
    physical['events'] = [
        event for event in physical.get('events') or []
        if event.get('reason') not in _playback_ignore
        and not (
            event.get('reason') in _structure_mid_only
            and int(event.get('frameIndex', -1)) not in knot_frames
        )]
    physical['reasons'] = sorted({event['reason'] for event in physical['events']})
    physical['passed'] = not physical['events']
    variation=max(float(np.ptp(np.linalg.norm(points[:,j]-points[:,parent],axis=-1)))
                  for j,parent in enumerate(rig['parents']) if parent>=0)
    from exercise_motion_pkg.rig_interpolation import INTERPOLATION, LEGACY_INTERPOLATION
    velocity_jump = None
    seam_velocity_jump = None
    seam_velocity_limit = None
    velocity_continuous = True
    boundary_jumps = None
    from exercise_motion_pkg.rig_interpolation import frame_boundary_velocity_jumps
    c1_interpolation = phase or rig.get('interpolation') in (INTERPOLATION, LEGACY_INTERPOLATION)
    knots = (np.arange(count) if cyclic else np.arange(1, count-1)) if c1_interpolation else np.array([])
    try:
        if len(knots):
            boundary_jumps = frame_boundary_velocity_jumps(
                lambda query: sample(rig, query, wrap=cyclic), knots, fps)
            velocity_jump = float(boundary_jumps.max(initial=0.))
            velocity_continuous = velocity_jump < .001 * scale
        if cyclic:
            if boundary_jumps is not None:
                seam_velocity_jump = float(boundary_jumps[0].max(initial=0.))
                seam_velocity_limit = .001 * scale
            else:
                from exercise_motion_pkg.loop_seam import MAX_VELOCITY_MISMATCH_BODY_RATIO
                seam_velocity_limit = MAX_VELOCITY_MISMATCH_BODY_RATIO * scale
                seam_velocity_jump = float(frame_boundary_velocity_jumps(
                    lambda query: sample(rig, query, wrap=True), [0], fps
                ).max(initial=0.))
    except ContactFootIKUnreachable as error:
        return _unreachable_playback(error, probe='boundary_velocity')
    from exercise_motion_pkg.loop_seam import seam_closure_acceptance_score, seam_quality_metrics
    seam_metrics = seam_quality_metrics(
        originals, fps=fps, scale=scale, rendered_velocity_jump=seam_velocity_jump,
        rendered_velocity_limit=seam_velocity_limit)
    if cyclic:
        # Gate-aligned closure authority (distal root-relative wrap step +
        # junction curvature) so seam repair owners measure the same quantity
        # the seam-event verdict below will judge.
        seam_metrics['seamClosureScore'] = seam_closure_acceptance_score(
            originals, names, scale=scale)
    from exercise_motion_pkg.motion_metrics import track_discontinuity_metrics
    loop_motion = {'available': False, 'severe': False, 'events': []}
    if cyclic:
        repeated = np.concatenate((points, points), axis=0)
        # Keep the leg-length reference used by the stored seam proxy and root
        # continuity. The joined-limb body extent used by the non-cyclic
        # motionDiscontinuity gate is ~2.1x larger here; applying it to this
        # gate would halve dense intra-clip and distal seam sensitivity. The
        # smooth-vs-jump discrimination is owned by track_discontinuity_metrics.
        # Evaluate on the exported knot clock: the reference carries source
        # authority exactly there, so every one-frame knot defect at any clip
        # rate is sampled directly (quantising denser playback to 30 Hz used
        # to alias away odd-frame defects at 45/60/120 fps and inter-model
        # rig-vs-reference interpolation noise). Dense points are not
        # automatically smoother than the source: the fit can retain a fast
        # source arc that the absolute floor reads as a residual spike, so
        # classify every candidate against the source/articulation reference
        # vector on the same grid; only residuals the output *adds* - in
        # magnitude or direction - are intra-clip defects. The seam remains
        # judged absolutely below.
        knot_copies = np.concatenate((originals, originals), axis=0)
        tracks = {name: knot_copies[:, index].tolist()
                  for index, name in enumerate(names)}
        loop_reference = _playback_loop_reference_tracks(payload, names)
        reference_kwargs = ({'reference_tracks': loop_reference, 'reference_fps': fps}
                            if loop_reference is not None else {})
        temporal_constraints = {} if temporal_margins_out is not None else None
        loop_motion = track_discontinuity_metrics(
            tracks, root_joint='pelvis', fps=fps, body_height=scale,
            constraint_out=temporal_constraints,
            **reference_kwargs)
        from exercise_motion_pkg.motion_placement import root_motion_quality
        loop_motion['rootContinuity'] = root_motion_quality(
            repeated[:, names.index('pelvis')], fps * subdivisions, scale)
        _classify_playback_loop_events(
            loop_motion, knot_count=len(originals), sample_frame_count=count, fps=fps,
            temporal_constraints=temporal_constraints,
            temporal_margins_out=temporal_margins_out)
        seam_metrics['seamContinuous'] &= (
            loop_motion.get('available') is True and not loop_motion.get('severe')
            and loop_motion['rootContinuity'].get('passed') is True)
    seam_safe = seam_metrics['seamContinuous']
    from exercise_motion_pkg.equipment_constraints import validate_grip
    equipment = validate_grip(
        points, names, payload.get('equipmentConstraints') or {},
        cursors=cursors, wrap=cyclic, frame_count=count,
        source_binding=payload.get('sourceObjectBinding'),
        payload=payload, dense_margins_out=dense_margins,
        display_shoulder_width=float(np.linalg.norm(
            originals[0, names.index('left_shoulder')] -
            originals[0, names.index('right_shoulder')])))
    from exercise_motion_pkg.equipment_scene import check_scene_contract
    try:
        check_scene_contract(payload.get("exerciseMotionContract"), payload.get("equipmentConstraints") or {})
    except (ValueError, KeyError, TypeError, IndexError) as error:
        equipment.update(passed=False, sceneContractError=str(error))
    from exercise_motion_pkg.fitting.contacts.support_measurements import validate_support_geometry, validate_supported_shoe_orientation
    from exercise_motion_pkg.fitting.contacts.inferred_playback import _inferred_playback_proof, validate_inferred_body_support_playback
    inferred_proof = None
    if payload.get('inferredBodySupportGeometry') is not None:
        try:
            inferred_proof, inferred_body_support = _inferred_playback_proof(
                payload, originals, points, names, cursors)
        except (KeyError, TypeError, ValueError, OSError, OverflowError) as error:
            inferred_body_support = {'applicable': True, 'passed': False,
                                     'sourceApproval': False, 'error': str(error)}
        if inferred_proof is not None:
            support_readiness = support_contact_readiness(
                payload, evidence=materialized_support, _inferred_proof=inferred_proof)
    else:
        inferred_body_support = validate_inferred_body_support_playback(
            payload, originals, points, names, cursors)
    # Evaluate support both on exported knots and on the rendered path. Timed
    # contact evidence is mapped by cursor for dense samples; untimed observed
    # torso/hand geometry still receives its whole-clip check.
    stored_body_support = validate_support_geometry(payload, originals, names,
                                                    _inferred_proof=inferred_proof)
    dense_body_support = validate_support_geometry(
        payload, points, names, frame_positions=cursors, dense_margins_out=dense_margins,
        _inferred_proof=inferred_proof)
    stored_shoe_orientation = validate_supported_shoe_orientation(
        payload, _verified_dense_review_rows=verified_sole_review_rows[0])
    dense_shoe_orientation = validate_supported_shoe_orientation(
        payload, points=points, cursors=cursors,
        _verified_dense_review_rows=verified_sole_review_rows[0])
    body_support = {
        **stored_body_support,
        'passed': stored_body_support.get('passed') is True
                  and dense_body_support.get('passed') is True,
        'densePlayback': dense_body_support,
    }
    shoe_orientation = {
        **stored_shoe_orientation,
        'passed': stored_shoe_orientation.get('passed') is True
                  and dense_shoe_orientation.get('passed') is True,
        'densePlayback': dense_shoe_orientation,
    }
    from exercise_motion_pkg.foot_geometry import (
        canonical_material_shoe_evidence, canonical_shoe_calibration_evidence, validate_material_shoes,
    )
    from exercise_motion_pkg.shoe_geometry import _sample_material_foot_geometry
    canonical_shoes = canonical_shoe_calibration_evidence(payload)
    # Both shoe checks used to rerun contact IK for the side axes on this
    # exact grid. Reuse this invocation's sampler, not solver-supplied state.
    native_side_axes = (playback_side_axes if isinstance(contact_tracks, dict)
                        and contact_tracks.get('version') == 2 else None)
    dense_material_geometry = (
        _sample_material_foot_geometry(
            payload, cursors, points, side_axes_override=native_side_axes)
        if native_side_axes is not None and payload.get('renderFloorY') is not None
        else None)
    canonical_material_shoes = canonical_material_shoe_evidence(
        payload, points, cursors, _sampled_side_axes=native_side_axes,
        **({'dense_margins_out': dense_margins} if dense_margins_out is not None else {}))
    material_shoes = validate_material_shoes(
        payload, points, cursors, floor_limit=PLAYBACK_FLOOR_LIMIT_METERS,
        contact_limit=PLAYBACK_CONTACT_LIMIT_METERS, dense_margins_out=dense_margins,
        _sampled_geometry=dense_material_geometry)
    from exercise_motion_pkg.contact_constraints import rig_feco_contact
    feco = rig_feco_contact(payload)
    if feco:
        from exercise_motion_pkg.feco_contact import validate_contact
        contact = validate_contact(payload, points, cursors, feco, PLAYBACK_CONTACT_LIMIT_METERS,
                                   native_side_axes)
        material_shoes['fecoContact'] = contact
        material_shoes['passed'] = material_shoes['passed'] and contact['passed']
    native_stationary_material = {'applicable': False, 'passed': True}
    if native_side_axes is not None:
        from exercise_motion_pkg.contact_interpolation import (
            native_material_key_sample_requirements, native_material_playback_residuals,
        )
        required = native_material_key_sample_requirements(contact_tracks)[
            'keyframeStationarySampleCount']
        if required:
            from exercise_motion_pkg.contracts.articulation_limits import KEYFRAME_CONTACT_LIMIT_METERS
            from exercise_motion_pkg.shoe_geometry import foot_scale_from_pose
            key_cursors = np.arange(count, dtype=float)
            # The sampler preserves integer poses even when a native target
            # is wrong. Verify the actual rendered material point independently.
            stored_geometry = _sample_material_foot_geometry(
                payload, key_cursors, originals)
            _, metrics = native_material_playback_residuals(
                originals, names, rig['offsets'], contact_tracks, key_cursors,
                key_side_axes={side: values['lateral']
                               for side, values in stored_geometry.items()},
                native_geometry=payload.get('nativeFootGeometry'),
                foot_scale=foot_scale_from_pose(originals[0], names),
                return_metrics=True)
            measured = metrics['keyframeStationarySampleCount']
            error = metrics['keyframeStationaryMaximumErrorMeters']
            native_stationary_material = {
                'applicable': True,
                'passed': bool(metrics['available'] and measured == required
                               and error <= KEYFRAME_CONTACT_LIMIT_METERS),
                'expectedStoredFrameSampleCount': required,
                'storedFrameSampleCount': measured,
                'storedFrameMaximumErrorMeters': error,
                'limitMeters': KEYFRAME_CONTACT_LIMIT_METERS,
            }
    native_height_material = {
        'applicable': False, 'available': False, 'passed': True,
        'sampleCount': 0, 'storedFrameSampleCount': 0,
        'maximumErrorMeters': 0., 'storedFrameMaximumErrorMeters': 0.,
    }
    if (isinstance(contact_tracks, dict) and contact_tracks.get('version') == 2
            and any(str(episode.get('mode')) == 'verticalOnly'
                    for side in ('left', 'right')
                    for episode in (contact_tracks.get(side) or {}).get('episodes', []))):
        from exercise_motion_pkg.contact_interpolation import native_height_material_plane_residuals
        from exercise_motion_pkg.shoe_geometry import foot_scale_from_pose
        native_height_material['applicable'] = True
        material_scale = float(foot_scale_from_pose(originals[0], names))
        stored_geometry = _sample_material_foot_geometry(
            payload, np.arange(count, dtype=float), originals)
        _, stored_metrics = native_height_material_plane_residuals(
            originals, names, contact_tracks, np.arange(count, dtype=float),
            side_axes={side: values['lateral']
                       for side, values in stored_geometry.items()},
            native_geometry=payload.get('nativeFootGeometry'),
            foot_scale=material_scale, return_metrics=True)
        dense_geometry = dense_material_geometry
        if dense_geometry is None:
            dense_geometry = _sample_material_foot_geometry(
                payload, cursors, points, side_axes_override=playback_side_axes)
        _, dense_metrics = native_height_material_plane_residuals(
            points, names, contact_tracks, cursors,
            side_axes={side: values['lateral']
                       for side, values in dense_geometry.items()},
            native_geometry=payload.get('nativeFootGeometry'),
            foot_scale=material_scale, wrap=cyclic, return_metrics=True)
        stored_error = float(stored_metrics.get('maximumErrorMeters') or 0.)
        dense_error = float(dense_metrics.get('maximumErrorMeters') or 0.)
        coverage_complete, dense_coverage = _native_height_grid_coverage(
            stored_metrics, dense_metrics, shifted=bool(sample_offset))
        native_height_material.update({
            'available': coverage_complete,
            'sampledGridCoverage': dense_coverage,
            'expectedSampleCount': dense_metrics['expectedSampleCount'],
            'storedFrameSampleCount': int(stored_metrics.get('sampleCount') or 0),
            'expectedStoredFrameSampleCount': stored_metrics['expectedSampleCount'],
            'sampleCount': int(dense_metrics.get('sampleCount') or 0),
            'storedFrameMaximumErrorMeters': stored_error,
            'maximumErrorMeters': dense_error,
            'bySide': dense_metrics.get('bySide') or {},
            'storedFrameBySide': stored_metrics.get('bySide') or {},
        })
        native_height_material['passed'] = bool(
            native_height_material['available']
            and stored_error <= PLAYBACK_FLOOR_LIMIT_METERS
            and dense_error <= PLAYBACK_FLOOR_LIMIT_METERS)
        # Native height-only ownership is the shoe material plane, not the
        # nominal foot joint. Feed it through the existing height-only metrics
        # so a suppressed (empty) joint mask cannot read as success.
        vertical_error = max(vertical_error, dense_error)
        frame_vertical_error = max(frame_vertical_error, stored_error)
    from exercise_motion_pkg.support_alignment import validate_payload_alignment
    alignment = validate_payload_alignment(payload, points, cursors)
    mirrored_arms = mirrored_arm_policy_evidence(payload, points)
    canonical_execution = canonical_execution_policy_evidence(
        payload, points, sample_positions=cursors, side_axes=playback_side_axes,
        **({'dense_margins_out': dense_margins} if dense_margins_out is not None else {}))
    from exercise_motion_pkg.source_support_timeline import validate_inferred_support
    inferred_support = validate_inferred_support(
        payload, cursors, contact_limit=PLAYBACK_CONTACT_LIMIT_METERS,
        dense_margins_out=dense_margins)
    checks = {
        'storedPose': sample_error < 1e-7,
        'physical': physical['passed'],
        'supportReadiness': support_readiness['passed'],
        'contact': (contact_error <= PLAYBACK_CONTACT_LIMIT_METERS
                    and native_stationary_material['passed']),
        'heightOnlyContact': vertical_error <= PLAYBACK_FLOOR_LIMIT_METERS,
        'storedHeightOnlyContact': frame_vertical_error <= PLAYBACK_FLOOR_LIMIT_METERS,
        'floor': floor_error <= PLAYBACK_FLOOR_LIMIT_METERS,
        'boneVariation': variation < RIG_NUMERICAL_CONSISTENCY_METERS,
        'equipment': equipment['passed'],
        'bodySupport': body_support['passed'],
        'inferredSupport': inferred_support['passed'],
        'inferredBodySupport': inferred_body_support['passed'],
        'shoeOrientation': shoe_orientation['passed'],
        'materialShoes': material_shoes['passed'],
        'canonicalShoes': canonical_shoes['passed'],
        'canonicalMaterialShoes': canonical_material_shoes['passed'],
        'nativeHeightOnlyMaterial': native_height_material['passed'],
        'supportAlignment': alignment['passed'],
        'mirroredArms': mirrored_arms['passed'],
        'canonicalExecution': canonical_execution['passed'],
        'velocity': velocity_continuous,
        'intraClipMotion': loop_motion.get('intraClipSevere') is not True,
    }
    passed = all(checks.values())
    failed_rows = [
        ['physical', event['reason'], event.get('joint'),
         event.get('pair', event.get('span')),
         event.get('frameIndex')] for event in physical['events']
    ]
    boundary_margins = None if boundary_jumps is None else .001 * scale - boundary_jumps
    if boundary_margins is not None:
        # This gate is strict; a zero margin fails, unlike clearance.
        failed_rows.extend(
            ['velocityBoundary', names[column], int(knots[row])]
            for row, column in zip(*np.where(boundary_margins <= 0.)))
    failed_rows.extend(
        [branch, event.get('joint'), event.get('metricSampleIndex')]
        for branch in ('intraClipEvents', 'seamEvents')
        for event in loop_motion.get(branch, ())
    )
    row_coverage = {}
    from exercise_motion_pkg.anatomy_constraints import SOURCE_RELATIVE_REPAIR_REASONS
    for label, margins in sorted(dense_margins.items()):
        qualified = ~np.isnan(margins)
        row_coverage[label] = np.packbits(qualified).tobytes().hex()
        if (label.startswith('physical:')
                and label.split(':')[1] in SOURCE_RELATIVE_REPAIR_REASONS):
            # Source-fidelity diagnostics, ignored as events above: their
            # signed margins stay visible to callers but are not admission rows.
            if dense_margins_out is not None:
                dense_margins_out[label] = margins
            continue
        failed_rows.extend(
            ['dense', label, int(sample)]
            for sample in np.flatnonzero(qualified & ((margins < 0) | ~np.isfinite(margins))))
        if dense_margins_out is not None:
            dense_margins_out[label] = margins
    return {'passed':bool(passed and not phase),'sampleCount':len(points),'subdivisions':subdivisions,
            'admissionChecks': {name: bool(value) for name, value in checks.items()},
            'failedAdmissionRows': failed_rows,
            'boundaryVelocityAdmission': (
                None if boundary_margins is None else {
                    'knotIndices': knots.tolist(), 'jointNames': names,
                    'marginsMetersPerSecond': boundary_margins.tolist(),
                }),
            'sampledAdmissionCoverage': row_coverage,
            'admissionClock': {'fps': fps, 'cyclic': cyclic, 'sampleOffset': float(sample_offset),
                               'knotTimes': [frame.get('timeSec') for frame in payload['frames']],
                               'sourceFrameIndices': [frame.get('sourceFrameIndex')
                                                      for frame in payload['frames']],
                               'sourceTimes': [frame.get('sourceTimeSec')
                                               for frame in payload['frames']]},
            **({'reason': 'material_phase_wear_playback_unsupported',
                'diagnosticPhysicalPlaybackPassed': bool(passed)} if phase else {}),
            'maximumSamplePoseMismatchMeters':sample_error,'maximumContactErrorMeters':contact_error,
            'maximumHeightOnlyContactErrorMeters':vertical_error,
            'maximumAbsoluteHeightOnlyContactErrorMeters':vertical_error_absolute,
            'maximumRelativeHeightOnlyContactErrorMeters':vertical_error_relative,
            'heightOnlyContactContract':{
                **height_contract['coverage'],
                'episodes':[{
                    key: episode.get(key) for key in (
                        'side','emittedJoint','observedJoint','startFrame','endFrame',
                        'referenceFrame','measurable','fixedHeightMeters',
                        'ankleIntervalIndex','ankleStartFrame','ankleEndFrame',
                        'ankleSourceStartTimeSec','ankleSourceEndTimeSec',
                        'ankleSourceTimeBasis','matchedBy')
                } for episode in height_contract['episodes']],
            },
            'maximumStoredFrameHeightOnlyContactErrorMeters':frame_vertical_error,
            'nativeHeightOnlyMaterialShoes': native_height_material,
            'nativeStationaryMaterialShoes': native_stationary_material,
            'maximumHeelContactErrorMeters':heel_error,
            'equipment': equipment,
            'bodySupport': body_support,
            'inferredSupport': inferred_support,
            'inferredBodySupport': inferred_body_support,
            'supportContactReadiness': support_readiness,
            'shoeOrientation': shoe_orientation,
            'materialShoes': material_shoes,
            'canonicalShoeCalibration': canonical_shoes,
            'canonicalMaterialShoes': canonical_material_shoes,
            'supportAlignment': alignment,
            'mirroredArms': mirrored_arms,
            'canonicalExecutionPolicy': canonical_execution,
            'loopMotionDiscontinuity': loop_motion,
            'interpolation': rig.get('interpolation', 'linear_slerp'),
            'maximumFrameBoundaryVelocityJumpMetersPerSecond': velocity_jump,
            'velocityContinuous': bool(velocity_continuous),
            'maximumStoredFrameContactErrorMeters':frame_contact_error,'maximumFloorPenetrationMeters':floor_error,
            'maximumBoneLengthVariationMeters':variation,'physicalReasons':physical['reasons'],
            'sourceDeviationReasons': physical.get('sourceDeviationReasons', []),
            'sourceDeviationEvents': physical.get('sourceDeviationEvents', [])[:8],
            'physicalEvents':physical['events'][:8], **seam_metrics,
            'loopTransition':'continuous' if seam_safe else 'requires_cycle_repair'}
