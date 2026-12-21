"""Re-encode corrected rig poses and compare contact-corrected playback."""
from __future__ import annotations

import math
from typing import Any


def _fixed_rig_reproduction_error(
    payload: dict[str, Any], frames: list[dict[str, Any]],
) -> float:
    """Max pose mismatch between the shipped rig sample and the keyframe joints.

    The playback validator samples the rig through ``_native_sampling_rig``,
    which attaches the top-level native foot geometry/scale authority. Comparing
    a sample of the bare rig both misses that authority and (for a v2 native
    contact track) raises before it can answer, so a *valid* correction was
    rejected. Use the same sampling view the renderer uses.
    """
    import numpy as np
    from ...rig_sampling import sample_rig, _native_sampling_rig

    rig = payload.get("fixedRig")
    if not isinstance(rig, dict):
        return 0.0
    names = list(rig["jointNames"])
    expected = np.asarray(
        [[frame["joints"][name] for name in names] for frame in frames], dtype=float
    )
    try:
        sampled = sample_rig(
            _native_sampling_rig(payload), np.arange(len(frames), dtype=float)
        )
    except (KeyError, TypeError, ValueError, IndexError):
        return math.inf
    return float(np.max(np.abs(sampled - expected), initial=0.0))


def _material_local_side_axes(
    rig: dict[str, Any], side_key: str, count: int,
) -> "Any | None":
    """Per-frame local side axis that ``material_axes`` transports for a foot.

    ``native_material_frames.material_axes`` expresses the immutable reference
    material side in the *reference* foot frame, then transports it by the
    current foot world rotation. Reproducing that local axis here lets the
    encoder choose the full foot roll instead of discarding it. Stationary
    episodes override the local axis with their frozen value, exactly as the
    sampler does. Returns ``None`` when the binding is absent or malformed so
    callers fall back to the minimum-twist encoding.
    """
    import numpy as np

    binding = rig.get("materialFrames")
    if not isinstance(binding, dict) or binding.get("version") != 1:
        return None
    reference_sides = binding.get("referenceBoneSides")
    reference = binding.get("referenceCoordinates")
    if (not isinstance(reference_sides, dict) or side_key not in reference_sides
            or reference is None):
        return None
    try:
        from ...material_axes import world_rotations

        reference = np.asarray(reference, dtype=float)
        sampled = np.asarray(reference_sides[side_key], dtype=float)
        if reference.shape[0] != count or sampled.shape != (count, 3):
            return None
        foot = list(rig["jointNames"]).index(side_key.split("->")[1])
        reference_world = world_rotations(rig, reference)[foot]
        local = np.einsum("fji,fj->fi", reference_world, sampled)
    except (KeyError, ValueError, IndexError, TypeError):
        return None
    for episode in (binding.get("stationaryLocalBindings") or {}).get(side_key, []):
        axis = np.asarray(episode.get("localSideAxis"), dtype=float)
        start, end = int(episode["startFrame"]), int(episode["endFrame"])
        for index in episode.get("activeFrames") or []:
            if start <= index <= end:
                local[index] = axis
    return local


def _material_side_targets(
    side_key: str, frames: list[dict[str, Any]], local: "Any", stored_world: "Any",
) -> "Any | None":
    """World-space foot material side targets for roll-preserving re-encoding.

    Prefers the serialized ``shoeOrientation`` proof shipped with the frame.
    When that is absent, transports the immutable reference material axis by the
    stored foot world rotation (what ``material_axes`` produced before this
    re-encode), so the verified original roll is preserved either way.
    """
    import numpy as np

    count = len(frames)
    side = side_key.split("_")[0]
    try:
        targets = np.asarray(
            [frame["shoeOrientation"][side]["side"] for frame in frames], dtype=float)
        if targets.shape != (count, 3):
            targets = None
    except (KeyError, TypeError, IndexError):
        targets = None
    if targets is None:
        if stored_world is None:
            return None
        bone = np.array([0.0, 1.0, 0.0])
        projected = local - bone * np.sum(local * bone, axis=1, keepdims=True)
        length = np.linalg.norm(projected, axis=1)
        if np.any(length < 1e-9):
            return None
        targets = np.einsum("fij,fj->fi", stored_world, projected / length[:, None])
    return targets


def _material_roll_rotation(
    directions: "Any", local: "Any", targets: "Any",
) -> "Any | None":
    """Full rotation mapping bone ``+y``->direction and local side->target side.

    Both orthonormal frames are built directly from the observed pairs, so the
    result is a proper rotation with no minimum-twist ambiguity (and therefore
    no discarded roll). A degenerate pair returns ``None`` for a fallback.
    """
    import numpy as np
    from scipy.spatial.transform import Rotation

    bone = np.array([0.0, 1.0, 0.0])
    local = local - bone * np.sum(local * bone, axis=1, keepdims=True)
    local_length = np.linalg.norm(local, axis=1)
    targets = targets - directions * np.sum(targets * directions, axis=1, keepdims=True)
    target_length = np.linalg.norm(targets, axis=1)
    if np.any(local_length < 1e-9) or np.any(target_length < 1e-9):
        return None
    local = local / local_length[:, None]
    targets = targets / target_length[:, None]
    bone_axis = np.broadcast_to(bone, directions.shape)
    local_basis = np.stack([bone_axis, local, np.cross(bone_axis, local)], axis=2)
    target_basis = np.stack([directions, targets, np.cross(directions, targets)], axis=2)
    matrices = np.einsum("fij,fkj->fik", target_basis, local_basis)
    return Rotation.from_matrix(matrices)


def _encode_rotation_joints_from_frames(
    rig: dict[str, Any], coordinates: "Any", frames: list[dict[str, Any]],
    *, bone_names: "set[str] | None" = None, all_bones: bool = False,
) -> None:
    """Re-derive local rotations so FK reproduces the corrected joints.

    A non-rigid correction (swing-clearance leg solve, spine axis clamp) moves
    joints without a rigid body shift, so only updating the root translation
    leaves stale rotations and the rig would no longer reproduce the shipped
    keyframes. A bone whose offset is ``[0, length, 0]`` is oriented by a
    rotation taking +y to the target bone direction expressed in the parent
    frame. Foot bones additionally keep their full material roll: the rotation
    is constrained by the serialized ``shoeOrientation`` side axis (or the
    stored foot material axis when that proof is absent) instead of collapsing
    to the minimum-twist frame, whose discarded roll tilts the physical sole
    cage through the floor. Fixed socket joints (hip/collar) and the root keep
    their stored orientation.
    """
    import numpy as np
    from scipy.spatial.transform import Rotation
    from ...fit_geometry import transported_bone_rotations

    names = list(rig["jointNames"])
    parents = list(rig["parents"])
    offsets = np.asarray(rig["offsets"], dtype=float)
    rotation_names = list(rig["rotationJointNames"])
    slot_of = {names.index(name): 3 + 3 * index
               for index, name in enumerate(rotation_names)}
    order = list(rig.get("order") or range(len(names)))
    count = len(frames)
    identity = np.tile(np.eye(3), (count, 1, 1))
    world: dict[int, "Any"] = {}
    for joint in order:
        local = (Rotation.from_rotvec(coordinates[:, slot_of[joint]:slot_of[joint] + 3])
                 .as_matrix() if joint in slot_of else identity)
        parent = parents[joint]
        world[joint] = local if parent < 0 else world[parent] @ local
    if bone_names is not None:
        encoded_names: "set[str] | None" = set(bone_names)
    elif all_bones:
        # Every axial (offset ``+y``) bone can be re-derived the same way. The
        # offset/rotation-slot guards below still exclude the fixed hip/collar
        # sockets and the root, which keep their stored orientation.
        encoded_names = None
    else:
        encoded_names = {
            "left_knee", "left_ankle", "left_foot",
            "right_knee", "right_ankle", "right_foot",
        }
    # Foot bones carry an immutable material side binding; re-deriving them with
    # a bare minimum-twist frame would lose the observed roll.
    binding = rig.get("materialFrames")
    material_children: dict[str, str] = {}
    if isinstance(binding, dict) and binding.get("version") == 1:
        material_children = {
            key.split("->")[1]: key
            for key in (binding.get("referenceBoneSides") or {})
            if isinstance(key, str) and "->" in key
        }
    for joint in order:
        if encoded_names is not None and names[joint] not in encoded_names:
            continue
        if joint not in slot_of:
            continue
        parent = parents[joint]
        if parent < 0:
            continue
        offset = offsets[joint]
        if abs(offset[0]) > 1e-9 or abs(offset[2]) > 1e-9:
            continue
        target = np.asarray(
            [frame["joints"][names[joint]] for frame in frames], dtype=float
        )
        parent_target = np.asarray(
            [frame["joints"][names[parent]] for frame in frames], dtype=float
        )
        delta_world = target - parent_target
        # Express the world-space bone vector in the parent frame.
        local_delta = np.einsum("fik,fi->fk", world[parent], delta_world)
        rotation = transported_bone_rotations(local_delta)
        material_key = material_children.get(names[joint])
        if material_key is not None:
            directions = delta_world / np.maximum(
                np.linalg.norm(delta_world, axis=1, keepdims=True), 1e-12)
            local_axes = _material_local_side_axes(rig, material_key, count)
            if local_axes is not None:
                targets = _material_side_targets(
                    material_key, frames, local_axes, world[joint])
                if targets is not None:
                    world_roll = _material_roll_rotation(
                        directions, local_axes, targets)
                    if world_roll is not None:
                        # The roll is reconstructed in world space; express it
                        # in the parent frame like the minimum-twist rotation so
                        # ``world[parent] @ local`` reproduces it downstream.
                        local_matrix = np.einsum(
                            "fji,fjk->fik", world[parent], world_roll.as_matrix())
                        rotation = Rotation.from_matrix(local_matrix)
        coordinates[:, slot_of[joint]:slot_of[joint] + 3] = rotation.as_rotvec()
        world[joint] = world[parent] @ rotation.as_matrix()


def _resync_fixed_rig_with_corrected_frames(
    payload: dict[str, Any], frames: list[dict[str, Any]],
    yaws: list[float] | None, *, baseline_error: float = 0.0,
    reencode_all_bones: bool = False, reencode_bones: "set[str] | None" = None,
    force_reencode: bool = False, tolerance_meters: float | None = None,
) -> bool:
    """Synchronize ``payload['fixedRig']`` with the corrected keyframe joints.

    Updates the root translation (and world yaw), refreshes the corrected bone
    rotations (leg chain only by default; ``reencode_bones``/``reencode_all_bones``
    let a caller re-derive exactly the bones a non-leg edit moved), keeps native
    contact-track directions consistent, and verifies the result with the exact
    sampling view the renderer validates against. ``force_reencode`` bypasses the
    "root shift already reproduces" shortcut and ``tolerance_meters`` overrides
    the reproduction tolerance (used by fail-closed callers).
    """
    import numpy as np
    from scipy.spatial.transform import Rotation

    rig = payload["fixedRig"]
    coordinates = np.asarray(rig["coordinates"], dtype=float).copy()
    root = rig["jointNames"][rig["parents"].index(-1)]
    coordinates[:, :3] = [frame["joints"][root] for frame in frames]
    if yaws is not None:
        slot = 3 + 3 * rig["rotationJointNames"].index(root)
        world_yaw = Rotation.from_rotvec([[0.0, yaw, 0.0] for yaw in yaws])
        coordinates[:, slot:slot + 3] = (
            world_yaw * Rotation.from_rotvec(coordinates[:, slot:slot + 3])
        ).as_rotvec()
    rig["coordinates"] = coordinates.tolist()
    tracks = rig.get("contactFootTracks") or {}
    native = tracks.get("version") == 2
    for side in ("left", "right"):
        track = tracks.get(side)
        if track is None:
            continue
        toes = np.asarray([frame["joints"][f"{side}_foot"] for frame in frames])
        ankles = np.asarray([frame["joints"][f"{side}_ankle"] for frame in frames])
        vectors = toes - ankles
        lengths = np.linalg.norm(vectors, axis=1)
        directions = vectors / np.maximum(lengths[:, None], 1e-12)
        track["directions"] = directions.tolist()
        if not native:
            # Legacy v1 tracks store an explicit toe track; v2 native tracks
            # carry a strict key set and derive the toe from the rig skeleton.
            track["toes"] = toes.tolist()
    # A rigid (or per-frame whole-body) shift is fully representable by the root
    # track, so prefer the stored leg rotations unchanged and only re-derive them
    # when a non-rigid limb edit actually broke reproduction.
    tolerance = (float(tolerance_meters) if tolerance_meters is not None
                 else max(float(baseline_error), 1e-6) + 1e-6)
    if not force_reencode and _fixed_rig_reproduction_error(payload, frames) <= tolerance:
        return True
    coordinates = np.asarray(rig["coordinates"], dtype=float).copy()
    _encode_rotation_joints_from_frames(
        rig, coordinates, frames,
        bone_names=reencode_bones, all_bones=reencode_all_bones,
    )
    rig["coordinates"] = coordinates.tolist()
    return _fixed_rig_reproduction_error(payload, frames) <= tolerance
