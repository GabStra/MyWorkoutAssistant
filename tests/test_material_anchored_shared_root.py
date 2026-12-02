"""Shared-root material anchoring: unilateral rigidity, 3-D alternatives, verticalOnly.

These tests exercise the production owner of the source-conditioned target. They
are deliberately contact-qualified: a stationary episode carries an immutable
material target, a verticalOnly episode carries only a support plane, and a side
without an episode must translate rigidly with the shared root.
"""
import ast
import inspect
import json
import textwrap
from pathlib import Path

import numpy as np
import pytest

from exercise_motion_pkg.contact_interpolation import _native_material_point
from exercise_motion_pkg.foot_geometry import foot_scale_from_pose
from exercise_motion_pkg.material_region_support import shoe_triangles
from exercise_motion_pkg.native_foot_geometry import validated_native_foot_geometry
from exercise_motion_pkg.source_grounded_support import (
    material_anchored_source_target,
)


NAMES = [
    "pelvis", "spine1", "head",
    "left_hip", "left_knee", "left_ankle", "left_foot",
    "right_hip", "right_knee", "right_ankle", "right_foot",
]
THIGH = 0.40
SHIN = 0.40
FOOT = 0.15
TRIANGLE = 26
BARYCENTRIC = np.array([0.0, 0.5, 0.5])


def _geometry():
    fixture = Path(__file__).parent / "fixtures" / "native_foot_geometry_v1.json"
    return validated_native_foot_geometry(json.loads(fixture.read_text())["reference"])


def _knee_distance(angle_degrees):
    cosine = np.cos(np.deg2rad(angle_degrees))
    return float(np.sqrt(THIGH ** 2 + SHIN ** 2 - 2.0 * THIGH * SHIN * cosine))


def _leg_rows(side, angle_degrees, *, pelvis_y=0.95, roll_radians=0.0,
              forward=np.array([0.0, 0.0, 1.0]), lean=0.0):
    x = -0.1 if side == "left" else 0.1
    distance = _knee_distance(angle_degrees)
    hip = np.array([x, pelvis_y, 0.0])
    # Splay the feet slightly in depth so the two hip-on-sphere constraints
    # have distinct centres; a real clip never has coincident foot centres.
    depth = 0.03 if side == "right" else 0.0
    lateral = (lean if side == "left" else -lean)
    vertical = float(np.sqrt(max(distance ** 2 - depth ** 2 - lateral ** 2, 0.0)))
    ankle = np.array([x + lateral, pelvis_y - vertical, depth])
    forward = forward / np.linalg.norm(forward)
    foot = ankle + FOOT * forward
    axis = np.cross(forward, np.array([0.0, 1.0, 0.0]))
    axis /= np.linalg.norm(axis)
    if roll_radians:
        cosine, sine = np.cos(roll_radians), np.sin(roll_radians)
        axis = (axis * cosine
                + np.cross(forward, axis) * sine
                + forward * np.dot(forward, axis) * (1.0 - cosine))
        axis /= np.linalg.norm(axis)
    direction = (ankle - hip) / distance
    along = (THIGH ** 2 - SHIN ** 2 + distance ** 2) / (2.0 * distance)
    height = float(np.sqrt(max(THIGH ** 2 - along ** 2, 0.0)))
    bend = np.array([0.0, 0.0, 1.0])
    bend = bend - direction * np.dot(bend, direction)
    bend /= np.linalg.norm(bend)
    knee = hip + direction * along + bend * height
    return hip, knee, ankle, foot, axis


def _pose(left_angle, right_angle, *, left_roll=0.0, right_roll=0.0, lean=0.0):
    row = {name: np.zeros(3) for name in NAMES}
    row["pelvis"] = np.array([0.0, 0.95, 0.0])
    row["spine1"] = np.array([0.0, 1.15, 0.0])
    row["head"] = np.array([0.0, 1.40, 0.0])
    for side, angle, roll in (("left", left_angle, left_roll),
                              ("right", right_angle, right_roll)):
        hip, knee, ankle, foot, _ = _leg_rows(
            side, angle, roll_radians=roll, lean=lean)
        row[f"{side}_hip"] = hip
        row[f"{side}_knee"] = knee
        row[f"{side}_ankle"] = ankle
        row[f"{side}_foot"] = foot
    return np.array([row[name] for name in NAMES], dtype=float)


def _axes(left_roll=0.0, right_roll=0.0):
    result = {}
    for side, roll in (("left", left_roll), ("right", right_roll)):
        _, _, _, foot, axis = _leg_rows(side, 145.0, roll_radians=roll)
        result[f"{side}_ankle->{side}_foot"] = axis.tolist()
    return result


def _material_row(points, side, geometry, axis_rows):
    names = NAMES
    ankle_i = names.index(f"{side}_ankle")
    foot_i = names.index(f"{side}_foot")
    scale = foot_scale_from_pose(points[0], names)
    return _native_material_point(
        points[0, ankle_i], points[0, foot_i], axis_rows[side][0],
        _episode(0, 0, "stationary", "forefoot"), geometry["sides"][side], scale)


def _episode(start, end, mode, region_role, *, target=None, normal=None, plane=None):
    result = {
        "startFrame": int(start), "endFrame": int(end), "anchorId": f"{mode}:{start}",
        "mode": mode, "regionRole": region_role,
        "primitiveId": "wearShoe:left_ankle->left_foot",
        "triangleIndex": TRIANGLE, "barycentric": BARYCENTRIC.tolist(),
        "materialOffsetLocalMeters": [0.0, 0.0, 0.0],
        "referenceLengthMeters": 0.1343,
    }
    if target is not None:
        result["targetWorld"] = np.asarray(target, dtype=float).tolist()
        result["surfaceNormal"] = [0.0, 1.0, 0.0]
        result["planeOffsetMeters"] = float(np.asarray(target)[1])
    if normal is not None:
        result["surfaceNormal"] = np.asarray(normal, dtype=float).tolist()
        result["planeOffsetMeters"] = float(plane)
    return result


def _payload(points, geometry, *, floor=0.0, left_roll=0.0, right_roll=0.0):
    names = NAMES
    frames = []
    for row in points:
        frames.append({
            "timeSec": 0.0,
            "joints": {name: row[index].tolist() for index, name in enumerate(names)},
            "boneSides": _axes(left_roll, right_roll),
        })
    return {"frames": frames, "nativeFootGeometry": geometry, "renderFloorY": floor}


def _scale(points):
    return foot_scale_from_pose(points[0], NAMES)


def _side_axes(points, *, left_roll=0.0, right_roll=0.0):
    count = len(points)
    axes = _axes(left_roll, right_roll)
    return {side: np.repeat(np.asarray(axes[f"{side}_ankle->{side}_foot"])[None],
                            count, axis=0)
            for side in ("left", "right")}


def _material(points, side, geometry, axes, frame=0):
    names = NAMES
    return _native_material_point(
        points[frame, names.index(f"{side}_ankle")],
        points[frame, names.index(f"{side}_foot")],
        axes[side][frame],
        _episode(0, 0, "stationary", "forefoot"),
        geometry["sides"][side], _scale(points))


def _reference_after_root(row, translation):
    """Build a source reference whose knees correspond to a known root shift.

    Feet stay at the current contacts; only the hips translate with the root and
    the knees are re-solved through the bone-length-preserving IK. The shared
    sphere seed must then recover exactly ``translation``.
    """
    from exercise_motion_pkg.contact_interpolation import _solve_knee

    reference = np.array(row, dtype=float, copy=True)
    reference += np.asarray(translation, dtype=float)
    for side in ("left", "right"):
        hip = reference[NAMES.index(f"{side}_hip")]
        knee = row[NAMES.index(f"{side}_knee")]
        ankle = row[NAMES.index(f"{side}_ankle")]
        foot = row[NAMES.index(f"{side}_foot")]
        reference[NAMES.index(f"{side}_ankle")] = ankle
        reference[NAMES.index(f"{side}_foot")] = foot
        reference[NAMES.index(f"{side}_knee")] = _solve_knee(
            hip[None], knee[None], ankle[None], ankle[None],
            np.array([THIGH]), np.array([SHIN]), side)[0]
    return reference


def _edge_error(before, after, names):
    worst = 0.0
    pairs = [
        ("left_hip", "left_knee"), ("left_knee", "left_ankle"), ("left_ankle", "left_foot"),
        ("right_hip", "right_knee"), ("right_knee", "right_ankle"), ("right_ankle", "right_foot"),
        ("pelvis", "left_hip"), ("pelvis", "right_hip"),
        ("pelvis", "spine1"), ("spine1", "head"),
    ]
    for child, parent in pairs:
        child_i, parent_i = names.index(child), names.index(parent)
        worst = max(worst, abs(
            np.linalg.norm(after[child_i] - after[parent_i])
            - np.linalg.norm(before[child_i] - before[parent_i])))
    return worst


def test_unilateral_stationary_root_translation_preserves_every_edge():
    geometry = _geometry()
    current = np.repeat(_pose(145.0, 145.0)[None], 6, axis=0)
    reference = np.repeat(_pose(150.0, 140.0)[None], 6, axis=0)
    axes = _side_axes(current)
    target = _material(current, "left", geometry, axes)
    tracks = {
        "version": 2,
        "left": {"episodes": [_episode(
            0, len(current) - 1, "stationary", "forefoot", target=target)]},
        "right": {"episodes": []},
    }
    payload = _payload(current, geometry, floor=0.0)
    out, receipt = material_anchored_source_target(
        current, NAMES, tracks, payload,
        articulation_reference=reference, articulation_confidence=1.0,
        max_root_translation=0.05)

    assert receipt["applied"] is True, receipt
    assert receipt["sides"]["left"]["appliedFrameCount"] == len(current)
    assert receipt["sides"]["left"]["maximumMaterialResidualMeters"] <= 5e-4
    assert receipt["sides"]["left"]["maximumFootOrientationChangeDegrees"] < 1e-6

    pelvis_i = NAMES.index("pelvis")
    offset = out[:, pelvis_i] - current[:, pelvis_i]
    for frame in range(len(current)):
        assert _edge_error(current[frame], out[frame], NAMES) < 1e-9
        # The unsupported right chain translates rigidly with the pelvis.
        for part in ("hip", "knee", "ankle", "foot"):
            index = NAMES.index(f"right_{part}")
            np.testing.assert_allclose(out[frame, index],
                                       current[frame, index] + offset[frame], atol=1e-9)
    assert receipt["root"]["maxNormMeters"] <= 0.05 + 1e-9
    assert receipt["root"]["maxNormMeters"] > 1e-4, receipt
    assert (receipt["sides"]["left"]["kneeFlexAfterMaxDegrees"]
            < receipt["sides"]["left"]["kneeFlexBeforeMaxDegrees"] + 1e-9)


def test_bilateral_contacts_use_bounded_shared_translation():
    geometry = _geometry()
    current = np.repeat(_pose(120.0, 120.0)[None], 6, axis=0)
    desired = np.array([0.01, 0.03, 0.01])
    reference = np.repeat(_reference_after_root(current[0], desired)[None], 6, axis=0)
    axes = _side_axes(current)
    tracks = {"version": 2}
    for side in ("left", "right"):
        target = _material(current, side, geometry, axes)
        tracks[side] = {"episodes": [_episode(
            0, len(current) - 1, "stationary", "forefoot", target=target)]}
    payload = _payload(current, geometry, floor=0.0)
    out, receipt = material_anchored_source_target(
        current, NAMES, tracks, payload,
        articulation_reference=reference, articulation_confidence=1.0,
        max_root_translation=0.05)

    assert receipt["applied"] is True, receipt
    assert receipt["root"]["maxNormMeters"] <= 0.05 + 1e-9
    assert receipt["root"]["maxNormMeters"] > 0.005, receipt
    # The 3-D seed is the competitive alternative; it must improve the
    # articulation rather than merely displace the root.
    for side in ("left", "right"):
        assert (receipt["sides"][side]["kneeFlexAfterMaxDegrees"]
                < receipt["sides"][side]["kneeFlexBeforeMaxDegrees"] + 1e-9)
    for side in ("left", "right"):
        assert receipt["sides"][side]["appliedFrameCount"] == len(current)
        assert receipt["sides"][side]["maximumMaterialResidualMeters"] <= 5e-4
        assert receipt["sides"][side]["maximumFootOrientationChangeDegrees"] < 1e-6
    for frame in range(len(current)):
        assert _edge_error(current[frame], out[frame], NAMES) < 1e-9


def test_three_dimensional_seed_selected_when_vertical_conflicts():
    """Slanted legs need a horizontal shared translation, not one vertical DOF."""
    geometry = _geometry()
    current = np.repeat(_pose(120.0, 120.0, lean=0.12)[None], 4, axis=0)
    desired = np.array([0.04, 0.0, 0.0])
    reference = np.repeat(_reference_after_root(current[0], desired)[None], 4, axis=0)
    axes = _side_axes(current)
    tracks = {"version": 2}
    for side in ("left", "right"):
        target = _material(current, side, geometry, axes)
        tracks[side] = {"episodes": [_episode(
            0, len(current) - 1, "stationary", "forefoot", target=target)]}
    payload = _payload(current, geometry, floor=0.0)
    out, receipt = material_anchored_source_target(
        current, NAMES, tracks, payload,
        articulation_reference=reference, articulation_confidence=1.0,
        max_root_translation=0.05)

    assert receipt["applied"] is True, receipt
    assert receipt["root"]["maxNormMeters"] <= 0.05 + 1e-9
    assert "sphere3d" in receipt["policies"], receipt["policies"]
    pelvis_i = NAMES.index("pelvis")
    offset = out[0, pelvis_i] - current[0, pelvis_i]
    assert abs(float(offset[0]) - 0.04) < 2e-3, offset
    for side in ("left", "right"):
        assert (receipt["sides"][side]["kneeFlexAfterMaxDegrees"]
                < receipt["sides"][side]["kneeFlexBeforeMaxDegrees"] + 1e-9)
    for frame in range(len(current)):
        assert _edge_error(current[frame], out[frame], NAMES) < 1e-9


def test_vertical_only_preserves_pitch_and_roll_without_horizontal_pin():
    geometry = _geometry()
    roll = np.deg2rad(25.0)
    current = np.repeat(_pose(145.0, 145.0, right_roll=roll)[None], 6, axis=0)
    axes = _side_axes(current, right_roll=roll)
    material = _material(current, "right", geometry, axes, frame=0)
    plane = float(material[1] - 0.02)
    tracks = {
        "version": 2,
        "left": {"episodes": []},
        "right": {"episodes": [_episode(
            0, len(current) - 1, "verticalOnly", "forefoot",
            normal=[0.0, 1.0, 0.0], plane=plane)]},
    }
    payload = _payload(current, geometry, floor=plane - 0.10, right_roll=roll)
    out, receipt = material_anchored_source_target(
        current, NAMES, tracks, payload,
        articulation_reference=current, articulation_confidence=1.0,
        max_root_translation=0.0)

    assert receipt["applied"] is True, receipt
    record = receipt["sides"]["right"]
    assert record["verticalOnlyFrameCount"] == len(current)
    assert record["maximumFootOrientationChangeDegrees"] < 1e-6
    ankle_i = NAMES.index("right_ankle")
    foot_i = NAMES.index("right_foot")
    for frame in range(len(current)):
        # Tangential (X/Z) freedom is untouched: this is a height-only contact.
        np.testing.assert_allclose(out[frame, ankle_i, [0, 2]],
                                   current[frame, ankle_i, [0, 2]], atol=1e-9)
        np.testing.assert_allclose(out[frame, foot_i] - out[frame, ankle_i],
                                   current[frame, foot_i] - current[frame, ankle_i],
                                   atol=1e-9)
        shifted = _native_material_point(
            out[frame, ankle_i], out[frame, foot_i], axes["right"][frame],
            tracks["right"]["episodes"][0], geometry["sides"]["right"],
            _scale(current))
        assert abs(float(shifted[1]) - plane) <= 2e-4


def test_production_caller_passes_immutable_reference_and_refreshes_registered_root():
    import exercise_motion_pkg.controlled_motion as motion

    fit_source = textwrap.dedent(inspect.getsource(motion._fit_controlled_motion_impl))
    fit_tree = ast.parse(fit_source)
    fit_calls = [
        node for node in ast.walk(fit_tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "material_anchored_target_with_registered_root"
    ]
    assert fit_calls, "production fit no longer calls the shared material boundary"
    fit_keywords = {keyword.arg for keyword in fit_calls[0].keywords}
    assert {"articulation_reference", "articulation_confidence", "rig_root",
            "registered_root", "cyclic"} <= fit_keywords

    boundary_source = textwrap.dedent(
        inspect.getsource(motion.material_anchored_target_with_registered_root))
    boundary_tree = ast.parse(boundary_source)
    owner_calls = [
        node for node in ast.walk(boundary_tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "material_anchored_source_target"
    ]
    assert owner_calls, "boundary no longer reaches the shared material owner"
    owner_keywords = {keyword.arg for keyword in owner_calls[0].keywords}
    assert {"articulation_reference", "articulation_confidence", "cyclic"} <= owner_keywords
    assert "registeredRootUpdated" in boundary_source
    assert "registered_root = rebind_target[:, int(rig_root)].copy()" in boundary_source


def test_production_boundary_applies_vertical_only_and_refreshes_root():
    import exercise_motion_pkg.controlled_motion as motion

    geometry = _geometry()
    current = np.repeat(_pose(120.0, 120.0)[None], 6, axis=0)
    reference = np.repeat(_pose(135.0, 135.0)[None], 6, axis=0)
    axes = _side_axes(current)
    left_target = _material(current, "left", geometry, axes)
    right_material = _material(current, "right", geometry, axes)
    tracks = {
        "version": 2,
        "left": {"episodes": [_episode(
            0, len(current) - 1, "stationary", "forefoot", target=left_target)]},
        "right": {"episodes": [_episode(
            0, len(current) - 1, "verticalOnly", "forefoot",
            normal=[0.0, 1.0, 0.0], plane=float(right_material[1]))]},
    }
    payload = _payload(current, geometry, floor=0.0)
    original_root = current[:, NAMES.index("pelvis")].copy()
    out, receipt, registered_root = (
        motion.material_anchored_target_with_registered_root(
            current, NAMES, tracks, payload,
            articulation_reference=reference, articulation_confidence=1.0,
            rig_root=NAMES.index("pelvis"), registered_root=original_root,
            cyclic=False, smooth_sigma=0.0))

    assert receipt["applied"] is True, receipt
    assert receipt["sides"]["right"]["verticalOnlyFrameCount"] == len(current)
    assert receipt["root"]["maxNormMeters"] > 1e-6, receipt
    assert receipt["registeredRootUpdated"] is True
    np.testing.assert_allclose(registered_root, out[:, NAMES.index("pelvis")])

def test_full_sole_stationary_uses_contact_normal_without_fallback():
    from exercise_motion_pkg.contact_interpolation import (
        _native_material_point, _native_sole_normal_local)
    from exercise_motion_pkg.foot_geometry import shoe_vertices

    geometry = _geometry()
    current = np.repeat(_pose(120.0, 120.0)[None], 4, axis=0)
    axes = _side_axes(current)
    ankle_i = NAMES.index("left_ankle")
    foot_i = NAMES.index("left_foot")
    scale = _scale(current)
    vertices = np.array([
        shoe_vertices(current[frame, ankle_i], current[frame, foot_i],
                      axes["left"][frame], None, scale,
                      native_geometry=geometry["sides"]["left"])
        for frame in range(len(current))])
    local_normal = _native_sole_normal_local(
        vertices, np.arange(len(current)), current, ankle_i, foot_i,
        axes["left"], "left")
    template = _episode(0, 0, "stationary", "full_sole")
    target = _native_material_point(
        current[0, ankle_i], current[0, foot_i], axes["left"][0], template,
        geometry["sides"]["left"], scale)
    episode = _episode(0, len(current) - 1, "stationary", "full_sole", target=target)
    episode["soleNormalLocalMeters"] = np.asarray(local_normal).tolist()
    episode["surfaceNormal"] = [0.0, 1.0, 0.0]
    episode["planeOffsetMeters"] = float(target[1])
    tracks = {"version": 2, "left": {"episodes": [episode]},
              "right": {"episodes": []}}
    payload = _payload(current, geometry, floor=0.0)
    out, receipt = material_anchored_source_target(
        current, NAMES, tracks, payload,
        articulation_reference=current, articulation_confidence=1.0,
        max_root_translation=0.0)

    assert receipt["applied"] is True, receipt
    record = receipt["sides"]["left"]
    assert record["fullSoleNormalFallbackFrameCount"] == 0
    assert record["maximumMaterialResidualMeters"] <= 5e-4
    assert record["maximumBoneLengthErrorMeters"] < 1e-9
