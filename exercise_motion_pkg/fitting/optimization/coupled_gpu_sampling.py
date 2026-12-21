"""GPU-resident contact-aware playback sampling for solver probes (opt-in, float64).

Reproduces ``coupled_trajectory_initialization._sample_playback_domain`` for the payload class the
split-squat dense Jacobian exercises: hermite-v2 pose interpolation, the sibling-socket clamp, forward
kinematics, ``materialFrames`` side axes and the native-contact stage for stationary and height-only
(non-rolling) episodes, including the signed raw reach diagnostics and the sub-tolerance reach-excess
rotation repair. Anything outside that class (rolling intervals, protected support joints, phase tracks,
mirrored-leg coupling, projection modes other than key-preserving, invalid reach, any CPU ``ValueError``
condition) marks the *probe* unsupported so the caller samples that complete probe on the reference
path. Nothing here is cached across poses: only immutable topology, grid indices and reference
material axes live in ``SamplerStatic``.

CPU side, per probe, ``build_plan`` extracts the compact probe-dependent arrays from the refreshed
payload (key coordinates, contact track directions/axes, per-frame episode data) in the pool workers.
"""
from __future__ import annotations

import numpy as np

REACH_LIMIT = .003  # rig_playback.PLAYBACK_CONTACT_LIMIT_METERS


class UnsupportedPayload(Exception):
    pass


# ----------------------------------------------------------------------------- CPU: plan building

def static_requirements(payload):
    """Raise ``UnsupportedPayload`` unless the payload is in the supported class."""
    from exercise_motion_pkg.rig_interpolation import INTERPOLATION

    if payload.get("interpolation") != INTERPOLATION:
        raise UnsupportedPayload("interpolation is not limited_quaternion_hermite_v2")
    for key in ("materialPhaseTrack", "supportJointTracks"):
        if key in payload:
            raise UnsupportedPayload(f"{key} present")
    if "materialFrames" not in payload:
        raise UnsupportedPayload("no materialFrames")
    if (payload.get("_canonicalExecutionForSampling") or {}).get("legs") == "mirrored":
        raise UnsupportedPayload("mirrored legs")
    tracks = payload.get("contactFootTracks")
    if not isinstance(tracks, dict) or tracks.get("version") != 2:
        raise UnsupportedPayload("contact tracks are not version 2")
    if tracks.get("projectionMode") not in (None, "key_preserving"):
        raise UnsupportedPayload("projection mode")
    names = list(payload["jointNames"])
    required = ("neck", "head", "left_collar", "right_collar")
    if not (all(n in names for n in required)
            and len({payload["parents"][names.index(n)] for n in ("neck", "left_collar", "right_collar")}) == 1):
        raise UnsupportedPayload("socket projection is not the sibling-collar form")


def build_plan(payload):
    """Probe-dependent arrays of one refreshed payload (CPU, runs in pool workers)."""
    from exercise_motion_pkg.contact_sampling import _native_episode_by_frame, _unwrapped_track_yaw
    from exercise_motion_pkg.contact_tracks import _validated_native_side_track

    static_requirements(payload)
    count = len(payload["coordinates"])
    tracks = payload["contactFootTracks"]
    plan = {"coordinates": np.asarray(payload["coordinates"], dtype=float), "sides": {}}
    signature = [count]
    for side in ("left", "right"):
        if side not in tracks:
            raise UnsupportedPayload(f"{side} track missing")
        active, directions, side_axes, anchor_ids = _validated_native_side_track(tracks[side], count, side)
        episode_by_frame = _native_episode_by_frame(tracks[side])
        mode = np.full(count, -1, dtype=np.int8)
        local = np.zeros((count, 3))
        reference = np.ones(count)
        normal = np.zeros((count, 3))
        plane = np.zeros(count)
        target = np.zeros((count, 3))
        topology = []
        for frame, episode in episode_by_frame.items():
            kind = str(episode["mode"])
            if kind == "stationary":
                mode[frame] = 0
            elif kind == "verticalOnly" and not episode.get("supportIntervalId"):
                mode[frame] = 1
            else:
                raise UnsupportedPayload("rolling or unknown contact mode")
            local[frame] = episode["materialOffsetLocalMeters"]
            reference[frame] = episode["referenceLengthMeters"]
            normal[frame] = episode["surfaceNormal"]
            plane[frame] = episode["planeOffsetMeters"]
            target[frame] = episode["targetWorld"]
            topology.append((frame, int(episode["startFrame"]), int(episode["endFrame"]), kind,
                             str(episode.get("regionRole"))))
        yaw = _unwrapped_track_yaw(directions, wrap=True)
        pitch = np.arctan2(directions[:, 1], np.linalg.norm(directions[:, [0, 2]], axis=1))
        plan["sides"][side] = dict(
            active=active, yaw=yaw, pitch=pitch, side_axes=side_axes, mode=mode, local=local,
            reference=reference, normal=normal, plane=plane, target=target,
            episode_by_frame=episode_by_frame, anchor_ids=anchor_ids)
        signature.append((side, active.tobytes(), tuple(anchor_ids), tuple(topology)))
    plan["signature"] = tuple(signature)
    return plan


# ----------------------------------------------------------------------------- immutable data

class SamplerStatic:
    """Topology, bone data and reference material axes shared by every probe of a problem."""

    def __init__(self, torch, device, center_payload, center_plan, cursors):
        from exercise_motion_pkg.contact_sampling import _native_interval_contact_mask
        from exercise_motion_pkg.material_axes import validate_material_frames

        self.torch, self.device = torch, device
        rig = center_payload
        self.names = list(rig["jointNames"])
        self.parents = [int(p) for p in rig["parents"]]
        self.order = [int(j) for j in rig["order"]]
        self.slots = {self.names.index(n): i for i, n in enumerate(rig["rotationJointNames"])}
        self.count = len(rig["coordinates"])
        self.joint_count = len(self.names)
        offsets = np.asarray(rig["offsets"], dtype=float)
        self.offsets = torch.as_tensor(offsets, device=device)
        self.signature = center_plan["signature"]
        self.sides = {}
        index = {n: i for i, n in enumerate(self.names)}
        for side in ("left", "right"):
            ids = {part: index[f"{side}_{part}"] for part in ("hip", "knee", "ankle", "foot")}
            plan = center_plan["sides"][side]
            first = np.arange(self.count)
            last = (first + 1) % self.count
            same = _native_interval_contact_mask(
                plan["active"][first], plan["active"][last], first, last,
                plan["episode_by_frame"], plan["anchor_ids"])
            self.sides[side] = dict(
                ids=ids, active=torch.as_tensor(plan["active"], device=device),
                same=torch.as_tensor(same, device=device),
                bone=float(np.linalg.norm(offsets[ids["foot"]])),
                thigh=float(np.linalg.norm(offsets[ids["knee"]])),
                shin=float(np.linalg.norm(offsets[ids["ankle"]])))
        # Reference side axes in the local foot frame (pure function of the binding and the cursors).
        self._rig, self._binding = rig, validate_material_frames(rig)
        self._local_cache = {}
        self.reference_local = self.local_for(cursors)
        self.neck = {n: index[n] for n in ("neck", "head", "left_collar", "right_collar")}
        from exercise_motion_pkg.kinematic_policy import ANATOMY_FIT_MARGIN
        from exercise_motion_pkg.anatomy_constraints import SOCKET_ALIGNMENT_MAX_LATERAL_RATIO
        self.socket_limit = SOCKET_ALIGNMENT_MAX_LATERAL_RATIO - ANATOMY_FIT_MARGIN

    def local_for(self, cursors):
        key = np.asarray(cursors, dtype=float).tobytes()
        cached = self._local_cache.get(key)
        if cached is None:
            if len(self._local_cache) > 16:
                self._local_cache.clear()
            cached = self._local_cache[key] = self._reference_local_axes(self._rig, self._binding, cursors)
        return cached

    def _reference_local_axes(self, rig, binding, cursors):
        from exercise_motion_pkg.material_axes import _world_rotations_subset, calibrated_reference_bone_sides
        from exercise_motion_pkg.rig_interpolation import INTERPOLATION, hermite_samples
        from exercise_motion_pkg.rig_coordinates import sample_rig_coordinates

        torch, device = self.torch, self.device
        reference = np.asarray(binding["referenceCoordinates"], dtype=float)
        positions = np.mod(np.asarray(cursors, dtype=float), len(reference))
        first = np.floor(positions).astype(int)
        last = (first + 1) % len(reference)
        alpha = positions - first
        foot_joints = [self.names.index(f"{key.split('_')[0]}_foot") for key in binding["referenceBoneSides"]]
        reference_rig = {**rig, "coordinates": reference}
        reference_rig.pop("materialPhaseTrack", None)
        ref = sample_rig_coordinates(reference_rig, positions, wrap=True)
        reference_world = _world_rotations_subset(rig, ref, foot_joints)
        result = {}
        for key, source in calibrated_reference_bone_sides(rig, binding).items():
            side = key.split("_")[0]
            foot = self.names.index(f"{side}_foot")
            sampled = hermite_samples(np.asarray(source, dtype=float), first, last, alpha, wrap=True,
                                      smooth_limiter=rig.get("interpolation") == INTERPOLATION)
            local = np.einsum("fji,fj->fi", reference_world[foot], sampled)
            for episode in binding.get("stationaryLocalBindings", {}).get(key, []):
                active = np.zeros(len(reference), dtype=bool)
                active[episode["activeFrames"]] = True
                in_episode = (positions >= episode["startFrame"]) & (positions <= episode["endFrame"])
                if episode["startFrame"] == 0 and episode["endFrame"] == len(reference) - 1:
                    in_episode |= (positions >= episode["endFrame"]) & (positions < len(reference))
                eligible = in_episode & active[first] & (active[last] | (alpha == 0.))
                local[eligible] = episode["localSideAxis"]
            result[side] = torch.as_tensor(local, device=device)
        return result


# ----------------------------------------------------------------------------- torch kernels

def _rot_to_quat(t, v):
    angle = torch_norm(t, v)
    a2 = angle * angle
    small = angle <= 1e-3
    scale = t.where(small, .5 - a2 / 48. + a2 * a2 / 3840.,
                    t.sin(.5 * angle) / t.where(small, t.ones_like(angle), angle))
    return t.cat((scale * v, t.cos(.5 * angle)), dim=-1)


def torch_norm(t, v):
    return t.linalg.norm(v, dim=-1, keepdim=True)


def _quat_to_rotvec(t, q):
    q = t.where(q[..., 3:4] < 0., -q, q)
    xyz, w = q[..., :3], q[..., 3:4]
    angle = 2. * t.atan2(torch_norm(t, xyz), w)
    a2 = angle * angle
    small = angle <= 1e-3
    scale = t.where(small, 2. + a2 / 12. + 7. * a2 * a2 / 2880.,
                    angle / t.where(small, t.ones_like(angle), t.sin(.5 * angle)))
    return xyz * scale


def _quat_to_matrix(t, q):
    x, y, z, w = q[..., 0], q[..., 1], q[..., 2], q[..., 3]
    x2, y2, z2, w2 = x * x, y * y, z * z, w * w
    rows = ((x2 - y2 - z2 + w2, 2 * (x * y - z * w), 2 * (x * z + y * w)),
            (2 * (x * y + z * w), -x2 + y2 - z2 + w2, 2 * (y * z - x * w)),
            (2 * (x * z - y * w), 2 * (y * z + x * w), -x2 - y2 + z2 + w2))
    return t.stack([t.stack(r, dim=-1) for r in rows], dim=-2)


def _matrix_to_quat(t, m):
    m00, m11, m22 = m[..., 0, 0], m[..., 1, 1], m[..., 2, 2]
    trace = m00 + m11 + m22
    decision = t.stack((m00, m11, m22, trace), dim=-1)
    choice = decision.argmax(dim=-1)
    candidates = []
    for i in range(3):
        j, k = (i + 1) % 3, (i + 2) % 3
        q = [None] * 4
        q[i] = 1 - decision[..., 3] + 2 * m[..., i, i]
        q[j] = m[..., j, i] + m[..., i, j]
        q[k] = m[..., k, i] + m[..., i, k]
        q[3] = m[..., k, j] - m[..., j, k]
        candidates.append(t.stack(q, dim=-1))
    candidates.append(t.stack((m[..., 2, 1] - m[..., 1, 2], m[..., 0, 2] - m[..., 2, 0],
                               m[..., 1, 0] - m[..., 0, 1], 1 + trace), dim=-1))
    stacked = t.stack(candidates, dim=-2)
    chosen = t.gather(stacked, -2, choice[..., None, None].expand(*choice.shape, 1, 4))[..., 0, :]
    return chosen / torch_norm(t, chosen)


def _rotation_matrix(t, rotvec):
    return _quat_to_matrix(t, _rot_to_quat(t, rotvec))


def _unit(t, v, eps):
    return v / t.clamp(torch_norm(t, v), min=eps)


def _tangents(t, values, quaternion):
    previous, following = t.roll(values, 1, dims=1), t.roll(values, -1, dims=1)
    if quaternion:
        previous = previous * t.where((previous * values).sum(-1, keepdim=True) < 0., -1., 1.)
        following = following * t.where((following * values).sum(-1, keepdim=True) < 0., -1., 1.)
    incoming, outgoing = values - previous, following - values
    if quaternion:
        incoming = incoming - values * (incoming * values).sum(-1, keepdim=True)
        outgoing = outgoing - values * (outgoing * values).sum(-1, keepdim=True)
    tangent = (incoming + outgoing) * .5
    n_in, n_out = torch_norm(t, incoming), torch_norm(t, outgoing)
    limit = 2. * t.minimum(n_in, n_out)
    tangent = tangent * t.clamp(limit / t.clamp(torch_norm(t, tangent), min=1e-12), max=1.)
    alignment = (incoming * outgoing).sum(-1, keepdim=True)
    alignment = t.clamp(alignment, min=0.) / t.clamp(n_in * n_out, min=1e-12)
    return tangent * t.clamp(alignment, max=1.)


def _hermite(t, values, probe, first, last, alpha, quaternion=False):
    """values [B, N, ...]; per-query probe/first/last/alpha; wrap tangents (cyclic rig)."""
    tangents = _tangents(t, values, quaternion)
    a, b, ma, mb = values[probe, first], values[probe, last], tangents[probe, first], tangents[probe, last]
    if quaternion:
        sign = t.where((a * b).sum(-1, keepdim=True) < 0., -1., 1.)
        b, mb = b * sign, mb * sign
    tt = alpha.reshape((-1,) + (1,) * (a.dim() - 1))
    result = ((2 * tt**3 - 3 * tt**2 + 1) * a + (tt**3 - 2 * tt**2 + tt) * ma
              + (-2 * tt**3 + 3 * tt**2) * b + (tt**3 - tt**2) * mb)
    if quaternion:
        result = result / t.clamp(torch_norm(t, result), min=1e-12)
    return result


def _hermite_series(t, series, probe, first, last, alpha):
    """Non-wrapping tangents of an already unwrapped series [B, L, 1] (yaw)."""
    previous, following = series.clone(), series.clone()
    previous[:, 1:], following[:, :-1] = series[:, :-1], series[:, 1:]
    incoming, outgoing = series - previous, following - series
    tangent = (incoming + outgoing) * .5
    n_in, n_out = torch_norm(t, incoming), torch_norm(t, outgoing)
    tangent = tangent * t.clamp(2. * t.minimum(n_in, n_out) / t.clamp(torch_norm(t, tangent), min=1e-12), max=1.)
    alignment = t.clamp((incoming * outgoing).sum(-1, keepdim=True), min=0.) / t.clamp(n_in * n_out, min=1e-12)
    tangents = tangent * t.clamp(alignment, max=1.)
    a, b, ma, mb = series[probe, first], series[probe, last], tangents[probe, first], tangents[probe, last]
    tt = alpha.reshape(-1, 1)
    return ((2 * tt**3 - 3 * tt**2 + 1) * a + (tt**3 - 2 * tt**2 + tt) * ma
            + (-2 * tt**3 + 3 * tt**2) * b + (tt**3 - tt**2) * mb)


def _rodrigues(t, v, axis, angle):
    c, s = t.cos(angle)[:, None], t.sin(angle)[:, None]
    return v * c + t.linalg.cross(axis, v, dim=-1) * s + axis * (axis * v).sum(-1, keepdim=True) * (1. - c)


def _align_vectors(t, first, last):
    first = first / t.clamp(torch_norm(t, first), min=1e-12)
    last = last / t.clamp(torch_norm(t, last), min=1e-12)
    cross = t.linalg.cross(first, last, dim=-1)
    sine = t.linalg.norm(cross, dim=-1)
    cosine = t.clamp((first * last).sum(-1), -1., 1.)
    axis = cross / t.clamp(sine[:, None], min=1e-12)
    return axis * t.atan2(sine, cosine)[:, None]


def _solve_knee(t, hip, knee, ankle, target, thigh, shin):
    """Batched ``contact_interpolation._solve_knee``; returns (knee, ok, reachable, distance)."""
    reach = target - hip
    distance = t.linalg.norm(reach, dim=-1)
    low, high = abs(thigh - shin), thigh + shin
    reachable = (distance > 1e-9) & (distance >= low - 1e-8) & (distance <= high + 1e-8)
    safe = t.clamp(distance, min=1e-12)
    axis = reach / safe[:, None]
    along = (thigh ** 2 - shin ** 2 + distance ** 2) / (2. * safe)
    height_squared = thigh ** 2 - along ** 2
    source_axes = ankle - hip
    source_len = t.linalg.norm(source_axes, dim=-1)
    source_axes = source_axes / t.clamp(source_len[:, None], min=1e-12)
    raw_thigh = knee - hip
    poles = raw_thigh - source_axes * (raw_thigh * source_axes).sum(-1, keepdim=True)
    pole_len = t.linalg.norm(poles, dim=-1)
    pole_defined = (source_len > 1e-9) & (pole_len > 1e-9)
    unchanged = t.linalg.norm(target - ankle, dim=-1) <= 1e-9
    poles = poles / t.clamp(pole_len[:, None], min=1e-12)
    # foot_kinematics._transport_knee_poles
    su = (ankle - hip) / t.clamp(t.linalg.norm(ankle - hip, dim=-1, keepdim=True), min=1e-10)
    tu = reach / t.clamp(t.linalg.norm(reach, dim=-1, keepdim=True), min=1e-10)
    cross = t.linalg.cross(su, tu, dim=-1)
    sine = t.linalg.norm(cross, dim=-1, keepdim=True)
    cosine = t.clamp((su * tu).sum(-1, keepdim=True), -1., 1.)
    raxis = cross / t.clamp(sine, min=1e-10)
    rotated = (poles * cosine + t.linalg.cross(raxis, poles, dim=-1) * sine
               + raxis * (raxis * poles).sum(-1, keepdim=True) * (1 - cosine))
    transported = t.where(sine > 1e-8, rotated, poles)
    bend = transported - axis * (transported * axis).sum(-1, keepdim=True)
    bend_len = t.linalg.norm(bend, dim=-1)
    bend = bend / t.clamp(bend_len[:, None], min=1e-12)
    solved = hip + axis * along[:, None] + bend * t.sqrt(t.clamp(height_squared, min=0.))[:, None]
    degenerate = unchanged & (~pole_defined | (bend_len <= 1e-9))
    out = t.where(degenerate[:, None], knee, solved)
    ok = (reachable & (height_squared >= -1e-8) & ~(~pole_defined & ~unchanged)
          & ~((bend_len <= 1e-9) & ~unchanged))
    return out, ok, reachable, distance, low, high


def sample_probes(static, plans, queries):
    """Sample every (probe, grid-sample) query on the device.

    ``queries``: dict with int arrays ``probe`` and ``sample`` and float array ``cursor``. Returns a dict of
    device tensors (points [Q, J, 3], axes {side: [Q, 3]}, reach margins [Q, 2, 2], reach active
    [Q, 2]) and ``probe_ok`` [B] (False: route the complete probe to the reference sampler).
    """
    t, device = static.torch, static.device
    B = len(plans)
    probe = t.as_tensor(queries["probe"], device=device, dtype=t.long)
    cursors = t.as_tensor(queries["cursor"], device=device)
    reference_local = queries.get("local") or static.local_for(queries["cursor"])
    Q, N = len(cursors), static.count
    fail = t.zeros(B, dtype=t.bool, device=device)

    def mark(mask):
        if bool(mask.any()):
            fail.index_fill_(0, probe[mask], True)

    normalized = t.remainder(cursors, N)
    first = t.floor(normalized).long()
    last = (first + 1) % N
    alpha = normalized - first
    exact_key = (normalized - t.round(normalized)).abs() <= 1e-12

    # --- pose interpolation (hermite v2), roots + quaternions
    coords = t.as_tensor(np.stack([p["coordinates"] for p in plans]), device=device)
    roots = _hermite(t, coords[..., :3], probe, first, last, alpha)
    quats = _rot_to_quat(t, coords[..., 3:].reshape(B, N, -1, 3))
    interp = _hermite(t, quats, probe, first, last, alpha, quaternion=True)
    rotvecs = _quat_to_rotvec(t, interp)  # [Q, S, 3]
    slot_count = rotvecs.shape[1]

    # --- sibling-socket clamp
    rotvecs = _project_socket(t, static, rotvecs, slot_count)
    matrices = _quat_to_matrix(t, _rot_to_quat(t, rotvecs))  # local matrices [Q, S, 3, 3]

    # --- forward kinematics
    identity = t.eye(3, dtype=t.float64, device=device).expand(Q, 3, 3)
    world = {}
    points = t.empty(Q, static.joint_count, 3, dtype=t.float64, device=device)
    for joint in static.order:
        parent = static.parents[joint]
        local = matrices[:, static.slots[joint]] if joint in static.slots else identity
        world[joint] = local if parent < 0 else world[parent] @ local
        if parent < 0:
            points[:, joint] = roots
        else:
            points[:, joint] = points[:, parent] + t.einsum("fij,j->fi", world[joint], static.offsets[joint])

    # --- material side axes (reference axes transported by the current foot rotation)
    original_axes = {}
    for side, spec in static.sides.items():
        foot = spec["ids"]["foot"]
        local = reference_local[side]
        axis = t.einsum("fij,fj->fi", world[foot], local)
        forward = t.einsum("fij,j->fi", world[foot], static.offsets[foot])
        forward = forward / t.clamp(t.linalg.norm(forward, dim=1, keepdim=True), min=1e-12)
        axis = axis - forward * (axis * forward).sum(1, keepdim=True)
        length = t.linalg.norm(axis, dim=1, keepdim=True)
        mark((length[:, 0] < 1e-8))
        original_axes[side] = axis / length
    sampled = points.clone()
    side_axes = {s: a.clone() for s, a in original_axes.items()}
    reach = t.zeros(Q, 2, 2, dtype=t.float64, device=device)
    reach_active = t.zeros(Q, 2, dtype=t.bool, device=device)

    smooth = alpha * alpha * (3. - 2. * alpha)
    bump = 16. * alpha ** 2 * (1. - alpha) ** 2
    for side_index, side in enumerate(("left", "right")):
        spec = static.sides[side]
        ids = spec["ids"]
        sp = [p["sides"][side] for p in plans]
        yaw = t.as_tensor(np.stack([s["yaw"] for s in sp]), device=device)[..., None]
        pitch = t.as_tensor(np.stack([s["pitch"] for s in sp]), device=device)[..., None]
        axes_track = t.as_tensor(np.stack([s["side_axes"] for s in sp]), device=device)
        yaw_first, yaw_last = first + N, last + N + (last <= first).long() * N
        s_yaw = _hermite_series(t, yaw, probe, yaw_first, yaw_last, alpha)[:, 0]
        s_pitch = _hermite(t, pitch, probe, first, last, alpha)[:, 0]
        direction = t.stack((t.cos(s_pitch) * t.sin(s_yaw), t.sin(s_pitch), t.cos(s_pitch) * t.cos(s_yaw)), dim=1)
        axes = _hermite(t, axes_track, probe, first, last, alpha)
        axes = axes - direction * (axes * direction).sum(1, keepdim=True)
        axis_length = t.linalg.norm(axes, dim=1)
        start_active, end_active = spec["active"][first], spec["active"][last]
        mark((axis_length <= 1e-9) & (start_active | end_active))
        axes = axes / t.clamp(axis_length[:, None], min=1e-12)
        weight = t.where(start_active & end_active, 1., t.where(start_active, 1. - smooth,
                                                                  t.where(end_active, smooth, 0.)))
        same = spec["same"][first]
        weight = t.where(start_active & end_active & ~same, 0., weight)
        weight = t.where(exact_key, weight, weight * bump)
        legacy = (weight > 0.) & ~exact_key
        if not bool(legacy.any()):
            continue
        frame = t.where(start_active, first, last)
        mode = t.as_tensor(np.stack([s["mode"] for s in sp]), device=device)[probe, frame]
        mark(legacy & (mode < 0))
        local_ep = t.as_tensor(np.stack([s["local"] for s in sp]), device=device)[probe, frame]
        ref_len = t.as_tensor(np.stack([s["reference"] for s in sp]), device=device)[probe, frame]
        normal = t.as_tensor(np.stack([s["normal"] for s in sp]), device=device)[probe, frame]
        plane = t.as_tensor(np.stack([s["plane"] for s in sp]), device=device)[probe, frame]
        target_world = t.as_tensor(np.stack([s["target"] for s in sp]), device=device)[probe, frame]

        raw_ankle, raw_foot = sampled[:, ids["ankle"]], sampled[:, ids["foot"]]
        hip, knee = sampled[:, ids["hip"]], sampled[:, ids["knee"]]
        raw_bone = raw_foot - raw_ankle
        w = weight[:, None]

        def dot(a, b):
            return (a * b).sum(-1, keepdim=True)

        def unit(v):
            length = t.sqrt(dot(v, v))
            return v / t.clamp(length, min=1e-100), length[:, 0]

        raw_forward, raw_length = unit(raw_bone)
        blended_forward, forward_length = unit((1. - w) * raw_forward + w * direction)
        raw_lateral, lateral_length = unit(original_axes[side] - raw_forward * dot(original_axes[side], raw_forward))
        blended = (1. - w) * raw_lateral + w * axes
        blended_lateral, blended_length = unit(blended - blended_forward * dot(blended, blended_forward))
        mark(legacy & ((raw_length <= 1e-10) | (forward_length <= 1e-10)
                       | (lateral_length <= 1e-10) | (blended_length <= 1e-10)))
        blended_up = t.linalg.cross(blended_lateral, blended_forward, dim=-1)
        side_axes[side] = t.where(legacy[:, None], blended_lateral, side_axes[side])

        offset = ((blended_forward * local_ep[:, :1] + blended_lateral * local_ep[:, 1:2]
                   + blended_up * local_ep[:, 2:]) * (spec["bone"] / ref_len)[:, None])
        material_point = raw_ankle + offset
        vertical = material_point + (plane - (normal * material_point).sum(-1))[:, None] * normal
        target = t.where((mode == 1)[:, None], vertical, target_world)
        target = material_point + w * (target - material_point)
        new_ankle = target - offset
        new_foot = new_ankle + blended_forward * spec["bone"]
        pivot = target

        distance = t.linalg.norm(new_ankle - hip, dim=-1)
        lower = distance - max(abs(spec["thigh"] - spec["shin"]), 1e-9)
        upper = spec["thigh"] + spec["shin"] - distance
        reach[:, side_index, 0] = t.where(legacy, lower, reach[:, side_index, 0])
        reach[:, side_index, 1] = t.where(legacy, upper, reach[:, side_index, 1])
        reach_active[:, side_index] = reach_active[:, side_index] | legacy

        solved, ok, reachable, dist, low, high = _solve_knee(t, hip, knee, raw_ankle, new_ankle, spec["thigh"], spec["shin"])
        group_unreachable = t.zeros(B, dtype=t.bool, device=device)
        group_unreachable.index_fill_(0, probe[legacy & ~reachable], True)
        needs_repair = group_unreachable[probe] & legacy
        out_ankle, out_foot, out_axis, out_knee = new_ankle, new_foot, side_axes[side], solved
        if bool(needs_repair.any()):
            lower_deficit = low - dist
            upper_excess = dist - high
            bad_group = t.zeros(B, dtype=t.bool, device=device)
            in_group = group_unreachable[probe] & legacy
            bad_group.index_fill_(0, probe[in_group & (lower_deficit > 1e-8)], True)
            bad_group.index_fill_(0, probe[in_group & ~t.isfinite(upper_excess)], True)
            bad_group.index_fill_(0, probe[in_group & (upper_excess > REACH_LIMIT + 1e-12)], True)
            radius = new_ankle - pivot
            radius_length = t.linalg.norm(radius, dim=-1)
            arm = hip - pivot
            arm_length = t.linalg.norm(arm, dim=-1)
            bad_group.index_fill_(0, probe[in_group & ((radius_length <= 1e-9) | (arm_length <= 1e-9))], True)
            target_reach = high * (1. - 1e-9)
            rl, al = t.clamp(radius_length, min=1e-300), t.clamp(arm_length, min=1e-300)
            cosine = t.clamp((rl ** 2 + al ** 2 - target_reach ** 2) / (2. * rl * al), -1., 1.)
            current = t.clamp((radius * arm).sum(-1) / (rl * al), -1., 1.)
            angle = t.where(upper_excess > 0., t.arccos(current) - t.arccos(cosine), t.zeros_like(current))
            raxis = t.linalg.cross(radius / rl[:, None], arm, dim=-1)
            raxis_len = t.linalg.norm(raxis, dim=-1)
            bad_group.index_fill_(0, probe[in_group & (angle > 0.) & (raxis_len <= 1e-12)], True)
            raxis = raxis / t.clamp(raxis_len[:, None], min=1e-12)
            projected = pivot + _rodrigues(t, radius, raxis, angle)
            projected_foot = pivot + _rodrigues(t, new_foot - pivot, raxis, angle)
            repaired_axis = _rodrigues(t, side_axes[side], raxis, angle)
            solved2, ok2, reachable2, _, _, _ = _solve_knee(t, hip, knee, raw_ankle, projected, spec["thigh"], spec["shin"])
            bad_group.index_fill_(0, probe[in_group & ~(ok2 & reachable2)], True)
            fail |= bad_group
            use = needs_repair[:, None]
            out_ankle = t.where(use, projected, out_ankle)
            out_foot = t.where(use, projected_foot, out_foot)
            out_axis = t.where(use, repaired_axis, out_axis)
            out_knee = t.where(use, solved2, out_knee)
        mark(legacy & ~needs_repair & ~ok)
        sampled[:, ids["ankle"]] = t.where(legacy[:, None], out_ankle, sampled[:, ids["ankle"]])
        sampled[:, ids["foot"]] = t.where(legacy[:, None], out_foot, sampled[:, ids["foot"]])
        sampled[:, ids["knee"]] = t.where(legacy[:, None], out_knee, sampled[:, ids["knee"]])
        side_axes[side] = t.where(legacy[:, None], out_axis, side_axes[side])
    ok_probe = ~fail
    ok_probe.index_fill_(0, probe[~t.isfinite(sampled).reshape(Q, -1).all(1)], False)
    return dict(points=sampled, axes=side_axes, reach=reach, reach_active=reach_active, probe_ok=ok_probe)


def _project_socket(t, static, rotvecs, slot_count):
    """``rig_playback._project_sampled_sibling_socket`` on [Q, S, 3] rotation vectors."""
    names = static.names
    slot_of = {names[j]: s for j, s in static.slots.items()}
    offsets = static.offsets
    if "neck" not in slot_of or "head" not in slot_of:
        return rotvecs
    identity = t.eye(3, dtype=t.float64, device=rotvecs.device).expand(len(rotvecs), 3, 3)
    mat = {n: (_rotation_matrix(t, rotvecs[:, slot_of[n]]) if n in slot_of else identity)
           for n in ("left_collar", "right_collar", "neck", "head")}
    vec = {n: t.einsum("fij,j->fi", mat[n], offsets[static.neck[n]]) for n in ("left_collar", "right_collar", "neck")}
    span = vec["right_collar"] - vec["left_collar"]
    width = t.linalg.norm(span, dim=1)
    lateral = span / t.clamp(width[:, None], min=1e-12)
    center = ((vec["left_collar"] + vec["right_collar"]) * .5 * lateral).sum(1)
    component = (vec["neck"] * lateral).sum(1)
    limit = static.socket_limit * width
    active = (width > 1e-12) & ((component - center).abs() > limit)
    if not bool(active.any()):
        return rotvecs
    length = t.linalg.norm(offsets[static.neck["neck"]])
    corrected = t.clamp(center + t.clamp(component - center, -limit, limit), -length, length)
    orthogonal = vec["neck"] - component[:, None] * lateral
    magnitude = t.linalg.norm(orthogonal, dim=1)
    eye = t.eye(3, dtype=t.float64, device=rotvecs.device)
    fallback = t.linalg.cross(lateral, eye[t.argmin(lateral.abs(), dim=1)], dim=-1)
    fallback = fallback / t.clamp(t.linalg.norm(fallback, dim=1)[:, None], min=1e-12)
    direction = t.where((magnitude > 1e-12)[:, None], orthogonal / t.clamp(magnitude[:, None], min=1e-12), fallback)
    target = direction * t.sqrt(t.clamp(length ** 2 - corrected ** 2, min=0.))[:, None] + corrected[:, None] * lateral
    aligned = _rotation_matrix(t, _align_vectors(t, vec["neck"], target))
    new_neck = aligned @ mat["neck"]
    new_head = new_neck.transpose(-1, -2) @ mat["neck"] @ mat["head"]
    out = rotvecs.clone()
    a = active
    out[a, slot_of["neck"]] = _quat_to_rotvec(t, _matrix_to_quat(t, new_neck))[a]
    out[a, slot_of["head"]] = _quat_to_rotvec(t, _matrix_to_quat(t, new_head))[a]
    return out
