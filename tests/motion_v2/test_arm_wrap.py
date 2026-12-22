"""Loop detector differential and arm-only seed invariants on retained pair input."""
import json
from pathlib import Path

import numpy as np
import pytest

from exercise_motion_pkg.fitting.contacts.loop_seam import loop_motion_constraint_rows
from exercise_motion_v2.fit.arm_wrap import arm_wrap_seed, loop_motion_margins
from exercise_motion_v2.fit.body import body_scale


@pytest.fixture(scope="module")
def lateral():
    pair = Path(__file__).parents[1] / "fixtures/motion_v2/pair"
    path = next(pair.glob("*lateral*/wear/skeleton.baked.*.json"))
    payload = json.loads(path.read_text())
    names = tuple(payload["jointNames"])

    def points(field):
        return np.array([[frame[field][n] for n in names] for frame in payload["frames"]])

    return points("controlledSourceJoints"), points("joints"), names, payload["fps"]


@pytest.mark.parametrize("fps", [24., 30., 60.])
def test_loop_motion_rows_match_legacy(lateral, fps):
    source, winner, names, _ = lateral
    disturbed = winner.copy()
    disturbed[10, names.index("left_hand"), 1] += .065
    for points in (source, disturbed):
        rows, labels = loop_motion_constraint_rows(
            points, names, source, fps=fps, scale=body_scale(points, names))
        actual = loop_motion_margins(points, names, source, fps)
        assert labels == ["loop_motion:" + name for name in actual]
        np.testing.assert_allclose(np.column_stack(list(actual.values())), rows, atol=1e-13)


def test_taper_preserves_bone_lengths_interior_and_other_side(lateral):
    source, winner, names, fps = lateral
    points = source.copy()
    for j, name in enumerate(names):
        if name.startswith("right_"):
            points[:, j] = winner[:, j]
    original = points.copy()
    seed = arm_wrap_seed(points, names, points, fps=fps, cyclic=True)
    assert seed is not None
    np.testing.assert_array_equal(points, original)
    assert all(min(row) >= 0 for row in loop_motion_margins(seed, names, points, fps).values())
    span = round(.3 * fps)
    np.testing.assert_array_equal(seed[span:-span], points[span:-span])
    chain = [names.index("left_" + part) for part in ("collar", "shoulder", "elbow", "wrist", "hand")]
    fixed = [j for j in range(len(names)) if j not in chain[1:]]
    np.testing.assert_array_equal(seed[:, fixed], points[:, fixed])

    def lengths(track):
        return np.linalg.norm(np.diff(track[:, chain], axis=1), axis=-1)

    np.testing.assert_allclose(lengths(seed), lengths(points), atol=1e-14)


def test_existing_winner_nonloops_and_new_failures_are_left_alone(lateral):
    source, winner, names, fps = lateral
    assert arm_wrap_seed(winner, names, winner, fps=fps, cyclic=True) is None
    assert arm_wrap_seed(source, names, source, fps=fps, cyclic=False) is None
    assert arm_wrap_seed(source, names, source, fps=fps, cyclic=True, admissible=lambda _: False) is None
    for joint, frame in (("left_hand", 12), ("left_foot", 0)):
        disturbed = source.copy()
        disturbed[frame, names.index(joint), 2] += .2
        assert arm_wrap_seed(disturbed, names, source, fps=fps, cyclic=True) is None


def test_endpoint_balance_respects_observed_asymmetry(lateral):
    from exercise_motion_v2.fit.objective import _bend
    source, _, names, fps = lateral
    equal = arm_wrap_seed(source, names, source, fps=fps, cyclic=True)
    assert equal is not None
    observed = source.copy()
    # The observed final arm was closer to the settled pose than the target suggests.
    observed[-1] = .5 * (source[-1] + equal[-1])
    balanced = arm_wrap_seed(source, names, source, fps=fps, cyclic=True, observed=observed)
    assert balanced is not None
    hinges = np.array([[names.index(side + "_" + part) for part in chain]
                       for side in ("left", "right")
                       for chain in (("collar", "shoulder", "elbow"), ("shoulder", "elbow", "wrist"),
                                     ("elbow", "wrist", "hand"))])

    def worst(track):
        return np.max(np.abs(_bend(track[[0, -1]], hinges) - _bend(observed[[0, -1]], hinges)))

    assert worst(balanced) < worst(equal)
    np.testing.assert_array_equal(balanced[9:-9], source[9:-9])
