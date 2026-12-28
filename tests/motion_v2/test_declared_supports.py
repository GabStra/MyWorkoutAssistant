from types import SimpleNamespace

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from exercise_motion_v2.contracts import SMPL_NAMES, PoseTrack
from exercise_motion_v2.dynamics.floor import fit_floor
from exercise_motion_v2.orchestrate.stagefactory import supported
from exercise_motion_v2.source.support_tilt import resting_height
from motion_fixtures import at, standing


def row(part, on="floor", count="both"):
    return (part, count, on, "none", "bears" if on == "floor" else "grips", "throughout")


def leaning():
    """A rider: trunk leaning 40 degrees, hands ahead and high, feet low."""
    points = standing(12)
    lean = Rotation.from_euler("z", -40, degrees=True)
    pivot = points[:, at("pelvis"), None]
    upper = [i for i, n in enumerate(SMPL_NAMES) if not n.endswith(("hip", "knee", "ankle", "foot"))]
    points[:, upper] = lean.apply((points[:, upper] - pivot).reshape(-1, 3)).reshape(12, -1, 3) + pivot
    points[:, at("right_wrist")] = points[:, at("pelvis")] + (.6, .15, .2)
    return points


def test_a_still_hand_that_no_definition_puts_on_the_floor_neither_tilts_the_body_nor_counts_as_floor_contact():
    points = leaning()
    seen = {"right_wrist": np.ones(12, bool), "left_foot": np.ones(12, bool)}
    pose = PoseTrack(np.arange(12) / 10, points, SMPL_NAMES, np.ones(points.shape[:2]), observed_contact=seen)

    out, repairs = supported(pose, SimpleNamespace(contacts=(row("hand", "handle"),)))

    np.testing.assert_allclose(out.joints, points)
    assert not repairs and not np.any(out.observed_contact["right_wrist"])

    out, repairs = supported(pose, SimpleNamespace(contacts=()))

    np.testing.assert_allclose(out.joints, points)
    assert "right_wrist" not in out.observed_contact and out.observed_contact["left_foot"].all()


def kneeling(knee_height):
    """Toes on a floor at 0; knees ``knee_height`` above where they would rest on it."""
    points = standing(12)
    for side in ("left", "right"):
        points[:, at(f"{side}_foot"), 1] = .025
        knee = f"{side}_knee"
        for _ in range(4):  # the resting height follows the thigh's length, which moving the knee changes
            points[:, at(knee), 1] = resting_height(points, SMPL_NAMES, knee) + knee_height
    return points


KNEELING = (row("knee"), row("toes"))


def test_the_floor_stays_when_every_declared_support_reaches_it_and_moves_to_fit_them_all_otherwise():
    assert fit_floor(kneeling(.02), SMPL_NAMES, KNEELING, 0.0) == 0.0
    assert fit_floor(kneeling(.08), SMPL_NAMES, KNEELING, 0.0) == pytest.approx(.04, abs=.005)


def test_supports_no_single_floor_reaches_fail_by_name():
    with pytest.raises(ValueError, match="declared_floor_supports_not_level: .*left_knee"):
        fit_floor(kneeling(.12), SMPL_NAMES, KNEELING, 0.0)


def test_a_foot_stacked_on_the_other_asks_nothing_of_the_floor():
    points = standing(12)
    points[:, at("left_foot")] = points[:, at("right_foot")] + (0, .12, .02)
    floor = points[0, at("right_foot"), 1] - .025

    assert fit_floor(points, SMPL_NAMES, (row("foot"),), floor) == floor
