import numpy as np
from types import SimpleNamespace

from exercise_motion_pkg.controlled_motion import FixedRig
from exercise_motion_pkg.coupled_trajectory_initialization import ProductionTrajectory
from test_joint_plant_initialization import _stance


def test_geometry_intent_requires_explicit_authority_and_defaults_to_noop():
    import pytest
    from exercise_motion_pkg.hybrid_geometry_intent import prepare_geometry_intent

    value = np.array([.1, .2])
    unchanged, report = prepare_geometry_intent(
        SimpleNamespace(observations={}), value, np.ones(2))
    assert unchanged is value
    assert report == {"applied": False}
    with pytest.raises(ValueError, match="explicit user authority"):
        prepare_geometry_intent(
            SimpleNamespace(observations={"inferredGeometryIntent": {
                "alignFootHeadingDuringSourceTurn": ["right"]}}), value, np.ones(2))


def test_cyclic_source_fidelity_wraps_instead_of_holding_last_frame(monkeypatch):
    from exercise_motion_pkg import main_path_cleanup

    reference = np.array([[[0., 0., 0.]], [[2., 0., 0.]]])
    samples = np.array([[[0., 0., 0.]], [[1., 0., 0.]],
                        [[2., 0., 0.]], [[1., 0., 0.]]])
    problem = SimpleNamespace(
        count=2, cyclic=True, fps=10., reference=reference,
        observations={"sourceTimesSec": [0., .1]}, payload={},
        rig=SimpleNamespace(names=["pelvis"]), reach_conditioning=np.zeros((4, 1)),
        evaluate=lambda *args: (np.ones((4, 1)), np.zeros((2, 3)),
                                samples, [], {}, np.arange(4)/2))
    monkeypatch.setattr(main_path_cleanup, "sampled_orientation_frames",
                        lambda *args, **kwargs: (
                            ["pelvis"], np.tile(np.eye(3), (4, 1, 1, 1))))
    rows = ProductionTrajectory.joint_residual(problem, np.zeros(1), 2)
    np.testing.assert_array_equal(rows[:, 2:5], 0.)


def test_changed_pivot_root_seed_restores_both_leg_reach_before_ik(monkeypatch):
    from exercise_motion_pkg.hybrid_geometry_intent import _seed_reachable_root
    from exercise_motion_pkg import contact_interpolation, support_geometry

    names = [s+"_"+p for s in ("left", "right") for p in ("hip", "knee", "ankle", "foot")]
    rest = np.array([[-.2, 1., 0.], [-.2, .5, 0.], [-.2, 0., 0.], [-.2, 0., .1],
                     [.2, 1., 0.], [.2, .5, 0.], [.2, 0., 0.], [.2, 0., .1]])
    count = 5
    tracks = {side: {"episodes": [dict(
        startFrame=0, endFrame=count-1, mode="stationary",
        surfaceNormal=[0., 1., 0.], targetWorld=[x, 0., 0.])]}
        for side, x in (("left", -.2), ("right", .2))}
    problem = SimpleNamespace(
        count=count, width=3, pose_size=count*3, fps=30., cyclic=True,
        observations={"sourceTimesSec": np.arange(count)/30.},
        geometry={"sides": {"left": {}, "right": {}}}, scale=1.,
        rig=SimpleNamespace(names=names, decode=lambda q: rest[None]+q[:, None]),
        pose_coordinates=lambda v: v.reshape(count, 3),
        contact_tracks=lambda v: tracks)
    monkeypatch.setattr(support_geometry, "_native_side_axes_for_coordinates",
                        lambda *args: {s: np.zeros((count, 3)) for s in ("left", "right")})
    monkeypatch.setattr(contact_interpolation, "_native_material_points_at_poses",
                        lambda ankle, *args: ankle)
    initial = np.tile([0., .05, 0.], count)
    solved = _seed_reachable_root(problem, initial, np.full(count*3, .2))
    # A 50 mm unreachable target must not survive as a skipped IK retraction.
    roots = solved.reshape(count, 3)
    assert np.max(roots[:, 1]+1.) < .999
    np.testing.assert_array_equal(initial, np.tile([0., .05, 0.], count))
    np.testing.assert_allclose(roots[:, [0, 2]], 0., atol=1e-7)


def test_authorized_pivot_rewrites_complete_playback_identity_not_pose():
    from copy import deepcopy
    from exercise_motion_pkg.hybrid_geometry_intent import apply_pivot_tracks
    from exercise_motion_pkg.contact_interpolation import _validated_native_side_track

    base = dict(regionRole="forefoot", primitiveId="wearShoe:right_ankle->right_foot",
                triangleIndex=0, barycentric=[1., 0., 0.],
                materialOffsetLocalMeters=[.1, 0., 0.], referenceLengthMeters=.2,
                surfaceNormal=[0., 1., 0.], planeOffsetMeters=0.)
    episodes = [
        dict(base, startFrame=0, endFrame=0, mode="stationary",
             anchorId="inferred-first", targetWorld=[0., 0., 0.]),
        dict(base, startFrame=1, endFrame=1, mode="verticalOnly",
             anchorId="height", supportIntervalId="uncertain"),
        dict(base, startFrame=2, endFrame=2, mode="stationary",
             anchorId="inferred-second", targetWorld=[.17, 0., 0.])]
    tracks = {"right": dict(active=[True]*3, directions=[[1., 0., 0.]]*3,
                           sideAxes=[[0., 0., 1.]]*3,
                           anchorIds=["inferred-first", None, "inferred-second"],
                           episodes=episodes)}
    original = deepcopy(tracks)
    assert apply_pivot_tracks(SimpleNamespace(), deepcopy(tracks)) == original
    result = apply_pivot_tracks(
        SimpleNamespace(continuous_pivot_groups=[("right", 0, [0, 1, 2])]), tracks)
    _validated_native_side_track(result["right"], 3, "right")
    assert result["right"]["anchorIds"] == ["inferred-first"]*3
    assert all(e["targetWorld"] == [0., 0., 0.] for e in result["right"]["episodes"])
    assert result["right"]["directions"] == original["right"]["directions"]
    assert result["right"]["sideAxes"] == original["right"]["sideAxes"]
    for before, after in zip(original["right"]["episodes"], result["right"]["episodes"]):
        assert before["materialOffsetLocalMeters"] == after["materialOffsetLocalMeters"]
        assert before["startFrame"] == after["startFrame"]
        assert before["endFrame"] == after["endFrame"]


def test_region_sparsity_owns_exact_keys_and_unions_fractional_collisions():
    from exercise_motion_pkg.coupled_trajectory_initialization import (
        _local_sparsity, _region_sparsity,
    )
    problem = SimpleNamespace(
        count=15, width=2, labels=["physical", "region_image:0", "region_reach:0"],
        regions=[{"cursors": np.array([2., 10., 10.02, 12.])}])
    pattern = _local_sparsity(15, 4, 3, 2, radius=3).tolil()
    before = pattern.toarray()
    actual = _region_sparsity(pattern, problem, 4, 3).toarray()
    np.testing.assert_array_equal(actual[::3], before[::3])
    # Exact query 12 reads itself and reference key 2, nothing else.
    assert np.flatnonzero(actual[12*4*3+1]).tolist() == [4, 5, 24, 25]
    assert np.flatnonzero(actual[12*4*3+2]).tolist() == [24, 25]
    # 10 and 10.02 collide in one output row; retain the fractional stencil.
    assert np.flatnonzero(actual[10*4*3+1]).tolist() == [4, 5, *range(16, 26)]
    assert not actual[5*4*3+1].any()


def test_hybrid_whole_body_rotations_are_owned_without_freeing_sockets():
    names, source = _stance(5)
    rig = FixedRig(source, names)
    problem = ProductionTrajectory(
        rig, rig.initial, [{"sourceHingeContext": (None, None, source)}],
        np.zeros(source.shape[:2], bool), source, project=lambda q, tracks: q,
        tracks={}, geometry=None, scale=1., floor_y=0., cyclic=False,
        height_episodes=None, region_observations={"regions": []})
    assert set(problem.joints) == set(rig.active)
    assert not set(problem.joints) & rig.fixed
    change = np.zeros((5, problem.width))
    for joint_name in ("pelvis", "spine1", "left_elbow"):
        trial = change.copy()
        index = problem.joints.index(names.index(joint_name))
        trial[:, 3+3*index] = .05
        result = rig.decode(problem.coordinates(trial.ravel()))
        assert np.max(abs(result-rig.decode(rig.initial))) > 1e-4
        for joint in rig.order[1:]:
            parent = rig.parents[joint]
            np.testing.assert_allclose(
                np.linalg.norm(result[:, joint]-result[:, parent], axis=1),
                np.linalg.norm(rig.offsets[joint]), atol=1e-12)
    np.testing.assert_array_equal(problem.reference, source)
    np.testing.assert_array_equal(problem.baseline, rig.initial)
