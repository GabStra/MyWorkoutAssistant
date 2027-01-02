import copy
import json

import numpy as np
import pytest

from exercise_motion_v2.orchestrate import variants


def _make_skeleton(frames: int = 20, x_shift: float = 0.0) -> dict:
    joints_base = {
        "pelvis": [0.0, 1.0, 0.0],
        "left_shoulder": [-0.2, 1.4, 0.0],
        "left_elbow": [-0.3, 1.15, 0.1],
        "left_wrist": [-0.3, 0.9, 0.2],
        "right_shoulder": [0.2, 1.4, 0.0],
        "right_elbow": [0.3, 1.15, 0.1],
        "right_wrist": [0.3, 0.9, 0.2],
        "left_hip": [-0.1, 0.95, 0.0],
        "left_knee": [-0.1, 0.55, 0.0],
        "left_ankle": [-0.1, 0.1, 0.0],
        "right_hip": [0.1, 0.95, 0.0],
        "right_knee": [0.1, 0.55, 0.0],
        "right_ankle": [0.1, 0.1, 0.0],
    }
    out_frames = []
    for i in range(frames):
        ang = 0.25 * np.sin(2.0 * np.pi * i / max(frames - 1, 1))
        fore_len = 0.25
        frame_j = {k: [v[0] + x_shift, v[1], v[2]] for k, v in joints_base.items()}
        for side in ("left", "right"):
            ex, ey, ez = frame_j[f"{side}_elbow"]
            frame_j[f"{side}_wrist"] = [ex, ey - fore_len * float(np.cos(ang)), ez + fore_len * float(np.sin(ang))]
        out_frames.append({"timeSec": round(i / 30.0, 6), "joints": frame_j})
    return {
        "fps": 30.0,
        "frames": out_frames,
        "equipmentConstraints": {
            "scene": {
                "version": 1,
                "provenance": "inferred",
                "objects": [
                    {"kind": "DUMBBELL", "side": "left"},
                    {"kind": "DUMBBELL", "side": "right"},
                ],
            }
        },
    }


def test_derive_single_arm_keeps_one_dumbbell_and_preserves_bone_lengths():
    base = _make_skeleton()
    out = variants.derive_single_arm(base, active_side="right")
    objs = out["equipmentConstraints"]["scene"]["objects"]
    assert len(objs) == 1 and objs[0]["side"] == "right"
    ok, metrics, reasons = variants.check_kinematics(out)
    assert ok, reasons
    assert metrics["maxBoneDriftM"] <= 0.005


def test_compose_combo_aligns_pelvis_and_passes_kinematics():
    a = _make_skeleton(frames=16, x_shift=0.0)
    b = _make_skeleton(frames=16, x_shift=2.5)
    out = variants.compose_combo(a, b, transition_frames=6)
    assert len(out["frames"]) == 38
    ok, metrics, reasons = variants.check_kinematics(out)
    assert ok, reasons
    assert metrics["maxJointStepM"] < 0.05


def test_check_kinematics_catches_nan_jump_and_bone_stretch():
    bad_nan = _make_skeleton()
    bad_nan["frames"][3]["joints"]["left_wrist"][1] = float("nan")
    ok, _, reasons = variants.check_kinematics(bad_nan)
    assert not ok and "non_finite_joint" in reasons

    bad_jump = _make_skeleton()
    bad_jump["frames"][5]["joints"]["pelvis"][0] += 1.0
    ok, _, reasons = variants.check_kinematics(bad_jump)
    assert not ok and any(r.startswith("joint_step_jump:") for r in reasons)

    bad_bone = _make_skeleton()
    bad_bone["frames"][4]["joints"]["left_elbow"][1] += 0.2
    ok, _, reasons = variants.check_kinematics(bad_bone)
    assert not ok and any(r.startswith("bone_length_drift:") for r in reasons)


def test_derive_variant_dispatch_and_receipt():
    base = _make_skeleton()
    db = {"b1": (base, "sha1"), "b2": (_make_skeleton(x_shift=1.0), "sha2")}
    load = lambda bid: db[bid]

    single, metrics = variants.derive_variant({"kind": "single_arm", "baseId": "b1", "activeSide": "left"}, load)
    assert single["provenance"]["kind"] == "single_arm"
    assert metrics["frames"] == 20

    combo, cmetrics = variants.derive_variant({"kind": "combo", "partAId": "b1", "partBId": "b2", "transitionFrames": 4}, load)
    assert combo["provenance"]["kind"] == "combo"
    assert cmetrics["frames"] == 44

    raw = json.dumps(single).encode()
    rec = variants.build_variant_receipt("single_arm", ["b1"], ["sha1"], variants.Path("/tmp/x.json"), raw, metrics)
    assert rec["status"] == "completed" and rec["visualReview"] == "pending" and rec["source"] == "derived:single_arm"

    with pytest.raises(ValueError):
        variants.derive_variant({"kind": "unknown", "baseId": "b1"}, load)


def test_infer_motion_variant_handles_vest_combo_single_arm_and_canonical():
    completed = [
        {"id": "d_squat", "name": "Barbell Back Squat", "muscleGroups": ["FRONT_QUADRICEPS"], "equipmentId": "eq_bb"},
        {"id": "d_shrug", "name": "Dumbbell Shrug", "muscleGroups": ["BACK_TRAPEZIUS"], "equipmentId": "eq_db"},
        {"id": "d_rdl", "name": "Dumbbell Romanian Deadlift", "muscleGroups": ["BACK_HAMSTRING"], "equipmentId": "eq_db"},
    ]
    vest = variants.infer_motion_variant(
        {"id": "v1", "name": "Weighted Vest Back Squat", "muscleGroups": ["FRONT_QUADRICEPS"], "equipmentId": "eq_bb"},
        completed,
    )
    assert vest == {"kind": "weighted_vest", "baseId": "d_squat"}

    combo = variants.infer_motion_variant(
        {"id": "c1", "name": "Dumbbell Romanian Deadlift to Shrug", "muscleGroups": ["BACK_HAMSTRING"], "equipmentId": "eq_db"},
        completed,
    )
    assert combo and combo["kind"] == "combo" and combo["partAId"] == "d_rdl" and combo["partBId"] == "d_shrug"

    single = variants.infer_motion_variant(
        {"id": "s1", "name": "Single-Arm Dumbbell Shrug", "muscleGroups": ["BACK_TRAPEZIUS"], "equipmentId": "eq_db"},
        completed,
    )
    assert single == {"kind": "single_arm", "baseId": "d_shrug", "activeSide": "right"}

    unrelated = variants.infer_motion_variant(
        {"id": "u1", "name": "Spin Bike Climbing", "muscleGroups": ["CARDIO"], "equipmentId": "eq_bike"},
        completed,
    )
    assert unrelated is None


def test_compose_combo_retargets_different_scale_skeletons():
    a = _make_skeleton(frames=14, x_shift=0.0)
    b = _make_skeleton(frames=14, x_shift=1.5)
    # Scale Part B up by 15% to simulate a taller lifter.
    for f in b["frames"]:
        f["joints"] = {k: [v[0] * 1.15, v[1] * 1.15, v[2] * 1.15] for k, v in f["joints"].items()}
    out = variants.compose_combo(a, b, transition_frames=6)
    ok, metrics, reasons = variants.check_kinematics(out)
    assert ok, reasons
    assert metrics["maxBoneDriftM"] <= 0.002


def test_dynamic_target_never_matches_static_hold_base():
    completed = [
        {"id": "h1", "name": "Ab Wheel Plank", "muscleGroups": ["FRONT_ABS"], "equipmentId": "eq_aw"},
        {"id": "h2", "name": "Hanging Ring Bent-Knee Hold", "muscleGroups": ["FRONT_ABS"], "equipmentId": "eq_ring"},
    ]
    assert variants.infer_motion_variant(
        {"id": "r1", "name": "Ab Wheel Rollout", "muscleGroups": ["FRONT_ABS"], "equipmentId": "eq_aw"},
        completed,
    ) is None
    assert variants.infer_motion_variant(
        {"id": "k1", "name": "Hanging Knee Raise", "muscleGroups": ["FRONT_ABS"], "equipmentId": "eq_ring"},
        completed,
    ) is None


def test_measured_static_base_rejected_even_with_dynamic_name():
    completed = [
        {"id": "er", "name": "Elevated Ring Row", "muscleGroups": ["BACK_UPPER_BACK"], "equipmentId": "eq_ring"},
    ]
    assert variants.infer_motion_variant(
        {"id": "ir", "name": "Dumbbell Incline Row", "muscleGroups": ["BACK_UPPER_BACK"], "equipmentId": "eq_db"},
        completed,
        is_static_base=lambda cid: cid == "er",
    ) is None
    assert variants.motion_span_m(_make_skeleton()) > 0.05
