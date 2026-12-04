"""Production chart/serialized consumer coverage, without expensive motion fitting."""
from time import monotonic

import numpy as np
import pytest

from test_source_coupled_inference import fixture
from exercise_motion_pkg.source_coupled_inference import SourceCoupledInference
from exercise_motion_pkg.coupled_solver_execution import SolverEvidence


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


def test_registered_child_reaches_periodic_producer_before_stock_plant(tmp_path, monkeypatch):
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
        str(tmp_path / "owned"), str(tmp_path), 8 << 30)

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
    _, report = fit_controlled_motion(payload, timeout_seconds=30, periodic_proposal=contract)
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
