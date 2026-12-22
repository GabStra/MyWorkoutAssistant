import numpy as np
import pytest

from exercise_motion_v2.physics.articulation import check_articulation
from exercise_motion_v2.physics.grip import segment_distance
from exercise_motion_v2.physics.ground import floor_contacts, foot_clearance, runs
from exercise_motion_v2.physics.native_foot import load_native_feet
from exercise_motion_v2.physics.shoe import foot_scale, shoe_vertices, sole_height
from exercise_motion_v2.physics.support import Pad, pad_gaps


def test_runs_inclusive():
    assert runs(np.array([0, 1, 1, 0, 1], bool)) == [(1, 2), (4, 4)]


def test_pad_gap_sign_and_footprint():
    pad = Pad("seat", np.zeros(3), np.eye(3), 1.0, 1.0, ())
    shell = np.array([[[0, .005, 0], [0, .5, 0], [5, -1, 0]],      # (5,-1,0) is outside footprint
                      [[0, -.003, 0], [0, .5, 0], [0, .2, 0]]])
    g = pad_gaps(shell, pad).gap_m
    assert g == pytest.approx([.005, -.003])


def test_segment_distance_clamps_to_endpoints():
    a, b = np.zeros((1, 3)), np.array([[1., 0, 0]])
    assert segment_distance(np.array([[2., 0, 0]]), a, b)[0] == pytest.approx(1.0)
    assert segment_distance(np.array([[.5, .3, 0]]), a, b)[0] == pytest.approx(.3)


def test_lifted_foot_is_not_a_contact_and_contacts_are_runs():
    names = ["left_hip", "right_hip", "left_shoulder", "right_shoulder",
             "left_ankle", "left_foot", "right_ankle", "right_foot"]
    pts = np.zeros((6, 8, 3))
    pts[:, 1, 0], pts[:, 0, 0] = .1, -.1
    pts[:, 3, 0], pts[:, 2, 0] = .2, -.2
    pts[:, 4:, 1] = [.07, .01, .07, .01]
    pts[:, 5, 2], pts[:, 7, 2] = .13, .13
    pts[:, 4, 0] = pts[:, 5, 0] = -.1
    pts[:, 6, 0] = pts[:, 7, 0] = .1
    pts[4:, 7, 1] = .3                       # right toe lifts at frame 4
    native = load_native_feet()
    floor = sole_height(shoe_vertices(pts, names, "left", native, foot_scale(pts, names))).min()
    clearance = foot_clearance(pts, names, 30., float(floor), native)
    assert clearance[0].geometric_contact.all()
    assert not clearance[1].geometric_contact[4:].any() and clearance[1].geometric_contact[:3].all()
    contacts = floor_contacts(clearance)
    assert contacts[0].joint == "left_foot" and (contacts[0].start, contacts[0].end) == (0, 5)
    assert contacts[1].joint == "right_foot" and contacts[1].start == 0 and contacts[1].end < 4


def test_observed_contact_overrides_geometry_but_geometry_is_kept():
    names = ["left_hip", "right_hip", "left_shoulder", "right_shoulder",
             "left_ankle", "left_foot", "right_ankle", "right_foot"]
    pts = np.zeros((4, 8, 3))
    pts[:, 1, 0], pts[:, 3, 0], pts[:, 2, 0] = .1, .2, -.2
    pts[:, 0, 0] = -.1
    pts[:, 4:, 1] = .05
    pts[:, 5, 2] = pts[:, 7, 2] = .13
    observed = {"left_foot": np.array([True, True, False, False])}
    native = load_native_feet()
    left = foot_clearance(pts, names, 30., 0.0, native, observed)[0]
    assert left.sole_height_m[0] > 0
    assert floor_contacts([left])[0].max_gap_m == 0.0
    assert list(left.in_contact) == [True, True, False, False]
    assert left.observed_contact is not None and left.geometric_contact.shape == (4,)


def test_hyperflexed_elbow_is_reported():
    names = ["left_shoulder", "left_elbow", "left_wrist"]
    pts = np.array([[[0, 0, 0], [1, 0, 0], [0, .001, 0]]], float)
    assert "left_elbow" in check_articulation(pts, names).violations
