"""Opt-in exact-input material witness and whole-initializer acceptance.

The local witness is not whole-initializer acceptance. The separate all-frame
test must pass before this path can be considered production-ready.
"""
import copy
import inspect
import json
import os
from pathlib import Path
import sys

import numpy as np
import pytest
from scipy.spatial.transform import Rotation


def test_material_seed_stops_at_feasible_boundary_before_polishing(monkeypatch):
    from exercise_motion_pkg import joint_plant_initialization as plant

    calls = []

    def evaluate(value):
        calls.append(value.copy())
        # A material point on the sole cannot have positive floor clearance.
        return np.array([0., .2]), value[None].copy()

    def unexpected_polish(*args, **kwargs):
        pytest.fail("A feasible boundary pose must not be polished")

    monkeypatch.setattr(plant, "minimize", unexpected_polish)
    seed = np.array([.02, -.03, .04])
    score, value, coordinates = plant._solve_material_seed_frame(
        evaluate, [seed], np.full(3, .12))
    assert len(calls) == 1
    assert score == 0.
    np.testing.assert_array_equal(value, seed)
    np.testing.assert_array_equal(coordinates, seed[None])


@pytest.mark.parametrize("invalid", ["margin", "bounds", "encoding", "nonfinite"])
def test_material_seed_early_exit_preserves_feasibility_checks(monkeypatch, invalid):
    from exercise_motion_pkg import joint_plant_initialization as plant

    calls = []
    probe = np.array([.13 if invalid == "bounds" else .01])
    valid = np.array([.02])

    def evaluate(value):
        calls.append(value.copy())
        if np.array_equal(value, probe):
            margin = -2e-8 if invalid == "margin" else 0.
            coordinates = (None if invalid == "encoding" else
                           np.array([[np.nan]]) if invalid == "nonfinite" else value[None])
            return np.array([margin]), coordinates
        return np.array([0.]), value[None]

    def solver(fun, *args, **kwargs):
        # An invalid evaluation must return its unchanged restoration residual.
        residual = fun(probe)
        expected = -1.02e-6 if invalid == "margin" else -1e-6
        np.testing.assert_allclose(residual, [expected], rtol=0., atol=1e-15)
        fun(valid)
        pytest.fail("The valid bounded pose should stop the solve")

    monkeypatch.setattr(plant, "least_squares", solver)
    score, value, coordinates = plant._solve_material_seed_frame(
        evaluate, [np.zeros(1)], np.array([.12]))
    assert len(calls) == 2
    assert score == 0.
    np.testing.assert_array_equal(value, valid)
    np.testing.assert_array_equal(coordinates, valid[None])


@pytest.mark.skipif(
    not os.environ.get("LUNGE_MATERIAL_FRAME82_REPLAY"),
    reason="requires explicitly selected retained production source",
)
def test_retained_material_frame82(monkeypatch, capsys):
    root = Path(__file__).resolve().parents[1]
    script = root / ".scratch/source-return-45797465-review/diagnose_root.py"
    monkeypatch.syspath_prepend(str(script.parent))
    monkeypatch.setattr(sys, "argv", [str(script), "--frame", "82"])
    source = script.read_text().replace("OUT.mkdir(exist_ok=True)", "pass")
    namespace = {"__file__": str(script), "__name__": "diagnostic"}
    boundary = source.index("original = plant._root_track")
    exec(source[:boundary], namespace)
    plant = namespace["plant"]
    for name in ("_root_track", "_make_specs", "initialize_joint_plant_coordinates"):
        monkeypatch.setattr(plant, name, getattr(plant, name))
    from exercise_motion_pkg.foot_geometry import shoe_vertices
    from exercise_motion_pkg.contact_heel_repair import (
        _encode_targets, _encode_foot_world_orientations,
    )
    from exercise_motion_pkg.support_geometry import _native_side_axes_for_coordinates
    from exercise_motion_pkg.body_surface_geometry import evaluate_contact_patch
    from exercise_motion_pkg.material_region_support import shoe_triangles
    from exercise_motion_pkg.supported_contact_rig import project_supported_native_foot_coordinates

    def coupled(specs, count, deadline, cyclic, fps, **kwargs):
        owner = inspect.currentframe().f_back.f_locals
        frame = 82
        altered = copy.deepcopy(specs)
        closure = inspect.getclosurevars(altered[0]["projectEmittedPoints"]).nonlocals
        rig, baseline = closure["rig"], closure["baseline"]
        names, points, *_ = altered[0]["sourceHingeContext"]
        for spec in altered:
            spec.pop("projectEmittedPoints", None)
        inputs = namespace["make_kwargs"]
        episode = next(
            row for row in owner["native_foot_tracks"]["right"]["episodes"]
            if row["startFrame"] <= frame <= row["endFrame"]
            and row.get("targetWorld") is not None
        )
        axes = _native_side_axes_for_coordinates(rig, baseline, {})
        world = rig.global_rotations(baseline)[names.index("right_foot")][frame]
        actual = rig.decode(baseline)
        ankle, toe = (names.index("right_" + part) for part in ("ankle", "foot"))
        primitive = episode["primitiveId"]
        patch = {"primitiveId": primitive, "points": [{
            "triangleIndex": episode["triangleIndex"],
            "barycentric": episode["barycentric"],
        }]}

        def surface(decoded, side_axes, side):
            ai, ti = (names.index(side + "_" + part) for part in ("ankle", "foot"))
            return shoe_vertices(
                decoded[:, ai], decoded[:, ti], side_axes[side], None,
                inputs["foot_scale"],
                native_geometry=inputs["native_foot_geometry"]["sides"][side],
            )

        def material(vertices):
            return evaluate_contact_patch(
                {primitive: {"vertices": vertices, "triangles": shoe_triangles()}},
                patch,
            )[0, 0]

        vertices = surface(
            actual[frame:frame + 1],
            {side: values[frame:frame + 1] for side, values in axes.items()},
            "right",
        )
        material_offset = material(vertices) - actual[frame, ankle]
        foot_vector = actual[frame, toe] - actual[frame, ankle]
        originals = [(spec["targetAnkle"][frame].copy(),
                      spec["targetToe"][frame].copy()) for spec in altered]

        def geometry(coordinates):
            decoded = rig.decode(coordinates)
            side_axes = _native_side_axes_for_coordinates(
                rig, coordinates, {}, frame_indices=np.array([frame]))
            surfaces = [surface(decoded, side_axes, side) for side in ("left", "right")]
            clearance = np.array([v[:, :, 1].min() - inputs["floor_y"] for v in surfaces])
            error = material(surfaces[1]) - episode["targetWorld"]
            return clearance, error

        def evaluate(value):
            rotation = Rotation.from_rotvec(value[6:9]).as_matrix()
            altered[0]["targetAnkle"][frame] = originals[0][0] + value[3:6]
            altered[0]["targetToe"][frame] = originals[0][1] + value[3:6]
            altered[1]["targetAnkle"][frame] = episode["targetWorld"] - rotation @ material_offset
            altered[1]["targetToe"][frame] = altered[1]["targetAnkle"][frame] + rotation @ foot_vector
            margins, knees = plant._frame_state(altered, frame, value[:3])
            assert knees is not None
            assert np.min(margins) >= 0.
            target = points[frame:frame + 1].copy() + value[:3]
            for spec, knee in zip(altered, knees):
                _, ki, ai, ti = spec["indices"]
                target[0, ki] = knee
                target[0, ai] = spec["targetAnkle"][frame]
                target[0, ti] = spec["targetToe"][frame]
            coordinates = baseline[frame:frame + 1].copy()
            coordinates[:, :3] += value[:3]
            coordinates = _encode_targets(rig, coordinates, target, closure["moving"])
            assert coordinates is not None, "exact fixed-rig encoding failed"
            coordinates = _encode_foot_world_orientations(rig, coordinates, {
                "right": {"frames": np.array([0]), "worldRotations": (rotation @ world)[None]},
            })
            clearance, error = geometry(coordinates)
            pose = plant._foot_pose_report(
                originals[1][1] - originals[1][0], rotation @ foot_vector)
            direction = np.deg2rad(15. - np.abs([
                pose["headingDeltaDegrees"], pose["pitchDeltaDegrees"]]))
            return {
                "value": value.tolist(), "marginsDegrees": np.rad2deg(margins).tolist(),
                "clearanceMeters": clearance.tolist(),
                "anchorErrorMeters": float(np.linalg.norm(error)),
                "directionMarginsDegrees": np.rad2deg(direction).tolist(),
            }, coordinates

        seed = np.array([
            -.09233848160418642, -.030486377477631145, .11999999990412406,
            .011869727350758624, -.0007055130149568857, -.030051673382364318,
            -.3031282959931852, .3499999999741189, .011690311286519307,
        ])
        bounds = np.r_[np.full(3, .12), np.full(3, .04), np.full(3, .35)]
        assert np.all(np.abs(seed) <= bounds)
        constrained_report, coordinates = evaluate(seed)
        full = baseline.copy()
        full[frame] = coordinates[0]
        full = project_supported_native_foot_coordinates(
            rig, full, owner["projection_track_copy"](owner["fullsole"]),
            {}, current_knee_pivot=True, joint_pins=owner["pins"])
        if owner["fullsole"]["orientations"]:
            full = plant._encode_native_fullsole_material_twists(
                rig, full, owner["fullsole"]["orientations"])
        clearance, error = geometry(full[frame:frame + 1])
        from exercise_motion_pkg.anatomical_repair import repair_residuals
        decoded = rig.decode(full[frame:frame + 1])
        reference = altered[0]["sourceHingeContext"][2][frame:frame + 1]
        anatomy, labels = repair_residuals(decoded, names, reference=reference)
        from exercise_motion_pkg.temporal_quality import body_orientation_axes
        from exercise_motion_pkg.sequence_stabilization import frame_basis
        body_axes = body_orientation_axes(points, names)
        basis = frame_basis(body_axes[:, 1], body_axes[:, 0])[frame]
        source_pose = plant._foot_pose_report(
            basis.T @ (reference[0, toe] - reference[0, ankle]),
            basis.T @ (decoded[0, toe] - decoded[0, ankle]))
        derived = owner["fullsole"]["materialDerivedPins"][frame]
        endpoint_error = np.linalg.norm(
            decoded[0] - owner["fullsole"]["targets"][frame], axis=-1)[derived]
        assert clearance[0] >= 0.
        assert clearance[1] >= -1.01e-8
        assert np.linalg.norm(error) <= 1e-10
        assert np.max(anatomy, initial=0.) <= 1e-8
        assert abs(source_pose["headingDeltaDegrees"]) <= 15.
        assert abs(source_pose["pitchDeltaDegrees"]) <= 15.
        np.testing.assert_allclose(full[frame], coordinates[0], atol=1e-10, rtol=0.)
        # Endpoint identity would reject this legal material-preserving pose.
        # The owning anchor check must accept it, but reject real anchor drift.
        assert np.max(endpoint_error, initial=0.) > plant._NATIVE_FULLSOLE_TOLERANCE_METERS
        coverage = {"right": [{"episode": episode, "frames": np.array([0])}]}
        check_args = (rig, full[frame:frame + 1], coverage,
                      inputs["native_foot_geometry"], inputs["foot_scale"])
        assert plant._native_material_seed_check(
            *check_args, frame_indices=np.array([frame]))["passed"]
        shifted = full[frame:frame + 1].copy()
        shifted[:, 0] += .001
        assert not plant._native_material_seed_check(
            rig, shifted, coverage, inputs["native_foot_geometry"],
            inputs["foot_scale"], frame_indices=np.array([frame]))["passed"]
        print(json.dumps({
            "constrained": constrained_report,
            "actualSourcePose": {key: float(item) for key, item in source_pose.items()},
            "anatomyViolations": {label: float(value) for label, value in zip(labels, anatomy[0])
                                  if value > 1e-8},
            "derivedEndpointErrorMeters": endpoint_error.tolist(),
            "downstreamClearanceMeters": clearance.tolist(),
            "downstreamAnchorErrorMeters": float(np.linalg.norm(error)),
            "downstreamCoordinateDelta": float(np.max(np.abs(full[frame] - coordinates[0]))),
        }))
        raise namespace["Captured"]("bounded material-frame diagnostic only")

    namespace["inspect_root"] = coupled
    namespace["write_json_atomic"] = lambda *args, **kwargs: None
    exec(source[boundary:], namespace)
    captured = capsys.readouterr().out
    print(captured)
    assert "downstreamAnchorErrorMeters" in captured


@pytest.mark.skipif(
    not os.environ.get("LUNGE_MATERIAL_INITIALIZER_REPLAY"),
    reason="requires explicitly selected retained production source",
)
def test_retained_material_all_frame_initializer(monkeypatch):
    root = Path(__file__).resolve().parents[1]
    script = root / ".scratch/source-return-45797465-review/diagnose_root.py"
    monkeypatch.syspath_prepend(str(script.parent))
    monkeypatch.setattr(sys, "argv", [str(script), "--initializer-only"])
    source = script.read_text().replace("OUT.mkdir(exist_ok=True)", "pass")
    namespace = {"__file__": str(script), "__name__": "diagnostic"}
    boundary = source.index("original = plant._root_track")
    exec(source[:boundary], namespace)
    plant = namespace["plant"]
    # The retained diagnostic assigns these directly; restore them on teardown.
    for name in ("_root_track", "_make_specs", "initialize_joint_plant_coordinates"):
        monkeypatch.setattr(plant, name, getattr(plant, name))
    receipts = {}
    original_initialize = plant.initialize_joint_plant_coordinates

    def initialize_with_timeout_receipt(*args, **kwargs):
        try:
            return original_initialize(*args, **kwargs)
        except TimeoutError as error:
            receipts["initializer-report.json"] = {
                "coordinatesAvailable": False,
                "report": {"reason": "initializer_timeout", "detail": str(error)},
            }
            raise namespace["Captured"](str(error)) from error

    monkeypatch.setattr(
        plant, "initialize_joint_plant_coordinates", initialize_with_timeout_receipt)
    namespace["write_json_atomic"] = lambda path, value: receipts.update({path.name: value})
    exec(source[boundary:], namespace)
    report = receipts["initializer-report.json"]
    summary = copy.deepcopy(report["report"].get("root", report["report"]))
    summary.get("endpointSeedAttempt", {}).pop("feasiblePrefixOffsetsMeters", None)
    print(json.dumps(summary, default=namespace["safe"]))
    assert report["coordinatesAvailable"], report["report"]
    assert report["report"]["renderReady"], report["report"]["materialFloor"]
    assert report["report"]["nativeFullsole"]["materialPostcheck"]["passed"]
