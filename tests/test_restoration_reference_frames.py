"""Regression coverage for restoring a fit in its physical reference frame."""
import numpy as np
import pytest


def test_restoration_undoes_scene_yaw_but_rejects_nonrigid_root_motion():
    from exercise_motion_pkg.controlled_motion import _restoration_sampling_frame
    from exercise_motion_pkg.scene_placement import _transform_scene

    coordinates = np.zeros((3, 6))
    coordinates[:, 0] = [0., .2, .4]
    names = ['pelvis']
    candidate = {
        'jointNames': names,
        'frames': [{'joints': {'pelvis': q[:3].tolist()}} for q in coordinates],
        'fixedRig': {'jointNames': names, 'rotationJointNames': names,
                     'parents': [-1], 'coordinates': coordinates.tolist()},
    }
    placed = _transform_scene(candidate, placement_override={
        'version': 1, 'rotationVector': [0., .07, 0.],
        'originAfterRotation': [.05, .02, -.1],
    })
    rig, shift = _restoration_sampling_frame(placed, coordinates)
    restored = np.asarray(rig['coordinates'])
    np.testing.assert_allclose(restored[:, :3] - shift, coordinates[:, :3], atol=1e-12)
    np.testing.assert_allclose(restored[:, 3:], coordinates[:, 3:], atol=1e-12)
    placed['fixedRig']['coordinates'][1][0] += .001
    with pytest.raises(ValueError, match='constant root-translation'):
        _restoration_sampling_frame(placed, coordinates)


def test_coupled_anchor_preserves_existing_floor_not_seed_fk_bias():
    from exercise_motion_pkg.contact_interpolation import resign_inferred_material_targets
    from test_contact_interpolation import _inferred_track_frame_fixture

    rig, points, names, geometry, scale, side, episode, original = _inferred_track_frame_fixture()
    floor = float(original[1] - 3.33e-6)
    episode.update(regionRole='full_sole', worldXyzObserved=False, planeOffsetMeters=floor)
    episode['targetWorld'][1] = floor
    for supplied, expected in [(None, original[1]), (floor + .1, original[1]), (floor, floor)]:
        tracks, _ = resign_inferred_material_targets(
            rig['contactFootTracks'], points, names,
            side_axes={'left': np.repeat(side[None], len(points), axis=0)},
            native_geometry=geometry, foot_scale=scale, coupled_floor=supplied)
        assert tracks['left']['episodes'][0]['targetWorld'][1] == pytest.approx(expected, abs=1e-12)
