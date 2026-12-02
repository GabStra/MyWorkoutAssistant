import numpy as np
import pytest

from exercise_motion_pkg import source_foot_pitch as sfp

NATIVE_SIDE = {
    "ankleToFootJointLengthMeters": 0.134,
    "heelFromAnkleLocalMeters": [-0.038, -0.022, -0.055],
    "toeFromAnkleLocalMeters": [0.181, 0.009, 0.017],
    "footProfile": {"version": 2, "widthMeters": 0.11,
                    "widthMethod": "model_region_lateral_extent_v1",
                    "confidence": "model-derived"},
}
FOOT_SCALE = 0.12
ANKLE = np.array([0.0, 0.0, 0.0])
HORIZONTAL_FOOT = np.array([0.134, 0.0, 0.0])
SIDE_AXIS = np.array([0.0, 0.0, 1.0])


def test_rotate_reaches_flat_sole():
    # A horizontal bone gives a toe-up sole; the producer must rotate it to the
    # requested target and preserve bone length.
    new_foot, angle, achieved = sfp.rotate_foot_to_sole_pitch(
        ANKLE, HORIZONTAL_FOOT, SIDE_AXIS, 0.0, FOOT_SCALE, NATIVE_SIDE)
    assert abs(achieved) < np.radians(0.5)
    assert abs(angle) > np.radians(5.0)  # a real correction was applied
    assert abs(np.linalg.norm(new_foot - ANKLE)
               - np.linalg.norm(HORIZONTAL_FOOT - ANKLE)) < 1e-9


def test_rotate_pitch_sign_is_monotonic():
    up, _, achieved_up = sfp.rotate_foot_to_sole_pitch(
        ANKLE, HORIZONTAL_FOOT, SIDE_AXIS, np.radians(15.0), FOOT_SCALE, NATIVE_SIDE)
    down, _, achieved_down = sfp.rotate_foot_to_sole_pitch(
        ANKLE, HORIZONTAL_FOOT, SIDE_AXIS, np.radians(-15.0), FOOT_SCALE, NATIVE_SIDE)
    assert achieved_up > np.radians(10.0)
    assert achieved_down < np.radians(-10.0)


def test_smoothed_targets_reduce_step_and_keep_flat():
    raw = np.array([0.0] * 6 + [-15.0] * 10 + [0.0] * 6)
    smooth = np.degrees(sfp.smoothed_sole_targets(raw, 2.0, cyclic=True))
    assert np.abs(np.diff(smooth)).max() < np.abs(np.diff(raw)).max()
    assert abs(smooth[0]) < 1.5


def _tiny_payload():
    names = ["left_ankle", "left_foot", "right_ankle", "right_foot"]
    frames = []
    for index in range(5):
        lift = 0.05 * index
        frames.append({
            "joints": {
                "left_ankle": [0.0, 0.5, 0.0],
                "left_foot": [0.12, 0.47, 0.01],
                "right_ankle": [0.3, 0.5 + lift, 0.0],
                "right_foot": [0.42, 0.47 + lift, 0.01],
            },
            "shoeOrientation": {
                "left": {"forward": [1.0, 0.0, 0.0], "side": [0.0, 0.0, 1.0]},
                "right": {"forward": [1.0, 0.0, 0.0], "side": [0.0, 0.0, 1.0]},
            },
            "boneSides": {"left_ankle->left_foot": [1.0, 0.0, 0.0],
                          "right_ankle->right_foot": [1.0, 0.0, 0.0]},
        })
    return {"jointNames": names, "frames": frames,
            "nativeFootGeometry": {"sides": {"left": NATIVE_SIDE, "right": NATIVE_SIDE}}}


def test_apply_targets_preserves_bones_and_matches_target():
    payload = _tiny_payload()
    targets = {"left": np.full(5, np.radians(8.0)),
               "right": np.full(5, np.radians(-10.0))}
    out, receipt = sfp.apply_source_sole_pitch_targets(
        payload, targets, foot_scale=FOOT_SCALE)
    for side in ("left", "right"):
        assert receipt["sides"][side]["maxBoneLengthErrorMeters"] < 1e-9
        assert receipt["sides"][side]["maxTargetResidualDegrees"] < 0.6
        # Raw production previews serialize boneSides, not shoeOrientation.
        # They must receive the lateral axis used to solve the sole target,
        # rather than the foot's forward vector (a degenerate bone frame).
        for frame in out["frames"]:
            axis = frame["boneSides"][f"{side}_ankle->{side}_foot"]
            np.testing.assert_allclose(axis, frame["shoeOrientation"][side]["side"])
            ankle = np.asarray(frame["joints"][f"{side}_ankle"])
            foot = np.asarray(frame["joints"][f"{side}_foot"])
            rendered_pitch = sfp.sole_bottom_pitch(sfp._shoe_vertices(
                ankle, foot, axis, FOOT_SCALE, NATIVE_SIDE))
            assert abs(rendered_pitch - targets[side][0]) < np.radians(0.6)
    assert payload["frames"][0]["joints"]["left_foot"] == [0.12, 0.47, 0.01]


# --- grounded sole flattening (trusted full-sole evidence only) --------------

def _leg_payload(frames=6, support=None):
    names = ["left_hip", "left_knee", "left_ankle", "left_foot",
             "right_hip", "right_knee", "right_ankle", "right_foot"]
    rows = []
    for _index in range(frames):
        # planted left leg; foot joint well below the ankle -> toe-down sole
        rows.append({"joints": {
            "left_hip": [0.0, 0.90, 0.0], "left_knee": [0.0, 0.52, 0.02],
            "left_ankle": [0.0, 0.11, 0.0], "left_foot": [0.13, 0.02, 0.0],
            "right_hip": [0.3, 0.90, 0.0], "right_knee": [0.3, 0.52, 0.02],
            "right_ankle": [0.3, 0.11, 0.0], "right_foot": [0.43, 0.02, 0.0],
        }, "shoeOrientation": {
            "left": {"forward": [1.0, 0.0, 0.0], "side": [0.0, 0.0, 1.0]},
            "right": {"forward": [1.0, 0.0, 0.0], "side": [0.0, 0.0, 1.0]},
        }, "boneSides": {
            "left_ankle->left_foot": [1.0, 0.0, 0.0],
            "right_ankle->right_foot": [1.0, 0.0, 0.0]}})
    mask = [True] * frames if support is None else support
    return {"jointNames": names, "frames": rows, "loop": {"enabled": True},
            "nativeFootGeometry": {"sides": {"left": NATIVE_SIDE, "right": NATIVE_SIDE}}}, \
        {"left": list(mask), "right": list(mask)}


def _left_foot_pitch(frame):
    a = np.asarray(frame["joints"]["left_ankle"], float)
    f = np.asarray(frame["joints"]["left_foot"], float)
    axis = np.asarray(frame["shoeOrientation"]["left"]["side"], float)
    return sfp.sole_bottom_pitch(
        np.asarray(sfp._shoe_vertices(a, f, axis, FOOT_SCALE, NATIVE_SIDE)).reshape(-1, 3))


def _left_sole_min(frame):
    a = np.asarray(frame["joints"]["left_ankle"], float)
    f = np.asarray(frame["joints"]["left_foot"], float)
    axis = np.asarray(frame["shoeOrientation"]["left"]["side"], float)
    verts = np.asarray(sfp._shoe_vertices(a, f, axis, FOOT_SCALE, NATIVE_SIDE)).reshape(-1, 3)
    return float(verts[:, 1].min())


def test_grounded_sole_flattening_flattens_and_keeps_contact():
    payload, support = _leg_payload()
    before_pitch = _left_foot_pitch(payload["frames"][2])
    before_contact = _left_sole_min(payload["frames"][2])
    before_ankle_y = payload["frames"][2]["joints"]["left_ankle"][1]
    assert abs(before_pitch) > np.radians(8.0)  # a real toe-down defect to correct
    out, receipt = sfp.apply_grounded_sole_flattening(
        payload, support, foot_scale=FOOT_SCALE, blend_sigma_frames=0.0)
    for frame in out["frames"]:
        assert abs(_left_foot_pitch(frame)) < np.radians(0.5)
        assert abs(_left_sole_min(frame) - before_contact) < 1e-6  # contact stays planted
    # leg rotated down: planted ankle dropped while bone lengths are fixed
    assert out["frames"][2]["joints"]["left_ankle"][1] < before_ankle_y - 1e-4
    assert receipt["sides"]["left"]["maxBoneLengthErrorMeters"] < 1e-9
    assert receipt["sides"]["left"]["maxSeatResidualMeters"] < 1e-6


def test_grounded_sole_flattening_leaves_untrusted_frames():
    support = [True] * 6
    support[3] = False
    payload, mask = _leg_payload(support=support)
    original = [list(f["joints"]["left_foot"]) for f in payload["frames"]]
    out, _ = sfp.apply_grounded_sole_flattening(
        payload, mask, foot_scale=FOOT_SCALE, blend_sigma_frames=0.0)
    # an untrusted (unknown / not-flat) frame is retained untouched
    assert out["frames"][3]["joints"]["left_foot"] == original[3]


def test_grounded_sole_flattening_blend_is_smooth():
    support = [True] * 10 + [False] * 10
    payload, mask = _leg_payload(frames=20, support=support)
    out, receipt = sfp.apply_grounded_sole_flattening(
        payload, mask, foot_scale=FOOT_SCALE, blend_sigma_frames=2.0, cyclic=False)
    pitches = np.degrees([_left_foot_pitch(f) for f in out["frames"]])
    assert abs(pitches[4]) < 0.5 and abs(pitches[5]) < 0.5  # interior fully flattened
    assert np.abs(np.diff(pitches)).max() < 5.0              # no one-frame pop
    assert receipt["sides"]["left"]["maxAppliedPitchStepDegrees"] < 5.0


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
