"""Compatibility imports for the motion JSON reader and writer."""

from .infrastructure.motion_io import (
    MotionClip, MotionFrame, _derive_joint_names, _optional_bone_side_provenance,
    _optional_bone_sides, _tuple3, load_motion_json, loads_reconstruction_metadata,
    retained_reconstruction_path, save_motion_json,
)
