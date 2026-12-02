"""Regression: sole-roll correction must not flatten legitimate pivots.

The serialized ankle->foot material side carries the monocular reconstruction's
ankle roll, which the source cannot observe (heel/toe only).  The automatic
stage may only remove that roll when positive evidence proves a flat
full-footprint sole; a toe/heel/side-edge contact is a legitimate pivot and must
be preserved.  An unobserved side never inherits the other side's authority.
A user-confirmed, source-bound authorization record is the only path allowed to
correct a bank the source cannot observe.
"""
import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from exercise_motion_pkg.source_sole_roll import (
    apply_source_supported_sole_roll_alignment,
    authorize_source_sole_roll_correction,
)
from exercise_motion_pkg.rig_playback import decode_rig
from exercise_motion_pkg.foot_geometry import shoe_vertices
from exercise_motion_pkg.native_material_frames import material_axes
from exercise_motion_pkg.native_foot_geometry import NATIVE_FOOT_GEOMETRY_SOURCE

_NAMES = ["pelvis", "left_hip", "right_hip", "left_knee", "right_knee",
          "left_ankle", "right_ankle", "left_foot", "right_foot"]
_PARENTS = [-1, 0, 0, 1, 2, 3, 4, 5, 6]
_FOOT_OFFSETS = np.asarray([
    [0., 0., 0.],
    [-.1, .5, 0.], [.1, .5, 0.],
    [-.1, -.4, 0.], [.1, -.4, 0.],
    [-.1, -.4, 0.], [.1, -.4, 0.],
    [0., .134, 0.], [0., .134, 0.],
], dtype=float)
_ROTATION_NAMES = ["left_foot", "right_foot"]
_SLOTS = {name: 3 + 3 * index for index, name in enumerate(_ROTATION_NAMES)}
_FOOT_SCALE = 0.12
_SOURCE_SHA = "a" * 64

# Toe-stance geometry: the ankle->foot bone points forward and down, so only the
# toe region can touch the floor. This is the calf/woodchopper style stance.
_TOE_STANCE_SIDE = {
    "ankleToFootJointLengthMeters": 0.134,
    "heelFromAnkleLocalMeters": [-0.038, -0.022, -0.055],
    "toeFromAnkleLocalMeters": [0.181, 0.009, 0.017],
}
# Flat-sole geometry: heel and toe markers share one height below the ankle, so
# a zero-bank sole is a genuine full-footprint contact.
_FLAT_SOLE_SIDE = {
    "ankleToFootJointLengthMeters": 0.134,
    "heelFromAnkleLocalMeters": [-0.04, 0.0, -0.134],
    "toeFromAnkleLocalMeters": [0.18, 0.0, -0.134],
}


def _native_geometry(side):
    return {
        "version": 1,
        "source": NATIVE_FOOT_GEOMETRY_SOURCE,
        "modelSha256": "0" * 64,
        "sides": {"left": dict(side), "right": dict(side)},
    }


def _build_payload(side_geometry, bank_degrees, forward_world, count=4):
    coordinates = np.zeros((count, 3 + 3 * len(_ROTATION_NAMES)))
    forward_world = np.asarray(forward_world, dtype=float)
    axis = np.cross([0.0, 1.0, 0.0], forward_world)
    axis /= np.linalg.norm(axis)
    angle = float(np.arccos(np.clip(np.dot([0.0, 1.0, 0.0], forward_world), -1.0, 1.0)))
    foot_world = Rotation.from_rotvec(axis * angle)
    for slot in _SLOTS.values():
        coordinates[:, slot:slot + 3] = foot_world.as_rotvec()
    coordinates[:, :3] = [0.0, 1.0, 0.0]
    rig = {
        "version": 1, "jointNames": list(_NAMES), "parents": list(_PARENTS),
        "order": list(range(len(_NAMES))),
        "rotationJointNames": list(_ROTATION_NAMES),
        "coordinates": coordinates.tolist(),
        "interpolation": "limited_quaternion_hermite_v2",
        "offsets": _FOOT_OFFSETS.tolist(),
    }
    points = decode_rig(rig, coordinates)
    frames = []
    side_axes = {"left": [], "right": []}
    bank = np.radians(bank_degrees)
    for index in range(count):
        row = points[index]
        joints = {name: row[i].tolist() for i, name in enumerate(_NAMES)}
        forward_l = np.asarray(joints["left_foot"]) - np.asarray(joints["left_ankle"])
        forward_r = np.asarray(joints["right_foot"]) - np.asarray(joints["right_ankle"])
        unit_forward = forward_r / np.linalg.norm(forward_r)
        lateral = np.cross(unit_forward, [0.0, 1.0, 0.0])
        lateral -= unit_forward * np.dot(lateral, unit_forward)
        lateral /= np.linalg.norm(lateral)
        side = Rotation.from_rotvec(unit_forward * bank).apply(lateral)
        side_axes["left"].append(side.copy())
        side_axes["right"].append(side.copy())
        frames.append({
            "joints": joints,
            "shoeOrientation": {
                "left": {"forward": (forward_l / np.linalg.norm(forward_l)).tolist(),
                         "side": side.tolist()},
                "right": {"forward": (forward_r / np.linalg.norm(forward_r)).tolist(),
                          "side": side.tolist()},
            },
            "boneSides": {
                "left_ankle->left_foot": side.tolist(),
                "right_ankle->right_foot": side.tolist(),
            },
        })
    rig["materialFrames"] = {
        "version": 1,
        "referenceCoordinates": coordinates.tolist(),
        "referenceBoneSides": {
            "left_ankle->left_foot": [side.tolist() for side in side_axes["left"]],
            "right_ankle->right_foot": [side.tolist() for side in side_axes["right"]],
        },
        "stationaryLocalBindings": {},
    }
    floor = min(
        float(shoe_vertices(np.asarray(frames[0]["joints"][f"{side}_ankle"]),
                            np.asarray(frames[0]["joints"][f"{side}_foot"]),
                            np.asarray(side_axes[side][0]), None, _FOOT_SCALE,
                            native_geometry=side_geometry)[:, 1].min())
        for side in ("left", "right"))
    payload = {
        "jointNames": list(_NAMES), "frames": frames, "fixedRig": rig,
        "nativeFootGeometry": _native_geometry(side_geometry),
        "renderFloorY": floor, "fps": 30.0, "loop": {"enabled": False},
    }
    return payload, side_axes, points


def _toe_stance_payload(bank_degrees=9.36):
    return _build_payload(_TOE_STANCE_SIDE, bank_degrees,
                          [0.91, -0.371, 0.185])


def _flat_sole_payload(bank_degrees=0.2):
    return _build_payload(_FLAT_SOLE_SIDE, bank_degrees, [1.0, 0.0, 0.0])


def _evidence(left_states, right_states, canonical_mirrored=False):
    payload_evidence = {
        "sourceVideoSha256": _SOURCE_SHA,
        "sourcePoseVideoSha256": _SOURCE_SHA,
        "_fitFrameFootPatchStatesBySide": {
            "left": list(left_states), "right": list(right_states),
        },
        "footPatchEvidence": {"sourceVideoSha256": _SOURCE_SHA},
    }
    return payload_evidence


def _attach_evidence(payload, left_states, right_states, mirrored=True):
    payload["sourceFootSupportEvidence"] = _evidence(left_states, right_states)
    payload["canonicalExecution"] = {"legs": "mirrored" if mirrored else "independent"}
    return payload


def _bank_degrees(axis, forward):
    horizontal = np.cross(forward, [0., 1., 0.])
    horizontal /= np.linalg.norm(horizontal)
    if np.dot(horizontal, axis) < 0:
        horizontal = -horizontal
    up = np.cross(horizontal, forward)
    up /= np.linalg.norm(up)
    return float(np.degrees(np.arctan2(np.dot(axis, up), np.dot(axis, horizontal))))


def _banks(payload):
    axes = material_axes(payload["fixedRig"], np.arange(len(payload["frames"])))
    out = {}
    for side in ("left", "right"):
        forward = [np.asarray(f["shoeOrientation"][side]["forward"])
                   for f in payload["frames"]]
        out[side] = [_bank_degrees(np.asarray(axes[side][i]), forward[i])
                     for i in range(len(forward))]
    return out


def _sole_lift(payload, side, index):
    axes = material_axes(payload["fixedRig"], np.arange(len(payload["frames"])))
    frame = payload["frames"][index]
    vertices = shoe_vertices(
        np.asarray(frame["joints"][f"{side}_ankle"]),
        np.asarray(frame["joints"][f"{side}_foot"]),
        np.asarray(axes[side][index]), None, _FOOT_SCALE,
        native_geometry=payload["nativeFootGeometry"]["sides"][side])
    return float(vertices[:, 1].min()) - payload["renderFloorY"]


def test_positive_full_sole_footprint_levels_small_roll():
    payload, _sides, _points = _flat_sole_payload(0.2)
    _attach_evidence(payload, ["full_sole"] * 4, ["full_sole"] * 4)
    before = _banks(payload)
    assert all(abs(value) > 0.1 for value in before["right"])
    out, report = apply_source_supported_sole_roll_alignment(
        payload, blend_sigma_frames=0.0)
    assert report["applied"] is True, report
    assert report["supportAuthority"] == "observed_full_sole_flat_footprint"
    after = _banks(out)
    for side in ("left", "right"):
        assert all(abs(value) < 0.05 for value in after[side])
    for index in range(4):
        for name in _NAMES:
            assert out["frames"][index]["joints"][name] == pytest.approx(
                payload["frames"][index]["joints"][name], abs=1e-12)
    assert report["maxFloorPenetrationMeters"] <= 1e-4


def test_legitimate_tilted_toe_pivot_is_preserved():
    payload, _sides, _points = _toe_stance_payload(9.36)
    _attach_evidence(payload, ["unknown"] * 4, ["toe_only"] * 4)
    before = _banks(payload)
    out, report = apply_source_supported_sole_roll_alignment(
        payload, blend_sigma_frames=0.0)
    assert report["applied"] is False
    assert report["reason"] == "insufficient_positive_full_sole_evidence"
    assert out is payload
    after = _banks(payload)
    assert before == after


def test_no_mirror_inheritance_from_unknown_evidence():
    payload, _sides, _points = _toe_stance_payload(9.36)
    _attach_evidence(payload, ["unknown"] * 4, ["toe_only"] * 4, mirrored=True)
    out, report = apply_source_supported_sole_roll_alignment(
        payload, blend_sigma_frames=0.0)
    assert out is payload
    assert report["applied"] is False
    assert report["reason"] == "insufficient_positive_full_sole_evidence"
    assert report["observedStates"] == {"left": ["unknown"], "right": ["toe_only"]}
    # The observed side never authorizes the unobserved one.
    assert report.get("authorizedSides") is None


def test_single_edge_contact_is_not_flattened():
    payload, _sides, _points = _toe_stance_payload(9.36)
    # A stationary support contact for a side still cannot prove flatness.
    _attach_evidence(payload, ["toe_only"] * 4, ["toe_only"] * 4)
    out, report = apply_source_supported_sole_roll_alignment(
        payload, blend_sigma_frames=0.0)
    assert report["applied"] is False
    assert report["reason"] == "insufficient_positive_full_sole_evidence"
    assert out is payload


def test_explicit_authorization_corrects_calf_bank_preserving_motion():
    # 5.5 deg is above the old flattening threshold on this synthetic cage and
    # keeps the leveled sole within the 2 mm contact guard.
    payload, _sides, _points = _toe_stance_payload(5.5)
    _attach_evidence(payload, ["unknown"] * 4, ["toe_only"] * 4)
    authorized = authorize_source_sole_roll_correction(
        payload, sides=["left", "right"],
        reason="user confirmed this clip's sole bank is unsupported",
        authorized_by="user", source_video_sha256=_SOURCE_SHA)
    before = _banks(authorized)
    assert abs(before["right"][0]) > 5.0
    out, report = apply_source_supported_sole_roll_alignment(
        authorized, blend_sigma_frames=0.0)
    assert report["applied"] is True, report
    assert report["reason"] == "explicit_source_bound_sole_roll_aligned"
    assert report["supportAuthority"] == "explicit_source_bound_authorization"
    assert report["authorizedSides"] == ["left", "right"]
    after = _banks(out)
    for side in ("left", "right"):
        assert all(abs(value) < 0.05 for value in after[side]), after[side]
    # Joints, pitch and heel lift are untouched: the rotation is about the
    # ankle->foot axis through the ankle.
    for index in range(4):
        for name in _NAMES:
            assert out["frames"][index]["joints"][name] == pytest.approx(
                authorized["frames"][index]["joints"][name], abs=1e-12)
        forward_before = np.asarray(authorized["frames"][index]["shoeOrientation"]["right"]["forward"])
        forward_after = np.asarray(out["frames"][index]["shoeOrientation"]["right"]["forward"])
        assert forward_after == pytest.approx(forward_before, abs=1e-12)
    assert report["maxFloorPenetrationMeters"] <= 1e-4
    assert report["maxSupportedSoleLiftMeters"] <= 2e-3
    for index in range(4):
        assert -1e-6 <= _sole_lift(out, "right", index) <= 2e-3


def test_explicit_authorization_requires_matching_source_video():
    payload, _sides, _points = _toe_stance_payload(9.36)
    _attach_evidence(payload, ["unknown"] * 4, ["toe_only"] * 4)
    authorized = authorize_source_sole_roll_correction(
        payload, sides=["right"], reason="user confirmed",
        authorized_by="user", source_video_sha256=_SOURCE_SHA)
    authorized["sourceSoleRollCorrection"]["sourceVideoSha256"] = "b" * 64
    out, report = apply_source_supported_sole_roll_alignment(
        authorized, blend_sigma_frames=0.0)
    assert out is authorized
    assert report["applied"] is False
    assert report["reason"] == "explicit_source_authorization_source_mismatch"


def test_explicit_authorization_requires_physical_contact():
    payload, _sides, _points = _toe_stance_payload(9.36)
    _attach_evidence(payload, ["unknown"] * 4, ["toe_only"] * 4)
    payload["renderFloorY"] = payload["renderFloorY"] - 1.0
    authorized = authorize_source_sole_roll_correction(
        payload, sides=["right"], reason="user confirmed",
        authorized_by="user", source_video_sha256=_SOURCE_SHA)
    out, report = apply_source_supported_sole_roll_alignment(
        authorized, blend_sigma_frames=0.0)
    assert out is authorized
    assert report["applied"] is False
    assert report["reason"] == "explicit_authorization_no_physical_contact"


def test_authorize_rejects_unknown_source_and_empty_sides():
    payload, _sides, _points = _toe_stance_payload()
    _attach_evidence(payload, ["unknown"] * 4, ["toe_only"] * 4)
    with pytest.raises(ValueError):
        authorize_source_sole_roll_correction(
            payload, sides=["right"], reason="x", authorized_by="user",
            source_video_sha256="b" * 64)
    with pytest.raises(ValueError):
        authorize_source_sole_roll_correction(
            payload, sides=[], reason="x", authorized_by="user")
    with pytest.raises(ValueError):
        authorize_source_sole_roll_correction(
            payload, sides=["right"], reason="", authorized_by="user")


def test_production_boundary_is_fail_closed_without_authorization():
    from exercise_motion_pkg.bake_and_rank import (
        _apply_source_sole_roll_at_production_boundary,
    )
    payload, _sides, _points = _toe_stance_payload(5.5)
    _attach_evidence(payload, ["unknown"] * 4, ["toe_only"] * 4)
    out, report = _apply_source_sole_roll_at_production_boundary(payload)
    assert out is payload
    assert report["applied"] is False
    assert report["reason"] == "explicit_source_authorization_required"
    authorized = authorize_source_sole_roll_correction(
        payload, sides=["left", "right"], reason="user confirmed",
        authorized_by="user", source_video_sha256=_SOURCE_SHA)
    out, report = _apply_source_sole_roll_at_production_boundary(authorized)
    assert report["applied"] is True, report
    assert abs(_banks(out)["right"][0]) < 0.05


def test_input_stale_rig_fails_closed_before_edit():
    payload, _sides, _points = _toe_stance_payload(9.36)
    _attach_evidence(payload, ["unknown"] * 4, ["toe_only"] * 4)
    authorized = authorize_source_sole_roll_correction(
        payload, sides=["right"], reason="user confirmed",
        authorized_by="user", source_video_sha256=_SOURCE_SHA)
    authorized["fixedRig"]["coordinates"][0][0] += 0.01
    out, report = apply_source_supported_sole_roll_alignment(
        authorized, blend_sigma_frames=0.0)
    assert out is authorized
    assert report["applied"] is False
    assert report["reason"] == "input_fixed_rig_stale"


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
