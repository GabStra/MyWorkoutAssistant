"""Focused opt-in proposal contract; no detector or GPU dependencies."""
from copy import deepcopy

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from exercise_motion_pkg import controlled_motion as cm
from exercise_motion_pkg import native_foot_observations
from exercise_motion_pkg.smpl_joint_names import SMPL_JOINT_NAMES
from test_source_motion_cleanup import _rest_pose


def _case(monkeypatch):
    names = list(SMPL_JOINT_NAMES)
    points = np.tile(_rest_pose(), (4, 1, 1))
    points[:, :, 1] += 1.5
    rig = cm.FixedRig(points, names)
    points = rig.decode(rig.initial)
    frames = [dict(sourceTimeSec=t, timeSec=t - 12.,
                   joints=dict(zip(names, row.tolist())))
              for t, row in zip((12., 12.1, 12.25, 12.4), points)]
    candidate = dict(jointNames=names, frames=frames, fps=10,
                     fixedRig=dict(coordinates=rig.initial.tolist(),
                                   offsets=rig.offsets.tolist(),
                                   rotationJointNames=[names[j] for j in rig.active]))
    projection = np.array([[1., 0., 0.], [0., 1., 0.]])
    constraint = dict(available=True, projection=projection, offset=np.zeros(2),
                      normalization=1., observations=[
                          dict(leftFrame=i, rightFrame=i, alpha=0.,
                               jointIndex=j, sourcePoint=points[i, j] @ projection.T,
                               confidenceWeight=1.)
                          for i in range(4) for j in range(len(names))])

    def markers(payload, observations, **kwargs):
        foot = names.index(observations[0]['motionSide'] + '_foot')
        return dict(toe=points[:, foot] + [0., 0., .05],
                    heel=points[:, foot] - [0., 0., .05])

    monkeypatch.setattr(native_foot_observations, 'playback_foot_markers', markers)
    return candidate, constraint, points, rig


def test_coupled_proposal_preserves_raised_support_clock_and_anatomy(monkeypatch):
    candidate, constraint, points, rig = _case(monkeypatch)
    before = deepcopy(candidate)
    proposal, report = cm.propose_coupled_source_trajectory(
        candidate, constraint, supported_marker_masks={('left', 'toe'): [True] * 4},
        control_count=4, max_evaluations=1)
    actual = np.asarray([[f['joints'][n] for n in candidate['jointNames']]
                         for f in proposal['frames']])
    np.testing.assert_allclose(actual, points, atol=1e-10)
    assert candidate == before
    assert [f['sourceTimeSec'] for f in proposal['frames']] == [12., 12.1, 12.25, 12.4]
    assert actual[:, rig.names.index('left_foot'), 1].min() > .5
    assert report['floorAssumed'] is False
    assert report['accepted'] is False
    assert proposal['fixedRig']['offsets'] == before['fixedRig']['offsets']


def test_coupled_proposal_rejects_reordered_source_clock(monkeypatch):
    candidate, constraint, _, _ = _case(monkeypatch)
    candidate['frames'][2]['sourceTimeSec'] = 12.
    with pytest.raises(ValueError, match='ordered source clock'):
        cm.propose_coupled_source_trajectory(candidate, constraint,
                                             supported_marker_masks={}, control_count=4)


def test_coupled_proposal_transports_serialized_edge_axes(monkeypatch):
    candidate, constraint, points, rig = _case(monkeypatch)
    key = "left_elbow->left_wrist"
    axis = np.array([0., 0., 1.])
    for frame in candidate["frames"]:
        frame["boneSides"] = {key: axis.tolist()}
    turn = Rotation.from_rotvec([0., .2, 0.])
    for observation in constraint["observations"]:
        observation["sourcePoint"] = (
            turn.apply(points[observation["leftFrame"], observation["jointIndex"]])
            @ constraint["projection"].T)
    before = np.asarray(candidate["fixedRig"]["coordinates"])
    proposal, _ = cm.propose_coupled_source_trajectory(
        candidate, constraint, supported_marker_masks={}, control_count=4,
        max_evaluations=3)
    after = np.asarray(proposal["fixedRig"]["coordinates"])
    assert np.max(np.abs(after - before)) > 1e-5
    joint = rig.names.index("left_wrist")
    old_world = rig.global_rotations(before)[joint]
    new_world = rig.global_rotations(after)[joint]
    expected = np.einsum("fij,fkj,k->fi", new_world, old_world, axis)
    np.testing.assert_allclose(
        [frame["boneSides"][key] for frame in proposal["frames"]], expected, atol=1e-10)
