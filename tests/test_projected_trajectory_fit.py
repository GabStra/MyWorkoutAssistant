import numpy as np

from exercise_motion_pkg.projected_trajectory_fit import (
    adaptive_swept_margin_intervals,
    coupled_phase_one_step,
    family_feasibility_step,
    material_key_nullspace,
    periodic_local_weights,
    phase_local_parameter_directions,
    projected_restoration_step,
    reclose_two_link_socket,
    source_clock_times,
    source_relative_training_rows,
    source_stationarity_signed_rows,
)


def test_spatial_operands_recompute_curvature_and_neighbor_selection():
    from exercise_motion_pkg.loop_seam import SpatialMotionOperands, seam_errors
    from exercise_motion_pkg.motion_placement import root_motion_quality

    names = ("pelvis", "left_foot")
    knots = np.zeros((4, 2, 3))
    roots = np.zeros((8, 3))
    model = SpatialMotionOperands(knots, roots, names, 60., 1.)
    changed = model.vector()
    changed[:knots.size].reshape(knots.shape)[-1, 1, 0] = .2
    changed[knots.size:-1].reshape(roots.shape)[0, 0] = .1
    changed[-1] = 2.
    actual, labels = model.evaluate(changed)
    moved_knots = changed[:knots.size].reshape(knots.shape)
    moved_roots = changed[knots.size:-1].reshape(roots.shape)
    root_policy = root_motion_quality(np.tile(moved_roots, (2, 1)), 60., 2.)
    np.testing.assert_array_equal(actual[:2, 0], .004*2.-seam_errors(moved_knots)[1])
    assert -actual[2:, 0].min() == (
        root_policy["maximumSecondDifferenceMetersAt30Hz"]
        - root_policy["limitMetersAt30Hz"])
    assert labels == ("seam_step_excess", "root_continuity")
    # At zero curvature the central scalar derivative is zero; retaining the
    # vector exposes the new root failure instead of certifying the tangent.
    assert actual[2:, 0].min() < 0
    np.testing.assert_array_equal(model.knots, knots)
    np.testing.assert_array_equal(model.roots, roots)


def test_loop_operands_recompute_coordination_and_preserve_seam_rows():
    from exercise_motion_pkg.loop_seam import LoopMotionOperands, loop_motion_constraint_rows

    names = ("pelvis", "left_foot", "right_foot")
    points = np.zeros((12, 3, 3))
    points[:, 1, 0] = np.arange(12) * .06
    points[:, 2, 0] = np.arange(12) * .06
    operands = LoopMotionOperands(points, names, points.copy(), 30., 1.)
    before = {}
    rows, labels = operands.evaluate(branch_out=before)
    expected, expected_labels = loop_motion_constraint_rows(
        points, names, points, fps=30., scale=1.)
    np.testing.assert_array_equal(rows, expected)
    assert labels == expected_labels
    moved = operands.vector()
    moved[:-1].reshape(points.shape)[:, 2, 0] *= -.1
    after = {}
    actual, _ = operands.evaluate(moved, branch_out=after)
    direct, _ = loop_motion_constraint_rows(
        moved[:-1].reshape(points.shape), names, points, fps=30., scale=1.)
    np.testing.assert_array_equal(actual, direct)
    assert np.any(before["left_foot"]["coordinated"] != after["left_foot"]["coordinated"])
    assert before["left_foot"]["seam"].any()
    assert before["left_foot"]["intra"].any()
    np.testing.assert_array_equal(operands.vector()[:-1].reshape(points.shape), points)

def test_spatial_root_cones_equal_finite_production_margins():
    from exercise_motion_pkg.loop_seam import SpatialMotionOperands

    rng = np.random.default_rng(815)
    operand = SpatialMotionOperands(
        rng.normal(size=(4, 2, 3)), rng.normal(0., .02, (7, 3)),
        ("pelvis", "left_foot"), 47., 1.6)
    original, _ = operand.evaluate()
    floors = np.minimum(original, 0.)
    guards, operator = operand.curvature_guard_operands(floors)
    # A finite change includes both seam endpoints and candidate-owned stature.
    delta = rng.normal(0., .03, len(operand.vector()))
    delta[-1] = .2
    actual, _ = operand.evaluate(operand.vector()+delta)
    moved = guards + (operator @ delta).reshape(-1, 4)
    np.testing.assert_allclose(
        moved[:, 0]-np.linalg.norm(moved[:, 1:], axis=1),
        actual[len(operand.names):, 0]-floors[len(operand.names):, 0],
        atol=1e-14, rtol=0.)


def test_curvature_cones_match_production_branch_at_finite_steps():
    from exercise_motion_pkg.loop_seam import LoopMotionOperands

    names = ("pelvis", "left_ankle")
    points = np.random.default_rng(42).normal(0., .004, (12, 2, 3))
    operand = LoopMotionOperands(points, names, np.zeros_like(points), 30., 1.7)
    branches = {}
    baseline, _ = operand.evaluate(branch_out=branches)
    floors = np.minimum(baseline, 0.)
    values, operator = operand.curvature_guard_operands(floors)
    assert len(values) > 0
    assert np.min(values[:, 0]-np.linalg.norm(values[:, 1:], axis=1)) >= -1e-14
    moved = operand.vector()+np.random.default_rng(5).normal(0., .001, len(operand.vector()))
    actual, _ = operand.evaluate(moved)
    cones = (operator @ moved).reshape(-1, 4)
    b = branches["left_ankle"]
    selected = ((b["seam"] & (b["absoluteBranch"] == 1))
                | (b["intra"] & (b["introducedBranch"] == 0)))
    keys = b["locations"][selected]
    # A curvature branch is a sufficient explanation; another OR branch may
    # become better. Its cone must never promise more than the real detector.
    sufficient = (cones[:, 0]-np.linalg.norm(cones[:, 1:], axis=1))/moved[-1]
    assert np.all(actual[keys, 0]-floors[keys, 0] >= sufficient-1e-14)
    slow = LoopMotionOperands(points, names, np.zeros_like(points), 20., 1.7)
    slow_rows, _ = slow.evaluate()
    assert not len(slow.curvature_guard_operands(np.minimum(slow_rows, 0.))[0])


def test_branch_aware_restoration_preserves_passing_family():
    from time import monotonic
    from exercise_motion_pkg.projected_trajectory_fit import branch_aware_restoration_direction

    def predict(delta):
        x, y = delta
        return np.array([x + y - .2, .01 - abs(x-y), .15 - x, .15 - y])

    result = branch_aware_restoration_direction(
        predict, [np.array([0]), np.array([1, 2, 3])],
        np.array([-.3, -.3]), np.array([.3, .3]), deadline=monotonic()+10)
    assert result["success"], result
    assert np.min(predict(result["step"])) >= -1e-7
    assert result["admitted"] is False


def test_native_operand_restoration_replays_and_keeps_family_guards():
    from time import monotonic
    from exercise_motion_pkg.projected_trajectory_fit import branch_aware_native_restoration

    class Chart:
        limits = np.ones(2)

        def materialize(self, controls):
            return {"keys": controls.tolist()}

    def oracle(payload):
        x, y = np.asarray(payload["keys"]).ravel()
        return (np.array([x+y-.2, .01-abs(x-y), .15-x, .15-y]),
                (np.array([], dtype=int), np.empty((0, 5))), [])

    candidate, report = branch_aware_native_restoration(
        Chart(), oracle, np.zeros((1, 2)), .2*np.eye(2),
        [np.array([0]), np.array([1, 2, 3])], temporal_operands=lambda: [],
        deadline=monotonic()+10, max_iterations=2)
    assert np.min(oracle(candidate)[0]) >= -1e-7
    assert report["iterations"]
    assert not report["admitted"]
    import json
    json.dumps(report, allow_nan=False)


def test_loop_operand_model_reselects_near_strict_coordination_boundary():
    from exercise_motion_pkg.loop_seam import LoopMotionOperands

    branches = []
    for cosine in (.8-1e-7, .8+1e-7):
        points = np.zeros((12, 3, 3))
        time = np.arange(12)[:, None]
        points[:, 1] = time * np.array([.04, 0., 0.])
        points[:, 2] = time * .04*np.array([cosine, np.sqrt(1-cosine**2), 0.])
        model = LoopMotionOperands(
            points, ("pelvis", "left_foot", "right_foot"), None, 30., 1.)
        evidence = {}
        rows, _ = model.evaluate(branch_out=evidence)
        assert np.isfinite(rows).all()
        assert not evidence["left_foot"]["referenceEnabled"]
        branches.append(bool(evidence["left_foot"]["coordinated"][2]))
    assert branches == [False, True]
    # The detector receives two cycles; a three-knot loop already supplies
    # enough samples and must not acquire a stricter operand-only minimum.
    small = points[:3]
    small_model = LoopMotionOperands(
        small, ("pelvis", "left_foot", "right_foot"), None, 30., 1.)
    assert small_model.evaluate()[0].shape == (3, 2)


def test_joint_native_feasibility_keeps_competing_contract_rows_explicit():
    from time import monotonic
    from exercise_motion_pkg.projected_trajectory_fit import joint_native_feasibility

    class Chart:
        count = 2
        limits = np.ones(2)

        def materialize(self, controls):
            return {"keys": controls.tolist()}

    def margins(payload):
        x = np.asarray(payload["keys"])
        # Contact and source require a simultaneous upper/lower-body change.
        return np.r_[x[:, 0] + x[:, 1] - .12,
                     .01 - abs(x[:, 0] - x[:, 1]),
                     .09 - x.ravel()]

    proposal, report = joint_native_feasibility(
        Chart(), margins, deadline=monotonic() + 10, max_iterations=4)
    assert np.all(margins(proposal) >= -1e-12)
    assert report["iterations"][0]["completeJacobian"]
    assert report["admitted"] is False


def test_joint_native_feasibility_deadline_never_uses_partial_jacobian():
    from time import monotonic
    from exercise_motion_pkg.projected_trajectory_fit import joint_native_feasibility

    class Chart:
        count = 2
        limits = np.ones(1)

        def materialize(self, controls):
            return {"keys": controls.tolist()}

    proposal, report = joint_native_feasibility(
        Chart(), lambda p: np.asarray(p["keys"]).ravel() - 1.,
        deadline=monotonic() - 1)
    assert proposal == {"keys": [[0.], [0.]]}
    assert not report["sampledFeasible"]
    assert report["iterations"] == []


def test_joint_feasibility_uses_vector_ball_for_transverse_attachment_motion():
    from time import monotonic
    from exercise_motion_pkg.projected_trajectory_fit import joint_native_feasibility

    class Chart:
        count = 1
        limits = np.ones(2)

        def materialize(self, controls):
            return {"x": controls[0, 0], "y": controls[0, 1]}

    latest = None

    def margins(p):
        nonlocal latest
        vector = np.array([.04 + p["x"], p["y"], 0.])
        latest = (np.array([1]), np.array([[*vector, -.05, .05]]))
        return np.array([p["y"] - .04, .05 - np.linalg.norm(vector)])

    proposal, report = joint_native_feasibility(
        Chart(), margins, norm_constraints=lambda: latest,
        deadline=monotonic() + 10, max_iterations=2)
    assert proposal["x"] < -.009
    assert proposal["y"] > .039
    assert min(margins(proposal)) >= -1e-8
    assert report["iterations"][0]["normCutIterations"] > 1
    assert report["iterations"][0]["trials"][0]["maximumLinearizationError"] < 1e-12
    assert not report["admitted"]


def test_periodic_cardinal_controls_preserve_bounds_and_seam():
    from exercise_motion_pkg.projected_trajectory_fit import periodic_cardinal_controls
    basis = periodic_cardinal_controls(56, 8)
    assert np.all(basis >= 0)
    np.testing.assert_allclose(basis.sum(axis=1), 1)
    assert np.isclose(basis[-1, 0], 6 / 7)
    np.testing.assert_array_equal(periodic_cardinal_controls(4, 4), np.eye(4))


def test_joint_feasibility_reuses_rejected_model_and_preserves_curved_boundary():
    from time import monotonic
    from exercise_motion_pkg.projected_trajectory_fit import joint_native_feasibility

    class Chart:
        count = 1
        limits = np.ones(2)

        def materialize(self, controls):
            return {"x": controls[0, 0], "y": controls[0, 1]}

    def margins(p):
        return [p["x"] - .1, p["y"] - p["x"]**2, .2 - p["y"]]

    proposal, report = joint_native_feasibility(
        Chart(), margins, deadline=monotonic() + 10, max_iterations=2)
    assert not report["iterations"][0]["acceptedInternalStep"]
    assert report["iterations"][1]["reusedJacobian"]
    assert report["iterations"][1]["maximumProtectedModelBuffer"] > 0
    assert proposal["x"] > 0
    assert margins(proposal)[1] >= 0
    assert not report["admitted"]


def test_adaptive_sweep_finds_disjoint_between_probe_collisions_including_seam():
    def margins(cursor):
        gap = min(abs(cursor - .25), abs(cursor - 1.75)) - .05
        return [gap, .3]

    assert all(margins(cursor)[0] > 0 for cursor in (0, .5, 1, 1.5))
    leaves = adaptive_swept_margin_intervals(margins, 2, [[1., 1.], [1., 1.]])
    assert {leaf[4] for leaf in leaves if leaf[5] < 0} >= {.25, 1.75}
    assert {leaf[1] for leaf in leaves} == {0}
    unresolved = adaptive_swept_margin_intervals(
        margins, 2, [[1., 1.], [1., 1.]], max_depth=0)
    assert {leaf[0] for leaf in unresolved} == {0, 1}
    assert all(leaf[5] > 0 > leaf[6] for leaf in unresolved)
    unknown = adaptive_swept_margin_intervals(
        lambda cursor: [.3], 2, [[np.inf], [np.inf]], max_depth=1)
    assert len(unknown) == 4
    assert all(leaf[5] == .3 and leaf[6] == -np.inf for leaf in unknown)


def test_family_lexicographic_merit_does_not_buy_sum_improvement_with_worst_failure():
    margins = np.array([-3., -1., -1.])
    jacobian = np.array([[1.], [-2.], [-2.]])
    labels = ["support", "timing", "clearance"]
    weighted, _ = family_feasibility_step(margins, jacobian, labels, lexicographic=False)
    lex, _ = family_feasibility_step(margins, jacobian, labels, lexicographic=True)
    assert (margins + jacobian @ weighted).min() < margins.min()
    np.testing.assert_allclose(lex, [2./3.], atol=1e-8)
    # Repeating identical witnesses for one family must not give it extra weight.
    duplicated, _ = family_feasibility_step(
        np.r_[margins, margins[2]], np.vstack((jacobian, jacobian[2])),
        labels + ["clearance"], lexicographic=True)
    np.testing.assert_allclose(duplicated, lex, atol=1e-8)


def test_coupled_phase_one_can_trade_failed_rows_and_retains_a_local_dual_bound():
    # Closure couples the two output coordinates; represent it in the map,
    # not by differentiating each output independently.
    def materialize(x):
        return np.array([x[0], -2*x[0]])

    def measure(closed):
        return np.array([-3. + closed[0], -1. + closed[1]])

    step, report, model = coupled_phase_one_step(materialize, measure, [0.], [[1.]])
    np.testing.assert_allclose(step, [2./3.])
    np.testing.assert_allclose(model["jacobian"][:, 0], [1., -2.])
    np.testing.assert_allclose(report["linearSlackLowerBound"], 7./3.)
    assert measure(materialize(step))[1] < measure(materialize([0.]))[1]


def test_material_key_nullspace_preserves_closure_with_rank_deficient_rows():
    jacobian = np.array([[[1., 1., 0.], [2., 2., 0.], [0., 0., 1.]],
                         [[0., 0., 0.], [0., 0., 0.], [0., 0., 0.]]])
    error = np.array([[.2, .4, .5], [0., 0., 0.]])
    active = np.array([[True, True, False], [True, False, False]])
    closure, projectors = material_key_nullspace(jacobian, error, active)
    step = closure + (projectors @ np.array([1., 2., 3.]))
    np.testing.assert_allclose((error + (jacobian @ step[..., None])[..., 0])[active],
                               0., atol=1e-14)
    np.testing.assert_allclose(step[:, 2], 3.)
    np.testing.assert_allclose(projectors[1], np.eye(3))


def test_coupled_phase_one_can_follow_a_contact_branch_at_a_cusp():
    def measure(closed):
        x = closed[0]
        return np.array([abs(x) - 1., x + .1])

    centered, _, _ = coupled_phase_one_step(np.asarray, measure, [0.], [[1.]])
    directional, _, _ = coupled_phase_one_step(
        np.asarray, measure, [0.], [[1.]], retain_one_sided=True)
    assert measure(centered).min() < 0.
    np.testing.assert_allclose(directional, [1.])
    np.testing.assert_allclose(measure(directional)[0], 0., atol=1e-14)


def test_phase_one_backtracks_when_independent_serialized_guard_rejects():
    checked = []

    def guard(x):
        checked.append(float(x[0]))
        return x[0] <= .3

    value, report, _ = coupled_phase_one_step(
        np.asarray, lambda x: np.array([x[0] - 1.]), [0.], [[1.]],
        trial_guard=guard)
    np.testing.assert_allclose(value, [.25])
    np.testing.assert_allclose(checked, [1., .5, .25])
    assert report["trials"][0]["independentGuardRejected"]


def test_coupled_phase_one_limits_accumulated_controls_and_probe_work():
    def measure(x):
        return x - 1.

    calls = iter((False, True))
    step, report, _ = coupled_phase_one_step(
        np.asarray, measure, [.2], [[1.], [2.]], control_bounds=[.45],
        stop_probing=lambda: next(calls),
    )
    assert report["validDirections"] == 1
    assert report["trials"][0]["gain"] == 1.
    assert "invalid" not in report["trials"][0]
    np.testing.assert_allclose(step, [.45])


def test_phase_one_bounds_sum_of_overlapping_directions_near_limit():
    for directional in (False, True):
        step, report, model = coupled_phase_one_step(
            np.asarray, lambda x: x - 1., [.449], [[1.], [1.]],
            control_bounds=[.45], retain_one_sided=directional,
        )
        np.testing.assert_allclose(step, [.45])
        assert report["trials"][0]["gain"] == 1.
        assert "invalid" not in report["trials"][0]
        assert model["multipliers"].shape == (1,)
        assert report["linearSlackLowerBound"] <= report["linearSlack"] + 1e-8


def test_phase_one_retains_the_materializable_ray_at_a_domain_boundary():
    for sign in (-1., 1.):
        def materialize(x):
            if sign * x[0] < 0:
                raise ValueError("outside chart domain")
            return x

        updated, report, _ = coupled_phase_one_step(
            materialize, lambda x: sign * x - .5, [0.], [[1.]],
            retain_one_sided=True)

        assert report["validDirections"] == 1
        assert sign * updated[0] >= .5


def test_phase_one_probe_budget_covers_distinct_control_groups():
    checks = iter((False, False, True))
    step, report, _ = coupled_phase_one_step(
        np.asarray, lambda x: x - 1., [0., 0.],
        [[1., 0.], [.5, 0.], [0., 1.]],
        direction_groups=["arm", "arm", "support"],
        stop_probing=lambda: next(checks),
    )
    assert report["probedDirectionIndices"] == [0, 2]
    np.testing.assert_allclose(step, [1., 1.])


def test_guarded_phase_one_keeps_feasible_contact_and_reports_missing_authority():
    def measure(closed):
        x = closed[0]
        return np.array([x - 2., .25 - x, -.5])

    unrestricted, _, _ = coupled_phase_one_step(
        np.asarray, measure, [0.], [[1.]], retain_one_sided=True)
    guarded, report, _ = coupled_phase_one_step(
        np.asarray, measure, [0.], [[1.]], protect_feasible=True)
    assert unrestricted[0] > .25
    np.testing.assert_allclose(guarded, [.25])
    assert report["failedRowSpan"]["rowsWithoutIndividualAuthority"] == 2
    assert report["failedRowSpan"]["relativeUnspannedDeficit"] > .2


def test_phase_one_can_protect_grip_without_freezing_other_passing_rows():
    def measure(x):
        return np.array([x[0] - 2., .75 - x[0], .25 - x[0]])

    step, _, _ = coupled_phase_one_step(
        np.asarray, measure, [0.], [[1.]], protect_rows=[False, True, False],
    )
    np.testing.assert_allclose(step, [.75])


def test_material_key_and_rate_directions_have_independent_wrapped_support():
    modes = phase_local_parameter_directions(
        np.arange(8), 7.5, 8, 2., np.array([.3, .6, .9]), [2, 0],
    ).reshape(2, 8, 3)
    np.testing.assert_array_equal(np.flatnonzero(modes[0, :, 2]), [0, 1, 6, 7])
    np.testing.assert_array_equal(modes[0, :, :2], 0.)
    np.testing.assert_array_equal(modes[1, :, 1:], 0.)
    np.testing.assert_allclose(modes[0, :, 2], 3. * modes[1, :, 0])


def test_local_socket_reaches_seed_endpoint_without_moving_other_keys():
    from exercise_motion_pkg.controlled_motion import FixedRig

    rig = FixedRig.__new__(FixedRig)
    rig.names = ["left_socket", "left_bend", "left_end", "left_material"]
    rig.parents = [-1, 0, 1, 2]
    rig.order = rig.active = list(range(4))
    rig.root = 0
    rig.slots = {j: 3 + 3*j for j in rig.active}
    rig.offsets = np.array([[0., 0., 0.], [0., 1., 0.], [0., 1., 0.], [0., .2, 0.]])
    # This minimal topology has no neck socket.
    cls = type("SocketRig", (FixedRig,), {
        "decode": lambda self, q: FixedRig.decode(self, q, project_socket=False),
        "global_rotations": lambda self, q: FixedRig.global_rotations(
            self, q, project_socket=False),
    })
    rig.__class__ = cls
    seed = np.zeros((2, 15))
    seed[:, rig.slots[2]] = 1.
    seed_points = rig.decode(seed)
    seed_frames = rig.global_rotations(seed)
    proposed = seed.copy()
    proposed[0, :3] += [.15, .12, 0.]
    assert np.linalg.norm(rig.decode(proposed)[0, 2] - seed_points[0, 2]) > .1
    reclose_two_link_socket(rig, proposed, (0, 1, 2, 3), seed_points[:, 2],
                            seed_frames[3], np.array([True, False]))
    np.testing.assert_allclose(rig.decode(proposed)[:, 2:], seed_points[:, 2:], atol=1e-12)
    np.testing.assert_array_equal(proposed[1], seed[1])
    np.testing.assert_allclose(periodic_local_weights([0., 1., 7., 8.], 0., 8., 2.),
                               [1., .75**3, .75**3, 1.])


def test_conditioned_trajectory_keeps_root_and_articulation_separate_without_blind_rows():
    target = np.zeros((3, 2, 3))
    points = target.copy()
    points[:, :, 0] = np.array([4., 1e6, 6.])[:, None]
    points[2, 0, 1] = .03
    travel, relative = source_relative_training_rows(
        points, target, [True, False, True], root_index=1)
    np.testing.assert_allclose(travel, [[-1., 0., 0.], [1., 0., 0.]])
    np.testing.assert_allclose(relative[:, 0], [[0., 0., 0.], [0., .03, 0.]])


def test_source_clock_preserves_irregular_exposures_and_explicit_wrap():
    clock = [4., 4.1, 4.4]
    np.testing.assert_allclose(
        source_clock_times(clock, [-.5, .5, 1.5, 2.5, 3.5], wrap_interval=.2),
        [3.9, 4.05, 4.25, 4.5, 4.65])


def test_proposal_stationarity_keeps_vertical_and_endpoint_disjunction():
    from exercise_motion_pkg.bake_and_rank import source_confirmed_support_stationarity_metrics

    evidence = {"feet": {"left": {
        "jointName": "left_ankle", "continuousSupport": True,
        "chunkCenterRangeRatio": .01, "endpointDisplacementRatio": .01,
    }}}
    for axis, passed in ((0, True), (1, False)):
        frames = []
        for phase in np.linspace(0., np.pi, 21):
            ankle = np.zeros(3)
            ankle[axis] = .24 * np.sin(phase)
            frames.append({"joints": {
                "head": [0., 1.8, 0.], "pelvis": [0., 1., 0.],
                "left_ankle": ankle.tolist(), "right_ankle": [.2, 0., 0.],
            }})
        payload = {"frames": frames, "sourceFootSupportEvidence": evidence}
        report = source_confirmed_support_stationarity_metrics(payload, evidence)
        rows = source_stationarity_signed_rows(payload)
        assert report["passed"] is passed
        assert all(margin >= 0. for margin in rows.values()) is passed
        assert any(key[-1] == "rangeOrQualifiedEndpoint" for key in rows)


def test_projected_restoration_protects_interleaved_replay():
    class Chart:
        def materialize(self, controls, *, close_contacts, serialize_phase):
            assert close_contacts and serialize_phase
            return {"x": controls.item()}

    chart = Chart()
    initial = np.zeros(1)
    modes = [np.ones(1)]

    def measure(candidate):
        x = candidate["x"]
        return [x - 1, .5 - x, -0.1]

    candidate, report = projected_restoration_step(chart, initial, modes, measure, measure)
    assert report["immovableFailedRows"] == 1
    assert report["restoredStep"]
    assert candidate["x"] == .5

    held_controls = []

    def holdout(proposal):
        x = proposal["x"]
        held_controls.append(x)
        return [-x]

    candidate, report = projected_restoration_step(chart, initial, modes, measure, holdout)
    assert report["predictedWorstViolation"] == .5
    assert held_controls == [0., .5, .0625, .0078125]
    assert all(trial["holdoutProtectionSlack"] < 0 for trial in report["trials"])
    assert "restoredStep" not in report
    assert candidate["x"] == 0

    candidate, report = projected_restoration_step(
        chart, initial, modes, measure, lambda proposal: [-1e-8 * proposal["x"]])
    assert all(trial["newFailedHoldoutRows"] == [0] for trial in report["trials"])
    assert not report.get("restoredStep")
    assert candidate["x"] == 0


def test_projected_restoration_protects_canonical_support(monkeypatch):
    class Chart:
        def materialize(self, controls, *, close_contacts, serialize_phase):
            assert close_contacts and not serialize_phase
            return {"x": controls.item()}

    calls = []

    def support(candidate):
        x = candidate["x"]
        calls.append(x)
        return {("right", "range"): .25 - x}

    monkeypatch.setattr(
        "exercise_motion_pkg.projected_trajectory_fit.source_stationarity_signed_rows",
        support)
    candidate, report = projected_restoration_step(
        Chart(), np.zeros(1), [np.ones(1)],
        lambda candidate: [candidate["x"] - 1.],
        lambda candidate: [candidate["x"] - 1.],
        include_source_stationarity=True, serialize_phase=False)
    assert report["restoredStep"]
    assert candidate["x"] == .25
    assert calls == [0., .125, -.125, .25]


def test_projected_restoration_does_not_cross_mirror_branch():
    class Chart:
        def materialize(self, controls, **kwargs):
            return {"x": controls.item()}

        def projection_branch(self, candidate):
            return abs(candidate["x"]) < .1

    def margins(candidate):
        x = candidate["x"]
        return [x - 1, .2 if abs(x) < .1 else -26.]

    candidate, report = projected_restoration_step(
        Chart(), np.zeros(1), [np.ones(1)], margins, margins)
    assert report["probeMirrorBranchCrossings"] == 1
    assert report["trials"][0]["proposalError"]
    assert report["restoredStep"]
    assert candidate["x"] == .015625
def test_all_key_restoration_crosses_intermediate_boundary_without_admission(monkeypatch):
    from pathlib import Path
    from time import monotonic
    import pytest
    from exercise_motion_pkg.projected_trajectory_fit import all_key_native_restoration

    runtime = Path(__file__).parents[1] / ".scratch/v2053-astra-movement-plan/conic-deps"
    if runtime.is_dir():
        monkeypatch.syspath_prepend(str(runtime))
    pytest.importorskip("clarabel")

    class Chart:
        count = 2
        limits = np.ones(1)

        def materialize(self, controls):
            return {"keys": controls[:, 0].tolist()}

    latest = []

    def measure(payload):
        x = np.asarray(payload["keys"])
        latest[:] = [(x-.2, .001, 2)]
        return np.r_[.002-x*(.2-x), .001-np.linalg.norm(x-.2)]

    candidate, report = all_key_native_restoration(
        Chart(), measure, deadline=monotonic()+15, max_iterations=5,
        norm_constraints=lambda: (np.array([], dtype=int), np.empty((0, 5))),
        rms_constraints=lambda: latest)
    assert report["variables"] == 2 and report["temporalKnots"] == 2
    assert report["sampledFeasible"]
    assert not report["admitted"]
    assert np.all(measure(candidate) >= 0.)
    assert any(trial["newlyFailedRows"] > 0 and trial["acceptedInternalStep"]
               for iteration in report["iterations"] for trial in iteration["trials"])


class _SpawnProbeChart:
    count = 3
    limits = np.ones(1)

    def materialize(self, controls):
        return {"keys": controls[:, 0].tolist()}


def test_native_key_rotation_preserves_unrequested_coordinates(monkeypatch):
    from exercise_motion_pkg.projected_trajectory_fit import NativeMaterialKeyTrajectory
    from scipy.spatial.transform import Rotation

    coordinates = np.random.default_rng(42).normal(size=(5, 12))
    seed = {"fixedRig": {"coordinates": coordinates.tolist()},
            "equipmentConstraints": {"sharedObject": {"poses": [
                {"translation": [0., 0., 0.], "quaternionXYZW": [0., 0., 0., 1.]}
                for _ in coordinates]}}}

    def publish(payload, rig, previous, current):
        payload["fixedRig"]["coordinates"] = current.tolist()

    monkeypatch.setattr(
        "exercise_motion_pkg.source_coupled_inference._publish_native_candidate_keys", publish)
    chart = NativeMaterialKeyTrajectory(seed, None)
    controls = np.zeros((5, 18))
    np.testing.assert_array_equal(
        chart.materialize(controls)["fixedRig"]["coordinates"], coordinates)
    controls[3, 7] = .001
    actual = np.asarray(chart.materialize(controls)["fixedRig"]["coordinates"])
    expected = coordinates.copy()
    expected[3, 6:9] = (Rotation.from_rotvec(controls[3, 6:9])
                        * Rotation.from_rotvec(expected[3, 6:9])).as_rotvec()
    np.testing.assert_array_equal(actual, expected)


class _SpawnProbeOracle:
    def __call__(self, payload):
        values = np.asarray(payload["keys"])
        centered = values-values.mean()
        vector = np.array([[values.sum(), values.max(), centered[0], -2., 2.]])
        margins = np.r_[values.min(), 2.-np.linalg.norm(vector[0, :3]),
                        3.-np.linalg.norm(centered)]
        return margins, (np.array([1]), vector), [(centered, 3., 2)]


class _SpawnOperandOracle(_SpawnProbeOracle):
    def __call__(self, payload):
        from exercise_motion_pkg.loop_seam import SpatialMotionOperands

        margins, norms, rms = super().__call__(payload)
        values = np.asarray(payload["keys"]).ravel()
        knots = np.zeros((3, 1, 3))
        knots[:, 0, 0] = values
        self.operand = SpatialMotionOperands(knots, knots[:, 0], ("pelvis",), 30., 1.)
        rows = self.operand.evaluate()[0].ravel()
        self.ids = np.arange(len(margins), len(margins)+len(rows))
        return np.r_[margins, rows], norms, rms

    def restoration_operands(self):
        return [(self.ids, self.operand, np.ones(len(self.ids)))]


class _FullCoordinateOracle:
    def __call__(self, payload):
        x = np.asarray(payload["keys"])
        return (np.r_[x-.05, .15-x],
                (np.array([], dtype=int), np.empty((0, 5))), [])

    def restoration_operands(self):
        return []


class _GeneratedCoordinateOracle(_FullCoordinateOracle):
    def __init__(self):
        self.expanded = False
        self.calls = 0

    def generate_constraints(self, payload):
        self.calls += 1
        added = self.calls == 2
        self.expanded |= added
        return dict(addedGrids=[(7, .5)] if added else [])

    def __call__(self, payload):
        margins, norms, rms = super().__call__(payload)
        if self.expanded:
            margins = np.r_[margins, np.asarray(payload["keys"]).ravel()-.12]
        return margins, norms, rms


def test_constraint_only_temporal_evaluation_preserves_all_detector_branches():
    from exercise_motion_pkg.temporal_quality import track_discontinuity_metrics

    names = ("pelvis", "left_ankle", "right_ankle", "left_foot", "right_foot")
    points = np.random.default_rng(16).normal(0., .05, (18, len(names), 3))
    for fps in (20., 60.):
        for reference in (None, points * .8):
            full, fast = {}, {}
            options = dict(
                root_joint="pelvis", fps=fps, body_height=1.7,
                reference_tracks=(None if reference is None else
                                  {n: reference[:, i] for i, n in enumerate(names)}),
                reference_fps=fps)
            tracks = {n: points[:, i] for i, n in enumerate(names)}
            diagnostic = track_discontinuity_metrics(tracks, constraint_out=full, **options)
            result = track_discontinuity_metrics(
                tracks, constraint_out=fast, constraints_only=True, **options)
            assert diagnostic["available"] and result["available"]
            assert "severe" not in result and "events" not in result
            assert full.keys() == fast.keys()
            for name in full:
                assert full[name].keys() == fast[name].keys()
                for key in full[name]:
                    np.testing.assert_array_equal(full[name][key], fast[name][key])


def test_generated_constraints_refresh_direction_after_accepted_iteration():
    from time import monotonic
    from exercise_motion_pkg.projected_trajectory_fit import full_coordinate_operand_restoration

    oracle = _GeneratedCoordinateOracle()
    candidate, report = full_coordinate_operand_restoration(
        _SpawnProbeChart(), oracle, np.zeros((3, 1)), deadline=monotonic()+30,
        initial_radius=.1, workers=2, max_iterations=2)
    assert oracle.expanded
    assert len(report["iterations"]) == 2
    assert all(row["probedColumns"] == 3 for row in report["iterations"])
    assert np.min(candidate["keys"]) > .11999
    assert report["constraintGeneration"][1]["addedGrids"] == [(7, .5)]
    assert not report["admitted"]


def test_full_coordinate_operand_restoration_replays_every_coordinate():
    from time import monotonic
    import pytest
    from scipy.sparse import csr_matrix
    from exercise_motion_pkg.projected_trajectory_fit import full_coordinate_operand_restoration

    oracle = _FullCoordinateOracle()
    candidate, report = full_coordinate_operand_restoration(
        _SpawnProbeChart(), oracle, np.zeros((3, 1)), deadline=monotonic()+30,
        initial_radius=.1, workers=2, max_iterations=2)
    assert report["variables"] == 3
    assert report["iterations"][0]["probedColumns"] == 3
    assert report["failedRows"] == np.count_nonzero(oracle(candidate)[0] < 0)
    assert np.max(np.maximum(-oracle(candidate)[0], 0)) < 1e-6
    assert not report["admitted"]
    import json
    json.dumps(report, allow_nan=False)
    with pytest.raises(ValueError, match="cached full operand model"):
        full_coordinate_operand_restoration(
            _SpawnProbeChart(), oracle, np.zeros((3, 1)), deadline=monotonic()+10,
            initial_model=(np.ones(6), csr_matrix((6, 3))))


def test_full_coordinate_filter_never_returns_source_regressed_rejected_trial(monkeypatch):
    from time import monotonic
    from scipy.optimize import OptimizeResult
    from scipy.sparse import csr_matrix
    from exercise_motion_pkg.projected_trajectory_fit import full_coordinate_operand_restoration

    class Chart:
        count = 1
        limits = np.ones(1)

        def materialize(self, controls):
            return {"x": controls.item()}

    class Oracle:
        def __call__(self, payload):
            x = payload["x"]
            return (np.array([-1.+10*x, -x*x]),
                    (np.array([], dtype=int), np.empty((0, 5))), [])

        def restoration_operands(self):
            return []

        def source_constraint_rows(self):
            return np.array([1])

    monkeypatch.setattr("scipy.optimize.minimize", lambda *args, **kwargs:
                        OptimizeResult(x=np.array([.01]), message="controlled direction"))
    oracle = Oracle()
    candidate, report = full_coordinate_operand_restoration(
        Chart(), oracle, np.zeros((1, 1)), deadline=monotonic()+10,
        max_iterations=1, initial_model=(np.array([-1., 0.]),
                                         csr_matrix([[10.], [0.]])))
    assert candidate == {"x": 0.}
    trials = report["iterations"][0]["trials"]
    assert trials and all(not row["sourceNonregression"] and not row["eligible"]
                          for row in trials)


def test_full_detector_derivative_replaces_wrong_sign_and_keeps_remote_controls():
    from time import monotonic
    from scipy.sparse import csr_matrix
    from exercise_motion_pkg.projected_trajectory_fit import _AffineOperandPrediction

    class Detector:
        def vector(self):
            return np.array([2., 3., 4.])

        def evaluate(self, values):
            # Shared reduction and a branch: every input can affect both rows.
            return np.array([[-np.linalg.norm(values),
                              min(values[0]-values[2], values[1])]]), None

    transport = np.array([[1., 0., 2.], [0., 3., 0.], [4., 0., 1.]])
    predictor = _AffineOperandPrediction(
        np.array([-np.sqrt(29.), -2.]), csr_matrix(np.ones((2, 3))),
        norm_constraints=(np.array([], dtype=int), np.empty((0, 5)), csr_matrix((0, 3))),
        rms_constraints=[], temporal_constraints=[
            (np.array([0, 1]), Detector(), csr_matrix(transport), np.ones(2))])
    actual = predictor.detector_jacobian(deadline=monotonic()+10).toarray()
    expected = np.vstack((-np.array([2., 3., 4.]) @ transport/np.sqrt(29.),
                          transport[0]-transport[2]))
    np.testing.assert_allclose(actual, expected, atol=1e-8)
    direction = np.array([.3, -.2, .4])
    np.testing.assert_allclose(
        actual @ direction,
        (predictor(1e-7*direction)-predictor(-1e-7*direction))/2e-7, atol=1e-8)
    intercept, gradients = predictor.detector_guard_planes(
        direction, np.array([0]), deadline=monotonic()+10)
    transported = np.array([2., 3., 4.])+transport @ direction
    np.testing.assert_allclose(
        gradients[0], -transported @ transport/np.linalg.norm(transported), atol=1e-8)
    np.testing.assert_allclose(
        intercept+gradients @ direction, predictor(direction)[:1], atol=1e-12)
    # Equal baseline outputs do not permit merging different remote maps.
    remote = transport.copy()
    remote[2, 2] += 7.
    repeated = _AffineOperandPrediction(
        np.tile(np.array([-np.sqrt(29.), -2.]), 3), csr_matrix((6, 3)),
        norm_constraints=(np.array([], dtype=int), np.empty((0, 5)), csr_matrix((0, 3))),
        rms_constraints=[], temporal_constraints=[
            (np.array([2*i, 2*i+1]), Detector(), csr_matrix(mapping), np.ones(2))
            for i, mapping in enumerate((transport, transport, remote))])
    repeated_jacobian = repeated.detector_jacobian(deadline=monotonic()+10).toarray()
    np.testing.assert_array_equal(repeated_jacobian[:2], repeated_jacobian[2:4])
    np.testing.assert_allclose(
        repeated_jacobian[4:],
        np.vstack((-np.array([2., 3., 4.]) @ remote/np.sqrt(29.), remote[0]-remote[2])),
        atol=1e-8)


def test_constrained_operand_direction_preserves_source_and_vector_cone(monkeypatch):
    from pathlib import Path
    import pytest
    from scipy.sparse import csr_matrix
    from exercise_motion_pkg.projected_trajectory_fit import (
        _AffineOperandPrediction, constrained_operand_direction)

    runtime = Path(__file__).parents[1] / ".scratch/v2053-astra-movement-plan/conic-deps"
    if runtime.is_dir():
        monkeypatch.syspath_prepend(str(runtime))
    pytest.importorskip("clarabel")
    # The first contact requires x+y >= .2; source disallows positive x.
    # A constant zero row must not create artificial cone degeneracy.
    predictor = _AffineOperandPrediction(
        np.array([-.2, 0., 0.]), csr_matrix([[1., 1.], [-1., 0.], [0., 0.]]),
        norm_constraints=(np.array([0]), np.array([[.3, 0., 0., -.1, .1]]),
                          csr_matrix([[-1., -1.], [0., 0.], [0., 0.],
                                      [0., 0.], [0., 0.]])),
        rms_constraints=[], temporal_constraints=[])
    result = constrained_operand_direction(
        predictor, np.array([1]), np.full(2, -.3), np.full(2, .3), seconds=10.)
    assert result["usable"], result["diagnostics"]
    assert predictor(result["step"]).min() >= -1e-8
    assert result["step"][1] >= .2-1e-8
    assert result["diagnostics"]["selectedRows"] == 2
    monkeypatch.setattr(
        "exercise_motion_pkg.coupled_solver_execution.conic_restoration_direction",
        lambda *args, **kwargs: dict(
            step=np.array([100., 100.]),
            diagnostics=dict(status="MaxTime", primalViolation=10.)))
    rejected = constrained_operand_direction(
        predictor, np.array([1]), np.full(2, -.3), np.full(2, .3), seconds=10.)
    assert not rejected["usable"]
    np.testing.assert_array_equal(rejected["step"], np.zeros(2))


def test_joint_source_restoration_contracts_source_instead_of_only_protecting_it(monkeypatch):
    from pathlib import Path
    import pytest
    from scipy.sparse import csr_matrix
    from exercise_motion_pkg.projected_trajectory_fit import (
        _AffineOperandPrediction, constrained_operand_direction)

    runtime = Path(__file__).parents[1] / ".scratch/v2053-astra-movement-plan/conic-deps"
    if runtime.is_dir():
        monkeypatch.syspath_prepend(str(runtime))
    pytest.importorskip("clarabel")
    # Physical restoration alone chooses +x. The source RMS needs -x.
    # y provides joint authority: common contraction must use it without
    # trading the source deficit for a better physical objective.
    predictor = _AffineOperandPrediction(
        np.array([-1., -1.]), csr_matrix([[1., 1.], [-1., 1.]]),
        norm_constraints=(np.array([], dtype=int), np.empty((0, 5)), csr_matrix((0, 2))),
        rms_constraints=[(np.array([2.]), csr_matrix([[1., -1.]]), 1., 1)],
        temporal_constraints=[])
    result = constrained_operand_direction(
        predictor, np.array([1]), np.array([-.5, 0.]), np.array([.5, .25]),
        seconds=10., restore_source=True)
    assert result["usable"], result["diagnostics"]
    np.testing.assert_allclose(predictor(result["step"]), [-.75, -.75], atol=1e-7)
    assert result["diagnostics"]["familyContraction"] == pytest.approx(.75, abs=1e-7)
    # The internal direction is not an admission: both absolute gates fail.
    assert np.all(predictor(result["step"]) < 0.)


def test_finite_step_detector_cuts_retain_nonlinear_nonregression(monkeypatch):
    from pathlib import Path
    import pytest
    from scipy.sparse import csr_matrix
    from exercise_motion_pkg.projected_trajectory_fit import (
        _AffineOperandPrediction, constrained_operand_direction)

    runtime = Path(__file__).parents[1] / ".scratch/v2053-astra-movement-plan/conic-deps"
    if runtime.is_dir():
        monkeypatch.syspath_prepend(str(runtime))
    pytest.importorskip("clarabel")

    class Detector:
        def vector(self):
            return np.zeros(2)

        def evaluate(self, values):
            x, y = values
            return np.array([[-.2+y-x*x]]), None

    predictor = _AffineOperandPrediction(
        np.array([-1., -.2]), csr_matrix([[1., 0.], [0., 1.]]),
        norm_constraints=(np.array([], dtype=int), np.empty((0, 5)), csr_matrix((0, 2))),
        rms_constraints=[], temporal_constraints=[
            (np.array([1]), Detector(), csr_matrix(np.eye(2)), np.ones(1))])
    result = constrained_operand_direction(
        predictor, np.array([], dtype=int), np.zeros(2), np.array([.5, .1]), seconds=10.)
    assert result["usable"], result["diagnostics"]
    assert len(result["diagnostics"]["finiteStepRefinements"]) > 1
    assert predictor(result["step"])[1] >= -.2-1e-10
    assert result["step"][0] > .3


def test_constraint_first_return_cannot_trade_physical_rows(monkeypatch):
    from time import monotonic
    from scipy.sparse import csr_matrix
    from exercise_motion_pkg.projected_trajectory_fit import full_coordinate_operand_restoration

    class Chart:
        count = 1
        limits = np.ones(1)

        def materialize(self, controls):
            return {"x": controls.item()}

    class Oracle:
        def __call__(self, payload):
            x = payload["x"]
            return (np.array([-1.+10*x, -x*x]),
                    (np.array([], dtype=int), np.empty((0, 5))), [])

        def restoration_operands(self):
            return []

    monkeypatch.setattr(
        "exercise_motion_pkg.projected_trajectory_fit.constrained_operand_direction",
        lambda *args, **kwargs: dict(usable=True, step=np.array([.01]),
                                    diagnostics=dict(status="controlled")))
    candidate, report = full_coordinate_operand_restoration(
        Chart(), Oracle(), np.zeros((1, 1)), deadline=monotonic()+10,
        max_iterations=1, constraint_first=True,
        initial_model=(np.array([-1., 0.]), csr_matrix([[10.], [0.]])))
    assert candidate == {"x": 0.}
    assert all(not row["physicalNonregression"] and not row["eligible"]
               for row in report["iterations"][0]["trials"])


def test_complete_native_derivatives_include_detector_inputs_and_authority():
    from dataclasses import replace
    from time import monotonic
    import pytest
    from exercise_motion_pkg.projected_trajectory_fit import (
        _native_probe_values, complete_native_derivatives)

    chart, oracle = _SpawnProbeChart(), _SpawnOperandOracle()
    state = np.array([[.1], [.2], [-.3]])

    def evaluate(value):
        return _native_probe_values(oracle, *oracle(chart.materialize(value)), True)

    baseline, signature = evaluate(state)
    derivatives = dict(complete_native_derivatives(
        chart, oracle, state, baseline, signature, deadline=monotonic()+30,
        workers=2, include_operands=True))
    assert set(derivatives) == set(range(state.size))
    for column in range(state.size):
        changed = state.copy()
        changed.flat[column] += 1e-4
        value, identity = evaluate(changed)
        assert identity == signature
        np.testing.assert_array_equal(
            derivatives[column].toarray().ravel(), (value-baseline)/1e-4)
    rows = oracle(chart.materialize(state))
    oracle.operand = replace(oracle.operand, fps=31.)
    with pytest.raises(ValueError, match="production rows"):
        _native_probe_values(oracle, *rows, True)
    # A clock change on a static trajectory preserves rows, but changes the
    # authority signature rather than being accepted as the same derivative.
    static_rows = oracle(chart.materialize(np.zeros_like(state)))
    _, first = _native_probe_values(oracle, *static_rows, True)
    oracle.operand = replace(oracle.operand, fps=31.)
    _, second = _native_probe_values(oracle, *static_rows, True)
    assert first != second


def test_native_inferred_contact_axes_preserve_authority_and_protected_keys(monkeypatch):
    from copy import deepcopy
    from exercise_motion_pkg.projected_trajectory_fit import NativeMaterialKeyTrajectory
    from exercise_motion_pkg.source_coupled_inference import _validate_foot_orientation_tracks

    seed = {"fixedRig": {
        "coordinates": np.zeros((4, 6)).tolist(),
        "contactFootTracks": {"version": 2, "left": {
            "directions": [[0., 0., 1.]] * 4, "sideAxes": [[1., 0., 0.]] * 4,
            "episodes": [{"regionRole": "forefoot", "mode": "stationary",
                          "anchorId": "inferred-qualified-stationary:left:1:2",
                          "startFrame": 1, "endFrame": 2,
                          "targetWorld": [1., 2., 3.]}]}}},
        "equipmentConstraints": {"sharedObject": {"poses": [
            {"translation": [0., 0., 0.], "quaternionXYZW": [0., 0., 0., 1.]}
            for _ in range(4)]}}}
    original = deepcopy(seed)
    monkeypatch.setattr(
        "exercise_motion_pkg.source_coupled_inference._publish_native_candidate_keys",
        lambda payload, rig, previous, current: None)
    chart = NativeMaterialKeyTrajectory(seed, None, inferred_contact_axes=True)
    controls = np.zeros((4, len(chart.limits)))
    assert chart.materialize(controls) == seed
    controls[:, -3] = .03
    result = chart.materialize(controls)
    before = seed["fixedRig"]["contactFootTracks"]
    after = result["fixedRig"]["contactFootTracks"]
    _validate_foot_orientation_tracks(before, after)
    assert after["left"]["directions"][1] != before["left"]["directions"][1]
    assert after["left"]["directions"][0] == before["left"]["directions"][0]
    assert after["left"]["directions"][3] == before["left"]["directions"][3]
    assert after["left"]["episodes"] == before["left"]["episodes"]
    assert seed == original


def test_complete_native_derivatives_spawn_preserves_global_operands():
    from time import monotonic
    from exercise_motion_pkg.projected_trajectory_fit import (
        _native_oracle_values, complete_native_derivatives)

    chart, oracle = _SpawnProbeChart(), _SpawnProbeOracle()
    state = np.array([[.1], [.2], [-.3]])

    def flatten(value):
        margins, norms, envelopes = oracle(chart.materialize(value))
        margins, _, vectors, envelopes, identity = _native_oracle_values(
            margins, norms, envelopes)
        return np.concatenate((margins, vectors.ravel(), envelopes[0][0])), identity

    baseline, identity = flatten(state)
    actual = dict(complete_native_derivatives(
        chart, oracle, state, baseline, identity, deadline=monotonic()+30, workers=2))
    assert set(actual) == set(range(state.size))
    for column in range(state.size):
        trial = state.copy()
        trial.flat[column] += 1e-4
        expected, _ = flatten(trial)
        np.testing.assert_array_equal(actual[column].toarray().ravel(),
                                      (expected-baseline)/1e-4)
    assert not list(complete_native_derivatives(
        chart, oracle, state, baseline, identity, deadline=monotonic()-1, workers=2))


def test_all_key_restoration_selects_best_actual_step_not_first_adequate(monkeypatch):
    from pathlib import Path
    from time import monotonic
    import pytest
    from exercise_motion_pkg.projected_trajectory_fit import all_key_native_restoration

    runtime = Path(__file__).parents[1] / ".scratch/v2053-astra-movement-plan/conic-deps"
    if runtime.is_dir():
        monkeypatch.syspath_prepend(str(runtime))
    pytest.importorskip("clarabel")

    class Chart:
        count = 1
        limits = np.ones(1)

        def materialize(self, controls):
            return {"x": controls.item()}

    monkeypatch.setattr(
        "exercise_motion_pkg.coupled_solver_execution.conic_restoration_direction",
        lambda *args, **kwargs: dict(step=np.array([.1]), diagnostics={}))
    options = dict(deadline=monotonic()+10, max_iterations=1,
                   norm_constraints=lambda: (np.array([], dtype=int), np.empty((0, 5))),
                   rms_constraints=lambda: [])
    candidate, report = all_key_native_restoration(
        Chart(), lambda p: [-1.+20*p["x"]-(500/3)*p["x"]**2], **options)
    assert candidate["x"] == .05
    trials = report["iterations"][0]["trials"]
    assert trials[0]["eligibleInternalStep"] and not trials[0]["acceptedInternalStep"]
    assert trials[1]["acceptedInternalStep"]
    with pytest.raises(ValueError, match="continuation"):
        all_key_native_restoration(Chart(), lambda p: [-1.], initial_state=[[2.]], **options)


def test_family_contraction_does_not_trade_sparse_timing_for_dense_contacts(monkeypatch):
    from pathlib import Path
    import pytest
    from scipy.sparse import csr_matrix
    from exercise_motion_pkg.coupled_solver_execution import conic_restoration_direction

    runtime = Path(__file__).parents[1] / ".scratch/v2053-astra-movement-plan/conic-deps"
    if runtime.is_dir():
        monkeypatch.syspath_prepend(str(runtime))
    pytest.importorskip("clarabel")
    # Ten contacts favor +x; one equally failing timing row favors -x.
    # A second coordinate improves both, so a joint direction exists.
    margins = np.r_[-np.ones(11), 0.]
    jacobian = csr_matrix(np.c_[np.r_[np.ones(10), -1., 0.], np.r_[np.ones(11), 0.]])
    result = conic_restoration_direction(
        margins, jacobian, np.zeros(12, dtype=bool), np.arange(12),
        np.array([], dtype=int), np.empty((0, 5)), csr_matrix((0, 2)),
        np.array([-.5, 0.]), np.array([.5, .25]),
        restoration_rows=np.arange(12),
        restoration_groups=[np.arange(10), np.array([10]), np.array([11])])
    assert result["diagnostics"]["status"] in ("Solved", "AlmostSolved")
    assert abs(result["step"][0]) < 1e-6
    assert result["step"][1] == pytest.approx(.25, abs=1e-6)
    assert result["diagnostics"]["familyContraction"] == pytest.approx(.75, abs=1e-6)


def test_all_key_family_filter_rejects_nonlinear_timing_regression(monkeypatch):
    from pathlib import Path
    from time import monotonic
    import pytest
    from exercise_motion_pkg.projected_trajectory_fit import all_key_native_restoration

    runtime = Path(__file__).parents[1] / ".scratch/v2053-astra-movement-plan/conic-deps"
    if runtime.is_dir():
        monkeypatch.syspath_prepend(str(runtime))
    pytest.importorskip("clarabel")

    class Chart:
        count = 1
        limits = np.ones(1)

        def materialize(self, controls):
            return {"x": controls.item()}

    monkeypatch.setattr(
        "exercise_motion_pkg.coupled_solver_execution.conic_restoration_direction",
        lambda *args, **kwargs: dict(step=np.array([.1]), diagnostics={}))
    candidate, report = all_key_native_restoration(
        Chart(), lambda p: np.r_[np.full(10, -1.+p["x"]), -1.-p["x"]**2],
        deadline=monotonic()+10, max_iterations=1,
        norm_constraints=lambda: (np.array([], dtype=int), np.empty((0, 5))),
        rms_constraints=lambda: [],
        family_groups=lambda: [np.arange(10), np.array([10])])
    assert candidate["x"] == 0.
    assert not report["sampledFeasible"]
    assert all(t["regressedFamilyIndices"] == [1]
               and not t["acceptedInternalStep"]
               for t in report["iterations"][0]["trials"])


class _SimultaneousSpawnChart:
    count = 8
    limits = np.ones(3)

    def materialize(self, controls):
        return {"body_support_object": controls.tolist()}


class _SimultaneousSpawnOracle:
    def __call__(self, payload):
        x = np.asarray(payload["body_support_object"])
        rows = np.r_[.002 - abs(x[:, 0] * x[:, 1] - x[:, 2]),
                     x[:, 0] - .2, x[:, 1] - .2, x[:, 2] - .05]
        return rows, (np.array([], dtype=int), np.empty((0, 5))), []

    def row_identity(self):
        return True, True, ((2, 0., "physical", 8), (0, 0., "source", 24))

    def restoration_operands(self):
        return []


def test_simultaneous_collocation_uses_nonlinear_whole_cycle_oracle():
    from time import monotonic
    from exercise_motion_pkg.projected_trajectory_fit import simultaneous_native_collocation

    Chart, Oracle = _SimultaneousSpawnChart, _SimultaneousSpawnOracle
    candidate, report = simultaneous_native_collocation(
        Chart(), Oracle(), knot_count=4, deadline=monotonic()+60,
        max_evaluations=30, derivative_workers=2)
    assert np.min(Oracle()(candidate)[0]) > -1e-5
    assert report["variables"] == 12
    assert report["nativeKeyCount"] == 8
    assert report["finalEnergy"] < report["initialEnergy"] * 1e-6
    assert report["admitted"] is False
    assert all(r["completedColumns"] == 12 for r in report["jacobians"])
    assert report["oracleCallsTotal"] > report["calls"]


def test_simultaneous_collocation_deadline_does_not_publish_derivative_probe(monkeypatch):
    import time
    from exercise_motion_pkg.projected_trajectory_fit import simultaneous_native_collocation

    class Chart:
        count = 2
        limits = np.ones(2)

        def materialize(self, controls):
            return {"x": controls.tolist()}

    class Oracle:
        calls = 0

        def __call__(self, payload):
            self.calls += 1
            return np.asarray(payload["x"]).ravel() - .2, None, None

        def row_identity(self):
            return True, True, ((2, 0., "physical", 4),)

    oracle = Oracle()
    # Allow one improving finite-difference probe, then expire before the
    # complete derivative / first actual nonlinear trial.
    monkeypatch.setattr(time, "monotonic", lambda: float(oracle.calls))
    candidate, report = simultaneous_native_collocation(
        Chart(), oracle, knot_count=2, deadline=4.)
    np.testing.assert_array_equal(candidate["x"], np.zeros((2, 2)))
    assert report["message"].startswith("deadline")
    assert len(report["history"]) == 1
    assert not report["admitted"]


def test_native_family_retention_rejects_lower_energy_source_trade():
    from exercise_motion_pkg.projected_trajectory_fit import native_family_retention

    identity = (True, True, ((2, 0., "physical", 2),
                            (0, 0., "conditioned_source_target", 2)))
    baseline = np.array([-1., 0., -1., -.1])
    proposed = np.array([-.2, 0., -.2, -.2])
    assert proposed @ proposed < baseline @ baseline
    accepted, reasons = native_family_retention(baseline, proposed, identity)
    assert not accepted
    assert reasons == [(0, 0., "conditioned_source_target")]
    proposed[-1] = -.05
    assert native_family_retention(baseline, proposed, identity)[0]
    proposed[1] = -.01
    assert not native_family_retention(baseline, proposed, identity)[0]


class _ConstraintFirstChart:
    count = 4
    limits = np.array([2.])

    def materialize(self, controls):
        return {"x": controls[:, 0].tolist()}


class _ConstraintFirstOracle:
    def __call__(self, payload):
        x = np.asarray(payload["x"])
        return np.r_[x - .1, .2 - x], (
            np.array([], dtype=int), np.empty((0, 5))), []

    def restoration_operands(self):
        return []


def test_constraint_first_collocation_preserves_passing_row_tangent(monkeypatch):
    from time import monotonic
    from exercise_motion_pkg import projected_trajectory_fit as fit
    captured = {}

    def direction(predict, protected, lower, upper, **kwargs):
        # The passing upper bound has a nonzero signed derivative, unlike
        # the historical clipped residual. Probe through the real adapter.
        captured["derivative"] = predict.derivative.toarray()
        return dict(step=np.zeros_like(lower), usable=False,
                    diagnostics={"status": "test_stop"})

    monkeypatch.setattr(fit, "constrained_operand_direction", direction)
    candidate, report = fit.simultaneous_native_collocation(
        _ConstraintFirstChart(), _ConstraintFirstOracle(), knot_count=2, deadline=monotonic()+10,
        max_evaluations=1, constraint_first=True)
    np.testing.assert_allclose(captured["derivative"][:4],
                               2 * fit.periodic_cardinal_controls(4, 2))
    np.testing.assert_allclose(captured["derivative"][4:8],
                               -2 * fit.periodic_cardinal_controls(4, 2))
    assert candidate["x"] == [0.] * 4
    assert not report["admitted"] and not report["sampledFeasible"]
