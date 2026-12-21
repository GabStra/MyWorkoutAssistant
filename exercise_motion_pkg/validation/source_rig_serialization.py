"""Source-rig diagnostics and explicit display calibration; never admission.

SMPL rotates an outgoing offset with its parent's world rotation. Production
FK rotates an incoming offset with the child's world rotation. Shift that
ownership explicitly rather than passing SMPL local poses to the wrong FK or
using FixedRig's anatomical calibration as if it were serialization. Display
calibration is a separate, provenance-preserving operation after that bridge.
"""
from copy import deepcopy

import numpy as np
from scipy.spatial.transform import Rotation

from exercise_motion_pkg.rig_interpolation import INTERPOLATION
from exercise_motion_pkg.rig_playback import decode_rig, validate_rig_playback
from exercise_motion_pkg.smpl_joint_names import SMPL_JOINT_NAMES, SMPL_JOINT_PARENTS
from exercise_motion_pkg.motion_metrics import refresh_motion_bounds


def build_source_rig_diagnostic(payload, clip, retarget):
    """Encode unchanged source anatomy and clock, rejecting unsupported inputs.

    Only a single rigid presentation transform is allowed. No contacts or
    object attachments are inferred. Call validate_source_rig_diagnostic after
    serializing and reading the result; raw FK parity is not playback parity.
    """
    if payload.get("equipmentConstraints") or payload.get("sharedObject"):
        raise ValueError("source body rig cannot serialize object/grip constraints")
    digest = clip.source.get("reconstructionSha256")
    if not digest or digest != retarget.get("reconstructionSha256"):
        raise ValueError("source rig reconstruction identity mismatch")
    if (str(clip.source.get("subjectId")) != str(retarget.get("subjectId"))
            or clip.source.get("coordinateSpace") != retarget.get("coordinateSpace")):
        raise ValueError("source rig subject or coordinate space mismatch")
    names = list(payload["jointNames"])
    if names != list(SMPL_JOINT_NAMES) or retarget.get("poseJointNames") != names:
        raise ValueError("source rig requires the complete SMPL topology")
    if retarget.get("poseJointParents") != list(SMPL_JOINT_PARENTS):
        raise ValueError("source rig parent topology mismatch")
    if abs(float(clip.source.get("outputRotationDegrees", 0))) > 1e-12:
        raise ValueError("source rig requires unrotated reconstruction coordinates")
    frames = payload["frames"]
    if len(frames) < 2 or len(frames) != len(clip.frames):
        raise ValueError("source rig requires the complete selected clock")
    fps = float(payload["fps"])
    if not np.isfinite(fps) or fps <= 0 or fps != clip.fps or fps != retarget["fps"]:
        raise ValueError("source rig cadence mismatch")
    ids = retarget["frameIds"]
    if len(ids) != len(set(ids)):
        raise ValueError("source rig duplicate inference identities")
    indices = []
    for frame, source in zip(frames, clip.frames):
        identity = (source.source_frame_index, source.source_time_sec, source.inference_frame_index)
        if None in identity or identity != tuple(frame.get(key) for key in
                ("sourceFrameIndex", "sourceTimeSec", "inferenceFrameIndex")):
            raise ValueError("source rig frame identity mismatch")
        indices.append(ids.index(source.inference_frame_index))
    for key in ("timeSec", "sourceTimeSec"):
        if not np.allclose(np.diff([frame[key] for frame in frames]), 1 / fps, rtol=0, atol=1e-8):
            raise ValueError("source rig requires unchanged uniform source cadence")
    source_points = np.asarray([[frame.joints[name] for name in names] for frame in clip.frames])
    points = np.asarray([[frame["joints"][name] for name in names] for frame in frames])
    if not np.isfinite(source_points).all() or not np.isfinite(points).all():
        raise ValueError("source rig nonfinite joints")
    # One proper global transform, never a per-frame camera/pose refit.
    left, right = source_points.reshape(-1, 3), points.reshape(-1, 3)
    u, _, vt = np.linalg.svd((left-left.mean(0)).T @ (right-right.mean(0)))
    correction = np.eye(3)
    correction[-1, -1] = np.linalg.det(vt.T @ u.T)
    presentation = vt.T @ correction @ u.T
    transformed = (left-left.mean(0)) @ presentation.T + right.mean(0)
    if np.max(np.linalg.norm(transformed-right, axis=1)) > 1e-6:
        raise ValueError("source rig export is not one rigid source transform")
    pose = np.asarray(retarget["poseAxisAngle"], dtype=float)[indices].reshape(len(frames), len(names), 3)
    local = Rotation.from_rotvec(pose.reshape(-1, 3)).as_matrix().reshape(len(frames), len(names), 3, 3)
    parents = list(SMPL_JOINT_PARENTS)
    world, incoming = {}, {}
    offsets = np.zeros((len(names), 3))
    encoded = []
    for joint, parent in enumerate(parents):
        world[joint] = local[:, joint] if parent < 0 else world[parent] @ local[:, joint]
        incoming[joint] = presentation @ world[joint if parent < 0 else parent]
        relative = incoming[joint] if parent < 0 else np.einsum(
            "fji,fjk->fik", incoming[parent], incoming[joint])
        encoded.append(Rotation.from_matrix(relative).as_rotvec())
        if parent >= 0:
            observed = np.einsum("fji,fj->fi", incoming[joint], points[:, joint]-points[:, parent])
            offsets[joint] = observed.mean(0)
            if np.max(np.linalg.norm(observed-offsets[joint], axis=1)) > 1e-6:
                raise ValueError("source rig has nonconstant rest offsets")
    coordinates = np.concatenate([points[:, 0], np.stack(encoded, axis=1).reshape(len(frames), -1)], axis=1)
    rig = dict(jointNames=names, parents=parents, order=list(range(len(names))),
               offsets=offsets.tolist(), rotationJointNames=names,
               interpolation=INTERPOLATION, coordinates=coordinates.tolist())
    sides = {}
    for side in ("left", "right"):
        key = f"{side}_ankle->{side}_foot"
        sides[key] = [frame["boneSides"][key] for frame in frames]
    rig["materialFrames"] = dict(version=1, referenceCoordinates=coordinates.tolist(),
                                referenceBoneSides=sides, stationaryLocalBindings={})
    error = float(np.max(np.linalg.norm(decode_rig(rig, coordinates)-points, axis=-1)))
    if error > 1e-6:
        raise ValueError("source rig FK failed source reproduction")
    result = deepcopy(payload)
    result.update(fixedRig=rig, accepted=False, promotable=False, diagnosticOnly=True)
    result["sourceRigDiagnostic"] = {
        "version": 1, "reconstructionSha256": digest,
        "frameIdentities": [{key: frame[key] for key in
            ("sourceFrameIndex", "sourceTimeSec", "inferenceFrameIndex", "timeSec")} for frame in frames],
        "rawFkMaximumErrorMeters": error,
        "objectGripStatus": "unsupported",
        "supportStatus": "unobserved",
        "productionPlaybackStatus": "unverified",
    }
    return result


def validate_source_rig_diagnostic(payload, *, subdivisions=64):
    """Run the actual downstream validator without claiming object admission."""
    binding = payload["sourceRigDiagnostic"]
    identities = [{key: frame[key] for key in
        ("sourceFrameIndex", "sourceTimeSec", "inferenceFrameIndex", "timeSec")}
        for frame in payload["frames"]]
    if identities != binding["frameIdentities"]:
        raise ValueError("serialized source rig frame identity mismatch")
    if len(payload["fixedRig"]["coordinates"]) != len(identities):
        raise ValueError("serialized source rig clock mismatch")
    if payload.get("equipmentConstraints") or payload.get("sharedObject"):
        raise ValueError("source body rig cannot validate object/grip constraints")
    report = validate_rig_playback(payload, subdivisions=subdivisions)
    return {"executed": True, "subdivisions": subdivisions,
            "playback": report, "accepted": False, "promotable": False,
            "unresolved": ["source_admission", "object_grip", "physical_support", "visual_review"]}


def calibrate_source_display_rig(payload):
    """Retarget paired rest lengths, never poses, clocks or measured source data.

    The arithmetic pair mean preserves each pair's total body-relative length.
    Offset directions and all source rotation coordinates remain unchanged.
    This is a display calibration, not evidence that the source person is
    symmetric or that contacts survive retargeting. Its displacement must be
    assessed separately against the immutable source before admission.
    """
    if "displayRigCalibration" in payload:
        raise ValueError("display calibration requires an uncalibrated source rig")
    if payload.get("equipmentConstraints") or payload.get("sharedObject"):
        raise ValueError("display calibration requires re-solving object contacts")
    if "sourceRigDiagnostic" not in payload:
        raise ValueError("display calibration requires a source-bound rig")
    rig = payload["fixedRig"]
    names = list(rig["jointNames"])
    if names != list(SMPL_JOINT_NAMES) or rig["parents"] != list(SMPL_JOINT_PARENTS):
        raise ValueError("display calibration requires verified source topology")
    offsets = np.asarray(rig["offsets"], dtype=float).copy()
    if offsets.shape != (len(names), 3) or not np.isfinite(offsets).all():
        raise ValueError("invalid display rest offsets")
    original = decode_rig(rig, rig["coordinates"])
    pairs = []
    for left, name in enumerate(names):
        if not name.startswith("left_"):
            continue
        right = names.index(name.replace("left_", "right_", 1))
        lengths = np.linalg.norm(offsets[[left, right]], axis=1)
        if np.min(lengths) <= 1e-9:
            raise ValueError("degenerate bilateral rest offset")
        target = float(lengths.mean())
        offsets[[left, right]] *= (target / lengths)[:, None]
        pairs.append(dict(joints=[name, names[right]],
                          sourceLengthsMeters=lengths.tolist(),
                          displayLengthMeters=target))
    result = deepcopy(payload)
    result["fixedRig"]["offsets"] = offsets.tolist()
    displayed = decode_rig(result["fixedRig"], rig["coordinates"])
    for frame, points in zip(result["frames"], displayed):
        # Downstream anatomy/temporal checks must not silently use the newly
        # calibrated output as its own source articulation authority.
        frame.setdefault("sourceJoints", deepcopy(frame["joints"]))
        frame["joints"] = dict(zip(names, points.tolist()))
    refresh_motion_bounds(result)
    result["displayRigCalibration"] = {
        "version": 1, "method": "bilateral_rest_length_mean",
        "sourceRigDiagnostic": result.pop("sourceRigDiagnostic"),
        "sourceOffsets": deepcopy(rig["offsets"]),
        "sourceFrames": deepcopy(payload["frames"]),
        "pairs": pairs,
        "maximumSourceDisplacementMeters": float(
            np.linalg.norm(displayed-original, axis=-1).max()),
        "sourceRotationsAndClockUnchanged": True,
        "contactStatus": "requires_independent_revalidation",
    }
    result.update(accepted=False, promotable=False, diagnosticOnly=True)
    return result
