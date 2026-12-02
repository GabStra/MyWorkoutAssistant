"""Focused regression for the evidence-qualified forefoot contact pivot.

A persistent native forefoot material anchor with a changing shoe orientation
(heel rising) must be honoured by pivoting the whole leg: the calibrated
material point stays on the station target, the source foot orientation is
preserved, the knee follows the ankle through exact two-bone IK, every rigid
length is unchanged, and the full rendered sole never penetrates the floor.
Frames with no stationary material episode (unknown / height-only / sliding)
must stay bit-exact instead of being pinned or flattened.
"""
import json
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

from exercise_motion_pkg.contact_interpolation import _solve_knee
from exercise_motion_pkg.foot_geometry import foot_scale_from_pose, shoe_vertices
from exercise_motion_pkg.material_region_support import shoe_triangles
from exercise_motion_pkg.native_foot_geometry import validated_native_foot_geometry
from exercise_motion_pkg.source_grounded_support import material_anchored_source_target


def _unit(vector):
    return vector / np.linalg.norm(vector)


def _build_pivot_payload(frame_count=8):
    fixture_dir = Path(__file__).parent / "fixtures"
    stance = json.loads((fixture_dir / "sequence_stabilization_stance.json").read_text())
    native = validated_native_foot_geometry(
        json.loads((fixture_dir / "native_foot_geometry_v1.json").read_text())["reference"])
    names = list(stance["joints"])
    base = np.asarray([stance["joints"][name] for name in names], dtype=float)
    points = np.repeat(base[None], frame_count, axis=0)

    def idx(joint):
        return names.index(joint)

    # Keep the pelvis and the whole right leg at their source stance; only the
    # left leg performs the forefoot pivot with a changing shoe orientation.
    # A deliberately flexed leg keeps clear hip->ankle reach margin so the
    # small anchor correction is comfortably inside the two-bone envelope.
    hip = np.array([0.0, 1.0, 0.0])
    knee0 = hip + np.array([0.05, -0.32, 0.12])
    ankle0 = hip + np.array([0.0, -0.60, 0.0])
    forward0 = _unit(np.array([1.0, 0.05, 0.0]))
    foot0 = ankle0 + 0.15 * forward0
    thigh = float(np.linalg.norm(knee0 - hip))
    shin = float(np.linalg.norm(ankle0 - knee0))
    foot_length = float(np.linalg.norm(foot0 - ankle0))
    forward0 = _unit(foot0 - ankle0)
    lateral = _unit(np.cross(forward0, np.array([0.0, 1.0, 0.0])))

    # Heel rise (foot pitches down toward the toe) plus a small ankle travel so
    # the knee must move to keep the two-bone lengths rigid.
    pitch = np.linspace(0.0, 0.10, frame_count)
    ankle_slide = np.outer(np.linspace(0.0, 1.0, frame_count),
                           np.array([0.004, 0.0, 0.0015]))
    for frame in range(frame_count):
        ankle = ankle0 + ankle_slide[frame]
        forward = Rotation.from_rotvec(lateral * pitch[frame]).apply(forward0)
        points[frame, idx("left_hip")] = hip
        points[frame, idx("left_knee")] = _solve_knee(
            hip[None], knee0[None], ankle0[None], ankle[None],
            np.array([thigh]), np.array([shin]), "left")[0]
        points[frame, idx("left_ankle")] = ankle
        points[frame, idx("left_foot")] = ankle + foot_length * forward

    scale = float(foot_scale_from_pose(points[0], names))
    right_forward = _unit(base[idx("right_foot")] - base[idx("right_ankle")])
    right_lateral = _unit(np.cross(right_forward, np.array([0.0, 1.0, 0.0])))

    # Lift the whole clip so the lowest rendered sole sits above the floor.
    left_axes = np.repeat(lateral[None], frame_count, axis=0)
    raw = shoe_vertices(points[:, idx("left_ankle")], points[:, idx("left_foot")],
                        left_axes, None, scale, native_geometry=native["sides"]["left"])
    lift = 0.03 - float(raw[:, :, 1].min())
    points[:, :, 1] += lift

    left_axes = np.repeat(lateral[None], frame_count, axis=0)
    vertices = shoe_vertices(points[:, idx("left_ankle")], points[:, idx("left_foot")],
                             left_axes, None, scale, native_geometry=native["sides"]["left"])
    triangles = shoe_triangles()
    triangle_index = 26
    barycentric = np.asarray([0.0, 0.5, 0.5])
    material = np.asarray([barycentric @ vertices[frame, triangles[triangle_index]]
                           for frame in range(frame_count)])
    target = material[0].copy()

    def episode(start, end, mode, anchor):
        return {
            "startFrame": start, "endFrame": end, "anchorId": anchor, "mode": mode,
            "regionRole": "forefoot", "primitiveId": "wearShoe:left_ankle->left_foot",
            "triangleIndex": triangle_index, "barycentric": barycentric.tolist(),
            "materialOffsetLocalMeters": [0.0, 0.0, 0.0],
            "referenceLengthMeters": native["sides"]["left"]["ankleToFootJointLengthMeters"],
            "targetWorld": target.tolist(), "surfaceNormal": [0.0, 1.0, 0.0],
            "planeOffsetMeters": float(target[1]),
        }

    directions = points[:, idx("left_foot")] - points[:, idx("left_ankle")]
    directions /= np.linalg.norm(directions, axis=1, keepdims=True)
    tracks = {
        "version": 2,
        "left": {
            "active": [True] * frame_count,
            "directions": directions.tolist(),
            "sideAxes": [lateral.tolist()] * frame_count,
            "anchorIds": ["left-forefoot"] * frame_count,
            "episodes": [
                # Height-only (unknown / sliding) support: never pinned in X/Z.
                episode(0, 1, "verticalOnly", "left-forefoot-height"),
                # Evidence-qualified persistent forefoot anchor.
                episode(2, frame_count - 2, "stationary", "left-forefoot"),
            ],
        },
        "right": {
            "active": [False] * frame_count,
            "directions": [[0.0, 0.0, 1.0]] * frame_count,
            "sideAxes": [right_lateral.tolist()] * frame_count,
            "anchorIds": [None] * frame_count,
            "episodes": [],
        },
    }
    frames = [{
        "timeSec": frame / 30.0,
        "joints": dict(zip(names, points[frame].tolist())),
        "boneSides": {
            "left_ankle->left_foot": lateral.tolist(),
            "right_ankle->right_foot": right_lateral.tolist(),
        },
    } for frame in range(frame_count)]
    payload = {
        "fps": 30.0, "jointNames": names, "nativeFootGeometry": native,
        "renderFloorY": 0.0,
        "frames": frames,
    }
    return names, points, tracks, payload, native, left_axes, scale, triangle_index, barycentric


def test_forefoot_pivot_keeps_material_anchor_moves_knee_and_preserves_lengths():
    (names, points, tracks, payload, native, axes, scale,
     triangle_index, barycentric) = _build_pivot_payload()
    original = points.copy()
    original_record = json.dumps([frame["joints"] for frame in payload["frames"]])
    out, receipt = material_anchored_source_target(points.copy(), names, tracks, payload)

    left = receipt["sides"]["left"]
    assert receipt["applied"] is True, receipt
    assert left["coupledPivotFrameCount"] >= 1, receipt
    assert left["rejectedFrameCount"] == 0, receipt

    def idx(joint):
        return names.index(joint)

    hip_i, knee_i, ankle_i, foot_i = (idx("left_hip"), idx("left_knee"),
                                      idx("left_ankle"), idx("left_foot"))
    target = np.asarray(tracks["left"]["episodes"][1]["targetWorld"], dtype=float)

    # 1. Persistent material anchor: the rendered forefoot point reaches the
    #    station target on every stationary frame.
    fixed = shoe_vertices(out[:, ankle_i], out[:, foot_i],
                          np.repeat(axes[0][None], len(out), axis=0), None, scale,
                          native_geometry=native["sides"]["left"])
    fixed_material = np.asarray([barycentric @ fixed[frame, shoe_triangles()[triangle_index]]
                                 for frame in range(len(out))])
    episode_frames = range(2, len(out) - 1)
    for frame in episode_frames:
        assert np.linalg.norm(fixed_material[frame] - target) <= 5e-4

    # 2. Source foot orientation preserved (pure rigid translation of the foot).
    for frame in episode_frames:
        np.testing.assert_allclose(out[frame, foot_i] - out[frame, ankle_i],
                                   original[frame, foot_i] - original[frame, ankle_i],
                                   atol=1e-9)

    # 3. The knee follows instead of staying frozen.
    knee_motion = max(np.linalg.norm(out[frame, knee_i] - original[frame, knee_i])
                      for frame in episode_frames)
    assert knee_motion > 1e-4, knee_motion

    # 4. Rigid lengths: thigh, shin and foot bone are unchanged.
    for frame in episode_frames:
        thigh_before = np.linalg.norm(original[frame, knee_i] - original[frame, hip_i])
        shin_before = np.linalg.norm(original[frame, ankle_i] - original[frame, knee_i])
        foot_before = np.linalg.norm(original[frame, foot_i] - original[frame, ankle_i])
        assert abs(np.linalg.norm(out[frame, knee_i] - out[frame, hip_i]) - thigh_before) < 1e-6
        assert abs(np.linalg.norm(out[frame, ankle_i] - out[frame, knee_i]) - shin_before) < 1e-6
        assert abs(np.linalg.norm(out[frame, foot_i] - out[frame, ankle_i]) - foot_before) < 1e-6
        np.testing.assert_allclose(out[frame, hip_i], original[frame, hip_i], atol=1e-12)

    # 5. Whole-sole nonpenetration.
    lowest = min(fixed[frame, :, 1].min() for frame in range(len(out)))
    assert lowest >= -1e-6, lowest
    assert left["lowestSoleAfterMeters"] is None or left["lowestSoleAfterMeters"] >= -1e-6

    # 6. Unknown / height-only frames are not pinned or reoriented.
    for frame in (0, 1, len(out) - 1):
        np.testing.assert_array_equal(out[frame], original[frame])
    assert json.dumps([frame["joints"] for frame in payload["frames"]]) == original_record
