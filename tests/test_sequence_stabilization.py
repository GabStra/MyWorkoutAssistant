import json
from copy import deepcopy
from pathlib import Path
import numpy as np
from exercise_motion_pkg.sequence_stabilization import (
    SkeletalCoordinates, contact_mask, denoise_features, stabilize_exported_sequence,
)


def test_small_independent_noise_is_reduced_without_erasing_a_small_deliberate_motion():
    rng = np.random.default_rng(71)
    time = np.arange(180)/30.
    clean = np.zeros((180, 8, 3))
    clean[:, 4, 1] = .01*np.sin(2*np.pi*.4*time)
    noisy = clean.copy()
    noisy[:, 5, 2] = rng.normal(0., .007, len(time))
    result, report = denoise_features(noisy, 30.)
    assert report['changed']
    assert np.std(result[:, 5, 2]) < np.std(noisy[:, 5, 2])*.5
    assert np.ptp(result[:, 4, 1]) >= .99*np.ptp(clean[:, 4, 1])
    assert np.max(abs(result[:, 4, 1]-clean[:, 4, 1])) < .0001


def test_fast_coordinated_motion_is_filtered_at_multiple_sample_rates():
    for fps in (24., 30., 60.):
        time = np.arange(int(6*fps))/fps
        values = np.zeros((len(time), 8, 3))
        for group in range(2, 7):
            values[:, group, 1] = .015*np.sin(2*np.pi*8*time)
        result, report = denoise_features(values, fps)
        interior = slice(int(fps), -int(fps))
        assert report['policy'] == 'animation_bandwidth_v3'
        assert np.linalg.norm(result[interior]) < .02*np.linalg.norm(values[interior])


def test_large_single_frame_spike_is_filtered_without_restoring_its_extreme():
    values = np.zeros((90, 6, 3))
    values[45, 4, 1] = 1.
    result, _ = denoise_features(values, 30.)
    assert result[45, 4, 1] < .25
    assert np.max(abs(np.diff(result[:, 4, 1]))) < .1


def test_parent_coordinates_roundtrip_asymmetric_and_travelling_motion():
    from scipy.spatial.transform import Rotation
    fixture = json.loads((Path(__file__).parent/'fixtures/bulgarian-split-squat-renderer.json').read_text())
    names = list(fixture['frames'][0]['joints'])
    points = np.array([[f['joints'][n] for n in names] for f in fixture['frames']])
    points += np.linspace(0., .7, len(points))[:, None, None]
    rotation = Rotation.from_euler('xyz', [.3, -.8, .1]).as_matrix()
    for data in [points, points@rotation]:
        model = SkeletalCoordinates(data, names)
        np.testing.assert_allclose(model.decode(model.features, data), data, atol=1e-10)
    first, _ = denoise_features(SkeletalCoordinates(points, names).features, fixture['fps'])
    second, _ = denoise_features(SkeletalCoordinates(points@rotation, names).features, fixture['fps'])
    np.testing.assert_allclose(first[:, 3:], second[:, 3:], atol=1e-8)


def test_contact_mask_skips_unrepresented_heel_without_dropping_other_plants():
    names = ['left_ankle', 'left_foot', 'right_ankle', 'right_foot']
    payload = {'sourceFootSupportEvidence': {'contacts': [
        {'jointName': 'left_foot', 'contactState': 'heel_only', 'contactMotion': 'stationary',
         'startFrame': 0, 'endFrame': 9},
        {'jointName': 'right_foot', 'contactState': 'full_sole', 'contactMotion': 'stationary',
         'startFrame': 0, 'endFrame': 9},
    ]}}
    mask = contact_mask(payload, names, 10)
    assert mask is not None
    assert not mask[:, :2].any()
    assert mask[:, 2:].all()


def test_explicit_airborne_gap_splits_reused_ankle_anchor_identity():
    from exercise_motion_pkg.contact_constraints import stationary_contact_anchor_ids
    from exercise_motion_pkg.controlled_motion import _stationary_source_anchor_groups

    contacts = [
        {'jointName': 'left_foot', 'contactState': 'full_sole', 'contactMotion': 'stationary',
         'anchorGroupId': 'left-toe', 'ankleAnchorGroupId': 'left-ankle',
         'startFrame': 0, 'endFrame': 4},
        {'jointName': 'left_foot', 'contactState': 'full_sole', 'contactMotion': 'stationary',
         'anchorGroupId': 'left-toe', 'ankleAnchorGroupId': 'left-ankle',
         'startFrame': 8, 'endFrame': 12},
    ]
    evidence = {
        'contacts': contacts,
        'footPatchEvidence': {'feet': {'left': {'states':
            ['full_sole'] * 5 + ['airborne'] * 3 + ['full_sole'] * 5}}},
    }
    names = ['left_ankle', 'left_foot']

    anchor_ids = stationary_contact_anchor_ids(evidence, names, 13)
    assert anchor_ids[2, names.index('left_ankle')] != anchor_ids[10, names.index('left_ankle')]

    # Distinct observed stances on opposite sides of explicit flight must not
    # share an optimizer anchor even when legacy evidence reuses the same ID.
    payload = {'sourceFootSupportEvidence': evidence}
    fit_groups, _ = _stationary_source_anchor_groups(payload, names, 13)
    assert fit_groups[2, names.index('left_ankle')] != fit_groups[10, names.index('left_ankle')]

    uncertain_gap = deepcopy(evidence)
    uncertain_gap['footPatchEvidence']['feet']['left']['states'] = (
        ['full_sole'] * 5 + ['unknown'] * 3 + ['full_sole'] * 5
    )
    unknown_gap_ids = stationary_contact_anchor_ids(uncertain_gap, names, 13)
    assert unknown_gap_ids[2, names.index('left_ankle')] == unknown_gap_ids[10, names.index('left_ankle')]
    unknown_gap_groups, _ = _stationary_source_anchor_groups(
        {'sourceFootSupportEvidence': uncertain_gap}, names, 13,
    )
    assert unknown_gap_groups[2, names.index('left_ankle')] == unknown_gap_groups[10, names.index('left_ankle')]


def test_swapped_source_camera_maps_support_pins_and_anchor_identity_to_rig_side():
    from exercise_motion_pkg.controlled_motion import _stationary_source_anchor_groups
    from exercise_motion_pkg.contact_constraints import motion_space_support_evidence
    from exercise_motion_pkg.sequence_stabilization import pose_digest

    names = ['left_ankle', 'left_foot', 'right_ankle', 'right_foot']
    source_contacts = [{
        'jointName': 'left_foot',
        'contactState': 'full_sole',
        'contactMotion': 'stationary',
        'anchorGroupId': 'source-left-toe',
        'ankleAnchorGroupId': 'source-left-ankle',
        'startFrame': 0,
        'endFrame': 9,
    }]
    payload = {
        'sourcePoseCameraReference': {'camera': {'bilateralAssignment': 'swapped'}},
        'sourceFootSupportEvidence': {'contacts': source_contacts},
    }

    pinned = contact_mask(payload, names, 10)
    groups, _ = _stationary_source_anchor_groups(payload, names, 10)

    assert not pinned[:, :2].any()
    assert pinned[:, 2:].all()
    assert groups[0, names.index('right_foot')][1] == 'right'
    assert groups[0, names.index('right_ankle')][1] == 'right'
    assert groups[0, names.index('left_foot')] is None
    assert payload['sourceFootSupportEvidence']['contacts'] == source_contacts
    identity_payload = {
        **payload,
        'sourcePoseCameraReference': {'camera': {'bilateralAssignment': 'identity'}},
    }
    assert pose_digest(payload) != pose_digest(identity_payload)
    cached_motion_evidence = payload['motionSpaceSupportEvidence']
    payload['sourceFootSupportEvidence']['contacts'][0]['endFrame'] = 4
    updated_motion_evidence = motion_space_support_evidence(payload)
    assert updated_motion_evidence is not cached_motion_evidence
    assert updated_motion_evidence['contacts'][0]['endFrame'] == 4
    assert updated_motion_evidence['contacts'][0]['jointName'] == 'right_foot'


def test_mapped_support_override_follows_current_camera_and_rejects_stale_labels():
    from copy import deepcopy
    from exercise_motion_pkg.contact_constraints import motion_space_support_evidence

    source_evidence = {'contacts': [{'jointName': 'left_foot', 'contactMotion': 'stationary'}]}
    swapped_payload = {
        'sourcePoseCameraReference': {'camera': {'bilateralAssignment': 'swapped'}},
        'sourceFootSupportEvidence': source_evidence,
    }
    mapped = motion_space_support_evidence(swapped_payload)
    assert mapped['contacts'][0]['jointName'] == 'right_foot'

    identity_payload = {
        'sourcePoseCameraReference': {'camera': {'bilateralAssignment': 'identity'}},
        'sourceFootSupportEvidence': source_evidence,
    }
    restored = motion_space_support_evidence(identity_payload, evidence_override=mapped)
    assert restored['contacts'][0]['jointName'] == 'left_foot'
    assert 'motionSpaceMapping' not in restored

    stale_mapped = deepcopy(mapped)
    stale_mapped['contacts'][0]['jointName'] = 'left_foot'
    remapped = motion_space_support_evidence(swapped_payload, evidence_override=stale_mapped)
    assert remapped['contacts'][0]['jointName'] == 'right_foot'


def test_contact_mask_preserves_release_and_unilateral_support():
    from exercise_motion_pkg.contact_constraints import vertical_only_contact_mask

    names = ['left_ankle', 'left_foot', 'right_ankle', 'right_foot', 'left_hand']
    payload = {'sourceFootSupportEvidence': {'contacts': [
        {'jointName': 'left_foot', 'contactState': 'full_sole', 'contactMotion': 'stationary', 'startFrame': 0, 'endFrame': 3},
        {'jointName': 'right_foot', 'contactState': 'toe_only', 'contactMotion': 'stationary', 'startFrame': 6, 'endFrame': 9},
        {'jointName': 'left_hand', 'contactMotion': 'stationary', 'startFrame': 2, 'endFrame': 5},
    ]}}
    mask = contact_mask(payload, names, 10)
    assert mask[:4, :2].all() and not mask[4:, :2].any()
    assert not mask[:, 2:4].any()
    assert mask[2:6, 4].all() and not mask[:2, 4].any()
    height_only = vertical_only_contact_mask(
        payload['sourceFootSupportEvidence'], names, 10,
    )
    assert height_only[6:, 3].all() and not height_only[:, 2].any()


def test_irregular_sampling_and_unresolved_repair_are_retained():
    payload = {'fps': 30., 'frames': [{'timeSec': float(i), 'joints': {}} for i in range(9)]}
    result, report = stabilize_exported_sequence(payload)
    assert result is payload
    assert report['reason'] == 'irregular_sampling_requires_resampling'
    payload['postBakeForefootContactConstraint'] = {'requiresReconstruction': True}
    result, report = stabilize_exported_sequence(payload)
    assert result is payload and report['reason'] == 'upstream_repair_unresolved'

def test_isolated_rapid_periodic_motion_is_filtered_but_slow_motion_remains():
    time = np.arange(180)/30.
    values = np.zeros((180, 8, 3))
    values[:, 5, 2] = .012*np.sin(2*np.pi*6*time)
    values[:, 4, 2] = .012*np.sin(2*np.pi*.5*time)
    result, _ = denoise_features(values, 30.)
    assert np.std(result[30:-30, 5, 2]) < .02*np.std(values[30:-30, 5, 2])
    np.testing.assert_allclose(result[30:-30, 4, 2], values[30:-30, 4, 2], atol=1e-5)


def noisy_stance():
    from copy import deepcopy
    fixture = json.loads((Path(__file__).parent/'fixtures/sequence_stabilization_stance.json').read_text())
    names = list(fixture['joints'])
    rng = np.random.default_rng(193)
    frames = []
    for i in range(60):
        joints = deepcopy(fixture['joints'])
        neck = np.array(joints['neck'])
        direction = np.array(joints['head'])-neck
        angle = .006*np.sin(2*np.pi*.5*i/30.)+rng.normal(0., .009)
        from scipy.spatial.transform import Rotation
        joints['head'] = (neck+Rotation.from_rotvec([angle, 0., 0.]).apply(direction)).tolist()
        frames.append({'timeSec': i/30., 'joints': joints, 'sourceJoints': deepcopy(joints)})
    return {'fps': 30., 'jointNames': names, 'rootJoint': 'pelvis', 'frames': frames,
            'renderFloorY': fixture['renderFloorY']}


def test_complete_sequence_projection_reduces_noise_and_keeps_stationary_supports():
    from exercise_motion_pkg.temporal_quality import body_local_head_direction
    payload = noisy_stance()
    source_tracks = [deepcopy(frame['sourceJoints']) for frame in payload['frames']]
    payload['sourceFootSupportEvidence'] = {'contacts': [
        {'jointName': side+'_foot', 'contactState': 'full_sole', 'contactMotion': 'stationary',
         'startRatio': 0., 'endRatio': 1.} for side in ('left', 'right')]}
    result, report = stabilize_exported_sequence(payload)
    assert report['applied'], report
    assert [frame['sourceJoints'] for frame in result['frames']] == source_tracks
    assert report['noiseImproved'] and report['rangePreserved']
    assert report['maximumBoneLengthErrorMeters'] < .002
    names = payload['jointNames']
    tracks = [np.array([[f['joints'][n] for n in names] for f in p['frames']]) for p in (payload, result)]
    heads = [body_local_head_direction(x, names) for x in tracks]
    assert np.linalg.norm(np.diff(heads[1], n=2, axis=0)) < np.linalg.norm(np.diff(heads[0], n=2, axis=0))*.7
    for side in ('left', 'right'):
        for part in ('ankle', 'foot'):
            index = names.index(side+'_'+part)
            np.testing.assert_array_equal(tracks[0][:, index], tracks[1][:, index])
    result['sequenceStabilization'] = report
    repeated, repeated_report = stabilize_exported_sequence(result)
    assert repeated is result and repeated_report['reused']


def test_projection_without_foot_support_and_bounded_timeout():
    payload = noisy_stance()
    result, report = stabilize_exported_sequence(payload)
    assert report['applied'], report
    timed_out, report = stabilize_exported_sequence(payload, timeout_seconds=0.)
    assert timed_out is payload and report['reason'] == 'bounded_stabilization_timeout'

def test_asymmetric_split_squat_projection_preserves_motion_range():
    fixture = json.loads((Path(__file__).parent/'fixtures/bulgarian-split-squat-renderer.json').read_text())
    fixture['jointNames'] = list(fixture['frames'][0]['joints'])
    fixture['rootJoint'] = 'pelvis'
    for i, frame in enumerate(fixture['frames']):
        frame['timeSec'] = i/fixture['fps']
        frame['sourceJoints'] = frame['joints'].copy()
    result, report = stabilize_exported_sequence(fixture)
    assert report['applied'], report
    assert report['rangePreserved']
    assert report['evidence']['policy'] == 'animation_bandwidth_v3'
    assert result['frames'] != fixture['frames']

def test_source_relative_speed_guard_refuses_would_be_freezing():
    # Same geometry as the accepted split-squat fixture, but now the joints have
    # an *independent* source reference. The 3 Hz band-pass would drop ankle/foot
    # peak speed to ~83% of what both input and source show; accepting that is
    # freezing valid motion, so the candidate must be rejected and the input kept.
    fixture = json.loads((Path(__file__).parent/'fixtures/bulgarian-split-squat-renderer.json').read_text())
    fixture['jointNames'] = list(fixture['frames'][0]['joints'])
    fixture['rootJoint'] = 'pelvis'
    for i, frame in enumerate(fixture['frames']):
        frame['timeSec'] = i/fixture['fps']
        frame['sourceJoints'] = {name: list(value) for name, value in frame['joints'].items()}
        frame['sourceJoints']['pelvis'][0] += 1e-6  # make the reference independent
    result, report = stabilize_exported_sequence(fixture)
    assert report['applied'] is False
    assert report['speedPreserved'] is False
    failed = {item['joint'] for item in report['speedPreservationFailures']}
    assert {'left_ankle', 'left_foot'} <= failed
    assert result is fixture


def test_bake_preserves_source_joint_order_for_optimizer_packing(monkeypatch):
    from exercise_motion_pkg import bake_and_rank as bake
    payload = noisy_stance()
    expected = list(payload['frames'][0]['sourceJoints'])
    class Captured(Exception):
        pass
    def inspect(source, proposed, **kwargs):
        assert source.joint_names == expected
        assert proposed.joint_names == expected
        raise Captured
    monkeypatch.setattr(bake, 'constrain_to_source_articulation_envelope', inspect)
    import pytest
    with pytest.raises(Captured):
        bake.constrain_baked_payload_to_source_articulation(payload)


def test_relative_ankle_projection_keeps_a_free_common_episode_offset():
    payload = noisy_stance()
    names = payload["jointNames"]
    for frame in payload["frames"]:
        ankle = frame["joints"]["left_ankle"]
        frame["joints"]["left_ankle"] = [ankle[0], ankle[1] + .03, ankle[2]]
    payload["sourceFootSupportEvidence"] = {
        "contacts": [{
            "jointName": "left_foot", "supportKind": "observed_foot_patch",
            "surfaceKind": "ground", "contactState": "full_sole",
            "contactMotion": "stationary", "verticalOnly": True,
            "worldHeightResolved": False,
            "source": "exact_visual_contact_and_independent_stationary_ankle_height_only",
            "startFrame": 10, "endFrame": 50,
        }],
        "feet": {"left": {
            "jointName": "left_ankle",
            "contactIntervals": [{
                "jointName": "left_ankle", "contactMotion": "stationary",
                "supportKind": "foot", "startFrame": 10, "endFrame": 50,
            }],
        }},
    }

    result, report = stabilize_exported_sequence(payload)
    assert report["applied"], report
    assert report["heightContractProjection"] == "free_common_episode_offset"
    assert report["maximumRelativeAnkleEpisodeErrorMeters"] <= .002
    ankle = names.index("left_ankle")
    before = np.asarray([frame["joints"]["left_ankle"][1] for frame in payload["frames"]])
    after = np.asarray([frame["joints"]["left_ankle"][1] for frame in result["frames"]])
    # The episode keeps its common offset (the projection is not centered on
    # the incoming mean) while its internal spread stays at the shared scalar.
    assert abs(float((after - before)[10:51].mean())) < .003
    assert np.ptp(after[10:51]) <= .002
