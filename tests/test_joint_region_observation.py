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
    from exercise_motion_pkg import pose_fidelity

    monkeypatch.setattr(pose_fidelity, "materialized_camera_placement_transform",
                        lambda *args: dict(available=True, orientation=np.eye(3), scale=1.))
    region = dict(side="right", sourceTimesSec=[0., .1],
                  positionsPixels=[[0., 0.], [1., 0.]], uncertaintyRadiusPixels=[.1, .1],
                  sourceVideoSha256="source", reference="registered_scene")
    other = {**region, "positionsPixels": [[0., 0.], [-1., 0.]]}
    payload = dict(frames=[dict(sourceTimeSec=t) for t in (0., .1)],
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
