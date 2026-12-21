import json
from pathlib import Path

import numpy as np

from exercise_motion_pkg.native_marker_projection import (
    estimate_observed_foot_span_scale,
    native_heel_toe_image_residual,
    source_foot_span_estimate,
)

FIXTURE = Path(__file__).parent / "fixtures" / "native_foot_geometry_v1.json"


def test_span_estimate_rejects_end_on_and_inconsistent_observations():
    predicted = np.tile([1., 0.], (12, 1))
    observed = np.tile([.9, 0.], (12, 1))
    visible = np.full(12, .8)
    confidence = np.ones(12)
    assert estimate_observed_foot_span_scale(predicted, observed, visible, confidence) == .9
    assert estimate_observed_foot_span_scale(predicted, observed, visible * .2, confidence) is None
    assert estimate_observed_foot_span_scale(predicted, -observed, visible, confidence) is None


def test_source_span_estimate_does_not_count_one_exposure_many_times(monkeypatch):
    from exercise_motion_pkg.fitting.anatomy import pose_projection as pose_fidelity
    from exercise_motion_pkg.contracts import exposure_clock
    from exercise_motion_pkg.fitting.anatomy import foot_side_axes

    mapping = {"selectedSegmentSha256": "s", "parentSourceSha256": "p",
               "parentClockOutputSha256": "s"}
    monkeypatch.setattr(exposure_clock, "_source_timeline_mapping_for_payload", lambda _: mapping)
    joins = []

    def map_exposures(evidence, timeline, times):
        joins.append(times)
        return np.asarray(times)

    monkeypatch.setattr(exposure_clock, "_foot_patch_times_in_parent_clock", map_exposures)
    monkeypatch.setattr(foot_side_axes, "resolved_foot_side_axes",
                        lambda points, names, frames: {side: np.tile([0., 0., 1.], (len(frames), 1))
                                                       for side in ("left", "right")})
    monkeypatch.setattr(pose_fidelity, "materialized_camera_placement_transform",
                        lambda *args: {"available": True, "orientation": np.eye(3), "scale": 1.})
    joints = {"right_ankle": [0., 0., 0.], "right_foot": [.1, 0., 0.]}
    row = {"sourceTimeSec": 0., "heelImagePoint": [0., 0.], "toeImagePoint": [.2, 0.],
           "heelConfidence": 1., "toeConfidence": 1.}
    payload = {"canonicalExecution": {"legs": "mirrored"},
               "sourcePoseCameraReference": {"camera": {"bilateralAssignment": "identity",
                    "cameraRotation": np.eye(3).tolist(), "cameraImageTransform": [1., 0., 0., 0., 0., 0.]},
                    "sourcePose": {"sourceVideoSha256": "s"}},
               "sourceFootMarkerPrior": {"sourceVideoSha256": "p", "modelInputVideoSha256": "s"},
               "sourceFootSupportEvidence": {"sourceVideoSha256": "s", "footPatchEvidence": {
                    "available": True, "sourceVideoSha256": "s", "feet": {
                        "right": {"heelImageObservations": [row]}}}},
               "jointNames": list(joints), "frames": [{"sourceTimeSec": 0., "joints": joints} for _ in range(8)]}
    geometry = {"sides": {"right": {"ankleToFootJointLengthMeters": .1,
                "heelFromAnkleLocalMeters": [-.05, 0., 0.], "toeFromAnkleLocalMeters": [.2, 0., 0.]}}}
    assert source_foot_span_estimate(payload, geometry) is None
    assert joins == [[], [0.0]]


def _fixture():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _residual(ankles, balls, side_axes, side, observed, projection):
    return native_heel_toe_image_residual(
        np.asarray(ankles, dtype=float), np.asarray(balls, dtype=float),
        np.asarray(side_axes, dtype=float), side,
        np.asarray(projection, dtype=float), np.asarray(observed, dtype=float))


def test_known_projected_heel_to_toe_vector_has_zero_residual():
    case = _fixture()["neutralCase"]
    side = _fixture()["reference"]["sides"]["left"]
    projection = np.asarray([[1.0, 0.0, 0.0], [0.0, 0.0, 1.0]])
    heel_to_toe = (np.asarray(case["expected"]["heel"])
                   - np.asarray(case["expected"]["toe"]))
    observed = (heel_to_toe @ projection.T)[None]

    residual = _residual([case["ankle"]], [case["footJoint"]],
                         [case["sideAxis"]], side, observed, projection)

    np.testing.assert_allclose(residual, np.zeros((1, 2)), atol=1e-12)


def test_translating_ankle_and_ball_together_preserves_residual():
    case = _fixture()["neutralCase"]
    side = _fixture()["reference"]["sides"]["left"]
    projection = np.asarray([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
    observed = np.asarray([[0.0, 0.0]])
    translation = np.asarray([0.35, -0.2, 1.1])

    base = _residual([case["ankle"]], [case["footJoint"]],
                     [case["sideAxis"]], side, observed, projection)
    moved = _residual(np.asarray([case["ankle"]]) + translation,
                      np.asarray([case["footJoint"]]) + translation,
                      [case["sideAxis"]], side, observed, projection)

    np.testing.assert_allclose(moved, base, atol=1e-12)


def test_rotating_side_axis_around_unchanged_bone_changes_residual():
    case = _fixture()["neutralCase"]
    side = _fixture()["twistedRetargetGeometry"]["sides"]["left"]
    projection = np.asarray([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
    observed = np.zeros((2, 2))
    angles = np.deg2rad([15.0, 75.0])
    side_axes = np.stack([
        [0.0, np.sin(angle), np.cos(angle)] for angle in angles])

    residual = _residual([case["ankle"]] * 2, [case["footJoint"]] * 2,
                         side_axes, side, observed, projection)

    assert not np.allclose(residual[0], residual[1], atol=1e-6)
