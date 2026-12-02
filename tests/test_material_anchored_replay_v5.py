"""Meaningful replay on the retained 55-frame v5 source/pose.

The production worktree currently cannot rebuild native material tracks from the
retained evidence without the video-backed support-review stages (the reduced
producer replay returns no authoritative support plane). This replay therefore
uses the retained v5 pose and its retained qualified contact intervals, and
rebinds the same material identity on the actual native shoe. It verifies the
shared-root helper on real 55-frame motion: stationary and verticalOnly roles,
bounded shared translation, preserved pitch/yaw/roll, every skeleton edge, and
floor contact. It is not an acceptance gate and it creates no new contact.
"""
import json
from pathlib import Path

import numpy as np
import pytest

from exercise_motion_pkg.contact_interpolation import _native_material_point
from exercise_motion_pkg.foot_geometry import foot_scale_from_pose
from exercise_motion_pkg.heel_contacts import resolved_foot_side_axes
from exercise_motion_pkg.native_foot_geometry import validated_native_foot_geometry
from exercise_motion_pkg.source_grounded_support import material_anchored_source_target

REPOSITORY = Path(__file__).resolve().parents[1]
V5 = REPOSITORY / ".scratch/foot-redesign/fix_analysis/wear_payload_v5_fixed.json"
TRIANGLE = 26
BARYCENTRIC = [0.0, 0.5, 0.5]


def _episode(start, end, mode, region_role, *, target=None, normal=None, plane=None):
    result = {
        "startFrame": int(start), "endFrame": int(end), "anchorId": f"replay:{mode}",
        "mode": mode, "regionRole": region_role,
        "primitiveId": "wearShoe:left_ankle->left_foot",
        "triangleIndex": TRIANGLE, "barycentric": BARYCENTRIC,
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


def _edge_error(before, after, names):
    from exercise_motion_pkg.smpl_joint_names import SMPL_JOINT_NAMES, SMPL_JOINT_PARENTS

    index = {name: position for position, name in enumerate(names)}
    worst = 0.0
    for child, parent in zip(SMPL_JOINT_NAMES, SMPL_JOINT_PARENTS):
        if child not in index or not (0 <= parent < len(SMPL_JOINT_NAMES)):
            continue
        parent_name = SMPL_JOINT_NAMES[parent]
        if parent_name not in index:
            continue
        child_i, parent_i = index[child], index[parent_name]
        worst = max(worst, abs(
            np.linalg.norm(after[child_i] - after[parent_i])
            - np.linalg.norm(before[child_i] - before[parent_i])))
    return worst


def test_retained_v5_material_replay_preserves_contact_and_all_edges():
    if not V5.is_file():
        pytest.skip("retained v5 payload is not present")
    payload = json.loads(V5.read_text(encoding="utf-8"))
    names = list(payload["jointNames"])
    points = np.array([[frame["joints"][name] for name in names]
                       for frame in payload["frames"]], dtype=float)
    reference = np.array([[frame["sourceJoints"][name] for name in names]
                          for frame in payload["frames"]], dtype=float)
    geometry = validated_native_foot_geometry(payload["nativeFootGeometry"])
    axes = resolved_foot_side_axes(points, names, payload["frames"])
    scale = foot_scale_from_pose(points[0], names)
    floor = float(payload["renderFloorY"])
    count = len(points)

    # Retained qualified intervals: the left full_sole interval contains a
    # genuinely stationary sub-window 30..32 (the whole support interval also
    # pivots, so pinning all of it would invent a slip-free contact); the
    # producer's right forefoot ground-height episode is verticalOnly.
    left_material = _native_material_point(
        points[31, names.index("left_ankle")], points[31, names.index("left_foot")],
        axes["left"][31], _episode(0, 0, "stationary", "full_sole"),
        geometry["sides"]["left"], scale)
    # The retained v5 soles are already on the floor, so each frame's qualified
    # verticalOnly plane is its retained material height. This invents no new
    # floor pin and does not lift or drop the accepted candidate.
    right_episodes = []
    for frame in range(count):
        material = _native_material_point(
            points[frame, names.index("right_ankle")],
            points[frame, names.index("right_foot")], axes["right"][frame],
            _episode(0, 0, "verticalOnly", "forefoot"),
            geometry["sides"]["right"], scale)
        right_episodes.append(_episode(
            frame, frame, "verticalOnly", "forefoot",
            normal=[0.0, 1.0, 0.0], plane=float(material[1])))
    tracks = {
        "version": 2,
        "left": {"episodes": [_episode(
            30, 32, "stationary", "full_sole", target=left_material)]},
        "right": {"episodes": right_episodes},
    }
    out, receipt = material_anchored_source_target(
        points, names, tracks, payload,
        articulation_reference=reference, articulation_confidence=1.0,
        cyclic=bool((payload.get("loop") or {}).get("enabled")),
        max_root_translation=0.05, smooth_sigma=1.0)

    assert receipt["applied"] is True, receipt
    assert receipt["sides"]["left"]["stationaryFrameCount"] == 3
    assert receipt["sides"]["right"]["verticalOnlyFrameCount"] == count
    assert receipt["sides"]["left"]["maximumMaterialResidualMeters"] <= 5e-4
    assert receipt["sides"]["right"]["maximumMaterialResidualMeters"] <= 2e-4
    assert receipt["sides"]["left"]["maximumFootOrientationChangeDegrees"] < 1e-6
    assert receipt["sides"]["right"]["maximumFootOrientationChangeDegrees"] < 1e-4
    assert receipt["sides"]["left"]["maximumBoneLengthErrorMeters"] < 1e-6
    assert receipt["sides"]["right"]["maximumBoneLengthErrorMeters"] < 1e-6
    assert receipt["root"]["maxNormMeters"] <= 0.05 + 1e-9
    for frame in range(count):
        assert _edge_error(points[frame], out[frame], names) < 1e-6
    if floor is not None and np.isfinite(floor):
        for side in ("left", "right"):
            assert receipt["sides"][side]["lowestSoleAfterMeters"] is None or (
                receipt["sides"][side]["lowestSoleAfterMeters"] >= -1e-4)
    assert np.isfinite(out).all()
