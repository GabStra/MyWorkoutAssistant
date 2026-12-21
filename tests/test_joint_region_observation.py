"""Image-region authority and physical-clock regressions for the joint owner."""
from types import SimpleNamespace

import numpy as np
import pytest

from exercise_motion_pkg import coupled_trajectory_initialization as owner


def test_physical_acceleration_uses_irregular_interval_midpoints():
    times = np.array([0., .1, .25, .6, 1.])
    values = np.column_stack((times**2, 3*times, np.ones(len(times))))
    actual = owner._physical_acceleration(values, times, cyclic=False, period=1.1)
    np.testing.assert_allclose(actual[1:-1], np.tile([2., 0., 0.], (3, 1)), atol=1e-12)
    np.testing.assert_array_equal(actual[[0, -1]], 0.)


def test_texture_correspondence_is_separate_from_contact_plane(monkeypatch):
    from exercise_motion_pkg import foot_geometry

    problem = owner.ProductionTrajectory.__new__(owner.ProductionTrajectory)
    problem.regions = [dict(side="right", cursors=np.arange(3.),
                           positionsPixels=[[0., 0.], [1., 0.], [2., 0.]],
                           uncertaintyRadiusPixels=[.1]*3)]
    problem.rig = SimpleNamespace(names=["right_ankle", "right_foot"])
    problem.observations = dict(projection=np.array([[1., 0., 0.], [0., 1., 0.]]))
    problem.geometry, problem.scale = dict(sides=dict(right={})), 1.
    problem.anchor_end, problem.texture_vertex_count, problem.cyclic = 0, 2, False
    mesh = np.array([[[i, 1., 0.], [2*i, 3., 10.]] for i in range(3)])
    monkeypatch.setattr(owner, "_sample_playback_domain", lambda *args, **kwargs: (
        np.zeros((3, 2, 3)), dict(right=np.ones((3, 3))), np.ones(3)))
    monkeypatch.setattr(foot_geometry, "shoe_vertices", lambda *args, **kwargs: mesh)
    # Neither candidate point is on y=0. Correspondence changes the displacement
    # fit, and depth remains camera-invisible, not clamped to a support plane.
    equal = problem.region_margins(np.zeros(2), {})[0][0]
    fitted = problem.region_margins(np.array([8., -8.]), {})[0][0]
    assert equal[-1] < 0.
    assert fitted.min() > 0.
    mesh[..., 2] += np.array([0., 8., -5.])[:, None]
    np.testing.assert_allclose(problem.region_margins(np.array([8., -8.]), {})[0][0],
                               fitted)


def test_region_adapter_never_uses_inferred_world_proposals():
    payload = dict(sourceFootSupportEvidence=dict(
        sourceRegionMaterialStationarityEvidence=dict(episodes=[
            dict(targetWorld=[[0., 0., 0.]], worldXyzObserved=False)])))
    assert owner.source_region_observations(payload) is None


def test_region_adapter_rejects_mismatched_source_before_camera_access():
    payload = dict(sourceFootSupportEvidence=dict(sourceVideoSha256="source",
        sourceRegionMaterialStationarityEvidence=dict(episodes=[
            dict(regionMotionTrajectory=dict(side="right", sourceTimesSec=[0., 1.],
                 sourceVideoSha256="different", reference="registered_scene"))])))
    with pytest.raises(ValueError, match="identity"):
        owner.source_region_observations(payload)


def test_distinct_region_measurements_on_same_clock_are_not_discarded(monkeypatch):
    from copy import deepcopy
    from exercise_motion_pkg.fitting.anatomy import pose_projection as pose_fidelity

    monkeypatch.setattr(pose_fidelity, "materialized_camera_placement_transform",
                        lambda *args: dict(available=True, orientation=np.eye(3), scale=1.))
    region = dict(side="right", sourceTimesSec=[0., .1],
                  positionsPixels=[[0., 0.], [1., 0.]], uncertaintyRadiusPixels=[.1, .1],
                  sourceVideoSha256="source", reference="registered_scene")
    other = {**region, "positionsPixels": [[0., 0.], [-1., 0.]]}
    def frames_on_clock(times):
        return [dict(sourceTimeSec=t, joints={"pelvis": [0., 0., 0.]}) for t in times]

    payload = dict(frames=frames_on_clock((0., .1)),
                   sourcePoseReference={},
                   sourcePoseCameraReference=dict(camera=dict(
                       cameraRotation=np.eye(3).tolist(), cameraImageTransform=[1., 0., 0., 0.])),
                   sourceFootSupportEvidence=dict(sourceVideoSha256="source",
                       footPatchEvidence=dict(imageWidth=100, imageHeight=100),
                       sourceRegionMaterialStationarityEvidence=dict(episodes=[
                           dict(regionMotionTrajectory=value)
                           for value in (region, deepcopy(region), other)])))
    before = deepcopy(payload)
    observed = owner.source_region_observations(payload)
    assert len(observed["regions"]) == 2
    assert payload == before

    selected, parent = "a" * 64, "b" * 64
    payload["sourcePoseCameraReference"]["sourceTimelineMapping"] = dict(
        schemaVersion=1, verified=True, mappingKind="selected_segment_to_parent_source",
        selectedFrameClockReceiptSha256="c" * 64, selectedSegmentSha256=selected,
        parentSourceSha256=parent, selectedFrameCount=4,
        selectedFrameLineage=[
            dict(selectedFrameIndex=i, selectedFrameTimeSec=i / 10,
                 parentSourceFrameIndex=20 + i, parentSourceTimeSec=t)
            for i, t in enumerate((2., 2.15, 2.27, 2.44))
        ],
    )
    payload["frames"] = frames_on_clock((2.15, 2.27))
    evidence = payload["sourceFootSupportEvidence"]
    evidence["sourceVideoSha256"] = selected
    evidence["footPatchEvidence"].update(sourceVideoSha256=selected, sourceFps=10.)
    region = dict(region, sourceVideoSha256=selected, sourceTimesSec=[0., .1, .2, .3],
                  positionsPixels=[[0., 0.], [1., 0.], [2., 0.], [3., 0.]],
                  uncertaintyRadiusPixels=[.1, .2, .3, .4],
                  supportStates=["unknown", "toe_only", "unknown", "unknown"])
    evidence["sourceRegionMaterialStationarityEvidence"]["episodes"] = [
        dict(regionMotionTrajectory=region)]
    before = deepcopy(payload)
    observed, = owner.source_region_observations(payload)["regions"]
    np.testing.assert_array_equal(observed["cursors"], [0., 1.])
    assert observed["sourceTimesSec"] == [.1, .2]
    assert observed["positionsPixels"] == [[1., 0.], [2., 0.]]
    assert observed["uncertaintyRadiusPixels"] == [.2, .3]
    assert observed["supportStates"] == ["toe_only", "unknown"]
    assert payload == before
