import copy
import json

import numpy as np
import pytest

from exercise_motion_pkg.equipment_constraints import (
    calibrated_grip_constraint, validate_grip, validate_grip_keyframes,
)
from exercise_motion_pkg.bake_and_rank import exercise_motion_contract_requires_rigid_paired_hands
from exercise_motion_pkg.controlled_motion import fit_controlled_motion, can_reuse_controlled_motion
from exercise_motion_pkg.rig_playback import validate_rig_playback
from test_controlled_motion_pipeline import accepted_payload
from motion_rigid_pair_fixture import rigid_pair_payload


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


def _explicit_two_hand_implement_contract():
    return {
        "implementSupportMode": "hands_only",
        "handRelationship": "rigid_pair",
        "motionContext": {"primaryEquipment": {"type": "DUMBBELL"}},
    }


def _contract_grasp_payload():
    payload = accepted_payload()
    payload["exerciseMotionContract"] = _explicit_two_hand_implement_contract()
    payload["sourceObjectBinding"] = {
        key: "a" * 64 for key in
        ("sourceVideoSha256", "candidateSha256", "clockSha256")
    }
    pair = ["left_hand", "right_hand"]
    points = np.asarray([[frame["joints"][name] for name in payload["jointNames"]]
                         for frame in payload["frames"]])
    payload["equipmentConstraints"] = {
        "handRelationship": "rigid_pair", "available": True,
        "endpointPair": pair,
        "distanceMeters": float(np.linalg.norm(
            points[0, payload["jointNames"].index(pair[0])]
            - points[0, payload["jointNames"].index(pair[1])])),
        "toleranceMeters": .01,
        "sharedObject": {
            "geometryProvenance": "inferred",
            "inferenceBasis": "test fixture; inferred, not measured",
            "localContacts": {name: points[0, payload["jointNames"].index(name)].tolist()
                              for name in pair},
            "poses": [{"translation": [0., 0., 0.],
                       "quaternionXYZW": [0., 0., 0., 1.]}
                      for _ in payload["frames"]],
            "attachmentToleranceMeters": .01,
            "solidGeometry": {
                "version": 1, "provenance": "inferred",
                "inferenceBasis": "test fixture",
                "capsules": [{"start": [-.1, 0., 0.], "end": [.1, 0., 0.],
                              "radiusMeters": .01}],
            },
            "inferredGrasp": {
                "version": 1, "provenance": "inferred",
                "measuredFingerContacts": False,
                "orientationModel": "arm_bend_plane_v1",
                "sourceBinding": copy.deepcopy(payload["sourceObjectBinding"]),
                "contacts": {
                    name: {"side": side, "triangle": 0, "barycentric": [1., 0., 0.]}
                    for name, side in zip(pair, ("left", "right"))
                },
            },
        },
    }
    return payload


def test_retained_wood_knots_preserve_rigid_hand_spacing_without_a_prop():
    from pathlib import Path

    # These retained woodchopper knots include both hands but no complete rig.
    path = Path(__file__).parent / "fixtures" / "wood_knot_source_aware_reference.json"
    wood = json.loads(path.read_text())
    points = np.asarray(wood["joints"])
    names = wood["jointNames"]
    constraint = calibrated_grip_constraint(
        {"equipmentConstraints": {"handRelationship": "rigid_pair"}}, points, names)
    assert constraint["endpointPair"] == ["left_hand", "right_hand"]
    assert validate_grip(points, names, constraint)["passed"]


def test_rigid_pair_spacing_without_inferred_prop_at_keys_and_during_playback(rigid_pair_payload):
    payload = rigid_pair_payload
    names = payload["jointNames"]
    points = np.asarray([[frame["joints"][name] for name in names] for frame in payload["frames"]])
    assert np.ptp(points[:, names.index("left_hand"), :], axis=0).max() > .01
    constraint = payload["equipmentConstraints"]
    assert validate_grip(points, payload["jointNames"], constraint)["passed"]
    report = validate_grip(
        points, payload["jointNames"], constraint,
        frame_count=len(payload["frames"]), payload=payload)
    assert report["passed"]
    assert "attachment" not in report
    fit_report = validate_grip_keyframes(payload, points, payload["jointNames"], constraint)
    assert fit_report["passed"]
    playback = validate_rig_playback(payload)
    assert playback["equipment"]["passed"] is True
    assert playback["passed"] is True

    displaced_hand = copy.deepcopy(payload)
    for frame in displaced_hand["frames"]:
        frame["joints"]["left_hand"][0] += .2
    displaced_points = np.asarray([
        [frame["joints"][name] for name in payload["jointNames"]]
        for frame in displaced_hand["frames"]])
    assert not validate_grip(
        displaced_points, payload["jointNames"], constraint)["passed"]


def test_explicit_contract_requires_valid_object_grasp_binding_and_pose_clock():
    from exercise_motion_pkg.equipment_constraints import validate_contract_shared_object

    payload = _contract_grasp_payload()
    constraint = payload["equipmentConstraints"]
    validate_contract_shared_object(payload, constraint, frame_count=len(payload["frames"]))

    missing_grip = copy.deepcopy(payload)
    del missing_grip["equipmentConstraints"]["sharedObject"]["inferredGrasp"]["contacts"]["right_hand"]
    with pytest.raises(ValueError, match="both named material grip contacts"):
        validate_contract_shared_object(missing_grip, missing_grip["equipmentConstraints"],
                                        frame_count=len(missing_grip["frames"]))

    wrong_binding = copy.deepcopy(payload)
    wrong_binding["sourceObjectBinding"]["clockSha256"] = "b" * 64
    with pytest.raises(ValueError, match="valid source binding"):
        validate_contract_shared_object(wrong_binding, wrong_binding["equipmentConstraints"],
                                        frame_count=len(wrong_binding["frames"]))

    wrong_pose_count = copy.deepcopy(payload)
    wrong_pose_count["equipmentConstraints"]["sharedObject"]["poses"].pop()
    with pytest.raises(ValueError, match="pose clock"):
        validate_contract_shared_object(wrong_pose_count, wrong_pose_count["equipmentConstraints"],
                                        frame_count=len(wrong_pose_count["frames"]))

    missing_solid = copy.deepcopy(payload)
    del missing_solid["equipmentConstraints"]["sharedObject"]["solidGeometry"]
    with pytest.raises(KeyError):
        validate_contract_shared_object(missing_solid, missing_solid["equipmentConstraints"],
                                        frame_count=len(missing_solid["frames"]))

    malformed_object = copy.deepcopy(payload)
    malformed_object["equipmentConstraints"]["sharedObject"] = []
    with pytest.raises(ValueError, match="sharedObject must be an object"):
        validate_contract_shared_object(
            malformed_object, malformed_object["equipmentConstraints"],
            frame_count=len(malformed_object["frames"]))


def test_absent_or_nonexplicit_contract_keeps_legacy_rigid_pair_behavior():
    payload = accepted_payload()
    names = payload["jointNames"]
    points = np.asarray([[frame["joints"][name] for name in names]
                         for frame in payload["frames"]])
    constraint = calibrated_grip_constraint(
        {"equipmentConstraints": {"handRelationship": "rigid_pair"}}, points, names)
    assert validate_grip(points, names, constraint, payload=payload)["passed"]
    payload["exerciseMotionContract"] = {
        **_explicit_two_hand_implement_contract(),
        "handRelationship": "unknown",
    }
    assert validate_grip(points, names, constraint, payload=payload)["passed"]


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


def test_body_supported_rigid_bar_grip_inferred_from_stable_source_spacing():
    names = ['pelvis', 'left_hand', 'right_hand']
    stable = np.zeros((10, 3, 3))
    stable[:, 1] = [0.0, 0.2, -0.34]
    stable[:, 2] = [0.0, 0.2, +0.34]
    base_payload = {
        'equipmentConstraints': {'handRelationship': 'none'},
        'canonicalExecution': {'legs': 'mirrored', 'torso': 'sagittal', 'stance': 'stationary_bilateral'},
        'exerciseMotionContract': {
            'implementSupportMode': 'body_supported',
            'handRelationship': 'none',
            'motionContext': {'primaryEquipment': {'type': 'BARBELL'}},
            'bilateralExecution': {'legs': 'mirrored', 'torso': 'sagittal', 'stance': 'stationary_bilateral'},
        },
    }
    inferred = calibrated_grip_constraint(base_payload, stable, names)
    assert inferred['handRelationship'] == 'rigid_pair'
    assert inferred['available'] is True
    assert inferred['distanceSource'] == 'body_supported_rigid_bar_evidence'
    assert inferred['distanceMeters'] == pytest.approx(0.68, abs=1e-9)

    # Swinging/unstable hands must NOT be forced into a rigid bar grip.
    unstable = stable.copy()
    unstable[:, 2, 2] = np.linspace(0.10, 0.85, 10)
    rejected = calibrated_grip_constraint(base_payload, unstable, names)
    assert rejected['handRelationship'] == 'none'

    # Explicit independent/single equipment contracts must remain untouched.
    independent_payload = copy.deepcopy(base_payload)
    independent_payload['exerciseMotionContract']['handRelationship'] = 'independent'
    untouched = calibrated_grip_constraint(independent_payload, stable, names)
    assert untouched['handRelationship'] == 'none'



def test_independent_implements_are_bound_before_fit_and_survive_placement():
    from exercise_motion_pkg.equipment_scene import bind_scene
    from exercise_motion_pkg.scene_placement import normalize_scene_placement

    payload = accepted_payload()
    payload['exerciseMotionContract'] = {
        'motionContext': {'primaryEquipment': {'type': 'DUMBBELLS'}},
        'handRelationship': 'independent',
    }
    names = payload['jointNames']
    points = np.array([[f['joints'][name] for name in names] for f in payload['frames']])
    payload['equipmentConstraints'] = bind_scene(
        payload, points, names, {'handRelationship': 'independent'})
    placed = normalize_scene_placement(payload)
    assert 'scenePlacement' in placed
    serialized = json.loads(json.dumps(placed))
    assert validate_rig_playback(serialized)['equipment']['scene']['passed']
    items = serialized['equipmentConstraints']['scene']['objects']
    assert [list(item['contacts']) for item in items] == [['left_hand'], ['right_hand']]
    from exercise_motion_pkg.body_surface_geometry import body_surface_primitive_meshes
    meshes = body_surface_primitive_meshes(points, names)
    for side, item in zip(('left', 'right'), payload['equipmentConstraints']['scene']['objects']):
        palm = meshes[f'wearSegment:{side}_wrist->{side}_hand']['vertices']
        # The third native ring is the palm bulge, inside the displayed hand.
        centers = np.array([pose['translation'] for pose in item['poses']])
        np.testing.assert_allclose(centers, palm[:, 16:24].mean(axis=1), atol=1e-8)
    items[1]['poses'][2]['translation'][0] += .05
    assert not validate_rig_playback(serialized)['equipment']['passed']
    del serialized['equipmentConstraints']['scene']
    assert not validate_rig_playback(serialized)['equipment']['passed']


def test_posterior_bench_and_independent_weights_constrain_the_solve_and_replay():
    from scipy.spatial.transform import Rotation
    from exercise_motion_pkg.equipment_scene import (
        SceneRows, bind_scene, check_scene_contract, solved_equipment,
    )

    payload = accepted_payload()
    contract = {
        'motionContext': {'primaryEquipment': {'type': 'DUMBBELLS'}},
        'bodySupportDiscoveryHints': {'required': [{'surface': 'bench', 'region': 'torso'}]},
    }
    names = payload['jointNames']
    body = np.array([payload['frames'][0]['joints'][name] for name in names])
    points = np.tile(Rotation.from_euler('z', 70, degrees=True).apply(body), (7, 1, 1))
    bound = bind_scene({'exerciseMotionContract': contract}, points, names,
                       {'handRelationship': 'independent'})

    def grid(equipment, solving=False):
        return SceneRows(equipment['scene'], names, np.arange(7), 7, True, solving=solving)

    solver = grid(bound, True)
    assert len(solver.pads) == 2 and len(solver.free) == 2
    assert grid(bound).validate(points, None)['passed']
    lifted = points.copy()
    lifted[:, :, 1] += .06
    assert np.linalg.norm(solver.residual(lifted)) > np.linalg.norm(solver.residual(points))
    # The root solve already bound the stationary pads before moving the body.
    # Rebuilding hand tracks from that pose must not move its bench as well.
    rebound = bind_scene({'exerciseMotionContract': contract}, lifted, names,
                         {'handRelationship': 'independent'},
                         stationary_bench=[pad for pad, _, _ in solver.pads])
    assert grid(rebound).validate(lifted, None)['maximumPadContactErrorMeters'] > .04
    # Centering the weights on the new grip cannot conceal a loss of support.
    submitted = solved_equipment(bound, lifted, names)
    assert grid(submitted).validate(lifted, None)['maximumPadContactErrorMeters'] > .04
    collided = points.copy()
    collided[:, names.index('right_hand')] = collided[:, names.index('left_hand')]
    assert solver.residual(collided).min() < -.01
    submitted['scene']['objects'].pop()
    with pytest.raises(ValueError, match='incomplete posterior bench'):
        check_scene_contract(contract, submitted)


def test_free_hand_bench_uses_selected_wrist_motion_without_changing_observation():
    from exercise_motion_pkg.body_support_observation import POLICY_VERSION
    from exercise_motion_pkg.equipment_scene import bind_scene, SceneRows

    payload = accepted_payload()
    names = payload['jointNames']
    body = np.array([payload['frames'][0]['joints'][name] for name in names])
    points = np.tile(body, (8, 1, 1))
    points[:, names.index('right_hand'), 1] += np.linspace(0., .2, 8)
    digest = 'a' * 64
    observed = dict(source='exact_source_visual_support_observation', status='observed',
                    sourceVideoSha256=digest, policyVersion=POLICY_VERSION,
                    observation=dict(rightHand='stationary_support', rightHandContactSurface='bench'))
    frames = [dict(sourceTimeSec=i/30, joints=dict(
        left_wrist=[.2, .5], right_wrist=[.7, .8-i/25], nose=[.5, .15])) for i in range(10)]
    mapping = dict(schemaVersion=1, verified=True, mappingKind='selected_segment_to_parent_source',
                   selectedFrameClockReceiptSha256='b'*64, selectedSegmentSha256=digest,
                   parentSourceSha256='c'*64, selectedFrameLineage=[
                       dict(selectedFrameIndex=i, selectedFrameTimeSec=i/30,
                            parentSourceFrameIndex=100+i, parentSourceTimeSec=(100+i)/30)
                       for i in range(10)])
    source = dict(
        frames=[dict(sourceFrameIndex=i, sourceTimeSec=i/30) for i in range(102, 110)],
        exerciseMotionContract=dict(requiredEquipment=['DUMBBELL'], actingSide='right',
            bodySupportDiscoveryHints=dict(required=[dict(region='torso', surface='bench')])),
        sourceFootSupportEvidence=dict(sourceVideoSha256=digest, bodySupportObservation=observed),
        sourcePoseCameraReference=dict(sourceTimelineMapping=mapping),
        sourcePoseReference=dict(sourceVideoSha256=digest, frames=frames))
    constraint = dict(handRelationship='single')
    original = copy.deepcopy(source)
    bound = bind_scene(source, points, names, constraint)
    assert source == original
    pad = bound['scene']['objects'][-1]
    assert pad['supportJoints'] == ['left_hand'] and len(pad['poses']) == 1
    grid = SceneRows(bound['scene'], names, np.arange(8), 8, True)
    assert grid.validate(points, None)['maximumPadContactErrorMeters'] < 1e-8
    points[3, names.index('left_hand'), 0] += .04
    assert grid.validate(points, None)['maximumAttachmentErrorMeters'] >= .039
    mapping['selectedSegmentSha256'] = 'f' * 64
    with pytest.raises(ValueError, match='unverified bench support clock'):
        bind_scene(source, points, names, constraint, validation_candidate={'equipmentConstraints': bound})


def test_kneeling_brace_supports_ankle_and_knee_on_the_hand_pad():
    from exercise_motion_pkg.bench_contact import infer_hand_pad
    from exercise_motion_pkg.equipment_scene import SceneRows

    payload = accepted_payload()
    names = payload['jointNames']
    body = np.array([payload['frames'][0]['joints'][name] for name in names])
    for part, position in {
        'left_hand': [.5, .35, -.18], 'left_wrist': [.5, .43, -.18],
        'left_knee': [-.1, .4, -.18], 'left_ankle': [-.5, .4, -.18],
        'left_foot': [-.52, .26, -.18], 'right_ankle': [-.4, .08, .3],
        'right_foot': [-.3, .04, .3],
    }.items():
        body[names.index(part)] = position
    points = np.tile(body, (6, 1, 1))
    pad = infer_hand_pad(points, names, 'left_hand')
    assert set(pad['contacts']) == {'left_hand', 'left_knee', 'left_ankle'}
    grid = SceneRows(dict(version=1, provenance='inferred', objects=[pad]), names, np.arange(6), 6, True)
    for index, target in grid.targets:
        points[:, index] = target
    initial = grid.validate(points, None)
    assert initial['maximumPadContactErrorMeters'] < .003
    assert initial['minimumClearanceMeters'] < 0  # Shoe intersects the rear face.
    points[2, names.index('left_ankle'), 1] += .06
    assert grid.validate(points, None)['maximumPadContactErrorMeters'] > .05


def test_floor_support_conflict_needs_matching_source_and_complete_separation():
    from exercise_motion_pkg.acceptance import postprocess_geometry_rejections
    from exercise_motion_pkg.body_support_observation import POLICY_VERSION

    payload = accepted_payload()
    payload['renderFloorY'] = -2.
    payload['exerciseMotionContract'] = dict(bodySupportDiscoveryHints=dict(
        required=[dict(region='torso', surface='floor')]))
    digest = '3'*64
    payload['sourcePoseReference'] = dict(sourceVideoSha256=digest)
    payload['sourceFootSupportEvidence'] = dict(sourceVideoSha256=digest, bodySupportObservation=dict(
        status='observed', source='exact_source_visual_support_observation', policyVersion=POLICY_VERSION,
        sourceVideoSha256=digest, observation=dict(
            pelvis='stationary_support', upperBack='stationary_support',
            pelvisContactSurface='floor', upperBackContactSurface='floor', pelvisAndUpperBackSameSurface=True)))
    assert postprocess_geometry_rejections(payload, reusable=True) == ['torso_floor_support_conflict']
    payload['sourcePoseReference']['sourceVideoSha256'] = '4'*64
    assert 'torso_floor_support_conflict' not in postprocess_geometry_rejections(payload, reusable=True)
