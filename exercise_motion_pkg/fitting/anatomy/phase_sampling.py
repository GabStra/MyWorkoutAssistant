"""Evaluate phase polynomials and spatial derivatives on the rig clock."""
from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation


def _quat_spatial_velocity(quaternion, derivative):
    vector, scalar = quaternion[..., :3], quaternion[..., 3:]
    vector_dot, scalar_dot = derivative[..., :3], derivative[..., 3:]
    return 2 * (scalar * vector_dot - scalar_dot * vector + np.cross(vector, vector_dot))


def _rotvec_spatial_velocity(vector, derivative):
    """Apply the SO(3) left Jacobian, with Taylor limits at zero."""
    angle = np.linalg.norm(vector, axis=-1, keepdims=True)
    squared = angle**2
    small = angle < 1e-3
    safe_angle = np.where(small, 1., angle)
    first = np.where(small, .5 - squared / 24 + squared**2 / 720,
                     .5 * np.sinc(angle / (2 * np.pi))**2)
    second = np.where(small, 1/6 - squared / 120 + squared**2 / 5040,
                      (safe_angle - np.sin(safe_angle)) / safe_angle**3)
    cross = np.cross(vector, derivative)
    return derivative + first * cross + second * np.cross(vector, cross)


def sample_phase_track(track, cursors, *, wrap, count, width, with_velocity=False):
    """Sample wire pose and optionally its analytic velocity per key interval.

    The velocity contains translation derivatives followed by one XYZ spatial
    angular velocity per local quaternion, expressed in its parent frame.
    """
    if not isinstance(track, dict) or type(track.get("version")) is not int \
            or track["version"] not in (1, 2) or track.get("cyclic") is not wrap:
        raise ValueError("unsupported material phase track or loop mode")
    coefficients = np.asarray(track["coefficients"], dtype=float)
    intervals = count if wrap else count - 1
    cursors = np.asarray(cursors, dtype=float)
    if (intervals < 1 or coefficients.shape != (intervals, 4, width)
            or not np.isfinite(coefficients).all() or cursors.ndim != 1
            or not np.isfinite(cursors).all()):
        raise ValueError("invalid material phase track")
    if wrap:
        cursors = cursors % count
    elif np.any((cursors < 0) | (cursors > intervals)):
        raise ValueError("material phase sample outside nonloop clock")
    interval = np.minimum(np.floor(cursors).astype(int), intervals - 1)
    u = (cursors - interval)[:, None]
    a, b, c, d = coefficients[interval].transpose(1, 0, 2)
    result = ((a*u+b)*u+c)*u+d
    rotations = result[:, 3:].reshape(len(cursors), (width-3)//4, 4)
    norms = np.linalg.norm(rotations, axis=-1, keepdims=True)
    if not np.isfinite(result).all() or np.any(norms < 1e-8):
        raise ValueError("degenerate material phase sample")
    rotations /= norms
    if with_velocity:
        derivatives = (3*a*u + 2*b)*u+c
        quaternion_dot = derivatives[:, 3:].reshape(rotations.shape) / norms
        # The radial component of the normalization derivative cancels in
        # the vector part of qdot * conjugate(q).
        angular = _quat_spatial_velocity(rotations, quaternion_dot)
        velocity = np.column_stack((derivatives[:, :3], angular.reshape(
            len(cursors), 3 * ((width - 3) // 4))))
    if track["version"] == 2:
        slots = (width - 3) // 4
        delta = np.asarray(track["rotationDelta"], dtype=float)
        topology = track["rotationTopology"]
        if (delta.shape != (intervals, 4, slots, 3) or not np.isfinite(delta).all()
                or not isinstance(topology, list) or len(topology) != slots):
            raise ValueError("invalid compact phase rotations")
        a, b, c, d = delta[interval].transpose(1, 0, 2, 3)
        u = u[:, :, None]
        increments = ((a*u+b)*u+c)*u+d
        if not np.isfinite(increments).all():
            raise ValueError("nonfinite compact phase rotations")
        if not len(cursors):
            return (result, velocity) if with_velocity else result
        world, base_world = {}, {}
        if with_velocity:
            increment_velocity = _rotvec_spatial_velocity(increments, (3*a*u + 2*b)*u+c)
            base_velocity, world_velocity = {}, {}
        for slot, parent in topology:
            if (type(slot) is not int or type(parent) is not int or not 0 <= slot < slots
                    or slot in world or (parent != -1 and parent not in world)):
                raise ValueError("invalid compact phase rotation topology")
            residual = Rotation.from_quat(rotations[:, slot])
            base_world[slot] = residual if parent < 0 else base_world[parent] * residual
            increment = Rotation.from_rotvec(increments[:, slot])
            world[slot] = increment * base_world[slot]
            local = world[slot] if parent < 0 else world[parent].inv() * world[slot]
            rotations[:, slot] = local.as_quat()
            if with_velocity:
                body_velocity = angular[:, slot]
                base_velocity[slot] = (body_velocity if parent < 0 else
                                       base_velocity[parent] + base_world[parent].apply(body_velocity))
                world_velocity[slot] = (increment_velocity[:, slot] +
                                        increment.apply(base_velocity[slot]))
                local_velocity = (world_velocity[slot] if parent < 0 else
                                  world[parent].inv().apply(world_velocity[slot] - world_velocity[parent]))
                velocity[:, 3 + 3*slot:6 + 3*slot] = local_velocity
    return (result, velocity) if with_velocity else result
