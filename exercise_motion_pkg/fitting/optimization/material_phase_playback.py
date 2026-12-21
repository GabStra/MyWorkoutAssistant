"""Serialized C2 base path, before socket and material contact constraints."""

from exercise_motion_pkg.periodic_phase import (
    _apply_periodic_rate_offsets, _quat_spatial_velocity, _rotvec_spatial_velocity, _wire_numbers,
    compact_translation_coefficients, compile_compact_rotation_track, compile_periodic_body_phase,
    compile_periodic_object_phase, compile_phase_track, periodic_body_phase_rate_offsets,
    sample_phase_track, source_binding, validate_periodic_body_phase_keys_and_tangents,
    validate_rigid_object_phase, validate_source_binding,
)

import re

import numpy as np
from scipy.interpolate import CubicSpline
from scipy.spatial.transform import Rotation


def compile_socket_safe_periodic_body(rig, coordinates, local_rates, binding):
    """Compile a raw periodic trajectory the renderer can play without a socket clamp.

    The tool-side sampler has a safeguard, but a serialized trajectory must
    not depend on it. Refit only the neck/head keys and preserve head world
    orientation as in the fitted rig's existing sibling-socket projection.
    """
    from exercise_motion_pkg.kinematic_policy import ANATOMY_FIT_MARGIN
    from exercise_motion_pkg.anatomy_constraints import SOCKET_ALIGNMENT_MAX_LATERAL_RATIO
    from exercise_motion_pkg.rig_sampling import _project_sampled_sibling_socket
    from exercise_motion_pkg.rig_coordinates import sample_rig_coordinates

    input_keys = np.asarray(coordinates, dtype=float)
    keys, rates = input_keys.copy(), np.asarray(local_rates, dtype=float).copy()
    names = rig["jointNames"]
    required = ("neck", "head", "left_collar", "right_collar")
    track = compile_periodic_body_phase(keys, rates, binding)
    if not all(name in names for name in required):
        return keys, track
    if len({rig["parents"][names.index(name)] for name in required if name != "head"}) != 1:
        raise ValueError("periodic socket compilation requires a shared posed collar parent")
    rotation_names = rig["rotationJointNames"]
    if not {"neck", "head"} <= set(rotation_names):
        raise ValueError("periodic socket compilation requires rotating neck and head")
    cap = SOCKET_ALIGNMENT_MAX_LATERAL_RATIO - ANATOMY_FIT_MARGIN
    phases = np.arange(len(keys)*32, dtype=float)/32.
    inset = .002
    for _ in range(7):
        sampled_rig = {**rig, "coordinates": keys, "materialPhaseTrack": track}
        raw = sample_rig_coordinates(sampled_rig, phases, wrap=True)
        if np.array_equal(raw, _project_sampled_sibling_socket(rig, raw, cap)):
            return keys, track
        keys = _project_sampled_sibling_socket(rig, input_keys, max(0., cap-inset))
        # These two tracks were projected to new rotations. Old knot
        # derivatives are no longer in that local chart.
        for name in ("neck", "head"):
            slot = 3+rotation_names.index(name)*3
            rates[:, slot:slot+3] = 0.
        track = compile_periodic_body_phase(keys, rates, binding)
        inset *= 2.
    raise ValueError("raw periodic neck trajectory cannot clear the posed socket")
