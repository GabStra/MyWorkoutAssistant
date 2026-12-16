from types import SimpleNamespace

import numpy as np

from exercise_motion_pkg.joint_plant_initialization import (
    _camera_stationary_pair, _flat_foot_lateral_axes, _rigid_stationary_foot_vectors,
)
from exercise_motion_pkg.native_foot_geometry import native_foot_marker_world, validated_native_foot_geometry
from tests.test_contact_interpolation import _inferred_track_frame_fixture


def test_camera_pair_uses_material_rays_without_reassigning_foot_identity():
    _, _, _, fixture, scale, *_ = _inferred_track_frame_fixture()
    geometry = validated_native_foot_geometry(fixture)
    sides = ('left', 'right')
    names = [s + '_' + j for s in sides for j in ('hip', 'ankle', 'foot')]
    rig = SimpleNamespace(names=names, offsets=np.tile([.134, 0., 0.], (6, 1)))
    points = np.zeros((4, 6, 3))
    points[:, 3:, 2] = .2
    pins = np.zeros((4, 6), bool)
    pins[:, [1, 4]] = True
    full = {s: np.ones(4, bool) for s in sides}
    tracks = {'version': 2}
    axes = np.tile([0., 0., 1.], (4, 2, 1))
    directions = np.empty_like(axes)
    projection = np.array([[.6, 0., -.8], [.48, -.8, .36]])
    obs = []
    for i, side in enumerate(sides):
        tracks[side] = dict(active=[True]*4, episodes=[dict(
            startFrame=0, endFrame=3, mode='stationary', regionRole='full_sole',
            worldXyzObserved=False, targetWorld=[0., 0., .2*i], surfaceNormal=[0., 1., 0.])])
        directions[:, i] = [.9, -.3, .4*(1-2*i)]
        expected = directions[:, i] * [1., 1., -1.]
        flat, mask = _rigid_stationary_foot_vectors(
            expected*.134, full[side], points[:, 1+3*i], axes[:, i], scale, geometry['sides'][side])
        assert mask.all()
        _, toe = native_foot_marker_world(flat*0, flat, _flat_foot_lateral_axes(flat, axes[:, i]),
                                          geometry['sides'][side])
        obs.append(dict(motionSide=side, sourceRay=projection @ toe[0],
                        targetRay=np.array([0., 1.]), materialGaugeBiasRadians=0.))
    constraint = dict(available=True, projection=projection, sourceFootRayObservations=obs)
    args = rig, points, directions, axes, full, pins, points, tracks, True, constraint, geometry, scale
    pair = _camera_stationary_pair(*args)
    assert pair is not None
    assert np.all(pair[:, 0, 2] < 0) and np.all(pair[:, 1, 2] > 0)
    np.testing.assert_allclose(pair[:, 0], pair[:, 1] * [1, 1, -1], atol=1e-12)
    tracks['left']['episodes'][0]['worldXyzObserved'] = True
    assert _camera_stationary_pair(*args) is None
