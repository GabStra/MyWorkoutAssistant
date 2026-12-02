import json
from pathlib import Path

import numpy as np

from exercise_motion_pkg.bake_and_rank import _fixed_rig_reproduction_error
from exercise_motion_pkg.controlled_motion import FixedRig, _two_bone_knee
from exercise_motion_pkg.rig_playback import decode_rig
from exercise_motion_pkg.source_root_correction import (
    apply_source_supported_lateral_root_correction,
)

FIXTURE = Path(__file__).parent / "fixtures/sequence_stabilization_stance.json"


def _source_pose():
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    names = list(fixture["joints"])
    base = np.tile(np.asarray(list(fixture["joints"].values()), dtype=float), (24, 1, 1))
    index = {name: i for i, name in enumerate(names)}
    return names, index, base


def _lateral(points, index):
    axis = points[:, index["left_hip"]] - points[:, index["right_hip"]]
    return axis / np.linalg.norm(axis, axis=1, keepdims=True)


def _payload(amplitude=0.02, *, support=True, source_matches=False, legs="unconstrained"):
    names, index, base = _source_pose()
    delta = amplitude * np.sin(np.linspace(0.0, 2.0 * np.pi, len(base)))
    swayed = base + delta[:, None, None] * _lateral(base, index)[:, None, :]

    upper = float(np.median(np.linalg.norm(
        swayed[:, index["right_knee"]] - swayed[:, index["right_hip"]], axis=1)))
    lower = float(np.median(np.linalg.norm(
        swayed[:, index["right_ankle"]] - swayed[:, index["right_knee"]], axis=1)))
    for frame in range(len(swayed)):
        hip = swayed[frame, index["right_hip"]]
        ankle = base[frame, index["right_ankle"]]
        foot = base[frame, index["right_foot"]]
        swayed[frame, index["right_knee"]] = _two_bone_knee(
            hip, ankle, swayed[frame, index["right_knee"]], foot,
            float(np.linalg.norm(ankle - hip)), upper, lower)
        swayed[frame, index["right_ankle"]] = ankle
        swayed[frame, index["right_foot"]] = foot

    rig = FixedRig(swayed, names)
    rig_data = {
        "jointNames": names,
        "parents": rig.parents,
        "order": rig.order,
        "offsets": rig.offsets.tolist(),
        "rotationJointNames": [names[j] for j in rig.active],
        "coordinates": rig.initial.tolist(),
    }
    points = decode_rig(rig_data, rig.initial)
    if legs == "mirrored":
        for frame in range(len(points)):
            axis = _lateral(points[frame:frame + 1], index)[0]
            middle = .5 * (points[frame, index["left_hip"]] + points[frame, index["right_hip"]])
            reflect = np.eye(3) - 2.0 * np.outer(axis, axis)
            for part in ("knee", "ankle", "foot"):
                points[frame, index["left_" + part]] = (
                    middle + reflect @ (points[frame, index["right_" + part]] - middle))

    source = points if source_matches else base
    evidence = {"contacts": []}
    if support:
        evidence = {"contacts": [{
            "jointName": "right_foot",
            "contactState": "toe_only",
            "contactMotion": "stationary",
            "verticalOnly": False,
            "startRatio": 0.0,
            "endRatio": 1.0,
        }]}
    return {
        "fps": 30.0,
        "jointNames": names,
        "fixedRig": rig_data,
        "loop": {"enabled": True},
        "canonicalExecution": {"legs": legs, "arms": "unconstrained",
                               "torso": "unconstrained"},
        "sourceFootSupportEvidence": evidence,
        "frames": [{
            "timeSec": i / 30.0,
            "joints": dict(zip(names, points[i].tolist())),
            "sourceJoints": dict(zip(names, source[i].tolist())),
        } for i in range(len(points))],
    }


def test_corrects_unsupported_lateral_root_and_keeps_planted_support():
    payload = _payload(0.02)
    planted = np.asarray([frame["joints"]["right_ankle"] for frame in payload["frames"]])
    out, report = apply_source_supported_lateral_root_correction(payload)

    assert report["applied"] is True, report
    assert report["fitRangeMeters"] > 0.03
    assert report["sourceRangeMeters"] == 0.0
    assert report["maxBoneLengthErrorMeters"] < 1e-9
    assert report["supportStationarity"]["passed"] is True
    assert _fixed_rig_reproduction_error(out, out["frames"]) < 1e-9

    corrected = np.asarray([frame["joints"]["right_ankle"] for frame in out["frames"]])
    assert np.max(np.abs(corrected - planted)) == 0.0
    lateral = np.asarray([frame["joints"]["pelvis"][2] for frame in out["frames"]])
    assert np.ptp(lateral) < 1e-3


def test_no_correction_without_stationary_source_support():
    payload = _payload(0.02, support=False)
    out, report = apply_source_supported_lateral_root_correction(payload)
    assert report["applied"] is False
    assert report["reason"] == "no_stationary_source_support"
    assert out is payload


def test_no_correction_when_source_already_matches():
    payload = _payload(0.02, source_matches=True)
    out, report = apply_source_supported_lateral_root_correction(payload)
    assert report["applied"] is False
    assert report["reason"] == "source_lateral_root_already_consistent"
    assert out is payload


def test_no_correction_for_small_lateral_excess():
    payload = _payload(0.005)
    out, report = apply_source_supported_lateral_root_correction(payload)
    assert report["applied"] is False
    assert report["reason"] == "source_lateral_root_already_consistent"
    assert out is payload


def test_mirrored_free_leg_contract_is_preserved():
    payload = _payload(0.015, legs="mirrored")
    out, report = apply_source_supported_lateral_root_correction(payload)
    assert report["applied"] is True, report
    assert report["mirroredFreeLeg"] is True
    assert report["correctedLegMirrorResidualMeters"] < 1e-4


def test_shared_bake_caller_invokes_the_source_root_stage():
    import inspect
    from exercise_motion_pkg import bake_and_rank

    source = inspect.getsource(
        bake_and_rank.constrain_baked_payload_to_source_articulation)
    assert "apply_source_supported_lateral_root_correction(payload)" in source
