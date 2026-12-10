"""Fail-closed shoe-orientation checks for unresolvable required sole geometry."""

import numpy as np
import pytest


def _payload(names, contact_joints, *, pitch_key):
    joints = {
        'knee': [0., 1., 0.], 'ankle': [0., 0., 0.], 'foot': [.2, 0., 0.],
        'left_knee': [0., 1., 0.], 'left_ankle': [0., 0., 0.],
        'left_foot': [.2, 0., 0.], 'toe': [.2, 0., 0.],
        'right_foot': [.2, 0., 0.],
        'left_shoulder': [0., 1.5, 0.],
    }
    return {
        'jointNames': names,
        'frames': [{'joints': {name: joints[name] for name in names},
                    'boneSides': {}}],
        'footRestPitchRadians': {pitch_key: 0.},
        'sourceFootSupportEvidence': {'bodySupport': {
            'required': True, 'status': 'confirmed',
            'stationaryJoints': [name for name in names if 'ankle' in name or 'foot' in name],
            'soleContacts': [{'joints': contact_joints, 'normal': [0., 1., 0.]}],
        }},
    }


def test_side_less_required_sole_contact_fails_closed():
    from exercise_motion_pkg.support_geometry import validate_supported_shoe_orientation

    names = ['knee', 'ankle', 'foot']
    report = validate_supported_shoe_orientation(
        _payload(names, names, pitch_key='ankle'))

    assert report['required'] is True
    assert report['passed'] is False, report
    assert report['reason'] == 'sole_orientation_unavailable'


def test_unsupported_foot_joint_does_not_skip_orientation_check():
    from exercise_motion_pkg.support_geometry import validate_supported_shoe_orientation

    names = ['left_knee', 'left_ankle', 'toe']
    report = validate_supported_shoe_orientation(
        _payload(names, names, pitch_key='left'))

    assert report['required'] is True
    assert report['passed'] is False, report
    assert report['reason'] == 'sole_orientation_unavailable'


def test_mixed_side_sole_pair_does_not_skip_orientation_check():
    from exercise_motion_pkg.support_geometry import validate_supported_shoe_orientation

    names = ['left_knee', 'left_ankle', 'right_foot']
    report = validate_supported_shoe_orientation(
        _payload(names, names, pitch_key='left'))

    assert report['required'] is True
    assert report['passed'] is False, report
    assert report['reason'] == 'sole_orientation_unavailable'


def test_proper_sideful_material_chain_still_passes():
    from exercise_motion_pkg.support_geometry import validate_supported_shoe_orientation

    names = ['left_knee', 'left_ankle', 'left_foot']
    report = validate_supported_shoe_orientation(
        _payload(names, names, pitch_key='left'))

    assert report['passed'], report
    assert report['required'] is True


def test_sole_contact_cannot_substitute_another_joint_for_the_knee():
    from exercise_motion_pkg.support_geometry import validate_supported_shoe_orientation

    names = ['left_shoulder', 'left_ankle', 'left_foot']
    report = validate_supported_shoe_orientation(_payload(names, names, pitch_key='left'))
    assert report['required'] and report['passed'] is False
    assert report['reason'] == 'sole_orientation_unavailable'


def test_reviewed_feet_remain_checked_when_only_bench_review_is_unresolved():
    import copy
    import json
    from pathlib import Path
    from exercise_motion_pkg.support_geometry import (
        validate_supported_shoe_orientation, validate_support_geometry,
    )

    path = (Path(__file__).parents[1] / '.scratch/hip-complete-cycle/'
            'restoration-boundary-stationary-feet-v1/candidate-0.json')
    if not path.is_file():
        pytest.skip('retained source-bound candidate unavailable')
    payload = json.loads(path.read_text(encoding='utf-8'))
    assert validate_supported_shoe_orientation(payload)['passed']
    assert not validate_support_geometry(payload)['passed']

    forged = copy.deepcopy(payload)
    forged['sourceFootSupportEvidence']['stationarySoleIntervalReview'][
        'sourceFrameClockProof']['receiptSha256'] = '0' * 64
    assert not validate_supported_shoe_orientation(forged)['passed']
    incomplete = copy.deepcopy(payload)
    incomplete['sourceFootSupportEvidence']['stationarySoleIntervalReview'][
        'feet']['left']['decisions'].pop()
    assert not validate_supported_shoe_orientation(incomplete)['passed']

    names = payload['jointNames']
    points = np.asarray([[frame['joints'][name] for name in names]
                         for frame in payload['frames']])
    points[:, names.index('left_foot'), 1] += .05
    measured = validate_supported_shoe_orientation(
        payload, points=points, cursors=np.arange(len(points), dtype=float))
    assert not measured['passed'] and measured['maximumOrientationErrorMeters'] > .005
