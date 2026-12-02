"""Final emitted-track regression and opt-in exact retained lunge replay."""
import copy
import hashlib
import inspect
import json
import os
from pathlib import Path
from time import perf_counter

import numpy as np
import pytest

from exercise_motion_pkg import controlled_motion as motion
from exercise_motion_pkg import joint_plant_initialization as plant


def test_final_free_foot_correction_abstains_without_playback(monkeypatch):
    q = np.zeros((2, 3))
    tracks = {"version": 2}
    seen = []

    def report(rig, value, actual_tracks, *args):
        seen.append((value, actual_tracks))
        return {"passed": False}

    monkeypatch.setattr(plant, "_final_native_floor_report", report)
    monkeypatch.setattr(plant, "_native_playback_sole_clearance",
                        lambda *a, **k: None)
    result, result_tracks, receipt = plant._final_playback_floor_correction(
        None, q, tracks, {}, 1., 0., {}, True, None, None)
    assert result is q and result_tracks is tracks and not receipt["applied"]
    assert seen[-1][0] is q and seen[-1][1] is tracks


@pytest.mark.skipif(not os.environ.get("FINAL_INITIALIZER_FLOOR_REPLAY"),
                    reason="explicit exact retained lunge replay only")
def test_retained_final_initializer_floor(monkeypatch):
    root = Path(".scratch/source-return-45797465-review/initializer-performance")
    retained = json.loads((root / "temporal-playback-budgeted-fit-input.json").read_text())
    saved = retained["initializer"]
    fixed = saved["fixedRig"]
    captured = {}
    diagnostics = {}
    emitted_path = os.environ.get("FINAL_INITIALIZER_EMITTED_CANDIDATE")
    emitted = None
    if emitted_path:
        artifact_path = root / emitted_path
        emitted = json.loads(artifact_path.read_text())["export_payload"]
        diagnostics["candidateArtifact"] = str(artifact_path)
        diagnostics["candidateSha256"] = hashlib.sha256(artifact_path.read_bytes()).hexdigest()

    class Captured(BaseException):
        pass

    def initializer(rig, *args, **kwargs):
        assert list(rig.names) == fixed["jointNames"]
        np.testing.assert_allclose(rig.offsets, fixed["offsets"], atol=1e-12, rtol=0)
        q = np.asarray(fixed["coordinates"])
        tracks = fixed["contactFootTracks"]
        from exercise_motion_pkg.contact_constraints import observed_sole_ground_mask
        evidence = kwargs.get("sole_plane_evidence")
        if evidence is None:
            evidence = kwargs.get("height_evidence")
        masks = observed_sole_ground_mask(evidence, rig.names, len(q))
        started = perf_counter()
        direction_axes = plant.body_orientation_axes(rig.decode(args[0]), rig.names)
        if emitted is None:
            corrected, final_tracks, receipt = plant._final_playback_floor_correction(
                rig, q, tracks, kwargs["native_foot_geometry"], kwargs["foot_scale"],
                kwargs["floor_y"], kwargs["rest_pitch_radians"], kwargs["cyclic"],
                masks, args[1], articulation_reference=kwargs["articulation_reference"],
                source_basis=plant.frame_basis(direction_axes[:, 1], direction_axes[:, 0]))
        else:
            corrected = np.asarray(emitted["fixedRig"]["coordinates"])
            final_tracks = emitted["fixedRig"]["contactFootTracks"]
            receipt = emitted["controlledMotionFit"]["supportInitializationSolver"][
                "finalFreeFootPlaybackClearance"]
        diagnostics.update(seconds=perf_counter() - started, correction=receipt)
        assert receipt["applied"] and receipt["after"]["passed"]
        assert receipt["before"]["maximumSurfacePenetrationMeters"] == pytest.approx(
            .0026773732144740325, abs=1e-10)
        for side in ("left", "right"):
            assert final_tracks[side]["episodes"] == tracks[side]["episodes"]
        np.testing.assert_array_equal(corrected[:, :3], q[:, :3])
        np.testing.assert_array_equal(corrected[[0, -1]], q[[0, -1]])
        before, after = rig.decode(q), rig.decode(corrected)
        diagnostics["maximumJointDisplacementMeters"] = float(
            np.linalg.norm(after - before, axis=-1).max())
        diagnostics["changedFrames"] = np.flatnonzero(
            np.any(corrected != q, axis=1)).tolist()
        diagnostics["rootPeakSecondDifferenceMeters"] = float(
            np.linalg.norm(np.diff(corrected[:, :3], n=2, axis=0), axis=-1).max())
        for label, value, active_tracks in (
                ("before", q, tracks), ("after", corrected, final_tracks)):
            from exercise_motion_pkg.rig_playback import sample_rig
            payload = motion._sampling_payload(rig, value)
            payload.update(contactFootTracks=active_tracks,
                           _nativeFootGeometryForSampling=kwargs["native_foot_geometry"],
                           _nativeFootScaleForSampling=kwargs["foot_scale"])
            playback, playback_axes = sample_rig(
                payload, np.arange(len(q) * 128) / 128., wrap=True, return_side_axes=True)
            from exercise_motion_pkg.foot_geometry import shoe_vertices
            diagnostics[label + "DensePenetrationMeters"] = {
                side: float(kwargs["floor_y"] - shoe_vertices(
                    playback[:, rig.names.index(side + "_ankle")],
                    playback[:, rig.names.index(side + "_foot")], playback_axes[side],
                    None, kwargs["foot_scale"],
                    native_geometry=kwargs["native_foot_geometry"]["sides"][side]
                )[:, :, 1].min()) for side in ("left", "right")}
            diagnostics[label + "PlaybackPeakSecondDifferenceMeters"] = float(
                np.linalg.norm(np.diff(playback, n=2, axis=0), axis=-1).max())
        report = copy.deepcopy(saved["controlledMotionFit"]["supportInitializationSolver"])
        report.update(nativeMaterialTracks=final_tracks,
                      materialFloor=receipt["after"], renderReady=True,
                      finalFreeFootPlaybackClearance=receipt)
        captured.update(rig=rig, corrected=corrected, tracks=final_tracks, report=report)
        return corrected, report

    def capture(residual, initial, pattern, *args, **kwargs):
        captured.update(residual=residual, initial=initial.copy())
        raise Captured()

    with monkeypatch.context() as patch:
        patch.setattr(plant, "initialize_joint_plant_coordinates", initializer)
        patch.setattr(motion, "solve_trajectory", capture)
        with pytest.raises(Captured):
            motion.fit_controlled_motion(copy.deepcopy(retained["solverInput"]),
                                         timeout_seconds=180., max_evaluations=1)
    screens = []
    original_screen = motion.contact_iterate_is_feasible
    original_domain = motion.native_material_contact_domain

    def screen(*args, **kwargs):
        result = original_screen(*args, **kwargs)
        screens.append({"args": args, "kwargs": kwargs, "passed": result})
        return result

    def domain(*args, **kwargs):
        result = original_domain(*args, **kwargs)
        diagnostics["materialAdmission"] = result[3]
        diagnostics["materialAdmissionMetrics"] = result[1]
        return result

    with monkeypatch.context() as patch:
        patch.setattr(motion, "contact_iterate_is_feasible", screen)
        patch.setattr(motion, "native_material_contact_domain", domain)
        residual = captured["residual"](captured["initial"])
    diagnostics["checkpointScreens"] = screens
    context = inspect.getclosurevars(captured["residual"]).nonlocals
    diagnostics["checkpointFeasible"] = bool(np.isfinite(context["best_feasible_cost"]))
    diagnostics["sumSquares"] = float(residual @ residual)
    diagnostics["finalContractUnreachable"] = context["last_residual_state"]["finalContract"]["unreachable"]
    rig = captured["rig"]
    projection = context["source_projection_constraint"]
    diagnostics["sourceProjectionSumSquares"] = {}
    projected_tracks = {}
    for label, coordinates in (("before", np.asarray(fixed["coordinates"])),
                               ("after", captured["corrected"])):
        rows = motion._source_projection_fit_rows(
            rig.decode(coordinates), projection,
            motion._source_native_marker_side_axes(rig, coordinates, projection),
            native_sampling_rig={**motion._sampling_payload(rig, coordinates),
                                 "_observationWrap": context["cyclic"]})
        diagnostics["sourceProjectionSumSquares"][label] = float(rows @ rows)
        if projection.get("available"):
            from exercise_motion_pkg.rig_playback import sample_rig
            observations = motion._source_projection_point_observations(projection)
            cursors = np.array([observation["leftFrame"] + observation["alpha"] * (
                observation["rightFrame"] - observation["leftFrame"])
                                for observation in observations])
            sampling = motion._sampling_payload(rig, coordinates)
            sampling["contactFootTracks"] = (
                fixed["contactFootTracks"] if label == "before" else captured["tracks"])
            actual = sample_rig(
                sampling, cursors, wrap=context["cyclic"],
                native_foot_geometry=context["payload"]["nativeFootGeometry"],
                foot_scale=context["material_foot_scale"])
            projected_tracks[label] = [{
                "cursor": float(cursor), "joint": rig.names[observation["jointIndex"]],
                "source": np.asarray(observation["sourcePoint"]).tolist(),
                "projectedPlayback": (
                    projection["projection"] @ point[observation["jointIndex"]]
                    + projection["offset"]).tolist(),
            } for cursor, point, observation in zip(cursors, actual, observations)]
            errors = np.array([np.asarray(row["projectedPlayback"]) - row["source"]
                               for row in projected_tracks[label]])
            diagnostics[label + "ProjectedPlaybackRmsSourceUnits"] = float(
                np.sqrt(np.mean(np.sum(errors * errors, axis=-1))))
    _, metrics, _, verdict = motion.rendered_native_material_contact_domain(
        rig.names, rig.offsets, captured["tracks"], context["subframe_cursors"],
        cyclic=context["cyclic"],
        sampling_payload=motion._sampling_payload(rig, captured["corrected"]),
        native_geometry=context["payload"]["nativeFootGeometry"],
        foot_scale=context["material_foot_scale"])
    diagnostics["renderedMaterialAdmission"] = verdict
    diagnostics["renderedMaterialMetrics"] = metrics
    candidate = copy.deepcopy(saved)
    candidate["fixedRig"] = motion._sampling_payload(captured["rig"], captured["corrected"])
    candidate["fixedRig"]["contactFootTracks"] = captured["tracks"]
    candidate["controlledMotionFit"]["supportInitializationSolver"] = captured["report"]
    for frame, points in zip(candidate["frames"], captured["rig"].decode(captured["corrected"])):
        frame["joints"] = dict(zip(captured["rig"].names, points.tolist()))
    (root / "final-floor-initializer-input.json").write_text(json.dumps(
        {"initializer": candidate, "solverInput": retained["solverInput"]},
        default=lambda v: v.tolist() if isinstance(v, np.ndarray) else str(v)))
    (root / "final-floor-initializer-report.json").write_text(
        json.dumps(diagnostics, indent=2, default=str))
    (root / "final-floor-projected-playback-tracks.json").write_text(
        json.dumps(projected_tracks, indent=2))
    print(json.dumps(diagnostics, indent=2, default=str))
    assert diagnostics["checkpointFeasible"]


@pytest.mark.skipif(not os.environ.get("FINAL_INITIALIZER_FULL_REPLAY"),
                    reason="explicit cached full initializer replay only")
def test_retained_full_initializer_final_floor(monkeypatch):
    from test_native_contact_transition_window import test_retained_material_transition_window

    root = Path(".scratch/source-return-45797465-review/initializer-performance")
    for key, value in {
        "LUNGE_TRANSITION_RIGHT_CANDIDATE": "22:2",
        "LUNGE_TRANSITION_LEFT_CANDIDATE": "28:2",
        "LUNGE_TRANSITION_FULL_SEQUENCE": "1",
        "LUNGE_TRANSITION_LABEL": "final-floor",
        "LUNGE_TRANSITION_COORDINATE_REPLAY": str(
            root / "transition-window-22-2-full-projection-replay-left-28-2-transition-clearance-8.json"),
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("LUNGE_TRANSITION_PRODUCTION_FIT", raising=False)
    align = plant._align_inferred_material_anchors
    clear_free = plant._free_foot_playback_clearance
    trace = {}

    def trace_free_clearance(rig, q, tracks, geometry, scale, floor, pitches, cyclic, **kwargs):
        corrected, report = clear_free(
            rig, q, tracks, geometry, scale, floor, pitches, cyclic, **kwargs)
        refreshed = motion._refresh_native_foot_contact_tracks(rig, corrected, tracks, {})
        for label, coordinates, active_tracks in (
                ("beforeFreeClearance", q, tracks),
                ("afterFreeClearanceOldTracks", corrected, tracks),
                ("afterFreeClearanceRefreshedTracks", corrected, refreshed),
                ("afterFreeClearanceLeftRefresh", corrected, {**tracks, "left": refreshed["left"]}),
                ("afterFreeClearanceRightRefresh", corrected, {**tracks, "right": refreshed["right"]})):
            cursors, clearance = plant._native_playback_sole_clearance(
                rig, coordinates, active_tracks, geometry, scale, floor, pitches, cyclic)
            trace[label] = {
                side: {"worstCursor": float(cursors[np.argmin(values)]),
                       "penetrationMeters": float(-np.min(values)),
                       "cursor30_5ClearanceMeters": float(values[np.where(cursors == 30.5)[0][0]])}
                for side, values in clearance.items()}
        return corrected, report

    def trace_alignment(rig, q, tracks, geometry, scale, pitches, cyclic, **kwargs):
        aligned = align(rig, q, tracks, geometry, scale, pitches, cyclic, **kwargs)
        floor = json.loads((root / "temporal-playback-budgeted-fit-input.json").read_text())[
            "initializer"]["renderFloorY"]
        refreshed = motion._refresh_native_foot_contact_tracks(rig, aligned, tracks, {})
        for label, coordinates, active_tracks in (
                ("beforeAlignment", q, tracks), ("alignmentOldTracks", aligned, tracks),
                ("alignmentRefreshedTracks", aligned, refreshed)):
            cursors, clearance = plant._native_playback_sole_clearance(
                rig, coordinates, active_tracks, geometry, scale, floor, pitches, cyclic)
            trace[label] = {
                side: {"worstCursor": float(cursors[np.argmin(values)]),
                       "penetrationMeters": float(-np.min(values)),
                       "cursor30_5ClearanceMeters": float(values[np.where(cursors == 30.5)[0][0]])}
                for side, values in clearance.items()}
        changes = np.linalg.norm(rig.decode(aligned) - rig.decode(q), axis=-1)
        trace["alignmentMaximumJointChangeMeters"] = {
            name: float(changes[:, index].max()) for index, name in enumerate(rig.names)
            if changes[:, index].max() > 1e-12}
        return aligned

    monkeypatch.setattr(plant, "_align_inferred_material_anchors", trace_alignment)
    monkeypatch.setattr(plant, "_free_foot_playback_clearance", trace_free_clearance)
    try:
        test_retained_material_transition_window(monkeypatch)
    finally:
        (root / "final-floor-alignment-trace.json").write_text(json.dumps(trace, indent=2))
