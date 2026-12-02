"""Opt-in retained-input witnesses for uncertain binding and coupled search.

This inspects the actual producer before initialization. It does not certify a
fitted pose, change observed contact evidence, or run the full optimizer.

Controlled result: triangle 28 / [0, 0, 1], a 0.7-radian component search box
and the retained numerical witness pass frame 56's evaluator. The whole
initializer replay rejects frame 59 (right native shoe -0.0009657487 meters,
plus source-direction violations), after passing frames 0 through 58. The
sequence acceptance test deliberately remains failing when explicitly enabled;
do not promote the witness to production or describe the trajectory as valid.
"""
import copy
import hashlib
import json
import os
import inspect
from pathlib import Path

import numpy as np
import pytest


def _retained_receipt():
    base = Path(__file__).resolve().parents[1] / ".scratch/source-return-45797465-review"
    path = base / "tail-cycle/fit-0e7dda-e0b74b9cbe71-950a18.json"
    assert hashlib.sha256(path.read_bytes()).hexdigest() == (
        "2f5d829bf83d62bfc5f5fbb6bd81a6ed71e557cfd49db9da182fa403dd4ac629")
    return base, json.loads(path.read_text(encoding="utf-8"))


def test_material_seed_diagnostics_separate_source_policy_and_geometry():
    from exercise_motion_pkg.joint_plant_initialization import (
        _material_seed_constraint_diagnostics,
    )
    specs = [{"side": "left"}, {"side": "right"}]
    margins = np.ones(14)
    margins[7] = -.009657486838030582
    margins[11] = -.003911663441235763
    rows = _material_seed_constraint_diagnostics(specs, margins, [{}])
    assert len(rows) == 14
    assert rows[7] == {
        "constraint": "right_native_shoe_floor", "kind": "geometric_requirement",
        "margin": pytest.approx(-.0009657486838030582), "unit": "meters",
    }
    assert rows[11]["constraint"] == "right_foot_source_pitch"
    assert rows[11]["kind"] == "source_reference_policy"
    assert rows[11]["margin"] == margins[11]
    assert rows[12]["constraint"] == "required_joint_pin"
    assert rows[13]["constraint"] == "ankle_height_episode_0"
    with pytest.raises(ValueError, match="do not match"):
        _material_seed_constraint_diagnostics(specs, margins[:-1], [{}])


def _support_forward_extrema(vertices, point, forward, normal, rotation_limit):
    """Linear extrema on a unit support-normal cone intersected with a cap.

    Check the interior, each single active plane, intersections of two planes,
    the cap boundary, and its intersections with each plane. A rotation-vector
    component box is contained in this spherical cap, so this deliberately
    admits MORE orientations than the production search.
    """
    differences = vertices - point
    lengths = np.linalg.norm(differences, axis=1)
    differences = differences[lengths > 1e-10] / lengths[lengths > 1e-10, None]
    rays = np.cross(differences[:, None], differences[None, :]).reshape(-1, 3)
    probes = list(np.vstack((
        rays, -rays, forward[None], normal[None],
        forward - (differences @ forward)[:, None] * differences,
    )))
    height, radius = np.cos(rotation_limit), np.sin(rotation_limit)
    tangent = forward - (forward @ normal) * normal
    if np.linalg.norm(tangent) > 1e-10:
        probes.append(height * normal + radius * tangent / np.linalg.norm(tangent))
    for plane in differences:
        tangent = plane - (plane @ normal) * normal
        denominator = tangent @ tangent
        if denominator < 1e-12:
            continue
        center = -height * (plane @ normal) * tangent / denominator
        remaining = radius**2 - center @ center
        if remaining < -1e-12:
            continue
        direction = np.cross(normal, tangent)
        direction /= np.linalg.norm(direction)
        for sign in (-1, 1):
            probes.append(height * normal + center
                          + sign * np.sqrt(max(0., remaining)) * direction)
    probes = np.asarray(probes)
    lengths = np.linalg.norm(probes, axis=1)
    probes = probes[lengths > 1e-9] / lengths[lengths > 1e-9, None]
    probes = probes[
        (np.min(probes @ differences.T, axis=1) >= -1e-8)
        & (probes @ normal >= height - 1e-8)]
    return float(np.max(probes @ forward)) if len(probes) else None


@pytest.mark.skipif(
    not os.environ.get("LUNGE_MATERIAL_FRAME56_BINDING_REPLAY"),
    reason="requires explicitly selected retained production source",
)
def test_retained_frame56_forefoot_reselection_exceeds_rotation_search(monkeypatch):
    from exercise_motion_pkg import contact_interpolation as contacts
    from exercise_motion_pkg.body_surface_geometry import native_shoe_region_candidates
    from exercise_motion_pkg.controlled_motion import fit_controlled_motion

    base, receipt = _retained_receipt()
    prior = json.loads((base / "initializer-performance/frame56-normal-cone-extrema.json")
                       .read_text(encoding="utf-8"))
    source_lower = prior["left"]["sourceRange"][0]
    original = contacts._bind_native_material_episode
    captured = []

    class Captured(Exception):
        pass

    def inspect_binding(vertices, triangles, points, axes, frames, ankle, foot,
                        role, normal, offset, geometry, side, **kwargs):
        if side != "left" or role != "forefoot" or list(frames) != [56]:
            return original(vertices, triangles, points, axes, frames, ankle, foot,
                            role, normal, offset, geometry, side, **kwargs)
        forward = points[56, foot] - points[56, ankle]
        forward /= np.linalg.norm(forward)
        candidates = native_shoe_region_candidates(
            vertices, triangles, points[:, ankle], points[:, foot], axes, frames, role)
        seen = set()
        for triangle, barycentric in candidates:
            point = barycentric @ vertices[56, triangles[triangle]]
            identity = tuple(np.round(point, 8))
            if identity in seen:
                continue
            seen.add(identity)
            maximum = _support_forward_extrema(
                vertices[56], point, forward, normal, np.sqrt(3.) * .35)
            if maximum is not None:
                captured.append({
                    "triangle": int(triangle), "barycentric": barycentric.tolist(),
                    "maximumForwardY": maximum,
                })
        raise Captured

    monkeypatch.setattr(contacts, "_bind_native_material_episode", inspect_binding)
    with pytest.raises(Captured):
        fit_controlled_motion(copy.deepcopy(receipt["payload"]), max_evaluations=0,
                              **receipt["fitKwargs"])
    assert captured
    maximum = max(row["maximumForwardY"] for row in captured)
    # Every point inside a clipped triangle is a convex combination of its
    # vertices. If that point supports the whole shoe, each weighted vertex
    # must also lie on the plane. Testing vertices covers the continuous region.
    assert maximum < source_lower
    print(json.dumps({"candidateExtrema": captured,
                      "sourceLowerForwardY": source_lower,
                      "maximumForwardY": maximum}))


@pytest.mark.skipif(
    not os.environ.get("LUNGE_MATERIAL_FRAME56_COUPLED_REPLAY"),
    reason="requires explicitly selected retained production source",
)
def test_retained_frame56_coupled_contact_search(monkeypatch):
    """Diagnostic only: search rigid native regions without changing evidence."""
    from scipy.optimize import least_squares
    from exercise_motion_pkg import joint_plant_initialization as plant
    from exercise_motion_pkg.body_surface_geometry import native_shoe_region_candidates
    from exercise_motion_pkg.material_region_support import shoe_triangles
    from exercise_motion_pkg.controlled_motion import fit_controlled_motion
    from exercise_motion_pkg.foot_geometry import shoe_vertices
    from exercise_motion_pkg.support_geometry import _native_side_axes_for_coordinates

    _, receipt = _retained_receipt()
    reports = []
    solve = plant._solve_material_seed_frame

    class Captured(Exception):
        pass

    # Exercise the historical per-key evaluator at the failing frame, without
    # claiming that skipped prefix frames or downstream trajectory checks pass.
    source = inspect.getsource(plant._per_key_material_seed).replace(
        "def _per_key_material_seed(", "def _coupled_material_seed(", 1).replace(
        "for frame in range(len(points)):", "for frame in [56]:")
    namespace = dict(vars(plant))
    exec(source, namespace)
    monkeypatch.setattr(plant, "_coupled_material_seed", namespace["_coupled_material_seed"])
    monkeypatch.setattr(plant, "_root_track", lambda *a, **k: (
        None, {"feasible": False, "reason": "diagnostic_frame56_only"}))

    def search(evaluate, seeds, bounds, **kwargs):
        state = inspect.getclosurevars(evaluate).nonlocals
        rig, baseline, frame = state["rig"], state["baseline"], state["frame"]
        points, geometry = state["points"], state["geometry"]
        axes = _native_side_axes_for_coordinates(rig, baseline, {})
        triangles = shoe_triangles()
        side = "left"
        ai, ti = [rig.names.index(f"{side}_{part}") for part in ("ankle", "foot")]
        vertices = shoe_vertices(points[:, ai], points[:, ti], axes[side],
                                 None, state["scale"],
                                 native_geometry=geometry["sides"][side])
        entry, old_point = state["owners"][side]
        original_episode = copy.deepcopy(entry["episode"])
        candidates = native_shoe_region_candidates(
            vertices, triangles, points[:, ai], points[:, ti], axes[side], [frame],
            original_episode["regionRole"])
        seen = set()
        bounded = bounds.copy()
        for i, (_, kind, _) in enumerate(state["variables"]):
            bounded[3 + 3*i:6 + 3*i] = .7 if kind == "rotation" else .12
        for triangle, barycentric in [(original_episode["triangleIndex"],
                                       np.array(original_episode["barycentric"])), *candidates]:
            point = barycentric @ vertices[frame, triangles[triangle]]
            identity = tuple(np.round(point, 8))
            if identity in seen:
                continue
            seen.add(identity)
            # Selection and target are both inferred at the source pose. Keep
            # the observed plane, role, time and stationary status untouched.
            normal = np.asarray(original_episode["surfaceNormal"])
            target = np.asarray(original_episode["targetWorld"]) + point - old_point
            target += (original_episode["planeOffsetMeters"] - target @ normal) * normal
            entry["episode"]["targetWorld"] = target.tolist()
            state["owners"][side] = (entry, point)
            result = least_squares(
                lambda x: np.minimum(evaluate(x)[0], 0.), np.zeros(len(bounds)),
                bounds=(-bounded, bounded), max_nfev=70,
                ftol=1e-9, xtol=1e-9, gtol=1e-9)
            margins, coordinates = evaluate(result.x)
            reports.append({"triangle": int(triangle), "barycentric": barycentric.tolist(),
                            "minimumMargin": float(min(margins)),
                            "margins": margins.tolist(), "value": result.x.tolist(),
                            "encodingAvailable": coordinates is not None})
        reports.sort(key=lambda row: row["minimumMargin"], reverse=True)
        refinements = []
        for row in reports[:2]:
            point = np.asarray(row["barycentric"]) @ vertices[frame, triangles[row["triangle"]]]
            target = np.asarray(original_episode["targetWorld"]) + point - old_point
            target += (original_episode["planeOffsetMeters"] - target @ normal) * normal
            entry["episode"]["targetWorld"] = target.tolist()
            state["owners"][side] = (entry, point)
            best = solve(evaluate, [np.asarray(row["value"])], bounded)
            refinements.append({"triangle": row["triangle"], "score": best[0],
                                "value": best[1].tolist(),
                                "margins": evaluate(best[1])[0].tolist()})
        print(json.dumps({"diagnosticOnly": True, "candidateCount": len(reports),
                          "bestCases": reports[:3], "refinements": refinements}))
        raise Captured

    namespace["_solve_material_seed_frame"] = search
    with pytest.raises(Captured):
        fit_controlled_motion(copy.deepcopy(receipt["payload"]), max_evaluations=0,
                              **receipt["fitKwargs"])
    assert reports


@pytest.mark.skipif(
    not os.environ.get("LUNGE_MATERIAL_COUPLED_SEQUENCE_REPLAY"),
    reason="requires explicitly selected retained production source",
)
def test_retained_coupled_binding_sequence(monkeypatch):
    """Controlled follow-through of the frame witness, never production policy."""
    from exercise_motion_pkg import joint_plant_initialization as plant
    from exercise_motion_pkg import contact_interpolation as contacts
    from exercise_motion_pkg import body_surface_geometry as surface
    from exercise_motion_pkg.controlled_motion import fit_controlled_motion

    _, receipt = _retained_receipt()
    bind = contacts._bind_native_material_episode

    def candidate_binding(vertices, triangles, points, axes, frames, ankle, foot,
                          role, normal, offset, geometry, side, **kwargs):
        if side != "left" or role != "forefoot" or list(frames) != [56]:
            return bind(vertices, triangles, points, axes, frames, ankle, foot,
                        role, normal, offset, geometry, side, **kwargs)

        def selected(*args):
            point = vertices[56, triangles[28, 2]]
            target = point + (offset - point @ normal) * normal
            return {"triangleIndex": 28, "barycentric": [0., 0., 1.],
                    "targetWorld": target.tolist()}

        with monkeypatch.context() as context:
            context.setattr(surface, "select_native_shoe_material_point", selected)
            result = bind(vertices, triangles, points, axes, frames, ankle, foot,
                          role, normal, offset, geometry, side, **kwargs)
        # Track v2 has a closed schema. Keep diagnostic provenance outside the
        # payload instead of inventing an accepted observed-evidence field.
        print(json.dumps({"bindingKind": "inferred", "diagnosticOnly": True,
                          "selection": result}), flush=True)
        return result

    monkeypatch.setattr(contacts, "_bind_native_material_episode", candidate_binding)
    source = inspect.getsource(plant._per_key_material_seed).replace(
        "def _per_key_material_seed(", "def _coupled_material_seed(", 1).replace(
        "variables.append((spec, 'rotation', .35))",
        "variables.append((spec, 'rotation', .7))")
    namespace = dict(vars(plant))
    exec(source, namespace)
    monkeypatch.setattr(plant, "_coupled_material_seed", namespace["_coupled_material_seed"])
    solve = plant._solve_material_seed_frame

    def witness_seed(evaluate, seeds, bounds, **kwargs):
        frame = inspect.getclosurevars(evaluate).nonlocals["frame"]
        if frame == 56:
            seeds = [np.array([
                .06515610882725198, -.04050849044993782, .032089549142376064,
                .6375596244599251, -.13547303558541982, -.5140578184701596,
                .19842517266933146, .03924657520384354, -.18435685368733568,
            ]), *seeds]
        result = solve(evaluate, seeds, bounds, **kwargs)
        print(json.dumps({"frame": frame, "score": result[0]}), flush=True)
        return result

    namespace["_solve_material_seed_frame"] = witness_seed
    initialize = plant.initialize_joint_plant_coordinates
    reports = []

    class Captured(Exception):
        pass

    def capture(*args, **kwargs):
        coordinates, report = initialize(*args, **kwargs)
        reports.append(report)
        summary = copy.deepcopy(report)
        summary.get("root", {}).get("endpointSeedAttempt", {}).pop(
            "feasiblePrefixOffsetsMeters", None)
        summary.get("nativeFloorBodyHeightGauge", {}).pop("gauge", None)
        print(json.dumps({"diagnosticOnly": True, "coordinatesAvailable": coordinates is not None,
                          "report": summary}, default=lambda v: (
                              v.tolist() if isinstance(v, np.ndarray) else str(v))), flush=True)
        raise Captured

    monkeypatch.setattr(plant, "initialize_joint_plant_coordinates", capture)
    with pytest.raises(Captured):
        outcome = fit_controlled_motion(copy.deepcopy(receipt["payload"]), max_evaluations=0,
                                        **receipt["fitKwargs"])
        print({"initializerNotReached": True, "outcome": outcome[1].get("reason")}, flush=True)
    assert reports[0].get("feasible") is True
    assert reports[0].get("renderReady") is True
