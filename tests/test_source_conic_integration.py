"""Production chart/serialized consumer coverage, without expensive motion fitting."""
from time import monotonic

import numpy as np
import pytest

from test_source_coupled_inference import fixture
from exercise_motion_pkg.source_coupled_inference import SourceCoupledInference
from exercise_motion_pkg.coupled_solver_execution import SolverEvidence


def test_coarse_probe_retains_shifted_root_witness_and_named_identity(monkeypatch):
    import hashlib
    import json
    from pathlib import Path
    from exercise_motion_pkg.source_coupled_inference import NativeRestorationProbe
    from exercise_motion_pkg.projected_trajectory_fit import _native_probe_values

    directory = Path(__file__).parents[1] / ".scratch/wood-minimal-discriminator"
    digest = "599ead4c7624e6c8ec648c2202889cb439716515c2a0fec45d1c806c1114a856"
    path = directory / "full-operand-parallel-solve" / f"trial-{digest}.json"
    if not path.is_file():
        pytest.skip("retained shifted-witness fixture unavailable")
    monkeypatch.syspath_prepend(str(directory))
    from derivative_parallel_audit import load

    source, seed, target, _ = load()
    raw = path.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == digest
    payload = json.loads(raw)
    probe = NativeRestorationProbe(
        source, seed, target, seed, grids=((4, 0.), (7, .5)), independent=True)
    witnesses = probe.failing_witnesses(payload)
    roots = [row for row in witnesses
             if row["family"] == "root_continuity" and row["subdivisions"] == 7]
    worst = min(roots, key=lambda row: row["scaledMargin"])
    assert worst["candidateSha256"] == digest
    assert worst["domain"] == "rendered"
    assert worst["cursor"] == pytest.approx(17.928571428571427)
    assert .003 * worst["scaledMargin"] == pytest.approx(-.012660816, abs=1e-9)
    first = _native_probe_values(probe, *probe(payload), True)
    second = _native_probe_values(probe, *probe(json.loads(raw)), True)
    assert first[1] == second[1]
    np.testing.assert_array_equal(first[0], second[0])
    assert probe.failing_witnesses(payload) == witnesses
    assert any(row["family"] == "conditioned_source_target" for row in witnesses)
    coarse_rows = probe(payload)[0]
    coarse_blocks = {}
    start = 0
    for subdivisions, offset, family, count in source.joint_row_identity:
        coarse_blocks[subdivisions, offset, family] = coarse_rows[start:start+count]
        start += count
    adaptive = NativeRestorationProbe(
        source, seed, target, seed, independent=True, material_samples=True,
        witness_grids=((4, 0.), (7, .5)))
    before = adaptive(payload)[0]
    generation = adaptive.generate_constraints(payload)
    assert generation["addedGrids"] == [(4, 0.), (7, .5)]
    assert generation["witnesses"] == witnesses
    after, norms, rms = adaptive(payload)
    assert len(after) > len(before)
    assert len(norms[0]) > 0 and rms
    start = 0
    compared = set()
    for subdivisions, offset, family, count in source.joint_row_identity:
        key = (subdivisions, offset, family)
        if key in coarse_blocks:
            np.testing.assert_array_equal(after[start:start+count], coarse_blocks[key])
            compared.add(key)
        if (subdivisions, offset, family) == (7, .5, "root_continuity"):
            assert after[start + worst["familyRow"]] == worst["scaledMargin"]
        start += count
    assert compared == coarse_blocks.keys()
    assert adaptive.generate_constraints(payload)["addedGrids"] == []
    assert adaptive.witnesses
    # Changed source authority cannot silently inherit accumulated constraints.
    adaptive.target = target.copy()
    adaptive.target.flat[0] += 1e-4
    with pytest.raises(ValueError, match="witness source authority changed"):
        adaptive(payload)


def test_registered_temporal_operands_match_real_hard_contract_columns(monkeypatch):
    import hashlib
    import json
    import pickle
    from pathlib import Path

    root = Path(__file__).parents[1]
    directory = root / ".scratch/wood-minimal-discriminator"
    receipt_path = directory / "all-key-contact-axes-01/result.json"
    if not receipt_path.is_file():
        pytest.skip("registered native replay fixture unavailable")
    receipt = json.loads(receipt_path.read_bytes())
    raw = (directory / f"episode-fade-{receipt['seedSha256']}.json").read_bytes()
    request = (root / ".scratch/wood-second-repetition-current/"
               "object-extra-fit-review-v2334/extended-request.pkl").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == receipt["seedSha256"]
    assert hashlib.sha256(request).hexdigest() == receipt["requestSha256"]
    source = pickle.loads(request)
    candidate = json.loads(raw)
    rows = source.materialized_hard_contract_margins(
        candidate, subdivisions=2, sample_offset=0.,
        require_native_material=True, source_baseline=candidate,
        material_sample_rows=True)
    operands, labels = source.hard_temporal_operands
    temporal, actual_labels = operands.evaluate()
    assert tuple(actual_labels) == labels
    offset = 0
    seen = []
    for label, count in source.hard_row_layout:
        if label in labels:
            np.testing.assert_array_equal(rows[offset:offset+count],
                                          temporal[:, labels.index(label)])
            seen.append(label)
        offset += count
    assert tuple(seen) == labels and offset == len(rows)
    spatial_model, spatial_labels = source.hard_spatial_operands
    spatial, actual_labels = spatial_model.evaluate()
    assert actual_labels == spatial_labels
    offset = 0
    expected = []
    for label, count in source.hard_row_layout:
        if label in spatial_labels:
            expected.extend(rows[offset:offset+count])
        offset += count
    np.testing.assert_array_equal(spatial[:, 0], expected)
    from exercise_motion_pkg.source_coupled_inference import NativeRestorationProbe

    class FullOperandRouteReached(Exception):
        pass

    def full_coordinates(probe, chart, state, **options):
        assert probe.source is source
        assert chart.count == len(candidate["frames"])
        assert state.shape == (chart.count, len(chart.limits))
        assert not state.any()
        assert options["workers"] == 2
        raise FullOperandRouteReached

    monkeypatch.setattr(NativeRestorationProbe, "restore_full_coordinates", full_coordinates)
    with pytest.raises(FullOperandRouteReached):
        source.restore_contact_consistent_trajectory(
            candidate, deadline=monotonic()+1, trajectory_target=source.problem.reference,
            native_only=True, native_joint=True, native_all_keys=True,
            native_full_operands=True, native_derivative_workers=2)
    with pytest.raises(ValueError, match="full operands require"):
        source.restore_contact_consistent_trajectory(
            candidate, deadline=monotonic(), trajectory_target=source.problem.reference,
            native_full_operands=True)


def test_elastic_source_rms_cone_rejects_transverse_tangent_improvement(monkeypatch):
    from pathlib import Path
    from scipy.sparse import csr_matrix
    runtime = Path(__file__).parents[1] / ".scratch/v2053-astra-movement-plan/conic-deps"
    if runtime.is_dir():
        monkeypatch.syspath_prepend(str(runtime))
    pytest.importorskip("clarabel")
    from exercise_motion_pkg.coupled_solver_execution import conic_restoration_direction

    # The tangent predicts that x=1 closes the deficit. The actual residual
    # [2-x, 10*x] makes that motion worse; its norm has a small interior minimum.
    result = conic_restoration_direction(
        np.array([-1.]), csr_matrix([[1.]]), np.array([False]), np.array([0]),
        np.array([], dtype=int), np.empty((0, 5)), np.empty((0, 5, 1)),
        np.array([0.]), np.array([1.]), seconds=5.,
        rms_envelope=(np.array([2., 0.]), np.array([[-1.], [10.]]), 1., 0))
    assert result["diagnostics"]["status"] == "Solved"
    assert abs(result["step"][0] - 2./101.) < 1e-5
    assert result["diagnostics"]["objective"] > .98
    assert result["diagnostics"]["primalViolation"] < 1e-8


def test_multiple_source_rms_cones_keep_passing_pixel_bound(monkeypatch):
    from pathlib import Path
    from scipy.sparse import csr_matrix
    runtime = Path(__file__).parents[1] / ".scratch/v2053-astra-movement-plan/conic-deps"
    if runtime.is_dir():
        monkeypatch.syspath_prepend(str(runtime))
    pytest.importorskip("clarabel")
    from exercise_motion_pkg.coupled_solver_execution import conic_restoration_direction

    # Relative source wants x=1; the pixel residual permits only x<=.2.
    # Its tangent at zero is nonrestrictive (upper bound x<=2).
    envelopes = (
        (np.array([2.]), np.array([[-1.]]), 1., 0),
        (np.array([1., 0.]), np.array([[-1.], [3.]]), 1., 1),
    )
    args = (np.array([-1., 0.]), csr_matrix([[1.], [1.]]),
            np.array([False, True]), np.array([0, 1]), np.array([], dtype=int),
            np.empty((0, 5)), np.empty((0, 5, 1)), np.array([0.]), np.array([1.]))
    result = conic_restoration_direction(*args, rms_envelopes=envelopes, seconds=5.)
    assert result["diagnostics"]["status"] == "Solved"
    assert abs(result["step"][0] - .2) < 1e-6
    assert result["diagnostics"]["primalViolation"] < 1e-8
    with pytest.raises(ValueError, match="production row"):
        conic_restoration_direction(*args, rms_envelopes=(envelopes[1], envelopes[1]))


@pytest.mark.parametrize("linear_comparator", [False, True])
def test_sparse_material_vector_derivatives_match_dense_cones(monkeypatch, linear_comparator):
    from pathlib import Path
    from scipy.sparse import csr_matrix
    from exercise_motion_pkg.coupled_solver_execution import conic_restoration_direction

    runtime = Path(__file__).parents[1] / ".scratch/v2053-astra-movement-plan/conic-deps"
    if runtime.is_dir():
        monkeypatch.syspath_prepend(str(runtime))
    pytest.importorskip("clarabel")
    vectors = np.array([[2., 0., 0., .1, 1.], [.5, 0., 0., .2, 1.]])
    derivatives = np.zeros((2, 5, 2))
    derivatives[0, :3] = [[-1., 0.], [0., 2.], [0., 0.]]
    derivatives[1, 0] = [-.1, 0.]
    derivatives[1, 3] = [0., .2]
    derivatives[1, 4] = [.1, 0.]
    margins = np.array([-1., .3])
    options = dict(seconds=5.)
    if linear_comparator:
        options["support_steps"] = [np.zeros(2), np.array([.5, .2])]
    else:
        options["rms_envelopes"] = [(np.array([.1, 0.]), np.eye(2), .9)]

    def solve(value, sparse_rms=False):
        kwargs = dict(options)
        if sparse_rms and not linear_comparator:
            kwargs["rms_envelopes"] = [(np.array([.1, 0.]), csr_matrix(np.eye(2)), .9)]
        return conic_restoration_direction(
            margins, csr_matrix([[1., 0.], [-.1, -.2]]),
            np.array([False, True]), np.array([0, 1]), np.array([0, 1]),
            vectors, value, np.array([0., -.2]), np.array([1., .2]), **kwargs)

    dense = solve(derivatives)
    sparse = solve(csr_matrix(derivatives.reshape(10, 2)), sparse_rms=True)
    np.testing.assert_allclose(sparse["solution"], dense["solution"], atol=1e-10, rtol=0.)
    assert sparse["diagnostics"]["primalViolation"] < 1e-8
    if not linear_comparator:
        assert sparse["diagnostics"]["matrixNonzeros"] == dense["diagnostics"]["matrixNonzeros"]


def test_source_conic_probe_keeps_fixed_controls_and_steps_inward_at_bound():
    from exercise_motion_pkg.source_coupled_inference import _bounded_probe_jacobian

    def probe(point):
        assert point[0] == 0.
        assert -1. <= point[1] <= 0.
        return np.array([3. * point[1], -4. * point[1]])

    jacobian = _bounded_probe_jacobian(
        probe, np.zeros(2), ([0., -1.], [0., 0.]), np.zeros(2))
    np.testing.assert_array_equal(jacobian, [[0., 3.], [0., -4.]])


def problem_fixture():
    payload, timeline, cameras, pixels, endpoints = fixture()
    return SourceCoupledInference(
        payload, basis=np.ones((len(payload["frames"]), 1)),
        owners=["left_ankle", "right_ankle"], cameras=cameras, pixels=pixels,
        confidence=np.ones(pixels.shape[:2]), joint_names=endpoints,
        support_timeline=timeline,
        support_mapping={"screenLeft": "left", "screenRight": "right"})


def test_source_materializer_updates_inherited_object_phase_without_losing_rates():
    from copy import deepcopy
    from exercise_motion_pkg.material_phase_playback import (
        compile_periodic_object_phase, sample_phase_track, source_binding,
    )
    from exercise_motion_pkg.equipment_constraints import sample_shared_object_contacts

    problem = problem_fixture()
    problem.payload["sourcePoseCameraReference"] = {
        "sourcePose": {"sourceVideoSha256": "a" * 64}}
    for index, frame in enumerate(problem.payload["frames"]):
        frame.update(sourceFrameIndex=index, sourceTimeSec=index / 30)
    shared = problem.payload["equipmentConstraints"]["sharedObject"]
    count = len(shared["poses"])
    rates = np.zeros((count, 6))
    rates[:, 0] = .003
    shared["materialPhaseTrack"] = compile_periodic_object_phase(
        shared["poses"], rates, source_binding(problem.payload))
    original = deepcopy(shared)
    control = problem.initial.copy()
    control[problem.object_slice.start] = .01
    candidate = problem.materialize(control)
    changed = candidate["equipmentConstraints"]["sharedObject"]
    cursors = (np.arange(count * 3) + .5) / 3
    before = sample_shared_object_contacts(original, cursors, wrap=True)
    after = sample_shared_object_contacts(changed, cursors, wrap=True)
    for name in before:
        np.testing.assert_allclose(after[name] - before[name],
                                   np.tile([.01, 0., 0.], (len(cursors), 1)), atol=1e-10)
    velocities = [
        sample_phase_track(item["materialPhaseTrack"], np.arange(count),
                           wrap=True, count=count, width=7, with_velocity=True)[1]
        for item in (original, changed)]
    np.testing.assert_allclose(velocities[1], velocities[0], atol=1e-10)
    assert shared == original


def test_native_key_publication_recompiles_body_phase_before_sampling():
    from exercise_motion_pkg.material_phase_playback import (
        compile_periodic_body_phase, periodic_body_phase_rate_offsets,
    )
    from exercise_motion_pkg.source_coupled_inference import _publish_native_candidate_keys
    from exercise_motion_pkg.rig_playback import sample_rig_coordinates

    problem = problem_fixture()
    candidate = problem.payload
    fixed = candidate["fixedRig"]
    before = np.asarray(fixed["coordinates"])
    rates = np.zeros_like(before)
    rates[:, 0] = .003
    fixed["materialPhaseTrack"] = compile_periodic_body_phase(before, rates, {})
    after = before.copy()
    after[:, 0] += .01
    published = _publish_native_candidate_keys(candidate, problem.problem.rig, before, after)
    np.testing.assert_allclose(
        sample_rig_coordinates(fixed, np.arange(len(after)), wrap=True), after, atol=1e-10)
    np.testing.assert_allclose(periodic_body_phase_rate_offsets(
        fixed["materialPhaseTrack"], after), rates, atol=1e-10)
    np.testing.assert_allclose(
        published[:, problem.problem.rig.root, 0],
        after[:, 0], atol=1e-10)


def test_registered_closed_chart_couples_body_object_keys_and_rates():
    import hashlib
    import json
    import pickle
    from pathlib import Path
    from exercise_motion_pkg.projected_trajectory_fit import ContactConsistentTrajectory
    from exercise_motion_pkg.equipment_constraints import (
        equipment_attachment_points, sample_shared_object_contacts,
    )
    from exercise_motion_pkg.material_phase_playback import validate_periodic_body_phase_keys_and_tangents
    from exercise_motion_pkg.rig_playback import _native_sampling_rig, sample_rig

    root = Path(__file__).parents[1]
    evidence = root / ".scratch/wood-astra-coupled/bounded-interval-balanced-replay.json"
    if not evidence.is_file():
        pytest.skip("registered closed-trajectory fixture unavailable")
    receipt = json.loads(evidence.read_bytes())
    review = root / ".scratch/wood-second-repetition-current/object-extra-fit-review-v2334"
    raw = (review / "direct-collocation" / f"candidate-{receipt['seedSha256']}.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == receipt["seedSha256"]
    source = pickle.loads((review / "extended-request.pkl").read_bytes())
    original = json.loads(raw)
    _, _, camera_axes = np.linalg.svd(source.cameras[0, :2, :3])
    depth_axis = camera_axes[-1]
    chart = ContactConsistentTrajectory(
        original, source.problem.rig, object_depth_axis=depth_axis)
    controls = chart.initial.copy()
    controls[:, 0] = .001
    controls[:, 2 * chart.body_width] = .001
    controls[3, 2 * chart.body_width + 6] = .0002
    controls[:, chart.uncertainty_start] = .0001
    controls[:, chart.uncertainty_start + 1] = .002
    axis_start = 2 * chart.body_width + 12 + len(chart.contacts)
    for index, keys in enumerate(chart.support_keys.values()):
        controls[keys, axis_start + 3*index] = .002
    candidate = chart.materialize(controls)
    validate_periodic_body_phase_keys_and_tangents(candidate)
    keys = np.arange(chart.count)
    points = sample_rig(_native_sampling_rig(candidate), keys, wrap=True)
    palms = equipment_attachment_points(candidate, points, source.problem.rig.names)
    goals = sample_shared_object_contacts(candidate["equipmentConstraints"]["sharedObject"],
                                         keys, wrap=True)
    original_goals = sample_shared_object_contacts(
        original["equipmentConstraints"]["sharedObject"], keys, wrap=True)
    for name in chart.contacts:
        np.testing.assert_allclose(palms[name], goals[name], atol=1e-8, rtol=0.)
        # A grip-axis roll moves the solid, not its named contact chord.
        np.testing.assert_allclose(
            goals[name] - original_goals[name],
            np.broadcast_to(np.array([.001, 0., 0.]) + .0001*depth_axis, goals[name].shape),
            atol=1e-8, rtol=0.)
    assert "materialPhaseTrack" in candidate["fixedRig"]
    assert "materialPhaseTrack" in candidate["equipmentConstraints"]["sharedObject"]
    for field in ("sourceObjectBinding", "sourceFootSupportEvidence", "sourcePoseCameraReference",
                  "nativeFootGeometry", "inferredSupportTimeline"):
        assert candidate.get(field) == original.get(field)
    assert candidate["fixedRig"]["offsets"] == original["fixedRig"]["offsets"]
    for side, keys in chart.support_keys.items():
        before, after = (item["fixedRig"]["contactFootTracks"][side]
                         for item in (original, candidate))
        assert before["episodes"] == after["episodes"]
        if len(keys):
            assert before["directions"] != after["directions"]
    assert not candidate["accepted"]
    assert original == json.loads(raw)


def test_native_material_proof_vetoes_strict_anchor_boundary_and_missing_coverage():
    from exercise_motion_pkg.controlled_motion import (
        KEYFRAME_CONTACT_LIMIT_METERS, native_material_contact_verdict,
    )
    from exercise_motion_pkg.source_coupled_inference import _native_material_proof_margins

    required = {"keyframeStationarySampleCount": 1, "playbackStationarySampleCount": 2}
    measured = {**required, "available": True, "sampleCount": 3,
                "keyframeStationaryMaximumErrorMeters": KEYFRAME_CONTACT_LIMIT_METERS,
                "playbackStationaryMaximumErrorMeters": .002}
    proof = native_material_contact_verdict(measured, required=required)
    rows = _native_material_proof_margins("registered", proof)
    prefix = "native_material:registered:"
    assert rows[prefix+"keyframe_stationary_material_xyz"][0] < 0.
    assert rows[prefix+"playback_stationary_material_xyz"][0] > 0.
    assert rows[prefix+"native_material_sample_count"] == [0.]

    proof = native_material_contact_verdict({**measured, "sampleCount": 1}, required=required)
    assert _native_material_proof_margins("registered", proof)[
        prefix+"native_material_sample_count"][0] < 0.


def test_registered_body_phase_rejects_velocity_jump_with_same_source_keys():
    from exercise_motion_pkg.material_phase_playback import (
        compile_periodic_body_phase, source_binding, validate_periodic_body_phase_keys_and_tangents,
    )

    q = [[0., 0., 0., 0., 0., 0.], [.01, 0., 0., 0., 0., 0.],
         [.02, 0., 0., 0., 0., 0.]]
    payload = {"frames": [{"sourceFrameIndex": 44+i, "sourceTimeSec": (44+i)/30} for i in range(3)],
               "loop": {"enabled": True},
               "sourcePoseCameraReference": {"sourcePose": {"sourceVideoSha256": "a"*64}},
               "fixedRig": {"rotationJointNames": ["pelvis"], "coordinates": q}}
    rates = np.zeros((3, 6))
    rates[1, [0, 4]] = [.01, .1]
    phase = compile_periodic_body_phase(q, rates, source_binding(payload))
    payload["fixedRig"]["materialPhaseTrack"] = phase
    validate_periodic_body_phase_keys_and_tangents(payload)

    phase["coefficients"][0][1][0] -= .01
    phase["coefficients"][0][2][0] += .01  # no change to either pose at the interval ends
    with pytest.raises(ValueError, match="velocity discontinuity"):
        validate_periodic_body_phase_keys_and_tangents(payload)


def test_periodic_object_rates_preserve_odd_winding_and_physical_seam():
    from scipy.spatial.transform import Rotation

    from exercise_motion_pkg.material_phase_playback import (
        compile_periodic_object_phase, sample_phase_track, source_binding,
        validate_rigid_object_phase,
    )

    count = 8
    keyed_rotation = Rotation.from_euler("z", np.arange(count) * (360 / count), degrees=True)
    poses = [{"translation": [0., 0., 0.], "quaternionXYZW": q.tolist()}
             for q in keyed_rotation.as_quat()]
    shared = dict(poses=poses, geometryProvenance="inferred", inferenceBasis="fixture",
                  localContacts={"left": [1., 0., 0.], "right": [-1., 0., 0.]})
    payload = dict(frames=[dict(sourceFrameIndex=i, sourceTimeSec=i/30) for i in range(count)],
                   loop={"enabled": True},
                   sourcePoseCameraReference={"sourcePose": {"sourceVideoSha256": "a"*64}},
                   equipmentConstraints={"sharedObject": shared})
    rates = np.zeros((count, 6))
    binding = source_binding(payload)
    base = compile_periodic_object_phase(poses, rates, binding)
    rates[0] = [.01, .02, .03, -.2, .1, .3]
    edited = compile_periodic_object_phase(poses, rates, binding)
    shared["materialPhaseTrack"] = edited
    validate_rigid_object_phase(payload)
    keys = sample_phase_track(edited, np.arange(count), wrap=True, count=count, width=7)
    np.testing.assert_allclose(Rotation.from_quat(keys[:, 3:]).as_matrix(),
                               keyed_rotation.as_matrix(), atol=1e-12)
    seam = [0., count - 1e-8]
    velocities = [sample_phase_track(phase, seam, wrap=True, count=count, width=7,
                                     with_velocity=True)[1] for phase in (base, edited)]
    np.testing.assert_allclose(velocities[1] - velocities[0],
                               np.tile(rates[0], (2, 1)), atol=1e-8)


def test_periodic_socket_compilation_does_not_depend_on_python_playback_guard():
    from exercise_motion_pkg.material_phase_playback import (
        compile_periodic_body_phase, compile_socket_safe_periodic_body, source_binding,
        validate_periodic_body_phase_keys_and_tangents,
    )
    from exercise_motion_pkg.rig_playback import sample_rig_coordinates, sample_rig_pose_coordinates

    names = ["pelvis", "neck", "head", "left_collar", "right_collar"]
    q, rates = np.zeros((4, 12)), np.zeros((4, 12))
    q[:, 8] = [.24, -.25, .26, -.23]
    q[:, 0] = [.0, .02, .04, .02]
    rig = {"jointNames": names, "rotationJointNames": names[:3],
           "parents": [-1, 0, 1, 0, 0],
           "offsets": [[0., 0., 0.], [0., .09, 0.], [0., .08, 0.],
                       [-.13, 0., 0.], [.13, 0., 0.]],
           "coordinates": q.tolist()}
    payload = {"frames": [{"sourceFrameIndex": 44+i, "sourceTimeSec": (44+i)/30} for i in range(4)],
               "loop": {"enabled": True}, "fixedRig": rig,
               "sourcePoseCameraReference": {"sourcePose": {"sourceVideoSha256": "a"*64}}}
    binding = source_binding(payload)
    rig["materialPhaseTrack"] = compile_periodic_body_phase(q, rates, binding)
    cursors = (np.arange(4*127)+.5)/127.
    raw = sample_rig_coordinates(rig, cursors, wrap=True)
    guarded = sample_rig_pose_coordinates(rig, cursors, wrap=True)
    assert abs(raw-guarded).max() > .02

    packed, phase = compile_socket_safe_periodic_body(rig, q, rates, binding)
    rig.update(coordinates=packed.tolist(), materialPhaseTrack=phase)
    validate_periodic_body_phase_keys_and_tangents(payload)
    np.testing.assert_array_equal(packed[:, :6], q[:, :6])
    np.testing.assert_array_equal(sample_rig_coordinates(rig, cursors, wrap=True),
                                  sample_rig_pose_coordinates(rig, cursors, wrap=True))


def test_native_candidate_transports_stored_forearm_material_roll():
    from copy import deepcopy

    from exercise_motion_pkg.body_surface_geometry import playback_arm_surface_binding
    from exercise_motion_pkg.source_coupled_inference import _publish_native_candidate_keys

    problem = problem_fixture()
    payload = deepcopy(problem.payload)
    rig = problem.problem.rig
    old = np.asarray(payload["fixedRig"]["coordinates"])
    changed = old.copy()
    wrist = rig.names.index("right_wrist")
    slot = rig.slots[wrist]
    changed[:, slot] += .24
    forearm = "right_elbow->right_wrist"
    foot = "right_ankle->right_foot"
    previous_axis = np.array([0., 0., 1.])
    for frame in payload["frames"]:
        frame["boneSides"] = {forearm: previous_axis.tolist(), foot: [1., 0., 0.]}
    points = _publish_native_candidate_keys(payload, rig, old, changed)
    material = playback_arm_surface_binding(
        payload["frames"], points, rig.names, np.arange(len(points)), wrap=True)
    expected = rig.global_rotations(changed)[wrist] @ np.swapaxes(
        rig.global_rotations(old)[wrist], -1, -2) @ previous_axis
    assert not np.allclose(expected, previous_axis)
    np.testing.assert_allclose(material["limbSides"][forearm], expected, atol=1e-12)
    assert all(f["boneSides"][foot] == [1., 0., 0.] for f in payload["frames"])


def test_periodic_proposal_keeps_scale_and_floor_outside_the_search(tmp_path, monkeypatch):
    from exercise_motion_pkg import coupled_solver_execution as solver

    payload, timeline, cameras, pixels, endpoints = fixture()
    payload["renderFloorY"] = -.8
    problem = SourceCoupledInference.periodic(
        payload, owners=["left_ankle", "right_ankle"], cameras=cameras, pixels=pixels,
        confidence=np.ones(pixels.shape[:2]), joint_names=endpoints,
        support_timeline=timeline,
        support_mapping={"screenLeft": "left", "screenRight": "right"})

    def supervise(actual, seed, bounds, **options):
        assert actual is problem
        assert not actual.conditional_object_attachment
        assert options["require_final_replay"] and options["screen_fractional_clearance"]
        np.testing.assert_array_equal(options["parameter_indices"], np.arange(len(seed) - 2))
        assert seed[-2] == 0.
        assert actual.materialize(seed)["renderFloorY"] == payload["renderFloorY"]
        _, upper = bounds
        for controls, channels in ((upper[:actual.pose_size], actual.chart.channels),
                                   (upper[actual.pose_size:], 6)):
            assert np.max(np.abs(actual.basis) @ controls.reshape(-1, channels)) <= .1
        return {"admitted": False}

    monkeypatch.setattr(solver, "supervise_source_conic", supervise)
    assert not problem.restore_periodic_proposal(
        directory=tmp_path, runtime=tmp_path, seconds=30, memory_limit_bytes=8 << 30,
        control_limits=.1, radius=.01, audit_clearance_band=.025)["admitted"]


@pytest.mark.parametrize("contact_first", [False, True])
def test_registered_child_reaches_periodic_producer_before_stock_plant(tmp_path, monkeypatch, contact_first):
    import json
    import pickle
    from pathlib import Path

    from exercise_motion_pkg.controlled_motion import (
        canonical_solver_input_digest, fit_controlled_motion,
    )
    from exercise_motion_pkg import coupled_solver_execution
    from exercise_motion_pkg.source_coupled_inference import RegisteredPeriodicProposal

    root = Path(__file__).parents[1] / ".scratch/wood-second-repetition-current"
    receipt = root / ("production-rolling-context-v2266/"
                      "rejected-fit-0e7dda-b0eaf6aabbe5-4cbd34.json")
    fixture_path = root / "production-relative-support-branch-dbe25c06/request.pkl"
    if not receipt.is_file() or not fixture_path.is_file():
        pytest.skip("local registered Woodchopper fixtures unavailable")
    source = json.loads(receipt.read_bytes())
    payload = source["solverInputPayload"]
    digest = canonical_solver_input_digest(payload)
    assert digest == source["solverInputPayloadDigest"]
    # Borrow fit hypotheses only, not the retained fitted rig, coordinates or
    # palm-binding result. The public fitter must construct its own fresh rig.
    retained = pickle.loads(fixture_path.read_bytes())["problem"].payload
    hypotheses = {key: retained[key] for key in
                  ("equipmentConstraints", "sourceObjectBinding", "inferredSupportTimeline")}
    hypotheses["equipmentConstraints"]["sharedObject"].pop("inferredGrasp")
    contract = RegisteredPeriodicProposal(
        digest, json.dumps(hypotheses, allow_nan=False).encode(),
        (("screenLeft", "right"), ("screenRight", "left")), (51, 79),
        str(tmp_path / "owned"), str(tmp_path), 8 << 30, contact_first=contact_first,
        native_joint_feasibility=contact_first)

    calls = []

    def supervised(problem, initial, bounds, **options):
        calls.append(options)
        active = options["parameter_indices"]
        assert 0 < len(active) < len(initial) - 2
        assert len(bounds[0]) == len(bounds[1]) == len(active)
        assert not {len(initial) - 2, len(initial) - 1}.intersection(active)
        candidate = problem.materialize(problem.initial)
        assert candidate["renderFloorY"] == payload["renderFloorY"]
        assert problem.registration_identity[0] == digest
        assert len(candidate["fixedRig"]["coordinates"]) == 56
        assert not problem.conditional_object_attachment
        shared = candidate["equipmentConstraints"]["sharedObject"]
        assert set(shared["inferredGrasp"]["contacts"]) == {"left_wrist", "right_wrist"}
        assert [row["originalFrameIndex"] for row in
                shared["sourceObservations"]["observations"]] == [44, 72, 99]
        assert problem.periodic_foot_axis_keys
        axis = problem.pose_size + problem.object_size
        controls = problem.initial.copy()
        controls[axis] = .01
        trial = problem.materialize(controls)
        before, after = (item["fixedRig"]["contactFootTracks"]["left"]
                         for item in (candidate, trial))
        assert before["episodes"] == after["episodes"]
        assert before["directions"][0] == after["directions"][0]
        assert before["directions"][19] != after["directions"][19]
        assert shared["poses"] == trial["equipmentConstraints"]["sharedObject"]["poses"]
        return {"admitted": False}

    monkeypatch.setattr(coupled_solver_execution, "supervise_source_conic", supervised)
    if contact_first:
        def construct(problem, **options):
            calls.append(("construct", options["deadline"]))
            return problem.materialize(problem.initial), {"fullReplayScreenPassed": False}

        def restore(problem, candidate, **options):
            from exercise_motion_pkg.equipment_constraints import sample_shared_object_contacts
            from exercise_motion_pkg.projected_trajectory_fit import NativeMaterialKeyTrajectory

            assert options["native_only"] is True
            assert options["native_joint"] is True
            assert options["source_baseline"]["sourceObjectBinding"] == candidate["sourceObjectBinding"]
            assert problem.registration_identity[-1] == (51, 79)
            blind = np.isin([f["sourceFrameIndex"] for f in candidate["frames"]], (51, 79))
            assert not problem.visible[blind].any()
            calls.append(("restore", options["deadline"]))
            chart = NativeMaterialKeyTrajectory(candidate, problem.problem.rig)
            changes = np.zeros((chart.count, chart.width + 6))
            changes[0, chart.width] = .01
            proposal = chart.materialize(changes)
            shared = candidate["equipmentConstraints"]["sharedObject"]
            edited = proposal["equipmentConstraints"]["sharedObject"]
            cursors = [0., .5, chart.count - .5]
            delta = (sample_shared_object_contacts(edited, cursors, wrap=True)["left_wrist"]
                     - sample_shared_object_contacts(shared, cursors, wrap=True)["left_wrist"])
            np.testing.assert_allclose(delta[:, 0], [.01, .005, .005], atol=1e-10)
            before, after = (
                problem.materialized_hard_contract_margins(
                    item, subdivisions=2, source_baseline=options["source_baseline"],
                    require_native_material=True, reuse_samples=False)
                for item in (candidate, proposal)
            )
            assert before.shape == after.shape
            assert np.any(np.abs(before - after) > 1e-6)
            plain_layout = problem.hard_row_layout
            detailed = problem.materialized_hard_contract_margins(
                proposal, subdivisions=2, source_baseline=options["source_baseline"],
                require_native_material=True, reuse_samples=False,
                material_sample_rows=True)
            def rows_by_name(values, layout):
                result, offset = {}, 0
                for name, count in layout:
                    result[name] = values[offset:offset + count]
                    offset += count
                assert offset == len(values)
                return result
            plain = rows_by_name(after, plain_layout)
            expanded = rows_by_name(detailed, problem.hard_row_layout)
            for name, values in plain.items():
                np.testing.assert_array_equal(expanded[name], values)
            sample_groups = {}
            for name, values in expanded.items():
                if name.startswith("native_material:") and ":sample:" in name:
                    sample_groups.setdefault(name.split(":sample:")[0], []).extend(values)
            assert sample_groups
            norm_ids, vectors = problem.hard_norm_constraints
            lengths = np.linalg.norm(vectors[:, :3], axis=1)
            np.testing.assert_allclose(
                detailed[norm_ids],
                np.minimum(vectors[:, 4] - lengths, lengths - vectors[:, 3]),
                atol=1e-14, rtol=0.)
            offset = 0
            for name, count in problem.hard_row_layout:
                if name.startswith("native_material:") and ":sample:" in name:
                    assert offset in norm_ids
                offset += count
            for name, values in sample_groups.items():
                np.testing.assert_allclose(min(values), plain[name][0], atol=1e-14, rtol=0.)
            return proposal, {"fullReplayScreenPassed": False, "admitted": False}

        monkeypatch.setattr(SourceCoupledInference, "construct_contact_first_seed", construct)
        monkeypatch.setattr(SourceCoupledInference, "restore_contact_consistent_trajectory", restore)
    _, report = fit_controlled_motion(
        payload, timeout_seconds=360 if contact_first else 30, periodic_proposal=contract)
    if contact_first:
        assert [call[0] for call in calls] == ["construct", "restore"], (
            report.get("reason"), report.get("error"))
        assert calls[0][1] < calls[1][1]
        assert report["reason"] == "contact_first_not_admitted", report.get("error", report)
        assert report["contactFirstConstruction"]["kind"] == "registered_native_material_keys"
        reloaded = json.loads(Path(report["periodicFinalReplay"]["candidatePath"]).read_bytes())
        assert "materialPhaseTrack" not in reloaded["fixedRig"]
        assert "materialPhaseTrack" not in reloaded["equipmentConstraints"]["sharedObject"]
        assert not report["periodicFinalReplay"]["grids"]
        assert not report["admitted"] and not report["applied"]
        return
    assert report["reason"] == "periodic_proposal_not_completed", report
    assert len(calls) == 1 and calls[0]["seconds"] > 0
    assert calls[0]["registered_contact_seed"]
    screen = report["periodicHypothesisScreen"]
    assert screen["grids"] == ((4, 0.), (11, .5))
    assert len(screen["branches"]) == 2 and not screen["admitted"]
    for first, second in zip(*screen["branches"], strict=True):
        assert first.keys() == second.keys()
        assert any(name.startswith("dense:objectNonHandSurface:") for name in first)
    assert not report["admitted"] and not report["applied"]
    assert "supportInitializationSeconds" not in report


def test_contact_first_handoff_rejects_replaced_replay_before_contextual_validation(tmp_path, monkeypatch):
    import hashlib
    import json
    from exercise_motion_pkg import controlled_motion
    from exercise_motion_pkg.source_coupled_inference import (
        RegisteredPeriodicProposal, admit_registered_contact_first_replay,
    )

    source = {"frames": []}
    original = b'{"frames":[]}'
    digest = hashlib.sha256(original).hexdigest()
    path = tmp_path / f"contact-first-{digest}.json"
    path.write_bytes(original + b" ")
    contract = RegisteredPeriodicProposal(
        controlled_motion.canonical_solver_input_digest(source), b"{}", (), (51, 79),
        str(tmp_path), str(tmp_path), 1 << 30, contact_first=True)
    replay = dict(candidatePath=str(path), candidateSha256=digest, finishedWithinBudget=True,
                  clockIdentity=(contract.source_digest, hashlib.sha256(b"{}").hexdigest(),
                                 (), (51, 79)),
                  grids=[dict(subdivisions=n, sampleOffset=shift, playbackPassed=True,
                              coupledPassed=True) for n, shift in ((64, 0.), (127, .5))])
    monkeypatch.setattr(controlled_motion, "validate_controlled_motion_candidate",
                        lambda *_, **__: pytest.fail("mutated bytes reached contextual validation"))
    result, report = admit_registered_contact_first_replay(
        source, source, {"periodicFinalReplay": replay}, contract, {}, timeout_seconds=30.,
        prepare_target=controlled_motion.prepare_registered_motion_target,
        validate_candidate=controlled_motion.validate_controlled_motion_candidate)
    assert result is source
    assert report["reason"] == "contact_first_contextual_binding_failed"
    assert "changed after uncached validation" in report["registeredContextualAdmission"]["error"]


def test_registered_56_key_negative_fixture_preserves_fractional_grip_domains():
    import hashlib
    import json
    from pathlib import Path

    from exercise_motion_pkg.equipment_constraints import (
        equipment_attachment_points, sample_shared_object_contacts,
        sampled_grasp_collision,
    )
    from exercise_motion_pkg.rig_playback import (
        _native_sampling_rig, sample_rig, validate_rig_playback,
    )

    digest = "3f3a4bd150d6992af992b0a440c1bbde222101c48e79d67643003177450c49fd"
    artifacts = Path(__file__).parents[1] / (
        ".scratch/wood-second-repetition-current/named-material-basin-screen")
    path = next(artifacts.glob(f"*{digest}*.json"), None)
    if path is None:
        pytest.skip("registered 56-key negative fixture not retained locally")
    raw = path.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == digest
    payload = json.loads(raw)
    assert len(payload["frames"]) == 56
    payload["loop"]["enabled"] = False
    names = payload["fixedRig"]["jointNames"]
    rig = _native_sampling_rig(payload)
    shared = payload["equipmentConstraints"]["sharedObject"]

    def sparse_rows(cursors, wrap):
        points = sample_rig(rig, cursors, wrap=wrap)
        palm = equipment_attachment_points(payload, points, names)["right_wrist"]
        target = sample_shared_object_contacts(shared, cursors, wrap=wrap)["right_wrist"]
        clearance = {}
        sampled_grasp_collision(
            payload, points, names, cursors, wrap=wrap,
            include_authorized_witnesses=False, dense_margins_out=clearance)
        return (shared["attachmentToleranceMeters"] - np.linalg.norm(palm - target, axis=1),
                clearance["objectNonHandSurface:2"])

    for subdivisions, offset, grip, clearance in ((4, 0., 216, 131), (7, .5, 378, 329)):
        cursors = (np.arange(56 * subdivisions) + offset) / subdivisions
        indices = [0, grip, clearance]  # Retain geometry's first-pose binding.
        dense = {}
        report = validate_rig_playback(
            payload, subdivisions=subdivisions, sample_offset=offset, dense_margins_out=dense)
        assert report["sampleCount"] < len(cursors)
        playback = sparse_rows(cursors[indices], False)
        wrapped = sparse_rows(cursors[indices], True)
        wrapped_grid = sparse_rows(cursors, True)
        np.testing.assert_allclose(
            [playback[0][1], playback[1][2]],
            [dense["gripAttachment:right_wrist"][grip], dense["objectNonHandSurface:2"][clearance]],
            atol=1e-8, rtol=0.)
        np.testing.assert_allclose(
            [wrapped[0][1], wrapped[1][2]],
            [wrapped_grid[0][grip], wrapped_grid[1][clearance]], atol=1e-8, rtol=0.)
        assert wrapped[0][1] < 0 and wrapped[1][2] < 0
        if offset:
            assert abs(playback[0][1] - wrapped[0][1]) > 1e-4


def test_registered_56_key_floor_feedback_through_serialized_production_guard(tmp_path, monkeypatch):
    import hashlib
    import json
    import os
    import pickle
    from pathlib import Path

    from scipy.sparse import csr_matrix
    from exercise_motion_pkg import coupled_solver_execution as solver
    from exercise_motion_pkg.foot_geometry import sample_material_foot_points
    from exercise_motion_pkg.rig_playback import PLAYBACK_FLOOR_LIMIT_METERS

    if os.environ.get("RUN_REGISTERED_WOOD_GUARD") != "1":
        pytest.skip("explicit opt-in for the multi-minute registered guard replay")
    scratch = Path(__file__).parents[1] / ".scratch"
    producer = scratch / "wood-second-repetition-current/production-near-floor-witness-replay"
    digest = "ac9d5cd02919ae42502c11da16090ddbc3532541b1181702c232567a506b6ec0"
    raw = (producer / f"serialized-final-candidate-{digest}.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == digest
    # Trusted local replay fixtures only. Do not reuse the captured deadline.
    problem = pickle.loads((producer / "request.pkl").read_bytes())["problem"]
    origin = pickle.loads((producer / "result.pkl").read_bytes())["value"].copy()
    assert json.dumps(problem.materialize(origin), allow_nan=False).encode() == raw
    monkeypatch.syspath_prepend(str(scratch / "v2053-astra-movement-plan/conic-deps"))
    grids = ((4, 0.), (7, .5), (64, 0.), (127, .5))
    cursors = [(np.arange(56 * s) + o) / s for s, o in grids]

    def minimum(candidate, clock):
        return sample_material_foot_points(candidate, clock)["left"]["toe"][:, 1].min()

    seed = json.loads(raw)
    minima = [minimum(seed, clock) for clock in cursors]
    gap = min(minima[:2]) - min(minima[2:])
    assert gap > 0
    origin[-1] = min(minima[2:]) + PLAYBACK_FLOOR_LIMIT_METERS - gap - problem.floor_prior
    basis = np.zeros((len(origin), 1))
    basis[-1, 0] = gap
    real_restore = solver.bounded_conic_restoration

    def controlled_merit(initial, _separate, _linearize, **options):
        # Isolate the floor offset without replacing guards, sparse probes,
        # replay, checkpoint logic or Clarabel. This is not a repair proposal.
        def merit(value):
            return value - 2.2

        def model(value):
            return dict(base=value, margins=merit(value), identity=options["expected_identity"],
                        jacobian=csr_matrix([[1.]]), norm_rows=np.empty(0, dtype=int),
                        norm_vectors=np.empty((0, 5)), norm_jacobian=np.empty((0, 5, 1)),
                        row_layout=(("controlled_floor_merit", 1),))

        options["model_step_guard"] = None
        return real_restore(initial, merit, model, **options)

    monkeypatch.setattr(solver, "bounded_conic_restoration", controlled_merit)
    result = problem.restore_conic_contract(
        origin, (-2.2, 2.2), monotonic() + 420, SolverEvidence(tmp_path),
        parameter_basis=basis, radius=2.1, max_bases=1, max_trials=4,
        model_subdivisions=4, audit_clearance_band=.000001, screen_fractional_clearance=True)
    events = [json.loads(line) for line in (tmp_path / "phases.jsonl").read_text().splitlines()]
    feedback = [event for event in events if event["event"] == "conic_exact_clearance_feedback"]
    assert not any(event["event"] == "conic_clearance_probe_parity_failed" for event in events)
    expected = [([7, .5], 5), ([64, 0.], 54)]
    for event, (grid, sample) in zip(feedback[:2], expected, strict=True):
        assert any(row["grid"] == grid and row["sample"] == sample
                   and row["family"] == "floor:left:toe"
                   and row["baseMargin"] >= 0 > row["trialMargin"]
                   for row in event["witnesses"])
    assert feedback[0]["baseDigest"] == feedback[1]["baseDigest"]
    assert feedback[0]["trialDigest"] != feedback[1]["trialDigest"]
    assert len(result["accepted"]) == 1 and not result["admitted"]
    retained = problem.materialize(result["value"])
    assert min(minimum(retained, clock) for clock in cursors) >= (
        retained["renderFloorY"] - PLAYBACK_FLOOR_LIMIT_METERS)


def test_serialized_object_seed_preserves_observations_and_grasp_identity():
    import json
    from exercise_motion_pkg.controlled_motion import _immutable_candidate_object_binding

    source = {"equipmentConstraints": {"sharedObject": {
        "sourceObservations": {"headRegionsXYXY": ((1, 2, 3, 4),)},
        "inferredGrasp": {"right_wrist": {"triangle": 7}},
        "poses": [],
    }}}
    proposal = json.loads(json.dumps(source))
    _immutable_candidate_object_binding(source, proposal)
    shared = proposal["equipmentConstraints"]["sharedObject"]
    shared["inferredGrasp"]["right_wrist"]["triangle"] = 8
    with pytest.raises(ValueError, match="object or inferred support evidence differs"):
        _immutable_candidate_object_binding(source, proposal)
    shared["inferredGrasp"]["right_wrist"]["triangle"] = 7
    shared["sourceObservations"]["headRegionsXYXY"][0][0] = 0
    with pytest.raises(ValueError, match="object or inferred support evidence differs"):
        _immutable_candidate_object_binding(source, proposal)


def test_source_conic_coupled_basis_relinearizes_actual_full_controls(tmp_path, monkeypatch):
    import exercise_motion_pkg.coupled_solver_execution as solver
    problem = problem_fixture()
    basis = np.zeros((problem.initial.size, 1))
    basis[0, 0] = .5
    basis[problem.pose_size, 0] = .5
    origin = problem.initial.copy()

    def consume(initial, separate, linearize, **options):
        np.testing.assert_array_equal(initial, [0.])
        shifted = np.array([1e-5])
        model = linearize(shifted)
        expected = origin + basis @ shifted
        physical = problem.hard_contract_margins(
            expected, subdivisions=64, reuse_samples=False)
        np.testing.assert_array_equal(model["margins"][:len(physical)], physical)
        assert model["row_layout"][-1] == ("visible_source_peak", problem.visible.sum())
        return dict(value=shifted, margins=model["margins"], accepted=[], admitted=False)

    monkeypatch.setattr(solver, "bounded_conic_restoration", consume)
    result = problem.restore_conic_contract(
        origin, (-.01, .01), monotonic() + 30, SolverEvidence(tmp_path),
        parameter_basis=basis)
    np.testing.assert_array_equal(result["value"], origin + basis[:, 0] * 1e-5)
    assert not result["admitted"]


def test_source_owner_expansion_preserves_pose_object_clock_and_observations():
    problem = problem_fixture()
    problem.floor_prior -= .012
    controls = np.linspace(-1e-4, 1e-4, problem.initial.size)
    expanded, lifted, embedding = problem.with_additional_source_owners(
        controls, ["left_hip", "right_hip", "left_knee", "right_knee"])
    np.testing.assert_array_equal(lifted, embedding @ controls)
    before, after = problem.materialize(controls), expanded.materialize(lifted)
    assert before == after
    np.testing.assert_array_equal(problem.pixels, expanded.pixels)
    np.testing.assert_array_equal(problem.cameras, expanded.cameras)
    with pytest.raises(ValueError):
        problem.with_additional_source_owners(controls, ["left_ankle"])


def test_source_conic_real_producer_and_serialized_veto(tmp_path, monkeypatch):
    import exercise_motion_pkg.coupled_solver_execution as solver
    problem = problem_fixture()
    captured = {}

    def consume(initial, separate, linearize, **options):
        baseline = separate(initial)
        first = linearize(initial)
        shifted = initial + 1e-5
        second = linearize(shifted)
        np.testing.assert_array_equal(first["margins"], baseline)
        np.testing.assert_array_equal(second["base"], shifted)
        assert first["jacobian"].shape == (len(baseline), 1)
        assert not np.array_equal(first["norm_vectors"], second["norm_vectors"])
        assert options["trial_guard"](initial) is False
        captured["rows"] = len(baseline)
        captured["layout"] = first["row_layout"]
        # Mutating a retained source binding cannot borrow prior derivatives.
        problem.payload["sourceObjectBinding"]["sourceVideoSha256"] = "c"*64
        with pytest.raises(ValueError, match="identity changed"):
            separate(initial)
        return dict(value=initial, margins=baseline, accepted=[], admitted=False)

    monkeypatch.setattr(solver, "bounded_conic_restoration", consume)
    result = problem.restore_conic_contract(
        problem.initial, ([-.01], [.01]), monotonic()+60,
        SolverEvidence(tmp_path), parameter_indices=[problem.pose_size],
        trial_guard=lambda _: False)
    assert result["admitted"] is False
    assert captured["rows"] == sum(count for _, count in captured["layout"])
    assert not (tmp_path / "checkpoint.pkl").exists()


@pytest.mark.parametrize("depth", [None, float("inf"), float("nan")])
def test_unknown_or_unbounded_source_uncertainty_rejected(depth):
    payload, timeline, cameras, pixels, endpoints = fixture()
    payload["equipmentConstraints"]["sharedObject"]["modelAssumptions"]["depthErrorMeters"] = depth
    with pytest.raises(ValueError, match="uncertainty"):
        SourceCoupledInference(
            payload, basis=np.ones((len(payload["frames"]), 1)),
            owners=["left_ankle"], cameras=cameras, pixels=pixels,
            confidence=np.ones(pixels.shape[:2]), joint_names=endpoints,
            support_timeline=timeline,
            support_mapping={"screenLeft": "left", "screenRight": "right"})


@pytest.mark.parametrize("mode", ["memory", "timeout"])
def test_real_owned_worker_resource_limits(tmp_path, mode):
    import os
    import sys
    from exercise_motion_pkg.coupled_solver_execution import run_owned_process
    if os.name != "nt":
        pytest.skip("Windows Job limit regression")
    script = (
        "import sys,time,os\n"
        "assert sys.stdin.buffer.readline()==b'go\\n'\n"
        "print(os.getpid(),flush=True)\n"
        + ("try:\n a=bytearray(512*1024*1024)\n"
           "except MemoryError:\n print('memory_capped',flush=True)\n"
           "else:\n raise RuntimeError('memory limit not enforced')\n"
           if mode == "memory" else "time.sleep(60)\n"))
    started = monotonic()
    outcome, code = run_owned_process(
        [sys.executable, "-c", script], directory=tmp_path,
        deadline=started+(10 if mode == "memory" else 1),
        memory_limit_bytes=128*1024*1024)
    if mode == "memory":
        assert outcome == "completed" and code == 0
        assert "memory_capped" in (tmp_path / "worker.log").read_text()
    else:
        import psutil
        assert outcome == "deadline"
        pid = int((tmp_path / "worker.log").read_text().splitlines()[0])
        assert not psutil.pid_exists(pid)
        assert monotonic()-started < 8


def test_source_chart_through_pinned_owned_worker(tmp_path):
    import hashlib
    import os
    import json
    from pathlib import Path
    from exercise_motion_pkg.coupled_solver_execution import supervise_source_conic
    runtime = Path(__file__).parents[1] / ".scratch/v2053-astra-movement-plan/conic-deps"
    if os.name != "nt" or not (runtime / "clarabel").is_dir():
        pytest.skip("local isolated Windows conic runtime unavailable")
    problem = problem_fixture()
    directory = tmp_path / "owned"
    result = supervise_source_conic(
        problem, problem.initial, ([-.01], [.01]), directory=directory,
        runtime=runtime, seconds=30, memory_limit_bytes=3*1024**3,
        parameter_indices=[problem.pose_size], radius=1e-5,
        max_bases=1, max_trials=1, max_active_sets=2, require_final_replay=True)
    receipt = json.loads((directory / "supervisor.json").read_text())
    assert receipt["outcome"] == "completed", (directory / "worker.log").read_text()
    assert receipt["returncode"] == 0, (directory / "worker.log").read_text()
    assert result is not None and result["admitted"] is False
    assert result["value"].shape == problem.initial.shape
    snapshot = directory / "producer-snapshot" / "exercise_motion_pkg"
    assert Path(result["producerSnapshot"]["root"]) == snapshot.resolve()
    sources = json.loads((directory / "producer-hashes.json").read_text())
    assert sources["source_coupled_inference.py"] == hashlib.sha256(
        (snapshot / "source_coupled_inference.py").read_bytes()).hexdigest()
    replay = result["finalReplay"]
    assert replay["finishedWithinBudget"] and not replay["admitted"]
    assert [(g["subdivisions"], g["sampleOffset"]) for g in replay["grids"]] == [
        (64, 0.), (127, .5)]
    assert hashlib.sha256((directory / replay["candidate"]).read_bytes()).hexdigest() == replay["sha256"]
    assert (directory / "producer-sources.pkl").exists()
    assert (directory / "fresh-model-0.pkl").exists()
    assert "serialized_conic_baseline" in (directory / "phases.jsonl").read_text()
