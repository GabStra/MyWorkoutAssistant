"""Opt-in no-solve audit of the retained production objective and floor screen."""
import copy
import inspect
import json
import os
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace

import numpy as np
import pytest

from exercise_motion_pkg import controlled_motion as motion
from exercise_motion_pkg import joint_plant_initialization as plant


@pytest.mark.parametrize(("clearance", "observed", "pinned", "passed"), [
    (-.0019, False, False, True),
    (-.0021, False, False, False),
    (.0021, True, False, False),
    (.0021, False, True, False),
])
def test_final_floor_report_rejects_penetration_and_owned_float(
        monkeypatch, clearance, observed, pinned, passed):
    rig = SimpleNamespace(names=["left_ankle", "left_foot"])
    coordinates = np.zeros((2, 3))
    tracks = {"version": 2}
    seen = []

    def measure(actual_rig, actual_coordinates, actual_tracks, *args):
        seen.append((actual_rig, actual_coordinates, actual_tracks))
        return np.arange(8) / 4., {"left": np.full(8, clearance)}

    monkeypatch.setattr(plant, "_native_playback_sole_clearance", measure)
    report = plant._final_native_floor_report(
        rig, coordinates, tracks, {}, .2, 0., {}, True,
        np.full((2, 2), observed), np.full((2, 2), pinned))
    assert seen[0][0] is rig and seen[0][1] is coordinates and seen[0][2] is tracks
    assert report["passed"] is passed
    assert report["needsPlaybackFloorRefinement"] is not passed
    assert report["limitMeters"] == .002
    # Missing final tracks cannot reuse a pre-alignment success report.
    missing = plant._final_native_floor_report(
        rig, coordinates, None, {}, .2, 0., {}, True,
        np.zeros((2, 2), bool), np.zeros((2, 2), bool))
    assert missing["passed"] is False
    assert len(seen) == 1


def test_retained_floor_objective_audit(monkeypatch):
    directory = os.environ.get("RETAINED_FLOOR_AUDIT_DIRECTORY")
    if not directory:
        pytest.skip("requires retained initializer and rejected-fit receipts")
    root = Path(directory)
    retained = json.loads((root / "temporal-playback-budgeted-fit-input.json").read_text())
    fitted = json.loads((root / "temporal-playback-budgeted-fit-rejected-0.json").read_text())
    captured = {}

    class Captured(BaseException):
        pass

    def initializer(rig, *args, **kwargs):
        saved = retained["initializer"]
        fixed = saved["fixedRig"]
        assert list(rig.names) == fixed["jointNames"]
        np.testing.assert_allclose(rig.offsets, fixed["offsets"], atol=1e-12, rtol=0)
        return (np.asarray(fixed["coordinates"]).copy(),
                copy.deepcopy(saved["controlledMotionFit"]["supportInitializationSolver"]))

    def capture(residual, initial, pattern, *args, **kwargs):
        captured.update(residual=residual, initial=initial.copy(), pattern=pattern, **kwargs)
        raise Captured()

    with monkeypatch.context() as patch:
        patch.setattr(plant, "initialize_joint_plant_coordinates", initializer)
        patch.setattr(motion, "solve_trajectory", capture)
        with pytest.raises(Captured):
            motion.fit_controlled_motion(copy.deepcopy(retained["solverInput"]),
                                         timeout_seconds=1000., max_evaluations=1)

    results = {}
    floor_screens = []
    original_feasibility = motion.contact_iterate_is_feasible

    def record_floor_screen(contact_error, playback_error, penetration, **kwargs):
        floor_screens.append(penetration)
        return original_feasibility(contact_error, playback_error, penetration, **kwargs)

    monkeypatch.setattr(motion, "contact_iterate_is_feasible", record_floor_screen)
    saved_rig = retained["initializer"]["fixedRig"]
    results["initializerCoordinateMaxChange"] = float(np.max(np.abs(
        captured["initial"] - np.asarray(saved_rig["coordinates"]).ravel())))
    from exercise_motion_pkg.rig_playback import sample_rig
    from exercise_motion_pkg.foot_geometry import shoe_vertices
    saved_points, saved_axes = sample_rig(
        saved_rig, np.arange(360) / 4., wrap=True, return_side_axes=True)
    saved_penetrations = {}
    for side in ("left", "right"):
        names = saved_rig["jointNames"]
        surface = shoe_vertices(
            saved_points[:, names.index(f"{side}_ankle")],
            saved_points[:, names.index(f"{side}_foot")], saved_axes[side], None,
            saved_rig["_nativeFootScaleForSampling"],
            native_geometry=saved_rig["_nativeFootGeometryForSampling"]["sides"][side])
        saved_penetrations[side] = max(
            0., retained["initializer"]["renderFloorY"] - float(surface[:, :, 1].min()))
    results["exactSavedInitializerPenetrationMeters"] = saved_penetrations
    for label, q in [
        ("initial", captured["initial"]),
        ("fitted", np.asarray(fitted["candidate"]["fixedRig"]["coordinates"]).ravel()),
    ]:
        started = perf_counter()
        floor_screens.clear()
        residual = captured["residual"](q)
        context = inspect.getclosurevars(captured["residual"]).nonlocals
        state = context["last_residual_state"]
        points, subframe = state["candidate"], state["subframe"]
        coordinates, rig = state["coordinates"], context["rig"]
        constraint = context["source_projection_constraint"]
        parts = {
            "worldJerk": context["world_jerk_rows"](points),
            "sourceProjection": motion._source_projection_fit_rows(
                points, constraint,
                motion._source_native_marker_side_axes(rig, coordinates, constraint),
                native_sampling_rig={**motion._sampling_payload(rig, coordinates),
                                     "_observationWrap": context["cyclic"]}),
            "sourceSupport": motion._source_support_relative_fit_rows(points, constraint),
            "sourceEndpoint": motion._source_endpoint_posture_fit_rows(points, constraint),
            "jerkFeasibility": motion.world_jerk_feasibility_residual(
                points, context["world_d3"], context["jerk_fit_target"]),
            "nativeReach": 2000 / context["scale"]
                           * context["native_contact_reach"].residual(q),
        }
        key_axes, sub_axes = state["keyNativeSideAxes"], state["subframeNativeSideAxes"]
        floor_values = context["material_floor_values"]
        raw_floor = max(0., context["floor"] - min(
            floor_values(points, np.arange(context["count"]),
                         side_axes_override=key_axes).min(),
            floor_values(subframe, context["subframe_cursors"], points, sub_axes).min()))
        final = state["finalContract"]
        actual_floor = max(0., context["floor"] - min(
            floor_values(final["keyframePoints"], np.arange(context["count"]),
                         side_axes_override=key_axes).min(),
            floor_values(final["subframePoints"], context["subframe_cursors"],
                         final["keyframePoints"], final.get("subframeSideAxes")).min()))
        assert floor_screens
        assert floor_screens[0] == pytest.approx(actual_floor, abs=1e-12)
        results[label] = {
            "seconds": perf_counter() - started,
            "sumSquares": float(residual @ residual),
            "parts": {key: float(np.sum(np.asarray(value) ** 2))
                      for key, value in parts.items()},
            "rawCheckpointFloorMeters": float(raw_floor),
            "productionObjectiveFloorMeters": float(actual_floor),
            "bestFeasibleCost": context["best_feasible_cost"],
            "cyclic": context["cyclic"],
            "subframeCount": len(context["subframe_cursors"]),
            "fallback": final["unreachable"],
            "objectiveFootScale": context["material_foot_scale"],
            "savedFootScale": saved_rig["_nativeFootScaleForSampling"],
            "objectiveRestPitch": context["payload"]["footRestPitchRadians"],
        }
        # Control clock and track binding independently on identical coordinates.
        # This is the initializer's real full-surface playback owner.
        playback = {}
        for binding, tracks in (
            ("objective", context["local_geometry_evidence"]["_nativeFootMaterialTracks"]),
            ("retained", retained["initializer"]["fixedRig"]["contactFootTracks"]),
        ):
            for cyclic in (False, True):
                clearance = plant._native_playback_sole_clearance(
                    rig, coordinates, tracks, context["payload"]["nativeFootGeometry"],
                    context["material_foot_scale"], context["floor"],
                    context["payload"]["footRestPitchRadians"], cyclic)
                assert clearance is not None
                playback[f"{binding}_{cyclic}"] = {
                    "samples": len(clearance[0]),
                    "penetrationMeters": max(
                        0., -min(float(np.min(v)) for v in clearance[1].values())),
                }
        results[label]["fullSurfacePlayback"] = playback
        clearance = plant._native_playback_sole_clearance(
            rig, coordinates, saved_rig["contactFootTracks"],
            context["payload"]["nativeFootGeometry"],
            saved_rig["_nativeFootScaleForSampling"], context["floor"], {}, True)
        results[label]["savedScaleNoPitchPenetrationMeters"] = max(
            0., -min(float(np.min(v)) for v in clearance[1].values()))
        with monkeypatch.context() as patch:
            patch.setattr(rig, "material_frames", copy.deepcopy(saved_rig["materialFrames"]))
            clearance = plant._native_playback_sole_clearance(
                rig, coordinates, saved_rig["contactFootTracks"],
                saved_rig["_nativeFootGeometryForSampling"],
                saved_rig["_nativeFootScaleForSampling"], context["floor"], {}, True)
            results[label]["restoredMaterialFramesPenetrationMeters"] = max(
                0., -min(float(np.min(v)) for v in clearance[1].values()))
        final_reports = {}
        for cyclic in (False, True):
            final_report = plant._final_native_floor_report(
                rig, coordinates, saved_rig["contactFootTracks"],
                saved_rig["_nativeFootGeometryForSampling"],
                saved_rig["_nativeFootScaleForSampling"], context["floor"], {}, cyclic,
                np.zeros((len(coordinates), len(rig.names)), bool),
                np.zeros((len(coordinates), len(rig.names)), bool))
            assert final_report["passed"] is False
            assert final_report["maximumSurfacePenetrationMeters"] == pytest.approx(
                playback[f"retained_{cyclic}"]["penetrationMeters"], abs=1e-12)
            final_reports[str(cyclic)] = final_report
        results[label]["finalReports"] = final_reports
        assert np.isfinite(residual).all()
    if os.environ.get("RETAINED_FLOOR_AUDIT_SKIP_DERIVATIVES") == "1":
        print(json.dumps(results, indent=2))
        return
    # Differentiate the actual assembled callback at the retained initializer,
    # not a reconstructed helper objective. Include a root and a foot-chain
    # rotation beside the known contact transition.
    q = captured["initial"]
    baseline = captured["residual"](q)
    started = perf_counter()
    local = captured["local_jacobian"](q)
    results["localJacobianSeconds"] = perf_counter() - started
    context = inspect.getclosurevars(captured["residual"]).nonlocals
    rig = context["rig"]
    row_state = context["last_residual_state"]["rows"]
    key_width = sum(row_state[key].shape[1] for key in
                    ("keyframe_pre", "keyframe_mid", "anatomy", "keyframe_post")) + rig.width - 3
    temporal_end = 90 * key_width + row_state["temporal"].size
    sub_width = row_state["subframe"].shape[1]
    joints = len(rig.names)
    floor_rows = (temporal_end + np.arange(len(context["subframe_cursors"]))[:, None]
                  * sub_width + 4 * joints + np.arange(joints)).ravel()
    results["layout"] = dict(keyWidth=key_width, temporalStart=90 * key_width,
                             temporalEnd=temporal_end, subframeWidth=sub_width)
    results["layout"]["keySections"] = {
        key: row_state[key].shape[1] for key in
        ("keyframe_pre", "keyframe_mid", "anatomy", "keyframe_post")}
    results["jerkDefinition"] = {
        "target": context["jerk_fit_target"],
        "sourceRmsThirdDifference": float(np.sqrt(np.mean(np.diff(
            inspect.getclosurevars(context["world_jerk_rows"]).nonlocals["jerk_basis"],
            n=3, axis=0) ** 2))),
        "initialRmsThirdDifference": float(np.sqrt(np.mean(np.diff(
            context["last_residual_state"]["candidate"], n=3, axis=0) ** 2))),
        "floorWeightPerMeter": motion.FLOOR_FIT_WEIGHT,
        "hingeWeightPerRatio": motion.ANATOMY_FIT_WEIGHT,
    }
    post_context = inspect.getclosurevars(context["point_rows"]).nonlocals
    post_variables = inspect.getclosurevars(post_context["keyframe_post_rows"])
    post_context = {**post_variables.globals, **post_variables.nonlocals}
    points = context["last_residual_state"]["candidate"]
    axes = context["last_residual_state"]["keyNativeSideAxes"]
    results["postLayout"] = {
        "grip": post_context["grip_residual"](points, rig.names, post_context["equipment"]).shape[1],
        "geometry": post_context["geometry_constraint_errors"](
            points, rig.names, post_context["local_geometry_evidence"],
            native_side_axes=axes).shape[1],
        "nativeHinge": post_context["native_key_material_hinge_rows"](
            points, axes, np.arange(len(points))).shape[1],
        "alignment": post_context["alignment_constraint_errors"](
            points, post_context["source_alignment"], rig.names,
            post_context["body_support"]).shape[1],
        "policy": post_context["policy_alignment_errors"](
            points, rig.names, post_context["payload"].get("canonicalExecution"),
            post_context["fit_contact_pinned"]).shape[1],
        "heel": post_context["current_heel_rows"](points, axes).reshape(len(points), -1).shape[1],
    }
    columns = [55 * rig.width + 1,
               55 * rig.width + rig.slots[rig.names.index("left_ankle")]]
    results["derivatives"] = []
    for column in columns:
        step = 1e-6
        plus, minus = q.copy(), q.copy()
        plus[column] += step
        minus[column] -= step
        numerical = (captured["residual"](plus)
                     - captured["residual"](minus)) / (2 * step)
        analytic = local[:, column].toarray().ravel()
        error = np.abs(analytic - numerical[:len(analytic)])
        worst = int(np.argmax(error))
        results["derivatives"].append({
            "column": column, "maxAbsoluteError": float(error[worst]),
            "worstRow": worst, "analytic": float(analytic[worst]),
            "numerical": float(numerical[worst]),
            "floorMaxAbsoluteError": float(np.max(error[floor_rows])),
            "floorWorstRow": int(floor_rows[np.argmax(error[floor_rows])]),
        })
        probes = []
        for probe_step in (1e-4, 1e-6, 1e-8):
            probe_plus, probe_minus = q.copy(), q.copy()
            probe_plus[column] += probe_step
            probe_minus[column] -= probe_step
            forward = (captured["residual"](probe_plus)[worst] - baseline[worst]) / probe_step
            backward = (baseline[worst] - captured["residual"](probe_minus)[worst]) / probe_step
            probes.append(dict(step=probe_step, forward=forward, backward=backward))
        results["derivatives"][-1]["oneSidedProbes"] = probes
        if column == columns[0]:
            # Classify the retained discrepancy on both smooth sides of the
            # native penetration hinge, rather than calling a central secant
            # its (nonexistent) derivative at exact ground contact.
            off_boundary = []
            for displacement in (-1e-4, 1e-4):
                shifted = q.copy()
                shifted[column] += displacement
                captured["residual"](shifted)
                shifted_jac = captured["local_jacobian"](shifted)
                high, low = shifted.copy(), shifted.copy()
                high[column] += 1e-6
                low[column] -= 1e-6
                direct = (captured["residual"](high)[worst]
                          - captured["residual"](low)[worst]) / 2e-6
                assembled = float(shifted_jac[worst, column])
                off_boundary.append(dict(displacement=displacement,
                                         assembled=assembled, direct=direct))
                assert assembled == pytest.approx(direct, abs=2e-3)
            results["derivatives"][-1]["offBoundary"] = off_boundary
            results["derivatives"][-1]["baselineResidual"] = float(baseline[worst])
        np.testing.assert_allclose(analytic[floor_rows], numerical[floor_rows],
                                   atol=2e-4, rtol=2e-5)
        jerk_derivative = motion.world_jerk_feasibility_jacobian(
            q.reshape(-1, rig.width), rig, context["world_d3"],
            context["jerk_fit_target"])
        def jerk(values):
            return motion.world_jerk_feasibility_residual(
                rig.decode(values.reshape(-1, rig.width)), context["world_d3"],
                context["jerk_fit_target"])
        np.testing.assert_allclose(
            jerk_derivative[0, column], (jerk(plus) - jerk(minus)) / (2 * step),
            atol=2e-4, rtol=2e-5)
    np.testing.assert_array_equal(captured["residual"](q), baseline)
    # Bounded no-solve alternatives on identical evidence and sample clocks.
    # Neither a lower objective nor a lifted root constitutes admission.
    alternatives = []
    root_direction = np.zeros_like(q)
    root_direction[columns[0]] = 1.
    for label, probe in [
        *[(f"root55Y_{displacement}m", q + displacement * root_direction)
          for displacement in (-.0001, .0001)],
        ("uniformRootLift1mm", q + np.tile(
            np.r_[0., .001, np.zeros(rig.width - 2)], len(q) // rig.width)),
    ]:
        floor_screens.clear()
        rows = captured["residual"](probe)
        current = inspect.getclosurevars(captured["residual"]).nonlocals
        state = current["last_residual_state"]
        final = state["finalContract"]
        floor_values = current["material_floor_values"]
        penetration = max(0., current["floor"] - min(
            floor_values(final["keyframePoints"], np.arange(len(points)),
                         side_axes_override=state["keyNativeSideAxes"]).min(),
            floor_values(final["subframePoints"], current["subframe_cursors"],
                         final["keyframePoints"], final.get("subframeSideAxes")).min()))
        raw_penetration = max(0., current["floor"] - min(
            floor_values(state["candidate"], np.arange(len(points)),
                         side_axes_override=state["keyNativeSideAxes"]).min(),
            floor_values(state["subframe"], current["subframe_cursors"],
                         state["candidate"], state["subframeNativeSideAxes"]).min()))
        assert floor_screens
        assert floor_screens[0] == pytest.approx(penetration, abs=1e-12)
        if label == "uniformRootLift1mm":
            # Only the floor subcheck changes verdict; do not claim that this
            # probe satisfies the independent material/contact/source gates.
            assert penetration < motion.PLAYBACK_FLOOR_LIMIT_METERS < raw_penetration
        hinge = motion.world_jerk_feasibility_residual(
            state["candidate"], current["world_d3"], current["jerk_fit_target"])
        alternatives.append(dict(name=label, sumSquares=float(rows @ rows),
                                 jerkHingeSquared=float(hinge ** 2),
                                 floorPenetrationMeters=float(penetration),
                                 rawFloorPenetrationMeters=float(raw_penetration),
                                 unreachable=final["unreachable"],
                                 bestFeasibleCost=current["best_feasible_cost"]))
    results["noSolveAlternatives"] = alternatives
    from scipy.optimize import least_squares
    from scipy.sparse import vstack

    def actual_jacobian(values):
        return vstack([captured["local_jacobian"](values),
                       captured["tail_jacobian"](values)], format="csr")

    solved = least_squares(captured["residual"], q, jac=actual_jacobian, max_nfev=1)
    assert solved.njev == solved.nfev == 1
    np.testing.assert_array_equal(solved.x, q)
    results["scipyBoundary"] = dict(njev=solved.njev, nfev=solved.nfev,
                                   shape=solved.jac.shape)
    print(json.dumps(results, indent=2))
