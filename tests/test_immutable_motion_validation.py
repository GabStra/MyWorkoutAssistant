import copy

import numpy as np
import pytest


def _rig_candidate(motion):
    from exercise_motion_pkg import bake_and_rank as bake
    from exercise_motion_pkg.artifact_state import FULL_CLIP_BAKE
    from exercise_motion_pkg.rig_playback import sample_rig

    rig = {
        'jointNames': ['pelvis', 'spine3', 'left_collar', 'right_collar',
                       'left_shoulder', 'right_shoulder', 'left_elbow',
                       'right_elbow', 'left_wrist', 'right_wrist',
                       'left_hand', 'right_hand'],
        'rotationJointNames': ['pelvis', 'spine3', 'left_shoulder', 'right_shoulder',
                               'left_elbow', 'right_elbow', 'left_wrist', 'right_wrist',
                               'left_hand', 'right_hand'],
        'parents': [-1, 0, 1, 1, 2, 3, 4, 5, 6, 7, 8, 9],
        'order': list(range(12)),
        'offsets': [[0., 0., 0.], [0., .4, 0.], [-.08, .1, .02], [.08, .1, .02],
                    [0., .1, 0.], [0., .1, 0.], [0., .25, 0.], [0., .25, 0.],
                    [0., .24, 0.], [0., .24, 0.], [0., .08, 0.], [0., .08, 0.]],
        'interpolation': motion.INTERPOLATION,
        'coordinates': np.zeros((4, 3 + 3 * 10)).tolist(),
    }
    phase = np.arange(4) * (2. * np.pi / 4.)
    values = np.asarray(rig['coordinates'])
    values[:, :3] = np.column_stack([.01 * np.sin(phase), np.ones(4),
                                     .01 * np.cos(phase)])
    for part in range(10):
        values[:, 3 + 3 * part:6 + 3 * part] = np.column_stack([
            .03 * np.sin(phase + part * .02),
            .05 * np.cos(phase + part * .02),
            .02 * np.sin(phase),
        ])
    rig['coordinates'] = values.tolist()
    points = sample_rig(rig, np.arange(4))
    reference = {
        'sourceTimelineMapping': {
            'selectedSegmentSha256': 'a' * 64,
            'parentSourceSha256': 'b' * 64,
        },
        'sourcePose': {'frames': [{'sourceTimeSec': 0., 'joints': {'nose': [0., 0.]}}]},
        'coordinateReference': {'frames': [{'joints': {'pelvis': [0., 1., 0.]}}]},
        'camera': {'cameraRotation': np.eye(3).tolist()},
    }
    payload = {
        'kind': 'wearPreviewSkeleton', 'source': 'portable-validation-fixture',
        'fps': 30., 'frameCount': 4, 'jointNames': rig['jointNames'],
        'rootJoint': 'pelvis', 'renderFloorY': 0., 'groundContactMode': 'none',
        'elevatedSupportSurfaces': [], 'loop': {'enabled': False}, 'frames': [],
        'sourcePoseCameraReference': copy.deepcopy(reference),
        'sourceFootSupportEvidence': {'sourceVideoSha256': 'a' * 64},
        'sourceFootMarkerPrior': {'version': 1},
        'equipmentConstraints': {}, 'canonicalExecution': {},
        'fixedRig': copy.deepcopy(rig),
    }
    for index, row in enumerate(points):
        joints = dict(zip(rig['jointNames'], row.tolist()))
        payload['frames'].append({
            'timeSec': index / 30., 'sourceTimeSec': index / 30.,
            'sourceFrameIndex': index, 'inferenceFrameIndex': index,
            'sourceJoints': copy.deepcopy(joints),
            'controlledArticulationReferenceJoints': copy.deepcopy(joints),
            'joints': joints,
        })
    bake.artifact_state_for_baked_payload(
        payload, contract=None, selection_class=FULL_CLIP_BAKE)
    return payload


def test_immutable_validation_preserves_bake_identity_and_rebinds_current_receipts(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg.artifact_state import validate_artifact_state

    candidate = _rig_candidate(motion)
    frozen = copy.deepcopy(candidate)
    current_evidence = {'sourceVideoSha256': 'a' * 64, 'reviewRevision': 'current'}
    payload = copy.deepcopy(candidate)
    payload['sourceFootSupportEvidence'] = current_evidence
    validation_result = copy.deepcopy(payload)
    # The production decode/export is allowed the established floating-point
    # consistency tolerance, but its re-serialization must not replace lineage.
    validation_result['frames'][1]['joints']['pelvis'][0] += 1e-16
    validation_result['fixedRig']['coordinates'][1][0] += 1e-16
    report = {
        'applied': True,
        'validationOnly': True,
        'immutableCandidateUnchanged': True,
        'checks': dict.fromkeys(motion.REQUIRED_FIT_CHECKS, True),
        'fitSourceEvidenceDigest': motion.controlled_motion_fit_source_evidence_digest(
            validation_result),
    }

    def validated_fit(actual_payload, **kwargs):
        assert actual_payload == payload
        assert kwargs['max_evaluations'] == 0
        assert kwargs['_validation_candidate'] == candidate
        return copy.deepcopy(validation_result), copy.deepcopy(report)

    monkeypatch.setattr(motion, 'fit_controlled_motion', validated_fit)

    result, receipt = motion.validate_controlled_motion_candidate(payload, candidate)

    assert candidate == frozen
    assert result['frames'] == frozen['frames']
    assert result['loop'] == frozen['loop']
    assert result['fixedRig'] == frozen['fixedRig']
    assert result['artifactState'] == frozen['artifactState']
    assert result['sourceFootSupportEvidence'] == current_evidence
    assert receipt['outputPoseDigest'] == motion.pose_digest(result)
    assert receipt['fitSourceEvidenceDigest'] == (
        motion.controlled_motion_fit_source_evidence_digest(result))
    assert np.isclose(
        receipt['immutableCandidatePreservation']['maximumJointDeltaMeters'], 1e-16,
        rtol=0., atol=1e-17)
    validate_artifact_state(result['artifactState'], movement_payload=result)


def test_immutable_scene_placement_reuses_candidate_gauge_instead_of_recentering(monkeypatch):
    from scipy.spatial.transform import Rotation
    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg.scene_placement import normalize_scene_placement
    from exercise_motion_pkg import rig_playback

    monkeypatch.setattr(rig_playback, 'validate_rig_playback', lambda _: {'passed': True})

    payload = _rig_candidate(motion)
    original = copy.deepcopy(payload)
    placement = {
        'version': 1,
        'orientationReason': 'retained_candidate_gauge',
        'referenceFrames': 0,
        'rotationVector': [0.01, -0.02, 0.005],
        'rotationDegrees': float(np.rad2deg(np.linalg.norm([0.01, -0.02, 0.005]))),
        'originAfterRotation': [0.012, 0.0, -0.007],
        'floorInferred': False,
    }
    points = np.asarray([
        [frame['joints'][name] for name in payload['jointNames']]
        for frame in payload['frames']
    ])
    rotation = Rotation.from_rotvec(placement['rotationVector'])
    expected = rotation.apply(points.reshape(-1, 3)).reshape(points.shape)
    expected -= np.asarray(placement['originAfterRotation'])

    placed = normalize_scene_placement(payload, placement_override=placement)

    assert payload == original
    assert placed['scenePlacement'] == placement
    actual = np.asarray([
        [frame['joints'][name] for name in placed['jointNames']]
        for frame in placed['frames']
    ])
    np.testing.assert_allclose(actual, expected, rtol=0., atol=1e-12)
    assert normalize_scene_placement(placed) is placed


def test_immutable_validation_rejects_export_outside_existing_geometry_tolerance():
    from exercise_motion_pkg import controlled_motion as motion

    candidate = _rig_candidate(motion)
    validation_result = copy.deepcopy(candidate)
    validation_result['frames'][1]['joints']['pelvis'][0] += (
        motion.RIG_NUMERICAL_CONSISTENCY_METERS * 2.)
    report = {'applied': True, 'validationOnly': True}

    try:
        motion._preserve_immutable_validation_candidate(
            candidate, candidate, validation_result, report)
    except ValueError as error:
        assert 'geometry exceeds rig consistency tolerance' in str(error)
    else:
        raise AssertionError('materially different exported geometry must be rejected')


def _mirrored_material_candidate(motion):
    names = ['pelvis', 'left_hip', 'right_hip', 'left_knee', 'right_knee',
             'left_ankle', 'right_ankle', 'left_foot', 'right_foot']
    parents = [-1, 0, 0, 1, 2, 3, 4, 5, 6]
    offsets = np.asarray([
        [0., 0., 0.],
        [-.1, 1., 0.], [.1, 1., 0.],
        [-.1, -.4, 0.], [.1, -.4, 0.],
        [-.1, -.4, 0.], [.1, -.4, 0.],
        [0., 0., .2], [0., 0., .2],
    ])
    count = 3
    points = np.zeros((count, len(names), 3))
    for joint, parent in enumerate(parents):
        points[:, joint] = (points[:, parent] if parent >= 0 else 0.) + offsets[joint]
    frames = []
    for index in range(count):
        joints = {name: points[index, joint].tolist()
                  for joint, name in enumerate(names)}
        frames.append({
            'timeSec': index / 30., 'sourceTimeSec': index / 30.,
            'sourceFrameIndex': index, 'inferenceFrameIndex': index,
            'joints': joints,
            'controlledArticulationReferenceJoints': copy.deepcopy(joints),
        })
    return {
        'fps': 30., 'jointNames': names, 'frames': frames,
        'loop': {'enabled': False}, 'renderFloorY': 0.,
        'groundContactMode': 'none', 'elevatedSupportSurfaces': [],
        'canonicalExecution': {'legs': 'mirrored'},
        'fixedRig': {
            'jointNames': names, 'parents': parents,
            'order': list(range(len(names))), 'rotationJointNames': [],
            'interpolation': motion.INTERPOLATION,
            'coordinates': np.zeros((count, 3)).tolist(),
            'offsets': offsets.tolist(),
            'materialFrames': {
                'version': 1,
                'referenceCoordinates': np.zeros((count, 3)).tolist(),
                'referenceBoneSides': {
                    'left_ankle->left_foot': [[-np.sin(np.deg2rad(5.)),
                                               np.cos(np.deg2rad(5.)), 0.]] * count,
                    'right_ankle->right_foot': [[0., 1., 0.]] * count,
                },
                'stationaryLocalBindings': {},
            },
            'contactFootTracks': {
                'version': 2,
                'left': {
                    'active': [False] * count,
                    'directions': [[0., 0., 1.]] * count,
                    'sideAxes': [[-np.sin(np.deg2rad(5.)),
                                  np.cos(np.deg2rad(5.)), 0.]] * count,
                    'anchorIds': [None] * count,
                    'episodes': [],
                },
                'right': {
                    'active': [True] * count,
                    'directions': [[0., 0., 1.]] * count,
                    'sideAxes': [[0., 1., 0.]] * count,
                    'anchorIds': ['right-anchor'] * count,
                    'episodes': [{
                        'startFrame': 0, 'endFrame': count - 1,
                        'anchorId': 'right-anchor', 'regionRole': 'forefoot',
                        'mode': 'verticalOnly'}],
                },
            },
        },
    }


def test_immutable_validation_preserves_submitted_material_binding():
    from exercise_motion_pkg import controlled_motion as motion
    from exercise_motion_pkg.native_material_frames import publish_material_frames

    candidate = _mirrored_material_candidate(motion)
    submitted = copy.deepcopy(
        candidate['fixedRig']['materialFrames']['referenceBoneSides'])
    validated = copy.deepcopy(candidate)
    publish_material_frames(validated, canonicalize_reference=False)
    assert validated['fixedRig']['materialFrames']['referenceBoneSides'] == submitted

    result = motion._preserve_immutable_validation_candidate(
        candidate, candidate, validated, {})

    assert (result['fixedRig']['materialFrames']['referenceBoneSides']
            == submitted)

    # A canonicalizing publication measures a different binding than the
    # submitted candidate, so immutable preservation must fail closed.
    canonicalized = copy.deepcopy(candidate)
    publish_material_frames(canonicalized)
    assert (canonicalized['fixedRig']['materialFrames']['referenceBoneSides']
            != submitted)
    with pytest.raises(ValueError, match='referenceBoneSides differ'):
        motion._preserve_immutable_validation_candidate(
            candidate, candidate, canonicalized, {})


def test_immutable_candidate_reference_is_persisted_and_unplaced():
    from scipy.spatial.transform import Rotation
    from exercise_motion_pkg import controlled_motion as motion

    names = ['pelvis', 'left_ankle', 'left_foot', 'right_ankle', 'right_foot']
    reference = np.asarray([
        [[0., 1., 0.], [-.1, .2, .0], [-.1, .1, .1],
         [.1, .2, .0], [.1, .1, .1]],
        [[0., 1.1, 0.], [-.1, .3, .0], [-.1, .22, .08],
         [.1, .3, .0], [.1, .22, .08]],
        [[0., 1.2, 0.], [-.1, .4, .0], [-.1, .33, .06],
         [.1, .4, .0], [.1, .33, .06]],
    ])
    # An explicit authored foot correction must survive validation unchanged.
    reference[1, 2] = [-.08, .18, .12]
    rotation = Rotation.from_rotvec([.01, -.02, .005])
    origin = np.asarray([.02, -.7, .01])
    candidate = {
        'jointNames': names,
        'scenePlacement': {
            'version': 1,
            'rotationVector': rotation.as_rotvec().tolist(),
            'originAfterRotation': origin.tolist(),
        },
        'frames': [
            {'controlledArticulationReferenceJoints': dict(zip(names, row))}
            for row in (rotation.apply(reference.reshape(-1, 3)).reshape(
                reference.shape) - origin)
        ],
    }

    restored = motion._immutable_candidate_articulation_reference(
        candidate, names, len(reference))

    np.testing.assert_allclose(restored, reference, rtol=0., atol=1e-12)
    directions, evidence = motion._persisted_foot_direction_reference(
        restored, names)
    assert evidence['available'] is True
    assert evidence['method'] == 'candidate_persisted_articulation_reference'
    assert evidence['eventCount'] == 0
    authored = reference[1, 2] - reference[1, 1]
    np.testing.assert_allclose(
        directions[1, 0], authored / np.linalg.norm(authored), rtol=0., atol=1e-12)
    assert not np.any(evidence['pitchTrajectoryMaskBySide']['left'])
    assert not np.any(evidence['pitchTrajectoryMaskBySide']['right'])


def test_immutable_validation_fails_closed_without_persisted_reference(monkeypatch):
    from exercise_motion_pkg import contact_heel_pitch
    from exercise_motion_pkg import controlled_motion as motion

    names = list(motion.SMPL_JOINT_NAMES)
    joints = {name: [0., 1., 0.] for name in names}
    frames = [
        {'timeSec': index / 30., 'sourceTimeSec': index / 30.,
         'sourceFrameIndex': index, 'inferenceFrameIndex': index,
         'joints': copy.deepcopy(joints)}
        for index in range(7)
    ]
    payload = {'fps': 30., 'jointNames': names, 'frames': frames,
               'loop': {'enabled': False}}
    candidate = {'jointNames': names,
                 'frames': [{'joints': copy.deepcopy(joints)}
                            for _ in range(7)]}

    def unexpected_reference_producer(*_args, **_kwargs):
        raise AssertionError('immutable validation must not infer a new reference')

    monkeypatch.setattr(
        contact_heel_pitch, 'propose_source_heel_pitch',
        unexpected_reference_producer)

    result, report = motion._fit_controlled_motion_impl(
        payload, validation_candidate=candidate, max_evaluations=0,
        timeout_seconds=10.)

    assert result is payload
    assert report['applied'] is False
    assert report['validationOnly'] is True
    assert report['reason'] == 'immutable_candidate_articulation_reference_unavailable'
    assert report['immutableCandidateArticulationReference']['passed'] is False
    assert 'no articulation reference' in (
        report['immutableCandidateArticulationReference']['reason'])


def _smpl_source_pose():
    import json
    from pathlib import Path

    fixture = json.loads(
        (Path(__file__).parent / 'fixtures' / 'sequence_stabilization_stance.json')
        .read_text(encoding='utf-8'))
    names = list(fixture['joints'])
    points = np.asarray([fixture['joints'][name] for name in names], dtype=float)
    return names, np.stack([
        points,
        points + np.array([0., 0.001, 0.]),
        points + np.array([0., 0.002, 0.]),
    ])


def test_independent_source_direction_evidence_never_uses_authored_reference(
        monkeypatch):
    from exercise_motion_pkg import contact_heel_pitch
    from exercise_motion_pkg import controlled_motion as motion

    names, source_points = _smpl_source_pose()
    captured = {}
    expected_directions = np.zeros((3, 2, 3), dtype=float)
    expected_directions[:, :, 2] = 1.
    expected_initialization = {
        'available': True,
        'pitchAuthorityMaskBySide': {
            'left': [False, False, False],
            'right': [False, False, False],
        },
        'pitchTrajectoryMaskBySide': {
            'left': [False, False, False],
            'right': [False, False, False],
        },
    }
    prepared_constraint = {
        'available': True,
        'footGeometryPayload': {
            'footRestPitchRadians': {'left': 0.7, 'right': -0.4},
            'frames': [],
        },
        'sourceFootHeelRelativeStanceRestPitchByMotionSide': {'left': 0.123},
    }
    original_constraint = copy.deepcopy(prepared_constraint)

    def measured_source(rig, coordinates, payload, constraint, pinned, fps,
                        **kwargs):
        captured['points'] = rig.decode(np.asarray(coordinates, dtype=float))
        captured['payload'] = payload
        captured['constraint'] = constraint
        return expected_directions, expected_initialization

    monkeypatch.setattr(
        contact_heel_pitch, 'propose_source_heel_pitch', measured_source)

    directions, initialization = (
        motion._independent_source_foot_direction_evidence(
            {'fps': 30., 'frames': [{'sourceTimeSec': index / 30.}
                                    for index in range(3)],
             'footRestPitchRadians': {'left': 0.7, 'right': 0.7}},
            names, source_points, np.zeros((3, len(names)), dtype=bool), 30.,
            prepared_constraint, None, None))

    assert directions is expected_directions
    assert initialization is expected_initialization
    # Fixed-rig encoding calibrates shared bone lengths, so compare against the
    # same source-derived rig rather than the raw joint samples.
    source_rig = motion.FixedRig(source_points, names)
    np.testing.assert_allclose(
        captured['points'], source_rig.decode(source_rig.initial),
        rtol=0., atol=1e-12)
    # The candidate's derived rest pitch must not become source authority.
    assert captured['payload']['footRestPitchRadians'] == {}
    # The prepared geometry baseline must also be rebuilt from source evidence,
    # never from the candidate-derived payload pitch it copied at preparation.
    assert captured['constraint'] is not prepared_constraint
    assert captured['constraint']['footGeometryPayload'][
        'footRestPitchRadians'] == {'left': 0.123}
    assert prepared_constraint == original_constraint


def test_independent_source_direction_evidence_fails_closed_without_observations():
    from exercise_motion_pkg import controlled_motion as motion

    names, source_points = _smpl_source_pose()
    directions, initialization = (
        motion._independent_source_foot_direction_evidence(
            {'fps': 30., 'frames': [{'sourceTimeSec': index / 30.}
                                    for index in range(3)],
             'footRestPitchRadians': {}},
            names, source_points, np.zeros((3, len(names)), dtype=bool), 30.,
            {'available': True}, None, None))

    assert initialization['available'] is False
    assert initialization['reason'] == 'native_heel_observations_unavailable'
    for side in ('left', 'right'):
        assert not np.any(initialization['pitchAuthorityMaskBySide'][side])
        assert not np.any(initialization['pitchTrajectoryMaskBySide'][side])
    assert np.isfinite(directions).all()


def _zero_authority_direction_evidence(motion, names, source_points):
    targets = np.zeros((len(source_points), 2, 3), dtype=float)
    targets[:, :, 2] = 1.
    evidence = motion._source_foot_direction_fit_evidence(
        source_points, targets, np.zeros((len(source_points), 2), dtype=bool),
        names)
    assert evidence['available'] is False
    assert evidence['passed'] is True
    return evidence


@pytest.mark.parametrize('constraint', [
    {'available': True,
     'sourceFootHeelImageObservations': [{'motionSide': 'left'},
                                            {'motionSide': 'right'}],
     'footGeometryPayload': {'footRestPitchRadians': {'left': 0.0}}},
    {'available': True,
     'sourceFootPitchReferenceSourceByMotionSide': {
         'left': 'full_sole', 'right': 'full_sole'}},
], ids=['heel_image_evidence', 'resolved_fullsole_source'])
def test_source_direction_gate_fails_closed_when_applicable_without_samples(
        constraint):
    from exercise_motion_pkg import controlled_motion as motion

    names, source_points = _smpl_source_pose()
    evidence = _zero_authority_direction_evidence(motion, names, source_points)
    applicability = motion._source_foot_direction_applicability(
        constraint, direction_guard_required=False)
    assert applicability['status'] in ('applicable', 'unresolved')
    assert applicability['applicable'] is True

    gated = motion._apply_source_foot_direction_gate(
        evidence, applicable=applicability)

    assert gated['gateApplicable'] is True
    assert gated['available'] is False
    assert gated['passed'] is False
    assert gated['measured'] is False
    assert gated['reason'] == 'source_foot_direction_authority_unavailable'


def test_foot_contact_ownership_alone_is_not_a_direction_obligation():
    from exercise_motion_pkg import controlled_motion as motion

    names, source_points = _smpl_source_pose()
    evidence = _zero_authority_direction_evidence(motion, names, source_points)
    # Height-only/contact ownership and an affirmatively heel-unobserved
    # toe/forefoot clip owe no measured heel direction. The camera ray keeps
    # its own heading gate; it must not create a second, unmeasured heel gate.
    constraint = {
        'available': True,
        'sourceFootPitchReferenceSourceByMotionSide': {
            'left': 'heel_unobserved', 'right': 'heel_unobserved'},
        'sourceFootHeelUnresolvedToeOnlyObservationCountByMotionSide': {
            'left': 13, 'right': 39},
        'sourceFootRayObservations': [{'ankleJointIndex': names.index('left_ankle'),
                                       'motionSide': 'left'}],
    }
    applicability = motion._source_foot_direction_applicability(
        constraint, direction_guard_required=False,
        expected_authority_samples_by_side={'left': 0, 'right': 0})
    assert applicability['status'] == 'not_applicable'
    assert applicability['applicable'] is False
    for side in ('left', 'right'):
        assert applicability['bySide'][side]['status'] == 'not_applicable'

    gated = motion._apply_source_foot_direction_gate(
        evidence, applicable=applicability)

    assert gated['gateApplicable'] is False
    assert gated['available'] is False
    assert gated['passed'] is True
    assert gated['measured'] is False
    assert gated['reason'] == (
        'heel_unobserved_toe_or_height_only_no_direction_obligation')


def test_unknown_direction_provenance_stays_unresolved_and_fails_closed():
    from exercise_motion_pkg import controlled_motion as motion

    names, source_points = _smpl_source_pose()
    evidence = _zero_authority_direction_evidence(motion, names, source_points)
    applicability = motion._source_foot_direction_applicability(
        {'available': True,
         'sourceFootRayObservations': [{'motionSide': 'left'}]},
        direction_guard_required=False,
        expected_authority_samples_by_side={'left': 0, 'right': 0})
    assert applicability['status'] == 'unresolved'
    assert applicability['applicable'] is True

    gated = motion._apply_source_foot_direction_gate(
        evidence, applicable=applicability)

    assert gated['gateApplicable'] is True
    assert gated['available'] is False
    assert gated['passed'] is False
    assert gated['reason'] == 'source_foot_direction_applicability_unresolved'


@pytest.mark.parametrize('stretch', [False, True])
def test_immutable_basis_rebinding_preserves_source_bone_lengths(stretch):
    from types import SimpleNamespace
    from exercise_motion_pkg import controlled_motion as motion

    source = _rig_candidate(motion)
    candidate = copy.deepcopy(source)
    fixed = source['fixedRig']
    offsets = np.asarray(fixed['offsets'], dtype=float)
    rig = SimpleNamespace(
        names=fixed['jointNames'], parents=fixed['parents'], order=fixed['order'],
        active=[fixed['jointNames'].index(name) for name in fixed['rotationJointNames']],
        initial=np.asarray(fixed['coordinates']), offsets=offsets.copy())
    joint = fixed['jointNames'].index('left_shoulder')
    length = np.linalg.norm(offsets[joint])
    candidate['fixedRig']['offsets'][joint] = [.6 * length, .8 * length, 0.]
    if stretch:
        candidate['fixedRig']['offsets'][joint][0] *= 1.1
        with pytest.raises(ValueError, match='fixed-rig basis differs'):
            motion._immutable_candidate_coordinates(source, candidate, rig)
        np.testing.assert_array_equal(rig.offsets, offsets)
    else:
        coordinates = motion._immutable_candidate_coordinates(source, candidate, rig)
        np.testing.assert_array_equal(coordinates, fixed['coordinates'])
        np.testing.assert_allclose(np.linalg.norm(rig.offsets, axis=1),
                                   np.linalg.norm(offsets, axis=1), atol=1e-12)
        np.testing.assert_array_equal(rig.offsets, candidate['fixedRig']['offsets'])
    np.testing.assert_array_equal(source['fixedRig']['offsets'], offsets)

def _temporal_reference_candidate(names, temporal, *, conditioned=None,
                                  source=None, placement=None,
                                  include_temporal=True, include_source=True):
    import copy as _copy
    from scipy.spatial.transform import Rotation

    def place(values):
        if placement is None:
            return values
        rotation = Rotation.from_rotvec(placement['rotationVector'])
        return (rotation.apply(np.asarray(values).reshape(-1, 3))
                - np.asarray(placement['originAfterRotation'])).reshape(np.shape(values))

    conditioned = temporal if conditioned is None else conditioned
    source = temporal if source is None else source
    frames = []
    for index in range(len(temporal)):
        frame = {'joints': dict(zip(names, place(temporal[index]).tolist())),
                 'controlledArticulationReferenceJoints': dict(zip(
                     names, place(conditioned[index]).tolist()))}
        if include_source:
            frame['sourceJoints'] = dict(zip(names, place(source[index]).tolist()))
        if include_temporal:
            frame['temporalReferenceJoints'] = dict(zip(
                names, place(temporal[index]).tolist()))
        frames.append(frame)
    candidate = {'jointNames': list(names), 'frames': frames}
    if placement is not None:
        candidate['scenePlacement'] = _copy.deepcopy(placement)
    return candidate


def _temporal_motion(names, count=9):
    phase = np.arange(count) * (np.pi / 4.)
    points = np.zeros((count, len(names), 3))
    for column in range(len(names)):
        points[:, column, 1] = .3 * np.sin(phase + column * .01)
        points[:, column, 0] = .02 * np.cos(phase + column * .01)
    return points


def test_immutable_temporal_reference_prefers_persisted_field_and_unplaces():
    from scipy.spatial.transform import Rotation
    from exercise_motion_pkg import controlled_motion as motion

    names = ['pelvis', 'left_ankle', 'left_foot', 'right_ankle', 'right_foot']
    temporal = _temporal_motion(names)
    conditioned = temporal.copy()
    conditioned[:, names.index('left_foot'), 1] += np.linspace(0., .08, len(temporal))
    placement = {'version': 1,
                 'rotationVector': Rotation.from_rotvec([.01, -.02, .005]).as_rotvec().tolist(),
                 'originAfterRotation': [.02, -.7, .01]}
    candidate = _temporal_reference_candidate(
        names, temporal, conditioned=conditioned, placement=placement)

    restored, provenance = motion._immutable_candidate_temporal_reference(
        candidate, names, len(temporal))

    assert provenance == 'persisted_candidate_temporal_reference'
    np.testing.assert_allclose(restored, temporal, rtol=0., atol=1e-12)


def test_legacy_temporal_reference_uses_source_observation_not_conditioned_articulation():
    from exercise_motion_pkg import controlled_motion as motion

    names = ['pelvis', 'left_ankle', 'left_foot', 'right_ankle', 'right_foot']
    temporal = _temporal_motion(names)
    conditioned = temporal.copy()
    conditioned[:, names.index('left_foot'), 1] += np.linspace(0., .08, len(temporal))
    candidate = _temporal_reference_candidate(
        names, temporal, conditioned=conditioned, include_temporal=False)

    restored, provenance = motion._immutable_candidate_temporal_reference(
        candidate, names, len(temporal))

    assert provenance == 'legacy_source_observed_temporal_reference'
    np.testing.assert_allclose(restored, temporal, rtol=0., atol=1e-12)
    # The support-conditioned articulation change must not become temporal authority.
    assert np.max(np.abs(
        motion.relative_acceleration_limits(restored, names, 30.)
        - motion.relative_acceleration_limits(temporal, names, 30.))) == 0.


def test_temporal_reference_fails_closed_without_source_authority():
    from exercise_motion_pkg import controlled_motion as motion

    names = ['pelvis', 'left_ankle', 'left_foot', 'right_ankle', 'right_foot']
    temporal = _temporal_motion(names)
    candidate = _temporal_reference_candidate(
        names, temporal, include_temporal=False, include_source=False)

    with pytest.raises(ValueError, match='no source-authoritative temporal reference'):
        motion._immutable_candidate_temporal_reference(candidate, names, len(temporal))


def test_replay_temporal_limits_ignore_support_conditioned_articulation():
    from exercise_motion_pkg import controlled_motion as motion

    names = ['pelvis', 'left_ankle', 'left_foot', 'right_ankle', 'right_foot']
    temporal = _temporal_motion(names, count=13)
    conditioned = temporal.copy()
    conditioned[:, names.index('left_foot'), 1] += .05 * np.cos(
        np.arange(len(temporal)) * np.pi / 2.)
    candidate = _temporal_reference_candidate(
        names, temporal, conditioned=conditioned, include_temporal=False)

    source_limits = motion.relative_acceleration_limits(temporal, names, 30.)
    conditioned_limits = motion.relative_acceleration_limits(conditioned, names, 30.)
    assert np.max(conditioned_limits / np.maximum(source_limits, 1e-12)) > 1.2

    restored, provenance = motion._immutable_candidate_temporal_reference(
        candidate, names, len(temporal))
    assert provenance == 'legacy_source_observed_temporal_reference'
    replay_limits = motion.relative_acceleration_limits(restored, names, 30.)
    np.testing.assert_allclose(replay_limits, source_limits, rtol=0., atol=1e-15)
