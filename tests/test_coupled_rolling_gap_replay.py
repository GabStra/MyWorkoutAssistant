"""Opt-in bounded coupled-gap experiment; never promotes a diagnostic pose."""
import copy
import hashlib
import json
import os
from pathlib import Path
from time import perf_counter

import numpy as np
import pytest
from scipy.optimize import least_squares


@pytest.mark.parametrize("mode", ["stationary", "verticalOnly"])
def test_mixed_playback_clock_uses_actual_axes_at_stored_keys(mode):
    from test_native_height_material_contract import _height_track
    from exercise_motion_pkg.contact_interpolation import native_material_playback_residuals

    geometry = json.loads((Path(__file__).parent / "fixtures" /
                           "native_foot_geometry_v1.json").read_text())["reference"]
    points = np.repeat([[[0., 0., 0.], [.134302, 0., 0.]]], 3, axis=0)
    axes = {"left": np.tile([0., 0., 1.], (3, 1))}
    tracks = _height_track(anchor_ids=("anchor", "anchor"), mode=mode)
    args = (points, ["left_ankle", "left_foot"],
            np.asarray([[0., 0., 0.], [.134302, 0., 0.]]), tracks, [0., .5, 1.])
    kwargs = dict(native_geometry=geometry, foot_scale=1., return_metrics=True,
                  fractional_side_axes=axes)
    explicit, expected = native_material_playback_residuals(
        *args, key_side_axes=axes, **kwargs)
    actual, metrics = native_material_playback_residuals(*args, **kwargs)
    np.testing.assert_array_equal(actual, explicit)
    assert metrics == expected
    assert (metrics["keyframeStationarySampleCount"]
            + metrics["keyframeHeightSampleCount"]) == 2
    with pytest.raises(ValueError, match="require actual side axes"):
        native_material_playback_residuals(
            *args, **{key: value for key, value in kwargs.items()
                      if key != "fractional_side_axes"})


@pytest.mark.skipif(not os.environ.get("COUPLED_ROLLING_GAP_REPLAY"),
                    reason="requires retained exact source artifacts")
@pytest.mark.parametrize("name,path,frames,window", [
    ("wood", ".scratch/wood-fix-region/candidate_payload.json", [25, 26], (22, 30)),
    ("lunge", ".scratch/source-return-45797465-review/initializer-performance/"
     "transition-candidate-plane-owned-final-floor.json", [55, 57], (52, 60)),
])
def test_bounded_coupled_gap_geometry(name, path, frames, window, tmp_path):
    from exercise_motion_pkg.contact_interpolation import (
        native_material_playback_residuals, refresh_contact_foot_tracks)
    from exercise_motion_pkg.foot_geometry import shoe_vertices, foot_scale_from_pose
    from exercise_motion_pkg.native_material_frames import material_axes
    from exercise_motion_pkg.rig_playback import decode_rig, sample_rig

    source = Path(path)
    artifact = json.loads(source.read_text(encoding="utf-8"))
    payload = artifact.get("export_payload", artifact)
    fixed = copy.deepcopy(payload["fixedRig"])
    tracks = copy.deepcopy(fixed["contactFootTracks"])
    q0 = np.asarray(fixed["coordinates"], dtype=float)
    names = fixed["jointNames"]
    geometry = fixed.get("_nativeFootGeometryForSampling", payload.get("nativeFootGeometry"))
    scale = fixed.get("_nativeFootScaleForSampling")
    if scale is None:
        scale = foot_scale_from_pose(
            np.asarray([payload["frames"][0]["joints"][joint] for joint in names]), names)
    fixed["_nativeFootGeometryForSampling"] = geometry
    fixed["_nativeFootScaleForSampling"] = scale
    slots = list(range(3))
    for side in ("left", "right"):
        for joint in ("knee", "ankle", "foot"):
            start = 3 + 3 * fixed["rotationJointNames"].index(f"{side}_{joint}")
            slots.extend(range(start, start + 3))
    selection = np.ix_(frames, slots)
    scales = np.tile([.015] * 3 + [.08] * (len(slots) - 3), len(frames))
    started = perf_counter()
    evaluations = 0
    best = [float("inf"), np.zeros(len(scales))]
    coarse = np.arange(window[0] * 8, window[1] * 8) / 8.
    # Include exact keys: a subframe-only score can hide a stored-key defect.
    fine = np.arange(window[0] * 128, window[1] * 128) / 128.

    def measure(value, cursors):
        fixed["coordinates"] = q0.copy()
        fixed["coordinates"][selection] += (value * scales).reshape(len(frames), -1)
        keys = decode_rig(fixed, fixed["coordinates"])
        key_axes = material_axes(fixed, np.arange(len(q0)), wrap=True)
        assert key_axes is not None, "experiment requires calibrated full-FK material axes"
        refreshed = refresh_contact_foot_tracks(fixed, keys, tracks, side_axes=key_axes)
        # Pose-derived tracks must change together with q, but evidence may not.
        for side in ("left", "right"):
            assert refreshed[side]["active"] == tracks[side]["active"]
            assert refreshed[side]["episodes"] == tracks[side]["episodes"]
        fixed["contactFootTracks"] = refreshed
        points, axes = sample_rig(fixed, cursors, wrap=True, return_side_axes=True)
        contacts, metrics = native_material_playback_residuals(
            points, names, np.asarray(fixed["offsets"]), refreshed, cursors,
            wrap=True, return_metrics=True, key_side_axes=axes,
            fractional_side_axes=axes, native_geometry=geometry, foot_scale=scale)
        clearance = []
        penetration = {}
        for side in ("left", "right"):
            ankle, foot = (names.index(f"{side}_{part}") for part in ("ankle", "foot"))
            vertices = shoe_vertices(points[:, ankle], points[:, foot], axes[side],
                                     None, scale, native_geometry=geometry["sides"][side])
            low = vertices[:, :, 1].min(axis=1) - payload["renderFloorY"]
            clearance.append(low)
            penetration[side] = max(0., float(-low.min()))
        return contacts.ravel(), np.concatenate(clearance), metrics, penetration

    before = measure(np.zeros(len(scales)), fine)

    class BudgetFinished(Exception):
        pass

    def objective(value):
        nonlocal evaluations
        if perf_counter() - started > 35.:
            raise BudgetFinished
        evaluations += 1
        contacts, clearance, _, _ = measure(value, coarse)
        # Same physical targets, coupled FK, and the complete rendered sole.
        rows = np.r_[contacts * 1000.,
                     np.minimum(clearance + .001, 0.) * 2000., value * .1]
        cost = float(rows @ rows)
        if cost < best[0]:
            best[:] = cost, value.copy()
        return rows

    stop_reason = "evaluation_budget"
    try:
        result = least_squares(objective, np.zeros(len(scales)), bounds=(-1., 1.),
                               max_nfev=12, diff_step=.001)
        stop_reason = str(result.message)
    except BudgetFinished:
        stop_reason = "35_second_deadline"
    after = measure(best[1], fine)
    changed = np.asarray(fixed["coordinates"]).copy()
    full_clock = np.arange(len(q0) * 16) / 16.
    full_before = measure(np.zeros(len(scales)), full_clock)
    full_after = measure(best[1], full_clock)
    np.testing.assert_array_equal(changed[np.setdiff1d(np.arange(len(q0)), frames)],
                                  q0[np.setdiff1d(np.arange(len(q0)), frames)])
    report = {
        "diagnosticOnly": True, "accepted": False,
        "input": str(source), "inputSha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "window": list(window), "variableFrames": frames,
        "rootBoundMeters": .015, "rotationVectorComponentBoundRadians": .08,
        "contactEvidenceChanged": False, "evaluations": evaluations,
        "seconds": perf_counter() - started, "stopReason": stop_reason,
        "before": {"contacts": before[2], "penetrationMeters": before[3]},
        "after": {"contacts": after[2], "penetrationMeters": after[3]},
        "fullMovementBefore": {"contacts": full_before[2],
                               "penetrationMeters": full_before[3]},
        "fullMovementAfter": {"contacts": full_after[2],
                              "penetrationMeters": full_after[3]},
        "peakRootSecondDifferenceMeters": {
            "before": float(np.linalg.norm(np.diff(q0[:, :3], n=2, axis=0), axis=1).max()),
            "after": float(np.linalg.norm(np.diff(changed[:, :3], n=2, axis=0), axis=1).max()),
        },
        "remainingAdmission": "source direction, anatomy, full movement, seam and renderer",
    }
    output = tmp_path / f"{name}-coupled-gap-report.json"
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    candidate = copy.deepcopy(payload)
    candidate["fixedRig"] = fixed
    fixed["coordinates"] = changed.tolist()
    for frame, positions in zip(candidate["frames"], decode_rig(fixed, changed)):
        frame["joints"] = dict(zip(names, positions.tolist()))
    (tmp_path / f"{name}-coupled-gap-candidate.json").write_text(
        json.dumps(candidate), encoding="utf-8")
    print(json.dumps({"report": str(output), **report}, indent=2))
