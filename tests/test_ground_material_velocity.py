import numpy as np

from exercise_motion_pkg.coupled_trajectory_initialization import _ground_material_velocity


def measure(vertices):
    return _ground_material_velocity(
        vertices, np.arange(len(vertices), dtype=float), 0.,
        cyclic=False, period=float(len(vertices)), contact_tolerance=.002)


def test_switching_lowest_vertex_is_not_material_sliding():
    # Two distinct material points alternate as the lowest support. Their
    # tangential coordinates stay fixed: differentiating the selected point
    # would invent a one-meter movement at the contact transfer.
    vertices = np.array([[[0., 0., 0.], [1., .001, 0.]],
                         [[0., .001, 0.], [1., 0., 0.]],
                         [[0., 0., 0.], [1., .001, 0.]]])
    np.testing.assert_array_equal(measure(vertices), 0.)


def test_grounded_translation_is_measured_but_airborne_translation_is_not():
    vertices = np.zeros((3, 2, 3))
    vertices[:, :, 0] = np.arange(3)[:, None] * .1
    vertices[:, 1, 1] = .01
    np.testing.assert_allclose(measure(vertices), [[.1, 0.]] * 3)
    vertices[:, :, 1] += .003
    np.testing.assert_array_equal(measure(vertices), 0.)


def test_rotation_about_stationary_support_is_not_frozen():
    angle = np.array([.1, .2, .3])
    vertices = np.zeros((3, 2, 3))
    vertices[:, 1, 0] = np.cos(angle)
    vertices[:, 1, 1] = np.sin(angle)
    np.testing.assert_array_equal(measure(vertices), 0.)
