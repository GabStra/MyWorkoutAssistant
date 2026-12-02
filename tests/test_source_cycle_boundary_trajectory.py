'''Source-relative cycle boundary support in the shared trajectory producer.

The producer previously evaluated velocity/acceleration/jerk on open finite
differences only, so a verified repetition had no boundary objective at all.
These regressions pin the smallest opt-in behaviour: a real non-zero source
endpoint difference is reproduced (never forced to identity), the wrap interval
and seam curvature are fitted from source evidence, unobserved joints keep their
prior, and no part of the behaviour is enabled without an explicit period.
'''
import math

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from exercise_motion_pkg.articulation_trajectory import (
    fit_pose_and_temporal_trajectories,
)
from exercise_motion_pkg.models import MotionClip, MotionFrame

CHAIN = ('left_shoulder', 'left_elbow', 'left_wrist', 'left_hand')
SHOULDER = np.array([0., 1., 0.])
UPPER_LENGTH = .3
FORE_LENGTH = .3


def hinge_clip(upper_angles, fore_angles):
    '''Left arm with a real elbow pivot; bones keep fixed length.'''
    frames = []
    for index, (upper, fore) in enumerate(zip(upper_angles, fore_angles)):
        upper_dir = Rotation.from_euler('z', upper, degrees=True).apply([0., -1., 0.])
        fore_dir = Rotation.from_euler('z', fore, degrees=True).apply([0., -1., 0.])
        elbow = SHOULDER + UPPER_LENGTH * upper_dir
        wrist = elbow + FORE_LENGTH * fore_dir
        hand = wrist + FORE_LENGTH * .3 * fore_dir
        joints = {'pelvis': (0., .5, 0.), 'head': (0., 1.5, 0.)}
        joints.update({name: tuple(float(v) for v in point)
                       for name, point in zip(CHAIN, [SHOULDER, elbow, wrist, hand])})
        frames.append(MotionFrame(index / 30., joints))
    return MotionClip(30., list(frames[0].joints), frames)


def endpoint_delta(clip, name='left_wrist'):
    return (np.asarray(clip.frames[-1].joints[name])
            - np.asarray(clip.frames[0].joints[name]))


def elbow_supplement(clip):
    '''180 deg - interior elbow angle: the actual hinge bend in degrees.'''
    values = []
    for frame in clip.frames:
        elbow = np.asarray(frame.joints['left_elbow'])
        shoulder = np.asarray(frame.joints['left_shoulder'])
        wrist = np.asarray(frame.joints['left_wrist'])
        upper, fore = shoulder - elbow, wrist - elbow
        cosine = float(np.dot(upper, fore) / (np.linalg.norm(upper) * np.linalg.norm(fore)))
        values.append(180. - math.degrees(math.acos(max(-1., min(1., cosine)))))
    return np.asarray(values)


def bone_lengths(clip):
    return [math.dist(clip.frames[0].joints[a], clip.frames[0].joints[b])
            for a, b in zip(CHAIN, CHAIN[1:])]


def cyclic_fixture():
    count = 21
    progress = np.linspace(0., 1., count)
    bend = 70. * np.sin(np.pi * progress) ** 2
    ramp = 25. * progress  # legitimate non-zero endpoint difference
    source = hinge_clip(np.zeros(count), np.zeros(count) + 0.)
    target = hinge_clip(ramp, ramp + bend)
    return source, target, count / 30.


def test_cycle_boundary_reproduces_a_legitimate_nonzero_endpoint_difference():
    source, target, period = cyclic_fixture()
    desired = endpoint_delta(target)
    assert np.linalg.norm(desired) > .1  # the source genuinely ends elsewhere

    open_fit, _ = fit_pose_and_temporal_trajectories(
        source, target, (CHAIN,), timeout_seconds=30., max_evaluations=200)
    cyclic_fit, report = fit_pose_and_temporal_trajectories(
        source, target, (CHAIN,), timeout_seconds=30., max_evaluations=200,
        cycle_period_seconds=period)

    assert report['applied']
    assert report['cycleSeamIntervalSeconds'] == pytest.approx(1. / 30.)
    terms = report['finalObjectiveTerms']
    assert 'cycleSeam' in terms and 'cycleSeamCurvature' in terms
    # The boundary residual is fitted, not left at the open-difference plateau.
    assert terms['cycleSeam'] < .05 * report['initialObjectiveTerms']['cycleSeam']
    fitted = endpoint_delta(cyclic_fit)
    # Reproduces the real source endpoint difference: not zero, near the target.
    assert np.linalg.norm(fitted) == pytest.approx(np.linalg.norm(desired), rel=.08)
    assert np.linalg.norm(fitted) > 2. * np.linalg.norm(endpoint_delta(open_fit))
    # Explicitly not forced to identity.
    assert np.linalg.norm(fitted) > .5 * np.linalg.norm(desired)


def test_cycle_boundary_preserves_the_midcycle_pivot_and_bone_lengths():
    source, target, period = cyclic_fixture()
    _, report = fit_pose_and_temporal_trajectories(
        source, target, (CHAIN,), timeout_seconds=30., max_evaluations=200,
        cycle_period_seconds=period)
    assert report['applied']
    fitted, _ = fit_pose_and_temporal_trajectories(
        source, target, (CHAIN,), timeout_seconds=30., max_evaluations=200,
        cycle_period_seconds=period)
    target_bend = float(elbow_supplement(target).max())
    fitted_bend = float(elbow_supplement(fitted).max())
    assert target_bend > 40.
    assert fitted_bend >= .9 * target_bend
    for actual, expected in zip(bone_lengths(fitted), bone_lengths(source)):
        assert actual == pytest.approx(expected, abs=1e-9)


def test_cycle_objective_is_opt_in_and_rejects_an_unproven_period():
    source, target, period = cyclic_fixture()
    baseline, _ = fit_pose_and_temporal_trajectories(
        source, target, (CHAIN,), timeout_seconds=10., max_evaluations=60)
    again, _ = fit_pose_and_temporal_trajectories(
        source, target, (CHAIN,), timeout_seconds=10., max_evaluations=60,
        cycle_period_seconds=None)
    # A period that does not extend past the last sample proves nothing.
    degenerate, degenerate_report = fit_pose_and_temporal_trajectories(
        source, target, (CHAIN,), timeout_seconds=10., max_evaluations=60,
        cycle_period_seconds=(len(target.frames) - 1) / target.fps)
    assert degenerate_report['cycleSeamIntervalSeconds'] is None
    for other in (again, degenerate):
        for left, right in zip(baseline.frames, other.frames):
            assert left.joints == right.joints


def test_cycle_boundary_keeps_the_unobserved_root_depth_prior():
    count = 13
    angles = np.linspace(-20., 20., count)
    source = hinge_clip(np.zeros(count) + angles, np.zeros(count) + angles)
    proposal_frames = []
    for index, frame in enumerate(source.frames):
        joints = {name: (point[0] + .06 * math.sin(index * .5),
                         point[1] + .03 * math.cos(index * .4), point[2])
                  for name, point in frame.joints.items()}
        proposal_frames.append(frame.with_joints(joints))
    proposal = MotionClip(30., list(proposal_frames[0].joints), proposal_frames)
    source_weights = np.ones((count, len(CHAIN)))
    fitted, report = fit_pose_and_temporal_trajectories(
        source, proposal, (CHAIN,),
        observation_weights=source_weights,
        projected_observations=True,
        fit_root_translation=True,
        timeout_seconds=30., max_evaluations=120,
        cycle_period_seconds=count / 30.)
    assert report['applied']
    assert report['cycleSeamIntervalSeconds'] == pytest.approx(1. / 30.)
    source_depth = [frame.joints['pelvis'][2] for frame in source.frames]
    fitted_depth = [frame.joints['pelvis'][2] for frame in fitted.frames]
    np.testing.assert_allclose(fitted_depth, source_depth, atol=1e-12)
