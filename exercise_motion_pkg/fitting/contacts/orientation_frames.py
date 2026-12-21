"""Sample bone frames with material foot axes."""
import numpy as np
from ...rig_sampling import sample_rig_pose_coordinates


def sampled_orientation_frames(rig, cursors, points, side_axes, *, wrap):
    """Transport FK bone frames onto final IK directions; use native shoe axes.

    These frames are geometric playback diagnostics, not observed source
    orientations. Non-foot frames retain FK twist through minimal transport.
    """
    from exercise_motion_pkg.material_axes import world_rotations
    from exercise_motion_pkg.render_geometry import transport_sides

    rotations = world_rotations(
        rig, sample_rig_pose_coordinates(rig, cursors, wrap=wrap))
    frames, names = [], []
    for joint, parent in enumerate(rig["parents"]):
        offset = np.asarray(rig["offsets"][joint])
        length = np.linalg.norm(offset)
        if parent < 0 or length < 1e-9:
            continue
        axis = offset/length
        lateral = np.eye(3)[np.argmin(abs(axis))]
        lateral -= axis*np.dot(axis, lateral)
        lateral /= np.linalg.norm(lateral)
        old_axis = np.einsum("fij,j->fi", rotations[joint], axis)
        old_side = np.einsum("fij,j->fi", rotations[joint], lateral)
        forward = points[:, joint]-points[:, parent]
        forward /= np.linalg.norm(forward, axis=1, keepdims=True)
        side = transport_sides(old_side, old_axis, forward, old_side)
        name = rig["jointNames"][joint]
        if name in ("left_foot", "right_foot"):
            side = side_axes[name.split("_")[0]]
        side = side-forward*np.sum(side*forward, axis=1, keepdims=True)
        side /= np.linalg.norm(side, axis=1, keepdims=True)
        frames.append(np.stack([forward, np.cross(side, forward), side], axis=-1))
        names.append(name)
    return names, np.stack(frames, axis=1)
