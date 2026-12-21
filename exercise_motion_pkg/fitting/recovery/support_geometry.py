"""Shared, explicitly observed support constraints for fitting and acceptance.

Support planes are geometry evidence, not exercise-name templates. Unknown
contacts must not be promoted to confirmed contacts by the motion solver.
"""
from __future__ import annotations

from exercise_motion_pkg.fitting.contacts.support_measurements import (
    POLICY_VERSION, _body_surface_contact_columns, _body_surface_contact_frame_map,
    _body_surface_contact_residuals, _body_surface_contact_validation, _body_surface_penetration,
    _floor_material_region, _independent_reviewed_sole_evidence, _material_sole_plane_error,
    _missing_material_sole_pitch_sides, _native_foot_material_contact_residuals,
    _native_fullsole_coverage, _resolved_sole_contact_side, _stationary_geometry_contact_masks,
    _surface_polygon_outside_distances, _validate_skeletal_support_geometry, candidate_material_evidence,
    chain_support_plane, full_sole_contact_masks, geometry_errors, validate_final_support_geometry,
    validate_support_geometry, validate_supported_shoe_orientation,
)
from exercise_motion_pkg.fitting.contacts.inferred_playback import (
    _INFERRED_PLAYBACK_PROOF_SEAL, _InferredPlaybackProof, _inferred_payload_digest,
    _inferred_playback_proof, _inferred_proof_matches, _inferred_surface_sample_indices,
    _polygon_signed_area, _verified_phase_fit_clock, audit_inferred_support_source,
    inferred_finite_body_support_residuals, validate_inferred_body_support_playback,
    verify_inferred_support_geometry,
)
from exercise_motion_pkg.fitting.contacts.inferred_support import (
    _SOURCE_AUDIT_SEAL, _VerifiedInferredSupportAudit, inferred_support_candidate_identity,
    inferred_support_coverage_margin, inferred_support_fit_contract, inferred_support_source_identity,
)
from exercise_motion_pkg.fitting.contacts.support_readiness import (
    _body_surface_source_review_errors, _same_source_time, _support_readiness_result,
    _unresolved_continuous_full_sole_claims, declare_support_requirements,
    pre_reconstruction_source_support_readiness, reviewed_source_support_veto,
    source_support_contact_conflicts, support_contact_readiness,
)
from exercise_motion_pkg.surface_binding import (
    _bind_body_surface_contact_for_payload, _body_surface_contact_fit_points,
    _body_surface_contact_primitive_id, _body_surface_contact_records,
    _body_surface_contact_source_to_fit_map, _body_surface_verification_input,
    _head_articulation_dependencies, _head_articulation_residual,
    _is_deferred_body_surface_geometry_error, _native_side_axes_for_coordinates,
    _required_body_surface_direct_contact_ids, evidence_is_complete,
    observed_foot_patch_stationarity_threshold, support_evidence,
)
from exercise_motion_pkg.support_masks import (
    _mapped_contact_mask, _support_source_frame_count, _timed_support_joint_names,
    _validated_structured_definition_support, support_contact_masks,
)

import hashlib
import json
import math
from copy import deepcopy
from pathlib import Path

import numpy as np

from exercise_motion_pkg.kinematic_policy import SUPPORT_TOLERANCE_METERS as TOLERANCE_METERS
from exercise_motion_pkg.render_geometry import NATIVE_SHOE_SOLE_RING_VERTICES as _NATIVE_SHOE_SOLE_RING_VERTICES

def inferred_rolling_ground_support(payload, evidence):
    """Offer geometry, not observations, for observed moving ground support."""
    from exercise_motion_pkg.support_answers import validated_body_support_contact_timeline

    contract = payload.get('exerciseMotionContract') or {}
    explicit = _validated_structured_definition_support(contract)
    camera_reference = payload.get('sourcePoseCameraReference') or {}
    if (contract.get('groundContactMode') != 'continuous' or explicit is None
            or explicit['required'] or explicit['prohibited']
            or explicit['bilateralExecution'].get('stance')
            or (camera_reference.get('camera') or {}).get('bilateralAssignment') != 'identity'):
        return {}
    if not support_contact_readiness(payload, evidence=evidence)['passed']:
        return {}
    observed = evidence.get('bodySupportObservation') or {}
    patch = evidence.get('footPatchEvidence') or {}
    digest = evidence.get('sourceVideoSha256')
    if (not digest or observed.get('sourceVideoSha256') != digest
            or patch.get('sourceVideoSha256') != digest):
        return {}
    rows = validated_body_support_contact_timeline(observed)
    times = patch.get('sourceTimesSec')
    frames = payload.get('frames') or []
    if not rows or not isinstance(times, list) or len(times) != len(frames) or len(times) < 2:
        return {}
    mapping = camera_reference.get('sourceTimelineMapping') or {}
    lineage = mapping.get('selectedFrameLineage') or []
    timeline = observed.get('contactTimeline') or {}
    clock_sha = mapping.get('selectedFrameClockReceiptSha256')
    response_sha = timeline.get('responseSha256')
    if (mapping.get('verified') is not True or mapping.get('selectedSegmentSha256') != digest
            or not isinstance(clock_sha, str) or len(clock_sha) != 64
            or not isinstance(response_sha, str) or len(response_sha) != 64
            or len(lineage) != len(frames)
            or not all(isinstance(t, (int, float)) and np.isfinite(t) for t in times)
            or not np.all(np.diff(times) > 0)):
        return {}
    if any(frame.get('syntheticLoopBridge')
           or row.get('selectedFrameIndex') != index
           or frame.get('sourceFrameIndex') != row.get('parentSourceFrameIndex')
           or not _same_source_time(frame.get('sourceTimeSec'), row.get('parentSourceTimeSec'))
           or not _same_source_time(time, row.get('selectedFrameTimeSec'))
           for index, (frame, row, time) in enumerate(zip(frames, lineage, times))):
        return {}
    answer = observed.get('observation') or {}
    result = {}
    grounded = {'heel_only', 'toe_only', 'forefoot', 'full_sole'}
    for side in ('left', 'right'):
        side_rows = [row for row in rows if row.get('side') == side
                     and row.get('landmark', 'foot') == 'foot']
        states = (((patch.get('feet') or {}).get(side) or {}).get('states') or [])
        if (answer.get(f'{side}FootContactContinuity') != 'continuous'
                or answer.get(f'{side}FootSurfaceMotion') != 'moving'
                or answer.get(f'{side}FootSurface') != 'ground'
                or len(states) != len(times)
                or any(state not in grounded | {'unknown'} for state in states)
                or not side_rows
                # Review-only moving frames can corroborate an *inferred*
                # interval but cannot establish a stationary contact.
                or any(row.get('surface') != 'ground' or row.get('visible') is not True
                       or row.get('contactState') not in grounded
                       for row in side_rows)
                or not all(any(_same_source_time(row['sourceTimeSec'], endpoint)
                               for row in side_rows) for endpoint in (times[0], times[-1]))):
            continue
        result[side] = {
            'kind': 'inferred_rolling_ground_support',
            'sourceVideoSha256': digest,
            'sourceTimelineResponseSha256': response_sha,
            'sourceFrameClockReceiptSha256': clock_sha,
            'sourceTimeRangeSec': [times[0], times[-1]],
        }
    return result


def conditional_ground_support_hypothesis(
    evidence, video_path, contract, *, allow_inferred_support=False,
    require_observed_support=True,
):
    """Describe a source-bound possibility, never an observed contact or fit input."""
    if allow_inferred_support is not True or require_observed_support is not False:
        return None
    explicit = _validated_structured_definition_support(contract)
    if (explicit is None or contract.get('groundContactMode') != 'continuous'
            or explicit['required'] or explicit['prohibited']
            or explicit['bilateralExecution'].get('stance')):
        return None

    from exercise_motion_pkg.support_answers import validated_body_support_answer
    from exercise_motion_pkg.infrastructure.verified_frame_clock import load_verified_source_frame_clock, source_frame_clock_path_for_video
    from exercise_motion_pkg.contracts.foot_endpoint_evidence import foot_endpoint_evidence_status

    try:
        review = evidence['reviewedNegativeSupport']
        if (evidence.get('stationarySoleIntervalReview')
                or reviewed_source_support_veto(evidence, video_path) is not None):
            return None
        path = Path(video_path)
        clock_path = source_frame_clock_path_for_video(path)
        clock = load_verified_source_frame_clock(clock_path, expected_video_path=path)
        video_sha = clock['outputVideoSha256']
        clock_sha = hashlib.sha256(clock_path.read_bytes()).hexdigest()
        if (review['videoSha256'], review['clockSha256']) != (video_sha, clock_sha):
            return None
        observation = evidence['bodySupportObservation']
        answer = validated_body_support_answer(observation)
        if (answer is None or observation['sourceVideoSha256'] != video_sha
                or observation.get('contactTimeline')):
            return None
        frames = clock['frames']
        fps = clock['outputFps']
        patch = evidence['footPatchEvidence']
        if (patch['sourceVideoSha256'] != video_sha
                or patch['sourceFrameCount'] != len(frames)
                or set(review['feet']) != {'left', 'right'}):
            return None
        for side, rows in review['feet'].items():
            if (not all(row['surface'] == 'same_floor_no_local_riser' for row in rows)
                    or not any(row['heel'] == 'clear' for row in rows)
                    or any(answer.get(f'{side}Foot{field}') != 'unknown'
                           for field in ('', 'Surface', 'ContactContinuity', 'SurfaceMotion'))
                    or foot_endpoint_evidence_status(observation, side)['basis']
                    != 'reviewed_visible_endpoints'
                    or patch['feet'][side]['states'] != ['unknown'] * len(frames)):
                return None
        for sample in observation['footEndpointEvidence']['frames']:
            index = sample['nativeVideoFrameIndex']
            if (type(index) is not int or not 0 <= index < len(frames)
                    or not math.isclose(sample['nativeTimeSec'], index / fps,
                                        rel_tol=0, abs_tol=1e-6)):
                return None
        return {
            'kind': 'inferred_bilateral_forefoot_support_hypothesis',
            'status': 'conditional_nonadmitted',
            'sourceSupportApproved': False,
            'geometryApproved': False,
            'contactMotion': 'unknown',
            'sourceVideoSha256': video_sha,
            'sourceFrameClockSha256': clock_sha,
            'sides': {
                side: [{**frame, 'selectedTimeSec': frame['outputFrameIndex'] / fps}
                       for frame in frames]
                for side in ('left', 'right')
            },
        }
    except (OSError, KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return None


def inferred_support_activation_smoothness(activation_logits):
    """Fixed-size first-difference prior for jointly inferred contact timing."""
    logits = np.asarray(activation_logits, dtype=float)
    if logits.ndim != 1 or len(logits) < 2 or not np.isfinite(logits).all():
        raise ValueError('support activation needs at least two finite frame logits')
    return np.diff(logits)


# Distal plants owned by contact pins / plant projection. Torso/back support still
# needs the heavy initialize_supported_motion solve.
PLANT_ONLY_SUPPORT_JOINTS = frozenset({
    'left_ankle', 'left_foot', 'right_ankle', 'right_foot',
})


def plant_only_body_support(evidence):
    """True when confirmed support is only planted feet/ankles, not a torso surface."""
    if not isinstance(evidence, dict):
        return False
    if not evidence.get('required') or evidence.get('status') != 'confirmed':
        return False
    if evidence.get('materialRegionContacts'):
        return False
    stationary = evidence.get('stationaryJoints') or []
    return bool(stationary) and set(stationary).issubset(PLANT_ONLY_SUPPORT_JOINTS)


def _native_marker_observations_at_frame(observations, frame_index):
    """Select nearest per-side marker evidence only inside its source interval."""
    by_side = {}
    for row in observations or []:
        left, right = float(row['leftFrame']), float(row['rightFrame'])
        if left <= frame_index <= right:
            side = row['motionSide']
            distance = abs(left + float(row['alpha']) - frame_index)
            previous = by_side.get(side)
            if previous is None or distance < previous[0]:
                by_side[side] = (distance, row)
    return [row for _, row in by_side.values()]


def geometry_constraint_errors(points, names, evidence, *, frame_positions=None,
                              native_side_axes=None):
    """Fit within observed floor-contact tolerance without trading away fixed anchors."""
    return geometry_errors(points, names, evidence, frame_positions=frame_positions,
                           bounded=True, native_side_axes=native_side_axes)


def geometry_dependencies(rig, evidence):
    """Sparse dependency rows in exactly the same order as geometry_errors."""
    from exercise_motion_pkg.fit_identity import joint_dependencies
    rows = []
    for contact in evidence.get('soleContacts', []):
        knee, ankle, toe = contact['joints']
        rows.append(joint_dependencies(rig, [ankle, toe]))
    for group in evidence.get('coplanarGroups', []):
        rows.extend(joint_dependencies(rig, [group['joints'][0], name]) for name in group['joints'][1:])
        if 'planeOffsetMeters' in group:
            rows.append(joint_dependencies(rig, [group['joints'][0]]))
    for chain in evidence.get('nonPenetrationChains', []):
        plane = chain_support_plane(chain, evidence)
        if plane is not None:
            rows.extend(joint_dependencies(rig, [plane['joints'][0], name])
                        for name in dict.fromkeys(chain['joints']+chain['endpoints']))
        else:
            rows.extend(joint_dependencies(rig, chain['endpoints']+[name]) for name in chain['joints'])
    for joint in evidence.get('_floorMaterialContacts', []):
        side = joint.split('_')[0]
        rows.append(joint_dependencies(rig, ['pelvis','neck','left_hip','right_hip',side+'_knee',side+'_ankle']))
    body_surface_rows = []
    for contact in evidence.get('bodySurfaceContacts') or []:
        if contact.get('contactMode') == 'rolling':
            body_surface_rows.append(joint_dependencies(rig, rig.names))
            continue
        body_surface_rows.extend([joint_dependencies(rig, rig.names)]
                                 * _body_surface_contact_columns(contact))
    body_surface_rows.extend([joint_dependencies(rig, rig.names)]
                             * len(evidence.get('_bodySurfaceContactErrors') or []))
    rows.extend(body_surface_rows)
    native_tracks = evidence.get('_nativeFootMaterialTracks')
    if isinstance(native_tracks, dict) and native_tracks.get('version') == 2:
        for side in ('left', 'right'):
            track = native_tracks.get(side) or {}
            for episode in track.get('episodes') or []:
                rows.extend([joint_dependencies(rig, rig.names)]
                * ((2 if episode.get('mode') == 'verticalOnly' else 4)
                   + (6 if episode.get('regionRole') == 'full_sole' else 0)))
        if evidence.get('_nativeFootMirrorRequired') is True:
            rows.extend([joint_dependencies(rig, rig.names)] * 6)
    rows.extend([joint_dependencies(rig, rig.names)]
                * len(evidence.get('_nativeFootMaterialErrors') or []))
    return np.asarray(rows).reshape(-1, rig.width)


def _stationary_tangent_projectors(rig, evidence):
    projectors = {}
    for name in evidence.get('stationaryJoints', []):
        normals = [group['normal'] for group in evidence.get('coplanarGroups', [])
                   if name in group.get('joints', [])]
        if name in evidence.get('_floorMaterialContacts', []):
            normals.append([0., 1., 0.])
        if normals:
            normals = np.asarray(normals, dtype=float)
            normals /= np.linalg.norm(normals, axis=1, keepdims=True)
            projectors[rig.names.index(name)] = np.eye(3)-np.linalg.pinv(normals)@normals
    return projectors


def _single_pose_shoe_constraint(rig, payload, pose, source_frame, check_budget):
    """Evaluate the native shoe geometry of an actual calibration pose."""
    if not payload or not any({side+'_ankle', side+'_foot'}.issubset(rig.names)
                              for side in ('left', 'right')):
        return None
    from copy import deepcopy
    from exercise_motion_pkg.shoe_floor import ShoeFloorConstraint
    static_payload = deepcopy(payload)
    static_payload['frames'] = [deepcopy(payload['frames'][source_frame])]
    static_payload['frameCount'] = 1
    return ShoeFloorConstraint(rig, static_payload, frame_positions=np.array([0]),
                               context=pose[None], check_budget=check_budget,
                               material_frame_positions=np.array([source_frame]))


def validate_static_support_pose(rig, points, evidence, pose, calibration):
    """A cached pose must clear the current physical owner, not its old report."""
    from exercise_motion_pkg.kinematic_policy import PLAYBACK_FLOOR_LIMIT_METERS
    from exercise_motion_pkg.fitting.anatomy.playback_references import RIG_NUMERICAL_CONSISTENCY_METERS
    from exercise_motion_pkg.material_floor import MaterialFloorConstraint
    if _missing_material_sole_pitch_sides(
            evidence, rig.names, len(points),
            full_sole_active=full_sole_contact_masks(evidence, rig.names, len(points))):
        return {'passed': False, 'reason': 'supported_material_sole_pitch_unavailable'}
    try:
        coordinates = np.asarray(calibration['coordinates'], dtype=float).reshape(1, rig.width)
        decoded = rig.decode(coordinates)
        mismatch = float(np.max(np.abs(decoded[0]-np.asarray(pose)), initial=0.))
        reference = np.asarray(calibration.get('referenceCoordinates', coordinates[0])).reshape(1, rig.width)
        closest = int(np.argmin(np.sum((rig.initial-reference)**2, axis=1)))
        evidence = {**evidence, '_materialCalibrationPosition': closest}
        material = (MaterialFloorConstraint(rig, evidence, frame_positions=np.array([closest]))
                    if evidence.get('_floorMaterialContacts') else None)
        local = {**evidence, '_floorMaterialContacts': []} if material is not None else evidence
        native_axes = _native_side_axes_for_coordinates(
            rig, coordinates, local, [closest])
        errors = geometry_errors(decoded, rig.names, local, frame_positions=[closest],
                                 native_side_axes=native_axes).ravel()
        if material is not None:
            errors = np.r_[errors, material.residual(coordinates.ravel(), bounded=False, check=False)]
        shoes = _single_pose_shoe_constraint(rig, evidence.get('_materialShoePayload'),
                                             decoded[0], closest, None)
        shoe_error = float(max(0., -shoes.heights(coordinates.ravel(), check=False).min())) if shoes else 0.
        maximum = float(np.max(np.abs(errors), initial=0.))
        passed = (np.isfinite(decoded).all() and mismatch <= RIG_NUMERICAL_CONSISTENCY_METERS
                  and maximum < TOLERANCE_METERS*.5 and shoe_error <= PLAYBACK_FLOOR_LIMIT_METERS)
        return {'passed': bool(passed), 'surfaceErrorMeters': maximum,
                'shoeSurfacePenetrationMeters': shoe_error, 'poseCoordinateMismatchMeters': mismatch}
    except (KeyError, ValueError, TypeError):
        return {'passed': False, 'reason': 'support_calibration_coordinates_unavailable'}


def calibrate_support_pose(rig, points, evidence, alignment_reference=None, *, articulation_reference=None,
                           canonical_execution=None, deadline=None,
                           source_marker_constraint=None, native_foot_tracks=None):
    """Find one feasible fixed-rig support pose within the caller's support budget."""
    from time import monotonic
    from scipy.optimize import least_squares
    from exercise_motion_pkg.anatomy_constraints import anatomical_structure_residuals, collision_clearances, body_scale
    from exercise_motion_pkg.kinematic_policy import ANATOMY_FIT_MARGIN, PLAYBACK_FLOOR_LIMIT_METERS
    from exercise_motion_pkg.fit_constraints import (
        SUPPORT_HEAD_ARTICULATION_FIT_WEIGHT, SUPPORT_REFERENCE_CONTACT_LIMIT_METERS,
    )

    if evidence.get('status') != 'confirmed' or not evidence_is_complete(evidence, rig.names):
        return None, {'passed': False, 'reason': 'supported_body_evidence_unresolved'}
    missing_pitch_sides = _missing_material_sole_pitch_sides(
        evidence, rig.names, len(points),
        full_sole_active=full_sole_contact_masks(evidence, rig.names, len(points)))
    if missing_pitch_sides:
        return None, {'passed': False, 'reason': 'supported_material_sole_pitch_unavailable',
                      'unresolvedSides': missing_pitch_sides}
    indices = [rig.names.index(n) for n in evidence.get('stationaryJoints', [])]
    target = np.median(points, axis=0)
    closest = int(np.argmin(np.sum((points[:, indices]-target[indices])**2, axis=(1, 2))))
    initial = rig.initial[closest].copy()
    reference_pose = rig.decode(initial[None, :])[0]
    # A stationary observation owns the support's tangential layout. The
    # calibration may place its normal height, but a single optimized pose
    # must not invent a new horizontal stance for the complete trajectory.
    tangent_projectors = _stationary_tangent_projectors(rig, evidence)

    def tangent_errors(candidate):
        return np.asarray([projector @ (candidate[0, index] - reference_pose[index])
                           for index, projector in tangent_projectors.items()]).reshape(-1, 3)

    evidence = {**evidence, '_materialCalibrationPosition': closest}
    head_reference = (points if articulation_reference is None else articulation_reference)[closest:closest+1]
    scale = body_scale(points, rig.names)
    from exercise_motion_pkg.support_alignment import (alignment_features, alignment_constraint_errors,
                                    alignment_dependencies, policy_alignment_errors, policy_alignment_dependencies,
                                    POLICY_ALIGNMENT_FIT_WEIGHT)
    source_alignment = np.median(alignment_features(
        points if alignment_reference is None else alignment_reference, rig.names, evidence), axis=0, keepdims=True)
    def check_budget():
        if deadline is not None and monotonic() >= deadline:
            raise TimeoutError
    from exercise_motion_pkg.material_floor import MaterialFloorConstraint
    material = (MaterialFloorConstraint(rig, evidence, frame_positions=np.array([closest]),
                                       check_budget=check_budget)
                if evidence.get('_floorMaterialContacts') else None)
    shoes = _single_pose_shoe_constraint(rig, evidence.get('_materialShoePayload'),
                                         reference_pose, closest, check_budget)
    local_geometry = {**evidence, '_floorMaterialContacts': []} if material is not None else evidence
    marker_constraint = None
    marker_observations = (source_marker_constraint or {}).get(
        'sourceFootNativeMarkerVectorObservations') or []
    if marker_observations and isinstance(native_foot_tracks, dict):
        # A static calibration row may only use observations whose source
        # interpolation interval actually covers this calibration frame. Do
        # not pull another phase (or another side) into the one-pose solve.
        selected = _native_marker_observations_at_frame(marker_observations, closest)
        if selected:
            marker_constraint = {
                **source_marker_constraint,
                'sourceFootNativeMarkerVectorObservations': [{
                    **row, 'leftFrame': 0, 'rightFrame': 0, 'alpha': 0.,
                } for row in selected],
            }

    def native_marker_rows(values, candidate):
        if marker_constraint is None:
            return np.empty(0, dtype=float)
        marker_evidence = {**local_geometry, '_nativeFootMaterialTracks': native_foot_tracks}
        axes = _native_side_axes_for_coordinates(
            rig, values, marker_evidence, [closest]) or {}
        from exercise_motion_pkg.fit_observations import _source_native_marker_vector_fit_rows
        return _source_native_marker_vector_fit_rows(
            candidate, marker_constraint, axes)

    best_values, best_cost = initial.copy(), float('inf')

    def local_residual(values):
        check_budget()
        candidate = rig.decode(values[None, :])
        # Preserve the observed plane's height; equality alone could move both
        # feet upward and satisfy the group while losing the original support.
        anchor_errors = []
        for group in evidence.get('coplanarGroups', []):
            index = rig.names.index(group.get('anchorJoint', group['joints'][0]))
            normal = np.asarray(group['normal'], dtype=float)
            normal /= np.linalg.norm(normal)
            height = float(group.get('planeOffsetMeters', np.dot(target[index], normal)))
            anchor_errors.append(np.dot(candidate[0, index], normal)-height)
        errors = np.r_[(candidate[0]-target).ravel(),
                     200.*alignment_constraint_errors(candidate, source_alignment, rig.names, evidence).ravel(),
                     POLICY_ALIGNMENT_FIT_WEIGHT*policy_alignment_errors(
                         candidate, rig.names, canonical_execution).ravel(),
                     1000.*geometry_errors(
                         candidate, rig.names, local_geometry,
                         frame_positions=[closest],
                         native_side_axes=_native_side_axes_for_coordinates(
                             rig, values, local_geometry, [closest])).ravel(),
                     1000.*np.asarray(anchor_errors),
                     1000.*tangent_errors(candidate).ravel(),
                     1000.*anatomical_structure_residuals(
                         candidate, rig.names, pose_only=True, margin=ANATOMY_FIT_MARGIN)[0].ravel(),
                     SUPPORT_HEAD_ARTICULATION_FIT_WEIGHT*_head_articulation_residual(
                         candidate, head_reference, rig.names).ravel(),
                     1000.*np.minimum(collision_clearances(candidate, rig.names, scale)[0]-.003*scale, 0.).ravel(),
                     .001*(values-initial), native_marker_rows(values, candidate)]
        return errors

    def residual(values):
        nonlocal best_values, best_cost
        errors = local_residual(values)
        if material is not None:
            errors = np.r_[errors, 1000. * material.residual(values, bounded=False)]
        if shoes is not None:
            errors = np.r_[errors, 1000.*shoes.residual(values)]
        cost = float(errors @ errors)
        if cost < best_cost:
            best_values, best_cost = values.copy(), cost
        return errors

    # This solve used to run dense finite differences: every Jacobian perturbed
    # all ~70 coordinates, so ~86 iterations cost ~6000 full residual
    # evaluations and dominated the whole fit. Assemble the residual's exact
    # sparsity from the same dependency builders the trajectory fit uses (in
    # the residual's exact row order) so grouped differences cost a dozen
    # evaluations per Jacobian instead of seventy, with identical values.
    from exercise_motion_pkg.anatomy_constraints import collision_specs
    from exercise_motion_pkg.fit_identity import joint_dependencies
    from exercise_motion_pkg.fit_constraints import anatomical_structure_dependencies
    initial_points = rig.decode(initial[None, :])
    rows: list[np.ndarray] = []
    for index, _name in enumerate(rig.names):
        rows.append(rig.dependencies[index*3:(index+1)*3])
    alignment_rows = np.atleast_2d(alignment_dependencies(rig, evidence))
    geometry_rows = np.atleast_2d(geometry_dependencies(rig, local_geometry))
    rows.extend(alignment_rows)
    rows.extend(policy_alignment_dependencies(rig, canonical_execution))
    rows.extend(geometry_rows)
    for group in evidence.get('coplanarGroups', []):
        anchor = group.get('anchorJoint', group['joints'][0])
        rows.append(np.asarray(joint_dependencies(rig, [anchor])))
    for index in tangent_projectors:
        rows.append(np.tile(joint_dependencies(rig, [rig.names[index]]), (3, 1)))
    structure_rows = np.atleast_2d(anatomical_structure_dependencies(rig, initial_points, rig.names))
    rows.extend(structure_rows)
    rows.extend(_head_articulation_dependencies(rig, initial_points))
    for _label, first, second, _ratio, _adjacent in collision_specs(rig.names):
        rows.append(np.asarray(joint_dependencies(rig, [*first, *second])))
    rows.append(np.eye(rig.width))
    if marker_constraint is not None:
        marker_sides = sorted({row['motionSide'] for row in
                               marker_constraint['sourceFootNativeMarkerVectorObservations']})
        for marker_side in marker_sides:
            marker_dependencies = np.asarray(joint_dependencies(
                rig, [f'{marker_side}_foot']), dtype=bool)
            rows.extend((marker_dependencies, marker_dependencies))
    pattern = np.asarray(np.vstack([
        np.atleast_2d(row) if np.asarray(row).ndim > 0 else np.zeros((0, rig.width))
        for row in rows
    ]), dtype=bool)
    from scipy.sparse import csr_matrix
    solver_options = {'jac_sparsity': csr_matrix(pattern)}
    if material is not None or shoes is not None:
        from scipy.optimize._numdiff import approx_derivative
        from scipy.sparse import vstack
        def jacobian(values):
            check_budget()
            local = approx_derivative(local_residual, values, method='2-point', sparsity=csr_matrix(pattern))
            tails = ([1000.*material.jacobian(values, bounded=False)] if material is not None else [])
            if shoes is not None:
                tails.append(1000.*shoes.jacobian(values))
            return vstack([local, *tails], format='csr')
        solver_options = {'jac': jacobian}
    def raw_geometry(values):
        candidate = rig.decode(values[None, :])
        raw = geometry_errors(
            candidate, rig.names, local_geometry, frame_positions=[closest],
            native_side_axes=_native_side_axes_for_coordinates(
                rig, values, local_geometry, [closest])).ravel()
        if material is not None:
            raw = np.r_[raw, material.residual(values, bounded=False, check=False)]
        if shoes is not None:
            raw = np.r_[raw, shoes.residual(values, check=False)]
        return raw
    # Forty evaluations remain the fast path; an improving unfinished solve
    # can continue under the caller's existing support deadline.
    current, evaluations, continuations = initial.copy(), 0, 0
    native_point_reselection_attempted = False
    stop_reason = 'evaluation_limit'
    while True:
        try:
            before = residual(current)
            cost_before = .5 * float(before @ before)
            solved = least_squares(residual, current, **solver_options,
                                   max_nfev=40, x_scale='jac', ftol=1e-6, xtol=1e-6)
        except TimeoutError:
            current, stop_reason = best_values.copy(), 'deadline'
            break
        current = solved.x.copy()
        evaluations += solved.nfev
        pose = rig.decode(current[None, :])[0]
        error = float(np.max(np.abs(raw_geometry(current)), initial=0.))
        shoe_error = (float(max(0., -shoes.heights(current, check=False).min())) if shoes is not None else 0.)
        tangent_error = float(np.max(np.linalg.norm(tangent_errors(pose[None]), axis=-1), initial=0.))
        if (error < TOLERANCE_METERS*.5 and tangent_error < SUPPORT_REFERENCE_CONTACT_LIMIT_METERS
                and shoe_error <= PLAYBACK_FLOOR_LIMIT_METERS):
            stop_reason = 'passed'
            break
        # The first binding is selected from the source-pose shoe mesh. A
        # calibration can legitimately correct its orientation enough that a
        # different point in the same observed region becomes the support-facing
        # material patch. Reselect once, at this corrected fixed pose, then use
        # only the remaining existing deadline for the same calibration.
        tracks = local_geometry.get('_nativeFootMaterialTracks')
        if (not native_point_reselection_attempted
                and isinstance(tracks, dict) and tracks.get('version') == 2
                and solved.status != 0
                and deadline is not None and monotonic() < deadline):
            native_point_reselection_attempted = True
            axes = _native_side_axes_for_coordinates(rig, current, local_geometry, [closest]) or {}
            from exercise_motion_pkg.contact_interpolation import reselect_native_material_episode_at_pose
            changed = False
            for side in ('left', 'right'):
                if side not in axes:
                    continue
                tracks, side_changed = reselect_native_material_episode_at_pose(
                    tracks, side, rig.names, pose, axes[side][0],
                    evidence.get('nativeFootGeometry'), evidence.get('_nativeFootScale'), closest)
                changed |= side_changed
            if changed:
                local_geometry['_nativeFootMaterialTracks'] = tracks
                # The objective changed with the material binding. Discard the
                # previous objective's fallback candidate and seed the new one
                # at the current corrected pose before continuing.
                best_values, best_cost = current.copy(), float('inf')
                residual(current)
                continuations += 1
                continue
        if deadline is None:
            break
        if solved.status != 0:
            stop_reason = 'converged'
            break
        if solved.cost >= cost_before * (1. - 1e-6):
            stop_reason = 'objective_stalled'
            break
        continuations += 1
    pose = rig.decode(current[None, :])[0]
    error = float(np.max(np.abs(raw_geometry(current)), initial=0.))
    tangent_error = float(np.max(np.linalg.norm(tangent_errors(pose[None]), axis=-1), initial=0.))
    shoe_error = (float(max(0., -shoes.heights(current, check=False).min())) if shoes is not None else 0.)
    passed = (error < TOLERANCE_METERS*.5 and tangent_error < SUPPORT_REFERENCE_CONTACT_LIMIT_METERS
              and shoe_error <= PLAYBACK_FLOOR_LIMIT_METERS)
    return (pose if passed else None), {
        'passed': passed, 'surfaceErrorMeters': error,
        'stationaryTangentErrorMeters': tangent_error,
        'shoeSurfacePenetrationMeters': shoe_error,
        'evaluations': evaluations, 'coordinates': current.tolist(),
        'continuations': continuations, 'stopReason': stop_reason,
        'jacobianSparsityRows': int(pattern.shape[0]),
        'referenceCoordinates': initial.tolist()}


def preserve_free_limb_motion(rig, original, stationary_names, frozen_columns):
    """Rebase moving subtrees on calibrated anchors without inheriting twist.

    Free limbs retain observed world-space directions. Simply replacing torso
    rotations transports its calibration twist into the arms and changes grip.
    """
    from scipy.spatial.transform import Rotation
    from exercise_motion_pkg.fit_geometry import align_vectors

    anchored = {rig.names.index(n) for n in stationary_names}
    calibrated = rig.decode(rig.initial)
    desired = original.copy()
    for joint in rig.order:
        ancestor = joint
        while ancestor >= 0 and ancestor not in anchored:
            ancestor = rig.parents[ancestor]
        if ancestor >= 0:
            desired[:, joint] += calibrated[:, ancestor] - original[:, ancestor]
    rotations = {}
    identity = Rotation.identity(len(original))
    for joint in rig.order:
        parent = rig.parents[joint]
        parent_rotation = rotations.get(parent, identity)
        if joint not in rig.slots:
            rotations[joint] = parent_rotation
            continue
        slot = rig.slots[joint]
        local = Rotation.from_rotvec(rig.initial[:, slot:slot+3])
        if parent >= 0 and not frozen_columns[slot:slot+3].any():
            target = parent_rotation.inv().apply(desired[:, joint]-desired[:, parent])
            current = local.apply(np.tile(rig.offsets[joint], (len(original), 1)))
            local = Rotation.from_rotvec(align_vectors(current, target))*local
            rig.initial[:, slot:slot+3] = local.as_rotvec()
        rotations[joint] = parent_rotation*local


def moving_support_articulations(points, names, evidence, *, support_corrected_points=None,
                                constraint_endpoints=()):
    """Meaningful articulation to retain while relocating support contacts."""
    from exercise_motion_pkg.anatomy_constraints import ARTICULATIONS, angles
    from exercise_motion_pkg.fitting.contacts.support_claims import BODY_SUPPORT_ANCHORS
    stationary = set(evidence.get('stationaryJoints', ()))
    body_frame_supported = set(BODY_SUPPORT_ANCHORS).issubset(stationary)
    corrected_ankles = {group['joints'][1] for group in evidence.get('soleContacts', [])}
    result = []
    for label, a, b, c, _ in ARTICULATIONS:
        if label in corrected_ankles or not {a, b, c}.issubset(names):
            continue
        indices = [names.index(n) for n in (a, b, c)]
        track = angles(*(points[:, j] for j in indices))
        if np.ptp(track) > np.deg2rad(20.):
            if (support_corrected_points is not None and body_frame_supported
                    and b in BODY_SUPPORT_ANCHORS
                    and c not in stationary and c not in constraint_endpoints):
                # A supported body frame owns this proximal body axis. Keep
                # immutable free limb vectors; held knees/ankles retain raw ROM.
                corrected = np.asarray(support_corrected_points, dtype=float)
                body_axis = corrected[:, indices[0]] - corrected[:, indices[1]]
                free_vector = points[:, indices[2]] - points[:, indices[1]]
                track = angles(body_axis, np.zeros_like(body_axis), free_vector)
            result.append((label, indices, track))
    return result


def _support_foot_p95_rows(rig, coordinates, reference, direction_authority=None,
                           heading_authority=None, *, jacobian=False, bounded=True):
    """Fit the same qualified scalar direction guards used at the handoff.

    ``heading_authority`` optionally removes heading rows whose yaw is owned by
    observed camera rays; pitch rows keep their existing qualified mask.
    """
    from exercise_motion_pkg.fitting.contacts.support_articulation import support_foot_direction_changes
    from exercise_motion_pkg.anatomy_constraints import ARTICULATIONS
    from scipy.sparse import csr_matrix
    points = rig.decode(coordinates)
    changes = support_foot_direction_changes(
        reference, points, rig.names, direction_authority, heading_authority)
    rows, selected, residuals = [], [], []
    for side in ('left', 'right'):
        tolerance = np.deg2rad(next(value for label, _, _, _, value in ARTICULATIONS
                                   if label == side+'_ankle'))
        item = changes.get(side)
        for feature in ('headingDeltaRadians', 'pitchDeltaRadians'):
            mask_key = ('headingQualifiedMask' if feature == 'headingDeltaRadians'
                        else 'qualifiedMask')
            active = np.flatnonzero(item[mask_key]) if item is not None else np.array([], dtype=int)
            if not len(active):
                residuals.append(0. if bounded else -tolerance)
                selected.append([]); rows.append((side, feature)); continue
            order = active[np.argsort(item[feature][active], kind='stable')]
            position = .95*(len(order)-1)
            first, last = int(np.floor(position)), int(np.ceil(position))
            fraction = position-first
            percentile = float(np.percentile(item[feature][active], 95))
            residuals.append(max(0., percentile-tolerance) if bounded else percentile-tolerance)
            selected.append([(order[first], 1.-fraction), (order[last], fraction)]
                            if not bounded or percentile > tolerance else [])
            rows.append((side, feature))
    if not jacobian:
        return np.asarray(residuals)
    gradients = np.zeros((len(rows), *points.shape))
    required = ('pelvis', 'left_hip', 'right_hip', 'neck',
                'left_ankle', 'left_foot', 'right_ankle', 'right_foot')
    step = np.cbrt(np.finfo(float).eps)
    for name in required:
        if name not in rig.names:
            continue
        joint = rig.names.index(name)
        for component in range(3):
            plus, minus = points.copy(), points.copy()
            plus[:, joint, component] += step
            minus[:, joint, component] -= step
            positive = support_foot_direction_changes(
                reference, plus, rig.names, direction_authority, heading_authority)
            negative = support_foot_direction_changes(
                reference, minus, rig.names, direction_authority, heading_authority)
            for row, (side, feature) in enumerate(rows):
                for frame, weight in selected[row]:
                    gradients[row, frame, joint, component] += weight * (
                        positive[side][feature][frame]-negative[side][feature][frame])/(2.*step)
    return csr_matrix(gradients.reshape(len(rows), -1)) @ rig.fk_jacobian(coordinates)


def restore_supported_foot_directions(rig, coordinates, reference, evidence, deadline, *,
                                      pinned, contact_targets, alignment_reference,
                                      anatomical_reference, equipment=None, fps=30.,
                                      ankle_excursion_masks=None, ankle_evidence_masks=None,
                                      heading_authority=None,
                                      source_projection_constraint: dict | None = None):
    """Recover strict source directions inside an already physical fixed stance."""
    from time import monotonic
    from copy import deepcopy
    from scipy.sparse import csr_matrix, vstack
    from exercise_motion_pkg.anatomy_constraints import ARTICULATIONS
    from exercise_motion_pkg.fit_constraints import TRAJECTORY_SOLVER_FTOL, supported_reference_projection_metrics
    from exercise_motion_pkg.kinematic_policy import PLAYBACK_FLOOR_LIMIT_METERS
    from exercise_motion_pkg.rig_coordinates import PLAYBACK_CONTACT_LIMIT_METERS
    from exercise_motion_pkg.fit_observations import _source_foot_pose_constraint
    from exercise_motion_pkg.fit_identity import _sampling_payload
    from exercise_motion_pkg.fitting.contacts.support_articulation import support_initialization_articulation_regressions
    from exercise_motion_pkg.anatomy_constraints import CHEST_ATTACHMENT_MAX_ANGLE_RADIANS, body_scale
    from exercise_motion_pkg.trajectory_restoration import (_append_active_anatomy_metrics,
        inequality_gate_restoration_step, representable_backtracking_trials)
    from exercise_motion_pkg.foot_geometry import validate_material_shoes
    from exercise_motion_pkg.fitting.contacts.bone_transport import transport_corrected_bone_sides

    accepted = np.asarray(coordinates, dtype=float).copy()
    authority = getattr(rig, 'source_direction_authority', None)
    def source_guard(values):
        return support_initialization_articulation_regressions(reference, rig.decode(values), rig.names,
            fps=fps, direction_authority=authority, ankle_excursion_masks=ankle_excursion_masks,
            ankle_evidence_masks=ankle_evidence_masks,
            source_projection_constraint=(
                _source_foot_pose_constraint(
                    source_projection_constraint,
                    sampling_rig=_sampling_payload(rig, values))
                if source_projection_constraint is not None else None))
    regressions = source_guard(accepted)
    if not regressions:
        return accepted, {'attempted': False, 'passed': True, 'reason': 'not_needed'}
    if source_projection_constraint is not None and any(
            str(row.get('feature', '')).endswith('_foot_heading')
            for row in regressions):
        # This repair's Jacobian is reconstructed from joint directions; it
        # cannot optimize native camera-ray observations. Do not treat those
        # observations as either a private guard or a joint-vector objective.
        return accepted, {
            'attempted': False, 'passed': False,
            'reason': 'native_source_ray_requires_matching_objective',
            'regressions': regressions,
        }
    if any(not str(row.get('feature', '')).endswith(('_foot_heading', '_heel_pitch')) for row in regressions):
        return accepted, {'attempted': False, 'passed': False, 'reason': 'other_source_articulation_failures'}
    payload = evidence.get('_materialShoePayload')
    if not payload:
        return accepted, {'attempted': False, 'passed': False, 'reason': 'native_geometry_context_unavailable'}

    def physical(values):
        points = rig.decode(values)
        result = supported_reference_projection_metrics(points, payload=payload, names=rig.names,
            alignment_reference=alignment_reference, anatomy_reference=anatomical_reference,
            body_support=evidence, equipment=equipment or {}, pinned=pinned, contact_targets=contact_targets)
        rendered = deepcopy(payload)
        for frame, row in zip(rendered['frames'], points):
            frame['joints'] = dict(zip(rig.names, row.tolist()))
        transport_corrected_bone_sides(payload['frames'], rendered)
        native = validate_material_shoes(rendered, points, np.arange(len(points), dtype=float),
            floor_limit=PLAYBACK_FLOOR_LIMIT_METERS, contact_limit=PLAYBACK_CONTACT_LIMIT_METERS)
        result['nativeShoes'] = native
        result['passed'] = result['passed'] and native['passed']
        return result

    baseline = physical(accepted)
    if not baseline['passed']:
        return accepted, {'attempted': False, 'passed': False, 'reason': 'physical_reference_requires_polish',
                          'physical': baseline}
    limits = np.deg2rad([next(value for label, _, _, _, value in ARTICULATIONS if label == side+'_ankle')
                        for side in ('left', 'left', 'right', 'right')])
    def metrics(values):
        points = rig.decode(values)
        fk = rig.fk_jacobian(values)
        violations = list(_support_foot_p95_rows(
            rig, values, reference, authority, heading_authority, bounded=False)/limits)
        rows = [_support_foot_p95_rows(rig, values, reference, authority, heading_authority,
                    jacobian=True, bounded=False).multiply((1./limits)[:, None])]
        def append(_name, violation, gradient):
            violations.append(violation)
            rows.append(csr_matrix(gradient.reshape(1, -1))@fk)
        _append_active_anatomy_metrics(points, rig.names, append,
            chest_attachment_limit_radians=CHEST_ATTACHMENT_MAX_ANGLE_RADIANS,
            preserve_torso_bend=True, anatomy_reference=anatomical_reference)
        return np.asarray(violations), vstack(rows, format='csr')

    maximum_trust = max(.0005, min(.006, .004*body_scale(rig.decode(accepted), rig.names)))
    trust, steps = maximum_trust, []
    while monotonic() < deadline:
        violations, jacobian = metrics(accepted)
        if np.max(violations) <= 0. and not source_guard(accepted):
            break
        proposal, step = inequality_gate_restoration_step(accepted, rig, pinned, violations, jacobian,
            numerical_margin=np.sqrt(TRAJECTORY_SOLVER_FTOL), max_point_shift_meters=trust)
        if not step.get('applied'):
            steps.append({'accepted': False, 'reason': step.get('reason')}); break
        retained = False
        for alpha, trial in representable_backtracking_trials(accepted, proposal):
            if monotonic() >= deadline:
                break
            current, _ = metrics(trial)
            if (np.any(np.maximum(current, 0.) > np.maximum(violations, 0.)+1e-10)
                    or np.linalg.norm(np.maximum(current, 0.)) >= np.linalg.norm(np.maximum(violations, 0.))-1e-12):
                continue
            candidate = physical(trial)
            if (candidate['passed'] and set(candidate['anatomy']['violations'])
                    <= set(baseline['anatomy']['violations'])):
                accepted, retained = trial, True
                steps.append({'accepted': True, 'alpha': alpha, 'sourceSignedMetrics': current[:4].tolist()})
                break
        if not retained:
            steps.append({'accepted': False, 'reason': 'no_physical_feasibility_progress'}); break
        if alpha >= .999:
            trust = min(maximum_trust, trust*1.5)
        elif alpha < .25:
            trust = max(.00025, trust*.5)
    remaining = source_guard(accepted)
    final_physical = physical(accepted)
    return accepted, {'attempted': True, 'passed': not remaining and final_physical['passed'],
                      'regressions': remaining, 'steps': steps, 'physical': final_physical}


def initialize_supported_motion(rig, original, evidence, pose, calibration, deadline, fps=30., alignment_reference=None,
                                *, pinned=None, contact_targets=None, equipment=None, max_evaluations=40,
                                articulation_reference=None, frame_positions=None, anatomy_span_targets=None,
                                canonical_execution=None, angular_reference=None):
    """Project observed articulation onto contacts without locking ancestors."""
    from time import monotonic
    from scipy.sparse import eye, kron, csr_matrix, vstack
    from exercise_motion_pkg.fit_identity import joint_dependencies
    from exercise_motion_pkg.fit_constraints import solve_trajectory, SUPPORT_HEAD_ARTICULATION_FIT_WEIGHT
    from exercise_motion_pkg.kinematic_policy import ANATOMY_FIT_MARGIN, PLAYBACK_FLOOR_LIMIT_METERS
    from exercise_motion_pkg.anatomy_constraints import SOCKET_ALIGNMENT_MAX_LATERAL_RATIO
    from exercise_motion_pkg.anatomy_constraints import collision_clearances, collision_specs, body_scale

    stationary = evidence['stationaryJoints']
    indices = [rig.names.index(n) for n in stationary]
    source_coordinates = rig.initial.copy()
    source_points = rig.decode(source_coordinates)
    head_reference = original if articulation_reference is None else articulation_reference
    from exercise_motion_pkg.fitting.anatomy.repair_residuals import repair_residuals, repair_residual_dependencies
    from exercise_motion_pkg.anatomy_constraints import span_rigidity_violations
    if anatomy_span_targets is None:
        anatomy_span_targets = {label: target for label, (_, target) in
                                span_rigidity_violations(original, rig.names).items()}
    count = len(original)
    from exercise_motion_pkg.fitting.anatomy.hinge_geometry import hinge_coordinates
    from exercise_motion_pkg.fitting.anatomy.hinge_geometry import source_hinge_reliability, reliable_knee_hinge_residuals
    from exercise_motion_pkg.fit_constraints import reliable_knee_hinge_dependencies
    hinge_reference = None
    if angular_reference is not None:
        parent, bend, sine = hinge_coordinates(angular_reference, rig.names)
        reliable = source_hinge_reliability(parent, bend, sine, fps)
        positions = (np.arange(count) if frame_positions is None else
                     np.asarray(frame_positions, dtype=int))
        hinge_reference = parent[positions], bend[positions], reliable[positions]
        hinge_basis = angular_reference[positions]

    def hinge_rows(candidate):
        return (reliable_knee_hinge_residuals(
                    candidate, rig.names, *hinge_reference, basis_points=hinge_basis)
                if hinge_reference is not None else np.empty((count, 0)))
    contact_active = np.zeros(source_points.shape[:2], dtype=bool) if pinned is None else pinned.copy()
    contact_active[:, indices] = True
    targets = source_points.copy() if contact_targets is None else contact_targets.copy()
    if contact_targets is None:
        targets[:, indices] = pose[indices]
    contact_indices = np.flatnonzero(np.any(contact_active, axis=0))
    from exercise_motion_pkg.equipment_constraints import grip_residual
    equipment = equipment or {}
    corrected_feet = {group['joints'][2] for group in evidence.get('soleContacts', [])}
    direction_children = [j for j in rig.order[1:] if rig.names[j] not in corrected_feet]
    direction_parents = [rig.parents[j] for j in direction_children]
    source_directions = source_points[:, direction_children]-source_points[:, direction_parents]
    # Start from observed articulation. Transporting a static calibration's
    # ancestor rotations through moving limbs can enter a different IK branch.
    placement_shift = (np.mean(pose[indices]-source_points[:, indices], axis=1)
                       if indices else np.zeros((count, 3)))
    rig.initial[:, :3] += placement_shift
    desired = source_points.copy()
    # Translate motion with its nearest supported ancestor. Other joints keep
    # their observed shape under a shared placement correction; independently
    # recentering each joint on a median calibration pose changes articulation.
    for joint in rig.order:
        ancestor = joint
        while ancestor >= 0 and ancestor not in indices:
            ancestor = rig.parents[ancestor]
        if ancestor >= 0:
            desired[:, joint] += pose[ancestor]-source_points[:, ancestor]
        else:
            desired[:, joint] += placement_shift
    desired[:, indices] = pose[indices]
    desired[contact_active] = targets[contact_active]
    scale = body_scale(original, rig.names)
    from exercise_motion_pkg.support_alignment import (alignment_features, alignment_constraint_errors, alignment_dependencies,
                                    policy_alignment_errors, policy_alignment_dependencies, POLICY_ALIGNMENT_FIT_WEIGHT)
    source_alignment = alignment_features(original if alignment_reference is None else alignment_reference, rig.names, evidence)
    def check_budget():
        from exercise_motion_pkg.infrastructure.fit_slots import fit_should_yield_for_priority
        if fit_should_yield_for_priority() or monotonic() > deadline:
            raise TimeoutError
    from exercise_motion_pkg.material_floor import MaterialFloorConstraint
    material_cursors = (np.arange(len(evidence['_materialReferencePoints']), dtype=float)
                        if frame_positions is not None and evidence.get('_floorMaterialContacts') else None)
    material = (MaterialFloorConstraint(rig, evidence, frame_positions=frame_positions, cursors=material_cursors,
                                       check_budget=check_budget)
                if evidence.get('_floorMaterialContacts') else None)
    from exercise_motion_pkg.shoe_floor import ShoeFloorConstraint
    shoe_payload = evidence.get('_materialShoePayload')
    shoes = (ShoeFloorConstraint(rig, shoe_payload, frame_positions=frame_positions,
                                context=evidence.get('_materialReferencePoints'), check_budget=check_budget)
             if shoe_payload else None)
    entry_shoe_floor = (np.minimum(shoes.heights(source_coordinates.ravel(), check=False),
                                  -PLAYBACK_FLOOR_LIMIT_METERS) if shoes is not None else None)
    from exercise_motion_pkg.fit_observations import SUPPORT_ARTICULATION_FIT_WEIGHT
    from exercise_motion_pkg.fit_constraints import support_articulation_guard_required
    foot_indices = [index for index, name in enumerate(rig.names) if name.endswith(('_ankle', '_foot'))]
    foot_contact_owned = bool(foot_indices and np.any(contact_active[:, foot_indices]))
    guard_reference = (angular_reference if frame_positions is None and angular_reference is not None
                       and len(angular_reference) == count
                       and support_articulation_guard_required(foot_contact_owned, evidence) else None)
    local_geometry = {**evidence, '_floorMaterialContacts': []} if material is not None else evidence
    best_coordinates = rig.initial.copy()
    best_cost = float('inf')
    safe_coordinates = source_coordinates.copy()
    safe_cost = float('inf')

    def local_residual(values):
        check_budget()
        coordinates = values.reshape(count, rig.width)
        candidate = rig.decode(coordinates)
        # Angles alone permit a different torso lean or limb direction with
        # identical flexion. Preserve the observed vectors; explicit support
        # and anatomical constraints still take priority over this soft target.
        direction_errors = candidate[:, direction_children]-candidate[:, direction_parents]-source_directions
        frame_errors = np.concatenate([
            (candidate-desired).reshape(count, -1),
            (20.*direction_errors).reshape(count, -1),
            (2000.*(candidate[:, contact_indices]-targets[:, contact_indices])
             *contact_active[:, contact_indices, None]).reshape(count, -1),
            2000.*grip_residual(candidate, rig.names, equipment),
            2000.*geometry_constraint_errors(
                candidate, rig.names, local_geometry, frame_positions=frame_positions,
                native_side_axes=_native_side_axes_for_coordinates(
                    rig, coordinates, local_geometry, frame_positions)),
            # Alignment was under-weighted vs plant/contact (10 vs 2000), so
            # support init planted feet by introducing ~12 mm spine lateral
            # offset and failed support_correction_introduced_torso_deformation.
            200.*alignment_constraint_errors(candidate, source_alignment, rig.names, evidence),
            POLICY_ALIGNMENT_FIT_WEIGHT*policy_alignment_errors(candidate, rig.names, canonical_execution),
            1000.*repair_residuals(
                candidate, rig.names, anatomy_span_targets, reference=head_reference)[0],
            hinge_rows(candidate),
            SUPPORT_HEAD_ARTICULATION_FIT_WEIGHT*_head_articulation_residual(
                candidate, head_reference, rig.names),
            1000.*np.minimum(collision_clearances(candidate, rig.names, scale)[0]-.003*scale, 0.),
            .0001*(coordinates-source_coordinates),
        ], axis=1).ravel()
        # Independent pose projections can choose different redundant spine
        # configurations in adjacent frames. Regularize the correction itself
        # before making it the reference for the final trajectory fit.
        correction_acceleration = np.diff(candidate-desired, n=2, axis=0)*(fps*.15)**2
        errors = np.r_[frame_errors, correction_acceleration.ravel()]
        return errors

    def residual(values):
        nonlocal best_coordinates, best_cost, safe_coordinates, safe_cost
        errors = local_residual(values)
        if material is not None:
            errors = np.r_[errors, 2000. * material.residual(values)]
        if shoes is not None:
            shoe_heights = shoes.heights(values)
            errors = np.r_[errors, 2000. * shoes.residual(values)]
        if guard_reference is not None:
            errors = np.r_[errors, SUPPORT_ARTICULATION_FIT_WEIGHT*_support_foot_p95_rows(
                rig, values.reshape(count, rig.width), guard_reference,
                getattr(rig, 'source_direction_authority', None))]
        cost = float(errors @ errors)
        if cost < best_cost:
            best_coordinates, best_cost = values.reshape(count, rig.width).copy(), cost
        if (shoes is not None and cost < safe_cost
                and np.all(shoe_heights >= entry_shoe_floor-1e-9)):
            safe_coordinates, safe_cost = values.reshape(count, rig.width).copy(), cost
        return errors

    contact_rows = [j*3+k for j in contact_indices for k in range(3)]
    grip_rows = (np.asarray([joint_dependencies(rig, equipment['endpointPair'])])
                 if equipment.get('handRelationship') == 'rigid_pair' and equipment.get('available')
                 else np.empty((0, rig.width)))
    collision_rows = [joint_dependencies(rig, [*a, *b]) for _, a, b, _, _ in collision_specs(rig.names)]
    direction_rows = np.repeat(np.asarray([joint_dependencies(rig, [rig.names[j], rig.names[parent]])
                                         for j, parent in zip(direction_children, direction_parents)]), 3, axis=0)
    frame_pattern = np.vstack([rig.dependencies, direction_rows, rig.dependencies[contact_rows], grip_rows,
        geometry_dependencies(rig, local_geometry), alignment_dependencies(rig, evidence),
        policy_alignment_dependencies(rig, canonical_execution), repair_residual_dependencies(
            rig, original, span_targets=anatomy_span_targets, reference=head_reference),
        (reliable_knee_hinge_dependencies(rig) if hinge_reference is not None else np.empty((0, rig.width))),
        _head_articulation_dependencies(rig, original), collision_rows, np.eye(rig.width)])
    pattern = kron(eye(count), csr_matrix(frame_pattern), format='csr')
    d2 = csr_matrix(abs(np.diff(np.eye(count), n=2, axis=0)))
    pattern = vstack([pattern, kron(d2, csr_matrix(rig.dependencies))], format='csr')
    solver_options = {}
    tails = [tail for tail in (material, shoes) if tail is not None]
    if tails or guard_reference is not None:
        tail_patterns = [csr_matrix(tail.shape) for tail in tails]
        if guard_reference is not None:
            tail_patterns.append(csr_matrix((4, rig.initial.size)))
        pattern = vstack([pattern, *tail_patterns], format='csr')
        def tail_jacobian(values):
            rows = [2000.*tail.jacobian(values) for tail in tails]
            if guard_reference is not None:
                rows.append(SUPPORT_ARTICULATION_FIT_WEIGHT*_support_foot_p95_rows(
                    rig, values.reshape(count, rig.width), guard_reference,
                    getattr(rig, 'source_direction_authority', None), jacobian=True))
            return vstack(rows, format='csr')
        tail_jacobian.row_count = (
            sum(int(tail.shape[0]) for tail in tails)
            + (4 if guard_reference is not None else 0))
        solver_options['tail_jacobian'] = tail_jacobian
        solver_options['local_residual'] = local_residual
    if pattern.shape != (residual(rig.initial.ravel()).size, rig.initial.size):
        raise ValueError('Support projection residual and dependency shapes differ')
    try:
        solved = solve_trajectory(residual, rig.initial.ravel(), pattern, max(1, int(max_evaluations)),
                                  **solver_options)
    except TimeoutError:
        # Preserve evaluated progress for the caller's independent support gates.
        rig.initial[:] = safe_coordinates if shoes is not None else best_coordinates
        if shoes is not None:
            calibration['shoeFloorNonRegressionGuard'] = True
        raise
    calibration['projectionEvaluations'] = solved.nfev
    calibration['projectionEvaluationBudget'] = int(max_evaluations)
    rig.initial[:] = solved.x.reshape(count, rig.width)
    rig.project_neck_attachment(maximum_lateral_ratio=SOCKET_ALIGNMENT_MAX_LATERAL_RATIO-ANATOMY_FIT_MARGIN)
    if shoes is not None and np.any(
            shoes.heights(rig.initial.ravel(), check=False) < entry_shoe_floor-1e-9):
        rig.initial[:] = safe_coordinates
        calibration['shoeFloorNonRegressionGuard'] = True
    return rig.decode(rig.initial)


def repair_supported_motion_anatomy(rig, observed, evidence, pose, calibration, deadline, *,
                                    pinned, contact_targets, fps=30., alignment_reference=None,
                                    articulation_reference=None, equipment=None, canonical_execution=None,
                                    angular_reference=None):
    """Polish failing anatomy frames while retaining the same coupled support constraints."""
    from copy import copy
    from time import monotonic
    from exercise_motion_pkg.fitting.anatomy.repair_residuals import repair_residuals
    from exercise_motion_pkg.anatomy_constraints import span_rigidity_violations
    reference = observed if articulation_reference is None else articulation_reference
    span_targets = {label: target for label, (_, target) in
                    span_rigidity_violations(observed, rig.names).items()}
    errors, labels = repair_residuals(observed, rig.names, span_targets, reference=reference)
    from exercise_motion_pkg.anatomy_constraints import hinge_direction_events
    hinge_events = (hinge_direction_events(observed, rig.names, angular_reference, fps=fps)
                    if angular_reference is not None else [])
    bad = np.union1d(np.flatnonzero(np.any(errors > 1e-6, axis=1)),
                     [event['frameIndex'] for event in hinge_events]).astype(int)
    active_labels = [labels[index] for index in np.flatnonzero(errors.max(axis=0) > 1e-6)]
    if (not hinge_events and active_labels == ['repair_head_articulation_distortion:head']
            and 'head' not in evidence.get('stationaryJoints', [])
            and not np.any(pinned[:, rig.names.index('head')])):
        # A free head leaf cannot move the support frame or its contacts.
        from exercise_motion_pkg.anatomical_repair import repair_rig_anatomy
        return repair_rig_anatomy(rig, observed, deadline=deadline, reference=reference)
    repaired = 0
    attempted = 0
    timed_out = 0
    working_evidence = candidate_material_evidence(observed.copy(), rig.names, evidence)
    for frame in bad:
        if monotonic() >= deadline:
            break
        local = copy(rig)
        local.initial = rig.initial[frame:frame + 1].copy()
        attempted += 1
        # These are actual indices in the retained source material tracks, not a new clock.
        try:
            initialize_supported_motion(
                local, observed[frame:frame + 1], working_evidence, pose, {}, deadline, fps=fps,
                alignment_reference=(None if alignment_reference is None else
                                     alignment_reference[frame:frame + 1]),
                pinned=pinned[frame:frame + 1], contact_targets=contact_targets[frame:frame + 1],
                equipment=equipment,
                articulation_reference=reference[frame:frame + 1],
                angular_reference=angular_reference,
                frame_positions=np.array([frame], dtype=float), anatomy_span_targets=span_targets,
                canonical_execution=canonical_execution)
        except TimeoutError:
            # An interrupted soft solve can trade valid anatomy for contact cost.
            timed_out += 1
            continue
        changed = not np.array_equal(rig.initial[frame], local.initial[0])
        rig.initial[frame] = local.initial[0]
        if working_evidence.get('_floorMaterialContacts'):
            working_evidence['_materialReferencePoints'][frame] = local.decode(local.initial)[0]
        repaired += int(changed)
    result = rig.decode(rig.initial)
    remaining, _ = repair_residuals(result, rig.names, span_targets, reference=reference)
    remaining_hinges = (hinge_direction_events(result, rig.names, angular_reference, fps=fps)
                        if angular_reference is not None else [])
    return result, {'strategy': 'coupled_supported_anatomy_projection',
                    'passed': not bool(np.any(remaining > 1e-6)) and not remaining_hinges,
                    'sourceHingeEvents': hinge_events, 'remainingHingeEvents': remaining_hinges,
                    'projectedFrameCount': repaired,
                    'attemptedFrameCount': attempted,
                    'timedOutFrameCount': timed_out,
                    'sourceViolations': [labels[i] for i in np.flatnonzero(errors.max(axis=0) > 1e-6)],
                    'remainingViolations': [labels[i] for i in np.flatnonzero(remaining.max(axis=0) > 1e-6)],
                    'maximumCorrectionMeters': float(np.linalg.norm(result-observed, axis=2).max())}
