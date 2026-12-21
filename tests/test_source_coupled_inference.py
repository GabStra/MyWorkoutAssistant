import copy

import numpy as np
import pytest
import json
from pathlib import Path
from types import SimpleNamespace

from exercise_motion_pkg.source_coupled_inference import (
    SourceCoupledInference, _arm_escape_targets, _constructive_checkpoint_improves,
    _material_contact_regressions,
    _mapped_control_step_limits, _periodic_collision_controls, _roll_about_grip_line,
    _GuardCutKey,
    _read_serialized_checkpoint, _rotate_foot_track_keys, _validate_foot_orientation_tracks,
)
from exercise_motion_pkg.source_support_timeline import build_support_timeline, support_height_margins
from exercise_motion_pkg.rig_playback import sample_rig, validate_rig_playback
from test_source_rig_serialization import source_fixture
from exercise_motion_pkg.source_rig_serialization import build_source_rig_diagnostic


def test_serialized_checkpoint_rejects_stale_bytes(tmp_path):
    path = tmp_path / "serialized-candidate.json"
    encoded = b'{"value":1}'
    assert _read_serialized_checkpoint(path, encoded) == {"value": 1}
    path.write_bytes(b'{"value":2}')
    with pytest.raises(ValueError, match="checkpoint bytes changed"):
        _read_serialized_checkpoint(path, encoded)
    assert path.read_bytes() == b'{"value":2}'


def test_nonlinear_seam_rejects_different_source_exposure_before_fitting():
    fit = SourceCoupledInference.__new__(SourceCoupledInference)
    fit.problem = SimpleNamespace(count=8)
    fit.payload = {
        "loop": {"enabled": True},
        "frames": [{"sourceFrameIndex": i} for i in range(44, 52)],
    }
    trial = copy.deepcopy(fit.payload)
    trial["frames"][-1]["sourceFrameIndex"] += 1
    with pytest.raises(ValueError, match="changed sourceFrameIndex"):
        fit.nonlinear_seam_proposal(trial)


def test_mapped_bound_preserves_representable_zero_without_relaxing_trust():
    base = np.array([-.25, .25, 0.])
    lower = np.array([-.25, -.25, -.25])
    upper = np.array([.25, .25, .25])
    lo, hi = _mapped_control_step_limits(base, lower, upper, .025)
    step = np.array([-1.56e-19, 1.56e-19, .024])
    assert np.all((step >= lo) & (step <= hi))
    np.testing.assert_array_equal((base + step)[:2], base[:2])
    assert lo[0] > -1e-16 and hi[1] < 1e-16
    assert hi[2] == .025


def test_fractional_collision_witness_recruits_both_seam_neighbors():
    motion = _periodic_collision_controls(
        np.eye(5), np.array([3., 4.5]), np.array([[0.], [1.]]))
    assert motion[0, 0] == pytest.approx(motion[4, 0])
    assert motion[0, 0] > 0.
    np.testing.assert_array_equal(motion[1:4], 0.)


def test_arm_escape_recruits_wrist_sphere_and_forearm_by_sample():
    segment = np.array([[.03, 0., 0.], [.01, 0., 0.]])
    sphere = np.array([[0., .01, 0.], [0., .04, 0.]])
    primitives = {}
    targets = _arm_escape_targets({
        (0, "wearSegment:left_elbow->left_wrist"): segment,
        (1, "wearSphere:left_wrist"): sphere,
        (1, "wearSphere:pelvis"): sphere,
    }, ["left_elbow", "left_wrist", "pelvis"], primitives_out=primitives)
    assert set(targets) == {"left_elbow", "left_wrist"}
    np.testing.assert_array_equal(targets["left_elbow"], -segment)
    np.testing.assert_array_equal(targets["left_wrist"], -np.stack((segment[0], sphere[1])))
    np.testing.assert_array_equal(primitives["left_elbow"], [0, 0])
    np.testing.assert_array_equal(primitives["left_wrist"], [0, 1])
    combined = _arm_escape_targets({
        (0, "wearSegment:left_elbow->left_wrist"): segment,
        (1, "wearSphere:left_wrist"): sphere,
        (1, "wearSegment:right_knee->right_ankle"): sphere,
    }, ["left_elbow", "left_wrist", "right_knee", "right_ankle"],
        separate_primitives=True, include_legs=True)
    np.testing.assert_array_equal(combined["left_wrist", 0], -segment)
    np.testing.assert_array_equal(combined["left_wrist", 1], -sphere)
    np.testing.assert_array_equal(combined["right_knee", 1], -sphere)
    np.testing.assert_array_equal(combined["right_ankle", 1], -sphere)


def test_finite_roll_preserves_material_contacts_offset_from_shaft():
    from scipy.spatial.transform import Rotation

    translation = np.array([[.2, -.1, .5]])
    orientation = Rotation.from_rotvec([[1., -.2, .3]])
    contacts = np.array([[-.05, .02, 0.], [.05, .02, 0.]])
    moved, rolled = _roll_about_grip_line(translation, orientation, contacts, np.array([.5]))
    np.testing.assert_allclose(
        moved + rolled.apply(contacts), translation + orientation.apply(contacts), atol=1e-14)
    assert np.linalg.norm(moved - translation) > .005


def test_intersecting_capsule_escape_clears_the_opposite_mesh_face():
    from exercise_motion_pkg.equipment_constraints import (
        _capsule_mesh_escape_directions, triangle_capsule_axis_distances,
    )

    vertices = np.array([[[x, y, z] for x in (-1., 1.)
                          for y in (-1., 1.) for z in (-1., 1.)]])
    triangles = vertices[:, [[0, 1, 2], [1, 2, 3], [4, 5, 6], [5, 6, 7],
                             [0, 1, 4], [1, 4, 5], [2, 3, 6], [3, 6, 7],
                             [0, 2, 4], [2, 4, 6], [1, 3, 5], [3, 5, 7]]]
    start, end = np.array([[-2., 0., 0.]]), np.array([[2., 0., 0.]])
    radius = .2
    distance = lambda a, b: triangle_capsule_axis_distances(
        triangles, a[:, None], b[:, None]).min()
    assert distance(start, end) == 0.
    direction = _capsule_mesh_escape_directions(vertices, triangles, start, end, radius)
    assert np.linalg.norm(direction) == pytest.approx(1.2)
    assert distance(start + direction, end + direction) == pytest.approx(radius)


def test_material_protection_detects_a_moving_failed_peak_and_a_shoe_crossing():
    families = (("attachment:left", 3), ("dense:objectNonHandSurface:forearm", 2),
                ("shoe_vertex_floor:right", 2))
    before = np.array([-.026, -.025999, .01, -.004, -.003, -.002, .001])
    after = np.array([-.025, -.026001, .01, -.003, -.0035, -.001, -.0001])
    assert list(_material_contact_regressions(families, before, after)) == [
        ("attachment:left", 1, 1, -.026),
        ("shoe_vertex_floor:right", 1, 6, 0.),
    ]


def test_constructive_checkpoint_tradeoff_is_not_a_production_pass():
    families = (("obstruction", 2), ("clear_family", 1))
    baseline = np.array([-.02, .0001, .003])
    assert _constructive_checkpoint_improves(families, baseline, np.array([-.015, -.001, .003]))
    assert not _constructive_checkpoint_improves(
        families, baseline, np.array([-.015, -.001, -.001]))
    regressions = []
    assert not _constructive_checkpoint_improves(
        families, baseline, np.array([-.0215, 0., -.001]), regressions=regressions)
    assert [(row["family"], row["worstRow"]) for row in regressions] == [
        ("obstruction", 0), ("clear_family", 2)]


def fixture():
    payload, clip, retarget = source_fixture()
    payload = build_source_rig_diagnostic(payload, clip, retarget)
    geometry = json.loads((Path(__file__).parent / "fixtures" /
                           "native_foot_geometry_v1.json").read_text())
    payload["nativeFootGeometry"] = geometry["reference"]
    n = len(payload["frames"])
    binding = {key: "a"*64 for key in ("sourceVideoSha256", "candidateSha256", "clockSha256")}
    for i, frame in enumerate(payload["frames"]):
        frame.update(sourceFrameIndex=100+i, sourceTimeSec=i/30.)
    frames = payload["frames"]
    observations = []
    for i, states in ((0, ("heel_raised", "unknown")),
                      (n-1, ("unknown", "heel_raised"))):
        observations.append(dict(
            sourceFrameIndex=100+i, sourceTimeSec=i/30., sourceBinding=binding,
            frameSha256="b"*64, provenance="reviewed_pixels",
            screenLeft=states[0], screenRight=states[1]))
    timeline = build_support_timeline(frames, observations, source_binding=binding)
    names = payload["jointNames"]
    points = sample_rig(payload["fixedRig"], np.arange(n), wrap=True)
    endpoints = ["left_wrist", "right_wrist"]
    local = {name: points[0, names.index(name)].tolist() for name in endpoints}
    distance = float(np.linalg.norm(np.diff(list(local.values()), axis=0)))
    shared = dict(
        geometryProvenance="inferred", inferenceBasis="synthetic independent object",
        modelAssumptions={"depthErrorMeters": .25},
        localContacts=local, attachmentToleranceMeters=.005,
        poses=[dict(translation=[0., 0., 0.], quaternionXYZW=[0., 0., 0., 1.]) for _ in frames])
    payload["equipmentConstraints"] = dict(
        handRelationship="rigid_pair", available=True, endpointPair=endpoints,
        distanceMeters=distance, toleranceMeters=.005, sharedObject=shared)
    payload["sourceObjectBinding"] = binding
    cameras = np.tile([[100., 0., 0., 0.], [0., 100., 0., 0.],
                       [0., 0., 0., 2.]], (n, 1, 1))
    pixels = points[:, [names.index(x) for x in endpoints], :2]*50
    return payload, timeline, cameras, pixels, endpoints


def test_foot_orientation_controls_rotate_the_serialized_axes_together():
    direction = np.array([[0., 0., 1.], [0., 0., 1.]])
    lateral = np.array([[1., 0., 0.], [1., 0., 0.]])
    rotated = _rotate_foot_track_keys(direction, lateral, [[.1, 0., 0.], [0., .2, 0.]])
    forward, side = map(np.asarray, json.loads(json.dumps(rotated)))
    np.testing.assert_array_equal(side[0], lateral[0])
    np.testing.assert_array_equal(forward[1], direction[1])
    assert forward[0, 1] == pytest.approx(-np.sin(.1))
    assert side[1, 1] == pytest.approx(np.sin(.2))
    np.testing.assert_allclose(np.sum(forward * side, axis=1), 0., atol=1e-14)


def test_foot_orientation_track_cannot_move_the_anchor_or_unknown_keys():
    axis = {"directions": [[0., 0., 1.]] * 3, "sideAxes": [[1., 0., 0.]] * 3}
    original = {
        "version": 2,
        "left": {**axis, "episodes": [{
            "startFrame": 0, "endFrame": 1, "mode": "stationary", "regionRole": "forefoot",
            "anchorId": "inferred-qualified-stationary:left:0:1", "targetWorld": [0., 0., 0.],
        }]},
        "right": {**axis, "episodes": []},
    }
    proposed = json.loads(json.dumps(original))
    proposed["left"]["directions"][0] = [0., -.1, .995]
    _validate_foot_orientation_tracks(original, proposed)
    proposed["left"]["directions"][2] = [0., -.1, .995]
    with pytest.raises(ValueError, match="protected track keys"):
        _validate_foot_orientation_tracks(original, proposed)
    proposed["left"]["episodes"][0]["targetWorld"][0] = .01
    with pytest.raises(ValueError, match="source-bound material anchors"):
        _validate_foot_orientation_tracks(original, proposed)


def test_joint_ik_offers_floor_correction_independently_of_grip():
    from exercise_motion_pkg.foot_geometry import (
        sample_material_foot_points, validate_material_shoes,
    )
    from exercise_motion_pkg.rig_playback import (
        PLAYBACK_FLOOR_LIMIT_METERS, _native_sampling_rig, sample_rig,
    )

    payload, timeline, cameras, pixels, endpoints = fixture()
    cursors = np.arange(len(pixels))
    problem = SourceCoupledInference(
        payload, basis=np.eye(len(cursors)),
        owners=["left_shoulder", "right_shoulder", "left_hip", "right_hip",
                "left_knee", "right_knee", "left_ankle", "right_ankle"],
        cameras=cameras, pixels=pixels, confidence=np.ones(pixels.shape[:2]),
        joint_names=endpoints, support_timeline=timeline,
        support_mapping={"screenLeft": "left", "screenRight": "right"})
    value = problem.initial.copy()
    value[-1] += .15
    _, left_support, right_support, _ = problem.contact_driven_pose_directions(
        value, couple_body=True, seed_source_scale=.001, restore_floor=True).T

    def worst_gap(candidate, side):
        points = sample_rig(_native_sampling_rig(candidate), cursors, wrap=True)
        margins = {}
        validate_material_shoes(candidate, points, cursors, floor_limit=0.,
                                contact_limit=.005, vertex_margins_out=margins)
        return margins[side].min()

    before = problem.materialize(value)
    for side, support in (("left", left_support), ("right", right_support)):
        after = problem.materialize(value + .25 * support)
        assert worst_gap(before, side) < worst_gap(after, side) < 0.
        other_side = "right" if side == "left" else "left"
        assert worst_gap(after, other_side) == worst_gap(before, other_side)
        assert after["renderFloorY"] == before["renderFloorY"]
        assert after["equipmentConstraints"] == before["equipmentConstraints"]
        assert after["inferredSupportTimeline"] == before["inferredSupportTimeline"]

    # A sole vertex can fail while both heel/toe proxies pass and this
    # side has no inferred support target to supply a correction.
    problem.timeline["frames"][0]["screenLeft"] = "unknown"
    value = problem.initial.copy()
    before = problem.materialize(value)
    proxy = sample_material_foot_points(before, cursors)["left"]
    proxy_gap = min(proxy[part][:, 1].min() for part in ("heel", "toe")) - before["renderFloorY"]
    vertex_gap = worst_gap(before, "left")
    assert vertex_gap < proxy_gap
    value[-1] += PLAYBACK_FLOOR_LIMIT_METERS + (vertex_gap + proxy_gap) / 2
    _, support, _, _ = problem.contact_driven_pose_directions(
        value, couple_body=True, seed_source_scale=.001, restore_floor=True).T
    assert worst_gap(problem.materialize(value + .25 * support), "left") > worst_gap(
        problem.materialize(value), "left")


def test_contact_directions_follow_moving_grip_without_moving_object_or_feet():
    payload, timeline, cameras, pixels, endpoints = fixture()
    from exercise_motion_pkg.equipment_constraints import (
        equipment_attachment_points, sample_shared_object_contacts,
    )

    n = len(pixels)
    for frame, pose in enumerate(payload["equipmentConstraints"]["sharedObject"]["poses"]):
        pose["translation"] = [.12 * np.cos(2*np.pi*frame/n), 0., .09]
    problem = SourceCoupledInference(
        payload, basis=np.eye(n), owners=["left_shoulder", "right_shoulder",
                                          "left_elbow", "right_elbow"],
        cameras=cameras, pixels=pixels, confidence=np.ones(pixels.shape[:2]),
        joint_names=endpoints, support_timeline=timeline,
        support_mapping={"screenLeft": "left", "screenRight": "right"})
    seed = problem.materialize(problem.initial)
    directions = problem.contact_driven_pose_directions(problem.initial)
    trial = problem.materialize(problem.initial + .25 * directions.sum(axis=1))
    names = payload["jointNames"]
    before, after = [sample_rig(p["fixedRig"], np.arange(n), wrap=True) for p in (seed, trial)]
    for side in ("left", "right"):
        foot = names.index(side + "_foot")
        np.testing.assert_array_equal(before[:, foot], after[:, foot])
    assert trial["equipmentConstraints"] == seed["equipmentConstraints"]
    targets = sample_shared_object_contacts(seed["equipmentConstraints"]["sharedObject"],
                                             np.arange(n), wrap=True)
    for name in endpoints:
        initial = equipment_attachment_points(seed, before, names)[name]
        moved = equipment_attachment_points(trial, after, names)[name]
        assert np.linalg.norm(moved - targets[name]) < np.linalg.norm(initial - targets[name])
    seam = n - np.array([.5, .25])
    phase_step = problem.contact_driven_pose_directions(
        problem.initial, phase_subdivisions=4).sum(axis=1)
    phase_trial = problem.materialize(problem.initial + .25 * phase_step)
    seam_targets = sample_shared_object_contacts(
        seed["equipmentConstraints"]["sharedObject"], seam, wrap=True)

    def seam_gap(candidate):
        points = sample_rig(candidate["fixedRig"], seam, wrap=True)
        palms = equipment_attachment_points(candidate, points, names)
        return max(np.linalg.norm(palms[name] - seam_targets[name], axis=1).max()
                   for name in endpoints)

    assert seam_gap(phase_trial) < seam_gap(seed)
    moved_object = problem.initial.copy()
    moved_object[problem.pose_size:-2].reshape(-1, 6)[:, 2] += .025
    object_trial = problem.materialize(moved_object)
    moved_targets = sample_shared_object_contacts(
        object_trial["equipmentConstraints"]["sharedObject"], seam, wrap=True)
    window = np.arange(4 * n) >= 4 * (n - 1)
    moved_step = problem.contact_driven_pose_directions(
        problem.initial, phase_subdivisions=4, target_parameters=moved_object,
        phase_window=window, protect_arm_articulation=True).sum(axis=1)
    joint_trial = problem.materialize(moved_object + .25 * moved_step)

    def moved_seam_errors(candidate):
        points = sample_rig(candidate["fixedRig"], seam, wrap=True)
        palms = equipment_attachment_points(candidate, points, names)
        return [np.linalg.norm(palms[name] - moved_targets[name]) for name in endpoints]

    assert np.all(np.asarray(moved_seam_errors(joint_trial)) < moved_seam_errors(object_trial))
    assert joint_trial["equipmentConstraints"] == object_trial["equipmentConstraints"]
    joint_points = sample_rig(joint_trial["fixedRig"], seam, wrap=True)
    original_points = sample_rig(seed["fixedRig"], seam, wrap=True)
    feet = [names.index(f"{side}_foot") for side in ("left", "right")]
    np.testing.assert_array_equal(joint_points[:, feet], original_points[:, feet])
    # A seam-local elbow target is a separate task, not a change to the
    # fixed solid or an instruction to translate the planted body.
    escape = np.zeros((4 * n, 3))
    escape[-3:, 2] = .025
    elbow_step = problem.contact_driven_pose_directions(
        problem.initial, phase_subdivisions=4, phase_escape={"left_elbow": escape})
    assert elbow_step.shape == (len(problem.initial), 1)
    elbow_trial = problem.materialize(problem.initial + .25 * elbow_step[:, 0])
    elbow_points = sample_rig(elbow_trial["fixedRig"], seam, wrap=True)
    reverse_step = problem.contact_driven_pose_directions(
        problem.initial, phase_subdivisions=4, phase_escape={"left_elbow": -escape})
    reverse_trial = problem.materialize(problem.initial + .25 * reverse_step[:, 0])
    reverse_points = sample_rig(reverse_trial["fixedRig"], seam, wrap=True)
    elbow = names.index("left_elbow")
    assert np.mean(elbow_points[:, elbow, 2]) > np.mean(reverse_points[:, elbow, 2])
    np.testing.assert_array_equal(elbow_points[:, feet], original_points[:, feet])
    assert elbow_trial["equipmentConstraints"] == seed["equipmentConstraints"]
    joint_direction = problem.contact_driven_pose_directions(
        problem.initial, phase_subdivisions=4, phase_escape={"left_elbow": escape},
        coupled_object=True)[:, 0]
    assert np.any(joint_direction[:problem.pose_size])
    assert np.any(joint_direction[problem.pose_size:-2])
    collocated = problem.materialize(problem.initial + .25 * joint_direction)

    def relative_seam_error(candidate):
        palms = equipment_attachment_points(
            candidate, sample_rig(candidate["fixedRig"], seam, wrap=True), names)
        targets = sample_shared_object_contacts(
            candidate["equipmentConstraints"]["sharedObject"], seam, wrap=True)
        return max(np.linalg.norm(palms[name] - targets[name], axis=1).max()
                   for name in endpoints)

    assert relative_seam_error(collocated) < relative_seam_error(seed)
    np.testing.assert_array_equal(
        sample_rig(collocated["fixedRig"], seam, wrap=True)[:, feet], original_points[:, feet])
    fit = problem.initialize_contact_first(problem.initial, (-.1, .1), iterations=3)
    assert fit["history"] and not fit["admitted"]
    assert np.max(abs(fit["value"])) <= .1
    result = problem.materialize(fit["value"])
    assert result["sourceObjectBinding"] == seed["sourceObjectBinding"]
    assert result["equipmentConstraints"]["sharedObject"]["localContacts"] == (
        seed["equipmentConstraints"]["sharedObject"]["localContacts"])
    assert [f["sourceTimeSec"] for f in result["frames"]] == [
        f["sourceTimeSec"] for f in seed["frames"]]


def test_common_translation_smooths_root_without_opening_key_grips():
    from exercise_motion_pkg.equipment_constraints import (
        equipment_attachment_points, sample_shared_object_contacts,
    )

    payload, timeline, cameras, pixels, endpoints = fixture()
    n = len(pixels)
    problem = SourceCoupledInference(
        payload, basis=np.eye(n), owners=["spine3"], cameras=cameras, pixels=pixels,
        confidence=np.ones(pixels.shape[:2]), joint_names=endpoints, support_timeline=timeline,
        support_mapping={"screenLeft": "left", "screenRight": "right"})
    seed = problem.initial.copy()
    seed[0] += .08
    correction = problem.common_translation_directions(seed).sum(axis=1)
    names = payload["jointNames"]
    keys = np.arange(n)

    def observe(value):
        candidate = problem.materialize(value)
        points = sample_rig(candidate["fixedRig"], keys, wrap=True)
        equipment = candidate["equipmentConstraints"]
        palms = equipment_attachment_points(candidate, points, names)
        targets = sample_shared_object_contacts(equipment["sharedObject"], keys, wrap=True)
        roots = points[:, names.index("pelvis")]
        curvature = 2*roots - np.roll(roots, 1, axis=0) - np.roll(roots, -1, axis=0)
        return np.linalg.norm(curvature), np.array([palms[k]-targets[k] for k in endpoints])

    before_curve, before_grip = observe(seed)
    after_curve, after_grip = observe(seed + correction)
    assert after_curve < before_curve
    np.testing.assert_allclose(after_grip, before_grip, atol=1e-10)


def test_serialized_hard_rows_detect_fractional_shoe_and_source_regression():
    payload, timeline, cameras, pixels, endpoints = fixture()
    payload["loop"] = {"enabled": True}
    problem = SourceCoupledInference(
        payload, basis=np.ones((len(pixels), 1)), owners=["spine3"],
        cameras=cameras, pixels=pixels, confidence=np.ones(pixels.shape[:2]),
        joint_names=endpoints, support_timeline=timeline,
        support_mapping={"screenLeft": "left", "screenRight": "right"})
    seed = json.loads(json.dumps(problem.materialize(problem.initial), allow_nan=False))
    # A global translation changes the rendered shoe surface but preserves its
    # geometry, grasp-relative positions and the retained support evidence.
    candidate = copy.deepcopy(seed)
    for coordinates in candidate["fixedRig"]["coordinates"]:
        coordinates[1] -= .1
    for frame in candidate["frames"]:
        for xyz in frame["joints"].values():
            xyz[1] -= .1
    for pose in candidate["equipmentConstraints"]["sharedObject"]["poses"]:
        pose["translation"][1] -= .1

    def replay(artifact, sample_offset=0.):
        margins = problem.materialized_hard_contract_margins(
            artifact, subdivisions=4, sample_offset=sample_offset, source_baseline=seed)
        cuts = np.cumsum([count for _, count in problem.hard_row_layout])
        return dict(zip((name for name, _ in problem.hard_row_layout),
                        np.split(margins, cuts[:-1]), strict=True))

    before, after = replay(seed), replay(candidate)
    for side in ("left", "right"):
        label = f"shoe_vertex_floor:{side}"
        np.testing.assert_allclose(after[label][1::4], before[label][1::4] - .1)
    assert after["source_pixel_rms"].item() < 0.
    assert min(after["source_pixel_peak"]) < 0.
    for offset in (0., .5):
        root_rows = replay(seed, offset)["root_continuity"]
        report = validate_rig_playback(seed, subdivisions=4, sample_offset=offset)
        quality = report["loopMotionDiscontinuity"]["rootContinuity"]
        assert len(root_rows) == 4 * len(seed["frames"])
        assert min(root_rows) == pytest.approx(
            quality["limitMetersAt30Hz"] - quality["maximumSecondDifferenceMetersAt30Hz"])
    candidate["frames"][0]["sourceFrameIndex"] -= 1
    with pytest.raises(ValueError, match="changed source evidence or playback clock"):
        replay(candidate)


def test_fractional_screen_feeds_back_new_material_shoe_floor_crossing(tmp_path, monkeypatch):
    from time import monotonic
    from exercise_motion_pkg import coupled_solver_execution as execution

    payload, timeline, cameras, pixels, endpoints = fixture()
    payload["loop"] = {"enabled": True}
    problem = SourceCoupledInference(
        payload, basis=np.ones((len(pixels), 1)), owners=["spine3"],
        cameras=cameras, pixels=pixels, confidence=np.ones(pixels.shape[:2]),
        joint_names=endpoints, support_timeline=timeline,
        support_mapping={"screenLeft": "left", "screenRight": "right"})

    def consume(initial, separate, linearize, *, trial_guard, exact_guard_cuts, bounds,
                **options):
        assert not trial_guard(initial + .2)
        cuts = exact_guard_cuts(initial, bounds)
        assert cuts is not None
        _, slopes = cuts
        assert np.any(np.isclose(slopes[:, 0], -1.))
        events = [json.loads(line) for line in (tmp_path / "phases.jsonl").read_text().splitlines()]
        screen = next(event for event in events if event["event"] == "collocated_clearance_screen")
        assert any(witness["family"].startswith("shoe_vertex_floor:")
                   for witness in screen["exactFeedback"])
        assert not any(event["event"] == "serialized_conic_guard" for event in events)
        return {"value": initial}

    monkeypatch.setattr(execution, "bounded_conic_restoration", consume)
    floor = problem.initial[-1]
    problem.restore_conic_contract(
        problem.initial, ([floor - .25], [floor + .25]), monotonic() + 60,
        execution.SolverEvidence(tmp_path), parameter_indices=[problem.initial.size - 1],
        audit_clearance_band=.025, screen_fractional_clearance=True)


def test_reviewed_object_enclosure_is_independent_of_wrist_pixels():
    payload, timeline, cameras, pixels, endpoints = fixture()
    shared = payload["equipmentConstraints"]["sharedObject"]
    shared.update(
        hypothesisSchemaVersion=1, sourceBinding=payload["sourceObjectBinding"],
        sourceObservations={"observations": [
            {"candidateFrameIndex": 0, "originalFrameIndex": 100,
             "sourceTimeSec": 0., "implementRegionXYXY": (5., 5., 15., 15.)}
        ]})
    shared["poses"][0]["translation"] = [.2, .2, 0.]
    problem = SourceCoupledInference(
        payload, basis=np.ones((len(pixels), 1)), owners=["spine3"],
        cameras=cameras, pixels=pixels, confidence=np.ones(pixels.shape[:2]),
        joint_names=endpoints, support_timeline=timeline,
        support_mapping={"screenLeft": "left", "screenRight": "right"})
    seed = json.loads(json.dumps(problem.materialize(problem.initial), allow_nan=False))
    problem.pixels[:] += 100
    np.testing.assert_array_equal(problem._object_source_margins(seed), [[5.] * 4])
    trial = copy.deepcopy(seed)
    trial["equipmentConstraints"]["sharedObject"]["poses"][0]["translation"][0] += .2
    rows = problem.materialized_hard_contract_margins(trial, subdivisions=4)
    by_label = dict(zip(
        (name for name, _ in problem.hard_row_layout),
        np.split(rows, np.cumsum([count for _, count in problem.hard_row_layout])[:-1]),
        strict=True))
    np.testing.assert_array_equal(by_label["source_object_center_enclosure"], [15., 5., -5., 5.])
    trial["equipmentConstraints"]["sharedObject"]["sourceObservations"]["observations"][0][
        "implementRegionXYXY"][2] += 10
    with pytest.raises(ValueError, match="changed object source evidence"):
        problem._object_source_margins(trial)


def test_solid_head_enclosures_are_unordered_and_independent_of_implement_center():
    payload, timeline, cameras, pixels, endpoints = fixture()
    shared = payload["equipmentConstraints"]["sharedObject"]
    shared.update(
        hypothesisSchemaVersion=1, sourceBinding=payload["sourceObjectBinding"],
        sourceObservations={"observations": [{
            "candidateFrameIndex": 0, "originalFrameIndex": 100, "sourceTimeSec": 0.,
            "implementRegionXYXY": [-7., -7., 7., 7.],
            "headRegionsXYXY": [[4., -1., 6., 1.], [-6., -1., -4., 1.]],
        }]},
        solidGeometry={
            "version": 1, "provenance": "inferred", "inferenceBasis": "test capsule union",
            "capsules": [dict(role="head", start=[x, 0., 0.], end=[x, 0., 0.],
                              radiusMeters=.01) for x in (-.1, .1)],
        })
    problem = SourceCoupledInference(
        payload, basis=np.ones((len(pixels), 1)), owners=["spine3"],
        cameras=cameras, pixels=pixels, confidence=np.ones(pixels.shape[:2]),
        joint_names=endpoints, support_timeline=timeline,
        support_mapping={"screenLeft": "left", "screenRight": "right"})
    seed = problem.materialize(problem.initial)
    np.testing.assert_allclose(problem._object_source_margins(seed), [[7.]*4 + [1.]*8],
                               atol=1e-12, rtol=0.)
    seed["equipmentConstraints"]["sharedObject"]["poses"][0]["quaternionXYZW"] = [
        0., 0., np.sqrt(.5), np.sqrt(.5)]
    margins = problem._object_source_margins(seed)
    np.testing.assert_array_equal(margins[0, :4], [7.]*4)
    assert margins[0, 4:].min() < -3.


@pytest.mark.parametrize("mapped", [False, True])
def test_conic_callbacks_protect_new_source_peak_and_bind_observations(
        tmp_path, monkeypatch, mapped):
    import hashlib
    import json
    from time import monotonic
    from exercise_motion_pkg import coupled_solver_execution as execution

    payload, timeline, cameras, pixels, endpoints = fixture()
    confidence = np.ones(pixels.shape[:2])
    confidence[-1, -1] = 0.
    problem = SourceCoupledInference(
        payload, basis=np.ones((len(pixels), 1)), owners=["spine3"],
        cameras=cameras, pixels=pixels, confidence=confidence,
        joint_names=endpoints, support_timeline=timeline,
        support_mapping={"screenLeft": "left", "screenRight": "right"})
    seed = problem.materialize(problem.initial)
    _, depth = problem._source_key_observations(seed)
    assert len(depth) == pixels.size // 2 - 1
    keys = sample_rig(seed["fixedRig"], np.arange(len(pixels)), wrap=True)
    projected = problem._project_source_keys(keys)
    problem.pixels[problem.visible] = problem._project_visible(projected, problem.visible)
    problem.pixels[0, :, 0] += [-10., 9.9]
    monkeypatch.setattr(problem, "require_grasp_object_surface", lambda *_: None)

    def exercise_callbacks(initial, separate, linearize, *, trial_guard,
                           model_step_guard, **kwargs):
        if mapped:
            basis, lower, upper = kwargs["chart_trust_box"](initial, .004)
            np.testing.assert_array_equal(basis, mapping)
            np.testing.assert_allclose(lower, -.004 * scales)
            np.testing.assert_allclose(upper, .004 * scales)
        baseline = separate(initial)
        model = linearize(initial)
        family, count = model["row_layout"][-1]
        assert family == "visible_source_peak" and count == len(depth)
        if mapped:
            witness_family, witness_count = model["row_layout"][-2]
            assert witness_family == "rigid_spacing_audit_witness"
            assert witness_count > len(seed["frames"])
            assert np.all(baseline[-count-witness_count:-count] >= 0.)
        np.testing.assert_array_equal(model["margins"], baseline)
        np.testing.assert_allclose(baseline[-count:][:2], [0., .1], atol=1e-12)
        residual, derivative, limit = model["rms_envelope"]
        np.testing.assert_array_equal(residual, problem._source_key_observations(seed)[0].ravel())
        assert derivative.shape == (2*count, initial.size)
        assert limit == pytest.approx(np.linalg.norm(residual))
        trial = initial - .004
        rows = separate(trial)
        assert rows[-count] > 0. and rows[-count + 1] < 0.
        assert model_step_guard(model, np.zeros_like(initial))
        # A finite rounded linear model is not an independent source veto;
        # the signed source rows and serialized trial guard reject this trial.
        assert model_step_guard(model, trial - initial)
        assert not trial_guard(trial)
        receipt = next(event for event in map(
            json.loads, (tmp_path / "phases.jsonl").read_text().splitlines())
            if event["event"] == "serialized_conic_guard")
        serialized = (tmp_path / receipt["serializedCandidate"]).read_bytes()
        assert hashlib.sha256(serialized).hexdigest() == receipt["serializedCandidateSha256"]
        assert not json.loads(serialized)["accepted"]
        problem.confidence[0, 0] *= .5
        with pytest.raises(ValueError, match="identity changed"):
            separate(initial)
        return {"value": initial}

    monkeypatch.setattr(execution, "bounded_conic_restoration", exercise_callbacks)
    mapping = np.eye(problem.initial.size)[:, :1]
    scales = np.linspace(.5, 2., problem.initial.size)
    options = (dict(parameter_basis=mapping, chart_coordinate_scales=scales,
                    model_subdivisions=4, protect_audit_spacing=True)
               if mapped else dict(parameter_indices=[0]))
    bounds = ((problem.initial - .01, problem.initial + .01)
              if mapped else ([-.01], [.01]))
    problem.restore_conic_contract(
        problem.initial, bounds, monotonic() + 90,
        execution.SolverEvidence(tmp_path), **options)


def test_conic_rejects_nonmatching_shifted_articulation_feedback(tmp_path, monkeypatch):
    from time import monotonic

    from exercise_motion_pkg import coupled_solver_execution as execution, rig_playback

    payload, timeline, cameras, pixels, endpoints = fixture()
    problem = SourceCoupledInference(
        payload, basis=np.ones((len(pixels), 1)), owners=["spine3"],
        cameras=cameras, pixels=pixels, confidence=np.ones(pixels.shape[:2]),
        joint_names=endpoints, support_timeline=timeline,
        support_mapping={"screenLeft": "left", "screenRight": "right"})
    seed = problem.materialize(problem.initial)
    source = problem._source_key_observations(seed)
    monkeypatch.setattr(problem, "_source_key_observations", lambda _: source)
    monkeypatch.setattr(problem, "require_grasp_object_surface", lambda *_: None)
    witness = "physical:repair_articulation_distortion:left_knee"

    def replay_report(candidate, *, subdivisions, sample_offset=0., dense_margins_out):
        trial = candidate["fixedRig"]["coordinates"] != seed["fixedRig"]["coordinates"]
        count = len(candidate["frames"])
        clock = dict(knotTimes=[i / 30. for i in range(count)], fps=30.,
                     cyclic=True, sampleOffset=sample_offset)
        rows = []
        if sample_offset:
            dense_margins_out[witness] = np.full(count * subdivisions, .001)
            if trial:
                dense_margins_out[witness][0] = -.002
                rows = [["dense", witness, 0],
                        ["physical", "repair_articulation_distortion", "left_knee", None, 0]]
        return {"admissionChecks": {"storedPose": True, "physical": False},
                "failedAdmissionRows": rows, "passed": False, "admissionClock": clock,
                "sampleCount": count * subdivisions, "subdivisions": subdivisions}

    def exercise_callbacks(initial, separate, linearize, *, trial_guard, exact_guard_cuts,
                           bounds, **kwargs):
        assert not trial_guard(initial + .004)
        # The fabricated consumer row does not match the production sparse
        # articulation kernel. Its secant must never enter the conic model.
        assert exact_guard_cuts(initial, bounds) is None
        return {"value": initial}

    monkeypatch.setattr(rig_playback, "validate_rig_playback", replay_report)
    monkeypatch.setattr(execution, "bounded_conic_restoration", exercise_callbacks)
    problem.restore_conic_contract(
        problem.initial, ([-.01], [.01]), monotonic() + 90,
        execution.SolverEvidence(tmp_path), parameter_indices=[0],
        audit_clearance_band=.025, model_subdivisions=2)


def test_inferred_grasp_materializes_through_coupled_attachment():
    from exercise_motion_pkg.equipment_constraints import (
        bind_inferred_grasp, equipment_attachment_points, sample_shared_object_contacts)
    from exercise_motion_pkg.equipment_grasp_inference import infer_fixed_grasp_contacts
    payload, timeline, cameras, pixels, endpoints = fixture()
    payload["equipmentConstraints"]["sharedObject"]["solidGeometry"] = dict(
        version=1, provenance="inferred", inferenceBasis="synthetic capsule",
        capsules=[dict(start=[4, 0, 0], end=[4, 1, 0], radiusMeters=.01)])
    bound = bind_inferred_grasp(payload, {
        name: dict(side=side, triangle=0, barycentric=[.2, .3, .5])
        for name, side in zip(endpoints, ("left", "right"))},
        orientation_uncertainty_radians=np.pi, contact_uncertainty_meters=.02)
    fitted, evidence = infer_fixed_grasp_contacts(
        payload, dict(zip(endpoints, ("left", "right"))))
    assert set(fitted) == set(endpoints)
    assert evidence["topology"] == "one_fixed_material_triangle_per_hand"
    assert not evidence["feasibilityEstablished"]
    assert all(abs(sum(c["barycentric"])-1) < 1e-12 for c in fitted.values())
    n = len(payload["frames"])
    problem = SourceCoupledInference(
        bound, basis=np.ones((n, 1)), owners=["spine3", "left_shoulder"],
        cameras=cameras, pixels=pixels, confidence=np.ones(pixels.shape[:2]),
        joint_names=endpoints, support_timeline=timeline,
        support_mapping={"screenLeft": "left", "screenRight": "right"},
        conditional_object_attachment=True)
    value = problem.initial.copy()
    value[:3] = [.01, -.02, .03]
    candidate = json.loads(json.dumps(problem.materialize(value)))
    points = sample_rig(candidate["fixedRig"], np.arange(n), wrap=True)
    anchors = equipment_attachment_points(candidate, points, payload["jointNames"])
    targets = sample_shared_object_contacts(
        candidate["equipmentConstraints"]["sharedObject"], np.arange(n), wrap=True)
    np.testing.assert_allclose(anchors[endpoints[0]]-targets[endpoints[0]],
                               -(anchors[endpoints[1]]-targets[endpoints[1]]), atol=1e-12)
    assert candidate["sourceObjectBinding"] == payload["sourceObjectBinding"]
    assert candidate["inferredSupportTimeline"] == timeline
    assert np.isfinite(problem.residual(value)).all()
    margins = problem.hard_contract_margins(value, subdivisions=64, reuse_samples=False)
    offset = 0
    for label, count in problem.hard_row_layout:
        if label == "hand_continuous_certificate":
            np.testing.assert_array_equal(margins[offset:offset+count], [-1.])
            break
        offset += count
    else:
        pytest.fail("actual hard contract omitted continuous grasp gate")
    assert not candidate["accepted"]


def test_material_floor_seeds_cover_distant_near_ties_without_raising_the_floor():
    from exercise_motion_pkg.source_coupled_inference import _material_contact_floor_witnesses

    layout = (("dense:objectNonHandSurface:1", 5), ("attachment:left_wrist", 2))
    margins = np.array([-.060, -.0599999, -.050, -.059998, -.059999, 2e-6, 8e-6])
    assert list(_material_contact_floor_witnesses(layout, margins, limit=2)) == [
        ("dense:objectNonHandSurface:1", 0, 0, -.060),
        ("dense:objectNonHandSurface:1", 4, 4, -.060),
        ("attachment:left_wrist", 0, 5, 2e-6),
        ("attachment:left_wrist", 1, 6, 2e-6),
    ]


def test_typed_cut_identity_preserves_failed_intercept_and_sampling_domain():
    from exercise_motion_pkg.source_coupled_inference import _guard_plane_margin

    playback = _GuardCutKey(
        "serialized_playback", False, (7, .5), "shoe_vertex_floor:right",
        54, "right")
    coupled = _GuardCutKey(
        "serialized_coupled", True, (7, .5), "shoe_vertex_floor:right",
        54, "right")
    other_base = _GuardCutKey(
        "serialized_coupled", True, (7, .5), "shoe_vertex_floor:right",
        54, "right", "different")
    assert playback != coupled
    assert coupled != other_base

    failed_margin, floor = -.060, 0.
    plane_margin = _guard_plane_margin(failed_margin, floor, .003)
    assert plane_margin == pytest.approx(-.003)
    # Signed plane distance must require g·step >= .003; it cannot represent
    # the failed witness as a passing nonnegative clearance.
    assert -plane_margin > 0.
    assert _guard_plane_margin(.01, 0., .003) == pytest.approx(.007)


def test_authorized_contact_overlap_is_not_a_zero_penetration_solver_row(tmp_path, monkeypatch):
    from exercise_motion_pkg.equipment_constraints import (
        bind_inferred_grasp, sampled_grasp_collision, validate_grip)
    payload, timeline, cameras, pixels, endpoints = fixture()
    shared = payload["equipmentConstraints"]["sharedObject"]
    a, b = [shared["localContacts"][name] for name in endpoints]
    shared["solidGeometry"] = dict(version=1, provenance="inferred",
        inferenceBasis="synthetic shaft and head",
        capsules=[dict(start=a, end=b, radiusMeters=.01),
                  dict(start=a, end=a, radiusMeters=.02)])
    bound = bind_inferred_grasp(payload, {
        name: dict(side=side, triangle=0, barycentric=[1., 0., 0.])
        for name, side in zip(endpoints, ("left", "right"))},
        orientation_uncertainty_radians=np.pi, contact_uncertainty_meters=.02,
        contact_mesh_overlap_allowed=True)
    problem = SourceCoupledInference(
        bound, basis=np.ones((len(payload["frames"]), 1)), owners=["spine3"],
        cameras=cameras, pixels=pixels, confidence=np.ones(pixels.shape[:2]),
        joint_names=endpoints, support_timeline=timeline,
        support_mapping={"screenLeft": "left", "screenRight": "right"},
        conditional_object_attachment=True)
    events = []
    class Evidence:
        def event(self, *args, **kwargs):
            events.append((args, kwargs))
    problem.require_grasp_object_surface(problem.initial, Evidence())
    assert events[0][1]["objectContactsCompatible"]
    candidate = problem.materialize(problem.initial)
    cursors = np.arange(len(payload["frames"]), dtype=float)
    points = sample_rig(candidate["fixedRig"], cursors, wrap=True)
    report = validate_grip(points, payload["jointNames"], candidate["equipmentConstraints"],
        cursors=cursors, frame_count=len(cursors), wrap=True,
        source_binding=candidate["sourceObjectBinding"], payload=candidate,
        display_shoulder_width=.4)
    solid = report["solidContact"]
    assert solid["maximumSurfacePenetrationMeters"] > 0
    assert solid["maximumUnpermittedPenetrationMeters"] == 0
    assert solid["passed"] and solid["continuousTimeEstablished"]
    assert not solid["completeNonpenetrationEstablished"]
    assert all(row["authorizedContactOverlap"] for row in solid["penetrationLocations"])
    assert {row["primitiveIndex"] for row in solid["penetrationLocations"]} == {0, 1}
    solver_contact = sampled_grasp_collision(
        candidate, points, payload["jointNames"], cursors, wrap=True,
        include_authorized_witnesses=False)
    assert solver_contact["surfaceChecks"] == 0
    for field in ("maximumUnpermittedPenetrationMeters", "continuousTimeEstablished"):
        assert solver_contact[field] == solid[field]
    margins = problem.hard_contract_margins(problem.initial, subdivisions=4)
    offset = 0
    for label, count in problem.hard_row_layout:
        if label == "hand_surface_penetration":
            np.testing.assert_array_equal(margins[offset:offset+count], [0.])
            break
        offset += count
    else:
        pytest.fail("missing collision contract")

    # Hand overlap permission must not suppress near-boundary non-hand rows
    # sampled on independent clocks outside the optimization grid.
    from time import monotonic
    from exercise_motion_pkg import coupled_solver_execution as solver

    problem.payload["equipmentConstraints"]["sharedObject"]["solidGeometry"][
        "requiresNonHandClearance"] = True

    probes = []
    replay = problem.materialized_hard_contract_margins

    def record_probe(*args, **kwargs):
        probes.append(kwargs.get("reuse_samples"))
        return replay(*args, **kwargs)

    monkeypatch.setattr(problem, "materialized_hard_contract_margins", record_probe)

    def consume(initial, separate, linearize, **options):
        count = len(probes)
        assert not options["trial_guard"](initial.copy())
        assert len(probes) == count  # Byte-identical checkpoint is not a new trial.
        baseline = separate(initial)
        count = len(probes)
        np.testing.assert_array_equal(separate(initial.copy()), baseline)
        assert len(probes) == count  # No repeated body-mesh construction at the base.
        layout = dict(linearize(initial)["row_layout"])
        assert "dense:objectNonHandSurface:0" in layout
        assert "shoe_vertex_floor:left:audit_witness" in layout
        floors, gradients = options["initial_guard_cuts"](
            initial, options["bounds"])
        assert len(floors) and np.all(floors >= 0.)
        assert gradients.shape == (len(floors), len(initial))
        # A perturbation must use the same frozen witness identities.
        shifted = separate(initial + 1e-6)
        assert shifted.size == baseline.size
        return dict(value=initial, margins=baseline, accepted=[], admitted=False)

    monkeypatch.setattr(solver, "bounded_conic_restoration", consume)
    problem.restore_conic_contract(
        problem.initial, (-.01, .01), monotonic() + 60,
        solver.SolverEvidence(tmp_path), parameter_basis=np.eye(problem.initial.size)[:, :1],
        chart_coordinate_scales=np.ones_like(problem.initial),
        model_subdivisions=1, audit_clearance_band=.1, contact_driven=True)
    events = [json.loads(line) for line in (tmp_path / "phases.jsonl").read_text().splitlines()]
    receipt = next(event for event in events if event["event"] == "serialized_coupled_row_identity")
    assert any(event["event"] == "serialized_conic_duplicate_checkpoint" for event in events)
    assert receipt["clearanceAuditWitnesses"]["dense:objectNonHandSurface:0"] > len(cursors)
    assert receipt["clearanceAuditWitnesses"]["shoe_vertex_floor:left"] > len(cursors)
    assert not any("graspClearance" in key for key in receipt["clearanceAuditWitnesses"])
    preload = next(event for event in events
                   if event["event"] == "conic_exact_clearance_feedback" and event["preloaded"])
    assert {tuple(row["grid"]) for row in preload["witnesses"]} == {(64, 0.), (127, .5)}
    assert False in probes and True in probes  # Exact audit and proposal paths stay separate.


def test_object_scale_preserves_solid_contact_geometry_and_source():
    payload, timeline, cameras, pixels, endpoints = fixture()
    shared = payload["equipmentConstraints"]["sharedObject"]
    contact = np.array(shared["localContacts"][endpoints[0]])
    shared["solidGeometry"] = dict(
        version=1, provenance="inferred", inferenceBasis="synthetic tangent sphere",
        capsules=[dict(start=(contact + [.03, 0, 0]).tolist(),
                       end=(contact + [.03, 0, 0]).tolist(), radiusMeters=.03)])
    original = copy.deepcopy(payload)
    problem = SourceCoupledInference(
        payload, basis=np.ones((len(payload["frames"]), 1)), owners=["spine3"],
        cameras=cameras, pixels=pixels, confidence=np.ones(pixels.shape[:2]),
        joint_names=endpoints, support_timeline=timeline,
        support_mapping={"screenLeft": "left", "screenRight": "right"})
    value = problem.initial.copy()
    value[-2] = np.log(.5)
    result = problem.materialize(value)
    scaled = result["equipmentConstraints"]["sharedObject"]
    sphere = scaled["solidGeometry"]["capsules"][0]
    assert sphere["radiusMeters"] == pytest.approx(.015)
    assert np.linalg.norm(np.array(scaled["localContacts"][endpoints[0]]) -
                          sphere["start"]) == pytest.approx(sphere["radiusMeters"])
    assert scaled["poses"] == shared["poses"]
    assert scaled["attachmentToleranceMeters"] == shared["attachmentToleranceMeters"]
    assert result["sourceObjectBinding"] == payload["sourceObjectBinding"]
    assert [f["sourceTimeSec"] for f in result["frames"]] == [
        f["sourceTimeSec"] for f in payload["frames"]]
    assert result["fixedRig"]["coordinates"] == payload["fixedRig"]["coordinates"]
    assert payload == original
    assert not result["accepted"]
    # Legacy hypotheses retain their lack of solid evidence.
    del problem.payload["equipmentConstraints"]["sharedObject"]["solidGeometry"]
    assert "solidGeometry" not in problem.materialize(value)["equipmentConstraints"]["sharedObject"]


def test_conditional_attachment_keeps_source_and_uses_production_body():
    from time import monotonic
    from exercise_motion_pkg.equipment_constraints import sample_shared_object_contacts
    payload, timeline, cameras, pixels, endpoints = fixture()
    n = len(payload["frames"])
    problem = SourceCoupledInference(
        payload, basis=np.ones((n, 1)), owners=["spine3", "left_shoulder"],
        cameras=cameras, pixels=pixels, confidence=np.ones(pixels.shape[:2]),
        joint_names=endpoints, support_timeline=timeline,
        support_mapping={"screenLeft": "left", "screenRight": "right"},
        conditional_object_attachment=True)
    value = problem.initial.copy()
    value[:3] = [.1, -.02, .03]
    result = json.loads(json.dumps(problem.materialize(value)))
    shared = result["equipmentConstraints"]["sharedObject"]
    contacts = sample_shared_object_contacts(shared, np.arange(n), wrap=True)
    points = sample_rig(result["fixedRig"], np.arange(n), wrap=True)
    residuals = [contacts[name]-points[:, payload["jointNames"].index(name)]
                 for name in endpoints]
    np.testing.assert_allclose(residuals[0], -residuals[1], atol=1e-12)
    np.testing.assert_array_equal(problem.pixels, pixels)
    assert result["sourceObjectBinding"] == payload["sourceObjectBinding"]
    assert result["inferredSupportTimeline"] == timeline
    assert [f["sourceTimeSec"] for f in result["frames"]] == [
        f["sourceTimeSec"] for f in payload["frames"]]
    assert shared["conditionalAttachment"]["twistObserved"] is False
    # Keyframe elimination is not a substitute for interpolated production gates.
    margins = problem.hard_contract_margins(value, subdivisions=64, reuse_samples=False)
    assert np.isfinite(margins).all()
    assert not result["accepted"]
    # Force a rigid-spacing deficit without changing the observation clock or
    # allowing the proposal to resize the object to match the body.
    value[-2] = .15
    direction = problem.spacing_geometry_direction(
        value, coefficient_radius=.01, deadline=monotonic()+15.)
    assert np.max(abs(direction["direction"])) <= .01
    np.testing.assert_array_equal(direction["direction"][problem.pose_size:], 0.)
    cursors = np.arange(n * direction["subdivisions"]) / direction["subdivisions"]
    assert len(cursors) == len(direction["baseSpacingResiduals"])
    moved = problem.materialize(value + direction["direction"])
    points = sample_rig(moved["fixedRig"], cursors, wrap=True)
    left, right = [payload["jointNames"].index(name) for name in endpoints]
    actual = (np.linalg.norm(points[:, left] - points[:, right], axis=1)
              - moved["equipmentConstraints"]["distanceMeters"])
    assert np.linalg.norm(actual) < np.linalg.norm(direction["baseSpacingResiduals"])
    np.testing.assert_allclose(actual, direction["predictedSpacingResiduals"], atol=1e-4)
    assert direction["requiresFullProductionValidation"]


@pytest.mark.parametrize("depth", [0., -1., np.nan, np.inf])
def test_projection_domain_rejects_visible_invalid_depth_not_occlusion(depth):
    projected = np.array([[1., 2., depth], [2., 4., 2.]])
    with pytest.raises(ValueError, match="positive finite depth"):
        SourceCoupledInference._project_visible(projected, np.array([True, True]))
    np.testing.assert_array_equal(
        SourceCoupledInference._project_visible(projected, np.array([False, True])),
        [[1., 2.]])


@pytest.mark.parametrize("loop_enabled", [False, True])
def test_restoration_sample_reuse_and_restricted_chart_preserve_full_contract(loop_enabled):
    payload, timeline, cameras, pixels, endpoints = fixture()
    payload["loop"] = {"enabled": loop_enabled}
    n = len(payload["frames"])
    phase = np.linspace(-1., 1., n)
    problem = SourceCoupledInference(
        payload, basis=np.c_[np.ones(n), phase, 1-phase**2],
        owners=["spine3", "left_ankle", "right_ankle"],
        cameras=cameras, pixels=pixels, confidence=np.ones(pixels.shape[:2]),
        joint_names=endpoints, support_timeline=timeline,
        support_mapping={"screenLeft": "left", "screenRight": "right"})
    selected = problem.restoration_parameter_indices()
    mask = np.isin(np.arange(problem.pose_size), selected).reshape(problem.chart.initial.shape)
    assert mask[:, :6].all()  # All root modes retain global dependencies.
    assert mask[0, 6:9].all() and not mask[1:, 6:9].any()
    assert mask[:, 9:].all()  # Bilateral heel-pivot modes are not frozen.
    assert np.isin(np.arange(problem.pose_size, len(problem.initial)), selected).all()
    for amplitude in (0., -.08, .08):
        value = problem.initial.copy()
        value[selected] = amplitude * np.sin(np.arange(len(selected))+1)
        expected = problem.hard_contract_margins(value, subdivisions=4, reuse_samples=False)
        layout = problem.hard_row_layout
        actual = problem.hard_contract_margins(value, subdivisions=4)
        assert problem.hard_row_layout == layout
        np.testing.assert_array_equal(actual, expected)
        ids, vectors = problem.hard_norm_constraints
        length = np.linalg.norm(vectors[:, :3], axis=1)
        np.testing.assert_allclose(
            np.minimum(vectors[:, 4]-length, length-vectors[:, 3]),
            actual[ids], atol=1e-14)
    # Identity sentinels must still execute even when foot samples are reused.
    problem.timeline["sourceBinding"] = {}
    with pytest.raises(ValueError, match="identity mismatch"):
        problem.hard_contract_margins(problem.initial, subdivisions=4)


def test_temporal_mode_lift_preserves_serialized_playback_and_localizes_correction():
    payload, timeline, cameras, pixels, endpoints = fixture()
    n = len(payload["frames"])
    problem = SourceCoupledInference(
        payload, basis=np.ones((n, 1)), owners=["spine3", "left_ankle"],
        cameras=cameras, pixels=pixels, confidence=np.ones(pixels.shape[:2]),
        joint_names=endpoints, support_timeline=timeline,
        support_mapping={"screenLeft": "left", "screenRight": "right"})
    value = np.linspace(-.001, .001, problem.initial.size)
    mode = np.eye(n)[:, :1]
    expanded, lifted, embedding = problem.with_additional_temporal_modes(value, mode)
    baseline = json.loads(json.dumps(problem.materialize(value), allow_nan=False))
    lifted_payload = json.loads(json.dumps(expanded.materialize(lifted), allow_nan=False))
    assert baseline == lifted_payload
    assert validate_rig_playback(baseline, subdivisions=64) == validate_rig_playback(
        lifted_payload, subdivisions=64)
    assert np.linalg.matrix_rank(embedding) == value.size
    probe = lifted.copy()
    probe[problem.pose_size] += .001
    moved = expanded.materialize(probe)
    np.testing.assert_array_equal(expanded.source_times, problem.source_times)
    delta = (np.asarray(moved["fixedRig"]["coordinates"]) -
             np.asarray(baseline["fixedRig"]["coordinates"]))
    np.testing.assert_allclose(delta[:, 0], .001 * mode[:, 0], atol=1e-14)
    np.testing.assert_array_equal(delta[:, 1:], 0.)
    with pytest.raises(ValueError, match="full column rank"):
        problem.with_additional_temporal_modes(value, problem.basis)


def test_restoration_sample_reuse_across_socket_guard_boundary():
    from exercise_motion_pkg.rig_playback import (
        _native_sampling_rig, sample_rig_coordinates, sample_rig_pose_coordinates)

    effects = []
    for neck_rotation in (None, [.1, -.2, -1.]):
        payload, timeline, cameras, pixels, endpoints = fixture()
        payload["loop"] = {"enabled": True}
        rig = payload["fixedRig"]
        if neck_rotation is not None:
            slot = 3 + 3*rig["rotationJointNames"].index("neck")
            for row in rig["coordinates"]:
                row[slot:slot+3] = neck_rotation
        n = len(payload["frames"])
        problem = SourceCoupledInference(
            payload, basis=np.ones((n, 1)), owners=["left_ankle", "right_ankle"],
            cameras=cameras, pixels=pixels, confidence=np.ones(pixels.shape[:2]),
            joint_names=endpoints, support_timeline=timeline,
            support_mapping={"screenLeft": "left", "screenRight": "right"})
        candidate = problem.materialize(problem.initial)
        sampling = _native_sampling_rig(candidate)
        cursors = np.arange(n*4)/4
        raw = sample_rig_coordinates(sampling, cursors, wrap=True)
        guarded = sample_rig_pose_coordinates(sampling, cursors, wrap=True)
        effects.append(bool(np.any(abs(raw-guarded) > 1e-10)))
        np.testing.assert_array_equal(
            problem.hard_contract_margins(problem.initial, subdivisions=4),
            problem.hard_contract_margins(problem.initial, subdivisions=4, reuse_samples=False))
    assert effects == [False, True]


@pytest.mark.parametrize("bound", [None, True, -1., np.nan, np.inf])
def test_callback_requires_explicit_depth_uncertainty(bound):
    payload, timeline, cameras, pixels, endpoints = fixture()
    payload["equipmentConstraints"]["sharedObject"]["modelAssumptions"] = {
        "depthErrorMeters": bound}
    with pytest.raises(ValueError, match="depth uncertainty required"):
        SourceCoupledInference(
            payload, basis=np.ones((len(payload["frames"]), 1)), owners=["spine3"],
            cameras=cameras, pixels=pixels, confidence=np.ones(pixels.shape[:2]),
            joint_names=endpoints, support_timeline=timeline,
            support_mapping={"screenLeft": "left", "screenRight": "right"})


def test_signed_support_rows_match_independent_consumer_and_unknown_intervals():
    from exercise_motion_pkg.source_support_timeline import (
        inferred_support_samples, validate_inferred_support)
    payload, timeline, cameras, pixels, endpoints = fixture()
    problem = SourceCoupledInference(
        payload, basis=np.ones((len(payload["frames"]), 1)), owners=["spine3"],
        cameras=cameras, pixels=pixels, confidence=np.ones(pixels.shape[:2]),
        joint_names=endpoints, support_timeline=timeline,
        support_mapping={"screenLeft": "left", "screenRight": "right"})
    candidate = problem.materialize(problem.initial)
    cursors = np.arange(len(payload["frames"]) * 64) / 64
    errors, rises = inferred_support_samples(candidate, cursors)
    report = validate_inferred_support(candidate, cursors, contact_limit=.003)
    assert len(errors) == 2  # Isolated reviewed endpoints do not bridge unknowns.
    assert report["evaluatedMaterialSamples"] == len(errors)
    assert report["passed"] == bool(
        np.all(.003 - errors >= 0) and np.all(.003 + errors >= 0)
        and np.all(rises >= 0))
    changed = copy.deepcopy(candidate)
    changed["renderFloorY"] += .01
    shifted, _ = inferred_support_samples(changed, cursors)
    np.testing.assert_allclose(shifted, errors - .01, atol=1e-14)


def test_hard_rows_use_playback_knot_only_structure_policy():
    payload, timeline, cameras, pixels, endpoints = fixture()
    problem = SourceCoupledInference(
        payload, basis=np.ones((len(payload["frames"]), 1)), owners=["spine3"],
        cameras=cameras, pixels=pixels, confidence=np.ones(pixels.shape[:2]),
        joint_names=endpoints, support_timeline=timeline,
        support_mapping={"screenLeft": "left", "screenRight": "right"})
    margins = problem.hard_contract_margins(problem.initial, subdivisions=2)
    layout = dict(problem.hard_row_layout)
    assert layout["anatomy:anatomy_torso_bend:spine1"] == len(payload["frames"])
    assert layout["attachment:left_wrist"] == 2 * len(payload["frames"])
    np.testing.assert_array_equal(
        problem.hard_contract_margins(problem.initial, subdivisions=2), margins)


def test_real_callback_occlusion_identity_and_object_attachment():
    payload, timeline, cameras, pixels, endpoints = fixture()
    pixels[0, 0] = np.nan
    confidence = np.ones(pixels.shape[:2])
    confidence[0, 0] = 0.
    p = SourceCoupledInference(
        payload, basis=np.ones((len(payload["frames"]), 1)), owners=["spine3"],
        cameras=cameras, pixels=pixels, confidence=confidence, joint_names=endpoints,
        support_timeline=timeline, support_mapping={"screenLeft": "left", "screenRight": "right"})
    assert np.isfinite(p.residual(p.initial)).all()
    candidate = p.materialize(p.initial)
    nonzero = p.initial.copy()
    nonzero[:p.pose_size] = .2
    guarded = p.materialize(nonzero)
    stored = np.asarray([[f["joints"][n] for n in guarded["jointNames"]]
                         for f in guarded["frames"]])
    np.testing.assert_allclose(stored, sample_rig(
        guarded["fixedRig"], np.arange(len(stored)), wrap=True), atol=1e-12)
    report = validate_rig_playback(candidate)
    assert report["inferredSupport"]["required"]
    assert not report["inferredSupport"]["sourceAdmissionEstablished"]
    invalid = copy.deepcopy(candidate)
    invalid["sourceObjectBinding"]["clockSha256"] = "c"*64
    invalid_support = validate_rig_playback(invalid)["inferredSupport"]
    assert not invalid_support["passed"]
    assert "identity mismatch" in invalid_support["reason"]
    before = report["equipment"]["attachment"]["maximumErrorMeters"]
    moved = p.initial.copy()
    moved[p.pose_size] = 1.
    changed = p.materialize(moved)
    after = validate_rig_playback(changed)["equipment"]["attachment"]["maximumErrorMeters"]
    assert after > before+.5
    assert not validate_rig_playback(changed)["equipment"]["passed"]
    np.testing.assert_array_equal(candidate["fixedRig"]["coordinates"], changed["fixedRig"]["coordinates"])
    assert np.linalg.norm(p.residual(moved)-p.residual(p.initial)) > 1
    assert [f["sourceTimeSec"] for f in candidate["frames"]] == [
        f["sourceTimeSec"] for f in payload["frames"]]
    p.timeline["sourceBinding"]["clockSha256"] = "c"*64
    with pytest.raises(ValueError, match="identity mismatch"):
        p.residual(p.initial)


def test_support_transitions_unknowns_and_deferred_authority():
    payload, timeline, *_ = fixture()
    assert all(f["provenance"] == "unknown" for f in timeline["frames"][1:-1])
    n = len(payload["frames"])
    feet = {s: {"heel": np.tile([0., .1, 0.], (n, 1)),
                "toe": np.zeros((n, 3))} for s in ("left", "right")}
    args = dict(frames=payload["frames"], source_binding=payload["sourceObjectBinding"])
    mapping = {"screenLeft": "left", "screenRight": "right"}
    np.testing.assert_allclose(support_height_margins(timeline, feet, mapping, **args), [.1, .1])
    feet["left"]["heel"][1:-1, 1] = -100.
    np.testing.assert_allclose(support_height_margins(timeline, feet, mapping, **args), [.1, .1])
    observation = copy.deepcopy(timeline["observations"][0])
    observation["provenance"] = "deferred"
    with pytest.raises(ValueError, match="reviewed pixels"):
        build_support_timeline(payload["frames"], [observation],
                               source_binding=payload["sourceObjectBinding"])
    middle = copy.deepcopy(timeline["observations"][0])
    middle.update(sourceFrameIndex=102, sourceTimeSec=2/30.)
    inferred = build_support_timeline(
        payload["frames"], [*timeline["observations"], middle],
        source_binding=payload["sourceObjectBinding"])
    assert inferred["frames"][1]["provenance"] == "inferred_between_reviewed_exposures"
    assert inferred["frames"][1]["screenLeft"] == "heel_raised"
    assert inferred["frames"][3]["provenance"] == "unknown"


def test_playback_socket_uses_posed_siblings_and_preserves_head_orientation():
    from scipy.spatial.transform import Rotation
    from exercise_motion_pkg.rig_playback import (
        decode_rig, sample_rig_coordinates, sample_rig_pose_coordinates)
    from exercise_motion_pkg.physical_validation import (
        anatomical_structure_residuals, SOCKET_ALIGNMENT_MAX_LATERAL_RATIO)

    payload, *_ = fixture()
    rig = payload["fixedRig"]
    slots = {name: 3+3*i for i, name in enumerate(rig["rotationJointNames"])}
    coordinates = np.asarray(rig["coordinates"])
    # Rotate the complete chest group far from its neutral collar plane.
    for name in ("neck", "left_collar", "right_collar"):
        coordinates[:, slots[name]:slots[name]+3] = [.4, .2, .8]
    rig["coordinates"] = coordinates.tolist()
    cursors = np.arange(len(coordinates)*64)/64
    raw = sample_rig_coordinates(rig, cursors, wrap=True)
    guarded = sample_rig_pose_coordinates(rig, cursors, wrap=True)
    np.testing.assert_array_equal(guarded, raw)
    # Independently articulated neck must still be clamped in the posed plane.
    coordinates[:, slots["neck"]:slots["neck"]+3] = [.1, -.2, -1.]
    rig["coordinates"] = coordinates.tolist()
    raw = sample_rig_coordinates(rig, cursors, wrap=True)
    guarded = sample_rig_pose_coordinates(rig, cursors, wrap=True)
    points = decode_rig(rig, guarded)
    residuals, labels = anatomical_structure_residuals(points, rig["jointNames"], signed=True)
    assert residuals[:, labels.index("anatomy_socket_alignment:neck")].max() <= 0.
    assert SOCKET_ALIGNMENT_MAX_LATERAL_RATIO > 0.
    def head_orientation(q):
        return (Rotation.from_rotvec(q[:, slots["neck"]:slots["neck"]+3])
                * Rotation.from_rotvec(q[:, slots["head"]:slots["head"]+3])).as_matrix()
    np.testing.assert_allclose(head_orientation(raw), head_orientation(guarded), atol=1e-14)
    for name in ("left_collar", "right_collar"):
        np.testing.assert_array_equal(guarded[:, slots[name]:slots[name]+3],
                                      raw[:, slots[name]:slots[name]+3])
