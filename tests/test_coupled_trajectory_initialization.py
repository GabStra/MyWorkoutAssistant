from time import monotonic

import numpy as np
from scipy.sparse import csr_matrix

from exercise_motion_pkg.coupled_trajectory_initialization import (
    ProductionTrajectory, _bounded_feasibility, _local_sparsity, _sample_playback_domain,
)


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
    points, _, margins = _sample_playback_domain(
        {"contactFootTracks": {}}, np.array([0., 1.5, 2.]), cyclic=False)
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
