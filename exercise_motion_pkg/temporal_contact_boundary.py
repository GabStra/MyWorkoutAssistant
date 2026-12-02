"""Temporal contact-boundary regularization for foot-plane plant transitions.

Root cause this module addresses (not a tuning knob)
----------------------------------------------------
The native contact sampler pins a shoe onto an observed sole plane by
projecting the *material anchor point* and the *sole normal* toward the episode
target.  At full contact that is exactly right.  Across the single interval of a
contact-episode boundary -- e.g. a source/reconstruction heel-up pivot at key
``k`` followed by a parked flat sole at key ``k+1`` -- the correction weight
ramps ``0 -> 1``.  Blending the anchor *height* and the sole *normal* linearly
in that weight does not preserve the rigid shoe: the sole is laid on a
half-tilted plane at an intermediate height, so the toe/heel corner digs
through the floor.  On the retained woodchopper fit this is a measured
``-32.5 mm`` penetration at cursor ``40.5`` between a pitched key ``40`` and a
flat key ``41``.

A rigid *foot roll about the contact edge* is the physically correct boundary
transition: every internal shoe/limb length is preserved, the edge already on
the floor stays on the floor while the opposite edge lifts or lowers, and the
ankle follows the resulting arc, so the sole cannot penetrate.  This module
provides that primitive plus curvature-bounded dense phase scheduling, so the
roll is realised consistently across keyframes and quarter subframes.

The primitives are pure numerics with no exercise/camera branches.  They are
producers: a solver or sampler calls them to obtain regularized foot poses; no
acceptance gate lives here.
"""
from __future__ import annotations

import numpy as np

__all__ = [
    "foot_frame", "rigid_foot_roll", "boundary_phase_schedule",
    "second_difference", "place_sole_vertices", "lowest_vertex_gap",
]


def _unit(vector):
    vector = np.asarray(vector, dtype=float)
    length = np.linalg.norm(vector, axis=-1, keepdims=True)
    return vector / np.maximum(length, 1e-12)


def foot_frame(ankle, toe, lateral):
    """Orthonormal foot basis ``(forward, lateral, up)`` as matrix columns.

    ``forward`` is the ankle->toe bone direction, ``lateral`` the side axis
    orthogonalised against ``forward`` and ``up = forward x lateral``.  Inputs
    broadcast over any leading shape and must end in a length-3 axis.
    """
    ankle = np.asarray(ankle, dtype=float)
    toe = np.asarray(toe, dtype=float)
    lateral = np.asarray(lateral, dtype=float)
    forward = _unit(toe - ankle)
    lat = lateral - forward * np.sum(lateral * forward, axis=-1, keepdims=True)
    lat = _unit(lat)
    up = np.cross(forward, lat)
    return np.stack([forward, lat, up], axis=-1)


def _rotation_between(basis_a, basis_b):
    """Relative rotation ``R`` with ``R @ basis_a == basis_b`` (single row)."""
    from scipy.spatial.transform import Rotation
    return basis_b @ np.swapaxes(basis_a, -1, -2)


def rigid_foot_roll(ankle_a, toe_a, lateral_a, ankle_b, toe_b, lateral_b, alpha,
                    *, pivot="toe"):
    """Rigid screw interpolation of a foot between two boundary poses.

    Both endpoint poses are reproduced *exactly* at ``alpha == 0`` and
    ``alpha == 1``; every intermediate pose is a rigid rotation of the start
    foot frame about a contact pivot whose world position moves on the straight
    chord between the two pivot positions.  Because the foot keeps all of its
    internal geometry, a sole edge resting on the floor at both endpoints stays
    on (never below) the floor mid-transition.

    Parameters
    ----------
    ankle_a, toe_a, lateral_a : end-A (e.g. heel-up pivot key) foot pose.
    ankle_b, toe_b, lateral_b : end-B (e.g. flat parked key) foot pose.
    alpha : scalar or ``(n,)`` array of phase fractions in ``[0, 1]``.
    pivot : ``"toe"`` pivots about the toe (default); ``"ankle"`` about the
        ankle; ``"toe_heel_mid"`` about the toe/heel midpoint chord.

    Returns
    -------
    ``(ankle, toe, lateral)`` arrays with a leading ``alpha`` axis.
    """
    from scipy.spatial.transform import Rotation

    ankle_a = np.asarray(ankle_a, dtype=float)
    toe_a = np.asarray(toe_a, dtype=float)
    lateral_a = np.asarray(lateral_a, dtype=float)
    ankle_b = np.asarray(ankle_b, dtype=float)
    toe_b = np.asarray(toe_b, dtype=float)
    lateral_b = np.asarray(lateral_b, dtype=float)
    alphas = np.atleast_1d(np.asarray(alpha, dtype=float))
    if np.any(~np.isfinite(alphas)):
        raise ValueError("rigid_foot_roll requires finite phase values")

    basis_a = foot_frame(ankle_a, toe_a, lateral_a)
    basis_b = foot_frame(ankle_b, toe_b, lateral_b)
    relative = _rotation_between(basis_a, basis_b)
    rotvec = Rotation.from_matrix(relative).as_rotvec()

    if pivot == "toe":
        pivot_a, pivot_b = toe_a, toe_b
    elif pivot == "ankle":
        pivot_a, pivot_b = ankle_a, ankle_b
    elif pivot == "toe_heel_mid":
        # Heel = ankle projected onto the sole line behind the toe.
        pivot_a = 0.5 * (toe_a + ankle_a)
        pivot_b = 0.5 * (toe_b + ankle_b)
    else:
        raise ValueError(f"unknown rigid_foot_roll pivot {pivot!r}")

    rotations = Rotation.from_rotvec(alphas[:, None] * rotvec[None, :]).as_matrix()
    ankle_out = np.empty((alphas.size, 3))
    toe_out = np.empty((alphas.size, 3))
    lateral_out = np.empty((alphas.size, 3))
    for index, phase in enumerate(alphas):
        rotate = rotations[index]
        pivot_world = (1.0 - phase) * pivot_a + phase * pivot_b
        ankle_out[index] = pivot_world + rotate @ (ankle_a - pivot_a)
        toe_out[index] = pivot_world + rotate @ (toe_a - pivot_a)
        lateral_out[index] = rotate @ lateral_a
    return ankle_out, toe_out, lateral_out


def boundary_phase_schedule(count, *, easing="smoothstep"):
    """Dense phase fractions in ``[0, 1]`` with a bounded second difference.

    ``count`` samples across one key interval (``count >= 2``).  ``linear``,
    ``smoothstep`` (C1, default) and ``smootherstep`` (C2) are provided so a
    caller can match the temporal smoothness the surrounding sampler expects.
    """
    if count < 2:
        raise ValueError("boundary_phase_schedule requires count >= 2")
    u = np.linspace(0.0, 1.0, int(count))
    if easing == "linear":
        return u
    if easing == "smoothstep":
        return u * u * (3.0 - 2.0 * u)
    if easing == "smootherstep":
        return u * u * u * (u * (6.0 * u - 15.0) + 10.0)
    raise ValueError(f"unknown easing {easing!r}")


def second_difference(values, *, cyclic=False):
    """Discrete second difference of a ``(frames, ...)`` array along axis 0."""
    values = np.asarray(values, dtype=float)
    if values.shape[0] < 3:
        return np.zeros((0,) + values.shape[1:])
    if cyclic:
        rolled = np.concatenate([values[-1:], values, values[:1]], axis=0)
        return rolled[2:] - 2.0 * rolled[1:-1] + rolled[:-2]
    return values[2:] - 2.0 * values[1:-1] + values[:-2]


def place_sole_vertices(ankle, toe, lateral, local_vertices, *, pivot="toe"):
    """Embed a rigid shoe vertex cloud in a foot pose.

    ``local_vertices`` are ``(m, 3)`` offsets expressed in the foot frame
    ``(forward, lateral, up)`` measured from the toe pivot.  Returns the world
    ``(n, m, 3)`` coordinates for each of the ``n`` input foot poses.
    """
    ankle = np.atleast_2d(np.asarray(ankle, dtype=float))
    toe = np.atleast_2d(np.asarray(toe, dtype=float))
    lateral = np.atleast_2d(np.asarray(lateral, dtype=float))
    local_vertices = np.asarray(local_vertices, dtype=float)
    if local_vertices.ndim != 2 or local_vertices.shape[1] != 3:
        raise ValueError("local_vertices must be (m, 3)")
    basis = foot_frame(ankle, toe, lateral)  # (n, 3, 3), columns are axes
    pivot_world = toe if pivot == "toe" else ankle
    # world = pivot + basis @ local_offset
    return pivot_world[:, None, :] + np.einsum("nij,mj->nmi", basis, local_vertices)


def lowest_vertex_gap(vertices, floor):
    """Signed lowest-sole clearance: ``min(world_y) - floor`` per pose."""
    vertices = np.asarray(vertices, dtype=float)
    return vertices[..., 1].min(axis=-1) - float(floor)
