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


def test_retained_coupled_consumers_use_playback_keyframe_authority(monkeypatch):
    import hashlib
    import json
    from pathlib import Path
    import pytest
    from exercise_motion_pkg import rig_playback
    from exercise_motion_pkg.coupled_trajectory_initialization import (
        _material_repair_reference, _material_repair_rows,
    )

    path = (Path(__file__).resolve().parents[1] / '.scratch/coupled-anatomy-lateral/'
            'bilateral-dense-admission-replay/rejected-1a2735b59150eb1a.json')
    if not path.is_file():
        pytest.skip('retained lunge candidate is unavailable')
    raw = path.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == (
        '1a2735b59150eb1a2a5ac2e1baf4feb91f52aaf8f62a830272fbc91dd48bb24d')
    candidate = json.loads(raw)['candidatePayload']
    problem, _ = ProductionTrajectory.from_retained_payload(
        candidate, source_pose=candidate['sourcePoseReference'], material_replay_only=True)
    original = rig_playback.playback_reference_samples
    calls = []

    def checked(reference, first, last, alpha, names):
        first, last, alpha = map(np.asarray, (first, last, alpha))
        exact = alpha == 0.
        assert np.any(exact) and np.any(~exact)
        np.testing.assert_array_equal(last[exact], first[exact])
        np.testing.assert_array_equal(last[~exact], (first[~exact] + 1) % problem.count)
        calls.append(len(first))
        return original(reference, first, last, alpha, names)

    monkeypatch.setattr(rig_playback, 'playback_reference_samples', checked)
    coordinates = np.zeros(problem.pose_size + 2 * len(problem.anchor_groups))
    problem.evaluate(coordinates, 4)
    reference = _material_repair_reference(problem, candidate)
    rows, _, _ = _material_repair_rows(
        problem, candidate, np.arange(problem.count * 4) / 4.,
        wrap=True, reference=reference)
    assert len(calls) >= 2 and all(count == problem.count * 4 for count in calls)

    dense = {}
    rig_playback.validate_rig_playback(candidate, subdivisions=4, dense_margins_out=dense)
    actual_contact = dense['contact:right_ankle']
    contact_mask = np.isfinite(actual_contact)
    assert np.any(contact_mask)
    ankle = problem.rig.names.index('right_ankle')
    np.testing.assert_allclose(rows['prior'][contact_mask, ankle],
                               actual_contact[contact_mask], atol=1e-10)
    for column, side in enumerate(('left', 'right')):
        np.testing.assert_allclose(rows['floor'][:, column],
                                   dense[f'materialShoeFloor:{side}'], atol=1e-10)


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


def test_stance_seed_sees_unreachable_keys_without_clamping_or_moving_pins():
    problem, initial = _episode_owner()
    q = problem.pose_coordinates(initial)
    q[:, 1] += .03
    before = problem.retract_contacts(q, problem.tracks)
    reach = []
    after = problem.retract_contacts(q, problem.tracks, reach_out=reach)
    np.testing.assert_array_equal(before, after)
    left = reach[0]
    invalid = np.flatnonzero(left < 0.)
    assert len(invalid) > 1
    ankle = problem.rig.names.index("left_ankle")
    slot = problem.rig.slots[ankle]
    np.testing.assert_array_equal(after[invalid, slot:slot+3], q[invalid, slot:slot+3])
    problem.pins[invalid[0], ankle] = True
    q[:, 1] -= .001
    shifted = []
    problem.retract_contacts(q, problem.tracks, reach_out=shifted)
    assert shifted[0][invalid[0]] > 0.
    assert np.all(shifted[0][invalid[1:]] > left[invalid[1:]])


def test_material_phase_preserves_retained_foot_basis_near_zero():
    from types import SimpleNamespace
    from scipy.spatial.transform import Rotation
    from test_continuous_contact_transition import _fixture_rig
    from test_full_body_world_coordinates import owner_from_payload

    rig = _fixture_rig()
    rotation = Rotation.from_rotvec([0., 0., .2])
    for side in ("left", "right"):
        track = rig["contactFootTracks"][side]
        for field in ("directions", "sideAxes"):
            track[field] = rotation.apply(track[field]).tolist()
    problem = owner_from_payload(rig)
    problem.cyclic = False
    clock = 12. + np.arange(problem.count) / problem.fps
    problem.observations["sourceTimesSec"] = clock.copy()
    payload = {"fixedRig": rig, "loop": {"enabled": False},
               "frames": [{"sourceFrameIndex": i, "sourceTimeSec": float(t)}
                          for i, t in enumerate(clock)]}
    chart = problem.material_phase(SimpleNamespace(problem=problem, payload=payload,
                                                    clock=clock),
                                   [0, problem.count - 1])
    controls = chart.initial.copy()
    controls[:, 0] = 1e-12
    candidate = chart.materialize(controls)
    for side in ("left", "right"):
        for field in ("directions", "sideAxes"):
            np.testing.assert_allclose(candidate["fixedRig"]["contactFootTracks"][side][field],
                                       rig["contactFootTracks"][side][field], atol=1e-9)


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
    probe = chart._materialize(controls, detached=False)
    detached = chart.materialize(controls)
    assert probe == detached
    assert probe["frames"][0] is not chart.payload["frames"][0]
    assert probe["fixedRig"] is not chart.payload["fixedRig"]
    assert detached["sourcePoseCameraReference"] is not chart.payload["sourcePoseCameraReference"]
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


def test_material_repair_selects_wrap_neighbors_and_distal_ancestors():
    from test_continuous_contact_transition import _fixture_rig
    from test_full_body_world_coordinates import owner_from_payload
    from exercise_motion_pkg.coupled_trajectory_initialization import _material_repair_controls

    problem = owner_from_payload(_fixture_rig())
    problem.cyclic = True
    names = problem.rig.names
    rows = {
        "reach": np.array([[1., -0.01]]),
        "domain": np.ones((1, 1)),
        "floor": np.ones((1, 2)),
        "plane": np.empty((1, 0)),
        "seam": np.ones((3, len(names))),
    }
    knots, active, joints = _material_repair_controls(problem, [problem.count - .5], rows)
    assert {0, 1, problem.count - 2, problem.count - 1} <= set(knots[active])
    assert names.index("right_knee") in joints
    elbow = names.index("left_elbow")
    assert problem.rig.parents[elbow] not in joints
    rows["seam"][2, elbow] = -.01
    _, _, coupled = _material_repair_controls(problem, [problem.count - .5], rows)
    assert problem.rig.parents[elbow] in coupled


def test_material_hermite_windows_merge_seam_without_activating_remote_keys():
    from exercise_motion_pkg.coupled_trajectory_initialization import _material_hermite_windows

    cursors = [19.75, .25, 8.5, 9.25]
    wrapped = _material_hermite_windows(cursors, 20, cyclic=True)
    assert {frozenset(window) for window in wrapped} == {
        frozenset({18, 19, 0, 1, 2}), frozenset({7, 8, 9, 10, 11}),
    }
    assert _material_hermite_windows(cursors, 20, cyclic=False) == [
        {0, 1, 2}, {7, 8, 9, 10, 11}, {18, 19},
    ]


def test_material_repair_selects_articulation_for_anatomy_failure():
    from test_continuous_contact_transition import _fixture_rig
    from test_full_body_world_coordinates import owner_from_payload
    from exercise_motion_pkg.coupled_trajectory_initialization import _material_repair_controls

    problem = owner_from_payload(_fixture_rig())
    names = problem.rig.names
    rows = {
        "reach": np.ones((1, 2)), "domain": np.ones((1, 1)),
        "floor": np.ones((1, 2)), "plane": np.empty((1, 0)),
        "seam": np.ones((3, len(names))), "anatomy": np.array([[-.01]]),
    }
    knots, active, joints = _material_repair_controls(problem, [1.5], rows)
    assert active.any()
    assert set(problem.rig.active) <= joints


def test_material_repair_rejects_trust_reference_from_another_clock():
    from types import SimpleNamespace
    from time import monotonic
    import pytest
    from exercise_motion_pkg.coupled_trajectory_initialization import restore_material_feasibility

    frame = {"joints": {"pelvis": [0., 0., 0.]}, "sourceFrameIndex": 1,
             "sourceTimeSec": 1., "timeSec": 0.}
    payload = {"jointNames": ["pelvis"], "frames": [frame]}
    other = {"jointNames": ["pelvis"], "frames": [{**frame, "sourceFrameIndex": 2}]}
    problem = SimpleNamespace(count=1, cyclic=False, rig=SimpleNamespace(names=["pelvis"]))
    with pytest.raises(ValueError, match="trust reference clock or joint identity mismatch"):
        restore_material_feasibility(SimpleNamespace(problem=problem, payload=payload),
                                     deadline=monotonic() + 1., trust_reference=other)


def test_material_repair_rejects_trust_reference_from_another_video():
    from types import SimpleNamespace
    from time import monotonic
    import pytest
    from exercise_motion_pkg.coupled_trajectory_initialization import restore_material_feasibility

    frame = {"joints": {"pelvis": [0., 0., 0.]}, "sourceFrameIndex": 1,
             "sourceTimeSec": 1., "timeSec": 0.}
    def payload(video):
        return {"jointNames": ["pelvis"], "frames": [frame],
                "sourcePoseCameraReference": {"sourceTimelineMapping":
                    {"selectedSegmentSha256": video}}}
    problem = SimpleNamespace(count=1, cyclic=False, rig=SimpleNamespace(names=["pelvis"]))
    with pytest.raises(ValueError, match="trust reference clock or joint identity mismatch"):
        restore_material_feasibility(SimpleNamespace(problem=problem, payload=payload("a")),
                                     deadline=monotonic() + 1., trust_reference=payload("b"))


def test_material_repair_rejects_invalid_pose_trust_limit():
    import pytest
    from exercise_motion_pkg.coupled_trajectory_initialization import restore_material_feasibility

    for limit in (0., -1., float("nan"), float("inf")):
        with pytest.raises(ValueError, match="pose trust limit"):
            restore_material_feasibility(None, deadline=monotonic() + 1.,
                                         max_pose_change_meters=limit)


def test_material_repair_rejects_out_of_clock_dense_cursors():
    from types import SimpleNamespace
    import pytest
    from exercise_motion_pkg.coupled_trajectory_initialization import restore_material_feasibility

    problem = SimpleNamespace(count=4, cyclic=True)
    for cursors in ([-.01], [4.], [float("nan")], [[1.]]):
        with pytest.raises(ValueError, match="additional cursors outside playback clock"):
            restore_material_feasibility(SimpleNamespace(problem=problem),
                                         deadline=monotonic() + 1.,
                                         additional_cursors=cursors)


def test_inferred_ankle_gauge_is_limited_to_stationary_source_pose_pins():
    from types import SimpleNamespace
    import pytest
    from exercise_motion_pkg.coupled_trajectory_initialization import (
        _validate_inferred_stationary_ankle_gauge,
    )

    problem = SimpleNamespace(count=8, rig=SimpleNamespace(names=["right_ankle"]))
    pins = np.ones((8, 1), dtype=bool)
    contact = {
        "jointName": "right_ankle", "contactMotion": "stationary",
        "anchorKind": "ankle",
        "source": "source_pose_stationary_ankle_excluding_observed_airborne",
        "startFrame": 2, "endFrame": 5,
    }
    payload = {"selectedPreviewSettings": {"sourceFootSupportEvidence": {
        "contacts": [contact]}}}
    hypothesis = {"provenance": "inferred", "side": "right",
                  "startFrame": 2, "endFrame": 5,
                  "targetMeters": [.1, .2, .3]}

    validated = _validate_inferred_stationary_ankle_gauge(
        problem, payload, pins, hypothesis)
    assert validated["provenance"] == "inferred"
    assert validated["targetMeters"] == [.1, .2, .3]
    assert validated["approval"] == "not_source_observation_or_admission"

    cases = [
        ({**hypothesis, "provenance": "observed"}, pins, payload),
        ({**hypothesis, "observedMetricTarget": [0., 0., 0.]}, pins, payload),
        ({**hypothesis, "targetMeters": [0., float("nan"), 0.]}, pins, payload),
        ({**hypothesis, "startFrame": 1}, pins, payload),
        (hypothesis, np.array([[True], [True], [True], [False],
                               [True], [True], [True], [True]]), payload),
        (hypothesis, pins, {"selectedPreviewSettings": {"sourceFootSupportEvidence": {
            "contacts": [{**contact, "contactMotion": "airborne"}]}}}),
    ]
    for spec, pin_rows, authority_payload in cases:
        with pytest.raises(ValueError):
            _validate_inferred_stationary_ankle_gauge(
                problem, authority_payload, pin_rows, spec)

    observed = {"jointName": "right_ankle", "contactMotion": "stationary",
                "surfaceKind": "ground", "startFrame": 4, "endFrame": 6}
    with pytest.raises(ValueError, match="observed world anchor"):
        _validate_inferred_stationary_ankle_gauge(
            problem, payload, pins, hypothesis,
            support_evidence={"contacts": [contact, observed]})
    # The fit-local projection may omit source contacts. Source authority must
    # still veto a competing inferred gauge when the consumer supplies it.
    mixed_authority = {"selectedPreviewSettings": {"sourceFootSupportEvidence": {
        "contacts": [contact, observed]}}}
    with pytest.raises(ValueError, match="observed world anchor"):
        _validate_inferred_stationary_ankle_gauge(
            problem, mixed_authority, pins, hypothesis,
            support_evidence={"contacts": [contact]})
    with pytest.raises(ValueError, match="airborne"):
        _validate_inferred_stationary_ankle_gauge(
            problem, payload, pins, hypothesis,
            support_evidence={"_fitFrameFootPatchStatesBySide": {
                "right": ["unknown", "unknown", "unknown", "airborne",
                          "unknown", "unknown", "unknown", "unknown"]}})
    outside = {**observed, "startFrame": 6, "endFrame": 7}
    assert _validate_inferred_stationary_ankle_gauge(
        problem, payload, pins, hypothesis,
        support_evidence={"contacts": [contact, outside]})["provenance"] == "inferred"


def test_material_subspace_restoration_can_move_shared_inferred_gauge():
    from exercise_motion_pkg.coupled_trajectory_initialization import _material_subspace_restore

    # One trajectory control and the three coordinates of a shared inferred
    # anchor. Only the anchor can resolve this deliberately anchor-owned row.
    selected = np.ones((1, 4), dtype=bool)
    bounds = np.ones(4) * .01

    def margins(value):
        return {"anchor_owned": np.array([value[3] - .005])}

    gauge_x = np.zeros(4, dtype=bool)
    gauge_x[3] = True
    solved, report = _material_subspace_restore(
        margins, bounds, selected, deadline=monotonic() + 10.,
        max_iterations=2, side_modes=[gauge_x])
    assert report["jacobianProbes"] > 0
    assert report["acceptedSteps"] > 0
    assert solved[3] > 0.
    assert margins(solved)["anchor_owned"][0] >= 0.


def test_inferred_gauge_layout_accepts_full_rig_control_width():
    from exercise_motion_pkg.coupled_trajectory_initialization import _material_solver_layout

    selected = np.array([[True, False, True, False, True, False],
                         [False, True, False, False, False, True]])
    layout, keys, columns = _material_solver_layout(selected, inferred_gauge=True)
    assert layout.shape == (3, 6)
    assert layout[-1].tolist() == [True, True, True, False, False, False]
    assert keys[-3:].tolist() == [-1, -1, -1]
    assert columns[-3:].tolist() == [0, 1, 2]
    assert np.count_nonzero(layout) == np.count_nonzero(selected) + 3


def test_material_seam_modes_probe_worst_joint_at_individual_endpoints():
    from exercise_motion_pkg.coupled_trajectory_initialization import _material_seam_modes

    selected = np.ones((5, 6), dtype=bool)
    keys, columns = np.nonzero(selected)
    seam = np.array([[0., -.03], [0., -.01], [0., 0.]])
    modes = _material_seam_modes(keys, columns, np.arange(5), [1], seam)
    assert modes and all(np.count_nonzero(mode) == 1 for mode in modes)
    assert [(keys[mode][0], columns[mode][0]) for mode in modes[:3]] == [
        (0, 3), (0, 4), (0, 5)]
    assert all(keys[mode][0] != 2 for mode in modes)


def test_diagnostic_gauge_binds_only_selected_fit_reference_frames():
    from copy import deepcopy
    import pytest
    from exercise_motion_pkg.coupled_trajectory_initialization import _material_serialize_diagnostic_gauge

    frame = {"supportContactReferenceJoints": {"right_ankle": [0., 0., 0.],
                                                "pelvis": [1., 1., 1.]},
             "sourceJoints": {"right_ankle": [2., 2., 2.]}}
    candidate = {"jointNames": ["right_ankle", "pelvis"],
                 "frames": [deepcopy(frame) for _ in range(4)]}
    gauge = {"jointName": "right_ankle", "startFrame": 1, "endFrame": 2}
    output = _material_serialize_diagnostic_gauge(candidate, gauge, [3., 4., 5.])
    assert output["frames"][0] == frame and output["frames"][3] == frame
    assert output["frames"][1]["supportContactReferenceJoints"]["right_ankle"] == [3., 4., 5.]
    assert output["frames"][1]["sourceJoints"] == frame["sourceJoints"]
    assert candidate["frames"][1] == frame
    del candidate["frames"][1]["supportContactReferenceJoints"]["pelvis"]
    with pytest.raises(ValueError, match="complete serialized fit targets"):
        _material_serialize_diagnostic_gauge(candidate, gauge, [3., 4., 5.])


def test_inferred_support_line_is_explicit_and_measures_perpendicular_distance():
    import pytest
    from exercise_motion_pkg.coupled_trajectory_initialization import _inferred_line_support_margins

    points = np.array([[[0., .1, 0.]], [[2., .3, 0.]]])
    hypothesis = {"provenance": "inferred", "jointName": "spine3",
                  "linePointMeters": [0., 0., 0.], "lineDirection": [1., 0., 0.],
                  "maxDistanceMeters": .2}
    np.testing.assert_allclose(_inferred_line_support_margins(points, ["spine3"], hypothesis)[:, 0],
                               [.1, -.1])
    with pytest.raises(ValueError, match="explicitly inferred"):
        _inferred_line_support_margins(points, ["spine3"], {**hypothesis, "provenance": "observed"})
    margins, origin = _inferred_line_support_margins(
        points, ["spine3"], {**hypothesis, "maxTranslationMeters": .15}, return_origin=True)
    np.testing.assert_allclose(origin, [0., .15, 0.])
    np.testing.assert_allclose(margins[:, 0], [.15, .05])


def test_inferred_foot_phase_measures_toe_lift_only_in_selected_interval():
    import pytest
    from exercise_motion_pkg.coupled_trajectory_initialization import _inferred_foot_contact_margins

    shoes = {side: np.zeros((3, 24, 3)) for side in ('left', 'right')}
    shoes['right'][:, [21, 22], 1] = .05
    spec = {"provenance": "inferred", "sides": {"right": {
        "intervalFrames": [1., 1.], "heelXZ": [0., 0.], "toeXZ": [0., 0.],
        "heightToleranceMeters": .003, "slideToleranceMeters": .003}}}
    rows = _inferred_foot_contact_margins(shoes, 0., np.arange(3.), spec)
    np.testing.assert_allclose(rows[:, 0], 1.)
    np.testing.assert_allclose(rows[:, 1], [1., -.047, 1.])
    with pytest.raises(ValueError, match="explicitly inferred"):
        _inferred_foot_contact_margins(shoes, 0., np.arange(3.), {**spec, "provenance": "observed"})


def test_material_subspace_restores_exact_coupled_margins_with_bounded_probes():
    from exercise_motion_pkg.coupled_trajectory_initialization import _material_subspace_restore

    selected = np.ones((24, 6), dtype=bool)
    bounds = np.full(selected.sum(), .025)
    sampled = []

    def margins(value):
        assert np.all(abs(value) <= bounds)
        sampled.append(value.copy())
        root = value.reshape(selected.shape)[:, :3].mean(axis=0)
        return {
            "reach": np.array([root[0] + root[1] - .004, root[1] - root[0] - .002]),
            # Unconstrained reach restoration would consume this margin.
            "floor": np.array([.0008 - root[0]]),
        }

    value, report = _material_subspace_restore(
        margins, bounds, selected, deadline=monotonic()+10., max_iterations=2)
    assert report["acceptedSteps"] >= 1
    assert report["jacobianProbes"] <= 32 < len(bounds)
    assert report["constraintEvaluations"] == len(sampled)
    final = margins(value)
    assert final["floor"].min() >= 0.
    assert final["reach"].min() > margins(np.zeros_like(value))["reach"].min()


def test_material_subspace_allows_bounded_nonlinear_tradeoff():
    from exercise_motion_pkg.coupled_trajectory_initialization import _material_subspace_restore

    selected = np.ones((1, 1), dtype=bool)
    def margins(value):
        x = value[0]
        return {"reach": np.array([x - .02]),
                "floor": np.array([.00002 - x*x])}

    value, report = _material_subspace_restore(
        margins, np.ones(1), selected, deadline=monotonic()+10., max_iterations=1)
    assert report["acceptedSteps"] == 1
    assert report["rejectedTrials"].get("no_family_progress", 0) >= 1
    assert margins(value)["reach"][0] > margins(np.zeros(1))["reach"][0]
    assert margins(value)["floor"][0] < 0.  # diagnostic proposal, not acceptance


def test_material_subspace_seeds_coherent_root_before_local_probes():
    from exercise_motion_pkg.coupled_trajectory_initialization import _material_subspace_restore

    selected = np.ones((4, 3), dtype=bool)
    bounds = np.full(selected.sum(), .12)
    def margins(value):
        y = value.reshape(4, 3)[:, 1]
        return {"floor": y - .08, "upper": .10 - y}

    value, report = _material_subspace_restore(
        margins, bounds, selected, deadline=monotonic()+10., max_iterations=0)
    assert report["acceptedSteps"] == 1
    assert margins(value)["upper"].min() >= 0.
    assert margins(value)["floor"].min() > margins(np.zeros_like(value))["floor"].min()


def test_material_family_step_uses_reduced_jacobian_coordinates():
    from time import monotonic
    from exercise_motion_pkg.coupled_trajectory_initialization import _material_family_step

    margins = np.array([-.1, .1])
    jacobian = np.eye(2)
    directions = np.array([[1., 0.], [0., 1.], [0., 0.]])
    step = _material_family_step(
        margins, jacobian, [slice(0, 1), slice(1, 2)], margins,
        directions, np.zeros(3), monotonic() + 10.)
    assert step.shape == (3,)
    assert step[0] > 0.


def test_material_family_step_progresses_when_another_family_sets_worst_bound():
    from exercise_motion_pkg.coupled_trajectory_initialization import _material_family_step

    margins = np.array([-.01, -.01])
    step = _material_family_step(
        margins, np.array([[0.], [1.]]), [slice(0, 1), slice(1, 2)], margins,
        np.array([[1.]]), np.zeros(1), monotonic() + 10.)
    assert step[0] > 0.


def test_material_family_progress_allows_temporary_cross_family_tradeoff():
    from exercise_motion_pkg.coupled_trajectory_initialization import (
        _material_excursion_margins,
        _material_final_feasible,
        _material_family_progress,
    )

    before = np.array([-.012, -.003, -.001, .001])
    groups = [slice(0, 1), slice(1, 4)]
    assert _material_family_progress(before, np.array([-.002, -.004, -.001, .001]),
                                     groups) == "no_family_progress"
    assert _material_family_progress(before, np.array([-.002, -.003, -.001, -.001]),
                                     groups) is None
    assert _material_family_progress(before, np.array([-.002, -.003, -.001, .001]),
                                     groups) is None

    # A two-variable coupled feasibility path must first worsen a passing
    # family row before reaching a zero-deficit endpoint. The old monotonic
    # row guard rejected the first edge, so it could not discover the endpoint.
    start = np.array([-.5, 0.])
    detour = np.array([-.1, -.2])
    feasible = np.array([0., 0.])
    assert _material_family_progress(start, detour, groups) is None
    assert _material_family_progress(detour, feasible, groups) is None
    assert _material_final_feasible(feasible)
    # A candidate ending with any negative final row remains infeasible.
    assert not _material_final_feasible(np.array([0., -.01]))

    source = np.array([0., .02, .04, .02])[:, None, None]
    shifted = _material_excursion_margins(source, np.roll(source, 1, axis=0), .003)
    assert shifted["axisExcursion"].min() > 0.
    assert shifted["sameClockPose"].min() < 0.
    flattened = _material_excursion_margins(source, source / 2., .003)
    assert flattened["axisExcursion"].min() < 0.


def test_material_family_progress_rejects_lunge_floor_tradeoff():
    from exercise_motion_pkg.coupled_trajectory_initialization import _material_family_progress

    # Retained lunge: many ankle-prior rows dominated the old squared sum,
    # despite the sole-floor penetration becoming over three times worse.
    initial = np.r_[np.full(129, -.0595), np.full(71, -.00253)]
    proposed = np.r_[np.full(129, -.0481), np.full(71, -.00832)]
    families = [slice(0, 129), slice(129, 200)]
    assert proposed @ proposed < initial @ initial
    assert _material_family_progress(initial, proposed, families, initial=initial) == "no_family_progress"


def test_material_repair_stationary_key_margin_matches_production():
    from test_free_material_floor_clearance import native_geometry, native_side_track, payload, rig_payload
    from exercise_motion_pkg.coupled_trajectory_initialization import _stationary_material_key_margins
    from exercise_motion_pkg.foot_geometry import _sample_material_foot_geometry, foot_scale_from_pose
    from exercise_motion_pkg.rig_playback import _native_sampling_rig, decode_rig, validate_rig_playback

    geometry, rig = native_geometry(), rig_payload()
    names = rig["jointNames"]
    stored = decode_rig(rig, rig["coordinates"])
    axes = _sample_material_foot_geometry(
        payload(rig, geometry, None), np.arange(len(stored)), stored)["left"]["lateral"]
    track = native_side_track(
        stored, names, geometry, "left", (1,), target_offset=[.001, 0., 0.],
        side_axes=axes, foot_scale=foot_scale_from_pose(stored[0], names))
    candidate = payload(rig, geometry, {"version": 2, "left": track})
    margins, ownership = _stationary_material_key_margins(
        candidate, names, stored, _native_sampling_rig(candidate))
    proof = validate_rig_playback(candidate)["nativeStationaryMaterialShoes"]
    assert len(ownership) == proof["expectedStoredFrameSampleCount"] == 1
    assert ownership[0][:2] == (1, "left")
    np.testing.assert_array_equal(np.argwhere(margins < 0.), [[1, 0]])
    np.testing.assert_allclose(
        margins[1, 0], proof["limitMeters"] - proof["storedFrameMaximumErrorMeters"])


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
    candidate = chart.materialize(controls, close_contacts=True, close_grasp=True)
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


def test_real_episode_trf_never_promotes_infeasible_final_contract(monkeypatch):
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
    from exercise_motion_pkg.coupled_trajectory_initialization import _material_final_feasible
    assert not _material_final_feasible(list(rows.values()))
    assert not report["admitted"]
    assert not report["contractFeasible"]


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
            assert report["acceptedIterateReplays"] == 1
            assert not report["contractFeasible"]
            assert not report["admitted"]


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


def test_retained_production_fit_accepts_verified_repeated_source_exposures():
    import pickle
    from pathlib import Path
    from exercise_motion_pkg.coupled_trajectory_initialization import ProductionTrajectory

    path = (Path(__file__).resolve().parents[1] / ".scratch" /
            "wood-resume-handoff" / "fresh-production-fit-final.pkl")
    payload, _ = pickle.loads(path.read_bytes())
    digest = "cc0e22ddd9a04e9068964da9988149a55e0f05baa013377bba141bd62f474c94"
    import hashlib
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    playback = np.asarray([frame["timeSec"] for frame in payload["frames"]])
    source = np.asarray([frame["sourceTimeSec"] for frame in payload["frames"]])
    assert len(playback) == 241 and np.all(np.diff(playback) > 0.)
    assert np.any(np.diff(source) == 0.)

    problem, comparison = ProductionTrajectory.from_retained_payload(
        payload, source_pose=payload["sourcePoseReference"])
    assert problem.count == 241
    assert np.array_equal(problem.observations["sourceTimesSec"], source)
    assert comparison.clock.tolist() == source.tolist()
    assert comparison.source_clock.tolist() == source.tolist()
    assert np.array_equal(comparison.playback_clock, playback)
    chart = problem.material_phase(comparison, [0, 40, 80, 120, 160, 200, 240])
    assert np.array_equal(chart.clock, playback)
    assert np.array_equal(chart.source_clock, source)


def test_retained_production_fit_rejects_bad_playback_and_source_clock():
    import pickle
    from pathlib import Path
    import pytest

    path = (Path(__file__).resolve().parents[1] / ".scratch" /
            "wood-resume-handoff" / "fresh-production-fit-final.pkl")
    payload, _ = pickle.loads(path.read_bytes())
    cases = []
    bad_playback = pickle.loads(pickle.dumps(payload))
    bad_playback["frames"][20]["timeSec"] = bad_playback["frames"][19]["timeSec"]
    cases.append((bad_playback, "ordered source clock"))
    backward_source = pickle.loads(pickle.dumps(payload))
    backward_source["frames"][20]["sourceTimeSec"] = (
        backward_source["frames"][19]["sourceTimeSec"] - .04)
    cases.append((backward_source, "ordered source clock"))
    wrong_source_identity = pickle.loads(pickle.dumps(payload))
    wrong_source_identity["frames"][1]["sourceTimeSec"] += .001
    cases.append((wrong_source_identity, "ordered source clock"))
    for candidate, message in cases:
        with pytest.raises(ValueError, match=message):
            ProductionTrajectory.from_retained_payload(
                candidate, source_pose=candidate["sourcePoseReference"])


def test_physical_derivatives_use_playback_not_duplicate_camera_exposures():
    from types import SimpleNamespace
    import pytest
    from exercise_motion_pkg.coupled_trajectory_initialization import (
        _trajectory_playback_clock, _physical_acceleration)
    source = [2., 2., 2.04, 2.08]
    playback = [0., .03, .07, .11]
    problem = SimpleNamespace(count=4, observations=dict(sourceTimesSec=source, playbackTimesSec=playback))
    clock = _trajectory_playback_clock(problem)
    with np.errstate(divide='raise', invalid='raise'):
        acceleration = _physical_acceleration(np.asarray(playback), clock, cyclic=False, period=.15)
    np.testing.assert_allclose(acceleration, 0., atol=1e-10)
    assert problem.observations['sourceTimesSec'] == source
    problem.observations['playbackTimesSec'] = source
    with pytest.raises(ValueError, match='playback'):
        _trajectory_playback_clock(problem)


def test_restoration_grouping_respects_every_wrapped_row_and_global_anchor():
    from scipy.sparse import hstack
    from exercise_motion_pkg.coupled_trajectory_initialization import _trajectory_difference_groups

    for count in (4, 9, 111, 140):
        pattern = _local_sparsity(count, 1, 1, 21)
        pattern = hstack([pattern, np.ones((count, 2))], format="csr")
        groups = _trajectory_difference_groups(count, 21, 2)
        for row in pattern:
            assert len(np.unique(groups[row.indices])) == row.nnz
    target = np.full(pattern.shape[1], .1)
    value, report = _bounded_feasibility(
        np.zeros_like(target), np.ones_like(target),
        lambda x: pattern @ (x - target), pattern, groups=groups,
        deadline=monotonic() + 10.)
    assert report["feasible"] and np.min(pattern @ (value - target)) >= -1e-8
