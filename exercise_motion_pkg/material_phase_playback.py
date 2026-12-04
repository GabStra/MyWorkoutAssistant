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


def compile_phase_track(values, *, wrap, translation_delta=None):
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
    if wrap and np.any(np.sum(rotations[-1] * rotations[0], axis=-1) < 0):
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
    if wrap:
        values = np.vstack((values, values[:1]))
    spline = CubicSpline(np.arange(len(values)), values,
                         bc_type="periodic" if wrap else "clamped", extrapolate=False)
    coefficients = spline.c.transpose(1, 0, 2).copy()
    if translation_delta is not None:
        coefficients[:, :, :3] += delta
    return {"version": 1, "cyclic": wrap, "coefficients": coefficients.tolist()}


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


def sample_phase_track(track, cursors, *, wrap, count, width):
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
            return result
        world, base_world = {}, {}
        for slot, parent in topology:
            if (type(slot) is not int or type(parent) is not int or not 0 <= slot < slots
                    or slot in world or (parent != -1 and parent not in world)):
                raise ValueError("invalid compact phase rotation topology")
            residual = Rotation.from_quat(rotations[:, slot])
            base_world[slot] = residual if parent < 0 else base_world[parent] * residual
            world[slot] = Rotation.from_rotvec(increments[:, slot]) * base_world[slot]
            local = world[slot] if parent < 0 else world[parent].inv() * world[slot]
            rotations[:, slot] = local.as_quat()
    return result
