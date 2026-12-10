from copy import deepcopy
import json
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

from exercise_motion_pkg.support_geometry import (
    declare_support_requirements, geometry_errors, validate_support_geometry,
)


def test_native_material_side_axis_uses_incoming_foot_bone_fk_rotation():
    from exercise_motion_pkg import controlled_motion as motion

    fixture = json.loads((Path(__file__).parent/'fixtures/sequence_stabilization_stance.json').read_text())
    names = list(fixture['joints'])
    pose = np.asarray([fixture['joints'][name] for name in names], dtype=float)
    rig = motion.FixedRig(np.asarray([pose]), names)
    ankle = names.index('left_ankle')
    foot = names.index('left_foot')
    assert foot in rig.slots
    source_axis = rig.global_rotations(rig.initial)[foot][0] @ np.array([1., 0., 0.])
    baseline = rig.material_side_axes(rig.initial, source_axis[None, :], 'left')
    twist = Rotation.from_rotvec([0., .6, 0.])

    # Twist the incoming foot-bone owner about its rest offset: all joint
    # points stay fixed, while the material surface frame changes.
    rolled = rig.initial.copy()
    slot = rig.slots[foot]
    local = Rotation.from_rotvec(rolled[0, slot:slot + 3])
    rolled[0, slot:slot + 3] = (local * twist).as_rotvec()
    np.testing.assert_allclose(rig.decode(rolled), rig.decode(rig.initial), atol=1e-10)
    current = rig.material_side_axes(rolled, source_axis[None, :], 'left')
    assert np.linalg.norm(current - baseline) > .1
    from exercise_motion_pkg.foot_geometry import shoe_vertices
    from exercise_motion_pkg.material_region_support import shoe_triangles
    native = json.loads((Path(__file__).parent/'fixtures/native_foot_geometry_v1.json').read_text())['reference']
    points = rig.decode(rig.initial)
    triangle = shoe_triangles()[12]
    barycentric = np.asarray([.2, .3, .5])
    def bound_material(axis):
        mesh = shoe_vertices(points[0, ankle], points[0, foot], axis[0], None, .5,
                             native_geometry=native['sides']['left'])
        return barycentric @ mesh[triangle]
    target = bound_material(baseline)
    assert np.linalg.norm(bound_material(current) - target) > .01

    # Counterrotate the ankle parent and foot child: FK foot matrix and all
    # points stay fixed, so material side must not follow the shin matrix.
    compensated = rig.initial.copy()
    ankle_slot = rig.slots[ankle]
    ankle_local = Rotation.from_rotvec(compensated[0, ankle_slot:ankle_slot + 3])
    compensated[0, ankle_slot:ankle_slot + 3] = (ankle_local * twist).as_rotvec()
    foot_slot = rig.slots[foot]
    foot_local = Rotation.from_rotvec(compensated[0, foot_slot:foot_slot + 3])
    compensated[0, foot_slot:foot_slot + 3] = (twist.inv() * foot_local).as_rotvec()
    np.testing.assert_allclose(rig.decode(compensated), rig.decode(rig.initial), atol=1e-10)
    actual_foot = rig.global_rotations(compensated)[foot]
    original_foot = rig.global_rotations(rig.initial)[foot]
    np.testing.assert_allclose(actual_foot, original_foot, atol=1e-10)
    unchanged = rig.material_side_axes(compensated, source_axis[None, :], 'left')
    np.testing.assert_allclose(unchanged, baseline, atol=1e-10)


def test_native_bilateral_side_axis_mirror_uses_axial_vector_parity():
    from exercise_motion_pkg.support_geometry import _native_foot_material_contact_residuals

    native = json.loads((Path(__file__).parent/'fixtures/native_foot_geometry_v1.json').read_text())['reference']
    names = ['left_hip', 'right_hip', 'left_ankle', 'left_foot',
             'right_ankle', 'right_foot']
    points = np.asarray([[[-.1, 1., 0.], [.1, 1., 0.], [-.1, 0., 0.],
                          [-.1, 0., 1.], [.1, 0., 0.], [.1, 0., 1.]]])
    tracks = {'version': 2}
    for side in ('left', 'right'):
        tracks[side] = {'active': [False], 'directions': [[0., 0., 1.]],
                        'sideAxes': [[-1., 0., 0.]], 'episodes': []}
    evidence = {'_nativeFootMaterialTracks': tracks,
                'nativeFootGeometry': native,
                '_nativeFootMirrorRequired': True}
    values, errors = _native_foot_material_contact_residuals(
        points, names, evidence)
    assert not errors
    assert values.shape == (1, 6)
    np.testing.assert_allclose(values, 0., atol=1e-12)


def test_supported_initializer_owns_native_free_shoe_floor_and_atomic_acceptance(monkeypatch):
    from time import monotonic
    from types import SimpleNamespace
    from exercise_motion_pkg import controlled_motion as c
    from exercise_motion_pkg.shoe_floor import ShoeFloorConstraint
    from exercise_motion_pkg.support_geometry import initialize_supported_motion
    fixture = json.loads((Path(__file__).parent/'fixtures/sequence_stabilization_stance.json').read_text())
    names = list(fixture['joints'])
    rig = c.FixedRig(np.tile([fixture['joints'][n] for n in names], (3, 1, 1)), names)
    points = rig.decode(rig.initial)
    payload = {'jointNames': names, 'frames': [{'joints': dict(zip(names, row.tolist()))} for row in points],
               'renderFloorY': -10., 'footRestPitchRadians': {}}
    shoes = ShoeFloorConstraint(rig, payload)
    payload['renderFloorY'] = float(shoes.heights(rig.initial.ravel()).min()-10.-.01)
    entry = rig.initial.copy()
    evidence = {'stationaryJoints': ['left_knee', 'right_knee'], '_materialShoePayload': payload}
    # Unknown contacts and absent pitch still require actual shoe clearance.
    def solve_bad(residual, initial, pattern, max_evaluations, **options):
        candidate = initial.reshape(entry.shape).copy()
        candidate[:, 1] -= .2
        assert np.any(residual(candidate.ravel())[-6:] < -1.)
        return SimpleNamespace(x=candidate.ravel(), nfev=1)
    monkeypatch.setattr(c, 'solve_trajectory', solve_bad)
    calibration = {}
    initialize_supported_motion(rig, points, evidence, points[0], calibration, monotonic()+10.)
    np.testing.assert_array_equal(rig.initial, entry)
    assert calibration['shoeFloorNonRegressionGuard']
    def solve_timeout(*args, **kwargs):
        solve_bad(*args, **kwargs)
        raise TimeoutError
    monkeypatch.setattr(c, 'solve_trajectory', solve_timeout)
    import pytest
    with pytest.raises(TimeoutError):
        initialize_supported_motion(rig, points, evidence, points[0], {}, monotonic()+10.)
    np.testing.assert_array_equal(rig.initial, entry)
    def solve_clear(residual, initial, pattern, max_evaluations, **options):
        candidate = initial.reshape(entry.shape).copy()
        candidate[:, 1] += .02
        assert np.all(residual(candidate.ravel())[-6:] == 0.)
        return SimpleNamespace(x=candidate.ravel(), nfev=1)
    monkeypatch.setattr(c, 'solve_trajectory', solve_clear)
    initialize_supported_motion(rig, points, evidence, points[0], {}, monotonic()+10.)
    np.testing.assert_allclose(rig.initial[:, 1], entry[:, 1]+.02)
    assert not payload['footRestPitchRadians'] and 'supportContacts' not in payload
    # A local frame is evaluated in its original global stored-frame context.
    from copy import copy
    local = copy(rig)
    local.initial = entry[1:2].copy()
    constraint = ShoeFloorConstraint(local, payload, frame_positions=np.array([1]), context=points)
    jacobian = constraint.jacobian(local.initial.ravel()).toarray()
    step = 1e-6
    plus, minus = local.initial.copy(), local.initial.copy()
    plus[:, 1] -= .2-step
    minus[:, 1] -= .2+step
    buried = local.initial.copy(); buried[:, 1] -= .2
    derivative = (constraint.residual(plus.ravel())-constraint.residual(minus.ravel()))/(2*step)
    np.testing.assert_allclose(constraint.jacobian(buried.ravel()).toarray()[:, 1], derivative, atol=1e-6)
    assert jacobian.shape == (6, local.width)
    local.initial = entry[:1].copy()
    local.initial[:, 1] -= .2
    context = points.copy(); context[:, :, 1] -= .2
    constraint = ShoeFloorConstraint(local, payload, frame_positions=np.array([0]), context=context)
    actual = constraint.jacobian(local.initial.ravel()).toarray()
    expected = np.empty_like(actual)
    for column in range(local.width):
        plus, minus = local.initial.ravel().copy(), local.initial.ravel().copy()
        plus[column] += step; minus[column] -= step
        expected[:, column] = (constraint.residual(plus)-constraint.residual(minus))/(2*step)
    np.testing.assert_allclose(actual, expected, atol=2e-6)
    assert np.any(np.abs(expected[2:]) > 1e-7), 'A first-frame shoe side must affect later native shoes'
    from exercise_motion_pkg.foot_geometry import shoe_orientation_context
    anchored_payload = {**payload, 'groundContactMode': 'continuous'}
    with shoe_orientation_context({'states': {'left': ['full_sole', 'unknown', 'full_sole'],
                                             'right': ['unknown']*3},
                                   'ground': np.ones(points.shape[:2], dtype=bool), 'planeGroups': []}):
        anchored = ShoeFloorConstraint(local, anchored_payload, frame_positions=np.array([0]), context=context)
        actual = anchored.jacobian(local.initial.ravel()).toarray()
        for column in range(local.width):
            plus, minus = local.initial.ravel().copy(), local.initial.ravel().copy()
            plus[column] += step; minus[column] -= step
            expected[:, column] = (anchored.residual(plus)-anchored.residual(minus))/(2*step)
        np.testing.assert_allclose(actual, expected, atol=2e-6)


def test_support_head_preservation_uses_body_relative_source_articulation():
    from exercise_motion_pkg.support_geometry import _head_articulation_residual
    names = ['left_hip', 'right_hip', 'pelvis', 'neck', 'head']
    source = np.array([[[-.2, 0., 0.], [.2, 0., 0.], [0., 0., 0.],
                        [0., 1., 0.], [0., 1.2, 0.]]])
    candidate = source.copy()
    angle = np.deg2rad(45.)
    candidate[:, -1] = [0., 1.+.2*np.cos(angle), .2*np.sin(angle)]
    assert np.isclose(_head_articulation_residual(candidate, source, names)[0, 0],
                      np.deg2rad(31.))
    rotation = Rotation.from_euler('xyz', [30., 20., 10.], degrees=True)
    rotated = rotation.apply(source.reshape(-1, 3)).reshape(source.shape) + 3.
    np.testing.assert_allclose(_head_articulation_residual(rotated, source, names), 0., atol=1e-8)


def test_supported_chain_range_keeps_immutable_source_angles():
    from exercise_motion_pkg.support_geometry import moving_support_articulations
    names = [f'{side}_{part}' for side in ('left', 'right') for part in ('hip', 'shoulder', 'elbow', 'wrist')]
    original = np.zeros((12, len(names), 3))
    corrected = original.copy()
    for values, excursion in ((original, 90.), (corrected, 45.)):
        theta = np.deg2rad(np.linspace(-40., -40.+excursion, 12))
        for side in ('left', 'right'):
            values[:, names.index(f'{side}_hip'), 1] = -1.
            values[:, names.index(f'{side}_elbow')] = np.c_[np.cos(theta), np.sin(theta), np.zeros(12)]
            values[:, names.index(f'{side}_wrist')] = values[:, names.index(f'{side}_elbow')] + [0., -.2, 0.]
    tracks = {label: track for label, _, track in moving_support_articulations(
        original, names, {'stationaryJoints': ['right_wrist']}, support_corrected_points=corrected)}
    assert np.isclose(np.rad2deg(np.ptp(tracks['left_shoulder'])), 90.)
    assert np.isclose(np.rad2deg(np.ptp(tracks['right_shoulder'])), 90.)
    # Placement/support endpoints do not redefine the source's angular excursion.
    paired = {label: track for label, _, track in moving_support_articulations(
        original, names, {}, support_corrected_points=corrected,
        constraint_endpoints=['left_wrist', 'right_wrist'])}
    assert np.isclose(np.rad2deg(np.ptp(paired['left_shoulder'])), 90.)
    # Grip equipment is not planted support: feet-only evidence must keep free-arm
    # source ROM even when a bar/dumbbell endpoint pair exists.
    feet_only = {label: track for label, _, track in moving_support_articulations(
        original, names, {'stationaryJoints': ['left_hip', 'right_hip']},
        support_corrected_points=corrected)}
    assert np.isclose(np.rad2deg(np.ptp(feet_only['left_shoulder'])), 90.)
    assert np.isclose(np.rad2deg(np.ptp(feet_only['right_shoulder'])), 90.)


def test_supported_reference_includes_partial_contacts_and_rigid_grip():
    from time import monotonic
    from exercise_motion_pkg.controlled_motion import FixedRig
    from exercise_motion_pkg.rig_playback import rig_contact_targets
    from exercise_motion_pkg.equipment_constraints import calibrated_grip_constraint, validate_grip
    from exercise_motion_pkg.support_geometry import calibrate_support_pose, initialize_supported_motion
    fixture = json.loads((Path(__file__).parent/'fixtures/sequence_stabilization_stance.json').read_text())
    names = list(fixture['joints'])
    points = np.tile([fixture['joints'][n] for n in names], (8, 1, 1))
    rig = FixedRig(points, names)
    points = rig.decode(rig.initial)
    feet = ['left_foot', 'right_foot']
    floor = float(points[0, names.index('left_foot'), 1])-.02
    evidence = {'required': True, 'status': 'confirmed', 'stationaryJoints': feet,
                'coplanarGroups': [{'joints': feet, 'normal': [0., 1., 0.], 'planeOffsetMeters': floor}]}
    pose, calibration = calibrate_support_pose(rig, points, evidence)
    assert pose is not None
    pinned = np.zeros(points.shape[:2], dtype=bool)
    pinned[:, [names.index(n) for n in feet]] = True
    pinned[2:6, names.index('right_ankle')] = True
    targets, _ = rig_contact_targets(points, names, pinned, rig.offsets,
                                     stationary_positions={n: pose[names.index(n)] for n in feet})
    grip = calibrated_grip_constraint({'equipmentConstraints': {'handRelationship': 'rigid_pair'}}, points, names)
    grip['distanceMeters'] *= .95
    result = initialize_supported_motion(rig, points, evidence, pose, calibration, monotonic()+30,
                                         pinned=pinned, contact_targets=targets, equipment=grip)
    assert np.max(np.linalg.norm((result-targets)[pinned], axis=-1)) < .0005
    assert validate_grip(result, names, grip)['passed']


def test_supported_reference_projection_preserves_fit_evidence_and_candidate_axes(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion
    import exercise_motion_pkg.support_geometry as geometry
    import exercise_motion_pkg.support_alignment as alignment
    import exercise_motion_pkg.equipment_constraints as equipment_constraints

    evidence = {'required': True, 'status': 'verified',
                '_nativeFootMaterialTracks': {'version': 2}}
    axes = {'left': np.array([[0., 0., 1.]])}
    observed = {}

    def validate(payload, points, names, *, evidence_override=None, native_side_axes=None):
        observed.update(evidence=evidence_override, axes=native_side_axes)
        return {'passed': True, 'required': True}

    monkeypatch.setattr(geometry, 'validate_support_geometry', validate, raising=False)
    monkeypatch.setattr(motion, 'support_reference_anatomy_metrics',
                        lambda *args: {'passed': True})
    monkeypatch.setattr(alignment, 'validate_alignment',
                        lambda *args: {'passed': True})
    monkeypatch.setattr(equipment_constraints, 'validate_grip',
                        lambda *args: {'passed': True})
    points = np.zeros((1, 1, 3))
    result = motion.supported_reference_projection_metrics(
        points, payload={}, names=['pelvis'], alignment_reference=points,
        anatomy_reference=points, body_support=evidence, equipment={},
        pinned=np.zeros((1, 1), dtype=bool), contact_targets=points,
        native_side_axes=axes)

    assert result['passed']
    assert observed['evidence'] is evidence
    assert observed['axes'] is axes
    assert evidence['_nativeFootMaterialTracks']['version'] == 2


def _inferred_geometry_case():
    from exercise_motion_pkg.support_geometry import (
        inferred_support_candidate_identity, inferred_support_source_identity,
        _VerifiedInferredSupportAudit, _SOURCE_AUDIT_SEAL,
    )

    names = ['pelvis', 'left_hand']
    points = np.asarray([
        [[0., .5, 0.], [-.1, 0., 0.]],
        [[0., .5, 0.], [.1, 0., 0.]],
    ])
    payload = {'sourcePoseCameraReference': {'sourceTimelineMapping': {
        'verified': True, 'selectedSegmentSha256': 'a' * 64,
        'selectedFrameClockReceiptSha256': 'b' * 64,
    }}}
    identity = inferred_support_candidate_identity(payload, points, names)
    hypothesis = {
        'schemaVersion': 1,
        'kind': 'inferred_support_geometry_hypothesis',
        'status': 'authorized_inference',
        'identity': identity,
        'surfaces': [{
            'surfaceId': 'bench-top',
            'bodyRegion': {'name': 'hand', 'side': 'left'},
            'sourceSurface': 'bench',
            'normal': [0., 1., 0.],
            'planeOffsetMeters': 0.,
            'polygonMeters': [[-.5, 0., -.3], [.5, 0., -.3],
                              [.5, 0., .3], [-.5, 0., .3]],
            'contactPoints': [{'jointName': 'left_hand',
                               'activeFrameIndices': [0, 1]}],
            'clearanceJointNames': ['pelvis'],
        }],
    }
    audit = _VerifiedInferredSupportAudit(
        inferred_support_source_identity(payload), [], _SOURCE_AUDIT_SEAL,
        allowed_requirements={('hand', 'left', 'bench')})
    return payload, points, names, identity, hypothesis, audit


def test_inferred_support_geometry_rejects_serializable_source_audit():
    from exercise_motion_pkg.support_geometry import verify_inferred_support_geometry

    payload, points, names, identity, hypothesis, audit = _inferred_geometry_case()
    result = verify_inferred_support_geometry(
        payload, points, names, hypothesis, candidate_identity=identity,
        source_audit={'status': 'verified', 'identity': identity, 'contradictions': []})

    assert not result['passed']
    assert 'source contradiction audit is missing or mismatched' in result['rejectionReasons']
    assert result['sourceApproval'] is False


def test_inferred_body_support_playback_binds_stored_and_dense_candidates(monkeypatch):
    from exercise_motion_pkg import support_geometry as support

    payload, points, names, _, hypothesis, _ = _inferred_geometry_case()
    payload['jointNames'] = names
    payload['frames'] = [{'timeSec': float(i)} for i in range(len(points))]
    audit = support._VerifiedInferredSupportAudit(
        support.inferred_support_source_identity(payload), [], support._SOURCE_AUDIT_SEAL,
        allowed_requirements={('hand', 'left', 'bench')},
        phase_clock=(('cycle', 0, 0, 1),))
    hypothesis['identity'] = support.inferred_support_candidate_identity(payload, points, names)
    hypothesis['surfaces'][0]['activationWeights'] = [1., 1.]
    payload['inferredBodySupportGeometry'] = hypothesis
    monkeypatch.setattr(support, 'audit_inferred_support_source', lambda *args, **kwargs: audit)
    cursors = [0., .5, 1.]
    dense = np.stack((points[0], (points[0] + points[1]) / 2., points[1]))

    def verify(sampled):
        return support.validate_inferred_body_support_playback(
            payload, points, sampled, names, cursors)

    result = verify(dense)
    assert result['passed'] and result['sourceApproval'] is False
    assert result['stored']['passed'] and result['densePlayback']['passed']
    floating = dense.copy()
    floating[1, names.index('left_hand'), 1] = .02
    assert not verify(floating)['passed']
    hypothesis['surfaces'][0]['activationWeights'] = [.5, .5]
    assert not verify(dense)['passed']
    hypothesis['surfaces'][0]['activationWeights'] = [1., 1.]
    hypothesis['identity']['candidateSha256'] = '0' * 64
    assert not verify(dense)['passed']


def test_inferred_readiness_requires_candidate_bound_real_sampler_proof(monkeypatch):
    from exercise_motion_pkg import support_geometry as support, rig_playback

    payload, points, names, _, hypothesis, _ = _inferred_geometry_case()
    payload['jointNames'] = names
    payload['frames'] = [{'timeSec': float(i), 'joints': dict(zip(names, row.tolist()))}
                         for i, row in enumerate(points)]
    payload['sourceFootSupportEvidence'] = {'bodySurfaceContactEvidence': {'reviews': [{
        'status': 'unresolved', 'record': {},
        'requirement': {'disposition': 'required', 'region': 'hand', 'side': 'left', 'surface': 'bench'}}]}}
    audit = support._VerifiedInferredSupportAudit(
        support.inferred_support_source_identity(payload), [], support._SOURCE_AUDIT_SEAL,
        allowed_requirements={('hand', 'left', 'bench')},
        phase_clock=(('cycle', 0, 0, 1),))
    hypothesis['identity'] = support.inferred_support_candidate_identity(payload, points, names)
    hypothesis['surfaces'][0]['activationWeights'] = [1., 1.]
    payload['inferredBodySupportGeometry'] = hypothesis
    cursors = [0., .25, .5, .75, 1.]
    dense = np.stack([(1. - cursor) * points[0] + cursor * points[1] for cursor in cursors])
    monkeypatch.setattr(support, 'audit_inferred_support_source', lambda *args, **kwargs: audit)
    monkeypatch.setattr(rig_playback, '_native_sampling_rig', lambda value: {})
    monkeypatch.setattr(rig_playback, 'sample_rig',
                        lambda rig, positions, **kwargs: points if len(positions) == 2 else dense)
    monkeypatch.setattr(support, '_body_surface_contact_records',
                        lambda *args: ([], ['body_surface_contact_source_review_unresolved']))
    assert not support.support_contact_readiness(payload)['passed']
    assert not support.support_contact_readiness(payload, _inferred_proof={'passed': True})['passed']
    proof, evidence = support._inferred_playback_proof(payload, points, dense, names, cursors)
    assert evidence['passed'] and evidence['sourceApproval'] is False
    assert support.support_contact_readiness(payload, _inferred_proof=proof)['passed']
    assert support._inferred_playback_proof(payload, points, dense[::2], names,
                                           cursors[::2])[0] is None
    monkeypatch.setattr(support, '_validated_structured_definition_support', lambda value: {
        'required': [{'region': 'foot', 'side': 'left', 'contactMode': 'stationary'}],
        'bilateralExecution': {}})
    assert not support.support_contact_readiness(payload, _inferred_proof=proof)['passed']
    monkeypatch.setattr(support, '_validated_structured_definition_support', lambda value: None)
    from exercise_motion_pkg import contact_constraints
    monkeypatch.setattr(contact_constraints, 'source_support_mapping_unresolved', lambda value: True)
    assert not support.support_contact_readiness(payload, _inferred_proof=proof)['passed']
    monkeypatch.setattr(contact_constraints, 'source_support_mapping_unresolved', lambda value: False)
    monkeypatch.setattr(support, '_body_surface_contact_records',
                        lambda *args: ([], ['body_surface_contact_source_video_mapping_mismatch']))
    assert not support.support_contact_readiness(payload, _inferred_proof=proof)['passed']
    monkeypatch.setattr(support, '_body_surface_contact_records',
                        lambda *args: ([], ['body_surface_contact_source_review_unresolved']))
    from exercise_motion_pkg import body_support_observation
    monkeypatch.setattr(body_support_observation, 'materialize_stationary_sole_support', lambda value: {})
    monkeypatch.setattr(support, 'support_evidence', lambda *args, **kwargs: {
        '_bodySurfaceContactErrors': ['body_surface_contact_source_review_unresolved'],
        '_bodySurfaceOnlyRequired': True})
    monkeypatch.setattr(support, '_body_surface_contact_validation', lambda *args, **kwargs: {
        'required': True, 'passed': False,
        'rejectionReasons': ['body_surface_contact_evidence_unresolved',
                             'body_surface_contact_geometry_mismatch'],
        'evidenceErrors': ['body_surface_contact_source_review_unresolved']})
    assert not support._validate_skeletal_support_geometry(payload, points, names)['passed']
    accepted = support._validate_skeletal_support_geometry(payload, points, names, _inferred_proof=proof)
    assert accepted['passed'] and accepted['sourceApproval'] is False
    # A verified inferred surface must not erase the independent status of
    # observed skeletal contacts, nor certify an unresolved contact.
    monkeypatch.setattr(body_support_observation, 'materialize_stationary_sole_support',
                        lambda value: {'bodySupport': {'status': 'confirmed'}})
    monkeypatch.setattr(support, 'support_evidence', lambda *args, **kwargs: {
        'required': True, 'status': 'unknown', 'stationaryJoints': ['pelvis'],
        '_bodySurfaceGenericRequired': True,
        '_bodySurfaceContactErrors': ['body_surface_contact_source_review_unresolved']})
    mixed = support._validate_skeletal_support_geometry(payload, points, names, _inferred_proof=proof)
    assert mixed['passed'], mixed
    assert mixed['bodySurfaceContactGeometry']['sourceApproval'] is False
    unresolved = support._validate_skeletal_support_geometry(
        payload, points, names, _inferred_proof=proof, evidence_override={'status': 'unknown'})
    assert not unresolved['passed']
    assert not support._validate_skeletal_support_geometry(
        payload, points, names, _inferred_proof={'passed': True})['passed']
    source_evidence = payload['sourceFootSupportEvidence']
    payload['sourceFootSupportEvidence'] = {'tampered': True}
    assert not support.support_contact_readiness(payload, _inferred_proof=proof)['passed']
    payload['sourceFootSupportEvidence'] = source_evidence
    reviews = source_evidence['bodySurfaceContactEvidence']['reviews']
    reviews.append({'status': 'observed', 'record': {}, 'requirement': {
        'disposition': 'required', 'region': 'hand', 'side': 'left', 'surface': 'bench'}})
    mixed_audit = support._VerifiedInferredSupportAudit(
        support.inferred_support_source_identity(payload), [], support._SOURCE_AUDIT_SEAL,
        allowed_requirements={('hand', 'left', 'bench')},
        phase_clock=(('cycle', 0, 0, 1),))
    monkeypatch.setattr(support, 'audit_inferred_support_source', lambda *args, **kwargs: mixed_audit)
    mixed_proof, _ = support._inferred_playback_proof(payload, points, dense, names, cursors)
    assert mixed_proof is not None
    assert not support.support_contact_readiness(payload, _inferred_proof=mixed_proof)['passed']
    reviews.pop()
    monkeypatch.setattr(support, 'audit_inferred_support_source', lambda *args, **kwargs: audit)
    hypothesis['surfaces'][0]['activationWeights'] = [.5, .5]
    assert not support.support_contact_readiness(payload, _inferred_proof=proof)['passed']
    assert support._inferred_playback_proof(payload, points, dense, names, cursors)[0] is None
    hypothesis['surfaces'][0]['activationWeights'] = [1., 1.]
    floating = dense.copy()
    floating[1, names.index('left_hand'), 1] = .02
    assert support._inferred_playback_proof(payload, points, floating, names, cursors)[0] is None


def test_inferred_geometry_rejects_diffuse_or_unbound_serialized_timing():
    from exercise_motion_pkg.support_geometry import (
        _SOURCE_AUDIT_SEAL, _VerifiedInferredSupportAudit,
        inferred_support_candidate_identity, inferred_support_source_identity,
        verify_inferred_support_geometry,
    )

    payload, points, names, _, hypothesis, _ = _inferred_geometry_case()
    payload['frames'] = [{'sourceFrameIndex': i, 'sourceTimeSec': i / 30.}
                         for i in range(len(points))]
    identity = inferred_support_candidate_identity(payload, points, names)
    hypothesis['identity'] = identity
    audit = _VerifiedInferredSupportAudit(
        inferred_support_source_identity(payload), [], _SOURCE_AUDIT_SEAL,
        allowed_requirements={('hand', 'left', 'bench')},
        phase_clock=(('low', 0, 0, 1),))
    surface = hypothesis['surfaces'][0]

    def verify(weights):
        surface['activationWeights'] = weights
        return verify_inferred_support_geometry(
            payload, points, names, hypothesis, candidate_identity=identity,
            source_audit=audit)

    assert verify([1., 1.])['passed']
    assert verify([1., 1.])['sourceApproval'] is False
    diffuse = verify([.5, .5])
    assert not diffuse['passed']
    assert 'serialized inferred support timing must be binary' in diffuse['rejectionReasons']
    mismatch = verify([1., 0.])
    assert not mismatch['passed']
    assert 'serialized support timing and contact frames differ' in mismatch['rejectionReasons']
    surface['contactPoints'][0]['activeFrameIndices'] = [0]
    assert verify([1., 0.])['passed']
    surface['contactPoints'][0]['activeFrameIndices'] = []
    empty = verify([0., 0.])
    assert not empty['passed']
    assert 'serialized inferred support coverage is insufficient' in empty['rejectionReasons']


def test_inferred_support_coverage_owns_only_verified_cycle_and_source():
    import pytest
    from exercise_motion_pkg.support_geometry import (
        _SOURCE_AUDIT_SEAL, _VerifiedInferredSupportAudit,
        inferred_support_coverage_margin, inferred_support_fit_contract,
        inferred_support_source_identity,
    )

    payload, _, _, _, _, _ = _inferred_geometry_case()
    payload['frames'] = [{'sourceFrameIndex': i, 'sourceTimeSec': i / 30.}
                         for i in range(5)]
    audit = _VerifiedInferredSupportAudit(
        inferred_support_source_identity(payload), [], _SOURCE_AUDIT_SEAL,
        allowed_requirements={('hand', 'left', 'bench')},
        phase_clock=(('low', 1, 2, 3),))
    contract = inferred_support_fit_contract(
        payload, source_audit=audit, requirement=('hand', 'left', 'bench'))
    weights = np.zeros(5)
    margin, jacobian = inferred_support_coverage_margin(
        payload, weights, source_audit=audit, fit_contract=contract)
    assert margin == -1.
    np.testing.assert_array_equal(jacobian, [0., 1., 1., 1., 0.])
    for index in range(5):
        trial = weights.copy()
        trial[index] = 1e-5
        changed, _ = inferred_support_coverage_margin(
            payload, trial, source_audit=audit, fit_contract=contract)
        assert (changed - margin) / 1e-5 == pytest.approx(jacobian[index], abs=1e-9)
    altered = deepcopy(payload)
    altered['frames'][1]['sourceTimeSec'] += .01
    with pytest.raises(ValueError, match='source authority'):
        inferred_support_coverage_margin(
            altered, weights, source_audit=audit, fit_contract=contract)
    contradicted = _VerifiedInferredSupportAudit(
        inferred_support_source_identity(payload), [{'surfaceId': 'bench'}], _SOURCE_AUDIT_SEAL,
        allowed_requirements={('hand', 'left', 'bench')},
        phase_clock=(('low', 1, 2, 3),))
    with pytest.raises(ValueError, match='source authority'):
        inferred_support_fit_contract(
            payload, source_audit=contradicted, requirement=('hand', 'left', 'bench'))


def test_inferred_support_phase_clock_rejects_wrong_fit_exposure():
    import pytest
    from exercise_motion_pkg.support_geometry import _verified_phase_fit_clock

    clock = {'frames': [
        {'outputFrameIndex': i, 'sourceFrameIndex': i + 10, 'sourceTimeSec': 5. + i * .1}
        for i in range(3)],
        'outputPtsVerification': {'timestampsSec': [.033, .133, .233], 'timeBaseSec': .001}}
    pose = {'frames': [{'sourceTimeSec': i * .1} for i in range(3)]}
    phase = {'passed': True, 'sampleFrameIndices': [0, 1, 2],
             'phaseEvidenceCoverage': {'sourceSampleTimesSec': [0., .1, .2]},
             'majorPhaseRuns': [{'phase': 'low', 'startFrameIndex': 0,
                                 'extremumFrameIndex': 1, 'endFrameIndex': 2}]}
    payload = {'frames': [{'sourceFrameIndex': i + 10, 'sourceTimeSec': 5. + i * .1}
                          for i in range(3)]}
    assert _verified_phase_fit_clock(payload, phase, pose, clock) == (('low', 0, 1, 2),)
    payload['frames'][1]['sourceTimeSec'] += .1
    with pytest.raises(ValueError, match='not bound to the fit source clock'):
        _verified_phase_fit_clock(payload, phase, pose, clock)


def test_inferred_support_subframe_timing_matches_binary_playback_and_derivative():
    import pytest
    from exercise_motion_pkg.coupled_support_state import sampled_support_activation
    from exercise_motion_pkg.support_geometry import _inferred_surface_sample_indices

    cursors = np.arange(6) / 2.
    weights = np.array([.2, .7, .4])
    values, jacobian = sampled_support_activation(weights, cursors, cyclic=True)
    np.testing.assert_allclose(values, [.2, .14, .7, .28, .4, .08])
    for column in range(len(weights)):
        plus, minus = weights.copy(), weights.copy()
        plus[column] += 1e-6
        minus[column] -= 1e-6
        derivative = (sampled_support_activation(plus, cursors, cyclic=True)[0]
                      - sampled_support_activation(minus, cursors, cyclic=True)[0]) / 2e-6
        np.testing.assert_allclose(jacobian.toarray()[:, column], derivative, atol=1e-10)
    binary, _ = sampled_support_activation(np.array([1., 1., 0.]), cursors, cyclic=True)
    np.testing.assert_array_equal(binary, [1., 1., 1., 0., 0., 0.])
    payload = {'frames': [{}, {}, {}], 'loop': {'enabled': True}}
    assert np.flatnonzero(binary).tolist() == _inferred_surface_sample_indices(
        [0, 1], payload, len(cursors), cursors)
    with pytest.raises(ValueError, match='clock or weights'):
        sampled_support_activation(weights, np.array([3.]), cyclic=True)


def test_inferred_support_audit_binds_real_retained_hip_and_rejects_tampering(tmp_path):
    import pytest
    from exercise_motion_pkg.support_geometry import audit_inferred_support_source

    receipt = (Path(__file__).parents[1] / '.scratch/hip-complete-cycle/normal-selector/'
               'barbell-hip-thrust-001-5s8sapgu-lk/fit-0e7dda-f19b4821f44a-997ea0.json')
    if not receipt.is_file():
        pytest.skip('retained hip fit receipt is not available')
    payload = json.loads(receipt.read_text(encoding='utf-8'))['payload']
    names = payload['jointNames']
    points = np.asarray([[frame['joints'][name] for name in names]
                         for frame in payload['frames']])
    mapping = payload['sourcePoseCameraReference']['sourceTimelineMapping']

    def run(candidate, video):
        return audit_inferred_support_source(
            candidate, points, names, exercise_motion_contract=candidate['exerciseMotionContract'],
            source_foot_support_evidence=candidate['sourceFootSupportEvidence'],
            source_pose=candidate['sourcePoseReference'], selected_video_path=video)

    audit = run(payload, mapping['selectedSegmentPath'])
    assert audit.status == 'verified'
    assert audit.contradictions == []
    assert audit.allowed_requirements == {('upper_back', 'center', 'bench')}
    assert audit.phase_clock == (('high', 0, 0, 4), ('low', 12, 28, 48),
                                 ('high', 64, 72, 72))
    from exercise_motion_pkg.support_geometry import (
        inferred_support_coverage_margin, inferred_support_fit_contract,
    )
    fit_contract = inferred_support_fit_contract(
        payload, source_audit=audit, requirement=('upper_back', 'center', 'bench'))
    assert fit_contract['sourceApproval'] is False
    assert fit_contract['cycleFrameRange'] == [0, 72]
    assert fit_contract['phaseClock'] == [list(phase) for phase in audit.phase_clock]
    assert fit_contract['coverageProvenance'] == 'inferred_discrete_required_support_prior'
    from exercise_motion_pkg.coupled_support_state import CoupledSupportState
    from exercise_motion_pkg.controlled_motion import FixedRig
    rig = FixedRig(points, names)
    layout = CoupledSupportState(payload, source_audit=audit, fit_contract=fit_contract,
                                 coordinate_width=rig.width)
    tampered_layout_contract = deepcopy(fit_contract)
    tampered_layout_contract['sourceIdentity']['selectedSegmentSha256'] = '0' * 64
    with pytest.raises(ValueError, match='fit contract does not match'):
        CoupledSupportState(payload, source_audit=audit, fit_contract=tampered_layout_contract,
                            coordinate_width=rig.width)
    exposed_contract = layout.contract
    exposed_contract['activationBounds'][1] = 2.
    assert layout.bounds()[1][layout.timing_start] == 1.
    coordinates = rig.initial.copy()
    surface = {'center': [.2, .4, -.1], 'normal': [0., 1., 0.],
               'axisU': [1., 0., 0.], 'halfExtents': [.35, .2]}
    vector = layout.pack(coordinates, surface, np.zeros(len(points)))
    restored_coordinates, restored_surface, restored_weights = layout.unpack(vector)
    np.testing.assert_array_equal(restored_coordinates, coordinates)
    for key in surface:
        np.testing.assert_allclose(restored_surface[key], surface[key], atol=1e-12)
    np.testing.assert_array_equal(restored_weights, np.zeros(len(points)))
    with pytest.raises(ValueError, match='dimensions'):
        layout.unpack(vector[:-1])
    invalid = vector.copy()
    invalid[layout.timing_start] = 1.01
    with pytest.raises(ValueError, match='bounds'):
        layout.unpack(invalid)
    invalid = vector.copy()
    invalid[layout.pose_size + 6] = .01
    with pytest.raises(ValueError, match='bounds'):
        layout.unpack(invalid)
    from exercise_motion_pkg.render_geometry import native_torso_material_binding
    from exercise_motion_pkg.support_geometry import inferred_finite_body_support_residuals
    torso_binding = layout.source_torso_binding
    candidate_binding = native_torso_material_binding(points, names)
    assert not np.allclose(candidate_binding['thighLengths'], torso_binding['thighLengths'],
                           rtol=0., atol=1e-8)
    with pytest.raises(ValueError, match='source-bound native torso binding'):
        layout.support_jacobian_sparsity(rig=rig, torso_binding=candidate_binding)
    pattern = layout.support_jacobian_sparsity(rig=rig, torso_binding=torso_binding)
    with pytest.raises(ValueError, match='complete fixed torso binding'):
        layout.support_jacobian_sparsity(rig=rig, torso_binding={})
    with pytest.raises(ValueError, match='complete fixed torso binding'):
        layout.support_jacobian_sparsity(
            rig=rig, torso_binding={**torso_binding, 'upperArmLengths': [float('nan'), 1.]})
    values = layout.pack(coordinates, surface, np.full(len(points), .001))

    def support_rows(state_values):
        pose, patch, activation = layout.unpack(state_values)
        geometry = inferred_finite_body_support_residuals(
            rig.decode(pose), names, surface=patch, activation_weights=activation,
            torso_binding=torso_binding)
        margin, _ = inferred_support_coverage_margin(
            payload, activation, source_audit=audit, fit_contract=fit_contract)
        return np.r_[geometry.ravel(), max(-margin, 0.)]

    columns = (28 * rig.width + rig.slots[names.index('pelvis')],
               35 * rig.width + rig.slots[names.index('pelvis')],
               layout.pose_size + 1, layout.pose_size + 3, layout.timing_start + 28)
    np.testing.assert_allclose(layout.support_residual(
        values, payload=payload, source_audit=audit, rig=rig, torso_binding=torso_binding),
        support_rows(values), atol=1e-12)
    sparse_jacobian = layout.support_jacobian(
        values, payload=payload, source_audit=audit, rig=rig,
        torso_binding=torso_binding, columns=columns).toarray()
    for output_column, column in enumerate(columns):
        plus, minus = values.copy(), values.copy()
        plus[column] += 1e-5
        minus[column] -= 1e-5
        derivative = (support_rows(plus) - support_rows(minus)) / 2e-5
        allowed = pattern.getcol(column).toarray().ravel().astype(bool)
        assert np.any(np.abs(derivative) > 1e-8)
        assert np.all(np.abs(derivative[~allowed]) < 1e-8)
        np.testing.assert_allclose(sparse_jacobian[:, output_column], derivative,
                                   atol=1e-7, rtol=2e-3)
    all_off = layout.pack(coordinates, surface, np.zeros(len(points)))
    all_off_rows = layout.support_residual(
        all_off, payload=payload, source_audit=audit, rig=rig, torso_binding=torso_binding)
    assert all_off_rows[-1] == pytest.approx(1.)
    active = np.zeros(len(points))
    active[28] = 1.
    active_rows = layout.support_residual(
        layout.pack(coordinates, surface, active), payload=payload,
        source_audit=audit, rig=rig, torso_binding=torso_binding)
    assert active_rows[-1] == pytest.approx(0.)
    state = layout.pack(coordinates, surface, active)
    hypothesis, verification = layout.serialize_hypothesis(
        state, payload=payload, source_audit=audit, rig=rig)
    assert hypothesis['surfaces'][0]['activationWeights'] == active.tolist()
    assert verification['sourceApproval'] is False
    changed_coordinates = coordinates.copy()
    changed_coordinates[:, 0] += .01
    changed_state = layout.replace_coordinates(state, changed_coordinates)
    np.testing.assert_array_equal(changed_state[layout.pose_size:], state[layout.pose_size:])
    changed_hypothesis, _ = layout.serialize_hypothesis(
        changed_state, payload=payload, source_audit=audit, rig=rig)
    assert changed_hypothesis['identity'] != hypothesis['identity']
    assert changed_hypothesis['surfaces'] == hypothesis['surfaces']
    assert np.array_equal(layout.replace_coordinates(changed_state, coordinates), state)
    with pytest.raises(ValueError, match='timing must be binary'):
        layout.serialize_hypothesis(values, payload=payload, source_audit=audit, rig=rig)
    # This retained rig is diagnostic-only; it supplies sampler behavior,
    # not observed support or an accepted movement.
    diagnostic_path = (Path(__file__).parents[1] / '.scratch/hip-complete-cycle/'
                       'inferred-bench-sensitivity/candidate-native-probe.json')
    if diagnostic_path.is_file():
        import hashlib
        from exercise_motion_pkg.coupled_support_state import sampled_support_activation
        from exercise_motion_pkg.render_geometry import material_body_axes
        from exercise_motion_pkg.rig_playback import _native_sampling_rig, sample_rig

        raw = diagnostic_path.read_bytes()
        assert hashlib.sha256(raw).hexdigest() == (
            '830d3eab8e67ae4d83e3d1f27e9d4bb438ecfc4fd2752af2ba88a79810ebd379')
        diagnostic = json.loads(raw)
        assert diagnostic['jointNames'] == names
        np.testing.assert_allclose(diagnostic['fixedRig']['offsets'], rig.offsets)
        sampling_rig = _native_sampling_rig(diagnostic)
        dense_coordinates = np.asarray(sampling_rig['coordinates'], dtype=float)
        dense_values = layout.pack(dense_coordinates, surface, np.full(len(points), .001))
        cursors = np.arange(len(points) * 4) / 4.

        def playback_sampler(q, positions, *, wrap):
            return sample_rig({**sampling_rig, 'coordinates': q}, positions, wrap=wrap)

        sampled = playback_sampler(dense_coordinates, cursors, wrap=True)
        dense_axes = material_body_axes(sampled, names)
        key_points = playback_sampler(dense_coordinates, np.arange(len(points)), wrap=True)
        key_axes = material_body_axes(key_points, names)
        assert np.max(np.abs(dense_axes[::4] - key_axes)) > 1e-4
        dense_activation, activation_jacobian = sampled_support_activation(
            np.full(len(points), .001), cursors, cyclic=True)
        expected_dense = inferred_finite_body_support_residuals(
            sampled, names, surface=surface, activation_weights=dense_activation,
            torso_binding=torso_binding, body_axes=dense_axes)
        actual_dense = layout.dense_support_residual(
            dense_values, payload=payload, source_audit=audit, rig=rig,
            torso_binding=torso_binding, cursors=cursors, cyclic=True,
            playback_sampler=playback_sampler)
        np.testing.assert_allclose(actual_dense[:-1], expected_dense.ravel(), atol=1e-10)
        unit_dense = inferred_finite_body_support_residuals(
            sampled, names, surface=surface, activation_weights=np.ones(len(cursors)),
            torso_binding=torso_binding, body_axes=dense_axes)
        expected_timing = np.zeros_like(unit_dense)
        expected_timing[:, 1:] = (unit_dense[:, 1:]
                                  * activation_jacobian[:, 28].toarray())
        timing_samples = []

        def counted_playback_sampler(q, positions, *, wrap):
            timing_samples.append(1)
            return playback_sampler(q, positions, wrap=wrap)

        derivative = layout.dense_support_jacobian(
            dense_values, payload=payload, source_audit=audit, rig=rig,
            torso_binding=torso_binding, cursors=cursors, cyclic=True,
            playback_sampler=counted_playback_sampler, columns=[layout.timing_start + 28])
        assert len(timing_samples) == 2  # base evaluation and shared unit-activation rows
        np.testing.assert_allclose(derivative.toarray()[:, 0],
                                   np.r_[expected_timing.ravel(), -1.],
                                   atol=1e-8, rtol=1e-5)
        probe_columns = [28 * rig.width + rig.slots[names.index('pelvis')],
                         layout.pose_size + 1]
        dense_jacobian = layout.dense_support_jacobian(
            dense_values, payload=payload, source_audit=audit, rig=rig,
            torso_binding=torso_binding, cursors=cursors, cyclic=True,
            playback_sampler=playback_sampler, columns=probe_columns).toarray()
        for result_column, column in enumerate(probe_columns):
            plus, minus = dense_values.copy(), dense_values.copy()
            plus[column] += 2e-5
            minus[column] -= 2e-5
            finite_difference = (
                layout.dense_support_residual(
                    plus, payload=payload, source_audit=audit, rig=rig,
                    torso_binding=torso_binding, cursors=cursors, cyclic=True,
                    playback_sampler=playback_sampler)
                - layout.dense_support_residual(
                    minus, payload=payload, source_audit=audit, rig=rig,
                    torso_binding=torso_binding, cursors=cursors, cyclic=True,
                    playback_sampler=playback_sampler)) / 4e-5
            assert np.any(np.abs(finite_difference) > 1e-8)
            np.testing.assert_allclose(dense_jacobian[:, result_column], finite_difference,
                                       atol=2e-5, rtol=3e-2)
        with pytest.raises(ValueError, match='complete playback grid'):
            layout.dense_support_residual(
                dense_values, payload=payload, source_audit=audit, rig=rig,
                torso_binding=torso_binding, cursors=cursors[:3], cyclic=True,
                playback_sampler=playback_sampler)
    weights = np.zeros(len(points))
    coverage, jacobian = inferred_support_coverage_margin(
        payload, weights, source_audit=audit, fit_contract=fit_contract)
    assert coverage == -1.
    assert np.all(jacobian == 1.)
    # Satisfying the relaxed prior alone does not establish a contact frame.
    diffuse = np.full(len(points), 1. / len(points))
    relaxed, _ = inferred_support_coverage_margin(
        payload, diffuse, source_audit=audit, fit_contract=fit_contract)
    assert relaxed == pytest.approx(0.)
    assert not np.any(diffuse >= .5)
    weights[28] = 1e-5
    perturbed, _ = inferred_support_coverage_margin(
        payload, weights, source_audit=audit, fit_contract=fit_contract)
    assert (perturbed - coverage) / 1e-5 == pytest.approx(jacobian[28], abs=1e-9)
    weights[28] = 1.
    coverage, _ = inferred_support_coverage_margin(
        payload, weights, source_audit=audit, fit_contract=fit_contract)
    assert coverage == 0.
    with pytest.raises(ValueError, match='source authority'):
        inferred_support_fit_contract(
            payload, source_audit=audit, requirement=('foot', 'right', 'ground'))
    tampered_contract = {**fit_contract, 'minimumEquivalentFrames': 0.}
    with pytest.raises(ValueError, match='fit contract does not match'):
        inferred_support_coverage_margin(
            payload, weights, source_audit=audit, fit_contract=tampered_contract)
    from exercise_motion_pkg.support_geometry import inferred_support_candidate_identity
    moved = points.copy()
    moved[:, names.index('pelvis'), 1] += .01
    assert inferred_support_candidate_identity(payload, moved, names) != \
        inferred_support_candidate_identity(payload, points, names)
    moved_audit = audit_inferred_support_source(
        payload, moved, names, exercise_motion_contract=payload['exerciseMotionContract'],
        source_foot_support_evidence=payload['sourceFootSupportEvidence'],
        source_pose=payload['sourcePoseReference'], selected_video_path=mapping['selectedSegmentPath'])
    assert moved_audit.identity == audit.identity
    assert moved_audit.allowed_requirements == audit.allowed_requirements
    assert moved_audit.phase_clock == audit.phase_clock
    from exercise_motion_pkg.render_geometry import upper_back_material_quads
    from exercise_motion_pkg.support_geometry import verify_inferred_support_geometry
    native_identity = inferred_support_candidate_identity(payload, points, names)
    height = float(np.mean(upper_back_material_quads(points[:1], names)[0, 7, :, 1]))
    native_hypothesis = {
        'schemaVersion': 1, 'kind': 'inferred_support_geometry_hypothesis',
        'status': 'authorized_inference', 'identity': native_identity,
        'surfaces': [{
            'surfaceId': 'bench-test', 'bodyRegion': {'name': 'upper_back', 'side': 'center'},
            'sourceSurface': 'bench', 'normal': [0., 1., 0.], 'planeOffsetMeters': height,
            'polygonMeters': [[-2., height, -2.], [2., height, -2.],
                              [2., height, 2.], [-2., height, 2.]],
            'contactPoints': [{'jointName': 'neck', 'activeFrameIndices': [0]}],
            'activationWeights': [1.] + [0.] * (len(points) - 1),
        }],
    }
    measured = verify_inferred_support_geometry(
        payload, points, names, native_hypothesis,
        candidate_identity=native_identity, source_audit=audit)
    assert measured['sourceApproval'] is False
    assert measured['surfaces'][0]['nativeTorsoSurface']['timingProvenance'] == 'inferred'
    assert not measured['passed']
    wrong_video = tmp_path / 'different.mp4'
    wrong_video.write_bytes(b'not the retained video')
    with pytest.raises(ValueError, match='video digest mismatch'):
        run(payload, wrong_video)
    altered = deepcopy(payload)
    altered['sourceFootSupportEvidence']['bodySurfaceContactEvidence']['reviews'][0]['status'] = 'observed'
    with pytest.raises(ValueError, match='support evidence binding mismatch'):
        run(altered, mapping['selectedSegmentPath'])
    altered = deepcopy(payload)
    altered['sourceFootSupportEvidence']['contacts'].append(
        {'jointName': 'right_foot', 'contactState': 'full_sole'})
    with pytest.raises(ValueError, match='support evidence binding mismatch'):
        run(altered, mapping['selectedSegmentPath'])
    altered = deepcopy(payload)
    altered['sourceFootSupportEvidence']['footPatchEvidence']['sourceVideoSha256'] = '0' * 64
    with pytest.raises(ValueError, match='support evidence binding mismatch'):
        run(altered, mapping['selectedSegmentPath'])
    altered = deepcopy(payload)
    altered['exerciseMotionContract']['bodySupportRequirements']['required'][0]['surface'] = 'floor'
    with pytest.raises(ValueError, match='contract binding mismatch'):
        run(altered, mapping['selectedSegmentPath'])
    altered = deepcopy(payload)
    altered['sourcePoseCameraReference']['sourceTimelineMapping']['selectedFrameClockReceiptSha256'] = '0' * 64
    with pytest.raises(ValueError, match='clock receipt digest mismatch'):
        run(altered, mapping['selectedSegmentPath'])
    altered = deepcopy(payload)
    altered['sourcePoseCameraReference']['sourceTimelineMapping']['sourcePoseReferenceSha256'] = '0' * 64
    with pytest.raises(ValueError, match='pose mapping digest mismatch'):
        run(altered, mapping['selectedSegmentPath'])
    altered = deepcopy(payload)
    altered['sourcePoseReference']['frames'][0]['joints']['nose'][0] += .01
    with pytest.raises(ValueError, match='source pose reference is unavailable or mismatched'):
        run(altered, mapping['selectedSegmentPath'])


def test_inferred_finite_support_uses_native_upper_back_mesh_and_fixed_timing_rows():
    import pytest
    from exercise_motion_pkg.support_geometry import (
        inferred_finite_body_support_residuals, inferred_support_activation_smoothness,
    )
    from exercise_motion_pkg.render_geometry import (
        material_body_axes, native_torso_material_binding, upper_back_material_quads,
    )

    receipt = (Path(__file__).parents[1] / '.scratch/hip-complete-cycle/normal-selector/'
               'barbell-hip-thrust-001-5s8sapgu-lk/fit-0e7dda-f19b4821f44a-997ea0.json')
    if not receipt.is_file():
        import pytest
        pytest.skip('retained hip fit receipt is not available')
    payload = json.loads(receipt.read_text(encoding='utf-8'))['payload']
    names = payload['jointNames']
    points = np.asarray([[frame['joints'][name] for name in names]
                         for frame in payload['frames']])
    binding = native_torso_material_binding(points, names)
    quads = upper_back_material_quads(points, names, binding=binding)
    assert quads.shape == (len(points), 15, 4, 3)
    surface = {'center': [0., float(np.median(quads[..., 1])), 0.],
               'normal': [0., 1., 0.],
               'axisU': [1., 0., 0.], 'halfExtents': [.35, .2]}
    activation = np.linspace(-4., 4., len(points))
    rows = inferred_finite_body_support_residuals(
        points, names, surface=surface, activation_logits=activation, torso_binding=binding)
    assert rows.shape == (len(points), 4)
    assert np.isfinite(rows).all()
    axes = material_body_axes(points, names)
    subset = inferred_finite_body_support_residuals(
        points[27:28], names, surface=surface, activation_logits=activation[27:28],
        torso_binding=binding, body_axes=axes[27:28])
    np.testing.assert_allclose(subset[0], rows[27], atol=1e-10)
    neighbor_changed = points.copy()
    neighbor_changed[28, names.index('right_hip'), 2] += .01
    changed_axes = material_body_axes(neighbor_changed, names)
    assert np.linalg.norm(changed_axes[27] - axes[27]) > 1e-8
    changed_full = inferred_finite_body_support_residuals(
        neighbor_changed, names, surface=surface, activation_logits=activation,
        torso_binding=binding)
    changed_subset = inferred_finite_body_support_residuals(
        neighbor_changed[27:28], names, surface=surface,
        activation_logits=activation[27:28], torso_binding=binding,
        body_axes=changed_axes[27:28])
    np.testing.assert_allclose(changed_subset[0], changed_full[27], atol=1e-10)
    with pytest.raises(ValueError, match='body-axis context'):
        inferred_finite_body_support_residuals(
            points[27:28], names, surface=surface,
            activation_logits=activation[27:28], torso_binding=binding,
            body_axes=np.zeros((1, 3, 2)))
    assert inferred_support_activation_smoothness(activation).shape == (len(points)-1,)
    changed = points.copy()
    changed[:, :, 1] += .01
    changed_rows = inferred_finite_body_support_residuals(
        changed, names, surface=surface, activation_logits=activation, torso_binding=binding)
    assert changed_rows.shape == rows.shape
    assert not np.array_equal(changed_rows, rows)
    # A finite support surface cannot penetrate an unrelated torso far beyond
    # its footprint, even if the torso is below the support's infinite plane.
    outside = points.copy()
    outside[:, :, 0] += 10.
    outside[:, :, 1] -= 10.
    outside_rows = inferred_finite_body_support_residuals(
        outside, names, surface=surface, activation_logits=activation, torso_binding=binding)
    assert np.all(outside_rows[:, :-3] == 0.)
    assert np.any(outside_rows[:, -2:] > 0.)
    with pytest.raises(ValueError, match='fixed source torso material binding'):
        inferred_finite_body_support_residuals(
            points, names, surface=surface, activation_logits=activation)


def test_inferred_support_objective_has_no_contact_bias_at_exact_back_touch():
    import pytest
    from exercise_motion_pkg.render_geometry import native_torso_material_binding, upper_back_material_quads
    from exercise_motion_pkg.support_geometry import inferred_finite_body_support_residuals

    receipt = (Path(__file__).parents[1] / '.scratch/hip-complete-cycle/normal-selector/'
               'barbell-hip-thrust-001-5s8sapgu-lk/fit-0e7dda-f19b4821f44a-997ea0.json')
    if not receipt.is_file():
        pytest.skip('retained hip fit receipt is not available')
    payload = json.loads(receipt.read_text(encoding='utf-8'))['payload']
    names = payload['jointNames']
    points = np.asarray([[frame['joints'][name] for name in names]
                         for frame in payload['frames']])
    binding = native_torso_material_binding(points, names)
    quads = upper_back_material_quads(points[:1], names, binding=binding)
    floor = float(quads[0, :, :, 1].min())
    surface = {'center': [0., floor, 0.], 'normal': [0., 1., 0.],
               'axisU': [1., 0., 0.], 'halfExtents': [2., 2.]}
    rows = inferred_finite_body_support_residuals(
        points[:1], names, surface=surface, activation_logits=[20.], torso_binding=binding)
    assert rows[0, -3] == pytest.approx(0., abs=1e-10)


def test_inferred_support_objective_checks_clipped_triangles_and_inactive_clearance(monkeypatch):
    import pytest
    from exercise_motion_pkg import render_geometry
    from exercise_motion_pkg.support_geometry import inferred_finite_body_support_residuals

    names = ['pelvis', 'neck', 'left_hip', 'right_hip', 'left_shoulder', 'right_shoulder']
    points = np.zeros((1, len(names), 3))
    quad = np.array([[-3., 0., -3.], [3., 0., -3.],
                     [3., 0., 3.], [-3., 0., 3.]])
    mesh = {'vertices': quad[None, :, :], 'triangles': np.array([[0, 1, 2], [0, 2, 3]])}
    monkeypatch.setattr(render_geometry, 'native_torso_shell_geometry',
                        lambda *a, **k: {**mesh, 'upperBackQuads': mesh['vertices'].reshape(1, 1, 4, 3)})
    monkeypatch.setattr(render_geometry, 'upper_back_material_quads',
                        lambda *a, **k: mesh['vertices'][:, None, :, :])
    surface = {'center': [0., 0., 0.], 'normal': [0., 1., 0.],
               'axisU': [1., 0., 0.], 'halfExtents': [.5, .5]}

    def evaluate(logit):
        return inferred_finite_body_support_residuals(
            points, names, surface=surface, activation_logits=[logit],
            torso_binding={'fixed': True})[0]

    # No vertex lies within the rectangle, but both triangles cross it.
    np.testing.assert_allclose(evaluate(20.), 0., atol=1e-12)
    mesh['vertices'] = quad[None, :, :].copy()
    mesh['vertices'][:, :, 1] = .01
    assert evaluate(20.)[1] == pytest.approx(.01, abs=1e-9)
    def bounded(weight):
        return inferred_finite_body_support_residuals(
            points, names, surface=surface, activation_weights=[weight],
            torso_binding={'fixed': True})[0]
    assert bounded(0.)[1] == pytest.approx(0.)
    assert bounded(.5)[1] == pytest.approx(.005, abs=1e-9)
    assert (bounded(1e-4)[1] - bounded(0.)[1]) / 1e-4 == pytest.approx(.01, abs=1e-8)
    with pytest.raises(ValueError, match='weights'):
        bounded(-.01)
    with pytest.raises(ValueError, match='exactly one'):
        inferred_finite_body_support_residuals(
            points, names, surface=surface, activation_logits=[0.],
            activation_weights=[.5], torso_binding={'fixed': True})
    mesh['vertices'][:, :, 1] = -.01
    assert evaluate(-40.)[0] == pytest.approx(.01, abs=1e-9)
    assert bounded(0.)[0] == pytest.approx(.01, abs=1e-9)


def test_native_torso_surface_contact_checker_replays_retained_hip_and_rejects_bad_geometry():
    import pytest
    from exercise_motion_pkg.body_surface_geometry import check_native_torso_surface_contact_clearance
    from exercise_motion_pkg.render_geometry import native_torso_material_binding

    receipt = (Path(__file__).parents[1] / '.scratch/hip-complete-cycle/normal-selector/'
               'barbell-hip-thrust-001-5s8sapgu-lk/fit-0e7dda-f19b4821f44a-997ea0.json')
    if not receipt.is_file():
        pytest.skip('retained hip fit receipt is not available')
    payload = json.loads(receipt.read_text(encoding='utf-8'))['payload']
    names = payload['jointNames']
    points = np.asarray([[frame['joints'][name] for name in names] for frame in payload['frames']])
    binding = native_torso_material_binding(points, names)
    surface = {'center': [0., 0., 0.], 'normal': [0., 1., 0.],
               'axisU': [1., 0., 0.], 'halfExtents': [10., 10.]}
    quads = __import__('exercise_motion_pkg.render_geometry', fromlist=['upper_back_material_quads']
                       ).upper_back_material_quads(points, names, binding=binding)
    # Place the finite surface at an actual native upper-back point; this
    # is a geometric test only and does not create source support authority.
    center = np.mean(quads[0, 7, :], axis=0)
    surface['center'] = center.tolist()
    result = check_native_torso_surface_contact_clearance(points, names, surface, [0],
                                                          torso_binding=binding)
    # A point on one quad is not proof that the rest of the patch is above
    # the surface: this retained pose actually intersects the chosen plane.
    assert not result['passed']
    assert result['timingProvenance'] == 'inferred' and result['sourceApproval'] is False
    outside = dict(surface, center=(center + np.array([100., 0., 0.])).tolist())
    assert not check_native_torso_surface_contact_clearance(
        points, names, outside, [0], torso_binding=binding)['passed']
    penetrating = dict(surface, center=(center - np.array([0., .1, 0.])).tolist())
    assert not check_native_torso_surface_contact_clearance(
        points, names, penetrating, [0], torso_binding=binding)['passed']
    for bad in ([], [len(points)], [0, 0], [1.5]):
        with pytest.raises(ValueError):
            check_native_torso_surface_contact_clearance(points, names, surface, bad,
                                                         torso_binding=binding)


def test_native_torso_surface_requires_contact_and_checks_inactive_clearance(monkeypatch):
    from exercise_motion_pkg.body_surface_geometry import check_native_torso_surface_contact_clearance
    from exercise_motion_pkg import render_geometry

    # Every quad vertex is outside the finite patch, but the triangles cross it.
    quad = np.array([[-3., 0., -3.], [3., 0., -3.],
                     [3., 0., 3.], [-3., 0., 3.]])
    points = np.zeros((2, 1, 3))
    names = ['pelvis']
    surface = {'center': [0., 0., 0.], 'normal': [0., 1., 0.],
               'axisU': [1., 0., 0.], 'halfExtents': [.5, .5]}
    triangles = np.array([[0, 1, 2], [0, 2, 3]])

    def install(vertices):
        monkeypatch.setattr(render_geometry, 'native_torso_shell_geometry',
            lambda *args, **kwargs: {
                'vertices': vertices.copy(), 'triangles': triangles,
                'upperBackQuads': vertices[:, None, :, :].copy()})

    vertices = np.stack([quad, quad])
    install(vertices)
    checker = check_native_torso_surface_contact_clearance
    result = checker(points, names, surface, [0], torso_binding={'fixed': True})
    assert result['passed']
    assert result['frames'][0]['contactWithinFiniteFootprint']
    assert result['sourceApproval'] is False

    floating = vertices.copy()
    floating[0, :, 1] = .01
    install(floating)
    assert not checker(points, names, surface, [0], torso_binding={'fixed': True})['passed']

    penetrating = vertices.copy()
    penetrating[1, :, 1] = -.01
    install(penetrating)
    assert not checker(points, names, surface, [0], torso_binding={'fixed': True})['passed']


def test_inferred_support_geometry_checks_verified_candidate_geometry():
    from exercise_motion_pkg.support_geometry import verify_inferred_support_geometry

    payload, points, names, identity, hypothesis, audit = _inferred_geometry_case()
    result = verify_inferred_support_geometry(
        payload, points, names, hypothesis, candidate_identity=identity, source_audit=audit)
    assert result['passed']
    assert result['geometryApproval'] is True
    assert result['sourceApproval'] is False
    assert result['surfaces'][0]['contactFrameCount'] == 2
    hypothesis['surfaces'][0]['bodyRegion'] = {'name': 'upper_back', 'side': 'center'}
    wrong_region = verify_inferred_support_geometry(
        payload, points, names, hypothesis, candidate_identity=identity, source_audit=audit)
    assert not wrong_region['passed']
    assert 'inferred surface is not bound to a pending support requirement' in wrong_region['rejectionReasons']


def test_inferred_upper_back_requires_native_finite_surface_not_joint_proxy(monkeypatch):
    from exercise_motion_pkg import render_geometry
    from exercise_motion_pkg.support_geometry import (
        inferred_support_candidate_identity, inferred_support_source_identity,
        verify_inferred_support_geometry, _VerifiedInferredSupportAudit, _SOURCE_AUDIT_SEAL,
    )

    payload, points, names, _, hypothesis, _ = _inferred_geometry_case()
    payload['jointNames'] = names
    payload['frames'] = [{'timeSec': float(i), 'sourceJoints': dict(zip(names, frame.tolist()))}
                         for i, frame in enumerate(points)]
    identity = inferred_support_candidate_identity(payload, points, names)
    hypothesis['identity'] = identity
    surface = hypothesis['surfaces'][0]
    surface['bodyRegion'] = {'name': 'upper_back', 'side': 'center'}
    surface['contactPoints'] = [{'jointName': 'pelvis', 'activeFrameIndices': [0, 1]}]
    # The proxy pelvis is above the plane, while the actual native patch touches.
    audit = _VerifiedInferredSupportAudit(
        inferred_support_source_identity(payload), [], _SOURCE_AUDIT_SEAL,
        allowed_requirements={('upper_back', 'center', 'bench')})
    quad = np.array([[-.8, 0., -.8], [.8, 0., -.8],
                     [.8, 0., .8], [-.8, 0., .8]])
    mesh = {'vertices': np.stack([quad, quad]),
            'triangles': np.array([[0, 1, 2], [0, 2, 3]]),
            'upperBackQuads': np.stack([quad, quad])[:, None, :, :]}
    monkeypatch.setattr(render_geometry, 'native_torso_material_binding',
                        lambda *args, **kwargs: {'fixed': True})
    monkeypatch.setattr(render_geometry, 'native_torso_shell_geometry',
                        lambda *args, **kwargs: mesh)
    verify = lambda: verify_inferred_support_geometry(
        payload, points, names, hypothesis, candidate_identity=identity, source_audit=audit)
    result = verify()
    assert result['passed'] and result['sourceApproval'] is False
    assert result['timingApproval'] is False
    assert result['surfaces'][0]['timingProvenance'] == 'inferred_not_source_approved'
    # Dense sampling must use the keyframe clock, not treat keyframe 1 as
    # dense row 1. An unknown transition is not promoted to active contact.
    dense_points = np.stack((points[0], (points[0] + points[1]) / 2., points[1]))
    cursors = [0., .5, 1.]
    dense_identity = inferred_support_candidate_identity(
        payload, dense_points, names, frame_positions=cursors)
    dense_hypothesis = deepcopy(hypothesis)
    dense_hypothesis['identity'] = dense_identity
    dense_contact = dense_hypothesis['surfaces'][0]['contactPoints'][0]
    mesh['vertices'] = np.stack([quad, quad, quad])
    mesh['vertices'][1, :, 1] = .01
    mesh['upperBackQuads'] = mesh['vertices'][:, None, :, :].copy()
    dense_contact['activeFrameIndices'] = [0]
    dense_result = verify_inferred_support_geometry(
        payload, dense_points, names, dense_hypothesis, candidate_identity=dense_identity,
        source_audit=audit, frame_positions=cursors)
    assert dense_result['passed']
    dense_contact['activeFrameIndices'] = [0, 1]
    dense_result = verify_inferred_support_geometry(
        payload, dense_points, names, dense_hypothesis, candidate_identity=dense_identity,
        source_audit=audit, frame_positions=cursors)
    assert not dense_result['passed']
    assert 'native_torso_surface_failed:bench-top' in dense_result['rejectionReasons']
    mesh['vertices'] = np.stack([quad, quad])
    mesh['upperBackQuads'] = mesh['vertices'][:, None, :, :].copy()
    # A joint exactly on the plane cannot rescue a floating native patch.
    mesh['vertices'] = mesh['vertices'].copy()
    mesh['vertices'][:, :, 1] = .01
    mesh['upperBackQuads'] = mesh['vertices'][:, None, :, :].copy()
    assert not verify()['passed']
    # Penetration at an inactive frame must also be rejected.
    surface['contactPoints'][0]['activeFrameIndices'] = [0]
    mesh['vertices'][0, :, 1] = 0.
    mesh['vertices'][1, :, 1] = -.01
    mesh['upperBackQuads'] = mesh['vertices'][:, None, :, :].copy()
    assert not verify()['passed']


def test_inferred_surface_clock_keeps_release_gaps_and_wrap_ownership():
    import pytest
    from exercise_motion_pkg.support_geometry import _inferred_surface_sample_indices

    payload = {'frames': [{}, {}, {}]}
    positions = [0., .5, 1. - 1e-10, 1., 1.5, 2.]
    assert _inferred_surface_sample_indices([1], payload, len(positions), positions) == [2, 3]
    payload['loop'] = {'enabled': True}
    positions = [0., .5, 1., 1.5, 2., 2.5]
    assert _inferred_surface_sample_indices([0, 2], payload, len(positions), positions) == [0, 4, 5]
    with pytest.raises(ValueError, match='outside the fit'):
        _inferred_surface_sample_indices([0], payload, 1, [3.1])


def test_inferred_support_audit_cannot_follow_changed_source_context():
    from exercise_motion_pkg.support_geometry import (
        verify_inferred_support_geometry, inferred_support_source_identity,
        _VerifiedInferredSupportAudit, _SOURCE_AUDIT_SEAL,
    )

    payload, points, names, identity, hypothesis, audit = _inferred_geometry_case()
    for changed in (
            {'exerciseMotionContract': {'bodySupportRequirements': {'required': []}}},
            {'sourcePoseReference': {'frames': [{'sourceTimeSec': 1.}]}},
            {'sourceFootSupportEvidence': {'bodySupportObservation': {'state': 'no_contact'}}},
            {'frames': [{'timeSec': 1., 'sourceFrameIndex': 1}]}):
        altered = deepcopy(payload)
        altered.update(changed)
        result = verify_inferred_support_geometry(
            altered, points, names, hypothesis, candidate_identity=identity, source_audit=audit)
        assert not result['passed']
        assert 'source contradiction audit is missing or mismatched' in result['rejectionReasons']

    payload['frames'] = [{'timeSec': 0., 'sourceJoints': {'pelvis': [0., .5, 0.]}}]
    audit = _VerifiedInferredSupportAudit(
        inferred_support_source_identity(payload), [], _SOURCE_AUDIT_SEAL,
        allowed_requirements={('hand', 'left', 'bench')})
    payload['frames'][0]['sourceJoints']['pelvis'][0] = .01
    result = verify_inferred_support_geometry(
        payload, points, names, hypothesis, candidate_identity=identity, source_audit=audit)
    assert not result['passed']
    assert 'source contradiction audit is missing or mismatched' in result['rejectionReasons']


def test_inferred_support_geometry_rejects_bad_binding_geometry_and_real_negative():
    from copy import deepcopy
    from exercise_motion_pkg.support_geometry import (
        verify_inferred_support_geometry, inferred_support_source_identity,
        _VerifiedInferredSupportAudit, _SOURCE_AUDIT_SEAL,
    )

    payload, points, names, identity, hypothesis, audit = _inferred_geometry_case()
    forged = dict(identity, candidateSha256='0' * 64)
    result = verify_inferred_support_geometry(
        payload, points, names, hypothesis, candidate_identity=forged,
        source_audit=audit)
    assert not result['passed']
    assert 'candidate/source/clock identity mismatch' in result['rejectionReasons']

    outside = points.copy()
    outside[:, 1, 0] = .8
    outside_identity = __import__(
        'exercise_motion_pkg.support_geometry', fromlist=['inferred_support_candidate_identity']
    ).inferred_support_candidate_identity(payload, outside, names)
    outside_hypothesis = deepcopy(hypothesis)
    outside_hypothesis['identity'] = outside_identity
    outside_audit = _VerifiedInferredSupportAudit(
        inferred_support_source_identity(payload), [], _SOURCE_AUDIT_SEAL,
        allowed_requirements={('hand', 'left', 'bench')})
    result = verify_inferred_support_geometry(
        payload, outside, names, outside_hypothesis,
        candidate_identity=outside_identity, source_audit=outside_audit)
    assert not result['passed']
    assert any(reason.startswith('contact_outside_finite_surface:')
               for reason in result['rejectionReasons'])

    contradiction = _VerifiedInferredSupportAudit(
        inferred_support_source_identity(payload),
        [{'surfaceId': 'bench-top', 'activeFrameIndices': [1]}], _SOURCE_AUDIT_SEAL,
        allowed_requirements={('hand', 'left', 'bench')})
    result = verify_inferred_support_geometry(
        payload, points, names, hypothesis, candidate_identity=identity,
        source_audit=contradiction)
    assert not result['passed']
    assert 'source_contradicts_inferred_contact:bench-top' in result['rejectionReasons']

    penetrated = points.copy()
    penetrated[:, 0, 1] = -.02
    penetrated_identity = __import__(
        'exercise_motion_pkg.support_geometry', fromlist=['inferred_support_candidate_identity']
    ).inferred_support_candidate_identity(payload, penetrated, names)
    penetrated_hypothesis = deepcopy(hypothesis)
    penetrated_hypothesis['identity'] = penetrated_identity
    penetrated_audit = _VerifiedInferredSupportAudit(
        inferred_support_source_identity(payload), [], _SOURCE_AUDIT_SEAL,
        allowed_requirements={('hand', 'left', 'bench')})
    result = verify_inferred_support_geometry(
        payload, penetrated, names, penetrated_hypothesis,
        candidate_identity=penetrated_identity, source_audit=penetrated_audit)
    assert not result['passed']
    assert 'non_contact_geometry_penetrates_surface:bench-top' in result['rejectionReasons']


def supported_payload():
    names = ['pelvis', 'spine', 'neck', 'left_foot', 'right_foot']
    joints = dict(zip(names, [[0, 1, 0], [.5, 1.03, 0], [1, 1, 0], [0, 0, -.2], [0, 0, .2]]))
    evidence = {'required': True, 'status': 'confirmed', 'stationaryJoints': names,
                'coplanarGroups': [{'joints': ['left_foot', 'right_foot'], 'normal': [0, 1, 0]}],
                'nonPenetrationChains': [{'endpoints': ['pelvis', 'neck'],
                                         'joints': ['spine'], 'normal': [0, 1, 0]}]}
    return {'jointNames': names, 'frames': [{'joints': deepcopy(joints)} for _ in range(12)],
            'sourceFootSupportEvidence': {'bodySupport': evidence}}


def test_detects_bounce_sag_and_wrong_surface_without_flattening_valid_arch():
    base = supported_payload()
    assert validate_support_geometry(base)['passed']
    for name, axis, amount, reason in [
        ('pelvis', 1, .03, 'supported_body_moves'),
        ('spine', 1, -.08, 'support_surface_geometry_mismatch'),
        ('right_foot', 1, .1, 'support_surface_geometry_mismatch'),
    ]:
        current = deepcopy(base)
        current['frames'][5]['joints'][name][axis] += amount
        assert reason in validate_support_geometry(current)['rejectionReasons']


def test_geometry_is_invariant_under_camera_rotation_and_translation():
    current = supported_payload()
    current['frames'][0]['joints']['spine'][1] -= .08
    names = current['jointNames']
    points = np.array([[f['joints'][n] for n in names] for f in current['frames']])
    evidence = current['sourceFootSupportEvidence']['bodySupport']
    expected = geometry_errors(points, names, evidence)
    rotation = Rotation.from_euler('xyz', [41, -63, 19], degrees=True)
    rotated = deepcopy(evidence)
    for group in rotated['coplanarGroups'] + rotated['nonPenetrationChains']:
        group['normal'] = rotation.apply(group['normal']).tolist()
    actual = geometry_errors(rotation.apply(points.reshape(-1, 3)).reshape(points.shape)+[3, 2, 1], names, rotated)
    np.testing.assert_allclose(actual, expected, atol=1e-12)


def test_observed_support_prevents_lowered_endpoint_from_legitimizing_sag():
    current = supported_payload()
    current['jointNames'] += ['left_shoulder', 'right_shoulder']
    evidence = current['sourceFootSupportEvidence']['bodySupport']
    evidence['coplanarGroups'].append({'joints': ['pelvis', 'left_shoulder', 'right_shoulder'],
                                      'normal': [0, 1, 0]})
    for frame in current['frames']:
        frame['joints'].update(left_shoulder=[.9, 1., -.2], right_shoulder=[.9, 1., .2])
    assert validate_support_geometry(current)['passed']  # Natural positive arch remains allowed.
    for frame in current['frames']:
        frame['joints']['neck'][1] = .96
        frame['joints']['spine'][1] = .99  # Above the old chord, below the actual support.
    assert not validate_support_geometry(current)['passed']
    names = current['jointNames']
    points = np.array([[f['joints'][n] for n in names] for f in current['frames']])
    expected = geometry_errors(points, names, evidence)
    rotation = Rotation.from_euler('xyz', [41, -63, 19], degrees=True)
    transformed = deepcopy(evidence)
    for group in transformed['coplanarGroups'] + transformed['nonPenetrationChains']:
        group['normal'] = rotation.apply(group['normal']).tolist()
    actual = geometry_errors(rotation.apply(points.reshape(-1, 3)).reshape(points.shape)+[3, 2, 1],
                             names, transformed)
    np.testing.assert_allclose(actual, expected, atol=1e-12)


def test_unknown_support_blocks_instead_of_inventing_contacts():
    current = supported_payload()
    current['sourceFootSupportEvidence']['bodySupport']['status'] = 'unknown'
    assert validate_support_geometry(current)['rejectionReasons'] == ['supported_body_evidence_unresolved']


def test_unresolved_source_frame_indexes_keep_empty_anchor_tracks_sized():
    from exercise_motion_pkg.support_geometry import support_contact_masks

    evidence = {
        '_fitFrameStateIndices': [-1, -1, -1],
        'footPatchEvidence': {
            'available': True,
            'feet': {'left': {'states': []}},
        },
    }

    masks, anchor_ids = support_contact_masks(
        evidence, ['left_ankle'], 3, frame_positions=[0., 1., 2.],
    )

    assert masks.shape == (3, 1)
    assert not masks.any()
    assert anchor_ids.shape == (3, 1)
    assert all(value is None for value in anchor_ids.flat)


def test_incomplete_confirmed_support_cannot_silently_pass():
    for value in ([], ['missing_joint']):
        current = supported_payload()
        current['sourceFootSupportEvidence']['bodySupport']['stationaryJoints'] = value
        assert not validate_support_geometry(current)['passed']
    current = supported_payload()
    current['frames'][0]['joints']['spine'][1] = float('nan')
    assert not validate_support_geometry(current)['passed']


def test_support_requirements_do_not_freeze_active_torso_or_standing_exercises():
    for primary, mode in [(['torso'], 'lying'), (['hips'], 'lying'), (['elbows'], 'standing')]:
        current = {}
        declare_support_requirements(current, {'primaryMovingRegions': primary,
            'referenceRegions': ['torso'], 'startPoseConstraints': {'supportMode': mode}})
        assert validate_support_geometry(current)['passed']
    current = {}
    declare_support_requirements(current, {'primaryMovingRegions': ['elbows'],
        'referenceRegions': ['torso'], 'startPoseConstraints': {'supportMode': 'lying'}})
    assert validate_support_geometry(current)['passed']  # Contract posture alone does not establish contact.


def test_rebasing_support_does_not_rotate_free_arms_with_the_spine():
    from exercise_motion_pkg.controlled_motion import FixedRig, joint_dependencies
    from exercise_motion_pkg.support_geometry import preserve_free_limb_motion
    fixture = json.loads((Path(__file__).parent/'fixtures/sequence_stabilization_stance.json').read_text())
    names = list(fixture['joints'])
    points = np.tile([fixture['joints'][n] for n in names], (8, 1, 1))
    rig = FixedRig(points, names)
    original = rig.decode(rig.initial)
    stationary = ['pelvis', 'neck', 'left_shoulder', 'right_shoulder']
    frozen = joint_dependencies(rig, stationary).astype(bool)
    slot = rig.slots[rig.root]
    rig.initial[:, slot:slot+3] = (Rotation.from_euler('z', 15, degrees=True)*
        Rotation.from_rotvec(rig.initial[:, slot:slot+3])).as_rotvec()
    anchored_before = rig.decode(rig.initial)
    preserve_free_limb_motion(rig, original, stationary, frozen)
    result = rig.decode(rig.initial)
    for name in stationary:
        np.testing.assert_allclose(result[:, names.index(name)], anchored_before[:, names.index(name)], atol=1e-12)
    for side in ('left', 'right'):
        for a, b in [('shoulder', 'elbow'), ('elbow', 'wrist'), ('wrist', 'hand')]:
            ia, ib = names.index(side+'_'+a), names.index(side+'_'+b)
            np.testing.assert_allclose(result[:, ib]-result[:, ia], original[:, ib]-original[:, ia], atol=1e-10)


def test_equal_toe_heights_do_not_hide_pitch_or_constrain_knee_articulation():
    names = ['knee', 'ankle', 'foot']
    points = np.array([[[0., 1., 0.], [0., 0., 0.], [.2, 0., 0.]]])
    evidence = {'soleContacts': [{'joints': names, 'normal': [0, 1, 0]}],
                'materialFootRestPitchRadians': {'ankle': 0.}}
    np.testing.assert_allclose(geometry_errors(points, names, evidence), 0.)
    changed = points.copy()
    changed[0, 1, 1] += .1
    assert np.max(np.abs(geometry_errors(changed, names, evidence))) > .005
    moving_knee = points.copy()
    moving_knee[0, 0, 2] += .1
    np.testing.assert_allclose(geometry_errors(moving_knee, names, evidence), 0.)
    rotation = Rotation.from_euler('xyz', [42, 19, -31], degrees=True)
    transformed = deepcopy(evidence)
    transformed['soleContacts'][0]['normal'] = rotation.apply([0, 1, 0]).tolist()
    np.testing.assert_allclose(
        geometry_errors(rotation.apply(changed[0])[None]+[3, 2, 1], names, transformed),
        geometry_errors(changed, names, evidence), atol=1e-12)


def test_full_sole_geometry_uses_calibrated_material_pitch_not_horizontal_ankle_toe_bone():
    from exercise_motion_pkg.support_geometry import geometry_errors

    rest_pitch = np.deg2rad(-19.)
    length = .2
    ankle = np.array([0., -length*np.sin(rest_pitch), 0.])
    toe = ankle + np.array([length*np.cos(rest_pitch), length*np.sin(rest_pitch), 0.])
    points = np.array([[0., 1., 0.], ankle, toe])
    names = ['left_knee', 'left_ankle', 'left_foot']
    evidence = {
        'soleContacts': [{'joints': names, 'normal': [0., 1., 0.]}],
        'materialFootRestPitchRadians': {'left': rest_pitch},
    }

    np.testing.assert_allclose(geometry_errors(points[None], names, evidence), 0., atol=1e-12)
    flattened = points.copy()
    flattened[2, 1] = flattened[1, 1]
    assert np.max(np.abs(geometry_errors(flattened[None], names, evidence))) > .005


def test_contact_projection_preserves_unconstrained_head_articulation():
    from time import monotonic
    from exercise_motion_pkg.controlled_motion import FixedRig
    from exercise_motion_pkg.support_geometry import initialize_supported_motion
    fixture = json.loads((Path(__file__).parent/'fixtures/sequence_stabilization_stance.json').read_text())
    names = list(fixture['joints'])
    points = np.tile([fixture['joints'][n] for n in names], (8, 1, 1))
    rig = FixedRig(points, names)
    slot = rig.slots[names.index('head')]
    rig.initial[:, slot] += np.linspace(-.08, .08, len(points))
    original = rig.decode(rig.initial)
    pose = original[4]
    evidence = {'required': True, 'status': 'confirmed', 'stationaryJoints': ['pelvis']}
    result = initialize_supported_motion(rig, original, evidence, pose,
        {'coordinates': rig.initial[4].tolist()}, monotonic()+30)
    assert np.linalg.norm(np.ptp(result[:, names.index('head')], axis=0)) > .01
    assert validate_support_geometry({'sourceFootSupportEvidence': {'bodySupport': evidence}}, result, names)['passed']


def test_surface_dependencies_cover_every_changed_residual():
    from exercise_motion_pkg.controlled_motion import FixedRig
    from exercise_motion_pkg.support_geometry import geometry_dependencies
    fixture = json.loads((Path(__file__).parent/'fixtures/sequence_stabilization_stance.json').read_text())
    names = list(fixture['joints'])
    points = np.array([[fixture['joints'][n] for n in names]])
    rig = FixedRig(points, names)
    evidence = {'soleContacts': [{'joints': ['left_knee', 'left_ankle', 'left_foot'], 'normal': [0, 1, 0]}],
        'materialFootRestPitchRadians': {'left': 0.},
        'coplanarGroups': [{'joints': ['left_foot', 'right_foot'], 'normal': [0, 1, 0], 'planeOffsetMeters': 0.},
                          {'joints': ['pelvis', 'left_shoulder', 'right_shoulder'], 'normal': [0, 1, 0]}],
        'nonPenetrationChains': [{'endpoints': ['pelvis', 'neck'], 'joints': ['spine1'], 'normal': [0, 1, 0]}]}
    pattern = geometry_dependencies(rig, evidence)
    baseline = geometry_errors(rig.decode(rig.initial), names, evidence)[0]
    for column in range(rig.width):
        changed = rig.initial.copy()
        changed[0, column] += .01
        delta = geometry_errors(rig.decode(changed), names, evidence)[0]-baseline
        assert np.all(pattern[np.abs(delta) > 1e-10, column])


def test_planted_feet_projection_preserves_moving_knees():
    from time import monotonic
    from exercise_motion_pkg.controlled_motion import FixedRig
    from exercise_motion_pkg.physical_validation import angles
    from exercise_motion_pkg.support_geometry import calibrate_support_pose, initialize_supported_motion
    fixture = json.loads((Path(__file__).parent/'fixtures/sequence_stabilization_stance.json').read_text())
    names = list(fixture['joints'])
    points = np.tile([fixture['joints'][n] for n in names], (8, 1, 1))
    excursion = np.sin(np.linspace(0, np.pi, len(points)))
    feet = {side+'_'+part for side in ('left', 'right') for part in ('ankle', 'foot')}
    for j, name in enumerate(names):
        if name.endswith('knee'):
            points[:, j, 0] += .15*excursion
            points[:, j, 1] -= .04*excursion
        elif name not in feet:
            points[:, j, 1] -= .12*excursion
    rig = FixedRig(points, names)
    original = rig.decode(rig.initial)
    evidence = {'required': True, 'status': 'confirmed', 'stationaryJoints': sorted(feet)}
    pose, calibration = calibrate_support_pose(rig, original, evidence)
    assert pose is not None
    result = initialize_supported_motion(rig, original, evidence, pose, calibration, monotonic()+30)
    for side in ('left', 'right'):
        indices = [names.index(side+'_'+part) for part in ('hip', 'knee', 'ankle')]
        original_angles = angles(*(original[:, j] for j in indices))
        result_angles = angles(*(result[:, j] for j in indices))
        before = np.ptp(original_angles)
        after = np.ptp(result_angles)
        assert before > np.deg2rad(20.)
        assert after >= .95*before
        assert np.max(abs(result_angles-original_angles)) < np.deg2rad(5.)
    for a, b in [('pelvis', 'neck'), ('left_shoulder', 'left_elbow'), ('right_shoulder', 'right_elbow')]:
        source_direction = original[:, names.index(b)]-original[:, names.index(a)]
        fitted_direction = result[:, names.index(b)]-result[:, names.index(a)]
        cosine = np.sum(source_direction*fitted_direction, axis=1)/(
            np.linalg.norm(source_direction, axis=1)*np.linalg.norm(fitted_direction, axis=1))
        assert np.all(cosine > np.cos(np.deg2rad(5.)))
    assert validate_support_geometry({'sourceFootSupportEvidence': {'bodySupport': evidence}}, result, names)['passed']


def test_shoe_roll_uses_confirmed_surface_after_pose_correction():
    from exercise_motion_pkg.temporal_quality import transport_corrected_bone_sides
    from exercise_motion_pkg.support_geometry import validate_supported_shoe_orientation
    payload = {'jointNames': ['left_knee', 'left_ankle', 'left_foot'], 'frames': [{'joints': {
        'left_knee': [0., 1., .1], 'left_ankle': [0., 0., 0.],
        'left_foot': [.2, 0., 0.]},
        'boneSides': {'left_ankle->left_foot': [0., .5, .5]}}],
        'footRestPitchRadians': {'left': 0.},
        'sourceFootSupportEvidence': {'bodySupport': {'required': True, 'status': 'confirmed',
            'stationaryJoints': ['left_ankle', 'left_foot'],
            'soleContacts': [{'joints': ['left_knee', 'left_ankle', 'left_foot'],
                              'normal': [0, 1, 0]}]}}}
    transport_corrected_bone_sides(deepcopy(payload['frames']), payload)
    side = payload['frames'][0]['boneSides']['left_ankle->left_foot']
    np.testing.assert_allclose(np.cross(side, [1, 0, 0]), [0, 1, 0])
    assert validate_supported_shoe_orientation(payload)['passed']
    payload['frames'][0]['boneSides']['left_ankle->left_foot'] = [0., .5, .5]
    assert not validate_supported_shoe_orientation(payload)['passed']


def test_material_shoe_orientation_accepts_source_neutral_pitch():
    from exercise_motion_pkg.support_geometry import validate_supported_shoe_orientation

    pitch = np.deg2rad(-19.)
    vector = .2*np.array([np.cos(pitch), np.sin(pitch), 0.])
    payload = {
        'jointNames': ['left_knee', 'left_ankle', 'left_foot'],
        'footRestPitchRadians': {'left': pitch},
        'frames': [{'joints': {'left_knee': [0., 1., 0.], 'left_ankle': [0., 0., 0.],
                               'left_foot': vector.tolist()},
                    'boneSides': {'left_ankle->left_foot': [0., 0., 1.]}}],
        'sourceFootSupportEvidence': {'bodySupport': {
            'required': True, 'status': 'confirmed',
            'stationaryJoints': ['left_ankle', 'left_foot'],
            'soleContacts': [{'joints': ['left_knee', 'left_ankle', 'left_foot'],
                              'normal': [0., 1., 0.]}],
            'materialFootRestPitchRadians': {'left': 0.},
        }},
    }

    assert validate_supported_shoe_orientation(payload)['passed']


def test_dense_shoe_orientation_checks_interpolated_full_sole_roll():
    from exercise_motion_pkg.support_geometry import validate_supported_shoe_orientation

    names = ['left_knee', 'left_ankle', 'left_foot']
    frames = [{
        'joints': {'left_knee': [0., 1., 0.], 'left_ankle': [0., 0., 0.],
                   'left_foot': [.2, 0., 0.]},
        'boneSides': {'left_ankle->left_foot': [0., 0., 1.]},
    } for _ in range(2)]
    support = {'required': True, 'status': 'confirmed',
        'stationaryJoints': ['left_ankle', 'left_foot'],
        'soleContacts': [{'joints': names, 'normal': [0., 1., 0.]}]}
    payload = {'jointNames': names, 'frames': frames,
        'footRestPitchRadians': {'left': 0.},
        'sourceFootSupportEvidence': {
            'bodySupport': support,
            'contacts': [{'jointName': 'left_foot', 'contactState': 'full_sole',
                'contactMotion': 'stationary', 'verticalOnly': False,
                '_fitFrameBounds': [0, 1], '_fitFrameCount': 2}],
            'footPatchEvidence': {'available': True, 'feet': {
                'left': {'states': ['full_sole', 'full_sole']}}},
            '_fitFrameStateIndices': [0, 1], '_fitFrameCount': 2,
        }}
    stored_rows = []
    stored = validate_supported_shoe_orientation(payload, signed_margins_out=stored_rows)
    assert stored['passed'], stored

    dense = np.asarray([[frame['joints'][name] for name in names]
                        for frame in frames])
    midpoint = dense[0].copy()
    midpoint[names.index('left_ankle'), 1] = .03
    dense = np.stack([dense[0], midpoint, dense[1]])
    dense_rows = []
    report = validate_supported_shoe_orientation(
        payload, points=dense, cursors=[0., .5, 1.], signed_margins_out=dense_rows)

    assert not report['passed'], report
    assert report['maximumOrientationErrorMeters'] > .005
    assert np.isclose(min(dense_rows), 1. - report['maximumOrientationErrorMeters'] / .005)
    combined_rows = []
    validate_supported_shoe_orientation(
        payload, points=np.concatenate((dense[[0, 2]], dense)),
        cursors=[0., 1., 0., .5, 1.], signed_margins_out=combined_rows)
    np.testing.assert_allclose(combined_rows, stored_rows + dense_rows)


def test_full_sole_without_calibrated_material_pitch_remains_unresolved():
    from exercise_motion_pkg.support_geometry import (
        geometry_errors, validate_support_geometry, validate_supported_shoe_orientation,
    )

    names = ['left_knee', 'left_ankle', 'left_foot']
    evidence = {'required': True, 'status': 'confirmed',
                'stationaryJoints': ['left_ankle', 'left_foot'],
                'soleContacts': [{'joints': names, 'normal': [0., 1., 0.]}]}
    points = np.asarray([[[0., 1., 0.], [0., 0., 0.], [.2, 0., 0.]]])
    residual = geometry_errors(points, names, evidence)
    assert np.isfinite(residual).all()
    assert np.max(np.abs(residual)) > .005
    payload = {'jointNames': names,
               'frames': [{'joints': dict(zip(names, points[0].tolist())),
                           'boneSides': {'left_ankle->left_foot': [0., 0., 1.]}}],
               'sourceFootSupportEvidence': {'bodySupport': evidence}}
    support = validate_support_geometry(payload, points, names)
    assert not support['passed']
    assert support['rejectionReasons'] == ['supported_material_sole_pitch_unavailable']
    orientation = validate_supported_shoe_orientation(payload)
    assert not orientation['passed']
    assert orientation['reason'] == 'sole_orientation_unavailable'


def test_timed_toe_only_does_not_require_stale_full_sole_pitch():
    from exercise_motion_pkg.support_geometry import validate_supported_shoe_orientation

    payload = _timed_sole_support_payload(frame_count=5)
    source = payload['sourceFootSupportEvidence']
    source['contacts'][0]['contactState'] = 'toe_only'
    source['footPatchEvidence']['feet']['left']['states'] = ['toe_only'] * 4 + ['unknown']
    # Toe-only contact does not establish ankle stationarity.
    source['bodySupport']['stationaryJoints'].remove('left_ankle')
    payload['footRestPitchRadians'].pop('left')
    for frame in payload['frames']:
        frame['boneSides'] = {
            'left_ankle->left_foot': [0., 0., 1.],
            'right_ankle->right_foot': [0., 0., 1.],
        }

    geometry = validate_support_geometry(payload)
    orientation = validate_supported_shoe_orientation(payload)

    assert geometry['passed'], geometry
    assert orientation['passed'], orientation


def test_timed_full_sole_orientation_ignores_state_less_materialized_ankle_anchor():
    from exercise_motion_pkg.support_geometry import validate_supported_shoe_orientation

    payload = _timed_sole_support_payload(frame_count=5)
    for frame in payload['frames']:
        frame['boneSides'] = {
            'left_ankle->left_foot': [0., 0., 1.],
            'right_ankle->right_foot': [0., 0., 1.],
        }

    orientation = validate_supported_shoe_orientation(payload)

    assert orientation['passed'], orientation


def _timed_sole_support_payload(frame_count=83):
    names = ['left_knee', 'left_ankle', 'left_foot',
             'right_knee', 'right_ankle', 'right_foot']
    frames = []
    for _ in range(frame_count):
        frames.append({'joints': {
            'left_knee': [0., 1., 0.], 'left_ankle': [0., 0., -.2],
            'left_foot': [.2, 0., -.2],
            'right_knee': [0., 1., .4], 'right_ankle': [0., 0., .2],
            'right_foot': [.2, 0., .2],
        }})
    contacts = []
    for side in ('left', 'right'):
        contacts.append({
            'jointName': f'{side}_foot', 'contactState': 'full_sole',
            'contactMotion': 'stationary', 'verticalOnly': False,
            'anchorGroupId': f'{side}:foot:0',
            'ankleAnchorGroupId': f'{side}:ankle:0',
            '_fitFrameBounds': [0, frame_count - 2],
            '_fitFrameCount': frame_count,
        })
    support = {
        'required': True, 'status': 'confirmed',
        'stationaryJoints': ['left_ankle', 'left_foot', 'right_ankle', 'right_foot'],
        'coplanarGroups': [
            {'joints': [f'{side}_foot'], 'normal': [0., 1., 0.], 'planeOffsetMeters': 0.}
            for side in ('left', 'right')
        ],
        'soleContacts': [
            {'joints': [f'{side}_knee', f'{side}_ankle', f'{side}_foot'],
             'normal': [0., 1., 0.]}
            for side in ('left', 'right')
        ],
    }
    return {
        'jointNames': names, 'fps': 25., 'frames': frames,
        'footRestPitchRadians': {'left': 0., 'right': 0.},
        'sourceFootSupportEvidence': {
            'bodySupport': support, 'contacts': contacts,
            'footPatchEvidence': {'available': True, 'feet': {
                side: {'states': ['full_sole'] * (frame_count - 1) + ['unknown']}
                for side in ('left', 'right')
            }},
            '_fitFrameStateIndices': list(range(frame_count)),
            '_fitFrameCount': frame_count,
        },
    }


def test_support_geometry_does_not_plant_unknown_endpoint_frame():
    payload = _timed_sole_support_payload()
    names = payload['jointNames']
    # This is an unobserved endpoint, so reconstructed ankle drift and a
    # changed shoe pitch there cannot be promoted into a support failure.
    payload['frames'][-1]['joints']['left_ankle'][0] = .008
    payload['frames'][-1]['joints']['left_foot'][0] = .195

    report = validate_support_geometry(payload)

    assert report['passed'], report
    assert report['activeContactFrameCountByJoint']['left_ankle'] == 82
    assert report['maximumStationaryJointRangeMeters'] < 1e-9
    assert report['maximumSurfaceErrorMeters'] < 1e-9


def test_support_geometry_keeps_strict_drift_gate_during_active_contact():
    payload = _timed_sole_support_payload()
    names = payload['jointNames']
    for name in ('left_ankle', 'left_foot'):
        payload['frames'][40]['joints'][name][0] += .006

    report = validate_support_geometry(payload)

    assert not report['passed']
    assert 'supported_body_moves' in report['rejectionReasons']
    assert report['maximumStationaryJointRangeMeters'] > .005


def test_support_geometry_checks_stationarity_per_distinct_contact_anchor():
    payload = _timed_sole_support_payload()
    contacts = payload['sourceFootSupportEvidence']['contacts']
    for side in ('left', 'right'):
        name = f'{side}_foot'
        ankle_name = f'{side}_ankle'
        contacts[:] = [contact for contact in contacts if not contact['jointName'].startswith(side)]
        contacts.extend([
            {'jointName': name, 'contactState': 'full_sole', 'contactMotion': 'stationary',
             'verticalOnly': False, 'anchorGroupId': f'{side}:foot:0',
             'ankleAnchorGroupId': f'{side}:ankle:0', '_fitFrameBounds': [0, 40],
             '_fitFrameCount': 83},
            {'jointName': name, 'contactState': 'full_sole', 'contactMotion': 'stationary',
             'verticalOnly': False, 'anchorGroupId': f'{side}:foot:1',
             'ankleAnchorGroupId': f'{side}:ankle:1', '_fitFrameBounds': [41, 81],
             '_fitFrameCount': 83},
        ])
        for frame in payload['frames'][41:82]:
            frame['joints'][name][2] += .1
            frame['joints'][ankle_name][2] += .1
            frame['joints'][f'{side}_knee'][2] += .1

    report = validate_support_geometry(payload)

    assert report['passed'], report
    assert report['maximumStationaryJointRangeMeters'] < 1e-9


def test_toe_only_contact_does_not_impose_full_sole_geometry_or_orientation():
    from exercise_motion_pkg.support_geometry import validate_supported_shoe_orientation

    payload = _timed_sole_support_payload(frame_count=2)
    source = payload['sourceFootSupportEvidence']
    for contact in source['contacts']:
        contact.update(contactState='toe_only', verticalOnly=False)
        contact['_fitFrameBounds'] = [0, 1]
    for side in ('left', 'right'):
        source['footPatchEvidence']['feet'][side]['states'] = ['toe_only', 'toe_only']
    # A planted toe can coexist with heel rise. Material whole-sole geometry
    # must not flatten this pose or judge its ankle-to-toe line as a full sole.
    payload['frames'][0]['joints']['left_ankle'][1] = .04
    names = payload['jointNames']
    evidence = {**source['bodySupport'], **source}
    errors = geometry_errors(
        np.asarray([[frame['joints'][name] for name in names]
                    for frame in payload['frames']]), names, evidence)
    np.testing.assert_allclose(errors[:, :2], 0.)

    report = validate_supported_shoe_orientation(payload)

    assert report == {'required': False, 'passed': True,
                      'reason': 'no_active_full_sole_contact'}


def test_timed_foot_patch_preserves_independent_untimed_torso_support():
    payload = _timed_sole_support_payload()
    support = payload['sourceFootSupportEvidence']['bodySupport']
    support['stationaryJoints'].append('pelvis')
    payload['jointNames'].append('pelvis')
    for frame in payload['frames']:
        frame['joints']['pelvis'] = [0., 1., 0.]
    report = validate_support_geometry(payload)
    assert report['passed'], report

    payload['frames'][40]['joints']['pelvis'][0] += .006
    report = validate_support_geometry(payload)
    assert not report['passed']
    assert 'supported_body_moves' in report['rejectionReasons']


def test_dense_playback_support_masks_follow_stored_contact_clock():
    from exercise_motion_pkg.support_geometry import support_contact_masks

    payload = _timed_sole_support_payload()
    source = payload['sourceFootSupportEvidence']
    evidence = {**source['bodySupport'], **source}
    positions = np.arange(83 * 4 - 3, dtype=float) / 4.
    masks, _ = support_contact_masks(
        evidence, payload['jointNames'], len(positions), frame_positions=positions)
    left_foot = payload['jointNames'].index('left_foot')
    assert masks[np.flatnonzero(positions == 81.)[0], left_foot]
    assert not masks[np.flatnonzero(positions == 81.25)[0], left_foot]
    assert not masks[np.flatnonzero(positions == 82.)[0], left_foot]


def test_support_timing_scope_is_per_joint_for_raw_contact_and_legacy_torso():
    from exercise_motion_pkg.support_geometry import support_contact_masks

    names = ['left_ankle', 'left_foot', 'pelvis']
    evidence = {
        'required': True,
        'status': 'confirmed',
        'stationaryJoints': names,
        'contacts': [{'jointName': 'left_foot', 'contactState': 'full_sole',
                      'contactMotion': 'stationary', 'verticalOnly': False,
                      'startRatio': .25, 'endRatio': .75}],
    }

    masks, _ = support_contact_masks(evidence, names, 5)
    timed_masks, _ = support_contact_masks(
        evidence, names, 5, frame_positions=np.arange(5, dtype=float))
    np.testing.assert_array_equal(timed_masks, masks)

    np.testing.assert_array_equal(masks[:, names.index('left_foot')],
                                  [False, True, True, True, False])
    np.testing.assert_array_equal(masks[:, names.index('left_ankle')],
                                  [False, True, True, True, False])
    np.testing.assert_array_equal(masks[:, names.index('pelvis')], np.ones(5, dtype=bool))


def test_timed_contact_without_sole_state_does_not_expand_legacy_sole_to_whole_clip():
    from exercise_motion_pkg.support_geometry import (
        full_sole_contact_masks, validate_supported_shoe_orientation,
    )

    names = ['left_knee', 'left_ankle', 'left_foot',
             'right_knee', 'right_ankle', 'right_foot']
    evidence = {
        'soleContacts': [
            {'joints': ['left_knee', 'left_ankle', 'left_foot'], 'normal': [0., 1., 0.]},
            {'joints': ['right_knee', 'right_ankle', 'right_foot'], 'normal': [0., 1., 0.]},
        ],
        'contacts': [{'jointName': 'left_foot', 'contactMotion': 'stationary',
                      '_fitFrameBounds': [0, 0], '_fitFrameCount': 2}],
    }

    masks = full_sole_contact_masks(evidence, names, 2)

    assert not masks[:, names.index('left_ankle')].any()
    assert not masks[:, names.index('left_foot')].any()
    assert masks[:, names.index('right_ankle')].all()
    assert masks[:, names.index('right_foot')].all()

    frames = []
    for _ in range(2):
        frames.append({'joints': dict(zip(names, [
            [0., 1., 0.], [0., 0., 0.], [.2, 0., 0.],
            [0., 1., .4], [0., 0., .4], [.2, 0., .4],
        ])), 'boneSides': {
            'left_ankle->left_foot': [0., 0., 1.],
            'right_ankle->right_foot': [0., 0., 1.],
        }})
    payload = {
        'jointNames': names, 'frames': frames,
        'footRestPitchRadians': {'left': 0., 'right': 0.},
        'sourceFootSupportEvidence': {
            'bodySupport': {
                'required': True, 'status': 'confirmed',
                'stationaryJoints': ['left_ankle', 'left_foot',
                                     'right_ankle', 'right_foot'],
                'soleContacts': evidence['soleContacts'],
            },
            'contacts': evidence['contacts'],
        },
    }
    orientation = validate_supported_shoe_orientation(payload)
    assert not orientation['passed']
    assert orientation['reason'] == 'sole_contact_timing_unresolved'
    assert orientation['unresolvedSides'] == ['left']


def test_dense_support_geometry_still_checks_untimed_torso_plane():
    payload = _timed_sole_support_payload()
    support = payload['sourceFootSupportEvidence']['bodySupport']
    support['stationaryJoints'].extend(['pelvis', 'spine'])
    support['coplanarGroups'].append({
        'joints': ['pelvis', 'spine'], 'normal': [0., 1., 0.],
    })
    names = payload['jointNames'] + ['pelvis', 'spine']
    payload['jointNames'] = names
    for frame in payload['frames']:
        frame['joints'].update(pelvis=[0., 1., 0.], spine=[.1, 1., 0.])
    stored = np.asarray([[frame['joints'][name] for name in names]
                         for frame in payload['frames']])
    positions = np.arange((len(stored) - 1) * 4 + 1, dtype=float) / 4.
    dense = stored[np.clip(np.rint(positions).astype(int), 0, len(stored) - 1)]
    dense[np.flatnonzero(positions == 40.5)[0], names.index('spine'), 1] += .01

    report = validate_support_geometry(
        payload, dense, names, frame_positions=positions)

    assert not report['passed']
    assert 'support_surface_geometry_mismatch' in report['rejectionReasons']


def test_support_projection_repairs_reference_before_final_fit():
    from time import monotonic
    from exercise_motion_pkg.controlled_motion import FixedRig
    from exercise_motion_pkg.support_geometry import calibrate_support_pose, initialize_supported_motion
    fixture = json.loads((Path(__file__).parent/'fixtures/sequence_stabilization_stance.json').read_text())
    names = list(fixture['joints'])
    points = np.tile([fixture['joints'][n] for n in names], (8, 1, 1))
    rig = FixedRig(points, names)
    foot = names.index('left_foot')
    rig.initial[:, rig.slots[foot]] += np.linspace(-.1, .1, 8)
    original = rig.decode(rig.initial)
    contact_names = ['left_ankle', 'left_foot', 'right_ankle', 'right_foot']
    evidence = {'required': True, 'status': 'confirmed', 'stationaryJoints': contact_names,
        'coplanarGroups': [{'joints': contact_names, 'normal': [0, 1, 0],
                           'planeOffsetMeters': float(original[:, names.index('left_ankle'), 1].mean())}]}
    pose, calibration = calibrate_support_pose(rig, original, evidence)
    assert pose is not None
    result = initialize_supported_motion(rig, original, evidence, pose, calibration, monotonic()+30)
    assert validate_support_geometry({'sourceFootSupportEvidence': {'bodySupport': evidence}}, result, names)['passed']
    from exercise_motion_pkg.anatomical_repair import repair_residuals
    assert np.max(repair_residuals(result, names)[0]) <= 1e-6


def test_plant_only_body_support_detects_feet_not_torso():
    from exercise_motion_pkg.support_geometry import plant_only_body_support
    feet = {'required': True, 'status': 'confirmed',
            'stationaryJoints': ['left_ankle', 'left_foot', 'right_ankle', 'right_foot']}
    assert plant_only_body_support(feet)
    torso = {**feet, 'stationaryJoints': ['pelvis', 'spine1', 'left_ankle']}
    assert not plant_only_body_support(torso)
    assert not plant_only_body_support({'required': True, 'status': 'unknown',
                                        'stationaryJoints': feet['stationaryJoints']})


def test_contact_plant_projection_clears_millimeter_scale_support_error():
    """Regression: support init often stopped ~2 mm off; plant polish must hit 0.5 mm."""
    from exercise_motion_pkg.controlled_motion import FixedRig, project_contact_plant_coordinates
    from exercise_motion_pkg.rig_playback import rig_contact_targets
    fixture = json.loads((Path(__file__).parent/'fixtures/sequence_stabilization_stance.json').read_text())
    names = list(fixture['joints'])
    points = np.tile([fixture['joints'][n] for n in names], (8, 1, 1))
    rig = FixedRig(points, names)
    points = rig.decode(rig.initial)
    feet = [names.index('left_foot'), names.index('right_foot')]
    pinned = np.zeros(points.shape[:2], dtype=bool)
    pinned[:, feet] = True
    targets, _ = rig_contact_targets(points, names, pinned, rig.offsets)
    # Leave a multi-millimeter plant error like incomplete support projection.
    shifted = rig.initial.copy()
    shifted[:, :3] += [0.003, 0.0, 0.002]
    before = float(np.max(np.linalg.norm((rig.decode(shifted) - targets)[pinned], axis=-1)))
    assert before > 0.0005
    planted = project_contact_plant_coordinates(shifted, rig, pinned, targets, max_nfev=40)
    after = float(np.max(np.linalg.norm((rig.decode(planted) - targets)[pinned], axis=-1)))
    assert after < 0.0005, (before, after)


def test_contact_plant_projection_holds_interpolated_playback_plants():
    """Keyframe plants can still skate between samples under rotation interpolation."""
    from exercise_motion_pkg.controlled_motion import (
        FixedRig, project_contact_plant_coordinates,
        project_interval_playback_plants, _playback_contact_sample_error,
        _playback_failing_intervals)
    from exercise_motion_pkg.rig_playback import PLAYBACK_CONTACT_LIMIT_METERS, rig_contact_targets
    fixture = json.loads((Path(__file__).parent/'fixtures/sequence_stabilization_stance.json').read_text())
    names = list(fixture['joints'])
    points = np.tile([fixture['joints'][n] for n in names], (8, 1, 1))
    # Longer clip so a per-interval TRF would be expensive if not gated.
    points = np.concatenate([points, points, points, points], axis=0)
    rig = FixedRig(points, names)
    points = rig.decode(rig.initial)
    feet = [names.index('left_foot'), names.index('right_foot')]
    pinned = np.zeros(points.shape[:2], dtype=bool)
    pinned[:, feet] = True
    targets, _ = rig_contact_targets(points, names, pinned, rig.offsets)
    shifted = rig.initial.copy()
    ankle = rig.slots[names.index('left_ankle')]
    # Alternate the source ankle orientation so keyframe-only planting leaves
    # an actual interpolation gap for the interval projector to repair.
    for frame_index in range(1, len(shifted) - 1):
        shifted[frame_index, ankle:ankle + 3] += [(-1) ** frame_index * .3, 0.0, .05]
    keyed = project_contact_plant_coordinates(shifted, rig, pinned, targets, max_nfev=40)
    before = _playback_contact_sample_error(keyed, rig, pinned, targets, cyclic=False)
    assert before > PLAYBACK_CONTACT_LIMIT_METERS
    assert _playback_failing_intervals(keyed, rig, pinned, targets, cyclic=False)
    started = __import__('time').monotonic()
    planted = project_interval_playback_plants(
        keyed, rig, pinned, targets, cyclic=False)
    elapsed = __import__('time').monotonic() - started
    after_key = float(np.max(np.linalg.norm((rig.decode(planted) - targets)[pinned], axis=-1)))
    after_play = _playback_contact_sample_error(planted, rig, pinned, targets, cyclic=False)
    assert after_key < PLAYBACK_CONTACT_LIMIT_METERS, (after_key, after_play)
    assert after_play < PLAYBACK_CONTACT_LIMIT_METERS, (before, after_play)
    assert not _playback_failing_intervals(planted, rig, pinned, targets, cyclic=False)
    # Coupled mid-sample TRF is heavier than a root-only scan, but must stay
    # well under a dense clip-wide plant solve on this fixture.
    assert elapsed < 25.0, elapsed


def test_contiguous_failing_interval_runs_group_neighbors():
    from exercise_motion_pkg.controlled_motion import (
        _contiguous_interval_runs, _hermite_stencil_frames)
    assert _contiguous_interval_runs([]) == []
    assert _contiguous_interval_runs([3]) == [(3, 3)]
    assert _contiguous_interval_runs([1, 2, 3, 7, 8, 10]) == [(1, 3), (7, 8), (10, 10)]
    # Mid-samples on [0,1] depend on tangent neighbors including frame 2.
    assert _hermite_stencil_frames([0], 8, cyclic=False) == [0, 1, 2]
    assert _hermite_stencil_frames([0], 8, cyclic=True) == [0, 1, 2, 7]
    from exercise_motion_pkg.controlled_motion import (
        FixedRig, apply_supported_floor_clearance, _playback_contact_sample_error)
    from exercise_motion_pkg.rig_playback import PLAYBACK_CONTACT_LIMIT_METERS, rig_contact_targets
    fixture = json.loads((Path(__file__).parent/'fixtures/sequence_stabilization_stance.json').read_text())
    names = list(fixture['joints'])
    points = np.tile([fixture['joints'][n] for n in names], (8, 1, 1))
    rig = FixedRig(points, names)
    points = rig.decode(rig.initial)
    feet = [names.index('left_foot'), names.index('right_foot')]
    pinned = np.zeros(points.shape[:2], dtype=bool)
    pinned[:, feet] = True
    targets, _ = rig_contact_targets(points, names, pinned, rig.offsets)
    floor = float(points[:, feet, 1].min())
    dipped = rig.initial.copy()
    dipped[:, 1] -= 0.003
    restored, lift = apply_supported_floor_clearance(
        dipped, rig, pinned, targets, floor, cyclic=False)
    assert lift > 0
    key = float(np.max(np.linalg.norm((rig.decode(restored) - targets)[pinned], axis=-1)))
    play = _playback_contact_sample_error(restored, rig, pinned, targets, cyclic=False)
    assert key < PLAYBACK_CONTACT_LIMIT_METERS
    assert play < PLAYBACK_CONTACT_LIMIT_METERS


def test_floor_correction_clears_rendered_shoe_when_joint_centres_are_clear():
    from exercise_motion_pkg.controlled_motion import (
        FixedRig, _sampling_payload, apply_supported_floor_clearance,
    )
    from exercise_motion_pkg.rig_playback import free_material_floor_clearance_lift

    fixture = json.loads((Path(__file__).parent / 'fixtures/sequence_stabilization_stance.json').read_text())
    names = list(fixture['joints'])
    points = np.tile([fixture['joints'][name] for name in names], (8, 1, 1))
    points[:, :, 1] += 1.2
    ankle, toe = names.index('left_ankle'), names.index('left_foot')
    points[:, ankle] = [points[0, ankle, 0], .12, points[0, ankle, 2]]
    points[:, toe] = [points[0, ankle, 0] + .021, .001, points[0, ankle, 2]]
    rig = FixedRig(points, names)
    points = rig.decode(rig.initial)
    floor = 0.
    pinned = np.zeros(points.shape[:2], dtype=bool)
    reference = {
        'jointNames': names, 'fps': 30., 'renderFloorY': floor,
        'footRestPitchRadians': {},
        'frames': [{'timeSec': index / 30., 'joints': dict(zip(names, row.tolist()))}
                   for index, row in enumerate(points)],
        'fixedRig': _sampling_payload(rig, rig.initial),
    }
    assert points[:, :, 1].min() > floor
    before = free_material_floor_clearance_lift(reference, pinned, cyclic=False)
    assert before > .001

    corrected, lift = apply_supported_floor_clearance(
        rig.initial, rig, pinned, points, floor, material_reference=reference)

    assert lift >= before - 1e-9
    expected = rig.initial.copy()
    expected[:, 1] += lift
    np.testing.assert_allclose(corrected, expected, atol=1e-12)
    reference['fixedRig'] = _sampling_payload(rig, corrected)
    assert free_material_floor_clearance_lift(reference, pinned, cyclic=False) < 1e-9

def test_observed_knee_material_floor_uses_region_and_retains_clearance():
    from exercise_motion_pkg.render_geometry import knee_support_region
    from exercise_motion_pkg.support_geometry import geometry_errors
    names = ['pelvis','neck','left_hip','right_hip','left_knee','left_ankle']
    points = np.array([[[0.,.6,0.],[0.,1.,0.],[-.1,.6,0.],[.1,.6,0.],
                        [-.1,.1,0.],[-.1,.1,.4]]])
    lengths = [.5,.4]
    sides = np.array([[1.,0.,0.]])
    region = knee_support_region(points,names,'left_knee',lengths=lengths,side_axes=sides)
    floor = float(region[:,:,1].min())
    evidence = {'stationaryJoints':['left_knee'], 'status':'confirmed','required':True,
                '_floorMaterialContacts':['left_knee'],'_renderFloorY':floor,
                '_materialLegSides':[{'left_knee->left_ankle':[1.,0.,0.]}],
                '_materialSegmentLengths':{'left':lengths}}
    assert np.max(abs(geometry_errors(points,names,evidence))) < 1e-12
    raised = points.copy(); raised[:,:,1] += .02
    assert np.max(geometry_errors(raised,names,evidence)) > .019
    lowered = points.copy(); lowered[:,:,1] -= .02
    assert np.min(geometry_errors(lowered,names,evidence)) < -.019
    # Source contact membership stays separate from material target/clearance.
    assert evidence['stationaryJoints'] == ['left_knee']
    # Native knee cap coefficient: .40 * max(.215*thigh,.225*shin).
    radius = max(.215*.5,.225*.4)*.40
    assert np.isclose(region[0,:18,1].min(), .1-radius)

def test_knee_material_region_matches_production_native_mesh_samples():
    from exercise_motion_pkg.render_geometry import knee_support_region
    fixture = json.loads((Path(__file__).parent/'fixtures/native_knee_material_regions.json').read_text())
    for sample in fixture['samples']:
        names = list(sample['joints'])
        points = np.array([[sample['joints'][name] for name in names]])
        for side in ('left','right'):
            region = knee_support_region(points,names,side+'_knee',
                lengths=sample['lengths'][side],
                side_axes=np.array([sample['sides'][side+'_knee->'+side+'_ankle']]),
                body_axes=np.array([sample['bodyAxes']]))
            np.testing.assert_allclose(region[:,:,1].min(),
                sample['nativeRegionMinimumY'][side],atol=1e-6,rtol=0.)


def test_coupled_support_anatomy_polish_keeps_ankle_gate_and_material_contacts():
    from time import monotonic
    from exercise_motion_pkg.controlled_motion import FixedRig, project_contact_plant_coordinates
    from exercise_motion_pkg.anatomical_repair import repair_residuals, repair_residual_dependencies
    from exercise_motion_pkg.support_geometry import (
        _floor_material_region, repair_supported_motion_anatomy)
    fixture = json.loads((Path(__file__).parent / 'fixtures/material_floor_anchor_conflict.json').read_text())
    points = np.array(fixture['points']); names = fixture['names']; evidence = fixture['evidence']
    evidence['_materialBodyAxes'] = np.array(evidence['_materialBodyAxes'])
    reference = np.array(fixture['anatomicalReference'])
    rig = FixedRig(points, names); rig.offsets[:] = fixture['offsets']; rig.initial[:] = fixture['coordinates']
    np.testing.assert_allclose(rig.decode(rig.initial), points, atol=1e-12)
    assert np.any(repair_residuals(points, names, reference=reference)[0] > 1e-6)
    dependencies = repair_residual_dependencies(rig, points, reference=reference)
    assert dependencies.shape[0] == repair_residuals(points, names, reference=reference)[0].shape[1]
    # Retained feasible targets for this anatomy-polish counterexample; target
    # calibration is tested independently rather than retargeted after solving.
    positions = {'left_knee': [0.15824319, -0.52126731, -0.07764391],
                 'right_knee': [0.16331782, -0.52192868, 0.10247262]}
    pinned = np.zeros(points.shape[:2], dtype=bool); targets = points.copy()
    for joint, target in positions.items():
        pinned[:, names.index(joint)] = True; targets[:, names.index(joint)] = target
    original_offsets = rig.offsets.copy()
    corrected, report = repair_supported_motion_anatomy(
        rig, points, evidence, np.array(fixture['supportPose']), {}, monotonic()+15,
        pinned=pinned, contact_targets=targets, articulation_reference=reference)
    projected = project_contact_plant_coordinates(
        rig.initial, rig, pinned, targets, max_nfev=40, deadline=monotonic()+10)
    corrected = rig.decode(projected)
    assert report['passed'], report
    assert not np.any(repair_residuals(corrected, names, reference=reference)[0] > 1e-6)
    assert np.linalg.norm((corrected-targets)[pinned], axis=-1).max() <= .001
    for joint in positions:
        region = _floor_material_region(corrected, names, evidence, joint, None)
        assert np.abs(region[:, :, 1].min(axis=1)-evidence['_renderFloorY']).max() <= .005
    np.testing.assert_array_equal(rig.offsets, original_offsets)


def test_coupled_anatomy_frame_timeout_is_atomic_and_success_commits(monkeypatch):
    from time import monotonic
    from exercise_motion_pkg import support_geometry
    from exercise_motion_pkg.controlled_motion import FixedRig

    fixture = json.loads((Path(__file__).parent / 'fixtures/material_floor_anchor_conflict.json').read_text())
    points = np.array(fixture['points']); names = fixture['names']
    reference = np.array(fixture['anatomicalReference'])
    for interrupted in (True, False):
        rig = FixedRig(points, names)
        rig.offsets[:] = fixture['offsets']; rig.initial[:] = fixture['coordinates']
        before = rig.initial.copy()

        def project(local, *args, **kwargs):
            local.initial[:, 0] += .1
            if interrupted:
                raise TimeoutError
            return local.decode(local.initial)

        monkeypatch.setattr(support_geometry, 'initialize_supported_motion', project)
        result, report = support_geometry.repair_supported_motion_anatomy(
            rig, points, fixture['evidence'], np.array(fixture['supportPose']), {},
            monotonic()+5, pinned=np.zeros(points.shape[:2], dtype=bool),
            contact_targets=points, articulation_reference=reference)
        assert report['attemptedFrameCount'] > 0
        assert report['timedOutFrameCount'] == (report['attemptedFrameCount'] if interrupted else 0)
        assert report['projectedFrameCount'] == (0 if interrupted else report['attemptedFrameCount'])
        if interrupted:
            np.testing.assert_array_equal(rig.initial, before)
            np.testing.assert_allclose(result, points, atol=1e-12)
        else:
            assert np.max(result[:, :, 0]-points[:, :, 0]) > .09


def test_explicit_policy_owns_shared_floor_height_and_not_source_angular_bounds():
    from exercise_motion_pkg.support_alignment import policy_alignment_errors, policy_alignment_dependencies
    from exercise_motion_pkg.controlled_motion import FixedRig, canonical_bilateral_reference
    from exercise_motion_pkg.physical_validation import source_articulation_reference_field
    from exercise_motion_pkg.bake_and_rank import baked_leg_articulation_preservation_metrics
    fixture = json.loads((Path(__file__).parent / 'fixtures/material_floor_anchor_conflict.json').read_text())
    points = np.array(fixture['points']); names = fixture['names']; evidence = fixture['evidence']
    evidence['_materialBodyAxes'] = np.array(evidence['_materialBodyAxes'])
    policy = {'arms': 'mirrored', 'legs': 'mirrored', 'torso': 'sagittal'}
    assert policy_alignment_errors(points, names, None).shape == (len(points), 0)
    assert policy_alignment_errors(points, names, {'legs': 'unconstrained'}).shape[1] == 0
    projected = canonical_bilateral_reference(points, names, policy)
    assert np.linalg.norm(policy_alignment_errors(points, names, policy)) > .01
    np.testing.assert_allclose(policy_alignment_errors(projected, names, policy), 0., atol=1e-12)
    rig = FixedRig(points, names)
    assert policy_alignment_dependencies(rig, policy).shape == (len(names)*3, rig.width)
    frames = [{'joints': dict(zip(names, row.tolist())),
               'sourceJoints': dict(zip(names, row.tolist())),
               'controlledArticulationReferenceJoints': dict(zip(names, source)),
               'supportCorrectedReferenceJoints': dict(zip(names, row.tolist()))}
              for row, source in zip(points, fixture['anatomicalReference'])]
    assert source_articulation_reference_field(frames) == 'controlledArticulationReferenceJoints'
    metric = baked_leg_articulation_preservation_metrics({'frames': frames, 'jointNames': names, 'fps': 30.})
    assert metric['referenceField'] == 'controlledArticulationReferenceJoints'
    del frames[1]['controlledArticulationReferenceJoints']
    assert source_articulation_reference_field(frames) == 'controlledArticulationReferenceJoints'
    invalid = baked_leg_articulation_preservation_metrics({'frames': frames, 'jointNames': names, 'fps': 30.})
    assert invalid['invalidSupportReference'] and not invalid['available']


def test_floor_material_fit_respects_contact_band_preserving_raw_and_other_rows():
    from exercise_motion_pkg.render_geometry import knee_support_region
    from exercise_motion_pkg.support_geometry import geometry_constraint_errors, TOLERANCE_METERS
    names = ['pelvis','neck','left_hip','right_hip','left_knee','left_ankle','right_knee']
    pose = np.array([[[0.,.6,0.],[0.,1.,0.],[-.1,.6,0.],[.1,.6,0.],
                      [-.1,.1,0.],[-.1,.1,.4],[.1,.101,0.]]])
    lengths = [.5,.4]
    region = knee_support_region(pose,names,'left_knee',lengths=lengths,side_axes=np.array([[1.,0.,0.]]))
    evidence = {'stationaryJoints':['left_knee','right_knee'],'status':'confirmed','required':True,
                'coplanarGroups':[{'joints':['left_knee','right_knee'],'normal':[0.,1.,0.]}],
                '_floorMaterialContacts':['left_knee'],'_renderFloorY':float(region[:,:,1].min()),
                '_materialLegSides':[{'left_knee->left_ankle':[1.,0.,0.]}],
                '_materialSegmentLengths':{'left':lengths}}
    gaps = np.array([0.,.003657,.006,-.002])
    points = np.repeat(pose,len(gaps),axis=0)
    points[:,:,1] += gaps[:,None]
    raw = geometry_errors(points,names,evidence)
    fitted = geometry_constraint_errors(points,names,evidence)
    np.testing.assert_allclose(raw[:,-1],gaps,atol=1e-12)
    np.testing.assert_allclose(fitted[:,-1],[0.,0.,.001,-.002],atol=1e-12)
    np.testing.assert_array_equal(fitted[:,:-1],raw[:,:-1])
    np.testing.assert_array_equal(geometry_errors(points,names,evidence),raw)
    assert abs(raw[2,-1]) > TOLERANCE_METERS  # Validator still rejects the outside gap.
    assert raw[1,-1] > .0025  # Static calibration still sees its stricter raw error.


def test_supported_range_baseline_transports_free_motion_from_corrected_anchor():
    from exercise_motion_pkg.controlled_motion import support_joint_range_preserved
    from exercise_motion_pkg.physical_validation import angles
    from exercise_motion_pkg.support_geometry import moving_support_articulations

    names = ['left_hip', 'left_shoulder', 'left_elbow', 'pelvis', 'right_shoulder']
    theta = np.deg2rad(np.linspace(30., 70., 12))
    drift = np.deg2rad(np.linspace(10., -10., 12))
    raw = np.zeros((12, len(names), 3))
    raw[:, 1, 0] = np.linspace(0., .03, 12)
    raw[:, 0] = raw[:, 1] + np.c_[np.sin(drift), -np.cos(drift), np.zeros(12)]
    raw[:, 2] = raw[:, 1] + np.c_[np.sin(theta), -np.cos(theta), np.zeros(12)]
    corrected = np.zeros_like(raw)
    corrected[:, 0] = [0., -1., 0.]
    corrected[:, 2] = raw[:, 2] - raw[:, 1]
    evidence = {'stationaryJoints': ['pelvis', 'left_shoulder', 'right_shoulder']}
    tracks = moving_support_articulations(
        raw, names, evidence, support_corrected_points=corrected,
        constraint_endpoints=['left_shoulder'])
    label, columns, baseline = tracks[0]
    actual = angles(*(corrected[:, j] for j in columns))
    assert label == 'left_shoulder'
    assert support_joint_range_preserved({label: np.ptp(actual) / np.ptp(baseline)})
    raw_track = moving_support_articulations(raw, names, evidence)[0][2]
    assert not support_joint_range_preserved({label: np.ptp(actual) / np.ptp(raw_track)})

    # Real distal ROM loss still fails; corrected body geometry is unchanged.
    reduced = corrected.copy()
    reduced_theta = np.deg2rad(np.linspace(40., 60., 12))
    reduced[:, 2] = np.c_[np.sin(reduced_theta), -np.cos(reduced_theta), np.zeros(12)]
    reduced_track = angles(*(reduced[:, j] for j in columns))
    assert not support_joint_range_preserved(
        {label: np.ptp(reduced_track) / np.ptp(baseline)})

    # A held knee does not make its moving proximal hip a body-frame axis,
    # even when a separate torso support frame is also present.
    leg_names = ['left_hip', 'left_knee', 'left_ankle',
                 'pelvis', 'left_shoulder', 'right_shoulder']
    hip_angle = np.deg2rad(np.linspace(30., 90., 12))
    leg_raw = np.zeros((12, len(leg_names), 3))
    leg_raw[:, 0] = np.c_[np.sin(hip_angle), np.cos(hip_angle), np.zeros(12)]
    leg_raw[:, 2] = [0., -1., 0.]
    leg_corrected = leg_raw.copy()
    shrunken = np.deg2rad(np.linspace(30., 40., 12))
    leg_corrected[:, 0] = np.c_[np.sin(shrunken), np.cos(shrunken), np.zeros(12)]
    leg_evidence = {'stationaryJoints': [
        'left_knee', 'pelvis', 'left_shoulder', 'right_shoulder']}
    raw_knee = moving_support_articulations(leg_raw, leg_names, leg_evidence)[0]
    knee = moving_support_articulations(
        leg_raw, leg_names, leg_evidence, support_corrected_points=leg_corrected,
        constraint_endpoints=leg_evidence['stationaryJoints'])[0]
    assert knee[0] == raw_knee[0] == 'left_knee'
    np.testing.assert_array_equal(knee[2], raw_knee[2])
    shortened = angles(*(leg_corrected[:, j] for j in knee[1]))
    assert not support_joint_range_preserved(
        {knee[0]: np.ptp(shortened) / np.ptp(knee[2])})
def test_coupled_support_schedules_source_hinge_errors_with_valid_anatomy(monkeypatch):
    import json
    from pathlib import Path
    from time import monotonic
    from scipy.spatial.transform import Rotation
    from exercise_motion_pkg import controlled_motion as motion, support_geometry
    from exercise_motion_pkg.anatomical_repair import repair_residuals

    fixture = json.loads((Path(__file__).parent / 'fixtures/sequence_stabilization_stance.json').read_text())
    names = list(fixture['joints'])
    pose = np.asarray([fixture['joints'][name] for name in names])
    for side in ('left', 'right'):
        knee = names.index(side + '_knee')
        distal = [names.index(side + '_' + part) for part in ('ankle', 'foot')]
        pose[distal] = Rotation.from_rotvec([.9, 0., 0.]).apply(pose[distal] - pose[knee]) + pose[knee]
    rig = motion.FixedRig(np.asarray([pose] * 7), names)
    reference = rig.decode(rig.initial)
    observed = reference.copy()
    knee, hip = [names.index('left_' + part) for part in ('knee', 'hip')]
    axis = reference[0, knee] - reference[0, hip]
    axis /= np.linalg.norm(axis)
    for part in ('ankle', 'foot'):
        joint = names.index('left_' + part)
        observed[:, joint] = Rotation.from_rotvec(axis * .24).apply(
            observed[:, joint] - observed[:, knee]) + observed[:, knee]
    assert repair_residuals(observed, names, reference=reference)[0].max() == 0.
    parent, bend, sine = motion.hinge_coordinates(reference, names)
    reliable = motion.source_hinge_reliability(parent, bend, sine, 30.)
    rows = motion.reliable_knee_hinge_residuals(observed, names, parent, bend, reliable)
    assert rows[:, 0].min() > 30. and not rows[:, 1].any()
    assert motion.reliable_knee_hinge_dependencies(rig).shape == (2, rig.width)
    rig.initial[:] = motion.FixedRig(observed, names).initial
    attempts = []

    def record_projection(local, original, *args, angular_reference=None, frame_positions=None, **kwargs):
        np.testing.assert_array_equal(angular_reference, reference)
        attempts.extend(frame_positions.tolist())
        return original

    monkeypatch.setattr(support_geometry, 'initialize_supported_motion', record_projection)
    _, report = support_geometry.repair_supported_motion_anatomy(
        rig, observed, {'stationaryJoints': ['left_knee', 'right_knee']}, pose, {}, monotonic() + 10.,
        pinned=np.zeros(observed.shape[:2], dtype=bool), contact_targets=observed,
        articulation_reference=reference, angular_reference=reference)
    assert attempts == list(range(7))
    assert not report['passed'] and len(report['remainingHingeEvents']) == 7
