"""Coupled ankle-height initialization on the shared closed-chain root solve.

A stationary ankle-height episode is a normal-axis obligation: the ankle keeps
one shared height while its horizontal placement follows the common root. These
tests cover an unpinned near-vertical leg under an opposite-leg observed XYZ
pin, an observed pin that must not be overridden, floor-enabled planting, and
the previously added free-foot lift regression.
"""
from __future__ import annotations

import json
from pathlib import Path
from time import monotonic

import numpy as np
import pytest

from exercise_motion_pkg.controlled_motion import (
    FixedRig,
    support_initialization_articulation_regressions,
)
from exercise_motion_pkg.foot_geometry import foot_scale_from_pose
from exercise_motion_pkg.joint_plant_initialization import (
    initialize_joint_plant_coordinates,
)

FIXTURE = Path(__file__).parent / 'fixtures' / 'sequence_stabilization_stance.json'


def _stance(count=8, *, drift=0.0):
    fixture = json.loads(FIXTURE.read_text())
    names = list(fixture['joints'])
    base = np.asarray([fixture['joints'][name] for name in names], dtype=float)
    points = np.tile(base, (count, 1, 1))
    if drift:
        ramp = np.linspace(-drift, drift, count)
        ankle, foot = names.index('left_ankle'), names.index('left_foot')
        points[:, ankle, 1] += ramp
        points[:, foot, 1] += ramp
    return names, points


def _run(rig, baseline, pins, targets, reference, **kwargs):
    return initialize_joint_plant_coordinates(
        rig, baseline, pins, targets, articulation_reference=reference,
        fps=30., cyclic=False, deadline=monotonic() + 25., **kwargs)


def _episode(side, names, start=2, end=6):
    return [{'side': side, 'jointIndex': names.index(f'{side}_ankle'),
             'startFrame': start, 'endFrame': end}]


def test_unpinned_height_episode_levels_near_vertical_leg_under_root_shift():
    names, points = _stance(drift=.004)
    rig = FixedRig(points, names)
    baseline = rig.initial.copy()
    source = rig.decode(baseline)
    ankle, foot = names.index('left_ankle'), names.index('left_foot')
    right_ankle, right_foot = names.index('right_ankle'), names.index('right_foot')
    pins = np.zeros(source.shape[:2], dtype=bool)
    targets = source.copy()
    pins[:, [right_ankle, right_foot]] = True
    # Observed XYZ on the opposite foot drives a real per-frame root vertical
    # shift; the near-vertical left leg is admitted only by its ankle episode.
    targets[:, [right_ankle, right_foot], 0] += .04
    targets[:, [right_ankle, right_foot], 1] += .010 * np.linspace(-1., 1., len(points))[:, None]

    without, _ = _run(rig, baseline, pins, targets, points)
    assert without is not None
    uncontrolled = rig.decode(without)[2:7, ankle, 1]
    assert np.ptp(uncontrolled) > .005

    initialized, report = _run(
        rig, baseline, pins, targets, points,
        ankle_height_episodes=_episode('left', names))
    assert initialized is not None, report
    result = rig.decode(initialized)

    # The shared root still moves, the observed XYZ pin is exact, and the
    # unpinned ankle stays on one height over the whole episode.
    root = initialized[:, :3] - baseline[:, :3]
    assert np.max(np.abs(root[:, 1])) > .001
    assert np.max(np.linalg.norm((result - targets)[pins], axis=-1)) < 1e-5
    assert np.ptp(result[2:7, ankle, 1]) < 1e-6

    # Horizontal placement follows the root (no fabricated tangential pin).
    np.testing.assert_allclose(
        result[2, ankle, 0] - source[2, ankle, 0], root[2, 0], atol=1e-6)

    episodes = report['ankleHeightEpisodes']
    assert len(episodes) == 1
    assert episodes[0]['side'] == 'left'
    assert episodes[0]['maxAbsResidualMeters'] < 1e-6
    assert support_initialization_articulation_regressions(
        points, result, names) == []


def test_height_episode_does_not_override_observed_xyz_pin():
    names, points = _stance()
    rig = FixedRig(points, names)
    baseline = rig.initial.copy()
    source = rig.decode(baseline)
    ankle, foot = names.index('left_ankle'), names.index('left_foot')
    pins = np.zeros(source.shape[:2], dtype=bool)
    targets = source.copy()
    pins[:, [ankle, foot]] = True
    targets[:, [ankle, foot], 0] += .03
    targets[:, [ankle, foot], 1] += .01

    initialized, report = _run(
        rig, baseline, pins, targets, points,
        ankle_height_episodes=_episode('left', names))
    assert initialized is not None, report
    result = rig.decode(initialized)
    # The observed anchor owns all three axes; the height episode cannot
    # relocate it into a nuisance plane.
    assert np.max(np.linalg.norm((result - targets)[pins], axis=-1)) < 1e-5
    assert report['ankleHeightEpisodes'][0]['side'] == 'left'


def test_height_episode_holds_with_floor_correction_enabled():
    names, points = _stance()
    rig = FixedRig(points, names)
    baseline = rig.initial.copy()
    source = rig.decode(baseline)
    ankle = names.index('left_ankle')
    right_ankle, right_foot = names.index('right_ankle'), names.index('right_foot')
    pins = np.zeros(source.shape[:2], dtype=bool)
    targets = source.copy()
    pins[:, [right_ankle, right_foot]] = True
    targets[:, [right_ankle, right_foot], 0] += .04
    floor = float(source[0, ankle, 1] - .02)
    axes = np.tile(np.asarray([0., 0., 1.]), (len(points), 2, 1))

    initialized, report = _run(
        rig, baseline, pins, targets, points,
        ankle_height_episodes=_episode('left', names),
        floor_y=floor, rest_pitch_radians={'left': 0., 'right': 0.},
        foot_scale=foot_scale_from_pose(source[0], names),
        side_axis_by_side=axes)
    assert initialized is not None, report
    result = rig.decode(initialized)
    assert np.ptp(result[2:7, ankle, 1]) < 1e-6
    assert report['ankleHeightEpisodes'][0]['residualRangeMeters'] < 1e-6
    assert 'materialFloor' in report


@pytest.mark.parametrize("partial", [False, True])
def test_observed_sole_plane_initializes_height_without_xyz_pin(partial):
    from exercise_motion_pkg.foot_geometry import shoe_vertices

    names, points = _stance()
    rig = FixedRig(points, names)
    source = rig.decode(rig.initial)
    pins = np.zeros(source.shape[:2], dtype=bool)
    scale = foot_scale_from_pose(source[0], names)
    axes = np.tile(np.asarray([0., 0., 1.]), (len(points), 2, 1))
    ankle, toe = names.index('left_ankle'), names.index('left_foot')
    floor = float(shoe_vertices(source[0, ankle], source[0, toe],
                               axes[0, 0], 0., scale)[:, 1].min() + .005)
    digest = 'a' * 64
    grounded = [True] * len(points)
    if partial:
        grounded[0] = grounded[-1] = False
    evidence = {'sourceVideoSha256': digest, 'footPatchEvidence': {
        'available': True, 'sourceVideoSha256': digest,
        'sourcePoseVideoSha256': digest, 'sourceFrameCount': len(points),
        'feet': {'left': {
            'states': ['unknown'] * len(points),
            'observedSolePlane': {
                'version': 1, 'source': 'observed_toe_ground_line_visible_heel',
                'sourceVideoSha256': digest, 'grounded': grounded,
            }}}}}
    initialized, report = _run(
        rig, rig.initial, pins, source.copy(), points, height_evidence=evidence,
        floor_y=floor, rest_pitch_radians={'left': 0., 'right': 0.},
        foot_scale=scale, side_axis_by_side=axes)
    assert initialized is not None, report
    result = rig.decode(initialized)
    lowest = shoe_vertices(result[:, ankle], result[:, toe],
                           axes[:, 0], 0., scale)[:, :, 1].min(axis=1)
    np.testing.assert_allclose(lowest[np.asarray(grounded)], floor, atol=1e-6)
    np.testing.assert_allclose(result[:, toe] - result[:, ankle],
                               source[:, toe] - source[:, ankle], atol=1e-6)
    root = initialized[:, :3] - rig.initial[:, :3]
    np.testing.assert_allclose(
        (result[:, ankle] - source[:, ankle])[:, [0, 2]],
        root[:, [0, 2]], atol=1e-6)
    assert not pins.any()
    if partial:
        free = ~np.asarray(grounded)
        np.testing.assert_allclose(
            result[free, ankle] - source[free, ankle], root[free], atol=1e-6)
