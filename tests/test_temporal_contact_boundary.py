"""Focused, dense (nonzero) regression for temporal contact-boundary rolling.

The tests exercise the real geometry of a rigid shoe cloud placed by the foot
frame over a dense subframe grid.  They contrast the physically correct rigid
pivot roll with the decoupled ankle-height / foot-pitch blend that the retained
woodchopper fit actually produces across a pivot->flat sole boundary (measured
an `-32.5 mm` toe penetration at cursor 40.5, because the contact IK drives the
ankle to the flat height faster than the pitch flattens).
"""
import numpy as np

from exercise_motion_pkg.temporal_contact_boundary import (
    boundary_phase_schedule, foot_frame, lowest_vertex_gap, place_sole_vertices,
    rigid_foot_roll, second_difference,
)


FOOT_LENGTH = 0.22
GAMMA_DEG = 45.0


def _shoe_local():
    # Sole plate in the foot frame: forward x lateral at up=0, toe pivot corner
    # at the foot-frame origin (measured from the toe along `forward`).
    forward = np.array([-0.26, -0.13, 0.0, 0.0])
    lateral = np.array([-0.05, -0.05, 0.05, 0.05])
    return np.column_stack([forward, lateral, np.zeros(4)])


def _poses():
    lateral = np.array([0.0, 0.0, -1.0])
    toe = np.zeros(3)
    gamma = np.radians(GAMMA_DEG)
    forward_a = np.array([np.cos(gamma), -np.sin(gamma), 0.0])
    forward_b = np.array([1.0, 0.0, 0.0])
    ankle_a = toe - FOOT_LENGTH * forward_a
    ankle_b = toe - FOOT_LENGTH * forward_b
    return (ankle_a, toe, lateral), (ankle_b, toe, lateral), forward_a, forward_b


def _decoupled_blend(pose_a, pose_b, forward_a, forward_b, alphas):
    """Ankle height eased fast (contact IK) while pitch eases linearly."""
    beta = 1.0 - (1.0 - alphas) ** 3
    ankle = (1.0 - beta)[:, None] * pose_a[0] + beta[:, None] * pose_b[0]
    forward = (1.0 - alphas)[:, None] * forward_a + alphas[:, None] * forward_b
    forward /= np.linalg.norm(forward, axis=1, keepdims=True)
    toe = ankle + FOOT_LENGTH * forward
    lateral = np.repeat(pose_a[2][None, :], alphas.size, axis=0)
    return ankle, toe, lateral


def test_rigid_roll_keeps_sole_on_floor_while_decoupled_blend_penetrates():
    pose_a, pose_b, fwd_a, fwd_b = _poses()
    local = _shoe_local()
    alphas = boundary_phase_schedule(41, easing="linear")

    gap_a = lowest_vertex_gap(place_sole_vertices(*pose_a, local), 0.0)
    gap_b = lowest_vertex_gap(place_sole_vertices(*pose_b, local), 0.0)
    assert abs(gap_a) < 1e-9 and abs(gap_b) < 1e-9
    # The heel is genuinely raised at the pivot end.
    assert place_sole_vertices(*pose_a, local)[0][:, 1].max() > 0.10

    roll = rigid_foot_roll(*pose_a, *pose_b, alphas)
    roll_gap = lowest_vertex_gap(place_sole_vertices(*roll, local), 0.0)
    assert roll_gap.min() > -1e-9, roll_gap.min()           # never penetrates
    # Heel descends monotonically as the foot flattens.
    heel_heights = place_sole_vertices(*roll, local)[:, :, 1].max(axis=1)
    assert np.all(np.diff(heel_heights) <= 1e-9)
    assert heel_heights[0] > 0.10 and abs(heel_heights[-1]) < 1e-9

    naive = _decoupled_blend(pose_a, pose_b, fwd_a, fwd_b, alphas)
    naive_gap = lowest_vertex_gap(place_sole_vertices(*naive, local), 0.0)
    assert naive_gap.min() < -0.005, naive_gap.min()        # defect reproduced
    interior = (alphas > 0.05) & (alphas < 0.95)
    assert np.all(roll_gap[interior] > naive_gap[interior])


def test_rigid_roll_is_exact_rigid_and_endpoint_preserving():
    pose_a, pose_b, _, _ = _poses()
    alphas = np.linspace(0.0, 1.0, 21)
    ankle, toe, lateral = rigid_foot_roll(*pose_a, *pose_b, alphas)
    np.testing.assert_allclose(ankle[0], pose_a[0], atol=1e-12)
    np.testing.assert_allclose(toe[0], pose_a[1], atol=1e-12)
    np.testing.assert_allclose(lateral[0], pose_a[2], atol=1e-12)
    np.testing.assert_allclose(ankle[-1], pose_b[0], atol=1e-10)
    np.testing.assert_allclose(toe[-1], pose_b[1], atol=1e-10)
    np.testing.assert_allclose(lateral[-1], pose_b[2], atol=1e-10)
    rest = np.linalg.norm(pose_a[0] - pose_a[1])
    np.testing.assert_allclose(np.linalg.norm(ankle - toe, axis=1), rest, atol=1e-10)
    naive_ankle = (1.0 - alphas)[:, None] * pose_a[0] + alphas[:, None] * pose_b[0]
    naive_toe = (1.0 - alphas)[:, None] * pose_a[1] + alphas[:, None] * pose_b[1]
    assert np.linalg.norm(naive_ankle - naive_toe, axis=1).min() < rest - 1e-4


def test_phase_schedule_is_monotone_normalized_and_bounded():
    linear = boundary_phase_schedule(13, easing="linear")
    assert abs(linear[0]) < 1e-12 and abs(linear[-1] - 1.0) < 1e-12
    for easing in ("smoothstep", "smootherstep"):
        phase = boundary_phase_schedule(13, easing=easing)
        assert abs(phase[0]) < 1e-12 and abs(phase[-1] - 1.0) < 1e-12
        assert np.all(np.diff(phase) >= -1e-12)
        assert np.max(np.abs(second_difference(phase))) < 0.05


def test_place_sole_vertices_matches_frame_definition():
    pose_a, _, _, _ = _poses()
    local = _shoe_local()
    placed = place_sole_vertices(*pose_a, local)[0]
    basis = foot_frame(*pose_a)
    expected = pose_a[1][None, :] + local @ basis.T
    np.testing.assert_allclose(placed, expected, atol=1e-12)
