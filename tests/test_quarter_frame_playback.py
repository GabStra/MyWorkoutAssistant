"""Regressions for the shared quarter-frame playback residual.

The fit objective must see the same rendered-playback quantities the gates
reject.  These tests pin the three properties that make the block safe to add
to a solve: it is exactly zero on a gate-passing pose, it grows with the real
normalised excess on a failing pose (using the recorded woodchopper numbers),
and its bounded local derivative agrees with a dense finite difference on the
production shoe geometry.
"""
from __future__ import annotations

import numpy as np
import pytest

from exercise_motion_pkg import quarter_frame_playback as qfp
from exercise_motion_pkg.foot_geometry import shoe_vertices
from exercise_motion_pkg.loop_seam import seam_quality_metrics
from exercise_motion_pkg.motion_placement import root_motion_quality


def _passing_metrics():
    return {
        'left': {'maximumPenetrationMeters': 0.0004,
                 'maximumSupportErrorMeters': 0.0004},
        'right': {'maximumPenetrationMeters': 0.0018,
                  'maximumSupportErrorMeters': 0.0019},
    }


def _woodchopper_failure_metrics():
    # Exact values from generation-fit-result3 / the retained gen3 capture.
    return {
        'left': {'maximumPenetrationMeters': 0.00043563020892134485,
                 'maximumSupportErrorMeters': 0.0006582310166172167},
        'right': {'maximumPenetrationMeters': 0.002562975491431807,
                  'maximumSupportErrorMeters': 0.002562975491431807},
    }


def _loop_keys(count=12, radius=0.01):
    """A genuinely cyclic key track (last sample adjacent to the first)."""
    theta = 2. * np.pi * np.arange(count) / count
    root = np.stack([radius * np.cos(theta), np.zeros(count),
                     radius * np.sin(theta)], axis=-1)
    key = np.repeat(root[:, None, :], 4, axis=1)
    return key


def test_sole_gate_rows_are_zero_when_the_gate_passes():
    rows = qfp.sole_gate_rows(_passing_metrics())
    assert rows.shape == (4,)
    assert np.all(rows == 0.)


def test_sole_gate_rows_match_the_real_penetration_excess():
    rows = qfp.sole_gate_rows(_woodchopper_failure_metrics())
    # right penetration 2.563 mm vs 2 mm limit -> 0.2815 normalised excess
    assert rows[2] == pytest.approx(0.002562975491431807 / 0.002 - 1., abs=1e-12)
    # left penetration is inside the limit; the left support term is too
    assert rows[0] == 0.
    assert rows[1] == 0.
    # right support equals the penetration here (2.563 mm vs 3 mm limit) -> 0
    assert rows[3] == 0.


def test_root_continuity_excess_agrees_with_the_gate_owner():
    fps, scale = 30., 1.7
    smooth = np.stack([np.linspace(0., 1., 12), np.zeros(12), np.zeros(12)], axis=-1)
    assert qfp.root_continuity_excess(smooth, fps=fps, scale=scale) == 0.
    kinked = smooth.copy()
    kinked[6] += np.array([0., 0.30, 0.])  # 0.30 m jump -> large second difference
    owner = root_motion_quality(kinked, fps, scale)
    assert owner['passed'] is False
    expected = owner['maximumSecondDifferenceMetersAt30Hz'] / owner['limitMetersAt30Hz'] - 1.
    assert qfp.root_continuity_excess(kinked, fps=fps, scale=scale) == pytest.approx(
        expected, rel=1e-12)


def test_seam_velocity_excess_agrees_with_the_gate_owner():
    fps, scale = 30., 1.7
    pts = _loop_keys()
    assert qfp.seam_velocity_excess(pts, fps=fps, scale=scale) == pytest.approx(0., abs=1e-12)
    broken = pts.copy()
    broken[0, 0] += np.array([0., 0.25, 0.])  # wrap pop of 0.25 m
    owner = seam_quality_metrics(broken, fps=fps, scale=scale)
    limit = owner['seamVelocityMismatchLimitMetersPerSecond']
    expected = owner['seamVelocityMismatchMetersPerSecond'] / limit - 1.
    assert qfp.seam_velocity_excess(broken, fps=fps, scale=scale) == pytest.approx(
        expected, rel=1e-9)


def test_dense_playback_grid_includes_the_cyclic_seam_sample():
    key = np.zeros((9, 3, 3))
    key[:, :, 0] = np.arange(9)[:, None]
    sub_cursors = (np.arange(9)[:, None] + np.array([.25, .5, .75])).ravel()
    sub = np.zeros((len(sub_cursors), 3, 3))
    cursors, points = qfp.dense_playback_grid(
        key, sub, sub_cursors, cyclic=True)
    assert len(points) == len(cursors) == 9 + len(sub_cursors) + 1
    assert cursors[-1] == pytest.approx(9.)          # wrapped first key
    assert np.allclose(points[-1], key[0])           # seam == first key
    linear = qfp.dense_playback_grid(key, sub, sub_cursors, cyclic=False)
    assert linear[0][-1] == pytest.approx(8.75)


def test_quarter_frame_block_is_zero_on_a_passing_pose_and_nonzero_on_failure():
    key = _loop_keys()
    passing = qfp.quarter_frame_playback_rows(
        sole_metrics=_passing_metrics(), key_points=key, root_index=0,
        fps=30., scale=1.7, cyclic=True)
    assert np.allclose(passing, 0.)
    failing = qfp.quarter_frame_playback_rows(
        sole_metrics=_woodchopper_failure_metrics(), key_points=key, root_index=0,
        fps=30., scale=1.7, cyclic=True)
    assert failing[2] > 0.   # right penetration row is the real offender
    assert np.count_nonzero(failing) >= 1


def test_sparse_local_jacobian_matches_dense_fd_on_production_shoe_geometry():
    # A real nonlinear production sole function: the lowest shoe vertex height
    # as the ankle/toe/side inputs move, exactly what the playback gate reads.
    floor = 0.0
    foot_scale = 0.35
    side = np.array([[1., 0., 0.]])

    def section(q):
        ankle = q[:3][None, :]
        toe = q[3:6][None, :]
        vertices = shoe_vertices(ankle, toe, side, None, foot_scale)
        lowest = float(vertices[0, :, 1].min())
        penetration = max(0., floor - lowest)
        return qfp.sole_gate_rows({'left': {'maximumPenetrationMeters': penetration,
                                            'maximumSupportErrorMeters': penetration},
                                   'right': {'maximumPenetrationMeters': 0.,
                                             'maximumSupportErrorMeters': 0.}})

    q0 = np.array([0.0, -0.02, 0.0, 0.0, -0.05, 0.10, 1.0, 0.0, 0.0])
    columns = [1, 4]  # ankle y, toe y
    jac, used = qfp.sparse_local_jacobian(section, q0, columns, step=1e-6)
    assert used.tolist() == [1, 4]
    for position, column in enumerate(columns):
        plus = q0.copy(); plus[column] += 1e-6
        minus = q0.copy(); minus[column] -= 1e-6
        dense = (section(plus) - section(minus)) / 2e-6
        assert np.allclose(jac[:, position], dense, atol=1e-6)
    assert np.max(np.abs(jac)) > 0.


def test_foot_chain_columns_are_local_and_bounded():
    class _Rig:
        width = 24
        names = ['pelvis', 'left_knee', 'left_ankle', 'left_foot',
                 'right_knee', 'right_ankle', 'right_foot']
        # ``slots`` is keyed by joint *index* in the real FixedRig.
        slots = {1: 3, 2: 6, 3: 9, 4: 12, 5: 15, 6: 18}

    cols = qfp.foot_chain_columns(_Rig(), 4, [3, 0], sides=('left',))
    assert cols == sorted(set(cols))
    # root + left knee/ankle/foot at two frames, 3 components each
    assert len(cols) == 2 * (3 + 3 * 3)
    assert all(0 <= c < 4 * 24 for c in cols)


@pytest.mark.parametrize("cyclic", [False, True])
def test_dense_root_uses_actual_clock_and_all_seam_stencils(cyclic):
    # The largest acceleration is at cursor zero: appending only the first
    # point misses this stencil, and N/(N-1) invents a different cyclic clock.
    n, fps, scale = 9, 24., 1.7
    cursors = np.arange(n * 4 if cyclic else (n - 1) * 4 + 1) / 4.
    points = np.zeros((len(cursors), 1, 3))
    points[0, 0, 1] = .03
    if cyclic:
        points[-1, 0, 1] = -.02
    key_mask = cursors % 1 == 0
    rows = qfp.quarter_frame_playback_rows(
        sole_metrics=_passing_metrics(), key_points=points[key_mask],
        subframe_points=points[~key_mask], subframe_cursors=cursors[~key_mask],
        root_index=0, fps=fps, scale=scale, cyclic=cyclic)
    repeated = np.concatenate((points, points)) if cyclic else points
    owner = root_motion_quality(repeated[:, 0], fps * 4, scale)
    expected = max(0., owner['maximumSecondDifferenceMetersAt30Hz'] /
                   owner['limitMetersAt30Hz'] - 1.)
    assert rows[5] == pytest.approx(expected, rel=1e-12)


def test_nonuniform_root_clock_uses_physical_acceleration():
    cursors = np.array([0., .1, .4, 1., 1.9])
    root = np.zeros((len(cursors), 3))
    root[:, 0] = cursors ** 2
    assert qfp.timed_root_continuity_excess(
        cursors, root, fps=30., scale=1.) == pytest.approx(39.)
    with pytest.raises(ValueError, match="strictly increasing"):
        qfp.timed_root_continuity_excess(
            [0., 0., 1.], root[:3], fps=30., scale=1.)


def test_rendered_seam_authority_overrides_failing_stored_proxy():
    key = _loop_keys()
    key[0, 0, 1] += .25
    assert qfp.seam_velocity_excess(key, fps=30., scale=1.7) > 0
    rows = qfp.quarter_frame_playback_rows(
        sole_metrics=_passing_metrics(), key_points=key, root_index=0,
        fps=30., scale=1.7, cyclic=True,
        rendered_seam_velocity=1.7e-8, rendered_seam_limit=.0017)
    assert rows[-1] == 0.


def test_root_stencil_basis_closes_wrap_dependencies_without_fixing_other_joints():
    basis, frames = qfp.root_stencil_basis(
        12, 9, [0.], sample_spacing=.25, cyclic=True)
    assert frames == [0, 1, 2, 10, 11]
    assert basis.shape == (108, 15)
    assert np.linalg.matrix_rank(basis) == 15
    assert not basis.reshape(12, 9, -1)[:, 3:].any()

def test_native_height_rows_use_the_2mm_production_limit_per_side():
    # The audit's exact by-side values: right is 2.604 mm against 2 mm, left
    # 4.814 mm. The old footer used the 3 mm support limit and the max over
    # both sides, which read the right row as zero.
    rows = qfp.native_height_gate_rows({'bySide': {
        'left': {'maximumErrorMeters': 0.004814275967759851},
        'right': {'maximumErrorMeters': 0.0026039905973878064},
    }})
    assert rows[0] == pytest.approx(0.004814275967759851 / 0.002 - 1., abs=1e-12)
    assert rows[1] == pytest.approx(0.0026039905973878064 / 0.002 - 1., abs=1e-12)
    assert rows[1] > 0.
    assert qfp.native_height_gate_rows(None).tolist() == [0., 0.]


def test_quarter_frame_block_appends_native_height_rows_without_moving_old_ones():
    key = _loop_keys()
    rows = qfp.quarter_frame_playback_rows(
        sole_metrics=_woodchopper_failure_metrics(), key_points=key, root_index=0,
        fps=30., scale=1.7, cyclic=True,
        native_height_metrics={'bySide': {
            'left': {'maximumErrorMeters': 0.004814275967759851},
            'right': {'maximumErrorMeters': 0.0026039905973878064}}})
    assert rows.shape == (9,)
    assert rows[2] > 0.  # right penetration keeps its historical index
    assert rows[7] == pytest.approx(0.004814275967759851 / 0.002 - 1., abs=1e-12)
    assert rows[8] == pytest.approx(0.0026039905973878064 / 0.002 - 1., abs=1e-12)
    # The native rows are part of the production gate, not an opt-in extra.
    default = qfp.quarter_frame_playback_rows(
        sole_metrics=_woodchopper_failure_metrics(), key_points=key, root_index=0,
        fps=30., scale=1.7, cyclic=True)
    assert default.shape == (9,)
    assert default[7:].tolist() == [0., 0.]


def test_dense_root_continuity_samples_expose_the_same_offending_cursor():
    cursors = np.array([0., .25, .5, .75, 1., 1.25, 1.5, 1.75, 2.])
    root = np.zeros((len(cursors), 3))
    root[:, 1] = np.linspace(0., .04, len(cursors))
    root[4, 1] += .25
    samples = qfp.dense_root_continuity_samples(
        cursors, root, fps=30., scale=1.7)
    assert max(sample['excess'] for sample in samples) == pytest.approx(
        qfp.timed_root_continuity_excess(cursors, root, fps=30., scale=1.7))
    offenders = [sample for sample in samples if sample['excess'] > 0.]
    assert offenders
    assert all(0. <= sample['cursor'] <= 2. for sample in offenders)
