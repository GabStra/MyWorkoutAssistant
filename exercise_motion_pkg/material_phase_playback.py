"""Serialized C2 base path, before socket and material contact constraints."""

import re

import numpy as np
from scipy.interpolate import CubicSpline
from scipy.spatial.transform import Rotation


def source_binding(payload):
    source = (payload.get("sourcePoseCameraReference") or {}).get("sourcePose") or {}
    digest = source.get("sourceVideoSha256")
    keys = [[frame.get("sourceFrameIndex"), frame.get("sourceTimeSec")] for frame in payload["frames"]]
    if (not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest)
            or any(type(index) is not int or index < 0 or type(time) not in (int, float)
                   or not np.isfinite(time) for index, time in keys)
            or any(right[0] <= left[0] or right[1] <= left[1]
                   for left, right in zip(keys, keys[1:]))):
        raise ValueError("material phase requires exact hashed source and ordered exposure keys")
    return {"sourceVideoSha256": digest, "keys": keys}


def validate_source_binding(payload):
    track = payload["fixedRig"]["materialPhaseTrack"]
    if not isinstance(track, dict) or track.get("sourceBinding") != source_binding(payload):
        raise ValueError("material phase source binding mismatch")


def compile_socket_safe_periodic_body(rig, coordinates, local_rates, binding):
    """Compile a raw periodic trajectory the renderer can play without a socket clamp.

    The tool-side sampler has a safeguard, but a serialized trajectory must
    not depend on it. Refit only the neck/head keys and preserve head world
    orientation as in the fitted rig's existing sibling-socket projection.
    """
    from .controlled_motion import ANATOMY_FIT_MARGIN
    from .physical_validation import SOCKET_ALIGNMENT_MAX_LATERAL_RATIO
    from .rig_playback import _project_sampled_sibling_socket, sample_rig_coordinates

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


def validate_periodic_body_phase_keys_and_tangents(payload):
    """Prove that a submitted cubic phase keeps native keys and C1 continuity."""
    validate_source_binding(payload)
    if payload.get("scenePlacement") is not None:
        raise ValueError("submitted body phase requires an unchanged placement gauge")
    rig = payload["fixedRig"]
    phase = rig["materialPhaseTrack"]
    q = np.asarray(rig["coordinates"], dtype=float)
    if (payload.get("loop", {}).get("enabled") is not True
            or type(phase.get("version")) is not int or phase["version"] != 1
            or q.ndim != 2 or q.shape[0] != len(payload["frames"]) or not np.isfinite(q).all()
            or q.shape[1] != 3+3*len(rig["rotationJointNames"])):
        raise ValueError("invalid periodic body phase authority")
    count = len(q)
    width = 3+4*len(rig["rotationJointNames"])
    coefficients = _wire_numbers(phase.get("coefficients"), (count, 4, width),
                                 maximum=float(np.finfo(np.float32).max)/16)
    keys = sample_phase_track(phase, np.arange(count), wrap=True, count=count, width=width)
    expected = Rotation.from_rotvec(q[:, 3:].reshape(-1, 3)).as_quat()
    actual = keys[:, 3:].reshape(-1, 4)
    sign = np.where(np.sum(expected*actual, axis=1, keepdims=True) < 0., -1., 1.)
    if (not np.allclose(keys[:, :3], q[:, :3], rtol=0., atol=1e-9)
            or not np.allclose(expected, actual*sign, rtol=0., atol=1e-9)):
        raise ValueError("periodic body phase changed a native key")
    a, b, c, d = coefficients.transpose(1, 0, 2)
    if (not np.allclose(a+b+c+d, np.roll(d, -1, axis=0), rtol=0., atol=1e-9)
            or not np.allclose(3*a+2*b+c, np.roll(c, -1, axis=0), rtol=0., atol=1e-9)):
        raise ValueError("periodic body phase has a pose or velocity discontinuity")


def _wire_numbers(values, shape, *, maximum):
    """Validate JSON number types before NumPy can coerce strings or booleans."""
    data = np.asarray(values, dtype=object)
    if data.shape != shape or any(type(value) not in (int, float) for value in data.flat):
        raise ValueError("invalid rigid object phase numeric rows")
    if any(not -maximum <= value <= maximum for value in data.flat):
        raise ValueError("out-of-range rigid object phase numeric rows")
    return data.astype(float)


def validate_rigid_object_phase(payload):
    """Preflight object phase against the native wire's shape, keys and clock.

    Run at admission, not per contact query. Sampling alone does not establish
    interval endpoint identity or that the raw quaternion is valid between keys.
    """
    obj = (payload.get("equipmentConstraints") or {}).get("sharedObject") or {}
    if "materialPhaseTrack" not in obj:
        return
    track = obj["materialPhaseTrack"]
    cyclic = payload["loop"]["enabled"]
    count = len(payload["frames"])
    if (not isinstance(track, dict) or type(cyclic) is not bool
            or track.get("cyclic") is not cyclic or count < 2):
        raise ValueError("invalid rigid object phase clock")
    version = track.get("version")
    if type(version) is not int or version not in (1, 2):
        raise ValueError("unsupported rigid object phase")
    if (obj.get("geometryProvenance") != "inferred"
            or not isinstance(obj.get("inferenceBasis"), str) or not obj["inferenceBasis"].strip()):
        raise ValueError("invalid rigid object geometry provenance")
    intervals = count if cyclic else count - 1
    maximum = float(np.finfo(np.float32).max)
    coefficients = _wire_numbers(track["coefficients"], (intervals, 4, 7), maximum=maximum/16)
    delta = None
    if version == 1:
        if "rotationTopology" in track or "rotationDelta" in track:
            raise ValueError("unexpected compact rigid object rotations")
    else:
        topology = track.get("rotationTopology")
        if (topology != [[0, -1]] or any(type(value) is not int for value in topology[0])):
            raise ValueError("invalid compact rigid object topology")
        delta = _wire_numbers(track["rotationDelta"], (intervals, 4, 1, 3), maximum=maximum/16)
    binding = source_binding(payload)

    def checked_keys(keys):
        return (isinstance(keys, list) and len(keys) == count
                and all(isinstance(row, list) and len(row) == 2 and type(row[0]) is int
                        and type(row[1]) in (int, float) for row in keys)
                and keys == binding["keys"])

    contacts = obj.get("localContacts")
    if (not isinstance(contacts, dict) or len(contacts) != 2
            or not all(isinstance(name, str) and name.strip() for name in contacts)):
        raise ValueError("unsupported rigid object contact geometry")
    _wire_numbers(list(contacts.values()), (2, 3), maximum=maximum)
    if "solidGeometry" in obj:
        solid = obj["solidGeometry"]
        if (not isinstance(solid, dict) or type(solid.get("version")) is not int or solid["version"] != 1
                or solid.get("provenance") != "inferred"
                or not isinstance(solid.get("inferenceBasis"), str) or not solid["inferenceBasis"].strip()
                or not isinstance(solid.get("capsules"), list) or not solid["capsules"]):
            raise ValueError("unsupported rigid object solid geometry")
        for capsule in solid["capsules"]:
            _wire_numbers([capsule["start"], capsule["end"]], (2, 3), maximum=maximum)
            radius = _wire_numbers([capsule["radiusMeters"]], (1,), maximum=maximum)
            if radius.astype(np.float32)[0] <= 0:
                raise ValueError("unsupported rigid object solid radius")
    grasp = obj.get("inferredGrasp")
    if grasp is not None:
        if (not isinstance(grasp, dict) or type(grasp.get("version")) is not int or grasp["version"] != 1
                or grasp.get("provenance") != "inferred" or grasp.get("measuredFingerContacts") is not False
                or grasp.get("orientationModel") != "arm_bend_plane_v1"
                or not checked_keys(grasp["sourceClock"])
                or not isinstance(grasp.get("sourceBinding"), dict)
                or not isinstance(payload.get("sourceObjectBinding"), dict)
                or grasp["sourceBinding"] != obj.get("sourceBinding")
                or any(grasp["sourceBinding"].get(name) != payload["sourceObjectBinding"].get(name)
                       or not re.fullmatch(r"[a-f0-9]{64}", grasp["sourceBinding"].get(name) or "")
                       for name in ("sourceVideoSha256", "candidateSha256", "clockSha256"))):
            raise ValueError("rigid object grasp exposure binding mismatch")
    if "sourceBinding" in track:
        object_binding = track["sourceBinding"]
        if (not isinstance(object_binding, dict) or object_binding != binding
                or not checked_keys(object_binding.get("keys"))):
            raise ValueError("rigid object phase exposure binding mismatch")

    keys = obj["poses"]
    xyz = _wire_numbers([key["translation"] for key in keys], (count, 3), maximum=maximum)
    q = _wire_numbers([key["quaternionXYZW"] for key in keys], (count, 4), maximum=maximum)
    if np.any(abs(np.linalg.norm(q, axis=1)-1) > 1e-6):
        raise ValueError("invalid rigid object pose quaternion")
    for i, rows in enumerate(coefficients):
        a, b, c, d = rows[:, 3:]
        derivative_bound = np.sum(3*abs(a)+2*abs(b)+abs(c))
        stack = [(0., 1., 0)]
        while stack:
            left, right, depth = stack.pop()
            u = (left+right)/2
            norm = np.linalg.norm(((a*u+b)*u+c)*u+d)
            if norm < 1e-8:
                raise ValueError("degenerate rigid object phase rotation")
            if norm - (right-left)*derivative_bound/2 >= 1e-8:
                continue
            if depth >= 16:
                raise ValueError("cannot bound rigid object phase rotation away from zero")
            stack.extend(((left, u, depth+1), (u, right, depth+1)))
        interval = {"version": version, "cyclic": False, "coefficients": [rows]}
        if delta is not None:
            interval.update(rotationTopology=topology, rotationDelta=delta[i:i+1])
        endpoints = sample_phase_track(interval, [0., 1.], wrap=False, count=2, width=7)
        expected = [i, (i+1) % count]
        sign = np.where(np.sum(endpoints[:, 3:]*q[expected], axis=1) < 0, -1, 1)
        if (np.max(abs(endpoints[:, :3]-xyz[expected])) > 1e-6
                or np.max(abs(endpoints[:, 3:]-sign[:, None]*q[expected])) > 1e-6):
            raise ValueError("rigid object phase does not reproduce its pose keys")


def compile_phase_track(values, *, wrap, translation_delta=None, allow_quaternion_winding=False):
    """Compile XYZ plus XYZW channels in elapsed runtime-frame units.

    The nonloop domain ends at the final observed key. A cycle has a separate
    last-to-first interval. Quaternion channels are normalized after sampling.
    """
    values = np.asarray(values, dtype=float).copy()
    count, width = values.shape
    if count < 2 or width < 7 or (width - 3) % 4 or not np.isfinite(values).all():
        raise ValueError("invalid material phase control values")
    rotations = values[:, 3:].reshape(count, -1, 4)
    for row in range(1, count):
        rotations[row] *= np.where(
            np.sum(rotations[row - 1] * rotations[row], axis=-1, keepdims=True) < 0,
            -1., 1.)
    winding = np.sum(rotations[-1] * rotations[0], axis=-1) < 0 if wrap else None
    has_winding = wrap and np.any(winding)
    if has_winding and not allow_quaternion_winding:
        raise ValueError("material phase rotation cannot close in one quaternion chart")
    if translation_delta is not None:
        # Remove the sampled compact displacement before fitting the base.
        # Add back its original polynomial, not a second spline through its
        # sampled values. Rotation channels still use the quaternion chart.
        delta = np.asarray(translation_delta, dtype=float)
        if delta.shape != (count if wrap else count - 1, 4, 3) or not np.isfinite(delta).all():
            raise ValueError("invalid compact translation displacement")
        key_delta = delta[:, 3]
        if not wrap:
            key_delta = np.vstack((key_delta, delta[-1].sum(axis=0)))
        values[:, :3] -= key_delta
    if has_winding:
        # A physically cyclic rotation may lift to an antiperiodic quaternion.
        # Spline on the double cover and retain a single physical revolution.
        signs = np.r_[np.ones(3), np.repeat(np.where(winding, -1., 1.), 4)]
        values = np.vstack((values, values * signs, values[:1]))
    elif wrap:
        values = np.vstack((values, values[:1]))
    spline = CubicSpline(np.arange(len(values)), values,
                         bc_type="periodic" if wrap else "clamped", extrapolate=False)
    coefficients = spline.c.transpose(1, 0, 2)[:count if wrap else count - 1].copy()
    if translation_delta is not None:
        coefficients[:, :, :3] += delta
    return {"version": 1, "cyclic": wrap, "coefficients": coefficients.tolist()}


def compile_periodic_object_phase(poses, rates, binding):
    """Preserve rigid SE(3) keys with independent world-space rate offsets."""
    values = np.asarray([pose["translation"] + pose["quaternionXYZW"] for pose in poses])
    rates = np.asarray(rates, dtype=float)
    if rates.shape != (len(values), 6) or not np.isfinite(rates).all():
        raise ValueError("invalid rigid object phase rates")
    track = compile_phase_track(values, wrap=True, allow_quaternion_winding=True)
    _apply_periodic_rate_offsets(track, rates)
    return {**track, "sourceBinding": binding}


def _apply_periodic_rate_offsets(track, rates):
    if np.any(rates):
        coeff = np.asarray(track["coefficients"])
        signed = coeff[:, 3, 3:].reshape(-1, 4)
        spin = rates[:, 3:].reshape(-1, 3)
        tangent = .5 * np.column_stack((
            spin * signed[:, 3:] + np.cross(spin, signed[:, :3]),
            -np.sum(spin * signed[:, :3], axis=1))).reshape(len(rates), -1)
        shift = np.column_stack((rates[:, :3], tangent))
        following = np.roll(shift, -1, axis=0)
        closing = coeff[-1, :, 3:].sum(axis=0).reshape(-1, 4)
        opening = coeff[0, 3, 3:].reshape(-1, 4)
        following[-1, 3:] *= np.repeat(np.where(np.sum(closing * opening, axis=1) < 0, -1., 1.), 4)
        coeff[:, 0] += shift + following
        coeff[:, 1] -= 2. * shift + following
        coeff[:, 2] += shift
        track["coefficients"] = coeff.tolist()


def compile_periodic_body_phase(coordinates, local_rates, binding):
    """Build a C1 body phase with fixed pose keys and per-key local rates.

    Rate additions are expressed in the parent-space rotation chart and in
    runtime-frame units. The same rate joins the two neighboring cubics;
    unlike a per-interval correction this cannot introduce a velocity jump.
    """
    q, rates = np.asarray(coordinates, dtype=float), np.asarray(local_rates, dtype=float)
    if (q.ndim != 2 or q.shape != rates.shape or q.shape[1] < 6
            or (q.shape[1]-3) % 3 or not np.isfinite(q).all() or not np.isfinite(rates).all()):
        raise ValueError("invalid body phase coordinates or local rates")
    quaternions = Rotation.from_rotvec(q[:, 3:].reshape(-1, 3)).as_quat()
    keyed_pose = np.column_stack((q[:, :3], quaternions.reshape(len(q), -1)))
    track = compile_phase_track(keyed_pose, wrap=True)
    _apply_periodic_rate_offsets(track, rates)
    return {**track, "sourceBinding": binding}


def periodic_body_phase_rate_offsets(track, coordinates):
    """Recover parent-space rate additions from a phase authored on these keys."""
    q = np.asarray(coordinates, dtype=float)
    if track.get("version") != 1 or track.get("cyclic") is not True:
        raise ValueError("body phase rate offsets require a cyclic v1 track")
    base = compile_periodic_body_phase(q, np.zeros_like(q), track["sourceBinding"])
    actual, nominal = (np.asarray(item["coefficients"], dtype=float) for item in (track, base))
    if (actual.shape != nominal.shape or not np.isfinite(actual).all()
            or not np.allclose(actual[:, 3], nominal[:, 3], atol=1e-10, rtol=0.)):
        raise ValueError("body phase does not represent the supplied signed keys")
    delta = actual[:, 2] - nominal[:, 2]
    quat = actual[:, 3, 3:].reshape(-1, 4)
    tangent = delta[:, 3:].reshape(-1, 4)
    spin = _quat_spatial_velocity(quat, tangent)
    return np.column_stack((delta[:, :3], spin.reshape(len(q), -1)))


def compact_translation_coefficients(basis, clock, controls):
    """Restrict the original source-time basis to unit runtime intervals.

    All compact knots must be exposure boundaries, including the independent
    closure boundary for a cyclic path. Horner coefficients are exact under
    the piecewise-affine source-time map, even with irregular exposures.
    """
    clock = np.asarray(clock, dtype=float)
    if (clock.ndim != 1 or len(clock) < 2 or not np.isfinite(clock).all()
            or np.any(np.diff(clock) <= 0.) or not np.isin(basis.x, clock).all()
            or clock[0] != basis.x[0] or clock[-1] != basis.x[-1]):
        raise ValueError("compact phase knots must align with exposure boundaries")
    starts = clock[:-1]
    duration = np.diff(clock)[:, None]
    return np.stack([(basis(starts, degree) @ controls) * duration**degree / factorial
                     for degree, factorial in ((3, 6), (2, 2), (1, 1), (0, 1))], axis=1)


def compile_compact_rotation_track(values, *, wrap, translation_delta, rotation_delta, topology):
    """Keep source-clock world increments separate from the fitted base orientation."""
    values = np.asarray(values, dtype=float).copy()
    if not np.any(rotation_delta):
        return compile_phase_track(values, wrap=wrap, translation_delta=translation_delta)
    count = len(values)
    delta_keys = rotation_delta[:, 3]
    if not wrap:
        delta_keys = np.concatenate((delta_keys, rotation_delta[-1:].sum(axis=1)))
    base = values[:, 3:].reshape(count, -1, 4)
    world, base_world = {}, {}
    for slot, parent in topology:
        local = Rotation.from_quat(base[:, slot])
        world[slot] = local if parent < 0 else world[parent] * local
        base_world[slot] = Rotation.from_rotvec(-delta_keys[:, slot]) * world[slot]
        residual = base_world[slot] if parent < 0 else base_world[parent].inv() * base_world[slot]
        base[:, slot] = residual.as_quat()
    return {
        **compile_phase_track(values, wrap=wrap, translation_delta=translation_delta),
        "version": 2,
        "rotationTopology": topology,
        "rotationDelta": rotation_delta.tolist(),
    }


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
