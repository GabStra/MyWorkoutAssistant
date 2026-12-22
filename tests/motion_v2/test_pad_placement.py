"""Stationary support placement must preserve free motion and measure real footprints."""
from dataclasses import replace

import numpy as np
import pytest

from exercise_motion_v2.contracts import Contact, SupportPlan
from exercise_motion_v2.physics.placement import place_on_pads
from exercise_motion_v2.physics.support import Pad, pad_gaps
from exercise_motion_v2.physics.torso import torso_shell

NAMES = ("pelvis", "neck", "left_hip", "right_hip", "left_shoulder", "right_shoulder",
         "left_knee", "right_knee", "left_elbow", "right_elbow")


def _scene():
    pose = np.array([[0, .6, 0], [0, 1.1, 0], [-.1, .6, 0], [.1, .6, 0],
                     [-.2, 1., 0], [.2, 1., 0], [-.1, .6, .4], [.1, .6, .4],
                     [-.3, .7, 0], [.3, .7, 0]])
    points = np.repeat(pose[None], 21, axis=0)
    points[..., 0] += np.linspace(-.1, .1, len(points))[:, None]
    height = torso_shell(points, NAMES)[..., 1].min()
    pad = Pad("seat", np.array([0, height - .008, 0]), np.eye(3), 1., 1., ("left_hip",))
    contact = Contact("left_hip", "seat", 4, 16, .008)
    return points, pad, SupportPlan(0., (contact,), {}, {})


def test_settle_only_planned_contact_and_keep_articulation_and_horizontal_motion():
    points, pad, plan = _scene()
    original = points.copy()
    result = place_on_pads(points, NAMES, [pad], plan)
    np.testing.assert_array_equal(points, original)
    np.testing.assert_array_equal(result[:4], original[:4])
    np.testing.assert_array_equal(result[17:], original[17:])
    np.testing.assert_array_equal(result[..., [0, 2]], points[..., [0, 2]])
    np.testing.assert_allclose(result - result[:, :1], points - points[:, :1], atol=1e-14)
    assert pad_gaps(torso_shell(result, NAMES), pad).gap_m[10] == pytest.approx(0., abs=1e-12)


def test_other_pad_limits_drop_and_a_missing_footprint_cannot_pull_the_pose():
    points, pad, plan = _scene()
    barrier = replace(pad, surface="other", center=pad.center + [0, .005, 0])
    result = place_on_pads(points, NAMES, [pad, barrier], plan)
    assert pad_gaps(torso_shell(result, NAMES), barrier).gap_m.min() >= -1e-12
    assert points[10, 0, 1] - result[10, 0, 1] == pytest.approx(.003)
    for pads in [[], [replace(pad, center=pad.center + [3, 0, 0])],
                 [replace(pad, center=pad.center - [0, .1, 0])]]:
        np.testing.assert_array_equal(place_on_pads(points, NAMES, pads, plan), points)


def test_reject_stale_support_clock():
    points, pad, plan = _scene()
    stale = replace(plan, contacts=(replace(plan.contacts[0], end=len(points)),))
    with pytest.raises(ValueError, match="pose clock"):
        place_on_pads(points, NAMES, [pad], stale)
