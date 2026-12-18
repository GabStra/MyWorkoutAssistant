"""The retained production boundary must be visible before consumer repair."""
import json
from pathlib import Path

import numpy as np

from exercise_motion_pkg import contact_interpolation as contact
from exercise_motion_pkg.rig_playback import decode_rig, sample_contact_reach_margins, sample_rig


def test_signed_reach_matches_actual_pre_repair_target(monkeypatch):
    fixture = json.loads((Path(__file__).resolve().parents[1] /
        "motion-renderer/src/test/resources/fixed-rig-reach-repair-parity.json").read_text())
    rig = fixture["rig"]
    rig["_nativeFootGeometryForSampling"] = fixture["nativeFootGeometry"]
    from exercise_motion_pkg.foot_geometry import foot_scale_from_pose
    rig["_nativeFootScaleForSampling"] = foot_scale_from_pose(
        decode_rig(rig, rig["coordinates"])[0], rig["jointNames"])
    cursors = np.asarray(fixture["cursors"])
    margins, active = sample_contact_reach_margins(rig, cursors, wrap=True)
    original = contact._solve_interpolated_contact_leg
    observed = {}

    def inspect(hip, knee, source, ankle, foot, pivot, thigh, shin, side, **kwargs):
        distance = np.linalg.norm(ankle - hip, axis=1)
        observed[side] = np.column_stack((
            distance - max(abs(thigh - shin), 1e-9), thigh + shin - distance))
        return original(hip, knee, source, ankle, foot, pivot, thigh, shin, side, **kwargs)

    monkeypatch.setattr(contact, "_solve_interpolated_contact_leg", inspect)
    points, axes = sample_rig(rig, cursors, wrap=True, return_side_axes=True)
    for index, side in enumerate(("left", "right")):
        np.testing.assert_allclose(margins[active[:, index], index], observed[side],
                                   atol=1e-14)
        np.testing.assert_allclose(axes[side], fixture["expectedAxes"][side], atol=1e-12)
    np.testing.assert_allclose(points, fixture["expected"], atol=1e-12)
    failed = np.flatnonzero(cursors == 21.0625)[0]
    assert margins[failed, 1, 1] < -4e-6
    assert not active[cursors == 21.].any()  # Keys are not falsely certified.


def test_non_native_tracks_have_explicitly_empty_coverage():
    margins, active = sample_contact_reach_margins({}, [0., .5])
    assert margins.shape == (2, 2, 2)
    assert not active.any()


def test_root_conditioning_preserves_path_and_uses_nonvertical_reach_gradient():
    from time import monotonic
    from exercise_motion_pkg.coupled_trajectory_initialization import (
        _condition_contact_reach_translation,
    )

    class HorizontalContact:
        count, width, pose_size = 2, 3, 6

        def evaluate(self, value, subdivisions):
            root = value.reshape(2, 3)
            self.reach_conditioning = np.minimum(root[:, 0] / .003 - 1., 0.)
            return (np.ones((2, 1)),)

    initial = np.array([0., .001, 0., 0., -.001, 0.])
    conditioned, report = _condition_contact_reach_translation(
        HorizontalContact(), initial, np.full(6, .01), 16, monotonic() + 5.)
    displacement = (conditioned - initial).reshape(2, 3)
    np.testing.assert_allclose(displacement[0], displacement[1], atol=1e-14)
    assert displacement[0, 0] > .0029
    np.testing.assert_allclose(displacement[:, 1:], 0., atol=1e-8)
    assert report["applied"]
    assert report["objectiveAfter"] < report["objectiveBefore"]


def test_contact_leg_repair_is_independent_of_batch_composition():
    """A repairable sample must not fail because another sample in the batch cannot be repaired."""
    import pytest
    import numpy as np
    from exercise_motion_pkg import contact_interpolation as contact

    thigh, shin = .4, .4
    hip = np.zeros((2, 3))
    pivot = np.array([[.1, -.85, 0.], [.1, -.85, 0.]])
    ankle = np.array([[0., -.8015, 0.], [0., -.82, 0.]])  # 1.5 mm vs 20 mm over reach
    knee = np.array([[.1, -.4, 0.]] * 2)
    foot = ankle + [0., 0., .1]

    def solve(rows):
        return contact._solve_interpolated_contact_leg(
            hip[rows], knee[rows], ankle[rows], ankle[rows], foot[rows], pivot[rows],
            thigh, shin, 'left')

    alone = solve([0])[1]
    with pytest.raises(contact.ContactFootIKUnreachable) as batch:
        solve([0, 1])
    assert batch.value.samples.tolist() == [1]
    np.testing.assert_allclose(alone[0], solve([0])[1][0])
