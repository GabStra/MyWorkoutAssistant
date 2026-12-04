import copy
import json

import numpy as np
import pytest

from exercise_motion_pkg.equipment_constraints import calibrated_grip_constraint, validate_grip
from exercise_motion_pkg.bake_and_rank import exercise_motion_contract_requires_rigid_paired_hands
from exercise_motion_pkg.controlled_motion import fit_controlled_motion, can_reuse_controlled_motion
from exercise_motion_pkg.rig_playback import validate_rig_playback
from test_controlled_motion_pipeline import accepted_payload


def test_conditional_two_contact_pose_retains_twist_and_distance_error():
    from scipy.spatial.transform import Rotation
    from exercise_motion_pkg.equipment_constraints import conditional_two_contact_poses

    local = np.array([[.1, .2, -.3], [.5, .2, -.3]])
    reference = Rotation.from_euler("x", [[0.], [.7], [1.4]])
    swing = Rotation.from_euler("z", [[0.], [.3], [-.4]])
    expected = swing * reference
    translation = np.array([[1., 2., 3.], [-2., 1., 4.], [3., -1., 2.]])
    world = np.stack([expected.apply(np.tile(p, (3, 1)))+translation
                      for p in local], axis=1)
    fit = conditional_two_contact_poses(local, world, reference.as_quat())
    np.testing.assert_allclose(fit["translations"], translation, atol=1e-14)
    np.testing.assert_allclose(Rotation.from_quat(fit["quaternionsXYZW"]).as_matrix(),
                               expected.as_matrix(), atol=1e-14)
    np.testing.assert_allclose(fit["contactResiduals"], 0., atol=1e-14)
    world[:, 1] += expected.apply(np.tile([.06, 0., 0.], (3, 1)))
    fit = conditional_two_contact_poses(local, world, reference.as_quat())
    np.testing.assert_allclose(np.linalg.norm(fit["contactResiduals"], axis=2), .03)
    assert not fit["twistObserved"] and not fit["admitted"]
    with pytest.raises(ValueError, match="degenerate"):
        conditional_two_contact_poses(local, np.zeros_like(world), reference.as_quat())
    with pytest.raises(ValueError, match="antipodal"):
        conditional_two_contact_poses(local, local[::-1][None], [[0., 0., 0., 1.]])


def test_constant_target_elimination_detects_fixed_body_obstruction():
    from exercise_motion_pkg.equipment_constraints import constant_target_obstruction

    blocked = constant_target_obstruction([.125, .25, .375], .0625)
    assert blocked["intervalEmpty"]
    assert blocked["targetLower"] == .3125
    assert blocked["targetUpper"] == .1875
    assert blocked["unavoidableWorstDeficit"] == .0625
    # Translation changes the target interval, not the physical obstruction.
    shifted = constant_target_obstruction([1.125, 1.25, 1.375], .0625)
    assert shifted["unavoidableWorstDeficit"] == blocked["unavoidableWorstDeficit"]
    boundary = constant_target_obstruction([.125, .25], .0625)
    assert not boundary["intervalEmpty"]
    assert boundary["targetLower"] == boundary["targetUpper"]
    assert not boundary["admitted"]
    for samples, tolerance in [([], .1), ([np.nan], .1), ([1], -1),
                               ([1], True), ([[1]], .1), ([1], np.inf)]:
        with pytest.raises(ValueError):
            constant_target_obstruction(samples, tolerance)


def test_available_grip_calibration_round_trip_preserves_identity_and_authority():
    names = ['left_wrist', 'right_wrist', 'left_hand', 'right_hand']
    points = np.array([[[0., 0., 0.], [.2, 0., 0.],
                        [0., 0., 0.], [.5, 0., 0.]]])
    supplied = {
        'handRelationship': 'rigid_pair', 'available': True,
        'endpointPair': names[:2], 'distanceMeters': .2,
        'toleranceMeters': .003, 'distanceSource': 'measured_fixture',
        'evidence': {'sourceVideoSha256': 'fixture'},
    }
    restored = calibrated_grip_constraint(
        {'equipmentConstraints': supplied}, points, names)
    assert restored == supplied
    assert validate_grip(points, names, restored)['passed']
    points[0, 1, 0] += .004
    assert not validate_grip(points, names, restored)['passed']
    restored['evidence']['sourceVideoSha256'] = 'changed'
    assert supplied['evidence']['sourceVideoSha256'] == 'fixture'


def test_available_grip_calibration_does_not_invent_missing_authority():
    points = np.array([[[0., 0., 0.], [.2, 0., 0.]]])
    with pytest.raises(ValueError, match='calibration requires'):
        calibrated_grip_constraint(
            {'equipmentConstraints': {'handRelationship': 'rigid_pair',
                                      'available': True}},
            points, ['left_wrist', 'right_wrist'])


def test_independent_and_single_implements_override_hand_support():
    for contract in [
        {'implementSupportMode': 'hands_only', 'requiredEquipment': ['dumbbells']},
        {'implementSupportMode': 'hands_only', 'handRelationship': 'single', 'requiredEquipment': ['barbell']},
        {'implementSupportMode': 'hands_only', 'handRelationship': 'independent'},
    ]:
        assert not exercise_motion_contract_requires_rigid_paired_hands(contract)
    assert exercise_motion_contract_requires_rigid_paired_hands({'handRelationship': 'rigid_pair'})
    assert exercise_motion_contract_requires_rigid_paired_hands({
        'implementSupportMode': 'hands_only', 'requiredEquipment': ['barbell']
    })


def test_grip_spacing_constraint_does_not_require_pose_symmetry_or_fixed_world_hands():
    names = ['left_wrist', 'right_wrist']
    points = np.array([[[0., 0., 0.], [1., 0., 0.]], [[0., 2., 0.], [0., 3., 0.]]])
    constraint = calibrated_grip_constraint({'equipmentConstraints': {'handRelationship': 'rigid_pair'}}, points, names)
    assert validate_grip(points, names, constraint)['passed']
    points[-1, 1, 1] += .2
    assert not validate_grip(points, names, constraint)['passed']
    assert validate_grip(points, names, {'handRelationship': 'independent'})['passed']


def test_rigid_pair_preserves_an_observed_front_behind_bar_axis():
    names = ['left_hand', 'right_hand']
    points = np.array([
        [[-.1, .7, .32], [.1, .7, -.32]],
        [[-.12, .8, .31], [.12, .8, -.31]],
    ])
    equipment = calibrated_grip_constraint(
        {'equipmentConstraints': {'handRelationship': 'rigid_pair'}}, points, names
    )
    result = validate_grip(points, names, equipment)
    assert result['passed']
    assert equipment['distanceSource'] == 'robust_reconstruction_estimate'
    assert np.all(points[:, 0, 2] > points[:, 1, 2])


def test_equipment_checked_in_fit_playback_and_reuse():
    payload = accepted_payload()
    payload.pop('fixedRig')
    payload.pop('controlledMotionFit')
    payload['equipmentConstraints'] = {'handRelationship': 'rigid_pair'}
    fitted, report = fit_controlled_motion(payload, timeout_seconds=10.)
    fitted['controlledMotionFit'] = report
    assert report['applied'], report
    assert report['checks']['equipment']
    assert validate_rig_playback(fitted)['equipment']['passed']
    assert can_reuse_controlled_motion(fitted)
    corrupted = copy.deepcopy(fitted)
    corrupted['equipmentConstraints']['distanceMeters'] += .2
    assert not can_reuse_controlled_motion(corrupted)
    assert not validate_rig_playback(corrupted)['passed']


def test_shared_object_attachment_uses_actual_playback_and_preserves_unknowns():
    payload = accepted_payload()
    names = payload['jointNames']
    points = np.asarray([[frame['joints'][name] for name in names]
                         for frame in payload['frames']])
    constraint = calibrated_grip_constraint(
        {'equipmentConstraints': {'handRelationship': 'rigid_pair'}}, points, names)
    constraint['sharedObject'] = {
        'geometryProvenance': 'inferred',
        'inferenceBasis': 'synthetic fixture only; not source measurement',
        'sourceObservations': {'objectDepth': None, 'handContactSurfacePixels': None},
        'attachmentToleranceMeters': 1e-6,
        'localContacts': {name: points[0, names.index(name)].tolist()
                          for name in constraint['endpointPair']},
        'poses': [{'translation': [0., 0., 0.], 'quaternionXYZW': [0., 0., 0., 1.]}
                  for _ in points],
    }
    payload['equipmentConstraints'] = json.loads(json.dumps(constraint))
    restored = calibrated_grip_constraint(payload, points, names)
    assert restored == constraint
    valid = validate_rig_playback(payload)
    assert valid['equipment']['attachment']['passed']
    assert not valid['equipment']['attachment']['sourceAdmissionEstablished']
    # A translated implement leaves every skeletal, spacing and timing input
    # unchanged. Only the attachment check must change.
    for pose in payload['equipmentConstraints']['sharedObject']['poses']:
        pose['translation'][0] = .2
    invalid = validate_rig_playback(payload)
    assert not invalid['passed']
    assert not invalid['equipment']['attachment']['passed']
    assert invalid['equipment']['maximumSpacingErrorMeters'] == valid['equipment']['maximumSpacingErrorMeters']
    spacing_only = copy.deepcopy(payload)
    del spacing_only['equipmentConstraints']['sharedObject']
    assert validate_rig_playback(spacing_only)['equipment']['passed']
    assert restored['sharedObject']['sourceObservations']['objectDepth'] is None


def test_shared_object_rotation_seam_and_missing_sampling_authority():
    from exercise_motion_pkg.equipment_constraints import sample_shared_object_contacts

    shared = {
        'geometryProvenance': 'inferred', 'inferenceBasis': 'synthetic rotation',
        'attachmentToleranceMeters': 1e-6,
        'localContacts': {'left_hand': [1., 0., 0.], 'right_hand': [-1., 0., 0.]},
        'poses': [
            {'translation': [0., 0., 0.], 'quaternionXYZW': [0., 0., 0., 1.]},
            {'translation': [0., 0., 0.], 'quaternionXYZW': [0., 0., 2**-.5, 2**-.5]},
        ],
    }
    samples = sample_shared_object_contacts(shared, [.5, 1.5, 2.], wrap=True)
    np.testing.assert_allclose(
        samples['left_hand'],
        [[2**-.5, 2**-.5, 0.], [2**-.5, 2**-.5, 0.], [1., 0., 0.]], atol=1e-12)
    points = np.stack(list(samples.values()), axis=1)
    constraint = {
        'handRelationship': 'rigid_pair', 'available': True,
        'endpointPair': list(samples), 'distanceMeters': 2.,
        'toleranceMeters': 1e-6, 'sharedObject': shared,
    }
    assert not validate_grip(points, list(samples), constraint)['passed']
    assert validate_grip(points, list(samples), constraint, cursors=[.5, 1.5, 2.], wrap=True)['passed']
    shared['geometryProvenance'] = 'measured'
    assert not validate_grip(points, list(samples), constraint, cursors=[.5, 1.5, 2.], wrap=True)['passed']
