import numpy as np
import json
from pathlib import Path
import pytest

from exercise_motion_pkg.contact_interpolation import (
    _nearest_support_pitch_rotation, resolve_unobserved_contact_track_pitch)


def test_support_pitch_keeps_toe_pivot_and_selects_nearest_feasible_not_level_pose():
    # A raised heel and a toe-cap below the plane: the toe material pivot is
    # fixed, and a nonzero pitch remains feasible after the minimum correction.
    vertices = np.array([[0., -.01, .1], [0., .1, -.2], [.03, .03, 0.]])
    pivot = np.zeros(3)
    normal = np.array([0., 1., 0.])
    rotation, angle = _nearest_support_pitch_rotation(
        vertices, pivot, normal, 0., np.array([0., -.2, .98]))
    moved = (vertices - pivot) @ rotation.T + pivot
    assert np.min(moved[:, 1]) >= -1e-10
    assert abs(angle) > 0.
    np.testing.assert_allclose(rotation @ pivot, pivot, atol=1e-12)
    # A smaller change is still penetrating, proving nearest-boundary behavior.
    from scipy.spatial.transform import Rotation
    smaller = Rotation.from_matrix(rotation).as_rotvec() * .999
    assert np.min(Rotation.from_rotvec(smaller).apply(vertices)[:, 1]) < -1e-6
    direction = rotation @ np.array([0., -.2, .98])
    assert abs(direction[1]) > .01


def test_support_pitch_preserves_already_clear_articulation():
    vertices = np.array([[0., 0., 0.], [0., .15, -.2]])
    rotation, angle = _nearest_support_pitch_rotation(
        vertices, np.zeros(3), np.array([0., 1., 0.]), 0.,
        np.array([0., -.5, np.sqrt(.75)]))
    np.testing.assert_array_equal(rotation, np.eye(3))
    assert angle == 0.


def test_support_pitch_reports_infeasible_pivot_without_moving_target():
    vertices = np.array([[0., -.1, 0.]])
    assert _nearest_support_pitch_rotation(
        vertices, np.array([0., -.1, 0.]), np.array([0., 1., 0.]),
        0., np.array([0., 0., 1.])) is None


@pytest.mark.parametrize("provenance", [
    {},
    {"status": "unresolved", "sourcePitchReference": "unknown"},
    {"status": "applicable", "sourcePitchReference": "full_sole",
     "obligations": ["heel_image_observation"]},
    {"status": "not_applicable", "sourcePitchReference": "heel_unobserved",
     "reason": "heel_unobserved_toe_or_height_only_no_direction_obligation",
     "obligations": ["explicit_direction_contract"]},
])
def test_support_pitch_never_infers_permission_from_missing_or_observed_pitch(provenance):
    geometry = json.loads((Path(__file__).parent / "fixtures" /
                           "native_foot_geometry_v1.json").read_text())["reference"]
    tracks = {"version": 2, "left": {
        "active": [True, True], "directions": [[1., 0., 0.]] * 2,
        "sideAxes": [[0., 0., 1.]] * 2, "anchorIds": ["measured"] * 2,
        "episodes": [{
            "startFrame": 0, "endFrame": 1, "anchorId": "measured",
            "regionRole": "forefoot", "mode": "stationary",
            "primitiveId": "wearShoe:left_ankle->left_foot",
            "triangleIndex": 11, "barycentric": [.2, .3, .5],
            "materialOffsetLocalMeters": [.1, 0., 0.],
            "referenceLengthMeters": .134302,
            "targetWorld": [0., 0., 0.], "surfaceNormal": [0., 1., 0.],
            "planeOffsetMeters": 0.,
        }]}}
    resolved, receipt = resolve_unobserved_contact_track_pitch(
        tracks, geometry, 1., {"bySide": {"left": provenance}},
        bone_lengths={"left": .134302})
    assert resolved == tracks
    assert resolved is not tracks
    assert receipt["sides"]["left"]["reason"] == "pitch_not_affirmatively_unobserved"
