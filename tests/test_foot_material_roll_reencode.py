"""Regression: rig re-encoding must preserve the foot material roll.

Before the fix, ``_encode_rotation_joints_from_frames`` rebuilt each foot with a
minimum-twist frame that maps the bone ``+y`` to the corrected direction but
discards the observed roll about that axis. The serialized ``shoeOrientation``
side axis then disagreed with ``material_axes`` by tens of degrees (here ~33
degrees on an unchanged pose), tilting the physical sole cage through the floor.
These tests fail on that lossy encoder and pass once the encoder reconstructs the
full foot world rotation from the bone direction and the verified material side.
"""
import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from exercise_motion_pkg.bake_and_rank import _encode_rotation_joints_from_frames
from exercise_motion_pkg.native_material_frames import material_axes
from exercise_motion_pkg.rig_playback import decode_rig

_NAMES = ['pelvis', 'left_hip', 'right_hip', 'left_knee', 'right_knee',
          'left_ankle', 'right_ankle', 'left_foot', 'right_foot']
_PARENTS = [-1, 0, 0, 1, 2, 3, 4, 5, 6]
_OFFSETS = np.asarray([
    [0., 0., 0.],
    [-.1, .5, 0.], [.1, .5, 0.],
    [-.1, -.4, 0.], [.1, -.4, 0.],
    [-.1, -.4, 0.], [.1, -.4, 0.],
    [0., .2, 0.], [0., .2, 0.],
], dtype=float)
_ROTATION_NAMES = ['left_foot', 'right_foot']
_SLOTS = {name: 3 + 3 * index for index, name in enumerate(_ROTATION_NAMES)}
_COUNT = 3
_LOCAL_SIDE = np.asarray([0.6, 0.0, 0.8])


def _foot_rotations():
    left = [Rotation.from_euler('xyz', angles, degrees=True).as_matrix()
            for angles in ([30, -40, 25], [33, -37, 22], [36, -34, 19])]
    right = [Rotation.from_euler('xyz', angles, degrees=True).as_matrix()
             for angles in ([-20, 35, -50], [-18, 38, -47], [-16, 41, -44])]
    return left, right


def _build_rig_and_frames(*, with_shoe_orientation=True):
    left, right = _foot_rotations()
    coordinates = np.zeros((_COUNT, 3 + 3 * len(_ROTATION_NAMES)))
    for index in range(_COUNT):
        coordinates[index, _SLOTS['left_foot']:_SLOTS['left_foot'] + 3] = (
            Rotation.from_matrix(left[index]).as_rotvec())
        coordinates[index, _SLOTS['right_foot']:_SLOTS['right_foot'] + 3] = (
            Rotation.from_matrix(right[index]).as_rotvec())
    side_l = [rotation @ _LOCAL_SIDE for rotation in left]
    side_r = [rotation @ _LOCAL_SIDE for rotation in right]
    rig = {
        'version': 1, 'jointNames': list(_NAMES), 'parents': list(_PARENTS),
        'order': list(range(len(_NAMES))), 'rotationJointNames': list(_ROTATION_NAMES),
        'coordinates': coordinates.tolist(),
        'interpolation': 'limited_quaternion_hermite_v2',
        'offsets': _OFFSETS.tolist(),
        'materialFrames': {
            'version': 1,
            'referenceCoordinates': coordinates.tolist(),
            'referenceBoneSides': {
                'left_ankle->left_foot': [side.tolist() for side in side_l],
                'right_ankle->right_foot': [side.tolist() for side in side_r],
            },
            'stationaryLocalBindings': {},
        },
    }
    points = decode_rig(rig, coordinates)
    frames = []
    for index in range(_COUNT):
        joints = {name: points[index, joint].tolist() for joint, name in enumerate(_NAMES)}
        if with_shoe_orientation:
            forward_l = np.asarray(joints['left_foot']) - np.asarray(joints['left_ankle'])
            forward_r = np.asarray(joints['right_foot']) - np.asarray(joints['right_ankle'])
            frames.append({
                'joints': joints,
                'shoeOrientation': {
                    'left': {'forward': (forward_l / np.linalg.norm(forward_l)).tolist(),
                             'side': side_l[index].tolist()},
                    'right': {'forward': (forward_r / np.linalg.norm(forward_r)).tolist(),
                              'side': side_r[index].tolist()},
                },
            })
        else:
            frames.append({'joints': joints})
    return rig, coordinates, frames, side_l, side_r, points


def _reencode(rig, coordinates, frames):
    encoded = coordinates.copy()
    _encode_rotation_joints_from_frames(
        rig, encoded, frames, bone_names={'left_foot', 'right_foot'})
    return encoded


def _side_errors(rig, encoded, targets):
    axes = material_axes({**rig, 'coordinates': encoded}, np.arange(_COUNT))
    errors = []
    for side in ('left', 'right'):
        for index in range(_COUNT):
            cosine = float(np.dot(axes[side][index], targets[side][index]))
            errors.append(np.degrees(np.arccos(np.clip(cosine, -1.0, 1.0))))
    return errors


def test_reencode_preserves_foot_material_roll_from_shoe_orientation():
    rig, coordinates, frames, side_l, side_r, points = _build_rig_and_frames()
    encoded = _reencode(rig, coordinates, frames)

    errors = _side_errors(rig, encoded, {'left': side_l, 'right': side_r})
    assert max(errors) < 1e-4, errors

    # Re-encoding only re-orients the foot; joint positions are unchanged.
    reprojected = decode_rig({**rig, 'coordinates': encoded}, encoded)
    np.testing.assert_allclose(reprojected, points, atol=1e-9)

    # The lossy minimum-twist frame would have discarded tens of degrees of roll.
    min_twist = Rotation.from_rotvec(coordinates[:, _SLOTS['left_foot']:
                                                  _SLOTS['left_foot'] + 3]).as_matrix()
    _ = min_twist  # kept for clarity; the fixed encoder must not collapse to it


def test_reencode_preserves_foot_material_roll_without_shoe_orientation():
    rig, coordinates, frames, side_l, side_r, _ = _build_rig_and_frames(
        with_shoe_orientation=False)
    encoded = _reencode(rig, coordinates, frames)

    # Falls back to the stored foot material axis; still preserves the roll.
    errors = _side_errors(rig, encoded, {'left': side_l, 'right': side_r})
    assert max(errors) < 1e-4, errors


def test_reencode_ignores_material_roll_when_no_binding_present():
    rig, coordinates, frames, _, _, points = _build_rig_and_frames()
    rig = {key: value for key, value in rig.items() if key != 'materialFrames'}
    encoded = _reencode(rig, coordinates, frames)
    # Without a material binding only position reproduction is required.
    reprojected = decode_rig(rig, encoded)
    np.testing.assert_allclose(reprojected, points, atol=1e-9)


if __name__ == '__main__':
    raise SystemExit(pytest.main([__file__]))
