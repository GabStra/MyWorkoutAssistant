import numpy as np
import pytest

from exercise_motion_pkg.contact_constraints import (
    weighted_stationary_anchor,
    weighted_stationary_anchor_jacobian,
)


def test_joint_key_and_subframe_weighted_projection_is_not_key_only_mean():
    points = np.array([[0., 0., 0.], [10., 0., 0.]])
    anchors, residuals, active = weighted_stationary_anchor(
        points, [1., 1.], [0, 0],
    )
    assert anchors.shape == (1, 3)
    np.testing.assert_allclose(anchors[0], [5., 0., 0.])
    np.testing.assert_allclose(residuals[:, 0], [-5., 5.])
    assert active.tolist() == [True, True]


def test_weighted_anchor_and_reduced_jacobian_finite_difference():
    points = np.array([[0., 1., 2.], [3., -1., 4.], [1., 5., -2.]])
    jac = np.array([[[1.], [2.], [0.]], [[-2.], [1.], [3.]],
                    [[4.], [-1.], [2.]]])
    weights = np.array([1., 3., 2.])
    ids = np.array([0, 0, 1])
    _, residual, _ = weighted_stationary_anchor(points, weights, ids)
    projected_jac = weighted_stationary_anchor_jacobian(jac, weights, ids)
    eps = 1e-6
    _, plus, _ = weighted_stationary_anchor(points + eps * jac[:, :, 0], weights, ids)
    _, minus, _ = weighted_stationary_anchor(points - eps * jac[:, :, 0], weights, ids)
    np.testing.assert_allclose((plus - minus) / (2 * eps), projected_jac[:, :, 0], atol=1e-9)
    for episode in (0, 1):
        use = ids == episode
        np.testing.assert_allclose(np.einsum("i,ij->j", weights[use], residual[use]), 0, atol=1e-12)
        np.testing.assert_allclose(np.einsum("i,ijk->jk", weights[use], projected_jac[use]), 0, atol=1e-12)


def test_weighted_least_squares_rows_and_jacobian_use_sqrt_weights():
    points = np.array([[0., 0., 0.], [10., 0., 0.]])
    weights = np.array([1., 3.])
    ids = np.array([0, 0])
    direction = np.array([[[1.], [0.], [0.]], [[0.], [0.], [0.]]])
    anchors, residuals, _ = weighted_stationary_anchor(points, weights, ids)
    jacobian = weighted_stationary_anchor_jacobian(direction, weights, ids)
    np.testing.assert_allclose(anchors[0], [7.5, 0., 0.])
    eps = 1e-6
    _, plus, _ = weighted_stationary_anchor(points + eps * direction[:, :, 0], weights, ids)
    _, minus, _ = weighted_stationary_anchor(points - eps * direction[:, :, 0], weights, ids)
    np.testing.assert_allclose(
        np.sqrt(weights)[:, None] * (plus - minus) / (2 * eps),
        np.sqrt(weights)[:, None] * jacobian[:, :, 0], atol=1e-9)
    np.testing.assert_allclose(np.sum(weights[:, None] * residuals, axis=0), 0., atol=1e-12)


def test_fitter_projects_one_inferred_episode_without_touching_other_contacts():
    from types import SimpleNamespace
    from exercise_motion_pkg.controlled_motion import _project_inferred_stationary_targets

    keys = np.array([[[0., 0., 0.], [1., 0., 0.]],
                     [[2., 0., 0.], [2., 0., 0.]],
                     [[9., 0., 0.], [3., 0., 0.]]])
    sub = np.array([[[4., 0., 0.], [1.5, 0., 0.]],
                    [[8., 0., 0.], [2.5, 0., 0.]]])
    key_targets, sub_targets = np.full_like(keys, 7.), np.full_like(sub, 7.)
    key_pinned = np.ones(keys.shape[:2], dtype=bool)
    sub_pinned = np.ones(sub.shape[:2], dtype=bool)
    authority = SimpleNamespace(joint_name='left_ankle', fit_frames=(0, 1))
    result, samples, episodes = _project_inferred_stationary_targets(
        keys, sub, key_targets, sub_targets, key_pinned, sub_pinned,
        [0, 1], [1, 2], ['left_ankle', 'right_ankle'], [authority])
    np.testing.assert_allclose(result[:2, 0, 0], 2.)
    assert samples[0, 0, 0] == 2.
    assert result[2, 0, 0] == samples[1, 0, 0] == 7.
    assert np.all(result[:, 1] == 7.)
    assert episodes[0]['subframeRows'].tolist() == [0]
    with pytest.raises(ValueError, match='overlap'):
        _project_inferred_stationary_targets(
            keys, sub, key_targets, sub_targets, key_pinned, sub_pinned,
            [0, 1], [1, 2], ['left_ankle', 'right_ankle'], [authority, authority])


def test_inferred_sole_anchor_projection_matches_playback_and_its_derivative():
    from types import SimpleNamespace
    from exercise_motion_pkg.controlled_motion import _project_inferred_stationary_targets
    from exercise_motion_pkg.rig_playback import _inferred_flat_sole_ankle_target

    keys = np.array([[[.3, .2, .4]], [[.4, .3, .5]]])
    sub = np.array([[[.35, .25, .45]]])
    episode = {'targetWorld': [0., 0., 0.], 'surfaceNormal': [0., 1., 0.],
               'materialOffsetLocalMeters': [.2, 0., .04],
               'soleNormalLocalMeters': [0., 0., 1.], 'referenceLengthMeters': .2}
    authority = SimpleNamespace(joint_name='left_ankle', fit_frames=(0, 1),
                                material_episode=episode, foot_length=.2)

    def project(k, s):
        return _project_inferred_stationary_targets(
            k, s, np.zeros_like(k), np.zeros_like(s),
            np.ones((2, 1), bool), np.ones((1, 1), bool),
            [0], [1], ['left_ankle'], [authority])[2][0]

    result = project(keys, sub)
    np.testing.assert_allclose(_inferred_flat_sole_ankle_target(
        result['target'], episode, .2), result['target'], atol=1e-12)
    direction = np.array([.3, -.1, .2])
    h = 1e-6
    plus = project(keys + h * direction, sub + h * direction)['target']
    minus = project(keys - h * direction, sub - h * direction)['target']
    np.testing.assert_allclose((plus - minus) / (2 * h),
                               result['anchorJacobian'] @ direction, atol=1e-9)


@pytest.mark.parametrize("weights,ids", [
    ([1.], [0, 0]), ([1., 1.], [0]), ([1., -1.], [0, 0]),
    ([1., 1.], [0, 2]), ([0., 0.], [0, 0]),
    ([1., 1.], [0.2, 0.8]), ([1., 1.], [True, False]),
])
def test_rejects_malformed_or_zero_weight_episodes(weights, ids):
    with pytest.raises(ValueError):
        weighted_stationary_anchor(np.zeros((2, 3)), weights, ids)
