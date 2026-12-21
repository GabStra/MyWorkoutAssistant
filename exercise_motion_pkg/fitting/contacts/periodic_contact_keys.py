"""Publish periodic pose keys and preserve foot and grip orientation tracks."""

import numpy as np
from scipy.spatial.transform import Rotation
from exercise_motion_pkg.rig_sampling import _native_sampling_rig, sample_rig


def _publish_native_candidate_keys(candidate, rig, reference_coordinates, coordinates):
    """Keep stored Wear arm roll on the same FK pose as the serialized knots."""
    from exercise_motion_pkg.material_phase_keys import recompile_material_phase_keys

    recompile_material_phase_keys(
        candidate["fixedRig"], candidate["fixedRig"]["coordinates"],
        coordinates.tolist(), body=True)
    candidate["fixedRig"]["coordinates"] = coordinates.tolist()
    frames = candidate["frames"]
    points = sample_rig(_native_sampling_rig(candidate), np.arange(len(frames)), wrap=True)
    arm_keys = {
        f"{side}_elbow->{side}_wrist": rig.names.index(f"{side}_wrist")
        for side in ("left", "right")
        if f"{side}_wrist" in rig.names
        and any(f"{side}_elbow->{side}_wrist" in (frame.get("boneSides") or {})
                for frame in frames)
    }
    if arm_keys and not np.array_equal(reference_coordinates, coordinates):
        previous = rig.global_rotations(reference_coordinates)
        current = rig.global_rotations(coordinates)
        for key, joint in arm_keys.items():
            shift = current[joint] @ np.swapaxes(previous[joint], -1, -2)
            for frame, rotation in zip(frames, shift, strict=True):
                sides = frame.get("boneSides") or {}
                if key in sides:
                    sides[key] = (rotation @ np.asarray(sides[key], dtype=float)).tolist()
    for frame, joints in zip(frames, points, strict=True):
        frame["joints"] = dict(zip(rig.names, joints.tolist(), strict=True))
    return points


def _rotate_foot_track_keys(direction, lateral, angles):
    """Apply local pitch, roll, and yaw to the two serialized shoe axes."""
    pitch, roll, yaw = np.asarray(angles).T
    rotation = Rotation.from_rotvec(lateral * pitch[:, None] + direction * roll[:, None]
                                    + np.cross(direction, lateral) * yaw[:, None])
    return rotation.apply(direction).tolist(), rotation.apply(lateral).tolist()


def _inferred_forefoot_episodes(track):
    return (episode for episode in track.get("episodes", ())
            if episode.get("regionRole") == "forefoot"
            and episode.get("mode") == "stationary"
            and str(episode.get("anchorId", "")).startswith("inferred-qualified-stationary:")
            and episode["endFrame"] > episode["startFrame"])


def _validate_foot_orientation_tracks(original, proposed):
    """Keep target, interval, provenance, and non-participating keys immutable."""
    axes = {"directions", "sideAxes"}
    for key in original.keys() | proposed.keys():
        if key not in {"left", "right"} and original.get(key) != proposed.get(key):
            raise ValueError("orientation controls changed native track authority")
    if original.get("version") != 2 or original.keys() != proposed.keys():
        raise ValueError("orientation controls require native v2 track authority")
    for side in ("left", "right"):
        if side not in original:
            continue
        old, new = original[side], proposed[side]
        if ({key: value for key, value in old.items() if key not in axes}
                != {key: value for key, value in new.items() if key not in axes}):
            raise ValueError("orientation controls changed source-bound material anchors")
        allowed = np.zeros(len(old["directions"]), dtype=bool)
        for episode in _inferred_forefoot_episodes(old):
            allowed[episode["startFrame"]:episode["endFrame"] + 1] = True
        for axis in axes:
            before, after = np.asarray(old[axis]), np.asarray(new[axis])
            if (after.shape != before.shape or not np.isfinite(after).all()
                    or not np.array_equal(before[~allowed], after[~allowed])):
                raise ValueError("orientation controls changed protected track keys")


def _roll_about_grip_line(translations, rotations, contacts, angles):
    """Finite object roll holds both material contact points at the keys."""
    first, second = np.asarray(contacts, float)
    axis = second - first
    length = np.linalg.norm(axis)
    if length <= 1e-10:
        return translations, rotations
    pivot = .5 * (first + second)
    rolled = rotations * Rotation.from_rotvec(angles[:, None] * (axis / length))
    return translations + rotations.apply(pivot) - rolled.apply(pivot), rolled
