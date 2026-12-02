import json
from pathlib import Path

import numpy as np
import pytest

from exercise_motion_pkg.contact_orientation import nearest_supported_orientation
from exercise_motion_pkg.contact_orientation import resolve_unobserved_contact_orientations


def test_coupled_orientation_preserves_height_and_actual_camera_ray():
    offset = np.array([.18, -.06, .02])
    ray = np.array([.2, -.05, .01])
    vertices = np.array([[.19, -.07, .05], [.18, -.04, -.02],
                         [-.04, -.02, 0.], [.1, -.03, .04]])
    normal = np.array([0., 1., 0.])
    projection = np.array([[.7, 0., -.7], [.1, -.98, .1]])
    rotation = nearest_supported_orientation(
        vertices, offset, ray, normal, .002, projection)
    assert rotation is not None
    np.testing.assert_allclose(rotation.T @ rotation, np.eye(3), atol=1e-10)
    np.testing.assert_allclose(normal @ rotation @ offset, normal @ offset, atol=1e-10)
    before, after = projection @ ray, projection @ rotation @ ray
    np.testing.assert_allclose(before / np.linalg.norm(before),
                               after / np.linalg.norm(after), atol=1e-8)
    assert np.min((vertices - offset) @ rotation.T @ normal + .002) >= -1e-10
    assert np.linalg.norm(rotation - np.eye(3)) > .01


def test_coupled_orientation_preserves_clear_pose_and_rejects_infeasible_height():
    normal = np.array([0., 1., 0.])
    projection = np.array([[1., 0., 0.], [0., 1., 0.]])
    ray = np.array([1., 0., 0.])
    np.testing.assert_array_equal(nearest_supported_orientation(
        [[0., .1, 0.]], np.zeros(3), ray, normal, 0., projection), np.eye(3))
    # The ankle vertex cannot rise while the material offset's height is fixed.
    assert nearest_supported_orientation(
        [[0., 0., 0.]], [0., .1, 0.], ray, normal, 0., projection) is None


def test_coupled_orientation_rejects_degenerate_camera_ray():
    with pytest.raises(ValueError, match="nondegenerate"):
        nearest_supported_orientation(
            [[0., -.1, 0.]], [0., 0., 0.], [0., 0., 1.], [0., 1., 0.],
            0., [[1., 0., 0.], [0., 1., 0.]])


@pytest.mark.parametrize("pitch,axis", [
    ({}, "transported_material_axis"),
    ({"status": "applicable", "sourcePitchReference": "full_sole"}, "transported_material_axis"),
    ({"status": "not_applicable", "sourcePitchReference": "heel_unobserved",
      "reason": "heel_unobserved_toe_or_height_only_no_direction_obligation"}, None),
])
def test_coupled_producer_requires_affirmative_pitch_and_axis_provenance(pitch, axis):
    geometry = json.loads((Path(__file__).parent / "fixtures" /
                           "native_foot_geometry_v1.json").read_text())["reference"]
    tracks = {"version": 2, "left": {
        "active": [False, False], "directions": [[1., 0., 0.]] * 2,
        "sideAxes": [[0., 0., 1.]] * 2, "anchorIds": [None, None], "episodes": []}}
    result, receipt = resolve_unobserved_contact_orientations(
        tracks, geometry, 1., {"bySide": {"left": pitch}},
        bone_lengths={"left": .2}, projection=[[1., 0., 0.], [0., 1., 0.]],
        side_axis_provenance={"left": axis})
    assert result == tracks
    assert result is not tracks
    assert receipt["sides"]["left"]["reason"] == "orientation_not_affirmatively_unobserved"
