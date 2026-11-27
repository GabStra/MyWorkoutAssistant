"""Shared torso-basis hinge comparison keeps frame placement out of knee fidelity."""
import numpy as np
from scipy.spatial.transform import Rotation

from exercise_motion_pkg.controlled_motion import (
    ARTICULATIONS, hinge_coordinates, transported_hinge_dots)


def _standing_pose():
    joints = {
        'pelvis': (0., 1., 0.), 'neck': (0., 1.8, 0.), 'head': (0., 2., 0.),
        'left_shoulder': (-.2, 1.7, 0.), 'right_shoulder': (.2, 1.7, 0.),
        'left_elbow': (-.5, 1.5, .1), 'right_elbow': (.5, 1.5, .1),
        'left_wrist': (-.7, 1.3, .2), 'right_wrist': (.7, 1.3, .2),
        'left_hip': (-.1, 1., 0.), 'right_hip': (.1, 1., 0.),
        'left_knee': (-.1, .55, .08), 'right_knee': (.1, .55, .08),
        'left_ankle': (-.1, .1, 0.), 'right_ankle': (.1, .1, 0.),
        'left_foot': (-.1, .05, .15), 'right_foot': (.1, .05, .15),
    }
    names = list(joints)
    return names, np.asarray([joints[name] for name in names], dtype=float)


def _columns(names):
    specs = [spec for spec in ARTICULATIONS if spec[0].endswith(('_knee', '_elbow'))]
    return specs, {spec[0]: index for index, spec in enumerate(specs)}


def _translated_candidate(names, source):
    candidate = source.copy()
    groups = {
        'left_leg': ('left_hip', 'left_knee', 'left_ankle', 'left_foot'),
        'right_leg': ('right_hip', 'right_knee', 'right_ankle', 'right_foot'),
        'left_arm': ('left_shoulder', 'left_elbow', 'left_wrist'),
        'right_arm': ('right_shoulder', 'right_elbow', 'right_wrist'),
        'upper': ('neck', 'head'),
    }
    deltas = {
        'left_leg': (0.0067, -0.0005, 0.0209),
        'right_leg': (0.0066, -0.0005, 0.0209),
        'left_arm': (-0.0255, 0.0204, -0.0358),
        'right_arm': (-0.0401, -0.0155, 0.0299),
        'upper': (-0.0493, 0.0019, -0.0009),
    }
    index = {name: i for i, name in enumerate(names)}
    for group, members in groups.items():
        for member in members:
            candidate[index[member]] += np.asarray(deltas[group])
    return candidate


def test_shared_basis_ignores_torso_translation_but_detects_bend_twist():
    names, source = _standing_pose()
    specs, column = _columns(names)
    candidate = _translated_candidate(names, source)
    source = source[None, ...]
    candidate = candidate[None, ...]

    source_parent, source_bend, _ = hinge_coordinates(source, names)
    shared_parent, shared_bend, _ = hinge_coordinates(
        candidate, names, basis_points=source)
    shared_dots = transported_hinge_dots(
        source_parent, source_bend, shared_parent, shared_bend)[0]
    own_parent, own_bend, _ = hinge_coordinates(candidate, names)
    own_dots = transported_hinge_dots(
        source_parent, source_bend, own_parent, own_bend)[0]

    for spec in specs:
        np.testing.assert_allclose(
            shared_dots[column[spec[0]]], 1., atol=1e-10,
            err_msg=f'{spec[0]} must be frame-invariant')
    # Per-group limb translations rotate the torso basis; the old per-pose
    # comparison manufactures a deviation even though world limbs are unchanged.
    assert np.min(own_dots) < 1. - 1e-6

    # A real 20 degree twist of the knee bend about the hip-ankle axis must still
    # register beyond the 10 degree source hinge tolerance.
    index = {name: i for i, name in enumerate(names)}
    hip, knee, ankle = (index[name] for name in
                        ('left_hip', 'left_knee', 'left_ankle'))
    axis = candidate[0, ankle] - candidate[0, hip]
    axis = axis / np.linalg.norm(axis)
    twist = Rotation.from_rotvec(axis * np.deg2rad(20.))
    twisted = candidate.copy()
    twisted[0, knee] = candidate[0, hip] + twist.apply(
        candidate[0, knee] - candidate[0, hip])
    twisted_parent, twisted_bend, _ = hinge_coordinates(
        twisted, names, basis_points=source)
    twisted_dots = transported_hinge_dots(
        source_parent, source_bend, twisted_parent, twisted_bend)[0]
    assert twisted_dots[column['left_knee']] < np.cos(np.deg2rad(10.))
