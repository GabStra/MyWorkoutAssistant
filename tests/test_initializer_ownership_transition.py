"""Opt-in exact retained ownership-transition feasibility controls.

No motion is promoted by this diagnostic. It reuses the retained evaluator and
contact identities; it does not reconstruct source or run a model.
"""
import inspect
import json
import os
from pathlib import Path

import numpy as np
import pytest
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation


@pytest.mark.skipif(not os.environ.get("INITIALIZER_TRANSITION_CONTROL"),
                    reason="explicit retained feasibility control")
def test_retained_coordinated_transition(monkeypatch):
    from exercise_motion_pkg import joint_plant_initialization as plant
    from test_native_contact_transition_window import test_retained_material_transition_window

    root = Path(__file__).resolve().parents[1]
    base = root / ".scratch/source-return-45797465-review/initializer-performance"
    saved = json.loads((base / (
        "transition-window-22-2-full-projection-replay-left-28-2-"
        "transition-clearance-8.json")).read_text())
    retained = {row["frame"]: row for row in saved["frames"]}
    original_getsource = inspect.getsource
    original_function = plant._per_key_material_seed
    result = {"diagnosticOnly": True, "controls": []}
    position_prior = bool(os.environ.get("INITIALIZER_TRANSITION_POSITION_PRIOR"))
    label = "ownership-position-prior" if position_prior else "ownership-local-control"
    out = root / (".scratch/initializer-ownership-position-prior" if position_prior
                  else ".scratch/initializer-ownership-control")
    out.mkdir(exist_ok=True)

    # Give released shoes the same material-orientation degrees of freedom as
    # supported shoes. This is a local alternative, not a production patch.
    def source(function):
        text = original_getsource(function)
        if function is not original_function:
            return text
        text = text.replace(
            "variables.append((spec, 'translation', .04))",
            "variables.append((spec, 'translation', .04))\n"
            "                variables.append((spec, 'free_rotation', 1.))")
        text = text.replace(
            "                else:\n                    old_ankle, old_toe",
            "                elif kind == 'free_rotation':\n"
            "                    rotation = Rotation.from_rotvec(change).as_matrix()\n"
            "                    spec['targetToe'][frame] = (spec['targetAnkle'][frame]\n"
            "                        + rotation @ (points[frame, toe] - points[frame, ankle]))\n"
            "                    orientations[side] = {\n"
            "                        'frames': np.array([0]),\n"
            "                        'worldRotations': (rotation @ world[toe][frame])[None],\n"
            "                    }\n"
            "                else:\n                    old_ankle, old_toe")
        return text.replace("best = _solve_material_seed_frame(",
                            "best = _ownership_control(")

    original_q = np.load(root / ".scratch/initializer-causal-v2005/before-temporal.npz")[
        "coordinates"]
    nodes = {}

    def control(evaluate, seeds, bounds, **kwargs):
        state = inspect.getclosurevars(evaluate).nonlocals
        state.update({key: value.default for key, value in
                      inspect.signature(evaluate).parameters.items()
                      if value.default is not inspect.Parameter.empty})
        frame = state["frame"]
        row = retained[frame]
        old = np.asarray(row["attempts"][-1]["coordinates"])
        slots = {tuple(key): old[3 + i*3:6 + i*3]
                 for i, key in enumerate(row["variables"])}
        value = np.zeros(len(bounds))
        value[:3] = old[:3]
        rig = state["rig"]
        desired_world = rig.global_rotations(original_q[frame:frame + 1])
        for i, (spec, kind, _) in enumerate(state["variables"]):
            section = slice(3 + 3*i, 6 + 3*i)
            if kind == "free_rotation":
                toe = spec["indices"][3]
                value[section] = Rotation.from_matrix(
                    desired_world[toe][0] @ state["world"][toe][frame].T).as_rotvec()
            else:
                value[section] = slots[spec["side"], kind]
        margins, q = evaluate(value)
        assert q is not None
        # A diagnostic search domain must contain the retained witness.
        bounds = np.maximum(bounds, np.abs(value) + 1e-8)
        nodes[frame] = (evaluate, state, value.copy(), bounds)
        return float(margins.min()), value, q

    class Captured(BaseException):
        pass

    def temporal(unused_nodes, encoded, **kwargs):
        rig = nodes[56][1]["rig"]
        result["reparameterizationMaximumJointDifferenceMeters"] = float(np.max(
            np.abs(rig.decode(encoded)-rig.decode(original_q))))
        assert result["reparameterizationMaximumJointDifferenceMeters"] < 1e-10
        # First isolate the demonstrated root blocker: keep the exact desired
        # root, release both material rotations, retain all hard pose constraints.
        evaluate, state, value, bounds = nodes[56]
        desired_root = (nodes[55][2][:3] + nodes[57][2][:3]) / 2
        fixed = value.copy()
        fixed[:3] = desired_root

        def decode(x):
            candidate = fixed.copy()
            candidate[3:] = x
            return candidate

        fit = least_squares(
            lambda x: np.minimum(evaluate(decode(x))[0], 0.),
            fixed[3:], bounds=(-bounds[3:], bounds[3:]),
            max_nfev=100, ftol=1e-12, xtol=1e-12, gtol=1e-12)
        corrected = decode(fit.x)
        margins, q = evaluate(corrected)
        result["controls"].append({
            "name": "fixed_interpolated_root_joint_material_rotation",
            "minimumMargin": float(margins.min()),
            "evaluations": fit.nfev,
            "before": value.tolist(), "after": corrected.tolist(),
            "constraints": plant._material_seed_constraint_diagnostics(
                state["specs"], margins, state["heights"]),
        })
        result["rootControlFeasible"] = bool(q is not None and margins.min() >= -1e-8)
        # The failed single-root control does not constrain its neighbors.
        # Transport the supported source-relative correction through release,
        # and move released ankle positions/root together, rather than forcing
        # the supported key onto the incompatible released-key root path.
        transition = encoded.copy()
        feasible = True
        for frame in (55, 57, 58):
            evaluate, state, value, bounds = nodes[frame]
            fraction = (frame - 54) / 2.
            fixed = value.copy()
            fixed[:3] = nodes[54][2][:3] + fraction * (
                nodes[56][2][:3] - nodes[54][2][:3])
            left_rotation = nodes[54][2][3:6] + fraction * (
                nodes[56][2][3:6] - nodes[54][2][3:6])
            free = np.ones(len(value), dtype=bool)
            free[:3] = False
            for i, (spec, kind, _) in enumerate(state["variables"]):
                section = slice(3 + 3*i, 6 + 3*i)
                if spec["side"] == "left" and kind == "free_rotation":
                    fixed[section] = left_rotation
                    free[section] = False
                if kind == "translation":
                    bounds[section] = plant._RELEASED_FOOT_SEARCH_LIMIT_METERS
                    if position_prior and spec["side"] == "left":
                        ankle = spec["indices"][2]
                        source_points = state["points"]
                        actual = state["rig"].decode(encoded)
                        correction = actual[[54, 56], ankle] - source_points[[54, 56], ankle]
                        desired_ankle = (source_points[frame, ankle] + correction[0]
                                         + fraction*(correction[1]-correction[0]))
                        fixed[section] = (
                            desired_ankle - state["original_targets"]["left"][0]
                            - plant._follow_translation(spec, "ankleFollowsRoot",
                                                       frame, fixed[:3]))

            def decode_free(x):
                candidate = fixed.copy()
                candidate[free] = x
                return candidate

            fit = least_squares(
                lambda x: np.minimum(evaluate(decode_free(x))[0], 0.),
                fixed[free], bounds=(-bounds[free], bounds[free]),
                max_nfev=100, ftol=1e-12, xtol=1e-12, gtol=1e-12)
            corrected = decode_free(fit.x)
            margins, q = evaluate(corrected)
            passed = bool(q is not None and margins.min() >= -1e-8)
            fixed_orientation_margin = float(margins.min())
            if not passed:
                # A source envelope can exclude the exact interpolated
                # orientation. Restore with orientation and ankle together,
                # keeping the same root and every physical constraint.
                fixed = corrected.copy()
                for i, (spec, kind, _) in enumerate(state["variables"]):
                    if spec["side"] == "left" and kind == "free_rotation":
                        free[3 + 3*i:6 + 3*i] = True
                fit = least_squares(
                    lambda x: np.minimum(evaluate(decode_free(x))[0], 0.),
                    fixed[free], bounds=(-bounds[free], bounds[free]),
                    max_nfev=100, ftol=1e-12, xtol=1e-12, gtol=1e-12)
                corrected = decode_free(fit.x)
                margins, q = evaluate(corrected)
                passed = bool(q is not None and margins.min() >= -1e-8)
            feasible &= passed
            if q is not None:
                transition[frame] = q[0]
            result["controls"].append({
                "name": "source_relative_support_correction_through_release",
                "frame": frame, "feasible": passed, "evaluations": fit.nfev,
                "fixedOrientationMargin": fixed_orientation_margin,
                "minimumMargin": float(margins.min()),
                "before": value.tolist(), "after": corrected.tolist(),
                "constraints": plant._material_seed_constraint_diagnostics(
                    state["specs"], margins, state["heights"]),
            })
        result["coordinatedReleaseFeasible"] = feasible
        from exercise_motion_pkg.support_geometry import _native_side_axes_for_coordinates
        axes = _native_side_axes_for_coordinates(state["rig"], transition, {})
        result["leftSteps54to58Degrees"] = np.degrees(np.arccos(np.clip(np.sum(
            axes["left"][54:58] * axes["left"][55:59], axis=1), -1, 1))).tolist()
        result["rootD2At56Meters"] = float(np.linalg.norm(
            transition[55, :3] - 2*transition[56, :3] + transition[57, :3]))
        if kwargs["playback_margins"] is not None:
            result["minimumLocalPlaybackMargin"] = float(
                kwargs["playback_margins"](transition, np.arange(54, 59)).min())
        # Deliberately stop before temporal/downstream repairs: local feasibility
        # is not whole-track or fractional-playback acceptance.
        print(json.dumps(result, indent=2))
        (out / "controls.json").write_text(json.dumps(result, indent=2))
        np.savez(out / "control.npz", coordinates=transition)
        if os.environ.get("INITIALIZER_TRANSITION_DOWNSTREAM"):
            return transition, {"applied": True, "diagnosticOnly": True}
        raise Captured

    for key, value in {
        "LUNGE_TRANSITION_RIGHT_CANDIDATE": "22:2",
        "LUNGE_TRANSITION_LEFT_CANDIDATE": "28:2",
        "LUNGE_TRANSITION_FULL_SEQUENCE": "1",
        "LUNGE_TRANSITION_LABEL": label,
        "LUNGE_TRANSITION_COORDINATE_REPLAY": str(base / (
            "transition-window-22-2-full-projection-replay-left-28-2-"
            "transition-clearance-8.json")),
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(inspect, "getsource", source)
    monkeypatch.setattr(plant, "_ownership_control", control, raising=False)
    monkeypatch.setattr(plant, "_coupled_temporal_root_seed", temporal)
    if os.environ.get("INITIALIZER_TRANSITION_DOWNSTREAM"):
        original_initialize = plant.initialize_joint_plant_coordinates

        def capture_initialize(rig, *args, **kwargs):
            stages = []

            def capture(stage, coordinates, report):
                from exercise_motion_pkg.support_geometry import _native_side_axes_for_coordinates
                axes = _native_side_axes_for_coordinates(rig, coordinates, {})
                stages.append({
                    "stage": stage,
                    "leftSteps54to58Degrees": np.degrees(np.arccos(np.clip(np.sum(
                        axes["left"][54:58]*axes["left"][55:59], axis=1),
                        -1, 1))).tolist(),
                    "rootD2At56Meters": float(np.linalg.norm(
                        coordinates[55, :3]-2*coordinates[56, :3]+coordinates[57, :3])),
                    "postcheck": report,
                })
                (out / "stages.json").write_text(json.dumps(stages, indent=2))
            kwargs["diagnostic_stage_capture"] = capture
            return original_initialize(rig, *args, **kwargs)

        monkeypatch.setattr(plant, "initialize_joint_plant_coordinates", capture_initialize)
        test_retained_material_transition_window(monkeypatch)
    else:
        with pytest.raises(Captured):
            test_retained_material_transition_window(monkeypatch)
    assert result["coordinatedReleaseFeasible"], result


@pytest.mark.skipif(not os.environ.get("INITIALIZER_TRANSITION_PLAYBACK"),
                    reason="explicit production playback audit and render")
def test_retained_transition_production_playback():
    from copy import deepcopy
    from scripts.diagnose_retained_playback_boundary import digest, render_retained, summarize
    from exercise_motion_pkg.rig_playback import _native_sampling_rig, sample_rig
    from exercise_motion_pkg.foot_geometry import shoe_vertices
    from exercise_motion_pkg.main_path_cleanup import sampled_orientation_frames, angular_acceleration
    from exercise_motion_pkg.contact_interpolation import native_material_playback_residuals
    from exercise_motion_pkg.physical_validation import anatomical_structure_residuals

    root = Path(__file__).resolve().parents[1]
    position_prior = bool(os.environ.get("INITIALIZER_TRANSITION_POSITION_PRIOR"))
    candidate_label = "ownership-position-prior" if position_prior else "ownership-local-control"
    out = root / (".scratch/initializer-ownership-position-prior" if position_prior
                  else ".scratch/initializer-ownership-control")
    report = {}
    for name in ("wood", "lunge"):
        receipt = json.loads((root / ".scratch/main-path-cleanup" / name /
                              "comparison.json").read_text())
        path = Path(receipt["input"])
        assert digest(path) == receipt["inputSha256"]
        document = json.loads(path.read_text())
        baseline = document.get("export_payload", document)
        if name == "lunge":
            path = root / (".scratch/source-return-45797465-review/initializer-performance/"
                           f"transition-candidate-plane-owned-{candidate_label}.json")
            document = json.loads(path.read_text())
            trial = document.get("export_payload", document)
        else:
            trial = deepcopy(baseline)
        directory = out / name
        directory.mkdir(exist_ok=True)
        report[name] = {"unchangedControl": name == "wood"}
        for label, payload in (("baseline", baseline), ("control", trial)):
            if "nativeFootGeometry" not in payload:
                payload["nativeFootGeometry"] = payload["fixedRig"]["_nativeFootGeometryForSampling"]
            rig = _native_sampling_rig(payload)
            n = len(rig["coordinates"])
            wrap = payload.get("loop", {}).get("enabled") is True
            clock = np.arange((n if wrap else n-1)*16+int(not wrap))/16
            points, axes = sample_rig(rig, clock, wrap=wrap, return_side_axes=True)
            names = rig["jointNames"]
            metrics = summarize(points, clock, payload["fps"], names, wrap)
            metrics["loopEnabled"] = wrap
            metrics["floorPenetrationMeters"] = {}
            for side in ("left", "right"):
                vertices = shoe_vertices(
                    points[:, names.index(side+"_ankle")],
                    points[:, names.index(side+"_foot")], axes[side], None,
                    rig["_nativeFootScaleForSampling"],
                    native_geometry=payload["nativeFootGeometry"]["sides"][side])
                metrics["floorPenetrationMeters"][side] = max(
                    0., float(payload["renderFloorY"]-vertices[..., 1].min()))
            _, contacts = native_material_playback_residuals(
                points, names, rig["offsets"], rig["contactFootTracks"], clock,
                wrap=wrap, return_metrics=True, key_side_axes=axes, fractional_side_axes=axes,
                native_geometry=payload["nativeFootGeometry"],
                foot_scale=rig["_nativeFootScaleForSampling"])
            metrics["contacts"] = contacts
            bone_names, frames = sampled_orientation_frames(
                rig, clock, points, axes, wrap=wrap)
            acceleration = np.linalg.norm(
                angular_acceleration(frames, 16*payload["fps"], wrap=wrap), axis=-1)
            row, bone = np.unravel_index(acceleration.argmax(), acceleration.shape)
            metrics["angularAcceleration"] = {
                "maximumRadiansPerSecondSquared": float(acceleration[row, bone]),
                "cursor": float(clock[row]), "bone": bone_names[bone],
                "nonFootFrameCaveat": "FK twist transported onto final IK directions",
            }
            # Compare anatomical floors to unchanged production baseline poses.
            original_rig = _native_sampling_rig(baseline)
            reference = sample_rig(original_rig, clock, wrap=wrap)
            residuals, labels = anatomical_structure_residuals(
                points, names, reference=reference)
            metrics["anatomy"] = {
                "maximumResidual": float(np.max(residuals, initial=0.)),
                "reference": "unchanged production baseline, not source acceptance certification",
            }
            report[name][label] = metrics
        (directory / "candidate.json").write_text(json.dumps(trial))
    (out / "playback.json").write_text(json.dumps(report, indent=2))
    if not os.environ.get("INITIALIZER_TRANSITION_AUDIT_ONLY"):
        render_retained(out, candidate_root=out,
                       exercise_names=("lunge",) if position_prior else ("wood", "lunge"))
