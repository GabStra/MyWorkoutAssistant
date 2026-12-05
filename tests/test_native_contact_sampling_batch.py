"""Focused sampling regression and opt-in retained-contract A/B replay (no fit)."""
import hashlib
import json
from pathlib import Path
import pickle
import sys
from time import monotonic

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / ".scratch/wood-hybrid-formulation/coupled-transition"
REQUEST = BASE / "world-profile-v2033-exact/execution/request.pkl"
REQUEST_SHA = "dd0e40036ade1d5f3cd9a3bacba185a35ee579e8e99460740cdd4092f8509f69"


def test_combined_contact_reach_preserves_boundary_samples():
    from copy import deepcopy
    from test_continuous_contact_transition import _fixture_rig
    from exercise_motion_pkg.rig_playback import sample_rig, sample_contact_reach_margins

    seed = _fixture_rig()
    cursors = np.array([0., 22., 22. + 2e-12, 39.25, 39.5, 39.75,
                        40., 45. - 2e-12, 45., 45. + 2e-12, 54.999, 55.])
    for mode in ("key_preserving", "continuous"):
        rig = deepcopy(seed)
        rig["contactFootTracks"]["projectionMode"] = mode
        expected, axes = sample_rig(rig, cursors, wrap=True, return_side_axes=True)
        reach, active = sample_contact_reach_margins(rig, cursors, wrap=True)
        measured = {}
        actual, actual_axes = sample_rig(
            rig, cursors, wrap=True, return_side_axes=True, _contact_reach_out=measured)
        np.testing.assert_array_equal(actual, expected)
        for side in axes:
            np.testing.assert_array_equal(actual_axes[side], axes[side])
        np.testing.assert_array_equal(measured["margins"], reach)
        np.testing.assert_array_equal(measured["active"], active)


def test_native_binding_frame_batch_is_exact_at_numeric_boundaries():
    from exercise_motion_pkg.native_foot_geometry import native_foot_bone_frame

    # Include the strict nonzero-bone and non-collinear-axis boundary neighbors.
    lengths = [np.nextafter(1e-12, np.inf), 1e-8, .2, 1.]
    laterals = [np.nextafter(1e-9, np.inf), 2e-9, .3, 1.]
    ankles = np.zeros((len(lengths), 3))
    feet = np.column_stack((lengths, np.zeros((len(lengths), 2))))
    axes = np.column_stack((np.zeros(len(lengths)), laterals, np.zeros(len(lengths))))
    batch = native_foot_bone_frame(ankles, feet, axes)
    scalar = [native_foot_bone_frame(a, f, s) for a, f, s in zip(ankles, feet, axes)]
    for index, result in enumerate(batch):
        np.testing.assert_array_equal(result, np.stack([row[index] for row in scalar]))
    # One-sided differences stay on the valid side of the strict boundary.
    # Compare every returned frame component, not only acceptance/rejection.
    step = np.sqrt(np.finfo(float).eps)
    perturbed_axes = axes.copy()
    perturbed_axes[:, 2] += np.asarray(laterals) * step
    perturbed_batch = native_foot_bone_frame(ankles, feet, perturbed_axes)
    perturbed_scalar = [
        native_foot_bone_frame(a, f, s)
        for a, f, s in zip(ankles, feet, perturbed_axes)]
    for index, result in enumerate(perturbed_batch):
        np.testing.assert_array_equal(
            (result - batch[index]) / step,
            (np.stack([row[index] for row in perturbed_scalar])
             - np.stack([row[index] for row in scalar])) / step)
    import pytest
    for index in (0, 1):
        invalid_feet, invalid_axes = feet.copy(), axes.copy()
        if index == 0:
            invalid_feet[0, 0] = 1e-12
        else:
            invalid_axes[0, 1] = 1e-9
        with pytest.raises(ValueError):
            native_foot_bone_frame(ankles, invalid_feet, invalid_axes)
        with pytest.raises(ValueError):
            native_foot_bone_frame(ankles[0], invalid_feet[0], invalid_axes[0])


def test_retained_native_batch_actual_browser_parity(tmp_path):
    """Run the production JS kernel in Chromium, not just its Node harness."""
    import pytest
    from test_contact_interpolation import _sample_browser_contact_payload
    from exercise_motion_pkg.bake_and_rank import launch_chromium_browser
    from exercise_motion_pkg.rig_playback import _native_sampling_rig, sample_rig

    seed = BASE / "handoff/wood/candidate.json"
    if not seed.is_file():
        pytest.skip("local retained contract seed is unavailable")
    assert hashlib.sha256(seed.read_bytes()).hexdigest() == (
        "75eb0a70beee5f35ac62932868e1b301e8e4e959edf9a70760541f27132a8a34")
    payload = json.loads(seed.read_text())
    queries = (np.arange(len(payload["frames"]) * 8) / 8).tolist()
    expected, axes = sample_rig(
        _native_sampling_rig(payload), queries, wrap=True, return_side_axes=True)
    _sample_browser_contact_payload(tmp_path, payload, queries, wrap=True)
    kernel = (tmp_path / "kernel.js").read_text()
    browser_input = json.loads((tmp_path / "input.json").read_text())
    three = ROOT / "build/exercise_motion/web-assets/three.module.0.169.0.js"
    (tmp_path / "browser.html").write_text(
        "<script type='module'>\n"
        f"import * as THREE from {json.dumps(three.as_uri())};\n"
        f"const input = {json.dumps(browser_input)};\n"
        "const playbackState = {loopable:true, frames:input.frames};\n"
        + kernel
        + "\nwindow.result = input.queries.map(q => {"
        "const first = Math.floor(q), last = (first+1)%input.frames.length;"
        "const pose = interpolateFixedRig(input.fixedRig,first,last,q-first);"
        "return {joints:pose, axes:pose.contactSideAxes};});\n</script>",
        encoding="utf-8")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright:
        browser = launch_chromium_browser(playwright)
        try:
            page = browser.new_page()
            page.goto((tmp_path / "browser.html").as_uri())
            page.wait_for_function("window.result !== undefined", timeout=30000)
            actual = page.evaluate("window.result")
        finally:
            browser.close()
    names = payload["jointNames"]
    points = np.asarray([[row["joints"][name] for name in names] for row in actual])
    np.testing.assert_allclose(points, expected, atol=1e-9, rtol=0.)
    for side in ("left", "right"):
        observed = np.asarray([row["axes"][f"{side}_ankle->{side}_foot"] for row in actual])
        np.testing.assert_allclose(observed, axes[side], atol=1e-9, rtol=0.)


def replay(directory, baseline):
    """Same frozen request, fresh evaluation caches, ordered two-sided probes."""
    import cProfile
    import pstats
    sys.path.insert(0, str(BASE))
    import integrated_world_fit  # pickle class identity, no execution
    from exercise_motion_pkg.coupled_solver_execution import SolverEvidence

    request = REQUEST.read_bytes()
    assert hashlib.sha256(request).hexdigest() == REQUEST_SHA
    contract = pickle.loads(request)
    del request
    evidence = SolverEvidence(directory)
    evidence.checkpoint(contract.initial, "input", requestSha256=REQUEST_SHA)
    # Stationary, stationary/rolling handoff, release, and loop seam.
    cases = [(22, "left_ankle"), (39, "right_foot"),
             (40, "right_knee"), (45, "left_foot"), (54, "right_ankle")]
    columns = [frame * contract.chart.initial.shape[1]
               + contract.chart.columns[contract.problem.rig.names.index(joint)].start
               for frame, joint in cases]
    columns += [0, contract.initial.size - 1]  # root and inferred owner tail
    outputs = {}
    timings = []
    probe_timings = []

    def evaluate(value):
        contract.problem.cache = None
        return contract.residual(value, evidence)

    for repeat in range(5):
        start = monotonic()
        residual = evaluate(contract.initial.copy())
        timings.append(monotonic() - start)
        np.testing.assert_array_equal(residual, contract.initial_residual)
    outputs["residual"] = residual
    for column in columns:
        step = np.sqrt(np.finfo(float).eps) * max(1., abs(contract.initial[column]))
        plus, minus = contract.initial.copy(), contract.initial.copy()
        plus[column] += step
        minus[column] -= step
        start = monotonic()
        rp, rm = evaluate(plus), evaluate(minus)
        probe_timings.append(monotonic() - start)
        outputs[f"plus_{column}"], outputs[f"minus_{column}"] = rp, rm
        outputs[f"jacobian_{column}"] = (rp - rm) / (plus[column] - minus[column])
    profiler = cProfile.Profile()
    profiler.runcall(evaluate, contract.initial.copy())
    profiler.dump_stats(str(directory / "residual.prof"))
    with (directory / "profile.txt").open("w") as stream:
        pstats.Stats(profiler, stream=stream).sort_stats("cumulative").print_stats(30)
    derivative_profiler = cProfile.Profile()
    derivative_profiler.runcall(evaluate, plus)
    derivative_profiler.dump_stats(str(directory / "derivative-residual.prof"))
    with (directory / "derivative-profile.txt").open("w") as stream:
        pstats.Stats(derivative_profiler, stream=stream).sort_stats("cumulative").print_stats(30)
    if baseline:
        with np.load(baseline / "outputs.npz") as before:
            assert set(before.files) == set(outputs)
            for name, result in outputs.items():
                np.testing.assert_array_equal(result, before[name], err_msg=name)
    np.savez(directory / "outputs.npz", **outputs)
    with (directory / "checkpoint.pkl").open("rb") as stream:
        checkpoint = pickle.load(stream)
    np.testing.assert_array_equal(checkpoint["value"], contract.initial)
    report = dict(requestSha256=REQUEST_SHA, exactSeedResidual=True,
                  exactBaselineOutputs=bool(baseline), columns=columns, cases=cases,
                  seedSeconds=timings, medianSeedSeconds=float(np.median(timings)),
                  twoSidedProbeSeconds=probe_timings,
                  matchedResidualSeconds=sum(timings) + sum(probe_timings),
                  profiledDerivativeColumn=columns[-1],
                  phaseTotals=evidence.totals, phaseCounts=evidence.counts,
                  exactSeedCheckpoint=True, fitRun=False)
    (directory / "report.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    from exercise_motion_pkg.coupled_solver_execution import run_owned_process

    if sys.argv[1] == "--worker":
        assert sys.stdin.buffer.readline() == b"go\n"
        replay(Path(sys.argv[2]), Path(sys.argv[3]) if len(sys.argv) > 3 else None)
    else:
        directory = Path(sys.argv[1]).resolve()
        directory.mkdir(parents=True, exist_ok=False)
        command = [sys.executable, str(Path(__file__).resolve()), "--worker", str(directory)]
        if len(sys.argv) > 2:
            command.append(str(Path(sys.argv[2]).resolve()))
        start = monotonic()
        outcome, code = run_owned_process(
            command, directory=directory, deadline=start + 180., cwd=ROOT)
        receipt = dict(outcome=outcome, returncode=code, seconds=monotonic()-start,
                       budgetSeconds=180., requestSha256=REQUEST_SHA)
        (directory / "supervisor.json").write_text(json.dumps(receipt, indent=2))
        print(json.dumps(receipt))
        if outcome != "completed" or code != 0:
            raise SystemExit(1)
