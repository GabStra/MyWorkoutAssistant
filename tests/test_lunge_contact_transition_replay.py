"""Opt-in no-solve comparison on the exact retained final-floor candidate.

This is a diagnostic alternative, not a source observation or production repair.
It tests whether interpolating the single free key between contact keys removes
the reported transition defect without changing any contact evidence.
"""
import copy
import hashlib
import json
import os
from pathlib import Path
from time import perf_counter

import numpy as np
import pytest
from scipy.spatial.transform import Rotation, Slerp


@pytest.mark.skipif(not os.environ.get("LUNGE_CONTACT_TRANSITION_REPLAY"),
                    reason="explicit retained candidate comparison only")
def test_retained_contact_gap_pose_alternative():
    from exercise_motion_pkg.controlled_motion import native_material_contact_domain
    from exercise_motion_pkg.foot_geometry import shoe_vertices
    from exercise_motion_pkg.rig_playback import decode_rig, sample_rig

    root = Path(".scratch/source-return-45797465-review/initializer-performance")
    path = root / "transition-candidate-plane-owned-final-floor.json"
    original = json.loads(path.read_text(encoding="utf-8"))
    payload = original["export_payload"]
    fixed = payload["fixedRig"]
    tracks = fixed["contactFootTracks"]
    count = payload["frameCount"]
    assert tracks["left"]["active"][54:58] == [True, False, True, False]
    source = root.parent / "tail-cycle/input/selected_segment.mp4"
    source_digest = hashlib.sha256(source.read_bytes()).hexdigest()
    assert source_digest == "2ad5319a9469f5bae37f20b45556317a50246365d21aea7418a2d4400e43aaf8"
    # Keep the complete cyclic interpolation clock, but evaluate only the
    # affected transition plus its Hermite neighbours in this controlled test.
    cursors = np.arange(52 * 128, 59 * 128) / 128.
    cursors = cursors[cursors != np.floor(cursors)]
    report = {
        "diagnosticOnly": True,
        "decision": "Do not promote free-key orientation interpolation: contact remains "
                    "infeasible and shoe penetration increases. Source-compatible "
                    "inferred support needs a coupled pose correction, not a stationary label.",
        "input": str(path),
        "inputSha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "sourceVideoSha256": source_digest,
        "clock": {"start": 52, "endExclusive": 59, "samplesPerFrame": 128},
        "alternatives": {},
    }
    started = perf_counter()
    for label, joints in (
            ("unchanged", ()),
            ("gap-foot-orientation", ("left_foot",)),
            ("gap-leg-orientation", ("left_knee", "left_ankle", "left_foot"))):
        artifact = copy.deepcopy(original)
        candidate = artifact["export_payload"]
        rig = candidate["fixedRig"]
        q = np.asarray(rig["coordinates"], dtype=float)
        before = q.copy()
        for joint in joints:
            slot = 3 + 3 * rig["rotationJointNames"].index(joint)
            q[55, slot:slot + 3] = Slerp(
                [54., 56.], Rotation.from_rotvec(q[[54, 56], slot:slot + 3])
            )([55.]).as_rotvec()[0]
        rig["coordinates"] = q.tolist()
        np.testing.assert_array_equal(q[:, :3], before[:, :3])
        np.testing.assert_array_equal(q[np.arange(count) != 55],
                                      before[np.arange(count) != 55])
        assert rig["contactFootTracks"] == tracks
        geometry = rig["_nativeFootGeometryForSampling"]
        scale = rig["_nativeFootScaleForSampling"]
        points, axes = sample_rig(rig, cursors, wrap=True, return_side_axes=True)
        _, metrics, _, verdict = native_material_contact_domain(
            None, points, rig["jointNames"], np.asarray(rig["offsets"]), tracks,
            cursors, cyclic=True, key_side_axes=None, dense_side_axes=axes,
            native_geometry=geometry, foot_scale=scale, include_keyframe_clock=False)
        penetrations = {}
        for side in ("left", "right"):
            ankle, foot = [rig["jointNames"].index(f"{side}_{part}")
                           for part in ("ankle", "foot")]
            vertices = shoe_vertices(
                points[:, ankle], points[:, foot], axes[side], None, scale,
                native_geometry=geometry["sides"][side])
            penetrations[side] = max(
                0., float(candidate["renderFloorY"] - vertices[:, :, 1].min()))
        report["alternatives"][label] = {
            "metrics": metrics, "contactVerdict": verdict,
            "maximumPenetrationMeters": penetrations,
            "changedFrames": np.flatnonzero(np.any(q != before, axis=1)).tolist(),
            "evidenceChanged": False,
        }
        if label == "unchanged":
            assert metrics["bySide"]["left"]["playbackStationaryMaximumErrorMeters"] == pytest.approx(
                .009393452802492548, abs=1e-10)
        else:
            assert verdict["passed"] is False
            assert penetrations["left"] > report["alternatives"]["unchanged"][
                "maximumPenetrationMeters"]["left"]
            # Serialize the precise compared rig, never a reconstructed proxy.
            for frame, positions in zip(candidate["frames"], decode_rig(rig, q)):
                frame["joints"] = dict(zip(rig["jointNames"], positions.tolist()))
            artifact["diagnosticCaption"] = (
                "DIAGNOSTIC FREE-KEY INTERPOLATION - NOT ACCEPTED / NO OBSERVED LABEL CHANGES")
            output = root / f"transition-candidate-{label}.json"
            output.write_text(json.dumps(artifact), encoding="utf-8")
            report["alternatives"][label]["candidate"] = str(output)
            report["alternatives"][label]["candidateSha256"] = hashlib.sha256(
                output.read_bytes()).hexdigest()
    report["seconds"] = perf_counter() - started
    (root / "left-contact-gap-alternatives.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
