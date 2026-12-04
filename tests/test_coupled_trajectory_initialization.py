from time import monotonic

import numpy as np
from scipy.sparse import csr_matrix

from exercise_motion_pkg.coupled_trajectory_initialization import (
    ProductionTrajectory, _bounded_feasibility, _local_sparsity, _sample_playback_domain,
)


def test_episode_comparison_requires_current_source_camera_binding(monkeypatch):
    from types import SimpleNamespace
    import pytest
    from exercise_motion_pkg import pose_fidelity
    from exercise_motion_pkg.coupled_trajectory_initialization import EpisodeSourceComparison

    problem = SimpleNamespace(count=2, observations={"sourceTimesSec": [0., 1.]},
                              rig=SimpleNamespace(names=["pelvis"]))
    source = {"sourceVideoSha256": "same-video", "frames": []}
    payload = {
        "frames": [{"sourceTimeSec": 0.}, {"sourceTimeSec": 1.}],
        "fixedRig": {"jointNames": ["pelvis"]},
        "sourcePoseCameraReference": {"sourcePose": source},
    }
    monkeypatch.setattr(pose_fidelity, "materialized_camera_placement_transform",
                        lambda source, payload: {
                            "available": False,
                            "reason": "source_timeline_mapping_or_pose_identity_mismatch"})
    with pytest.raises(ValueError, match="pose_identity_mismatch"):
        EpisodeSourceComparison(problem, payload, source_pose=source)
    assert "sourcePoseReference" not in payload


def test_episode_comparison_does_not_score_unreachable_diagnostic_pose(monkeypatch):
    from exercise_motion_pkg import bake_and_rank, rig_playback
    from exercise_motion_pkg.coupled_trajectory_initialization import EpisodeSourceComparison

    comparison = EpisodeSourceComparison.__new__(EpisodeSourceComparison)
    candidate = {"frames": [{"joints": {"pelvis": [0., 0., 0.]}}]}
    comparison.materialize = lambda value, state: candidate
    seen = []

    def reject(payload, *, subdivisions):
        assert payload == candidate and payload is not candidate
        assert subdivisions == 64
        seen.append(payload)
        return {"passed": False, "reason": "contact_foot_ik_unreachable"}

    def forbidden(*args, **kwargs):
        raise AssertionError("diagnostic geometry is not source-comparison evidence")

    monkeypatch.setattr(rig_playback, "validate_rig_playback", reject)
    monkeypatch.setattr(bake_and_rank, "materialized_source_pose_fidelity_metrics", forbidden)
    np.testing.assert_array_equal(comparison(None, None), np.full(5, -1.))
    assert len(seen) == 1
    assert comparison.last_report["source"] is None
    assert not comparison.last_report["passed"]


def test_episode_comparison_rejects_pose_independent_missing_grip_authority(monkeypatch):
    from types import SimpleNamespace
    import pytest
    from exercise_motion_pkg import pose_fidelity
    from exercise_motion_pkg.coupled_trajectory_initialization import EpisodeSourceComparison
    from exercise_motion_pkg.equipment_constraints import validate_grip

    names = ["left_hand", "right_hand"]
    equipment = {"handRelationship": "rigid_pair"}
    for points in (np.zeros((2, 2, 3)), np.arange(12.).reshape(2, 2, 3)):
        assert not validate_grip(points, names, equipment)["passed"]
    source = {"sourceVideoSha256": "same-video", "frames": []}
    payload = {"frames": [{"sourceTimeSec": 0.}, {"sourceTimeSec": 1.}],
               "fixedRig": {"jointNames": names},
               "sourcePoseCameraReference": {"sourcePose": source},
               "equipmentConstraints": equipment}
    owner = SimpleNamespace(count=2, rig=SimpleNamespace(names=names),
                            observations={"sourceTimesSec": [0., 1.]})
    monkeypatch.setattr(pose_fidelity, "materialized_camera_placement_transform",
                        lambda *args: {"available": True})
    with pytest.raises(ValueError, match="grip constraint"):
        EpisodeSourceComparison(owner, payload, source_pose=source)
    assert equipment == {"handRelationship": "rigid_pair"}


def test_serialized_episode_contract_rejects_unsupported_shifted_playback(monkeypatch):
    import pytest
    from types import SimpleNamespace
    from exercise_motion_pkg import rig_playback
    from exercise_motion_pkg.coupled_trajectory_initialization import EpisodeSourceComparison

    comparison = EpisodeSourceComparison.__new__(EpisodeSourceComparison)
    comparison.problem = SimpleNamespace(cyclic=False)
    candidate = {"frames": [{"joints": {"pelvis": [0., 0., 0.]}}]}
    clocks = []

    def replay(payload, *, subdivisions, sample_offset, **kwargs):
        assert payload == candidate and payload is not candidate
        clocks.append((subdivisions, sample_offset))
        if sample_offset:
            return {"passed": False, "reason": "material_phase_wear_playback_unsupported",
                    "admissionChecks": {"physical": True}}
        return {"passed": True, "seamContinuous": True, "admissionChecks": {"physical": True}}

    monkeypatch.setattr(rig_playback, "validate_rig_playback", replay)
    with pytest.raises(ValueError, match="holdout playback unavailable"):
        comparison.serialized_contract(candidate)
    assert clocks == [(64, 0.), (127, .5)]


def test_restoration_distinguishes_bounded_failure_from_infeasibility():
    value, report = _bounded_feasibility(
        np.zeros(2), np.ones(2), lambda x: np.array([x[0] - 2., x[1] + .1]),
        csr_matrix(np.eye(2)), deadline=monotonic()+10.)
    assert not report["feasible"]
    assert report["status"] == "bounded_solver_failure"
    assert not report["infeasibilityProven"]
    assert value[0] <= 1.
    assert report["minimumScaledMargin"] <= -1.


def test_restoration_admits_only_all_hard_constraints():
    value, report = _bounded_feasibility(
        np.zeros(2), np.ones(2),
        lambda x: np.array([x[0]-.2, .4-x[0], x[1]-.3]),
        csr_matrix([[1, 0], [1, 0], [0, 1]]), deadline=monotonic()+10.)
    assert report["feasible"]
    assert .2-1e-8 <= value[0] <= .4+1e-8
    assert value[1] >= .3-1e-8


def test_trajectory_sparsity_retains_wrap_tangents():
    pattern = _local_sparsity(9, 4, 3, 2).toarray()
    assert pattern.shape == (108, 18)
    assert pattern[:12, -4:].all()
    assert pattern[:12, :6].all()
    assert not pattern[:12, 6:14].any()


def test_unreachable_playback_probe_is_never_an_admissible_fk_fallback(monkeypatch):
    from exercise_motion_pkg import rig_playback
    from exercise_motion_pkg.contact_interpolation import ContactFootIKUnreachable

    def sample(payload, cursors, **kwargs):
        if "contactFootTracks" in payload and 1.5 in cursors:
            if kwargs.get("_contact_reach_out") is not None:
                kwargs["_contact_reach_out"]["partial"] = True
            index = np.flatnonzero(cursors == 1.5)
            distance = np.ones(len(cursors))
            distance[index] = 1.1
            raise ContactFootIKUnreachable(
                "left", index, np.zeros((len(cursors), 3)),
                np.zeros((len(cursors), 3)), np.zeros(len(cursors)),
                np.ones(len(cursors)), distance).bind_sampling_context(
                    np.arange(len(cursors)), cursors)
        amount = 2. if "contactFootTracks" in payload else 0.
        return (np.full((len(cursors), 1, 3), amount),
                {"left": np.ones((len(cursors), 3))})

    monkeypatch.setattr(rig_playback, "sample_rig", sample)
    contact_reach = {}
    points, _, margins = _sample_playback_domain(
        {"contactFootTracks": {}}, np.array([0., 1.5, 2.]), cyclic=False,
        contact_reach_out=contact_reach)
    assert not contact_reach  # An incomplete first-side measurement is unusable.
    np.testing.assert_array_equal(points[[0, 2]], 2.)
    np.testing.assert_array_equal(points[1], 0.)
    assert margins[1] < -.099
    assert np.min(margins) < 0.  # Raw diagnostic geometry cannot authorize playback.


def test_material_rotation_variables_persist_through_release():
    from test_joint_plant_initialization import _stance
    from exercise_motion_pkg.controlled_motion import FixedRig

    names, source = _stance(5)
    rig = FixedRig(source, names)
    baseline = rig.initial.copy()
    pins = np.zeros(source.shape[:2], dtype=bool)
    pins[[0, 2, 4], names.index("left_foot")] = True
    problem = ProductionTrajectory(
        rig, baseline, [{"sourceHingeContext": (None, None, source)}],
        pins, source, project=lambda q, tracks: q, tracks={}, geometry=None,
        scale=1., floor_y=0., cyclic=False, height_episodes=None)
    change = np.zeros((5, problem.width))
    # Identical local material rotation variables exist on all five keys;
    # neither episode ownership nor release alters the coordinates' meaning.
    foot_index = problem.joints.index(names.index("left_foot"))
    change[:, 3+3*foot_index] = .2
    q = problem.coordinates(change.ravel())
    from scipy.spatial.transform import Rotation
    slot = rig.slots[names.index("left_foot")]
    relative = (Rotation.from_rotvec(q[:, slot:slot+3])
                * Rotation.from_rotvec(baseline[:, slot:slot+3]).inv()).as_rotvec()
    np.testing.assert_allclose(relative, np.tile([.2, 0., 0.], (5, 1)), atol=1e-12)
    np.testing.assert_array_equal(baseline, rig.initial)
    np.testing.assert_array_equal(problem.pins, pins)


def test_source_admission_without_material_regions_owns_whole_body():
    from test_joint_plant_initialization import _stance
    from exercise_motion_pkg.controlled_motion import FixedRig
    from exercise_motion_pkg.coupled_trajectory_initialization import FullBodyWorldCoordinates

    names, source = _stance(5)
    rig = FixedRig(source, names)
    context = {"reference": source.copy(), "anatomyReference": source.copy(),
               "directionAuthority": np.ones(source.shape[:2], bool)}
    observations = {"sourceTimesSec": np.arange(5)/30.,
                    "admissionContext": context, "admissionJointNames": names}
    problem = ProductionTrajectory(
        rig, rig.initial, [], np.zeros(source.shape[:2], bool), source,
        project=lambda q, tracks: q, tracks={}, geometry=None, scale=1.,
        floor_y=0., cyclic=False, height_episodes=None, source_observations=observations)
    assert set(problem.joints) == set(rig.active)
    assert problem.regions == []
    initial = np.zeros(problem.pose_size)
    chart = FullBodyWorldCoordinates(problem, initial)
    np.testing.assert_array_equal(
        chart.expand(np.r_[chart.initial.ravel(), chart.tail]), initial)
    np.testing.assert_array_equal(problem.coordinates(initial), rig.initial)
    context["reference"][:] = 99.
    observations["sourceTimesSec"][:] = -1.
    np.testing.assert_array_equal(problem.admission_context["reference"], source)
    np.testing.assert_array_equal(problem.observations["sourceTimesSec"], np.arange(5)/30.)


def test_hybrid_anchor_placement_never_rewrites_observed_target_or_plane():
    from copy import deepcopy
    from test_joint_plant_initialization import _stance
    from exercise_motion_pkg.controlled_motion import FixedRig

    names, source = _stance(5)
    rig = FixedRig(source, names)
    inferred = {"anchorId": "inferred-qualified-stationary:left:0:4",
                "mode": "stationary", "surfaceNormal": [0., 1., 0.],
                "planeOffsetMeters": 0., "targetWorld": [1., .02, 2.]}
    observed = {**inferred, "anchorId": "observed:left:0:4"}
    explicit = {**inferred, "anchorId": "inferred-legacy-name",
                "worldXyzObserved": True}
    tracks = {"left": {"episodes": [inferred, observed, explicit]}}
    original = deepcopy(tracks)
    problem = ProductionTrajectory(
        rig, rig.initial, [{"sourceHingeContext": (None, None, source)}],
        np.zeros(source.shape[:2], bool), source, project=lambda q, tracks: q,
        tracks=tracks, geometry=None, scale=1., floor_y=0., cyclic=False,
        height_episodes=None)
    assert len(problem.anchor_groups) == 1
    value = np.r_[np.zeros(problem.pose_size), .03, -.01]
    changed = problem.contact_tracks(value)["left"]["episodes"]
    assert changed[0]["targetWorld"][1] == 0.
    assert changed[0]["targetWorld"] != inferred["targetWorld"]
    assert changed[0]["planeOffsetMeters"] == inferred["planeOffsetMeters"]
    assert changed[1] == observed
    assert changed[2] == explicit
    assert tracks == original


def _episode_owner():
    from test_continuous_contact_transition import _fixture_rig
    from test_full_body_world_coordinates import owner_from_payload

    problem = owner_from_payload(_fixture_rig())
    problem.observations["sourceTimesSec"] = np.arange(problem.count)/30.
    # The fixture's original material identities/geometry remain unchanged.
    initial = np.zeros(problem.pose_size + 2*len(problem.anchor_groups))
    return problem, initial


def test_material_phase_exact_seed_and_serialized_ownership_transition():
    import json
    from types import SimpleNamespace
    from test_continuous_contact_transition import _fixture_rig
    from test_full_body_world_coordinates import owner_from_payload
    from exercise_motion_pkg.rig_playback import decode_rig, sample_rig

    rig = _fixture_rig()
    problem = owner_from_payload(rig)
    problem.cyclic = False
    clock = 12. + np.arange(problem.count) / problem.fps
    problem.observations["sourceTimesSec"] = clock.copy()
    payload = {
        "fixedRig": rig, "loop": {"enabled": False},
        "sourcePoseCameraReference": {"sourcePose": {"sourceVideoSha256": "a" * 64}},
        "frames": [{"sourceFrameIndex": i+360, "sourceTimeSec": float(t)}
                   for i, t in enumerate(clock)],
    }
    comparison = SimpleNamespace(problem=problem, payload=payload, clock=clock)
    chart = problem.material_phase(comparison, [0, 39, 40, problem.count-1])
    assert chart.materialize(chart.initial) == payload
    controls = chart.initial.copy()
    right_shoe = chart.material_joints.index(rig["jointNames"].index("right_foot"))
    controls[:, 3+3*right_shoe:6+3*right_shoe] = [0., .001, 0.]
    candidate = json.loads(json.dumps(chart.materialize(controls, close_contacts=True),
                                    allow_nan=False))
    assert candidate["loop"] == payload["loop"]
    assert [f["sourceTimeSec"] for f in candidate["frames"]] == list(clock)
    out = candidate["fixedRig"]
    assert out["contactFootTracks"]["projectionMode"] == "continuous"
    assert "projectionMode" not in rig["contactFootTracks"]
    for side in ("left", "right"):
        assert out["contactFootTracks"][side]["episodes"] == rig["contactFootTracks"][side]["episodes"]
    cuts = np.r_[39., 39.+1/64, 39.5, 40.-1/64, 40.]
    points, axes = sample_rig(out, cuts, return_side_axes=True)
    keys = decode_rig(out, out["coordinates"])
    np.testing.assert_allclose(points[[0, -1]], keys[[39, 40]], atol=1e-10)
    assert np.max(np.linalg.norm(np.diff(axes["right"], axis=0), axis=1)) < .1
    np.testing.assert_allclose(sample_rig(out, [-.25, problem.count]),
                               sample_rig(out, [0., problem.count-1.]))
    phase = json.loads(json.dumps(chart.materialize(controls, serialize_phase=True),
                                 allow_nan=False))
    from exercise_motion_pkg.material_phase_playback import validate_source_binding
    validate_source_binding(phase)
    assert not phase["accepted"] and not phase["promotable"]
    phase_rig = phase["fixedRig"]
    np.testing.assert_allclose(
        sample_rig(phase_rig, cuts[[0, -1]]),
        decode_rig(phase_rig, phase_rig["coordinates"])[[39, 40]], atol=1e-10)

    whole_body = problem.material_phase(comparison, [0, 39, 40, problem.count-1], whole_body=True)
    knee = rig["jointNames"].index("right_knee")
    assert knee not in chart.material_joints
    slot = whole_body.material_joints.index(knee)
    body_controls = whole_body.initial.copy()
    body_controls[1:3, 3+3*slot:6+3*slot] = [0., 0., .02]
    changed = whole_body.materialize(body_controls, serialize_phase=True)["fixedRig"]
    seed = whole_body.materialize(whole_body.initial, serialize_phase=True)["fixedRig"]
    ankle = rig["jointNames"].index("right_ankle")
    assert np.linalg.norm(sample_rig(changed, [39.5])[0, ankle]
                          - sample_rig(seed, [39.5])[0, ankle]) > .001
    assert changed["contactFootTracks"]["right"]["episodes"] == seed["contactFootTracks"]["right"]["episodes"]

    problem.cyclic = True
    periodic = problem.material_phase(comparison, [0, 39, 40, problem.count-1])
    end = clock[-1] + 1. / problem.fps
    for derivative in range(3):
        np.testing.assert_allclose(periodic.basis(clock[0], nu=derivative),
                                   periodic.basis(end, nu=derivative), atol=1e-10)
    assert not np.array_equal(periodic.key_basis[0], periodic.key_basis[-1])


def test_material_phase_keeps_source_hash_mismatch_fatal():
    import pytest
    from types import SimpleNamespace
    from exercise_motion_pkg.coupled_trajectory_initialization import EpisodeSourceComparison

    payload = {"sourcePoseCameraReference": {"sourcePose": {"sourceVideoSha256": "a"*64}}}
    with pytest.raises(ValueError, match="matching source and camera identity"):
        EpisodeSourceComparison(SimpleNamespace(), payload,
                                source_pose={"sourceVideoSha256": "b"*64})


def test_material_phase_closes_wrist_proxy_on_serialized_object_clock():
    from types import SimpleNamespace
    from test_continuous_contact_transition import _fixture_rig
    from test_full_body_world_coordinates import owner_from_payload
    from exercise_motion_pkg.equipment_constraints import sample_shared_object_contacts
    from exercise_motion_pkg.rig_playback import decode_rig, sample_rig

    rig = _fixture_rig()
    rig.pop("contactFootTracks")
    rig["coordinates"] = [rig["coordinates"][0] for _ in rig["coordinates"]]
    problem = owner_from_payload(rig)
    problem.cyclic = False
    clock = np.arange(problem.count) / problem.fps
    problem.observations["sourceTimesSec"] = clock.copy()
    points = decode_rig(rig, rig["coordinates"])
    names = rig["jointNames"]
    wrists = ["left_wrist", "right_wrist"]
    a, b = [points[:, names.index(name)] for name in wrists]
    center = (a + b) / 2
    offset = np.array([.008, 0., 0.])
    shared = {
        "geometryProvenance": "inferred", "inferenceBasis": "synthetic wrist proxy",
        "attachmentToleranceMeters": .005,
        "localContacts": dict(zip(wrists, [(a[0]-center[0]).tolist(), (b[0]-center[0]).tolist()])),
        "poses": [{"translation": (center[0]+offset).tolist(),
                   "quaternionXYZW": [0., 0., 0., 1.]} for _ in clock],
    }
    payload = {
        "fixedRig": rig, "loop": {"enabled": False},
        "frames": [{"sourceFrameIndex": i, "sourceTimeSec": t}
                   for i, t in enumerate(clock)],
        "equipmentConstraints": {"sharedObject": shared},
    }
    chart = problem.material_phase(SimpleNamespace(problem=problem, payload=payload, clock=clock),
                                  [0, problem.count-1])
    controls = chart.initial.copy()
    controls[:, -6] = -.001
    candidate = chart.materialize(controls, close_contacts=True)
    cuts = np.arange(0., problem.count-1, .125)
    solved = sample_rig(candidate["fixedRig"], cuts)
    obj = candidate["equipmentConstraints"]["sharedObject"]
    assert obj["localContacts"] == shared["localContacts"]
    assert obj["poses"][0]["translation"][0] == shared["poses"][0]["translation"][0] - .001
    for name, target in sample_shared_object_contacts(obj, cuts).items():
        assert np.max(np.linalg.norm(solved[:, names.index(name)]-target, axis=1)) <= .005


def test_episode_world_chart_preserves_clock_identity_and_bilateral_arm_freedoms():
    from copy import deepcopy
    from exercise_motion_pkg.coupled_trajectory_initialization import EpisodeWorldCoordinates

    problem, initial = _episode_owner()
    tracks = deepcopy(problem.tracks)
    times = np.arange(problem.count, dtype=float)**1.1 / 30.
    problem.observations["sourceTimesSec"] = times.copy()
    chart = EpisodeWorldCoordinates(problem, initial, times)
    np.testing.assert_array_equal(chart.expand(np.zeros(chart.size)), initial)
    np.testing.assert_array_equal(chart.source_times, times)
    np.testing.assert_array_equal(chart.basis[[0, -1]], 0.)
    for name in ("left_foot", "right_foot", "left_elbow", "right_elbow"):
        controls = np.zeros(chart.shape)
        column = chart.world.columns[problem.rig.names.index(name)]
        controls[0, column.start] = .002
        changed = chart.expand(controls.ravel())
        assert np.any(changed != initial)
        np.testing.assert_array_equal(changed[problem.pose_size:], initial[problem.pose_size:])
    assert problem.tracks == tracks


def test_episode_solver_bounds_every_probe_and_keeps_complete_contract(monkeypatch):
    from exercise_motion_pkg.coupled_trajectory_initialization import solve_episode_trajectory

    problem, initial = _episode_owner()
    observed = []
    def evaluate(value, subdivisions):
        observed.append(subdivisions)
        return (np.array([[value[0] + 1.]]),)
    monkeypatch.setattr(problem, "evaluate", evaluate)
    monkeypatch.setattr(problem, "joint_residual", lambda value, subdivisions: np.zeros((1, 1)))
    checkpoints = []
    value, report = solve_episode_trajectory(
        problem, initial, np.ones_like(initial),
        np.arange(problem.count)/30.,
        complete_contract=lambda value, state: np.array([-.25]),
        deadline=monotonic()+10., max_evaluations=3,
        checkpoint=lambda value, receipt: checkpoints.append(value))
    assert observed == [64]*3
    assert report["evaluations"] == 3
    assert not report["contractFeasible"]
    assert not report["admitted"]
    assert report["remainingNegativeRows"] == 1
    assert checkpoints
    np.testing.assert_array_equal(value, initial)


def test_episode_chart_rejects_retimed_or_nonfinite_clock():
    import pytest
    from exercise_motion_pkg.coupled_trajectory_initialization import EpisodeWorldCoordinates

    problem, initial = _episode_owner()
    for times in (np.zeros(problem.count), np.full(problem.count, np.nan),
                  np.arange(problem.count)/31.):
        with pytest.raises(ValueError, match="source clock"):
            EpisodeWorldCoordinates(problem, initial, times)


def test_real_episode_trf_rejects_displaced_failure(monkeypatch):
    from exercise_motion_pkg.coupled_trajectory_initialization import solve_episode_trajectory

    problem, initial = _episode_owner()
    problem.tracks = {"left": {"episodes": [{"startFrame": 0, "endFrame": problem.count - 1}]}}
    monkeypatch.setattr(problem, "evaluate", lambda value, subdivisions: (np.ones((1, 1)),))
    monkeypatch.setattr(problem, "joint_residual", lambda value, subdivisions: np.zeros(1))

    def contract(value, state):
        rise = value[(problem.count // 2) * problem.width + 1]
        return {("floor", 0): rise - .8, ("floor", 1): .125 - rise}

    value, report = solve_episode_trajectory(
        problem, initial, np.ones_like(initial), problem.observations["sourceTimesSec"],
        complete_contract=contract, deadline=monotonic()+15.,
        modes=1, max_evaluations=900)
    rows = contract(value, None)
    assert report["rejectedRowRegressions"] > 0, report
    assert -.8 < rows["floor", 0] < 0.
    assert rows["floor", 1] >= 0.
    assert not report["admitted"]


def test_split_trf_retains_exact_accepted_trial_before_interrupted_jacobian(monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace

    import exercise_motion_pkg.coupled_trajectory_initialization as owner

    chart = SimpleNamespace(
        basis=np.ones((1, 1)), shape=(1, 1), size=2, identities=(),
        anchor_controls=0, texture_controls=1, texture_start=1, coupled_controls=2,
        expand=lambda value: value.copy(),
    )
    problem = SimpleNamespace(
        pose_size=1, count=1, width=1, regions=[], units=[],
        hard_margin_difference_replay=nullcontext, _region_geometry=lambda _: [],
        _region_sampling_payload={}, evaluate=lambda value, density: (np.ones((1, 1)),),
        joint_residual=lambda value, density: np.zeros(1),
    )

    class Comparison:
        def initialize_region_correspondence(self, value, *args, **kwargs):
            return value, 0

        def materialize(self, value, state):
            return value.tolist()

        def serialized_contract(self, value, **kwargs):
            return {("nominal",): value[0] - .2, ("holdout",): self.limit - value[0]}

        def episode_contract(self, value, state):
            rows = self.serialized_contract(value)
            if value[0] > .1 and self.expire_on_trial:
                self.now = 11.
            return rows

    comparison = Comparison()
    comparison.problem = problem
    monkeypatch.setattr(owner, "EpisodeWorldCoordinates", lambda *args, **kwargs: chart)
    monkeypatch.setattr("exercise_motion_pkg.rig_playback._native_sampling_rig", lambda _: {})
    monkeypatch.setattr(owner, "monotonic", lambda: comparison.now)

    for limit, expire in ((.5, True), (.125, False)):
        comparison.limit, comparison.expire_on_trial, comparison.now = limit, expire, 0.
        value, report = owner.solve_episode_trajectory(
            problem, np.zeros(2), np.ones(2), [0.],
            complete_contract=comparison.episode_contract, deadline=10.,
            max_evaluations=5, preflight_jacobian_budget=True,
            serialized_comparison=comparison,
        )
        assert report["completedCoupledJacobianProbes"] == 2
        assert report["uncachedSolverTrials"] == 1
        assert not report["admitted"]
        if expire:
            assert report["stopReason"] == "deadline"
            assert report["acceptedIterateReplays"] == 1
            assert value[0] > .1
        else:
            assert report["rejectedRowRegressions"] == 1
            assert report["acceptedIterateReplays"] == 0
            np.testing.assert_array_equal(value, np.zeros(2))


def test_episode_contract_rejects_replaced_row_at_same_length(monkeypatch):
    import pytest
    from exercise_motion_pkg.coupled_trajectory_initialization import solve_episode_trajectory

    problem, initial = _episode_owner()
    monkeypatch.setattr(problem, "evaluate", lambda value, subdivisions: (np.ones((1, 1)),))
    monkeypatch.setattr(problem, "joint_residual", lambda value, subdivisions: np.zeros(1))
    labels = iter(("before", "after"))
    with pytest.raises(ValueError, match="changed row identities"):
        solve_episode_trajectory(
            problem, initial, np.ones_like(initial), problem.observations["sourceTimesSec"],
            complete_contract=lambda value, state: {next(labels): -1.},
            deadline=monotonic()+10., modes=1, max_evaluations=3)


def test_episode_solver_rejects_empty_contract_before_checkpoint(monkeypatch):
    import pytest
    from exercise_motion_pkg.coupled_trajectory_initialization import solve_episode_trajectory

    problem, initial = _episode_owner()
    monkeypatch.setattr(problem, "evaluate", lambda value, subdivisions: (np.ones((1, 1)),))
    checkpoints = []
    with pytest.raises(ValueError, match="must supply admission rows"):
        solve_episode_trajectory(
            problem, initial, np.ones_like(initial),
            problem.observations["sourceTimesSec"],
            complete_contract=lambda value, state: [],
            deadline=monotonic()+10., max_evaluations=1,
            checkpoint=lambda *args: checkpoints.append(args))
    assert not checkpoints


def test_episode_solver_rejects_nonfinite_initial_before_callback():
    import pytest
    from exercise_motion_pkg.coupled_trajectory_initialization import solve_episode_trajectory

    problem, initial = _episode_owner()
    initial[0] = np.nan
    calls = []
    with pytest.raises(ValueError, match="finite positive bounds"):
        solve_episode_trajectory(
            problem, initial, np.ones_like(initial),
            problem.observations["sourceTimesSec"],
            complete_contract=lambda *args: calls.append(args),
            deadline=monotonic()+10., max_evaluations=1)
    assert not calls


def test_real_playback_failed_batches_preserve_valid_samples_without_retry(monkeypatch):
    from exercise_motion_pkg import rig_playback
    from exercise_motion_pkg.contact_interpolation import ContactFootIKUnreachable
    from test_continuous_contact_transition import _fixture_rig

    payload = _fixture_rig()
    # Disjoint support damage exposes both sides as batches are reduced. No
    # mocked geometry or surrogate consumer decides which samples can play.
    for side, index in (("left", 0), ("right", 3)):
        episode = payload["contactFootTracks"][side]["episodes"][index]
        episode["targetWorld"][1] -= 1.
        episode["planeOffsetMeters"] -= 1.
    cursors = np.r_[0., np.arange(.5, len(payload["coordinates"]), 3.)]
    consumer = rig_playback.sample_rig
    expected, rejected = {}, set()
    for index, cursor in enumerate(cursors):
        try:
            expected[index] = consumer(
                payload, np.array([cursor]), wrap=True, return_side_axes=True)
        except ContactFootIKUnreachable:
            rejected.add(index)
    assert rejected and expected
    calls = []

    def measured(rig, queries, **kwargs):
        if "contactFootTracks" in rig:
            calls.append(tuple(queries))
        return consumer(rig, queries, **kwargs)

    monkeypatch.setattr(rig_playback, "sample_rig", measured)
    points, axes, margins = _sample_playback_domain(payload, cursors, cyclic=True)
    assert set(np.flatnonzero(margins < 0.)) == rejected
    assert len(calls) == len(set(calls))
    for index, (positions, directions) in expected.items():
        np.testing.assert_allclose(points[index], positions[0], atol=1e-12)
        for side in directions:
            np.testing.assert_allclose(axes[side][index], directions[side][0], atol=1e-12)


def test_zero_owner_increment_preserves_serialized_rotation_branch_exactly():
    from scipy.spatial.transform import Rotation

    problem, initial = _episode_owner()
    slot = problem.slots[0]
    problem.baseline[:, slot:slot+3] = [3.4, .02, -.03]
    problem.rotations[0] = Rotation.from_rotvec(problem.baseline[:, slot:slot+3])
    np.testing.assert_array_equal(problem.pose_coordinates(initial), problem.baseline)
