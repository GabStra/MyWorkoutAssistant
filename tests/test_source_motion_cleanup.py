import numpy as np
import pytest

from exercise_motion_pkg.smpl_joint_names import SMPL_JOINT_NAMES
from exercise_motion_pkg import source_motion_cleanup as smc
from exercise_motion_pkg.source_motion_cleanup import _apply_planted_leg_ik, clean_source_motion

FPS = 30.0
COUNT = 24


def _rest_pose():
    rest = {
        "pelvis": [0.0, 0.0, 0.0],
        "left_hip": [-0.10, 0.0, 0.0], "right_hip": [0.10, 0.0, 0.0],
        "spine1": [0.0, 0.15, 0.0], "spine2": [0.0, 0.30, 0.0], "spine3": [0.0, 0.45, 0.0],
        "left_knee": [-0.10, -0.40, 0.0], "right_knee": [0.10, -0.40, 0.0],
        "left_ankle": [-0.10, -0.80, 0.0], "right_ankle": [0.10, -0.80, 0.0],
        "left_foot": [-0.10, -0.90, 0.10], "right_foot": [0.10, -0.90, 0.10],
        "neck": [0.0, 0.55, 0.0], "left_collar": [-0.08, 0.50, 0.0], "right_collar": [0.08, 0.50, 0.0],
        "head": [0.0, 0.65, 0.0],
        "left_shoulder": [-0.20, 0.45, 0.0], "right_shoulder": [0.20, 0.45, 0.0],
        "left_elbow": [-0.45, 0.45, 0.0], "right_elbow": [0.45, 0.45, 0.0],
        "left_wrist": [-0.65, 0.45, 0.0], "right_wrist": [0.65, 0.45, 0.0],
        "left_hand": [-0.72, 0.45, 0.0], "right_hand": [0.72, 0.45, 0.0],
    }
    return np.array([rest[name] for name in SMPL_JOINT_NAMES], dtype=float)


def _swing_arms(base, count=COUNT, amplitude=1.1, cycles=2.0):
    """Fast, source-faithful arm swing: whole left arm rotates about the shoulder."""
    names = {name: i for i, name in enumerate(SMPL_JOINT_NAMES)}
    shoulder = base[names["left_shoulder"]].copy()
    arm = ["left_elbow", "left_wrist", "left_hand"]
    frames = []
    for frame in range(count):
        angle = amplitude * np.sin(2.0 * np.pi * cycles * frame / count)
        cosine, sine = np.cos(angle), np.sin(angle)
        points = base.copy()
        for joint in arm:
            offset = base[names[joint]] - shoulder
            rotation = np.array([[cosine, -sine, 0.0], [sine, cosine, 0.0], [0.0, 0.0, 1.0]])
            points[names[joint]] = shoulder + rotation @ offset
        frames.append(points)
    return np.stack(frames)


def _payload(points, reference=None, *, loop=False, equipment=None, support=None,
             bilateral_assignment="identity"):
    frames = []
    for index, row in enumerate(points):
        frame = {"timeSec": index / FPS,
                 "joints": {name: row[i].tolist() for i, name in enumerate(SMPL_JOINT_NAMES)}}
        if reference is not None:
            frame["sourceJoints"] = {name: reference[index][i].tolist()
                                     for i, name in enumerate(SMPL_JOINT_NAMES)}
        frames.append(frame)
    payload = {"fps": FPS, "jointNames": list(SMPL_JOINT_NAMES), "frames": frames}
    if loop:
        payload["loop"] = {"enabled": True}
    if equipment is not None:
        payload["equipmentConstraints"] = equipment
    if support is not None:
        payload["sourceFootSupportEvidence"] = support
        payload["sourcePoseCameraReference"] = {
            "camera": {"bilateralAssignment": bilateral_assignment}}
    return payload


def _stationary_support(joint, start_ratio=0.0, end_ratio=1.0):
    return {"contacts": [{"jointName": joint, "startRatio": start_ratio,
                          "endRatio": end_ratio, "contactMotion": "stationary"}]}


def _spike(points, joints, offset, frame):
    result = points.copy()
    names = {name: i for i, name in enumerate(SMPL_JOINT_NAMES)}
    for joint in joints:
        result[frame, names[joint]] += np.asarray(offset, dtype=float)
    return result


def _rotation_spike(points, angle, frame):
    """Rotate the left arm rigidly about the shoulder for one frame.

    A pure rotation keeps every bone length, so it models a reconstruction
    angular glitch rather than a rig-breaking translation.
    """
    names = {name: i for i, name in enumerate(SMPL_JOINT_NAMES)}
    result = points.copy()
    shoulder = result[frame, names["left_shoulder"]].copy()
    cosine, sine = np.cos(angle), np.sin(angle)
    rotation = np.array([[cosine, -sine, 0.0], [sine, cosine, 0.0], [0.0, 0.0, 1.0]])
    for joint in ("left_elbow", "left_wrist", "left_hand"):
        index = names[joint]
        result[frame, index] = shoulder + rotation @ (result[frame, index] - shoulder)
    return result


def _bone_error(points):
    names = {name: i for i, name in enumerate(SMPL_JOINT_NAMES)}
    from exercise_motion_pkg.smpl_joint_names import SMPL_JOINT_PARENTS
    error = 0.0
    for child, parent in zip(SMPL_JOINT_NAMES, SMPL_JOINT_PARENTS):
        if parent < 0:
            continue
        a, b = names[SMPL_JOINT_NAMES[parent]], names[child]
        error = max(error, float(np.max(np.abs(
            np.linalg.norm(points[:, b] - points[:, a], axis=-1)
            - np.linalg.norm(points[0, b] - points[0, a])))))
    return error


def _peak(points, joint):
    index = SMPL_JOINT_NAMES.index(joint)
    return float(np.linalg.norm(np.diff(points[:, index], axis=0), axis=-1).max())


def _range(points, joint):
    index = SMPL_JOINT_NAMES.index(joint)
    return float(np.linalg.norm(np.ptp(points[:, index], axis=0)))


def test_isolated_arm_spike_is_cleaned_while_fast_swing_is_preserved():
    clean = _swing_arms(_rest_pose())
    spiked = _rotation_spike(clean, 0.25, 11)
    payload = _payload(spiked, reference=clean)
    result, report = clean_source_motion(payload)
    assert report["applied"] is True, report.get("reason")
    cleaned = np.array([[frame["joints"][name] for name in SMPL_JOINT_NAMES]
                        for frame in result["frames"]])
    elbow = report["perJoint"]["left_elbow"]
    assert elbow["excessAfter"] < 0.1 * elbow["excessBefore"]
    # The real two-cycle fast swing keeps its reference speed and range.
    assert _peak(cleaned, "left_hand") >= 0.97 * report["perJoint"]["left_hand"]["peakSpeedReference"]
    assert _range(cleaned, "left_hand") >= 0.97 * report["perJoint"]["left_hand"]["rangeReference"]
    assert _bone_error(cleaned) <= 1e-9


def test_source_present_fast_motion_is_not_attenuated():
    clean = _swing_arms(_rest_pose(), amplitude=1.3)
    payload = _payload(clean, reference=clean)
    result, report = clean_source_motion(payload)
    assert report["applied"] is False
    assert report["reason"] == "no_editable_glitch_excess"
    assert result is payload


def test_missing_source_reference_returns_original():
    points = _swing_arms(_rest_pose())
    payload = _payload(points, reference=None)
    result, report = clean_source_motion(payload)
    assert report["applied"] is False
    assert report["reason"] == "source_reference_unavailable"
    assert result is payload


def test_leg_chain_is_reported_not_edited():
    clean = _swing_arms(_rest_pose())
    spiked = _spike(clean, ["left_knee", "left_ankle", "left_foot"], [0.0, 0.05, 0.06], 9)
    payload = _payload(spiked, reference=clean)
    result, report = clean_source_motion(payload)
    assert report["applied"] is False
    assert report["reason"] == "no_editable_glitch_excess"
    assert report["legExcessUntouchedBefore"] > 0.0
    assert result is payload


def test_protected_held_joint_is_never_moved():
    clean = _swing_arms(_rest_pose())
    spiked = _spike(clean, ["left_elbow", "left_wrist", "left_hand"], [0.06, 0.0, 0.0], 10)
    payload = _payload(spiked, reference=clean)
    index = SMPL_JOINT_NAMES.index("left_hand")
    protected = np.zeros((COUNT, len(SMPL_JOINT_NAMES)), dtype=bool)
    protected[:, index] = True
    result, report = clean_source_motion(payload, protected_joints=protected)
    moved = np.array([[frame["joints"][name] for name in SMPL_JOINT_NAMES]
                      for frame in result["frames"]])
    original = np.array([[frame["joints"][name] for name in SMPL_JOINT_NAMES]
                         for frame in payload["frames"]])
    assert np.allclose(moved[:, index], original[:, index], atol=1e-12)
    assert report["applied"] is False


def test_rigid_pair_equipment_spacing_survives_arm_cleanup():
    clean = np.stack([_rest_pose()] * COUNT)
    spiked = _rotation_spike(clean, 0.2, 12)
    payload = _payload(spiked, reference=clean,
                       equipment={"handRelationship": "rigid_pair"})
    result, report = clean_source_motion(payload)
    assert report["applied"] is True, report.get("reason")
    cleaned = np.array([[frame["joints"][name] for name in SMPL_JOINT_NAMES]
                        for frame in result["frames"]])
    left = SMPL_JOINT_NAMES.index("left_hand")
    right = SMPL_JOINT_NAMES.index("right_hand")
    spacing = np.linalg.norm(cleaned[:, left] - cleaned[:, right], axis=-1)
    assert np.max(np.abs(spacing - report["equipment"]["distanceMeters"])) <= 5e-3


def test_cyclic_cleanup_handles_loop_seam_spike():
    clean = _swing_arms(_rest_pose(), count=30)
    spiked = _rotation_spike(clean, 0.3, 0)
    payload = _payload(spiked, reference=clean, loop=True)
    result, report = clean_source_motion(payload)
    assert report["applied"] is True, report.get("reason")
    assert report["cyclic"] is True
    assert report["perJoint"]["left_elbow"]["excessAfter"] < report["perJoint"]["left_elbow"]["excessBefore"]


def test_synthetic_loop_bridge_is_skipped():
    clean = _swing_arms(_rest_pose())
    payload = _payload(clean, reference=clean)
    payload["frames"][3]["syntheticLoopBridge"] = True
    result, report = clean_source_motion(payload)
    assert report["applied"] is False
    assert report["reason"] == "synthetic_loop_bridge"
    assert result is payload


def test_second_pass_reuses_digest():
    clean = _swing_arms(_rest_pose())
    spiked = _rotation_spike(clean, 0.25, 11)
    payload = _payload(spiked, reference=clean)
    first, first_report = clean_source_motion(payload)
    assert first_report["applied"] is True
    first["sourceMotionCleanup"] = first_report
    _, second_report = clean_source_motion(first)
    assert second_report.get("reused") is True


def _rotate_about_axis(point, origin, axis, angle):
    axis = np.asarray(axis, dtype=float)
    axis = axis / np.linalg.norm(axis)
    vector = np.asarray(point) - origin
    cosine, sine = np.cos(angle), np.sin(angle)
    return origin + vector * cosine + np.cross(axis, vector) * sine + axis * np.dot(axis, vector) * (1.0 - cosine)


def _planted_knee_wobble(count=COUNT):
    """Planted left foot with a bent knee, genuine sway and one angular glitch.

    The glitch rotates the knee about the fixed hip-ankle axis, so every thigh
    and shin length is exactly preserved and the foot pivot never moves: a
    pure contact-aware articulation error the IK pass may legitimately fix.
    """
    base = _rest_pose()
    names = {name: i for i, name in enumerate(SMPL_JOINT_NAMES)}
    hip = base[names["left_hip"]].copy()
    ankle = base[names["left_ankle"]].copy()
    knee_rest = np.array([-0.10, -0.40, 0.10])
    axis = ankle - hip
    frames = []
    for frame in range(count):
        points = base.copy()
        angle = 0.10 * np.sin(2.0 * np.pi * frame / count)
        points[names["left_knee"]] = _rotate_about_axis(knee_rest, hip, axis, angle)
        frames.append(points)
    clean = np.stack(frames)
    spiked = clean.copy()
    spiked[9, names["left_knee"]] = _rotate_about_axis(spiked[9, names["left_knee"]], hip, axis, 0.45)
    return clean, spiked


def test_planted_leg_ik_cleans_knee_and_holds_foot_pivot():
    clean, spiked = _planted_knee_wobble()
    payload = _payload(spiked, reference=clean, support=_stationary_support("left_foot"))
    result, report = clean_source_motion(payload)
    assert report["legsSupported"] is True
    assert report["legContactIk"]["applied"] is True, report["legContactIk"]
    assert "left" in report["legContactIk"]["sides"]
    cleaned = np.array([[frame["joints"][name] for name in SMPL_JOINT_NAMES]
                        for frame in result["frames"]])
    foot = SMPL_JOINT_NAMES.index("left_foot")
    ankle = SMPL_JOINT_NAMES.index("left_ankle")
    knee = SMPL_JOINT_NAMES.index("left_knee")
    # Real pivot preserved byte-identically and the planted side never drifts.
    assert np.allclose(cleaned[:, foot], spiked[:, foot], atol=1e-12)
    assert np.allclose(cleaned[:, ankle], spiked[:, ankle], atol=1e-12)
    assert report["maximumContactDriftMeters"] <= 1e-9
    assert _bone_error(cleaned) <= 1e-9
    # The single-frame knee wobble is removed without freezing the genuine sway.
    assert report["perJoint"]["left_knee"]["excessAfter"] < 0.5 * report["perJoint"]["left_knee"]["excessBefore"]
    assert _peak(cleaned, "left_knee") >= 0.90 * _peak(clean, "left_knee")


def test_swapped_bilateral_assignment_protects_rig_space_side():
    clean = np.stack([_rest_pose()] * COUNT)
    support = _stationary_support("left_ankle")
    identity = _payload(clean, reference=clean, support=support)
    _, identity_report = clean_source_motion(identity)
    assert identity_report["contactEvidence"]["protectedJointNames"] == ["left_ankle"]
    assert identity_report["contactEvidence"]["bilateralAssignment"] == "identity"

    swapped = _payload(clean, reference=clean, support=support,
                       bilateral_assignment="swapped")
    _, swapped_report = clean_source_motion(swapped)
    # Source labels are anatomical; the baked rig's planted side is the opposite.
    assert swapped_report["contactEvidence"]["protectedJointNames"] == ["right_ankle"]
    assert swapped_report["contactEvidence"]["bilateralAssignment"] == "swapped"


def test_reuse_invalidated_by_changed_equipment_constraint():
    clean = np.stack([_rest_pose()] * COUNT)
    spiked = _rotation_spike(clean, 0.2, 12)
    payload = _payload(spiked, reference=clean,
                       equipment={"handRelationship": "rigid_pair"})
    first, first_report = clean_source_motion(payload)
    assert first_report["applied"] is True, first_report.get("reason")
    first["sourceMotionCleanup"] = first_report
    _, same_report = clean_source_motion(first)
    assert same_report.get("reused") is True
    _, changed_report = clean_source_motion(
        first, equipment_constraints={"handRelationship": "rigid_pair", "distanceMeters": 0.9})
    assert changed_report.get("reused") is not True


def test_reuse_invalidated_by_changed_support_evidence():
    clean, spiked = _planted_knee_wobble()
    payload = _payload(spiked, reference=clean, support=_stationary_support("left_foot"))
    first, first_report = clean_source_motion(payload)
    assert first_report["applied"] is True
    first["sourceFootSupportEvidence"] = _stationary_support("left_ankle")
    first["sourceMotionCleanup"] = first_report
    _, changed = clean_source_motion(first)
    assert changed.get("reused") is not True


def test_phase_timing_and_peak_preserved_through_cleanup():
    clean = _swing_arms(_rest_pose(), amplitude=1.2)
    spiked = _rotation_spike(clean, 0.3, 5)
    payload = _payload(spiked, reference=clean)
    result, report = clean_source_motion(payload)
    assert report["applied"] is True, report.get("reason")
    cleaned = np.array([[frame["joints"][name] for name in SMPL_JOINT_NAMES]
                        for frame in result["frames"]])
    hand = SMPL_JOINT_NAMES.index("left_hand")
    speed = np.linalg.norm(np.diff(cleaned[:, hand], axis=0), axis=-1)
    ref_speed = np.linalg.norm(np.diff(clean[:, hand], axis=0), axis=-1)
    # The real fast swing keeps its timing (same peak frame) and speed.
    peak_frame = int(np.argmax(ref_speed))
    assert float(speed[peak_frame]) >= 0.97 * float(ref_speed[peak_frame])

    def best_shift_error(track_a, track_b):
        best = (float("inf"), 0)
        for shift in range(-3, 4):
            if shift >= 0:
                a, b = track_a[shift:], track_b[:len(track_a) - shift]
            else:
                a, b = track_a[:shift], track_b[-shift:]
            error = float(np.sqrt(np.mean(np.sum((a - b) ** 2, axis=-1))))
            if error < best[0]:
                best = (error, shift)
        return best

    _, shift = best_shift_error(cleaned[:, hand], clean[:, hand])
    assert shift == 0
    a = cleaned[:, hand] - cleaned[:, hand].mean(axis=0, keepdims=True)
    b = clean[:, hand] - clean[:, hand].mean(axis=0, keepdims=True)
    correlation = float(np.sum(a * b) / np.sqrt(np.sum(a * a) * np.sum(b * b)))
    assert correlation >= 0.995


def test_non_rigid_equipment_relationship_is_reported_not_inferred():
    clean = np.stack([_rest_pose()] * COUNT)
    spiked = _rotation_spike(clean, 0.2, 12)
    payload = _payload(spiked, reference=clean,
                       equipment={"handRelationship": "independent"})
    result, report = clean_source_motion(payload)
    assert report["applied"] is True, report.get("reason")
    assert report["equipmentRelationship"] == "independent"
    assert report["equipment"]["supportedRelationship"] is False
    # No spacing constraint can be invented for independent implements.
    assert report["equipment"]["required"] is False

def test_bone_side_refresh_failure_fails_closed(monkeypatch):
    # A cleaned candidate must never ship with stale mesh roll: if the bone-side
    # transport cannot re-attach the authoritative axes, reject the proposal and
    # return the untouched payload.
    import exercise_motion_pkg.temporal_quality as temporal_quality

    def boom(*args, **kwargs):
        raise ValueError("Malformed qualified bone side for left_ankle->left_foot.")

    monkeypatch.setattr(temporal_quality, "transport_corrected_bone_sides", boom)
    clean = np.stack([_rest_pose()] * COUNT)
    spiked = _rotation_spike(clean, 0.2, 12)
    payload = _payload(spiked, reference=clean)
    result, report = clean_source_motion(payload)
    assert result is payload
    assert report["applied"] is False
    assert report["reason"] == "bone_side_refresh_failed"


def test_planted_leg_cleans_distal_chain_when_hip_carries_root_residual():
    # A planted chain may carry a *small* relative hip (leg-root) residual that
    # the distal solver cannot own (the hip is a fixed pelvis socket in the
    # shipped rig). The residual must not veto an otherwise source-faithful
    # knee/ankle correction; it is reported untouched instead, and the real
    # speed/bone/excess gates still decide. This is the policy that replaces the
    # old blanket ``root_motion_not_owned`` refusal.
    clean, spiked = _planted_knee_wobble()
    scale = smc.body_scale(spiked, SMPL_JOINT_NAMES)
    floor = 0.0006 * scale
    excess, _, _ = smc.introduced_excess(spiked, clean, body_scale_m=scale)
    names = list(SMPL_JOINT_NAMES)
    left_hip = names.index("left_hip")
    excess = excess.copy()
    excess[8:12, left_hip] += 0.01  # flagged leg-root residual on edit frames
    planted = {"left": np.ones(COUNT, dtype=bool),
               "right": np.zeros(COUNT, dtype=bool)}
    candidate, report = _apply_planted_leg_ik(
        spiked, clean, names, planted, excess, control_radius=2, floor=floor)
    assert report["applied"] is True, report
    detail = report["details"]["left"]
    assert detail.get("reason") is None
    assert detail["hipRootExcessUntouched"] > floor
    assert detail["excessAfter"] < detail["excessBefore"]
    assert detail["boneLengthErrorMeters"] <= 1e-9
    # The root residual itself is not moved (it is a fixed pelvis socket).
    hip_index = SMPL_JOINT_NAMES.index("left_hip")
    assert np.allclose(candidate[:, hip_index], spiked[:, hip_index], atol=1e-12)


def test_equipment_relationship_classification_distinguishes_uncertainty():
    clean = np.stack([_rest_pose()] * COUNT)
    spiked = _rotation_spike(clean, 0.2, 12)

    known = _payload(spiked, reference=clean, equipment={"handRelationship": "single"})
    _, report = clean_source_motion(known)
    equipment = report["equipment"]
    assert equipment["relationshipKnown"] is True
    assert equipment["interHandConstraint"] == "not_applicable"
    assert equipment["uncertainty"] is None
    assert equipment["supportedRelationship"] is False

    declared = _payload(spiked, reference=clean, equipment={"handRelationship": "unknown"})
    _, unknown_report = clean_source_motion(declared)
    unknown = unknown_report["equipment"]
    assert unknown["relationshipKnown"] is False
    assert unknown["interHandConstraint"] == "undeclared"
    assert unknown["uncertainty"] == "hand_relationship_undeclared"
    assert unknown["supportedRelationship"] is False

    rigid = _payload(spiked, reference=clean, equipment={"handRelationship": "rigid_pair"})
    _, rigid_report = clean_source_motion(rigid)
    assert rigid_report["equipment"]["interHandConstraint"] == "rigid_distance"
    assert rigid_report["equipment"]["relationshipKnown"] is True


def _roll_whole_body_about_pelvis(points, names, frame, degrees):
    """Rigid whole-body rotation about the pelvis: a pelvis-orientation glitch."""
    result = points.copy()
    pelvis = result[frame, names.index("pelvis")].copy()
    angle = np.radians(degrees)
    cosine, sine = np.cos(angle), np.sin(angle)
    rotation = np.array([[cosine, -sine, 0.0], [sine, cosine, 0.0], [0.0, 0.0, 1.0]])
    for index in range(len(names)):
        result[frame, index] = pelvis + rotation @ (result[frame, index] - pelvis)
    return result


def _translated_whole_body(points, frame, offset):
    result = points.copy()
    result[frame] = result[frame] + np.asarray(offset, dtype=float)
    return result


def test_pelvis_translation_glitch_is_cleaned_rigidly_when_feet_free():
    # A one-frame whole-body vertical hop is invisible to the root-relative
    # excess metric, so the upper-body pass cannot see it. The pelvis detector
    # measures absolute root motion and removes it as a rigid translation, which
    # keeps every bone length and the whole relative pose exactly.
    clean = _swing_arms(_rest_pose())
    spiked = _translated_whole_body(clean, 11, [0.0, 0.0, 0.06])
    payload = _payload(spiked, reference=clean)
    result, report = clean_source_motion(payload)
    assert report["applied"] is True, report.get("reason")
    translation = report["pelvisCleanup"]["translation"]
    assert translation["applied"] is True
    assert translation["excessAfter"] < 0.5 * translation["excessBefore"]
    cleaned = np.array([[frame["joints"][name] for name in SMPL_JOINT_NAMES]
                        for frame in result["frames"]])
    # Rigid: bone lengths and relative geometry preserved exactly.
    assert _bone_error(cleaned) <= 1e-9
    pelvis = SMPL_JOINT_NAMES.index("pelvis")
    assert np.linalg.norm(cleaned[11, pelvis] - clean[11, pelvis]) < np.linalg.norm(
        spiked[11, pelvis] - clean[11, pelvis])
    # Timing is untouched.
    assert [frame["timeSec"] for frame in result["frames"]] == [
        frame["timeSec"] for frame in payload["frames"]]


def test_pelvis_translation_on_hyperextended_planted_leg_fails_closed():
    # A whole-body hop while the planted leg is already at full reach cannot be
    # moved toward the root mean: holding the sole would require the leg to
    # extend past its bone lengths. The coupled solver must refuse rather than
    # hyperextend the knee, and the planted foot must stay byte-identical.
    clean = _swing_arms(_rest_pose())
    spiked = _translated_whole_body(clean, 11, [0.0, 0.0, 0.06])
    payload = _payload(spiked, reference=clean, support=_stationary_support("left_foot"))
    result, report = clean_source_motion(payload)
    translation = report["pelvisCleanup"]["translation"]
    assert translation["applied"] is False
    assert translation["reason"] in {"unreachable_planted_leg", "speed_preservation"}
    assert 11 in translation["blockedFrames"]
    cleaned = np.array([[frame["joints"][name] for name in SMPL_JOINT_NAMES]
                        for frame in result["frames"]])
    foot = SMPL_JOINT_NAMES.index("left_foot")
    assert np.allclose(cleaned[:, foot], spiked[:, foot], atol=1e-12)


def _planted_slack_pose():
    """Rest pose with a bent left knee, giving the planted leg real reach slack."""
    base = _rest_pose()
    names = {name: index for index, name in enumerate(SMPL_JOINT_NAMES)}
    base[names["left_ankle"]] = np.array([-0.10, -0.72, 0.0])
    base[names["left_foot"]] = np.array([-0.10, -0.82, 0.10])
    hip = base[names["left_hip"]]
    ankle = base[names["left_ankle"]]
    knee = smc._two_bone_knee(hip, ankle, base[names["left_knee"]],
                              np.array([0.0, 0.0, 1.0]), 0.40, 0.40)
    assert knee is not None
    base[names["left_knee"]] = knee
    return base


def test_coupled_root_leg_correction_preserves_planted_sole():
    # A root spike while a leg has reach slack is cleanable by translating the
    # root and re-solving only that knee, holding ankle and foot byte-identical.
    clean = np.stack([_planted_slack_pose()] * COUNT)
    names = list(SMPL_JOINT_NAMES)
    index = {name: i for i, name in enumerate(names)}
    spiked = clean.copy()
    frame = 11
    for i, name in enumerate(names):
        if name not in ("left_ankle", "left_foot"):
            spiked[frame, i] += np.array([0.0, 0.0, 0.05])
    hip_i, knee_i = index["left_hip"], index["left_knee"]
    ankle_i, foot_i = index["left_ankle"], index["left_foot"]
    upper = float(np.linalg.norm(clean[frame, knee_i] - clean[frame, hip_i]))
    lower = float(np.linalg.norm(clean[frame, ankle_i] - clean[frame, knee_i]))
    axis = spiked[frame, ankle_i] - spiked[frame, hip_i]
    axis /= np.linalg.norm(axis)
    thigh = clean[frame, knee_i] - clean[frame, hip_i]
    pole = thigh - axis * np.dot(thigh, axis)
    solved = smc._two_bone_knee(spiked[frame, hip_i], spiked[frame, ankle_i],
                                spiked[frame, knee_i], pole, upper, lower)
    assert solved is not None
    spiked[frame, knee_i] = solved

    payload = _payload(spiked, reference=clean, support=_stationary_support("left_foot"))
    result, report = clean_source_motion(payload)
    translation = report["pelvisCleanup"]["translation"]
    assert report["applied"] is True, report.get("reason")
    assert translation["applied"] is True
    assert translation["reason"] == "coupled_root_leg_solve"
    assert translation["excessAfter"] < 0.5 * translation["excessBefore"]
    cleaned = np.array([[frame["joints"][name] for name in names]
                        for frame in result["frames"]])
    # The observed sole and ankle are authoritative and untouched.
    assert np.allclose(cleaned[:, foot_i], spiked[:, foot_i], atol=1e-12)
    assert np.allclose(cleaned[:, ankle_i], spiked[:, ankle_i], atol=1e-12)
    # The root moved back toward the source-supported position.
    pelvis = index["pelvis"]
    assert (np.linalg.norm(cleaned[frame, pelvis] - clean[frame, pelvis])
            < np.linalg.norm(spiked[frame, pelvis] - clean[frame, pelvis]))
    # Exact rig: no bone length changed.
    assert _bone_error(cleaned) <= 1e-9
    assert [f["timeSec"] for f in result["frames"]] == [
        f["timeSec"] for f in payload["frames"]]


def test_pelvis_rotation_cleans_unrigged_but_fixed_rig_refuses_reorientation():
    clean = np.stack([_rest_pose()] * COUNT)
    names = list(SMPL_JOINT_NAMES)
    pelvis = names.index("pelvis")
    rolled = _roll_whole_body_about_pelvis(clean, names, 11, 12.0)
    rotation_excess, _, _ = smc._pelvis_rotation_excess(
        rolled, clean, names, reference_allowance=1.25, cyclic=False)
    assert rotation_excess.max() > smc.PELVIS_ROTATION_MATERIAL_RATIO
    protected = np.zeros((COUNT, len(names)), dtype=bool)
    zeros = np.zeros(COUNT)

    candidate, report = smc._apply_pelvis_cleanup(
        rolled, clean, names, protected, root_index=pelvis,
        translation_excess=zeros, rotation_excess=rotation_excess,
        control_radius=2, translation_floor=0.01,
        rotation_floor=smc.PELVIS_ROTATION_MATERIAL_RATIO, cyclic=False,
        allow_rotation=True, max_contact_drift=smc.MAX_CONTACT_DRIFT_METERS)
    assert report["applied"] is True
    assert report["rotation"]["applied"] is True
    assert report["rotation"]["excessAfter"] < report["rotation"]["excessBefore"]
    # A rigid rotation about the pelvis keeps the root fixed and every bone length.
    assert np.allclose(candidate[:, pelvis], rolled[:, pelvis], atol=1e-12)
    from exercise_motion_pkg.smpl_joint_names import SMPL_JOINT_PARENTS
    for child, parent in zip(SMPL_JOINT_NAMES, SMPL_JOINT_PARENTS):
        if parent < 0:
            continue
        a, b = names.index(SMPL_JOINT_NAMES[parent]), names.index(child)
        assert np.allclose(np.linalg.norm(candidate[:, b] - candidate[:, a], axis=-1),
                           np.linalg.norm(rolled[:, b] - rolled[:, a], axis=-1), atol=1e-9)

    refused, refused_report = smc._apply_pelvis_cleanup(
        rolled, clean, names, protected, root_index=pelvis,
        translation_excess=zeros, rotation_excess=rotation_excess,
        control_radius=2, translation_floor=0.01,
        rotation_floor=smc.PELVIS_ROTATION_MATERIAL_RATIO, cyclic=False,
        allow_rotation=False, max_contact_drift=smc.MAX_CONTACT_DRIFT_METERS)
    assert refused is None
    assert refused_report["rotation"]["reason"] == "fixed_rig_cannot_carry_root_reorientation"


def _baked_contact_track(active, planted_sides=("left",)):
    """Minimal serialized baked contact track (only the fields cleanup reads).

    Only ``planted_sides`` are marked active; the others carry an all-clear track,
    matching how the shipped rig serializes a single planted sole.
    """
    return {"contactFootTracks": {
        side: {"active": (list(active) if side in planted_sides
                          else [False] * len(active)),
               "anchorIds": [None] * len(active), "episodes": []}
        for side in ("left", "right")}}


def test_baked_contact_tracks_supply_leg_authority_without_source_evidence():
    # A rigged payload can carry the per-frame contact the shipped rig actually
    # pins (``fixedRig.contactFootTracks``) while the independent source
    # observation is absent. The baked track is rig space and authoritative, so
    # the contact-aware planted-leg pass must run against it instead of refusing
    # for missing source evidence. This is a reducible planted-knee glitch, so a
    # real correction (not merely a diagnoses) is expected.
    clean, spiked = _planted_knee_wobble()
    tracked = _payload(spiked, reference=clean)
    tracked["fixedRig"] = _baked_contact_track([True] * COUNT)

    result, report = clean_source_motion(tracked)
    assert report["legsSupported"] is True
    assert report["contactEvidence"]["source"] == "bakedContactFootTracks"
    assert report["contactEvidence"]["protectedJointNames"] == ["left_foot"]
    assert report["plantedFramesBySide"]["left"] == COUNT
    assert report["legContactIk"]["applied"] is True, report["legContactIk"]
    assert "left" in report["legContactIk"]["sides"]

    cleaned = np.array([[frame["joints"][name] for name in SMPL_JOINT_NAMES]
                        for frame in result["frames"]])
    foot = SMPL_JOINT_NAMES.index("left_foot")
    ankle = SMPL_JOINT_NAMES.index("left_ankle")
    # The pinned sole and pivot stay byte-identical; only the wobbling knee moves.
    assert np.allclose(cleaned[:, foot], spiked[:, foot], atol=1e-12)
    assert np.allclose(cleaned[:, ankle], spiked[:, ankle], atol=1e-12)
    assert report["maximumContactDriftMeters"] <= 1e-9
    assert _bone_error(cleaned) <= 1e-9
    assert (report["perJoint"]["left_knee"]["excessAfter"]
            < 0.5 * report["perJoint"]["left_knee"]["excessBefore"])

    # Control: without either authority the leg is not ownable at all, so the
    # cleanup finds no editable excess and never runs the planted-leg pass.
    _, control_report = clean_source_motion(_payload(spiked, reference=clean))
    assert control_report["legsSupported"] is False
    assert control_report["reason"] == "no_editable_glitch_excess"
    assert "legContactIk" not in control_report


def test_reuse_invalidated_by_changed_baked_contact_tracks():
    clean, spiked = _planted_knee_wobble()
    payload = _payload(spiked, reference=clean)
    payload["fixedRig"] = _baked_contact_track([True] * COUNT)
    first, first_report = clean_source_motion(payload)
    assert first_report["applied"] is True, first_report.get("reason")
    first["sourceMotionCleanup"] = first_report
    _, same_report = clean_source_motion(first)
    assert same_report.get("reused") is True
    # The joint tracks and source evidence are unchanged, so a stale cache would
    # reuse the old planted mask; changing the baked track must invalidate it.
    first["fixedRig"]["contactFootTracks"]["left"]["active"][0] = False
    _, changed_report = clean_source_motion(first)
    assert changed_report.get("reused") is not True
