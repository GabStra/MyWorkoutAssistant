"""Opt-in short-window replay; never certifies the retained full trajectory."""
import copy
import inspect
import json
import os
from time import monotonic

import numpy as np
import pytest

from test_native_contact_binding_frame56 import _retained_receipt


def test_transition_clearance_moves_only_unowned_endpoint(monkeypatch):
    from exercise_motion_pkg import joint_plant_initialization as plant

    coordinates = np.zeros((4, 3))
    tracks = {"version": 2, "left": {"active": [True, True, False, True],
                                    "episodes": []}}
    monkeypatch.setattr(plant, "_native_playback_sole_clearance",
                        lambda *a, **k: (np.array([1.5, 2.5]),
                                        {"left": np.array([-.003, -.003])}))
    lifted = {}

    def lift(rig, value, side, amounts):
        lifted[side] = np.flatnonzero(amounts).tolist()
        return value.copy()

    monkeypatch.setattr(plant, "_lift_free_foot_frames", lift)
    plant._free_foot_playback_clearance(
        None, coordinates, tracks, {}, 1., 0., {}, False,
        limit=.002, iterations=1)
    assert lifted["left"] == [2]
    assert lifted["right"] == []


def test_noncyclic_free_endpoint_is_clearance_owner(monkeypatch):
    """A genuinely free trajectory endpoint owns its rendered floor deficit."""
    from exercise_motion_pkg import joint_plant_initialization as plant

    coordinates = np.zeros((4, 3))
    tracks = {"version": 2, "left": {"active": [False] * 4, "episodes": []}}
    monkeypatch.setattr(
        plant, "_native_playback_sole_clearance",
        lambda *a, **k: (np.array([2.5, 3.]), {"left": np.array([-.003, -.003])}))
    lifted = {}

    def lift(rig, value, side, amounts):
        lifted[side] = np.flatnonzero(amounts).tolist()
        return value.copy()

    monkeypatch.setattr(plant, "_lift_free_foot_frames", lift)
    corrected, report = plant._free_foot_playback_clearance(
        None, coordinates, tracks, {}, 1., 0., {}, False,
        limit=.002, iterations=1)

    assert 3 in lifted["left"]
    assert report["liftedFrameCountBySide"]["left"] > 0
    np.testing.assert_array_equal(corrected, coordinates)


@pytest.mark.skipif(
    not os.environ.get("LUNGE_MATERIAL_TRANSITION_REPLAY"),
    reason="explicit retained-source diagnostic only",
)
def test_retained_material_transition_window(monkeypatch):
    from exercise_motion_pkg import joint_plant_initialization as plant
    from exercise_motion_pkg import contact_interpolation as contacts
    from exercise_motion_pkg import body_surface_geometry as surface
    from exercise_motion_pkg.controlled_motion import fit_controlled_motion

    base, receipt = _retained_receipt()
    right_candidate = os.environ.get("LUNGE_TRANSITION_RIGHT_CANDIDATE")
    left_candidate = os.environ.get("LUNGE_TRANSITION_LEFT_CANDIDATE")
    full_sequence = bool(os.environ.get("LUNGE_TRANSITION_FULL_SEQUENCE"))
    window_start, window_end = map(int, os.environ.get(
        "LUNGE_TRANSITION_WINDOW", "55:63").split(":"))
    label = os.environ.get("LUNGE_TRANSITION_LABEL", "")
    production_fit = bool(os.environ.get("LUNGE_TRANSITION_PRODUCTION_FIT"))
    report = {"diagnosticOnly": True, "frames": [], "bindings": [],
              "rightEpisodeCandidate": right_candidate, "fullSequence": full_sequence}
    bind = contacts._bind_native_material_episode

    def candidate_binding(vertices, triangles, points, axes, frames, ankle, foot,
                          role, normal, offset, geometry, side, **kwargs):
        override = ((side == "left" and role == "forefoot" and list(frames) == [56])
                    or (side == "left" and role == "forefoot" and left_candidate)
                    or (side == "right" and role == "forefoot" and right_candidate))
        if override:
            triangle, corner = (tuple(map(int, left_candidate.split(":")))
                                if side == "left" and left_candidate else
                                (28, 2) if side == "left"
                                else tuple(map(int, right_candidate.split(":"))))
            candidates = surface.native_shoe_region_candidates(
                vertices, triangles, points[:, ankle], points[:, foot], axes, frames, role)
            assert any(t == triangle and np.allclose(b, np.eye(3)[corner])
                       for t, b in candidates), "diagnostic point must belong to observed region"
            def selected(*args):
                point = vertices[frames[0], triangles[triangle, corner]]
                target = point + (offset - point @ normal) * normal
                barycentric = np.eye(3)[corner].tolist()
                return {"triangleIndex": triangle, "barycentric": barycentric,
                        "targetWorld": target.tolist()}
            with monkeypatch.context() as context:
                context.setattr(surface, "select_native_shoe_material_point", selected)
                result = bind(vertices, triangles, points, axes, frames, ankle, foot,
                              role, normal, offset, geometry, side, **kwargs)
        else:
            result = bind(vertices, triangles, points, axes, frames, ankle, foot,
                          role, normal, offset, geometry, side, **kwargs)
        if set(frames).intersection(range(55, 63)):
            report["bindings"].append({
                "side": side, "role": role, "frames": list(map(int, frames)),
                "binding": copy.deepcopy(result),
            })
        return result

    monkeypatch.setattr(contacts, "_bind_native_material_episode", candidate_binding)
    # Historical controlled replays deliberately retain the old per-key owner;
    # production now uses the whole-trajectory solver.
    source = inspect.getsource(plant._per_key_material_seed).replace(
        "def _per_key_material_seed(", "def _coupled_material_seed(", 1)
    if not full_sequence:
        source = source.replace(
            "for frame in range(len(points)):",
            f"for frame in range({window_start}, {window_end}):")
    source = source.replace(
        "variables.append((spec, 'rotation', .35))",
        "variables.append((spec, 'rotation', .7))")
    replay_path = os.environ.get("LUNGE_TRANSITION_COORDINATE_REPLAY")
    retained_frames = {}
    if replay_path:
        retained = json.loads(open(replay_path, encoding="utf-8").read())
        retained_frames = {row["frame"]: row for row in retained["frames"]}
    source = source.replace("encoded = project(encoded)",
                            "encoded = trace_project(rig, encoded, project, geometry, scale, floor_y)")
    namespace = dict(vars(plant))

    def trace_project(rig, coordinates, project, geometry, scale, floor_y):
        from exercise_motion_pkg.foot_geometry import shoe_vertices
        from exercise_motion_pkg.support_geometry import _native_side_axes_for_coordinates
        projected = project(coordinates)
        report["projectionTrace"] = {}
        for label, value in (("before", coordinates), ("after", projected)):
            points = rig.decode(value)
            axes = _native_side_axes_for_coordinates(rig, value, {})
            clearance = {}
            for side in ("left", "right"):
                ai, ti = [rig.names.index(f"{side}_{part}") for part in ("ankle", "foot")]
                shoe = shoe_vertices(points[:, ai], points[:, ti], axes[side], None, scale,
                                     native_geometry=geometry["sides"][side])
                clearance[side] = (shoe[:, :, 1].min(axis=1) - floor_y).tolist()
            report["projectionTrace"][label] = clearance
        return projected

    namespace["trace_project"] = trace_project
    exec(source, namespace)
    solve = plant._solve_material_seed_frame

    def probe(evaluate, seeds, bounds, **kwargs):
        state = inspect.getclosurevars(evaluate).nonlocals
        state.update({key: parameter.default
                      for key, parameter in inspect.signature(evaluate).parameters.items()
                      if parameter.default is not inspect.Parameter.empty})
        frame = state["frame"]
        if frame == 55 and os.environ.get("LUNGE_TRANSITION_GEOMETRY_TRACE"):
            from scipy.optimize import least_squares
            from scipy.spatial.transform import Rotation
            from exercise_motion_pkg.foot_geometry import shoe_vertices
            from exercise_motion_pkg.material_region_support import shoe_triangles
            from exercise_motion_pkg.support_geometry import _native_side_axes_for_coordinates

            rig, baseline, points = state["rig"], state["baseline"], state["points"]
            axes = _native_side_axes_for_coordinates(rig, baseline, {})
            triangles = shoe_triangles()
            spec = next(s for s in state["altered"] if s["side"] == "right")
            ai, ti = spec["indices"][2:]
            vertices = shoe_vertices(points[:, ai], points[:, ti], axes["right"],
                                     None, state["scale"],
                                     native_geometry=state["geometry"]["sides"]["right"])
            entry, _ = state["owners"]["right"]
            episode = entry["episode"]
            candidates = surface.native_shoe_region_candidates(
                vertices, triangles, points[:, ai], points[:, ti], axes["right"],
                entry["frames"], episode["regionRole"])
            candidates.insert(0, (episode["triangleIndex"], episode["barycentric"]))
            allowed = next(float(r[4]) for r in plant.ARTICULATIONS
                           if r[0] == "right_ankle")
            results, seen = [], set()
            for triangle, barycentric in candidates:
                material = np.einsum("v,fvc->fc", barycentric, vertices[:, triangles[triangle]])
                identity = tuple(np.round(material[55], 9))
                if identity in seen:
                    continue
                seen.add(identity)
                previous = np.zeros(3)
                candidate = {"triangle": int(triangle),
                             "barycentric": np.asarray(barycentric).tolist(), "frames": []}
                for f in range(55, 63):
                    source_vector = state["reference"][f, ti] - state["reference"][f, ai]
                    source_local = state["basis"][f].T @ source_vector

                    def margins(rotation_vector):
                        rotation = Rotation.from_rotvec(rotation_vector).as_matrix()
                        relative_shoe = (vertices[f] - material[f]) @ rotation.T
                        target = rotation @ (points[f, ti] - points[f, ai])
                        pose = plant._foot_pose_report(source_local, state["basis"][f].T @ target)
                        return np.r_[relative_shoe[:, 1] / .1, np.deg2rad(
                            allowed - np.abs([pose["headingDeltaDegrees"],
                                              pose["pitchDeltaDegrees"]]))]

                    fit = least_squares(lambda x: np.minimum(margins(x), 0.),
                                        previous, bounds=(-np.ones(3), np.ones(3)),
                                        max_nfev=100, ftol=1e-10, xtol=1e-10, gtol=1e-10)
                    previous = fit.x
                    candidate["frames"].append({
                        "frame": f, "margin": float(margins(fit.x).min()),
                        "rotation": fit.x.tolist(), "sourceLocal": source_local.tolist()})
                candidate["worstMargin"] = min(r["margin"] for r in candidate["frames"])
                results.append(candidate)
            report["continuousEpisodeGeometry"] = sorted(results, key=lambda r: -r["worstMargin"])
            raise Captured
        row = {"frame": frame, "owners": {
            side: copy.deepcopy(entry["episode"])
            for side, (entry, _) in state["owners"].items()},
            "variables": [(spec["side"], kind) for spec, kind, _ in state["variables"]],
            "sourceFeet": {
                spec["side"]: (state["reference"][frame, spec["indices"][3]]
                              - state["reference"][frame, spec["indices"][2]]).tolist()
                for spec in state["altered"]},
            "attempts": []}
        report["frames"].append(row)
        if retained_frames:
            value = np.asarray(retained_frames[frame]["attempts"][-1]["coordinates"])
            margins, coordinates = evaluate(value)
            result = (float(np.min(margins)), value, coordinates)
            row["attempts"].append({"retainedCoordinates": True, "margin": result[0],
                                   "coordinates": value.tolist()})
            assert result[0] >= -1e-8, "retained initializer inputs no longer replay"
            return result
        if frame == 56:
            seeds = [np.array([
                .06515610882725198, -.04050849044993782, .032089549142376064,
                .6375596244599251, -.13547303558541982, -.5140578184701596,
                .19842517266933146, .03924657520384354, -.18435685368733568,
            ]), *seeds]
        result = solve(evaluate, seeds, bounds, **kwargs)
        row["attempts"].append({"rotationBox": .7, "margin": result[0],
                                "coordinates": result[1].tolist()})
        if result[0] < -1e-8:
            expanded = bounds.copy()
            for i, (_, kind, _) in enumerate(state["variables"]):
                if kind == "rotation":
                    expanded[3 + 3*i:6 + 3*i] = 1.
            result = solve(evaluate, [result[1], *seeds], expanded, **kwargs)
            row["attempts"].append({"rotationBox": 1., "margin": result[0],
                                    "coordinates": result[1].tolist()})
        row["constraints"] = plant._material_seed_constraint_diagnostics(
            state["specs"], evaluate(result[1])[0], state["heights"])
        return result

    namespace["_solve_material_seed_frame"] = probe
    monkeypatch.setattr(plant, "_coupled_material_seed", namespace["_coupled_material_seed"])
    if not full_sequence or retained_frames:
        monkeypatch.setattr(plant, "_root_track", lambda *a, **k: (
            None, {"feasible": False, "reason": "diagnostic_window_only"}))
    initialize = plant.initialize_joint_plant_coordinates

    class Captured(Exception):
        pass

    def capture(*args, **kwargs):
        started = monotonic()
        coordinates, outcome = initialize(*args, **kwargs)
        report["initializerSeconds"] = monotonic() - started
        report["initializer"] = outcome
        report["coordinatesAvailable"] = coordinates is not None
        if full_sequence and coordinates is not None:
            from exercise_motion_pkg.controlled_motion import _sampling_payload
            rig = args[0]
            tracks = outcome["nativeMaterialTracks"]
            sampling = _sampling_payload(rig, coordinates)
            sampling.update(version=1, contactFootTracks=tracks)
            measured = plant._native_playback_sole_clearance(
                rig, coordinates, tracks, kwargs["native_foot_geometry"],
                kwargs["foot_scale"], kwargs["floor_y"], kwargs["rest_pitch_radians"],
                kwargs["cyclic"])
            report["denseClearance"] = {
                "cursors": measured[0].tolist(),
                "bySide": {side: values.tolist() for side, values in measured[1].items()}}
            artifact = json.loads((base / "production-generation/bake.json").read_text(
                encoding="utf-8"))["artifacts"][0]
            candidate = artifact["export_payload"]
            candidate["fixedRig"] = sampling
            candidate["controlledMotionFit"] = {
                "applied": False, "diagnosticOnly": True,
                "reason": "initializer_only_not_production_fit",
                "supportInitializationSolver": outcome}
            points = rig.decode(coordinates)
            for frame, values in zip(candidate["frames"], points):
                frame["joints"] = dict(zip(rig.names, values.tolist()))
            candidate["preRenderDeterministicGate"] = {
                "passed": False, "diagnosticOnly": True,
                "reason": "native_subframe_floor_penetration"}
            artifact["export_payload"] = candidate
            candidate_name = ("transition-candidate-plane-owned.json" if left_candidate
                              else "transition-candidate.json")
            if label:
                candidate_name = candidate_name.replace(".json", f"-{label}.json")
            path = base / "initializer-performance" / candidate_name
            path.write_text(json.dumps(artifact, default=lambda v: (
                v.tolist() if isinstance(v, np.ndarray) else str(v))), encoding="utf-8")
        if production_fit:
            return coordinates, outcome
        raise Captured

    monkeypatch.setattr(plant, "initialize_joint_plant_coordinates", capture)
    try:
        if production_fit:
            candidate, fit_report = fit_controlled_motion(
                copy.deepcopy(receipt["payload"]), **{
                    **receipt["fitKwargs"], "max_evaluations": 1, "timeout_seconds": 60})
            report["productionFit"] = fit_report
            (base / f"initializer-performance/transition-production-fit-{label}.json").write_text(
                json.dumps({"candidate": candidate, "report": fit_report}, default=lambda v: (
                    v.tolist() if isinstance(v, np.ndarray) else str(v))), encoding="utf-8")
        else:
            with pytest.raises(Captured):
                fit_controlled_motion(copy.deepcopy(receipt["payload"]), max_evaluations=0,
                                      **receipt["fitKwargs"])
    finally:
        suffix = "" if right_candidate is None else "-" + right_candidate.replace(":", "-")
        if os.environ.get("LUNGE_TRANSITION_GEOMETRY_TRACE"):
            suffix += "-geometry"
        if full_sequence:
            suffix += "-full"
        if retained_frames:
            suffix += "-projection-replay"
        if (window_start, window_end) != (55, 63):
            suffix += f"-window-{window_start}-{window_end}"
        if left_candidate:
            suffix += "-left-" + left_candidate.replace(":", "-")
        if label:
            suffix += "-" + label
        path = base / f"initializer-performance/transition-window{suffix}.json"
        path.write_text(json.dumps(report, indent=2, default=lambda v: (
            v.tolist() if isinstance(v, np.ndarray) else str(v))), encoding="utf-8")
        print(path)
    if "continuousEpisodeGeometry" in report:
        assert report["continuousEpisodeGeometry"]
        return
    if full_sequence:
        assert report["initializer"].get("feasible") is True
        assert report["initializer"].get("renderReady") is True
        return
    assert len(report["frames"]) == window_end - window_start
    assert all(row["attempts"][-1]["margin"] >= -1e-8 for row in report["frames"])
