import numpy as np
import pytest

from exercise_motion_pkg.coupled_trajectory_initialization import (
    HardMarginRowPlan, ProductionTrajectory,
)
from exercise_motion_pkg.loop_seam import loop_motion_constraint_rows
from exercise_motion_pkg.physical_validation import (
    articulation_repair_margins, hinge_direction_events, validate_physical_motion,
)
from exercise_motion_pkg.temporal_quality import (
    split_loop_motion_events, track_discontinuity_metrics,
)


def test_selected_hard_rows_preserve_exact_values_identity_and_requested_order():
    problem = ProductionTrajectory.__new__(ProductionTrajectory)
    problem.labels = ["native_floor", "loop_motion:pelvis"]
    problem.units = [("meters", .1), ("body_ratio", 1.)]
    margins = np.array([[-.25, .4], [.1, -.2], [.3, .5]])
    cursors = np.array([0., .5, 1.])
    problem.evaluate = lambda value, subdivisions: (margins, None, None, None, None, cursors)
    plan = HardMarginRowPlan((
        ("loop_motion:pelvis", 1),
        ("native_floor", 0),
        ("loop_motion:pelvis", 1),
    ))

    selected = problem.selected_hard_margins(np.zeros(1), plan, subdivisions=4)

    np.testing.assert_array_equal(selected.values, [-.2, -.25, -.2])
    assert selected.identities == (
        ("loop_motion:pelvis", .5, "body_ratio", 1., "immutable_admission"),
        ("native_floor", 0., "meters", .1, "production_contact_contract"),
        ("loop_motion:pelvis", .5, "body_ratio", 1., "immutable_admission"),
    )
    selected.values[0] = 100.
    assert margins[1, 1] == -.2


@pytest.mark.parametrize("plan, error", [
    (HardMarginRowPlan(()), None),
    (HardMarginRowPlan((("unknown", 0),)), ValueError),
    (HardMarginRowPlan((("family", 3),)), IndexError),
])
def test_selected_hard_rows_validate_selection_without_mutating_context(plan, error):
    problem = ProductionTrajectory.__new__(ProductionTrajectory)
    problem.labels, problem.units = ["family"], [("radians", 1.)]
    cursors = np.arange(2.)
    problem.evaluate = lambda value, subdivisions: (
        np.array([[1.], [-1.]]), None, None, None, None, cursors)
    if error is None:
        result = problem.selected_hard_margins(None, plan)
        assert result.values.size == 0
        assert result.identities == ()
    else:
        with pytest.raises(error):
            problem.selected_hard_margins(None, plan)


def test_hard_margin_row_plan_rejects_noncanonical_sample_indices():
    with pytest.raises(TypeError, match="integers"):
        HardMarginRowPlan((("family", 1.5),))


@pytest.mark.parametrize("fps", [24., 30., 60.])
def test_loop_rows_match_actual_seam_and_introduced_event_identities(fps):
    names = ["pelvis", "left_elbow", "right_elbow"]
    reference = np.zeros((60, 3, 3))
    t = np.arange(60)/fps
    reference[:, 1, 0] = .2*np.sin(t)
    reference[:, 2, 0] = -.2*np.sin(t)
    points = reference.copy()
    points[20, 1, 2] += .06
    points[-1, 2, 2] += .1
    rows, labels = loop_motion_constraint_rows(points, names, reference, fps=fps, scale=1.)
    doubled = np.concatenate((points, points))
    repeated = np.concatenate((reference, reference, reference[:1]))
    metrics = track_discontinuity_metrics(
        dict(zip(names, doubled.transpose(1, 0, 2))), root_joint="pelvis",
        fps=fps, body_height=1.,
        reference_tracks=dict(zip(names, repeated.transpose(1, 0, 2))),
        reference_fps=fps)
    seam, intra, _ = split_loop_motion_events(metrics, knot_count=len(points), fps=fps)
    expected = {(round(event["timeSec"]*fps) % len(points),
                 labels.index("loop_motion:"+event["joint"]))
                for event in seam+intra}
    assert expected
    assert set(map(tuple, np.argwhere(rows < 0.))) == expected


def test_exposed_physical_margins_preserve_validator_events_and_authority():
    from test_joint_plant_initialization import _stance

    names, source = _stance(12)
    points = source.copy()
    points[3:7, names.index("left_knee"), 2] += .15
    points[4:8, names.index("right_ankle"), 0] += .2
    margins = articulation_repair_margins(points, names, source)
    actual = validate_physical_motion(points, names, reference=source)
    expected = {(event["joint"], event["frameIndex"]) for event in actual["events"]
                if event["reason"] == "repair_articulation_distortion"}
    assert expected
    assert {(name, int(i)) for name, row in margins.items()
            for i in np.flatnonzero(row < 0.)} == expected
    exposed = {}
    events = hinge_direction_events(points, names, source, constraint_out=exposed)
    expected = {(event["joint"], event["frameIndex"]) for event in events
                if event["reason"] in ("repair_hinge_direction_distortion", "repair_hinge_branch_flip")}
    assert {(name.split(":")[1], int(i)) for name, row in exposed.items()
            for i in np.flatnonzero(row < 0.)} == expected
    validator_margins = {}
    validate_physical_motion(points, names, reference=source,
                             signed_margins_out=validator_margins)
    assert exposed
    for label, row in exposed.items():
        np.testing.assert_array_equal(validator_margins[label], row)
    vetoed = {}
    assert not hinge_direction_events(
        points, names, source, direction_authority=np.zeros(points.shape[:2], bool),
        constraint_out=vetoed)
    assert all(np.all(row >= 0.) for row in vetoed.values())


def test_prepared_hinges_invalidate_context_and_preserve_fallback():
    from test_joint_plant_initialization import _stance
    from exercise_motion_pkg.physical_validation import PreparedHingeContext

    names, source = _stance(12)
    points = source.copy()
    points[3:7, names.index("left_knee"), 2] += .15
    cache = PreparedHingeContext()
    authority = np.ones(points.shape[:2], bool)
    for mode in ("first", "repeat", "source", "authority", "fps", "names", "fallback"):
        fps = 60. if mode == "fps" else 30.
        if mode == "source":
            source[:, names.index("left_knee"), 0] += .01
        if mode == "authority":
            authority[:, names.index("left_knee")] = False
        if mode == "names":
            names = list(reversed(names))
            points, source, authority = points[:, ::-1], source[:, ::-1], authority[:, ::-1]
        if mode == "fallback":
            source[:, names.index("neck")] = source[:, names.index("pelvis")]
        expected, actual = {}, {}
        a = hinge_direction_events(points, names, source, fps=fps,
                                   direction_authority=authority, constraint_out=expected)
        b = hinge_direction_events(points, names, source, fps=fps,
                                   direction_authority=authority, constraint_out=actual,
                                   prepared=cache)
        assert a == b
        for key in expected:
            np.testing.assert_array_equal(expected[key], actual[key])
            actual[key][:] = -999.
        if b:
            b[0]["reason"] = "caller mutation"


def test_prepared_hinge_recomputes_after_reliability_sentinel_crossing(monkeypatch):
    from test_joint_plant_initialization import _stance
    from exercise_motion_pkg import structural_refinement
    from exercise_motion_pkg.physical_validation import PreparedHingeContext

    names, source = _stance(12)
    a, h, b = [names.index("left_" + name) for name in ("hip", "knee", "ankle")]
    source[:, h, 2] += .15
    axis = source[:, a] - source[:, h]
    axis /= np.linalg.norm(axis, axis=1)[:, None]
    perp = np.cross(axis, [1., 0., 0.])
    perp /= np.linalg.norm(perp, axis=1)[:, None]
    cache = PreparedHingeContext()
    label = "repair_hinge_direction:left_knee"
    for degrees in (0., 15.-1e-7, 15.+1e-7, 90., 0., 90.):
        candidate = source.copy()
        angle = np.deg2rad(degrees)
        candidate[:, b] = source[:, h] + .4*(
            np.cos(angle)*axis + np.sin(angle)*perp)
        expected, actual = {}, {}
        assert hinge_direction_events(
            candidate, names, source, constraint_out=expected
        ) == hinge_direction_events(
            candidate, names, source, constraint_out=actual, prepared=cache)
        for key in expected:
            np.testing.assert_array_equal(expected[key], actual[key])
        assert np.all(actual[label] == np.pi) == (degrees < 15.)

    # An unchanged repeat must not reconstruct any source or candidate bend.
    def unexpected(*args, **kwargs):
        pytest.fail("unchanged hinge was reconstructed")
    monkeypatch.setattr(structural_refinement, "_local_hinge_bend", unexpected)
    repeated = {}
    hinge_direction_events(candidate, names, source, constraint_out=repeated,
                           prepared=cache)
    for key in actual:
        np.testing.assert_array_equal(actual[key], repeated[key])
