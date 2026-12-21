"""Recompile material curves after pose key changes while preserving rate offsets."""

import numpy as np
from scipy.spatial.transform import Rotation


def recompile_material_phase_keys(owner, previous, current, *, body):
    """Keep the authoritative wire curve synchronized with changed pose keys.

    Preserve the existing rate *offsets*, not stale polynomial coefficients.
    Unsupported curve representations fail closed instead of silently ignoring
    the requested key edit. An unchanged key set retains the exact track.
    """
    from exercise_motion_pkg.periodic_phase import (
        compile_periodic_body_phase, compile_periodic_object_phase, periodic_body_phase_rate_offsets,
        sample_phase_track,
    )

    track = owner.get("materialPhaseTrack")
    unchanged = np.array_equal(previous, current) if body else previous == current
    if track is None or unchanged:
        return
    if track.get("version") != 1 or track.get("cyclic") is not True:
        raise ValueError("key mutation requires a cyclic v1 material phase")
    if body:
        rates = periodic_body_phase_rate_offsets(track, previous)
        owner["materialPhaseTrack"] = compile_periodic_body_phase(
            current, rates, track["sourceBinding"])
    else:
        count = len(previous)
        nominal = compile_periodic_object_phase(
            previous, np.zeros((count, 6)), track["sourceBinding"])
        actual_keys, velocity = sample_phase_track(
            track, np.arange(count), wrap=True, count=count, width=7, with_velocity=True)
        expected_keys, nominal_velocity = sample_phase_track(
            nominal, np.arange(count), wrap=True, count=count, width=7, with_velocity=True)
        if (not np.allclose(actual_keys[:, :3], expected_keys[:, :3], atol=1e-10, rtol=0.)
                or not np.allclose(Rotation.from_quat(actual_keys[:, 3:]).as_matrix(),
                                   Rotation.from_quat(expected_keys[:, 3:]).as_matrix(),
                                   atol=1e-10, rtol=0.)):
            raise ValueError("object phase does not represent its retained pose keys")
        owner["materialPhaseTrack"] = compile_periodic_object_phase(
            current, velocity - nominal_velocity, track["sourceBinding"])
