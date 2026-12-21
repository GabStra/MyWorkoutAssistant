from __future__ import annotations

import base64
import json
import math
import os
import shutil
import statistics
import threading
import urllib.request
from pathlib import Path

from exercise_motion_pkg.models import MotionClip, MotionFrame
from exercise_motion_pkg.render_geometry import UNIFORM_CAPSULE_RADIUS


CANONICAL_CAPSULES = [
    ("pelvis", "spine1", UNIFORM_CAPSULE_RADIUS),
    ("spine1", "spine2", UNIFORM_CAPSULE_RADIUS),
    ("spine2", "spine3", UNIFORM_CAPSULE_RADIUS),
    ("spine3", "neck", UNIFORM_CAPSULE_RADIUS),
    ("neck", "left_collar", UNIFORM_CAPSULE_RADIUS),
    ("left_collar", "left_shoulder", UNIFORM_CAPSULE_RADIUS),
    ("left_shoulder", "left_elbow", UNIFORM_CAPSULE_RADIUS),
    ("left_elbow", "left_wrist", UNIFORM_CAPSULE_RADIUS),
    ("left_wrist", "left_hand", UNIFORM_CAPSULE_RADIUS),
    ("neck", "right_collar", UNIFORM_CAPSULE_RADIUS),
    ("right_collar", "right_shoulder", UNIFORM_CAPSULE_RADIUS),
    ("right_shoulder", "right_elbow", UNIFORM_CAPSULE_RADIUS),
    ("right_elbow", "right_wrist", UNIFORM_CAPSULE_RADIUS),
    ("right_wrist", "right_hand", UNIFORM_CAPSULE_RADIUS),
    ("pelvis", "left_hip", UNIFORM_CAPSULE_RADIUS),
    ("left_hip", "left_knee", UNIFORM_CAPSULE_RADIUS),
    ("left_knee", "left_ankle", UNIFORM_CAPSULE_RADIUS),
    ("left_ankle", "left_foot", UNIFORM_CAPSULE_RADIUS),
    ("pelvis", "right_hip", UNIFORM_CAPSULE_RADIUS),
    ("right_hip", "right_knee", UNIFORM_CAPSULE_RADIUS),
    ("right_knee", "right_ankle", UNIFORM_CAPSULE_RADIUS),
    ("right_ankle", "right_foot", UNIFORM_CAPSULE_RADIUS),
]


def _mirrored_twist_specs() -> list[dict[str, str]]:
    specs: list[dict[str, str]] = []
    for side in ("left", "right"):
        specs.extend(
            [
                {
                    "start": "neck",
                    "end": f"{side}_collar",
                    "rotationJoint": "neck",
                    "referenceFrom": "spine3",
                    "referenceTo": "neck",
                    "localAxis": "y",
                },
                {
                    "start": f"{side}_collar",
                    "end": f"{side}_shoulder",
                    "rotationJoint": f"{side}_collar",
                    "referenceFrom": "spine3",
                    "referenceTo": "neck",
                    "localAxis": "y",
                },
                {
                    "start": f"{side}_shoulder",
                    "end": f"{side}_elbow",
                    "rotationJoint": f"{side}_shoulder",
                    "referenceFrom": f"{side}_elbow",
                    "referenceTo": f"{side}_wrist",
                    "localAxis": "y",
                },
                {
                    "start": f"{side}_elbow",
                    "end": f"{side}_wrist",
                    "rotationJoint": f"{side}_elbow",
                    "referenceFrom": f"{side}_elbow",
                    "referenceTo": f"{side}_shoulder",
                    "localAxis": "y",
                },
                {
                    "start": f"{side}_wrist",
                    "end": f"{side}_hand",
                    "rotationJoint": f"{side}_hand",
                    "referenceFrom": f"{side}_wrist",
                    "referenceTo": f"{side}_elbow",
                    "localAxis": "y",
                },
                {
                    "start": "pelvis",
                    "end": f"{side}_hip",
                    "rotationJoint": "pelvis",
                    "referenceFrom": "pelvis",
                    "referenceTo": "spine1",
                    "localAxis": "z",
                },
                {
                    "start": f"{side}_hip",
                    "end": f"{side}_knee",
                    "rotationJoint": f"{side}_hip",
                    "referenceFrom": f"{side}_knee",
                    "referenceTo": f"{side}_ankle",
                    "localAxis": "x",
                },
                {
                    "start": f"{side}_knee",
                    "end": f"{side}_ankle",
                    "rotationJoint": f"{side}_knee",
                    "referenceFrom": f"{side}_knee",
                    "referenceTo": f"{side}_hip",
                    "localAxis": "x",
                },
                {
                    "start": f"{side}_ankle",
                    "end": f"{side}_foot",
                    "rotationJoint": f"{side}_foot",
                    "referenceFrom": f"{side}_ankle",
                    "referenceTo": f"{side}_knee",
                    "localAxis": "x",
                },
            ]
        )
    return specs


SMPL_RENDER_TWIST_SPECS = [
    {
        "start": "pelvis", "end": "spine1", "rotationJoint": "pelvis",
        "referenceFrom": "left_hip", "referenceTo": "right_hip", "localAxis": "x",
    },
    {
        "start": "spine1", "end": "spine2", "rotationJoint": "spine1",
        "referenceFrom": "left_hip", "referenceTo": "right_hip", "localAxis": "x",
    },
    {
        "start": "spine2", "end": "spine3", "rotationJoint": "spine2",
        "referenceFrom": "left_shoulder", "referenceTo": "right_shoulder", "localAxis": "x",
    },
    {
        "start": "spine3", "end": "neck", "rotationJoint": "spine3",
        "referenceFrom": "left_shoulder", "referenceTo": "right_shoulder", "localAxis": "x",
    },
    {
        "start": "neck", "end": "head", "rotationJoint": "head",
        "referenceFrom": "left_shoulder", "referenceTo": "right_shoulder", "localAxis": "x",
    },
    *_mirrored_twist_specs(),
]
PREVIEW_SKELETON_CHAINS = [
    ["left_foot", "left_ankle", "left_knee", "left_hip", "pelvis", "right_hip", "right_knee", "right_ankle", "right_foot"],
    ["pelvis", "spine1", "spine2", "spine3", "neck", "head"],
    ["neck", "left_collar", "left_shoulder", "left_elbow", "left_wrist", "left_hand"],
    ["neck", "right_collar", "right_shoulder", "right_elbow", "right_wrist", "right_hand"],
]
PREVIEW_BONE_CHAINS_ROOT_OUTWARD = (
    ("pelvis", "spine1", "spine2", "spine3", "neck", "head"),
    ("neck", "left_collar", "left_shoulder", "left_elbow", "left_wrist", "left_hand"),
    ("neck", "right_collar", "right_shoulder", "right_elbow", "right_wrist", "right_hand"),
    ("pelvis", "left_hip", "left_knee", "left_ankle", "left_foot"),
    ("pelvis", "right_hip", "right_knee", "right_ankle", "right_foot"),
)

JOINT_ALIASES = {
    "spine1": ("spine1", "spine"),
    "spine2": ("spine2",),
    "spine3": ("spine3", "chest", "upper_chest"),
    "left_collar": ("left_collar", "left_clavicle"),
    "right_collar": ("right_collar", "right_clavicle"),
    "left_hip": ("left_hip", "l_hip"),
    "left_knee": ("left_knee", "l_knee"),
    "left_ankle": ("left_ankle", "l_ankle"),
    "left_foot": ("left_foot", "l_foot", "left_toe", "l_toe"),
    "right_hip": ("right_hip", "r_hip"),
    "right_knee": ("right_knee", "r_knee"),
    "right_ankle": ("right_ankle", "r_ankle"),
    "right_foot": ("right_foot", "r_foot", "right_toe", "r_toe"),
}
PREVIEW_REFINEMENT_METADATA_KEY = "previewRefinement"
BILATERAL_SYMMETRY_FULL_BLEND_MAX_BODY_RATIO = 0.08
BILATERAL_SYMMETRY_REJECT_BODY_RATIO = 0.14
BILATERAL_SYMMETRY_MAX_FRAME_BODY_RATIO = 0.20
CENTERLINE_PROJECTION_FULL_BLEND_MAX_BODY_RATIO = 0.03
CENTERLINE_PROJECTION_REJECT_BODY_RATIO = 0.08
MIN_LOOP_DURATION_SECONDS = 2.0
MAX_DETECTED_LOOPS = 8
MIN_PREVIEW_LOOP_MOTION_BODY_RATIO = 0.08
MAX_PREVIEW_LOOP_BOUNDARY_SAMPLES = 80
MAX_PREVIEW_LOOP_MOTION_SAMPLES = 24
ORIENTATION_PRIMARY_SUPPORT_JOINTS = (
    "left_foot",
    "right_foot",
    "left_hand",
    "right_hand",
)
ORIENTATION_FALLBACK_SUPPORT_JOINTS = (
    "left_ankle",
    "right_ankle",
    "left_wrist",
    "right_wrist",
)
YAW_ALIGNMENT_PAIRS = (
    ("left_foot", "right_foot"),
    ("left_ankle", "right_ankle"),
    ("left_hand", "right_hand"),
    ("left_wrist", "right_wrist"),
)
BAKED_SAGITTAL_PLANE_TARGET_AXIS = "positive_x"
BAKED_SAGITTAL_PLANE_TARGET_FORWARD = (1.0, 0.0)
BAKED_SAGITTAL_PLANE_TARGET_NORMAL = (0.0, 1.0)
BAKED_SAGITTAL_PLANE_ALIGNMENT_MIN_DEGREES = 0.5
BAKED_SAGITTAL_PLANE_ALIGNMENT_PAIRS = (
    ("left_shoulder", "right_shoulder", 2.0),
    ("left_collar", "right_collar", 1.5),
    ("left_hip", "right_hip", 1.8),
)
MOVEMENT_PLANE_ALIGNMENT_MIN_RANGE_RATIO = 0.035
MOVEMENT_PLANE_ALIGNMENT_MIN_COHERENCE = 0.55
MOVEMENT_PLANE_ALIGNMENT_MIN_CONFIDENCE = 0.58
MOVEMENT_PLANE_ALIGNMENT_GROUPS = (
    ("shoulder_center", ("left_shoulder", "right_shoulder", "left_collar", "right_collar", "neck", "spine3"), False, 1.35),
    ("torso", ("pelvis", "spine1", "spine2", "spine3", "neck", "left_hip", "right_hip", "left_shoulder", "right_shoulder"), False, 1.25),
    ("hip_center", ("pelvis", "left_hip", "right_hip"), False, 1.10),
    ("upper_body_relative", ("left_shoulder", "right_shoulder", "left_collar", "right_collar", "neck", "spine3"), True, 1.05),
    ("left_arm_relative", ("left_shoulder", "left_elbow", "left_wrist", "left_hand"), True, 0.95),
    ("right_arm_relative", ("right_shoulder", "right_elbow", "right_wrist", "right_hand"), True, 0.95),
    ("left_leg_relative", ("left_hip", "left_knee", "left_ankle", "left_foot"), True, 0.92),
    ("right_leg_relative", ("right_hip", "right_knee", "right_ankle", "right_foot"), True, 0.92),
    ("hand_center_relative", ("left_hand", "right_hand", "left_wrist", "right_wrist"), True, 0.86),
    ("foot_center_relative", ("left_foot", "right_foot", "left_ankle", "right_ankle"), True, 0.80),
)
MOVEMENT_PLANE_ALIGNMENT_JOINTS = (
    ("left_shoulder", True, 0.90),
    ("right_shoulder", True, 0.90),
    ("left_elbow", True, 0.86),
    ("right_elbow", True, 0.86),
    ("left_wrist", True, 0.82),
    ("right_wrist", True, 0.82),
    ("left_hand", True, 0.82),
    ("right_hand", True, 0.82),
    ("left_knee", True, 0.84),
    ("right_knee", True, 0.84),
    ("left_ankle", True, 0.78),
    ("right_ankle", True, 0.78),
    ("left_foot", True, 0.76),
    ("right_foot", True, 0.76),
)
DOMINANT_MOVEMENT_AXIS_JOINTS = (
    "left_hand",
    "right_hand",
    "left_wrist",
    "right_wrist",
    "left_elbow",
    "right_elbow",
    "left_foot",
    "right_foot",
    "left_ankle",
    "right_ankle",
    "left_knee",
    "right_knee",
    "head",
    "neck",
    "spine3",
)
DOMINANT_MOVEMENT_AXIS_GROUPS = (
    ("shoulder_center", ("left_shoulder", "right_shoulder"), False, 1.15),
    ("upper_body", ("left_shoulder", "right_shoulder", "left_collar", "right_collar", "neck", "spine3"), False, 1.10),
    ("torso", ("pelvis", "spine1", "spine2", "spine3", "neck"), False, 1.00),
    ("hip_center", ("left_hip", "right_hip", "pelvis"), False, 0.95),
    ("arm_center", ("left_shoulder", "right_shoulder", "left_elbow", "right_elbow", "left_wrist", "right_wrist"), False, 0.88),
    ("hand_center", ("left_hand", "right_hand", "left_wrist", "right_wrist"), False, 0.86),
    ("knee_center", ("left_knee", "right_knee"), False, 0.84),
    ("ankle_center", ("left_ankle", "right_ankle"), False, 0.80),
    ("foot_center", ("left_foot", "right_foot"), False, 0.78),
    ("left_arm_relative", ("left_shoulder", "left_elbow", "left_wrist", "left_hand"), True, 0.90),
    ("right_arm_relative", ("right_shoulder", "right_elbow", "right_wrist", "right_hand"), True, 0.90),
    ("hand_center_relative", ("left_hand", "right_hand", "left_wrist", "right_wrist"), True, 0.88),
    ("left_leg_relative", ("left_hip", "left_knee", "left_ankle", "left_foot"), True, 0.86),
    ("right_leg_relative", ("right_hip", "right_knee", "right_ankle", "right_foot"), True, 0.86),
    ("knee_center_relative", ("left_knee", "right_knee"), True, 0.84),
    ("ankle_center_relative", ("left_ankle", "right_ankle"), True, 0.82),
    ("foot_center_relative", ("left_foot", "right_foot"), True, 0.80),
)
DOMINANT_MOVEMENT_AXIS_MIN_RANGE = 0.035
DOMINANT_MOVEMENT_AXIS_VERTICAL_RATIO = 1.25
DOMINANT_MOVEMENT_AXIS_MIN_HORIZONTAL_RANGE = 0.025
THREE_MODULE_VERSION = "0.169.0"
THREE_MODULE_FILE_NAME = f"three.module.{THREE_MODULE_VERSION}.js"
THREE_MODULE_DOWNLOAD_URL = (
    f"https://cdn.jsdelivr.net/npm/three@{THREE_MODULE_VERSION}/build/three.module.js"
)
_THREE_MODULE_DOWNLOAD_LOCK = threading.Lock()


def ensure_three_module_asset(cache_directory: Path | None = None) -> Path:
    configured_cache = os.environ.get("EXERCISE_MOTION_WEB_ASSET_CACHE")
    cache_root = (
        Path(configured_cache).expanduser()
        if configured_cache
        else cache_directory
        if cache_directory is not None
        else Path.cwd() / "build" / "exercise_motion" / "web-assets"
    )
    destination = cache_root / THREE_MODULE_FILE_NAME

    def usable(path: Path) -> bool:
        if not path.is_file() or path.stat().st_size < 100_000:
            return False
        try:
            payload = path.read_bytes()
        except OSError:
            return False
        return b"WebGLRenderer" in payload and b"export" in payload

    if usable(destination):
        return destination
    with _THREE_MODULE_DOWNLOAD_LOCK:
        if usable(destination):
            return destination
        destination.parent.mkdir(parents=True, exist_ok=True)
        request = urllib.request.Request(
            THREE_MODULE_DOWNLOAD_URL,
            headers={"User-Agent": "MyWorkoutAssistant exercise-motion generator"},
        )
        with urllib.request.urlopen(request, timeout=60.0) as response:
            payload = response.read()
        temporary = destination.with_name(
            f"{destination.name}.{os.getpid()}.{threading.get_ident()}.part"
        )
        temporary.write_bytes(payload)
        if not usable(temporary):
            temporary.unlink(missing_ok=True)
            raise RuntimeError(
                f"Downloaded Three.js module is invalid: {THREE_MODULE_DOWNLOAD_URL}"
            )
        temporary.replace(destination)
    return destination


def _clip_ground_contact_mode(clip: MotionClip) -> str:
    cleanup_metadata = (
        clip.metadata.get("cleanup")
        if isinstance(clip.metadata, dict)
        and isinstance(clip.metadata.get("cleanup"), dict)
        else {}
    )
    vertical_grounding = (
        cleanup_metadata.get("verticalGrounding")
        if isinstance(cleanup_metadata.get("verticalGrounding"), dict)
        else {}
    )
    return str(
        vertical_grounding.get("groundContactMode") or "unknown"
    ).strip().casefold()


def _clip_has_authoritative_planted_support(clip: MotionClip) -> bool:
    metadata = clip.metadata if isinstance(clip.metadata, dict) else {}
    cleanup = metadata.get("cleanup")
    constraint = (
        cleanup.get("supportSurfaceConstraint")
        if isinstance(cleanup, dict)
        else None
    )
    knee_lock = constraint.get("kneeLock") if isinstance(constraint, dict) else None
    anchors = knee_lock.get("anchors") if isinstance(knee_lock, dict) else None
    if isinstance(anchors, dict) and bool(anchors):
        return True

    refinement = metadata.get("structuralRefinement")
    contact_stabilization = (
        refinement.get("contactSurfaceStabilization")
        if isinstance(refinement, dict)
        else None
    )
    if not isinstance(contact_stabilization, dict):
        return False
    episodes = contact_stabilization.get("episodes")
    bilateral_anchors = contact_stabilization.get("bilateralFootAnchors")
    transaction = contact_stabilization.get("transaction")
    accepted = (
        isinstance(transaction, dict) and transaction.get("accepted") is True
    )
    has_authoritative_anchors = (
        isinstance(episodes, list)
        and bool(episodes)
        and isinstance(bilateral_anchors, (dict, list))
        and bool(bilateral_anchors)
    )
    if has_authoritative_anchors and (
        contact_stabilization.get("applied") is True or accepted
    ):
        return True

    initial_pass = contact_stabilization.get("initialPass")
    if not isinstance(initial_pass, dict):
        return False
    initial_transaction = initial_pass.get("transaction")
    return (
        initial_pass.get("applied") is True
        and isinstance(initial_pass.get("episodes"), list)
        and bool(initial_pass.get("episodes"))
        and isinstance(initial_pass.get("bilateralFootAnchors"), (dict, list))
        and bool(initial_pass.get("bilateralFootAnchors"))
        and isinstance(initial_transaction, dict)
        and initial_transaction.get("accepted") is True
    )


def _clip_has_authoritative_horizontal_travel(clip: MotionClip) -> bool:
    metadata = clip.metadata if isinstance(clip.metadata, dict) else {}
    refinement = metadata.get("structuralRefinement")
    if not isinstance(refinement, dict):
        return False
    for field_name in ("finalTravelYawAlignment", "travelYawAlignment"):
        travel_alignment = refinement.get(field_name)
        transaction = (
            travel_alignment.get("transaction")
            if isinstance(travel_alignment, dict)
            else None
        )
        if (
            isinstance(travel_alignment, dict)
            and travel_alignment.get("applied") is True
            and isinstance(transaction, dict)
            and transaction.get("accepted") is True
        ):
            return True
    return False


def preview_runtime_signature() -> str:
    """Invalidate retained review pages when their embedded runtime changes."""
    import hashlib
    digest = hashlib.sha256()
    for name in ("preview.py", "wear_exact_mesh.js", "temporal_quality.py", "render_geometry.py"):
        digest.update(Path(__file__).with_name(name).read_bytes())
    return digest.hexdigest()


def write_baked_preview_html(path: Path, payload: dict[str, object], *, three_module_path: Path | None = None) -> None:
    """Show the retained final artifact with today's renderer, without rebaking it."""
    frames = [MotionFrame(time_sec=float(frame["timeSec"]), joints=frame["joints"],
                          source_time_sec=(float(frame["sourceTimeSec"]) if frame.get("sourceTimeSec") is not None else None),
                          source_frame_index=(int(frame["sourceFrameIndex"]) if frame.get("sourceFrameIndex") is not None else None),
                          inference_frame_index=(int(frame["inferenceFrameIndex"]) if frame.get("inferenceFrameIndex") is not None else None),
                          bone_sides=frame.get("boneSides"),
                          bone_side_provenance=frame.get("boneSideProvenance"))
              for frame in payload["frames"]]
    clip = MotionClip(fps=float(payload["fps"]), joint_names=list(payload["jointNames"]),
                      frames=frames, metadata={"bakedWearPayload": payload})
    write_preview_html(path, clip, title=str(payload.get("title") or "Selected movement"),
                       three_module_path=three_module_path)


def write_preview_html(
    path: Path,
    clip: MotionClip,
    *,
    title: str,
    debug_json_path: Path | None = None,
    three_module_path: Path | None = None,
    smpl_pose_source: dict[str, object] | None = None,
    smpl_reference_clip: MotionClip | None = None,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw_motion_review = _clip_requests_raw_motion_render(clip)
    baked_wear_payload = _baked_wear_payload_metadata(clip)
    native_foot_geometry = _preview_native_foot_geometry(clip, baked_wear_payload)
    baked_preview_settings = (
        (baked_wear_payload.get("selectedPreviewSettings") or {})
        if isinstance(baked_wear_payload, dict)
        else {}
    )
    baked_wear_display = (
        (baked_wear_payload.get("wearDisplay") or {})
        if isinstance(baked_wear_payload, dict)
        else {}
    )
    authoritative_world_alignment = _clip_has_authoritative_video_floor_alignment(clip)
    authoritative_planted_support = _clip_has_authoritative_planted_support(clip)
    preserve_horizontal_travel = _clip_has_authoritative_horizontal_travel(clip)
    preview_clip = _center_preview_clip_for_render(_prepare_preview_clip(clip))
    aligned_smpl_pose_source = _aligned_smpl_pose_source_for_preview(
        clip,
        smpl_pose_source,
        reference_clip=smpl_reference_clip,
    )
    has_horizontal_torso_profile = _has_horizontal_torso_profile(preview_clip.frames)
    default_auto_alignment_rotations = (
        []
        if authoritative_world_alignment
        else _compute_preview_auto_alignment(
            preview_clip.frames, preserve_world_up=_clip_has_explicit_render_floor(preview_clip))
    )
    default_auto_alignment = _serialize_preview_rotations(default_auto_alignment_rotations)
    default_scene_inverted = _aligned_body_points_down(preview_clip.frames, default_auto_alignment_rotations)
    detected_loops = [
        {
            **loop,
            "autoAlignment": _serialize_preview_rotations(
                _compute_preview_auto_alignment(
                    preview_clip.frames[loop["startFrame"]: loop["endFrame"] + 1],
                    preserve_world_up=_clip_has_explicit_render_floor(preview_clip))
            ),
        }
        for loop in _detect_preview_loops(preview_clip)
    ]
    if debug_json_path is not None:
        write_preview_debug_json(debug_json_path, preview_clip)
    ground_payload = (
        (preview_clip.metadata.get("ground") if isinstance(preview_clip.metadata, dict) else None) or {}
    )
    if not _clip_has_explicit_render_floor(preview_clip):
        ground_payload = {key: value for key, value in ground_payload.items()
                          if key not in {"renderGroundPlane", "renderGroundOrigin"}}
    preview_elevated_support_surfaces = _authoritative_baked_elevated_support_surfaces(
        preview_clip,
        [
            {"joints": {name: list(point) for name, point in frame.joints.items()}}
            for frame in preview_clip.frames
        ],
        active_start_frame=0,
    )
    payload = {
        "previewRuntimeSignature": preview_runtime_signature(),
        "bakedWearPayload": baked_wear_payload if baked_wear_payload and baked_wear_payload.get("frames") else None,
        "title": title,
        "fps": preview_clip.fps,
        "frameCount": preview_clip.frame_count,
        "jointNames": preview_clip.joint_names,
        "rootJoint": _find_root_joint(preview_clip),
        "groundContactMode": _clip_ground_contact_mode(clip),
        "defaultFixedRoot": (
            bool(baked_preview_settings.get("fixedRoot", False))
            if baked_wear_payload
            else not raw_motion_review
        ) and not authoritative_planted_support and not preserve_horizontal_travel,
        "hasAuthoritativePlantedSupport": authoritative_planted_support,
        "preserveAuthoritativeHorizontalTravel": preserve_horizontal_travel,
        "rootTranslationToggleLabel": (
            "Show original camera-space translation"
            if preview_clip.metadata.get("upstream") == "gvhmr"
            else "Lock global root drift"
        ) if isinstance(preview_clip.metadata, dict) else "Lock global root drift",
        "defaultSceneInverted": default_scene_inverted,
        "defaultAutoWorldAlignment": False
        if baked_wear_payload
        else not raw_motion_review and not authoritative_world_alignment,
        "defaultAutoAlignment": default_auto_alignment,
        "defaultCameraYawDegrees": float(baked_wear_display.get("viewYawDegrees", 0.0))
        if baked_wear_payload
        else 180.0 if has_horizontal_torso_profile else 0.0,
        "defaultCameraPitchDegrees": float(baked_wear_display.get("viewPitchDegrees", 15.0))
        if baked_wear_payload
        else 15.0,
        "horizontalTorsoProfile": has_horizontal_torso_profile,
        "previewMaxRenderFps": 60.0,
        "motionTuningEnabled": not raw_motion_review,
        "rawReconstructionPassthrough": raw_motion_review,
        "loopable": bool(detected_loops),
        "detectedLoops": detected_loops,
        "capsules": _build_capsules(preview_clip),
        "wearHumanoidGeometry": _wear_humanoid_geometry(),
        "smplPoseSource": aligned_smpl_pose_source,
        "frames": [
            {
                "frameIndex": index,
                "timeSec": frame.time_sec,
                **({"sourceFrameIndex": frame.source_frame_index}
                   if frame.source_frame_index is not None else {}),
                **({"sourceTimeSec": frame.source_time_sec}
                   if frame.source_time_sec is not None else {}),
                **({"inferenceFrameIndex": frame.inference_frame_index}
                   if frame.inference_frame_index is not None else {}),
                "sourceJoints": frame.joints,
                "joints": frame.joints,
                **({"boneSides": _serialize_bone_sides(frame.bone_sides)} if frame.bone_sides else {}),
                **({"boneSideProvenance": dict(frame.bone_side_provenance)}
                   if frame.bone_side_provenance else {}),
            }
            for index, frame in enumerate(preview_clip.frames)
        ],
        "ground": ground_payload,
        "elevatedSupportSurfaces": preview_elevated_support_surfaces,
        "groundVisualClearance": 0.0,
        "spineposeMotionFusion": (
            clip.metadata.get("spineposeMotionFusion")
            if isinstance(clip.metadata, dict) and isinstance(clip.metadata.get("spineposeMotionFusion"), dict)
            else {}
        ),
        "sourceFootMarkerPrior": ((baked_wear_payload or {}).get("sourceFootMarkerPrior") or
                                  ((clip.metadata.get("reconstruction") or {}).get("footMarkerPrior")
                                   if isinstance(clip.metadata, dict) else None)),
        **({"nativeFootGeometry": native_foot_geometry} if native_foot_geometry is not None else {}),
        "comparisonFrames": _build_preview_comparison_frames(clip, preview_clip),
        "rawComparisonFrames": _build_preview_raw_comparison_frames(clip),
        "structuralRefinement": (
            clip.metadata.get("structuralRefinement")
            if isinstance(clip.metadata, dict) and isinstance(clip.metadata.get("structuralRefinement"), dict)
            else {}
        ),
    }
    if baked_wear_payload and baked_wear_payload.get("frames"):
        payload["frames"] = baked_wear_payload["frames"]
        payload["loopable"] = bool(baked_wear_payload.get("loop", {}).get("enabled"))
    resolved_three_module_path = (three_module_path or ensure_three_module_asset()).expanduser().resolve()
    if not resolved_three_module_path.is_file():
        raise FileNotFoundError(
            f"Local Three.js module not found: {resolved_three_module_path}"
        )
    local_three_module_path = path.parent / THREE_MODULE_FILE_NAME
    if resolved_three_module_path != local_three_module_path.resolve():
        shutil.copy2(resolved_three_module_path, local_three_module_path)
    # file:// module fetches are blocked by browsers, so keep the preview self-contained.
    three_module_url = "data:text/javascript;base64," + base64.b64encode(
        resolved_three_module_path.read_bytes()
    ).decode("ascii")
    html = _build_html(payload, three_module_url=three_module_url)
    path.write_text(html, encoding="utf-8")


def _aligned_smpl_pose_source_for_preview(
    clip: MotionClip,
    source: dict[str, object] | None,
    *,
    reference_clip: MotionClip | None = None,
) -> dict[str, object] | None:
    """Return SMPL rotations only when they align exactly with reference positions."""
    if not isinstance(source, dict) or not clip.frames:
        return None
    reference = reference_clip or clip
    pose_rows = source.get("poseAxisAngle")
    frame_ids = source.get("frameIds")
    joint_names = source.get("poseJointNames")
    parents = source.get("poseJointParents")
    if source.get("poseEncoding") != "smpl_local_axis_angle" or source.get("poseUnits") != "radians":
        return None
    if not all(isinstance(value, list) for value in (pose_rows, frame_ids, joint_names, parents)):
        return None
    if len(pose_rows) != len(frame_ids):
        return None
    if len(joint_names) != len(parents) or not joint_names:
        return None
    try:
        normalized_parents = [int(value) for value in parents]
    except (TypeError, ValueError):
        return None
    if normalized_parents[0] != -1 or any(
        parent_index < 0 or parent_index >= joint_index
        for joint_index, parent_index in enumerate(normalized_parents[1:], start=1)
    ):
        return None
    expected_width = len(joint_names) * 3
    if any(not isinstance(row, list) or len(row) != expected_width for row in pose_rows):
        return None
    try:
        source_fps = float(source.get("fps") or clip.fps)
        normalized_frame_ids = [int(value) for value in frame_ids]
    except (TypeError, ValueError):
        return None
    if not math.isfinite(source_fps) or source_fps <= 0.0:
        return None
    if len(set(normalized_frame_ids)) != len(normalized_frame_ids):
        return None
    first_frame_id = normalized_frame_ids[0]
    crop_metadata = (
        reference.metadata.get("inferenceContextCrop")
        if isinstance(reference.metadata, dict)
        else None
    )
    try:
        source_time_offset = float(
            crop_metadata.get("retainedInputStartSeconds", 0.0)
            if isinstance(crop_metadata, dict)
            else 0.0
        )
    except (TypeError, ValueError):
        return None
    cleanup_metadata = (
        clip.metadata.get("cleanup") if isinstance(clip.metadata, dict) else None
    )
    try:
        trimmed_start_frames = int(
            cleanup_metadata.get("trimmedStartFrames", 0)
            if isinstance(cleanup_metadata, dict)
            else 0
        )
    except (TypeError, ValueError):
        return None
    if trimmed_start_frames < 0:
        return None
    expected_frame_ids = [
        first_frame_id
        + int(round(source_time_offset * source_fps))
        + trimmed_start_frames
        + int(round(frame.time_sec * source_fps))
        for frame in clip.frames
    ]
    pose_index_by_frame_id = {
        frame_id: index for index, frame_id in enumerate(normalized_frame_ids)
    }
    if any(frame_id not in pose_index_by_frame_id for frame_id in expected_frame_ids):
        return None
    reference_frame_by_time_index = {
        int(round(frame.time_sec * source_fps)): frame for frame in reference.frames
    }
    expected_reference_time_indices = [
        trimmed_start_frames + int(round(frame.time_sec * source_fps))
        for frame in clip.frames
    ]
    if any(
        time_index not in reference_frame_by_time_index
        for time_index in expected_reference_time_indices
    ):
        return None
    selected_pose_rows = [
        pose_rows[pose_index_by_frame_id[frame_id]] for frame_id in expected_frame_ids
    ]
    selected_reference_frames = [
        reference_frame_by_time_index[time_index]
        for time_index in expected_reference_time_indices
    ]
    reference_joint_names = sorted(
        {
            spec[field]
            for spec in SMPL_RENDER_TWIST_SPECS
            for field in ("start", "end", "referenceFrom", "referenceTo")
        }
    )
    return {
        "encoding": source.get("poseEncoding"),
        "units": source.get("poseUnits"),
        "jointNames": joint_names,
        "jointParents": normalized_parents,
        "frameIds": expected_frame_ids,
        "poseAxisAngle": selected_pose_rows,
        "twistSpecs": SMPL_RENDER_TWIST_SPECS,
        "referenceFrames": [
            {
                joint_name: frame.joints[joint_name]
                for joint_name in reference_joint_names
                if joint_name in frame.joints
            }
            for frame in selected_reference_frames
        ],
        "orientationMode": "position_reconciled_bone_twist",
        "outputRotationDegrees": float(source.get("outputRotationDegrees") or 0.0),
    }


def _build_preview_comparison_frames(source_clip: MotionClip, preview_clip: MotionClip) -> list[dict[str, object]]:
    metadata = source_clip.metadata if isinstance(source_clip.metadata, dict) else {}
    refinement = metadata.get("structuralRefinement")
    if not isinstance(refinement, dict):
        return []
    input_frames = refinement.get("inputFrames")
    if not isinstance(input_frames, list) or len(input_frames) != preview_clip.frame_count:
        return []
    frames: list[MotionFrame] = []
    for item in input_frames:
        if not isinstance(item, dict):
            return []
        joints_payload = item.get("joints")
        if not isinstance(joints_payload, dict):
            return []
        joints = {
            str(joint_name): (float(point[0]), float(point[1]), float(point[2]))
            for joint_name, point in joints_payload.items()
            if isinstance(point, list) and len(point) >= 3
        }
        frames.append(MotionFrame(time_sec=float(item.get("timeSec", 0.0)), joints=joints,
                                  source_time_sec=(float(item["sourceTimeSec"]) if item.get("sourceTimeSec") is not None else None),
                                  source_frame_index=(int(item["sourceFrameIndex"]) if item.get("sourceFrameIndex") is not None else None),
                                  inference_frame_index=(int(item["inferenceFrameIndex"]) if item.get("inferenceFrameIndex") is not None else None)))
    frames = _stabilize_preview_comparison_frames(
        source_frames=frames,
        preview_clip=preview_clip,
        refinement=refinement,
    )
    comparison_clip = _center_preview_clip_for_render(refine_motion_clip_for_preview(
        MotionClip(
            fps=source_clip.fps,
            joint_names=source_clip.joint_names,
            frames=frames,
            source=source_clip.source,
            metadata={
                key: value
                for key, value in source_clip.metadata.items()
                if key != "structuralRefinement"
            },
        )
    ))
    return [
        {
            "frameIndex": index,
            "timeSec": frame.time_sec,
            **({"sourceFrameIndex": frame.source_frame_index}
               if frame.source_frame_index is not None else {}),
            **({"sourceTimeSec": frame.source_time_sec}
               if frame.source_time_sec is not None else {}),
            **({"inferenceFrameIndex": frame.inference_frame_index}
               if frame.inference_frame_index is not None else {}),
            "joints": frame.joints,
        }
        for index, frame in enumerate(comparison_clip.frames)
    ]


def _build_preview_raw_comparison_frames(source_clip: MotionClip) -> list[dict[str, object]]:
    metadata = source_clip.metadata if isinstance(source_clip.metadata, dict) else {}
    refinement = metadata.get("structuralRefinement")
    if not isinstance(refinement, dict):
        return []
    input_frames = refinement.get("inputFrames")
    if not isinstance(input_frames, list):
        return []
    raw_frames: list[dict[str, object]] = []
    for index, item in enumerate(input_frames):
        if not isinstance(item, dict):
            return []
        joints_payload = item.get("joints")
        if not isinstance(joints_payload, dict):
            return []
        raw_frames.append({
            "frameIndex": index,
            "timeSec": float(item.get("timeSec", 0.0)),
            **({"sourceFrameIndex": int(item["sourceFrameIndex"])}
               if item.get("sourceFrameIndex") is not None else {}),
            **({"sourceTimeSec": float(item["sourceTimeSec"])}
               if item.get("sourceTimeSec") is not None else {}),
            **({"inferenceFrameIndex": int(item["inferenceFrameIndex"])}
               if item.get("inferenceFrameIndex") is not None else {}),
            "joints": {
                str(joint_name): (float(point[0]), float(point[1]), float(point[2]))
                for joint_name, point in joints_payload.items()
                if isinstance(point, list) and len(point) >= 3
            },
        })
    return raw_frames


def _stabilize_preview_comparison_frames(
    *,
    source_frames: list[MotionFrame],
    preview_clip: MotionClip,
    refinement: dict[str, object],
) -> list[MotionFrame]:
    dominant_profile = refinement.get("dominantProfile")
    dominant_groups_payload = dominant_profile.get("dominantGroups") if isinstance(dominant_profile, dict) else None
    dominant_groups = {
        str(group)
        for group in dominant_groups_payload
        if isinstance(group, str)
    } if isinstance(dominant_groups_payload, list) else set()
    specs = _comparison_dominant_local_motion_specs(dominant_groups)
    if not specs or len(source_frames) != preview_clip.frame_count:
        return source_frames

    stabilized_frames: list[MotionFrame] = []
    for source_frame, preview_frame in zip(source_frames, preview_clip.frames):
        joints = dict(preview_frame.joints)
        for anchor_joint, child_joints in specs:
            stable_anchor = preview_frame.joints.get(anchor_joint)
            source_anchor = source_frame.joints.get(anchor_joint)
            if stable_anchor is None or source_anchor is None:
                continue
            for child_joint in child_joints:
                source_child = source_frame.joints.get(child_joint)
                if source_child is None:
                    continue
                joints[child_joint] = (
                    stable_anchor[0] + source_child[0] - source_anchor[0],
                    stable_anchor[1] + source_child[1] - source_anchor[1],
                    stable_anchor[2] + source_child[2] - source_anchor[2],
                )
        stabilized_frames.append(MotionFrame(time_sec=source_frame.time_sec, joints=joints,
                                             source_time_sec=source_frame.source_time_sec,
                                             source_frame_index=source_frame.source_frame_index, inference_frame_index=source_frame.inference_frame_index))
    return stabilized_frames


def _comparison_dominant_local_motion_specs(dominant_groups: set[str]) -> list[tuple[str, tuple[str, ...]]]:
    specs: list[tuple[str, tuple[str, ...]]] = []
    if "arms" in dominant_groups:
        specs.extend((
            ("left_shoulder", ("left_elbow", "left_wrist", "left_hand")),
            ("right_shoulder", ("right_elbow", "right_wrist", "right_hand")),
        ))
    if "legs" in dominant_groups:
        specs.extend((
            ("left_hip", ("left_knee", "left_ankle", "left_foot")),
            ("right_hip", ("right_knee", "right_ankle", "right_foot")),
        ))
    return specs


def write_preview_debug_json(path: Path, clip: MotionClip) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fixed_root = bool(clip.metadata.get("upstream") == "gvhmr") if isinstance(clip.metadata, dict) else False
    translation_track = _build_preview_translation_track(clip.frames, _find_root_joint(clip))
    frames_payload = []
    for index, frame in enumerate(clip.frames):
        translation = translation_track[index] if fixed_root and index < len(translation_track) else (0.0, 0.0, 0.0)
        rendered_joints = {
            joint_name: (
                point[0] - translation[0],
                point[1] - translation[1],
                point[2] - translation[2],
            )
            for joint_name, point in frame.joints.items()
        }
        frames_payload.append(
            {
                "frameIndex": index,
                "timeSec": frame.time_sec,
                "translationApplied": translation,
                "sourceJoints": frame.joints,
                "renderedJoints": rendered_joints,
            }
        )
    payload = {
        "fps": clip.fps,
        "frameCount": clip.frame_count,
        "fixedRootApplied": fixed_root,
        "jointNames": clip.joint_names,
        "frames": frames_payload,
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def write_wear_skeleton_json(
    path: Path,
    clip: MotionClip,
    *,
    title: str,
    selected_loop_index: int | None = None,
    lock_y_drift: bool = False,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = build_wear_skeleton_payload(
        clip,
        title=title,
        selected_loop_index=selected_loop_index,
        lock_y_drift=lock_y_drift,
    )
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def build_wear_skeleton_payload(
    clip: MotionClip,
    *,
    title: str,
    selected_loop_index: int | None = None,
    lock_y_drift: bool = False,
) -> dict[str, object]:
    raw_motion_review = _clip_requests_raw_motion_render(clip)
    preserve_horizontal_travel = _clip_has_authoritative_horizontal_travel(clip)
    lock_root_translation = not raw_motion_review and not preserve_horizontal_travel
    preview_clip = _center_preview_clip_for_render(_prepare_preview_clip(clip))
    detected_loops = _detect_preview_loops(preview_clip)
    resolved_loop_index = (
        -1
        if selected_loop_index is None and raw_motion_review
        else 0
        if selected_loop_index is None and detected_loops
        else -1
        if selected_loop_index is None
        else selected_loop_index
    )
    if not detected_loops and resolved_loop_index == 0:
        # Some synthetic/unit-test motion clips are loop-like but may fail to
        # be detected by the heuristic loop detector. If the caller explicitly
        # requests loop index 0, fall back to a full-clip loop.
        detected_loops = [
            {
                "startFrame": 0,
                "endFrame": max(0, preview_clip.frame_count - 1),
                "label": "Full clip",
            }
        ]
    if resolved_loop_index < -1 or resolved_loop_index >= len(detected_loops):
        raise ValueError(
            f"selected_loop_index must be -1 or between 0 and {len(detected_loops) - 1}; got {resolved_loop_index}"
        )
    selected_loop = detected_loops[resolved_loop_index] if resolved_loop_index >= 0 else None
    active_start_frame = int(selected_loop["startFrame"]) if selected_loop is not None else 0
    active_end_frame = int(selected_loop["endFrame"]) if selected_loop is not None else max(0, preview_clip.frame_count - 1)
    active_frames = preview_clip.frames[active_start_frame:active_end_frame + 1]
    active_source_start_frame = active_frames[0].source_frame_index if active_frames else None
    active_source_end_frame = active_frames[-1].source_frame_index if active_frames else None
    auto_alignment = _compute_preview_auto_alignment(
        active_frames, preserve_world_up=_clip_has_explicit_render_floor(preview_clip))
    root_joint = _find_root_joint(preview_clip)
    active_root_anchor = None if raw_motion_review else _compute_stable_root_anchor(active_frames, root_joint)
    transformed_frames = _build_wear_transformed_frames(
        active_frames=active_frames,
        root_joint=root_joint,
        active_root_anchor=active_root_anchor,
        auto_alignment=auto_alignment,
        lock_y_drift=lock_y_drift,
        lock_root_translation=lock_root_translation,
    )
    bounds = _compute_transformed_joint_bounds(transformed_frames)
    scene_origin = _bounds_center(bounds)
    centered_frames = _subtract_scene_origin_from_frames(transformed_frames, scene_origin)
    centered_frames, wear_coordinate_normalization = _normalize_wear_skeleton_export_coordinates(
        centered_frames,
        remove_scene_inversion=False,
    )
    centered_frames, baked_sagittal_plane_alignment = _align_baked_sagittal_plane_to_grid_axis(
        centered_frames,
    )
    if preserve_horizontal_travel:
        centered_frames, travel_roll_leveling = _level_baked_travel_roll(
            centered_frames,
            baked_sagittal_plane_alignment,
        )
        baked_sagittal_plane_alignment["travelRollLeveling"] = travel_roll_leveling
    render_floor_y = _authoritative_baked_render_floor_y(
        clip,
        centered_frames,
        active_start_frame=active_start_frame,
    )
    if _clip_has_explicit_render_floor(preview_clip):
        plane = preview_clip.metadata["ground"]["renderGroundPlane"]
        render_floor_y = -float(plane["offset"]) / float(plane["normal"][1]) - scene_origin[1]
        if wear_coordinate_normalization.get("transform") == "rotate_x_pi":
            render_floor_y = -render_floor_y
    elevated_support_surfaces = _authoritative_baked_elevated_support_surfaces(
        clip,
        centered_frames,
        active_start_frame=active_start_frame,
    )
    centered_bounds = _compute_transformed_joint_bounds(centered_frames)
    active_duration = (
        active_frames[-1].time_sec - active_frames[0].time_sec
        if len(active_frames) >= 2
        else 0.0
    )
    native_foot_geometry = _preview_native_foot_geometry(clip, _baked_wear_payload_metadata(clip))
    return {
        "schemaVersion": 1,
        "kind": "wearPreviewSkeleton",
        "title": title,
        "source": {
            "fps": preview_clip.fps,
            "frameCount": preview_clip.frame_count,
            "activeStartFrame": active_source_start_frame,
            "activeEndFrame": active_source_end_frame,
        },
        "fps": preview_clip.fps,
        "jointNames": preview_clip.joint_names,
        "rootJoint": root_joint,
        "groundContactMode": _clip_ground_contact_mode(clip),
        "renderFloorY": render_floor_y,
        "renderFloorSource": (
            (preview_clip.metadata.get("ground") or {}).get("renderSource")
            if _clip_has_explicit_render_floor(preview_clip) else None
        ),
        "elevatedSupportSurfaces": elevated_support_surfaces,
        "bakedPreviewConfiguration": {
            "autoWorldAlignment": True,
            "lockGlobalRootDrift": lock_root_translation,
            "preserveAuthoritativeHorizontalTravel": preserve_horizontal_travel,
            "lockYDrift": lock_y_drift,
            "invertScene": False,
            "canonicalWorldUp": True,
            "wearCoordinateNormalization": wear_coordinate_normalization,
            "selectedLoopIndex": resolved_loop_index,
            "rawReconstructionPassthrough": raw_motion_review,
        },
        "loop": {
            "enabled": selected_loop is not None,
            "sourceStartFrame": active_source_start_frame,
            "sourceEndFrame": active_source_end_frame,
            "durationSec": active_duration,
        },
        "bounds": _serialize_bounds(centered_bounds),
        "frames": centered_frames,
        **({"nativeFootGeometry": native_foot_geometry} if native_foot_geometry is not None else {}),
    }


def _preview_native_foot_geometry(
    clip: MotionClip,
    baked_wear_payload: dict[str, object] | None,
) -> dict[str, object] | None:
    """Serialize only explicitly qualified native geometry; raw promotion is preview-owned."""
    from .native_foot_geometry import native_foot_geometry_from_prior, validated_native_foot_geometry

    if isinstance(baked_wear_payload, dict):
        if "nativeFootGeometry" in baked_wear_payload:
            geometry = validated_native_foot_geometry(baked_wear_payload.get("nativeFootGeometry"))
            if geometry is None:
                raise ValueError("Baked nativeFootGeometry is present but invalid.")
            return geometry
        # A baked payload that carries a qualified prior but has not yet serialized
        # the derived block must render the same native shoe the generator uses;
        # otherwise the generic shoe's sole plane passes through the ankle bone and
        # the ankle joint cap renders below the sole. Promote only the qualified
        # prior through the shared converter, never an arbitrary dict.
        return native_foot_geometry_from_prior(baked_wear_payload.get("sourceFootMarkerPrior"))
    metadata = clip.metadata if isinstance(clip.metadata, dict) else {}
    reconstruction = metadata.get("reconstruction")
    prior = reconstruction.get("footMarkerPrior") if isinstance(reconstruction, dict) else None
    return native_foot_geometry_from_prior(prior)


def detect_preview_loops_for_clip(clip: MotionClip) -> list[dict[str, object]]:
    preview_clip = _center_preview_clip_for_render(_prepare_preview_clip(clip))
    return [
        {
            **loop,
            "autoAlignment": _serialize_preview_rotations(
                _compute_preview_auto_alignment(
                    preview_clip.frames[loop["startFrame"]: loop["endFrame"] + 1],
                    preserve_world_up=_clip_has_explicit_render_floor(preview_clip))
            ),
        }
        for loop in _detect_preview_loops(preview_clip)
    ]


def _build_wear_transformed_frames(
    *,
    active_frames: list[MotionFrame],
    root_joint: str | None,
    active_root_anchor: tuple[float, float, float] | None,
    auto_alignment: list[tuple[tuple[float, float, float], float]],
    lock_y_drift: bool,
    lock_root_translation: bool,
) -> list[dict[str, object]]:
    if not active_frames:
        return []
    active_start_time = active_frames[0].time_sec
    transformed_frames: list[dict[str, object]] = []
    for index, frame in enumerate(active_frames):
        translation = (
            _fixed_root_translation(frame, root_joint, active_root_anchor, lock_y_drift=lock_y_drift)
            if lock_root_translation
            else (0.0, 0.0, 0.0)
        )
        transformed_joints = {}
        for joint_name, point in frame.joints.items():
            translated = (
                point[0] - translation[0],
                point[1] - translation[1],
                point[2] - translation[2],
            )
            transformed = _apply_rotations_to_point(translated, auto_alignment)
            transformed_joints[joint_name] = _point_to_list(transformed)
        transformed_frames.append(
            {
                "frameIndex": index,
                **({"sourceFrameIndex": frame.source_frame_index}
                   if frame.source_frame_index is not None else {}),
                **({"inferenceFrameIndex": frame.inference_frame_index}
                   if frame.inference_frame_index is not None else {}),
                "timeSec": frame.time_sec - active_start_time,
                **({"sourceTimeSec": frame.source_time_sec}
                   if frame.source_time_sec is not None else {}),
                "rootTranslationApplied": _point_to_list(translation),
                # Pre-IK reference in the SAME export world frame as "joints":
                # the controlled fit and the pre-fit fidelity probe compare the
                # two fields directly, and the placement registration restores
                # this shared frame. Paired-hand metrics used by the raw-RECONSTRUCTION
                # validator are invariant to these rigid transforms.
                "sourceJoints": dict(transformed_joints),
                # This exporter performs rigid placement only. Retain its
                # pre-fit basis just as the browser bake does, before any
                # downstream body/contact correction can change joints.
                "cameraPlacementReferenceJoints": {
                    name: list(point) for name, point in transformed_joints.items()
                },
                "joints": transformed_joints,
                **({"boneSides": {
                    key: _point_to_list(_apply_rotations_to_point(tuple(axis), auto_alignment))
                    for key, axis in frame.bone_sides.items()
                    if _is_serialized_point(axis)
                }} if frame.bone_sides else {}),
                **({"boneSideProvenance": dict(frame.bone_side_provenance)}
                   if frame.bone_side_provenance else {}),
            }
        )
    return transformed_frames


def _compute_root_anchor(
    frames: list[MotionFrame],
    root_joint: str | None,
) -> tuple[float, float, float] | None:
    root_points = [
        root_point
        for root_point in (_frame_root_point(frame, root_joint) for frame in frames)
        if root_point is not None
    ]
    if not root_points:
        return None
    return (
        sum(point[0] for point in root_points) / len(root_points),
        sum(point[1] for point in root_points) / len(root_points),
        sum(point[2] for point in root_points) / len(root_points),
    )


def _compute_stable_root_anchor(
    frames: list[MotionFrame],
    root_joint: str | None,
) -> tuple[float, float, float] | None:
    root_points = [
        root_point
        for root_point in (_frame_stable_root_point(frame, root_joint) for frame in frames)
        if root_point is not None
    ]
    if not root_points:
        return None
    return (
        sum(point[0] for point in root_points) / len(root_points),
        sum(point[1] for point in root_points) / len(root_points),
        sum(point[2] for point in root_points) / len(root_points),
    )


def _fixed_root_translation(
    frame: MotionFrame,
    root_joint: str | None,
    active_root_anchor: tuple[float, float, float] | None,
    *,
    lock_y_drift: bool,
) -> tuple[float, float, float]:
    if active_root_anchor is None:
        return (0.0, 0.0, 0.0)
    root_point = _frame_stable_root_point(frame, root_joint)
    if root_point is None:
        return (0.0, 0.0, 0.0)
    root_translation = (
        root_point[0] - active_root_anchor[0],
        root_point[1] - active_root_anchor[1] if lock_y_drift else 0.0,
        root_point[2] - active_root_anchor[2],
    )
    if _is_horizontal_torso_frame(frame):
        return (
            _clamp_preview_root_translation(root_translation[0], 0.06),
            _clamp_preview_root_translation(root_translation[1], 0.018) if lock_y_drift else 0.0,
            _clamp_preview_root_translation(root_translation[2], 0.06),
        )
    return root_translation


def _clamp_preview_root_translation(value: float, limit: float) -> float:
    if value > limit:
        return limit
    if value < -limit:
        return -limit
    return value


def _compute_transformed_joint_bounds(frames: list[dict[str, object]]) -> dict[str, float]:
    min_x = math.inf
    min_y = math.inf
    min_z = math.inf
    max_x = -math.inf
    max_y = -math.inf
    max_z = -math.inf
    for frame in frames:
        joints = frame.get("joints")
        if not isinstance(joints, dict):
            continue
        for point in joints.values():
            if not _is_serialized_point(point):
                continue
            x, y, z = float(point[0]), float(point[1]), float(point[2])
            min_x = min(min_x, x)
            min_y = min(min_y, y)
            min_z = min(min_z, z)
            max_x = max(max_x, x)
            max_y = max(max_y, y)
            max_z = max(max_z, z)
    if not all(math.isfinite(value) for value in (min_x, min_y, min_z, max_x, max_y, max_z)):
        return {
            "minX": -0.5,
            "maxX": 0.5,
            "minY": -0.5,
            "maxY": 0.5,
            "minZ": -0.5,
            "maxZ": 0.5,
        }
    return {
        "minX": min_x,
        "maxX": max_x,
        "minY": min_y,
        "maxY": max_y,
        "minZ": min_z,
        "maxZ": max_z,
    }


def _bounds_center(bounds: dict[str, float]) -> tuple[float, float, float]:
    return (
        (bounds["minX"] + bounds["maxX"]) * 0.5,
        (bounds["minY"] + bounds["maxY"]) * 0.5,
        (bounds["minZ"] + bounds["maxZ"]) * 0.5,
    )


def _map_frame_joint_fields(
    frame: dict[str, object],
    transform,
    fields: tuple[str, ...] = ("joints", "sourceJoints", "cameraPlacementReferenceJoints"),
) -> dict[str, object]:
    """Apply one rigid point transform to every exported per-frame joint field.

    ``sourceJoints`` must stay in the same world frame as ``joints``: the
    pre-fit fidelity probe and the controlled fit retarget compare them, and
    the placement registration restores that shared frame from
    ``cameraPlacementReferenceJoints``. Keeping raw pre-preview coordinates
    there silently desynchronizes the fields whenever alignment applies a
    yaw (GVHMR gravity-world headings make this large), which corrupts every
    cross-field comparison downstream.
    """
    mapped = dict(frame)
    for field in fields:
        joints = frame.get(field)
        if isinstance(joints, dict):
            mapped[field] = {
                joint_name: _point_to_list(transform(point))
                for joint_name, point in joints.items()
                if _is_serialized_point(point)
            }
    bone_sides = frame.get("boneSides")
    if isinstance(bone_sides, dict):
        transformed_origin = transform((0.0, 0.0, 0.0))
        mapped["boneSides"] = {
            key: [float(value) - float(origin) for value, origin in zip(transform(axis), transformed_origin)]
            for key, axis in bone_sides.items()
            if _is_serialized_point(axis)
        }
    return mapped


def _subtract_scene_origin_from_frames(
    frames: list[dict[str, object]],
    scene_origin: tuple[float, float, float],
) -> list[dict[str, object]]:
    centered_frames: list[dict[str, object]] = []
    for frame in frames:
        centered_frames.append(
            _map_frame_joint_fields(
                frame,
                lambda point: (
                    float(point[0]) - scene_origin[0],
                    float(point[1]) - scene_origin[1],
                    float(point[2]) - scene_origin[2],
                ),
            )
        )
    return centered_frames


def _normalize_wear_skeleton_export_coordinates(
    frames: list[dict[str, object]],
    *,
    remove_scene_inversion: bool,
) -> tuple[list[dict[str, object]], dict[str, object]]:
    anatomy_requires_correction = _wear_skeleton_requires_world_up_correction(frames)
    if not remove_scene_inversion and not anatomy_requires_correction:
        return frames, {
            "canonicalWorldUp": True,
            "sceneInversionRemoved": False,
            "transform": "none",
        }

    normalized_frames: list[dict[str, object]] = []
    for frame in frames:
        normalized_frames.append(
            _map_frame_joint_fields(
                frame,
                lambda point: (float(point[0]), -float(point[1]), -float(point[2])),
            )
        )

    return normalized_frames, {
        "canonicalWorldUp": True,
        "sceneInversionRemoved": True,
        "transform": "rotate_x_pi",
        "reason": (
            "corrected_anatomically_inverted_wear_coordinates"
            if anatomy_requires_correction and not remove_scene_inversion
            else "removed_display_scene_inversion_from_wear_coordinates"
        ),
    }


def _wear_skeleton_requires_world_up_correction(
    frames: list[dict[str, object]],
) -> bool:
    """Detect a strongly inverted upright body without guessing on horizontal poses."""
    normalized_head_to_feet: list[float] = []
    for frame in frames:
        joints = frame.get("joints")
        if not isinstance(joints, dict):
            continue
        head = joints.get("head")
        pelvis = joints.get("pelvis")
        neck = joints.get("neck") or joints.get("spine3") or head
        if _is_serialized_point(pelvis) and _is_serialized_point(neck):
            torso = [float(neck[axis]) - float(pelvis[axis]) for axis in range(3)]
            torso_length = math.sqrt(sum(value * value for value in torso))
            if torso_length > 1e-8 and abs(torso[1]) / torso_length < 0.55:
                continue
        feet = [joints.get("left_foot"), joints.get("right_foot")]
        valid_feet = [point for point in feet if _is_serialized_point(point)]
        if not _is_serialized_point(head) or not valid_feet:
            continue
        frame_points = [point for point in joints.values() if _is_serialized_point(point)]
        if not frame_points:
            continue
        height = max(float(point[1]) for point in frame_points) - min(
            float(point[1]) for point in frame_points
        )
        if height <= 1e-6:
            continue
        feet_y = sum(float(point[1]) for point in valid_feet) / len(valid_feet)
        normalized_head_to_feet.append((float(head[1]) - feet_y) / height)
    return bool(
        normalized_head_to_feet
        and statistics.median(normalized_head_to_feet) < -0.25
    )


def _align_baked_sagittal_plane_to_grid_axis(
    frames: list[dict[str, object]],
) -> tuple[list[dict[str, object]], dict[str, object]]:
    alignment = _estimate_baked_sagittal_plane_alignment(frames)
    if not bool(alignment.get("applied")):
        return frames, alignment

    rotation_sequence_value = alignment.get("rotationSequence")
    rotation_sequence = (
        [step for step in rotation_sequence_value if isinstance(step, dict)]
        if isinstance(rotation_sequence_value, list)
        else [
            {
                "axis": alignment.get("rotationAxis", [0.0, 1.0, 0.0]),
                "radians": alignment.get("rotationRadians", alignment.get("yawRadians", 0.0)),
            }
        ]
    )
    pivot_value = alignment.get("pivot")
    pivot = (
        (
            float(pivot_value[0]),
            float(pivot_value[1]),
            float(pivot_value[2]),
        )
        if _is_serialized_point(pivot_value)
        else (0.0, 0.0, 0.0)
    )
    def _rotate_point_around_pivot(point):
        centered = (
            float(point[0]) - pivot[0],
            float(point[1]) - pivot[1],
            float(point[2]) - pivot[2],
        )
        rotated = centered
        for rotation_step in rotation_sequence:
            axis_value = rotation_step.get("axis")
            axis = (
                (float(axis_value[0]), float(axis_value[1]), float(axis_value[2]))
                if _is_serialized_point(axis_value)
                else (0.0, 1.0, 0.0)
            )
            rotated = _rotate_point(
                rotated,
                axis=axis,
                angle=float(rotation_step.get("radians", 0.0)),
            )
        return (
            rotated[0] + pivot[0],
            rotated[1] + pivot[1],
            rotated[2] + pivot[2],
        )

    rotated_frames: list[dict[str, object]] = []
    for frame in frames:
        rotated_frames.append(_map_frame_joint_fields(frame, _rotate_point_around_pivot))
    return rotated_frames, alignment


def _level_baked_travel_roll(
    frames: list[dict[str, object]],
    sagittal_alignment: dict[str, object],
) -> tuple[list[dict[str, object]], dict[str, object]]:
    raw_vertical = sagittal_alignment.get("verticalNormalComponentIgnored")
    if not isinstance(raw_vertical, (int, float)) or not math.isfinite(raw_vertical):
        return frames, {"applied": False, "reason": "torso_roll_unavailable"}
    vertical = max(-1.0, min(1.0, float(raw_vertical)))
    horizontal = math.sqrt(max(0.0, 1.0 - vertical * vertical))
    roll_radians = math.atan2(vertical, horizontal)
    if abs(math.degrees(roll_radians)) < BAKED_SAGITTAL_PLANE_ALIGNMENT_MIN_DEGREES:
        return frames, {"applied": False, "reason": "already_level"}
    pivot = _bounds_center(_compute_transformed_joint_bounds(frames))
    rotated_frames: list[dict[str, object]] = []
    for frame in frames:
        rotated_frames.append(
            _map_frame_joint_fields(
                frame,
                lambda point: tuple(
                    value + offset
                    for value, offset in zip(
                        _rotate_point(
                            (
                                float(point[0]) - pivot[0],
                                float(point[1]) - pivot[1],
                                float(point[2]) - pivot[2],
                            ),
                            axis=(1.0, 0.0, 0.0),
                            angle=roll_radians,
                        ),
                        pivot,
                    )
                ),
            )
        )
    return rotated_frames, {
        "applied": True,
        "strategy": "rigid_median_torso_roll_leveling",
        "rollRadians": roll_radians,
        "rollDegrees": math.degrees(roll_radians),
        "pivot": _point_to_list(pivot),
    }


def _authoritative_baked_render_floor_y(
    clip: MotionClip,
    frames: list[dict[str, object]],
    *,
    active_start_frame: int,
) -> float | None:
    cleanup = clip.metadata.get("cleanup") if isinstance(clip.metadata, dict) else None
    contacts = cleanup.get("footContacts") if isinstance(cleanup, dict) else None
    if not isinstance(contacts, list) or not frames:
        return None
    episodes: list[list[float]] = []
    active: list[float] = []
    for local_index, frame in enumerate(frames):
        source_index = active_start_frame + local_index
        state = contacts[source_index] if source_index < len(contacts) else None
        joint_names = state.get("contactJoints") if isinstance(state, dict) else None
        joints = frame.get("joints")
        heights = [
            float(joints[name][1]) - UNIFORM_CAPSULE_RADIUS
            for name in joint_names or []
            if isinstance(joints, dict) and name in joints and _is_serialized_point(joints[name])
        ]
        if heights:
            active.append(min(heights))
        elif active:
            episodes.append(active)
            active = []
    if active:
        episodes.append(active)
    if not episodes:
        return None
    root_joint = _find_root_joint(clip)
    first_joints = frames[0].get("joints")
    last_joints = frames[-1].get("joints")
    ends_higher = (
        root_joint is not None
        and isinstance(first_joints, dict)
        and isinstance(last_joints, dict)
        and _is_serialized_point(first_joints.get(root_joint))
        and _is_serialized_point(last_joints.get(root_joint))
        and float(last_joints[root_joint][1]) > float(first_joints[root_joint][1])
    )
    episode = episodes[0] if ends_higher else episodes[-1]
    return float(_median(episode))


def _authoritative_baked_elevated_support_surfaces(
    clip: MotionClip,
    frames: list[dict[str, object]],
    *,
    active_start_frame: int,
) -> list[dict[str, object]]:
    baked = clip.metadata.get('bakedWearPayload') if isinstance(clip.metadata, dict) else None
    if isinstance(baked, dict) and isinstance(baked.get('elevatedSupportSurfaces'), list):
        return json.loads(json.dumps(baked['elevatedSupportSurfaces']))
    cleanup = clip.metadata.get("cleanup") if isinstance(clip.metadata, dict) else None
    contacts = cleanup.get("footContacts") if isinstance(cleanup, dict) else None
    if not isinstance(contacts, list) or not frames:
        return []
    episodes: list[list[tuple[float, float, float]]] = []
    active: list[tuple[float, float, float]] = []
    for local_index, frame in enumerate(frames):
        source_index = active_start_frame + local_index
        state = contacts[source_index] if source_index < len(contacts) else None
        names = state.get("contactJoints") if isinstance(state, dict) else None
        joints = frame.get("joints")
        samples = [
            (
                float(joints[name][0]),
                float(joints[name][1]) - UNIFORM_CAPSULE_RADIUS,
                float(joints[name][2]),
            )
            for name in names or []
            if isinstance(joints, dict) and name in joints and _is_serialized_point(joints[name])
        ]
        if samples:
            active.extend(samples)
        elif active:
            episodes.append(active)
            active = []
    if active:
        episodes.append(active)
    if len(episodes) < 2:
        return []
    base_height = _median([sample[1] for sample in episodes[0]])
    bounds = _compute_transformed_joint_bounds(frames)
    body_height = max(0.001, bounds["maxY"] - bounds["minY"])
    surfaces: list[dict[str, object]] = []
    for episode in episodes[1:]:
        height = _median([sample[1] for sample in episode])
        # A distinct support surface must clear the base floor by a plausible
        # equipment height. Terminal contacts only a few centimeters up are
        # grounding noise on the same floor, not a box or bench, and emitting
        # them renders a slab the landing feet sink into.
        if height <= base_height + max(2.0 * UNIFORM_CAPSULE_RADIUS, 0.10):
            continue
        surfaces.append({
            "center": [
                _median([sample[0] for sample in episode]),
                height,
                _median([sample[2] for sample in episode]),
            ],
            "topY": height,
            "size": body_height * 0.45,
            "thickness": body_height * 0.035,
            "source": "terminal_contact_episode",
        })
    return surfaces[-1:]


def _sagittal_plane_alignment_base_payload(
    *,
    sample_count: int,
    normal_source: str,
    status: str,
) -> dict[str, object]:
    return {
        "enabled": True,
        "targetAxis": BAKED_SAGITTAL_PLANE_TARGET_AXIS,
        "targetForward": [BAKED_SAGITTAL_PLANE_TARGET_FORWARD[0], 0.0, BAKED_SAGITTAL_PLANE_TARGET_FORWARD[1]],
        "targetNormal": [BAKED_SAGITTAL_PLANE_TARGET_NORMAL[0], 0.0, BAKED_SAGITTAL_PLANE_TARGET_NORMAL[1]],
        "targetAxisMeaning": "body_sagittal_forward_axis",
        "normalSource": normal_source,
        "applied": False,
        "status": status,
        "sampleCount": sample_count,
    }


def _build_horizontal_normal_alignment_payload(
    frames: list[dict[str, object]],
    *,
    base_payload: dict[str, object],
    normal_x: float,
    normal_z: float,
    coherence: float,
    extra: dict[str, object] | None = None,
) -> dict[str, object]:
    normal_length = math.hypot(normal_x, normal_z)
    if normal_length <= 1e-5:
        return {
            **base_payload,
            "status": "ambiguous_alignment_normal",
            "coherence": coherence,
            **(extra or {}),
        }

    normal_x /= normal_length
    normal_z /= normal_length
    # RECONSTRUCTION/SMPL bilateral joints use the directed anatomical basis
    # forward = world-up x (right - left). Reversing this cross product
    # preserves the sagittal plane but makes the character face backward.
    forward_x = normal_z
    forward_z = -normal_x
    current_angle = math.atan2(forward_z, forward_x)
    target_angle = math.atan2(
        BAKED_SAGITTAL_PLANE_TARGET_FORWARD[1],
        BAKED_SAGITTAL_PLANE_TARGET_FORWARD[0],
    )
    yaw_radians = _normalize_signed_angle(current_angle - target_angle)
    target_direction = "+x"

    bounds = _compute_transformed_joint_bounds(frames)
    pivot = _bounds_center(bounds)
    applied = abs(math.degrees(yaw_radians)) >= BAKED_SAGITTAL_PLANE_ALIGNMENT_MIN_DEGREES
    return {
        **base_payload,
        "applied": applied,
        "status": "applied" if applied else "already_aligned",
        "targetDirection": target_direction,
        "yawRadians": yaw_radians if applied else 0.0,
        "yawDegrees": math.degrees(yaw_radians) if applied else 0.0,
        "horizontalNormalBefore": [normal_x, 0.0, normal_z],
        "horizontalForwardBefore": [forward_x, 0.0, forward_z],
        "horizontalNormalAfter": (
            [BAKED_SAGITTAL_PLANE_TARGET_NORMAL[0], 0.0, BAKED_SAGITTAL_PLANE_TARGET_NORMAL[1]]
            if applied
            else [normal_x, 0.0, normal_z]
        ),
        "horizontalForwardAfter": (
            [BAKED_SAGITTAL_PLANE_TARGET_FORWARD[0], 0.0, BAKED_SAGITTAL_PLANE_TARGET_FORWARD[1]]
            if applied
            else [forward_x, 0.0, forward_z]
        ),
        "pivot": _point_to_list(pivot),
        "coherence": coherence,
        **(extra or {}),
    }


def _build_full_normal_alignment_payload(
    frames: list[dict[str, object]],
    *,
    base_payload: dict[str, object],
    normal: tuple[float, float, float],
    coherence: float,
    extra: dict[str, object] | None = None,
) -> dict[str, object]:
    resolved_normal = _normalize(normal)
    if _vector_length(resolved_normal) <= 1e-5:
        return {
            **base_payload,
            "status": "ambiguous_alignment_normal",
            "coherence": coherence,
            **(extra or {}),
        }
    positive_target_normal = (
        BAKED_SAGITTAL_PLANE_TARGET_NORMAL[0],
        0.0,
        BAKED_SAGITTAL_PLANE_TARGET_NORMAL[1],
    )
    # A plane normal is undirected: n and -n describe the same sagittal plane.
    # Pick the antipode requiring the smaller rotation.  Forcing every normal
    # to +Z can turn an upright skeleton onto its side when the estimator
    # happens to return the equivalent -Z normal.
    target_sign = 1.0 if _dot(resolved_normal, positive_target_normal) >= 0.0 else -1.0
    target_normal = tuple(component * target_sign for component in positive_target_normal)
    rotation = _rotation_between_vectors(
        resolved_normal,
        target_normal,
        minimum_degrees=BAKED_SAGITTAL_PLANE_ALIGNMENT_MIN_DEGREES,
    )
    bounds = _compute_transformed_joint_bounds(frames)
    pivot = _bounds_center(bounds)
    horizontal_length = math.hypot(resolved_normal[0], resolved_normal[2])
    horizontal_normal = (
        [resolved_normal[0] / horizontal_length, 0.0, resolved_normal[2] / horizontal_length]
        if horizontal_length > 1e-5
        else [0.0, 0.0, 0.0]
    )
    facing_yaw_radians = math.pi if target_sign < 0.0 else 0.0
    applied = rotation is not None or facing_yaw_radians != 0.0
    rotation_axis, rotation_radians = rotation if rotation is not None else ((0.0, 1.0, 0.0), 0.0)
    rotation_sequence = []
    if rotation is not None:
        rotation_sequence.append(
            {"axis": _point_to_list(rotation_axis), "radians": rotation_radians, "reason": "level_sagittal_plane"}
        )
    if facing_yaw_radians != 0.0:
        rotation_sequence.append(
            {"axis": [0.0, 1.0, 0.0], "radians": facing_yaw_radians, "reason": "resolve_positive_x_facing"}
        )
    horizontal_forward = [horizontal_normal[2], 0.0, -horizontal_normal[0]]
    yaw_radians = _normalize_signed_angle(math.atan2(horizontal_forward[2], horizontal_forward[0]))
    return {
        **base_payload,
        "applied": applied,
        "status": "applied" if applied else "already_aligned",
        "targetDirection": "+x",
        "resolvedTargetNormal": _point_to_list(target_normal),
        "targetNormalSign": int(target_sign),
        "rotationSequence": rotation_sequence,
        "facingYawRadians": facing_yaw_radians,
        "facingYawDegrees": math.degrees(facing_yaw_radians),
        "rotationAxis": _point_to_list(rotation_axis),
        "rotationRadians": rotation_radians,
        "rotationDegrees": math.degrees(rotation_radians),
        "yawRadians": yaw_radians,
        "yawDegrees": math.degrees(yaw_radians),
        "normalBefore": _point_to_list(resolved_normal),
        "normalAfter": _point_to_list(positive_target_normal if applied else resolved_normal),
        "horizontalNormalBefore": horizontal_normal,
        "horizontalForwardBefore": horizontal_forward,
        "horizontalNormalAfter": [positive_target_normal[0], 0.0, positive_target_normal[2]] if applied else horizontal_normal,
        "horizontalForwardAfter": [1.0, 0.0, 0.0] if applied else horizontal_forward,
        "pivot": _point_to_list(pivot),
        "coherence": coherence,
        **(extra or {}),
    }


def _estimate_baked_movement_plane_alignment(
    frames: list[dict[str, object]],
) -> dict[str, object] | None:
    scale = _estimate_baked_skeleton_scale(frames)
    candidates: list[dict[str, object]] = []
    for label, joint_names, root_relative, priority in MOVEMENT_PLANE_ALIGNMENT_GROUPS:
        points = _baked_group_motion_track(frames, joint_names, root_relative=root_relative)
        candidate = _score_movement_plane_track(
            points,
            label=label,
            priority=priority,
            scale=scale,
        )
        if candidate is not None:
            candidates.append(candidate)
    for joint_name, root_relative, priority in MOVEMENT_PLANE_ALIGNMENT_JOINTS:
        points = _baked_joint_motion_track(frames, joint_name, root_relative=root_relative)
        candidate = _score_movement_plane_track(
            points,
            label=joint_name,
            priority=priority,
            scale=scale,
        )
        if candidate is not None:
            candidates.append(candidate)

    if not candidates:
        return None
    candidates.sort(key=lambda item: float(item["score"]), reverse=True)
    best = candidates[0]
    confidence = float(best["confidence"])
    if confidence < MOVEMENT_PLANE_ALIGNMENT_MIN_CONFIDENCE:
        return None

    direction = best["direction"]
    direction_x = float(direction[0])
    direction_z = float(direction[1])
    direction_length = math.hypot(direction_x, direction_z)
    if direction_length <= 1e-5:
        return None
    axis_x = direction_x / direction_length
    axis_z = direction_z / direction_length
    sample_count = int(best["sampleCount"])
    base_payload = _sagittal_plane_alignment_base_payload(
        sample_count=sample_count,
        normal_source="dominant_movement_plane",
        status="not_enough_movement_plane_evidence",
    )
    return _build_horizontal_normal_alignment_payload(
        frames,
        base_payload=base_payload,
        normal_x=axis_x,
        normal_z=axis_z,
        coherence=float(best["coherence"]),
        extra={
            "alignmentAxisSource": "dominant_movement_direction",
            "movementPlaneConfidence": confidence,
            "movementPlaneTrack": best["label"],
            "movementPlaneRangeRatio": float(best["rangeRatio"]),
            "movementPlaneHorizontalRange": float(best["horizontalRange"]),
            "movementPlaneDirection": [axis_x, 0.0, axis_z],
            "fallbackNormalSource": "robust_torso_bilateral_axis",
        },
    )


def _baked_group_motion_track(
    frames: list[dict[str, object]],
    joint_names: tuple[str, ...],
    *,
    root_relative: bool,
) -> list[tuple[float, float, float]]:
    raw_points: list[tuple[float, float, float] | None] = []
    for frame in frames:
        joints = frame.get("joints")
        if not isinstance(joints, dict):
            raw_points.append(None)
            continue
        points = [
            (float(point[0]), float(point[1]), float(point[2]))
            for joint_name in joint_names
            if _is_serialized_point(point := joints.get(joint_name))
        ]
        if not points:
            raw_points.append(None)
            continue
        point = _average_preview_points(points)
        root = joints.get("pelvis") if root_relative else None
        if _is_serialized_point(root):
            point = _subtract_points(point, (float(root[0]), float(root[1]), float(root[2])))
        raw_points.append(point)
    return [point for point in _smooth_motion_line_path(raw_points) if point is not None]


def _baked_joint_motion_track(
    frames: list[dict[str, object]],
    joint_name: str,
    *,
    root_relative: bool,
) -> list[tuple[float, float, float]]:
    raw_points: list[tuple[float, float, float] | None] = []
    for frame in frames:
        joints = frame.get("joints")
        if not isinstance(joints, dict):
            raw_points.append(None)
            continue
        point_value = joints.get(joint_name)
        if not _is_serialized_point(point_value):
            raw_points.append(None)
            continue
        point = (float(point_value[0]), float(point_value[1]), float(point_value[2]))
        root = joints.get("pelvis") if root_relative else None
        if _is_serialized_point(root):
            point = _subtract_points(point, (float(root[0]), float(root[1]), float(root[2])))
        raw_points.append(point)
    return [point for point in _smooth_motion_line_path(raw_points) if point is not None]


def _score_movement_plane_track(
    points: list[tuple[float, float, float]],
    *,
    label: str,
    priority: float,
    scale: float,
) -> dict[str, object] | None:
    if len(points) < 4:
        return None
    horizontal_samples = [(point[0], point[2]) for point in points]
    horizontal_direction = _principal_direction_2d(horizontal_samples)
    if horizontal_direction is None:
        return None
    horizontal_range = _point_track_range_2d(horizontal_samples)
    if horizontal_range <= 1e-6:
        return None
    range_ratio = horizontal_range / max(scale, 1e-6)
    if range_ratio < MOVEMENT_PLANE_ALIGNMENT_MIN_RANGE_RATIO:
        return None
    axis_range = _point_track_range_along_direction_2d(horizontal_samples, horizontal_direction)
    coherence = axis_range / max(horizontal_range, 1e-6)
    if coherence < MOVEMENT_PLANE_ALIGNMENT_MIN_COHERENCE:
        return None
    confidence = min(1.0, (range_ratio / 0.16) * 0.55 + coherence * 0.45)
    return {
        "label": label,
        "sampleCount": len(points),
        "direction": horizontal_direction,
        "horizontalRange": horizontal_range,
        "rangeRatio": range_ratio,
        "coherence": min(1.0, coherence),
        "confidence": min(1.0, confidence),
        "score": horizontal_range * coherence * max(0.0, priority),
    }


def _estimate_baked_skeleton_scale(frames: list[dict[str, object]]) -> float:
    lengths: list[float] = []
    for frame in frames:
        joints = frame.get("joints")
        if not isinstance(joints, dict):
            continue
        for first_name, second_name in (
            ("left_shoulder", "right_shoulder"),
            ("left_hip", "right_hip"),
            ("pelvis", "neck"),
            ("pelvis", "spine3"),
            ("left_hip", "left_knee"),
            ("right_hip", "right_knee"),
            ("left_knee", "left_ankle"),
            ("right_knee", "right_ankle"),
        ):
            first = joints.get(first_name)
            second = joints.get(second_name)
            if not _is_serialized_point(first) or not _is_serialized_point(second):
                continue
            lengths.append(
                _vector_length(
                    _subtract_points(
                        (float(second[0]), float(second[1]), float(second[2])),
                        (float(first[0]), float(first[1]), float(first[2])),
                    )
                )
            )
    meaningful_lengths = [length for length in lengths if length > 1e-5]
    if not meaningful_lengths:
        return 1.0
    return max(0.25, _median(meaningful_lengths) * 4.0)


def _point_track_range_2d(points: list[tuple[float, float]]) -> float:
    if len(points) < 2:
        return 0.0
    center_x = sum(point[0] for point in points) / len(points)
    center_z = sum(point[1] for point in points) / len(points)
    return max(math.hypot(point[0] - center_x, point[1] - center_z) for point in points) * 2.0


def _point_track_range_along_direction_2d(
    points: list[tuple[float, float]],
    direction: tuple[float, float],
) -> float:
    length = math.hypot(direction[0], direction[1])
    if len(points) < 2 or length <= 1e-8:
        return 0.0
    normalized = (direction[0] / length, direction[1] / length)
    projections = [
        point[0] * normalized[0] + point[1] * normalized[1]
        for point in points
    ]
    return max(projections) - min(projections)


def _estimate_baked_sagittal_plane_alignment(
    frames: list[dict[str, object]],
) -> dict[str, object]:
    frame_normals: list[tuple[float, float, float]] = []
    pair_sample_count = 0

    for frame in frames:
        joints = frame.get("joints")
        if not isinstance(joints, dict):
            continue
        frame_x = 0.0
        frame_y = 0.0
        frame_z = 0.0
        frame_weight = 0.0
        for left_name, right_name, pair_weight in BAKED_SAGITTAL_PLANE_ALIGNMENT_PAIRS:
            left = joints.get(left_name)
            right = joints.get(right_name)
            if not _is_serialized_point(left) or not _is_serialized_point(right):
                continue
            dx = float(right[0]) - float(left[0])
            dy = float(right[1]) - float(left[1])
            dz = float(right[2]) - float(left[2])
            length = math.sqrt(dx * dx + dy * dy + dz * dz)
            if length <= 1e-5:
                continue
            weight = float(pair_weight)
            frame_x += dx / length * weight
            frame_y += dy / length * weight
            frame_z += dz / length * weight
            frame_weight += weight
            pair_sample_count += 1
        frame_length = math.sqrt(frame_x * frame_x + frame_y * frame_y + frame_z * frame_z)
        if frame_weight > 0.0 and frame_length > 1e-5:
            frame_normals.append((frame_x / frame_length, frame_y / frame_length, frame_z / frame_length))

    base_payload = _sagittal_plane_alignment_base_payload(
        sample_count=len(frame_normals),
        normal_source="robust_torso_bilateral_axis",
        status="not_enough_torso_bilateral_evidence",
    )
    if not frame_normals:
        return base_payload

    robust_normal = _normalize(
        (
            _median([normal[0] for normal in frame_normals]),
            _median([normal[1] for normal in frame_normals]),
            _median([normal[2] for normal in frame_normals]),
        )
    )
    coherence = max(
        0.0,
        min(
            1.0,
            sum(_dot(robust_normal, normal) for normal in frame_normals)
            / len(frame_normals),
        ),
    )

    # The bilateral body axis can legitimately have a vertical component in
    # asymmetric poses (split squats, step-ups, reaches).  Sagittal alignment
    # is a camera-facing normalization, so it must preserve world-up instead
    # of rotating that anatomical asymmetry onto the ground plane.
    return _build_horizontal_normal_alignment_payload(
        frames,
        base_payload=base_payload,
        normal_x=robust_normal[0],
        normal_z=robust_normal[2],
        coherence=coherence,
        extra={
            "normalBefore": _point_to_list(robust_normal),
            "verticalNormalComponentIgnored": robust_normal[1],
            "estimator": "component_median_of_per_frame_3d_torso_axes",
            "pairSampleCount": pair_sample_count,
            "torsoPairs": [
                [left_name, right_name]
                for left_name, right_name, _ in BAKED_SAGITTAL_PLANE_ALIGNMENT_PAIRS
            ],
        },
    )


def _serialize_bounds(bounds: dict[str, float]) -> dict[str, object]:
    return {
        **{key: float(value) for key, value in bounds.items()},
        "center": _point_to_list(_bounds_center(bounds)),
        "size": [
            float(bounds["maxX"] - bounds["minX"]),
            float(bounds["maxY"] - bounds["minY"]),
            float(bounds["maxZ"] - bounds["minZ"]),
        ],
    }


def _point_to_list(point: tuple[float, float, float]) -> list[float]:
    return [float(point[0]), float(point[1]), float(point[2])]


def _serialize_bone_sides(values: dict[str, tuple[float, float, float]] | None) -> dict[str, list[float]]:
    if not isinstance(values, dict):
        return {}
    return {key: _point_to_list(axis) for key, axis in values.items() if _is_serialized_point(axis)}


def _is_serialized_point(value: object) -> bool:
    return isinstance(value, (list, tuple)) and len(value) >= 3


def refine_motion_clip_for_preview(clip: MotionClip) -> MotionClip:
    if _clip_is_preview_refined(clip):
        return clip
    return _apply_preview_refinement(clip)


def _prepare_preview_clip(clip: MotionClip) -> MotionClip:
    if (
        _clip_requests_raw_motion_render(clip)
        or _baked_wear_payload_metadata(clip) is not None
        or _clip_has_authoritative_video_floor_alignment(clip)
        or _clip_has_structural_refinement(clip)
    ):
        return clip
    return refine_motion_clip_for_preview(clip)


def _baked_wear_payload_metadata(clip: MotionClip) -> dict[str, object] | None:
    metadata = clip.metadata if isinstance(clip.metadata, dict) else {}
    baked = metadata.get("bakedWearPayload")
    return baked if isinstance(baked, dict) else None


def _clip_has_structural_refinement(clip: MotionClip) -> bool:
    metadata = clip.metadata if isinstance(clip.metadata, dict) else {}
    refinement = metadata.get("structuralRefinement")
    # `applied: false` means the structural stage intentionally retained the
    # source motion unchanged; it does not authorize the legacy preview stage
    # to make a second, unvalidated refinement attempt.
    return isinstance(refinement, dict) and bool(refinement.get("strategy"))


def _clip_requests_raw_motion_render(clip: MotionClip) -> bool:
    metadata = clip.metadata if isinstance(clip.metadata, dict) else {}
    motion_tuning = metadata.get("motionTuning")
    return isinstance(motion_tuning, dict) and motion_tuning.get("enabled") is False


def _clip_has_authoritative_video_floor_alignment(clip: MotionClip) -> bool:
    from exercise_motion_pkg.cleanup import clip_preserves_video_floor_orientation

    return clip_preserves_video_floor_orientation(clip)


def _clip_has_explicit_render_floor(clip: MotionClip) -> bool:
    from .ground import clip_has_render_floor_authority
    if not clip_has_render_floor_authority(clip):
        return False
    ground = clip.metadata.get("ground") if isinstance(clip.metadata, dict) else None
    plane = ground.get("renderGroundPlane") if isinstance(ground, dict) else None
    if not isinstance(plane, dict):
        return False
    normal = plane.get("normal")
    offset = plane.get("offset")
    return bool(_is_serialized_point(normal) and abs(float(normal[1])) >= 0.8
                and isinstance(offset, (int, float)) and math.isfinite(offset))


def _center_preview_clip_for_render(clip: MotionClip) -> MotionClip:
    if not clip.frames:
        return clip

    root_joint = _find_root_joint(clip)
    translation_track = _build_preview_translation_track(clip.frames, root_joint)
    min_x = math.inf
    min_y = math.inf
    min_z = math.inf
    max_x = -math.inf
    max_y = -math.inf
    max_z = -math.inf
    for frame_index, frame in enumerate(clip.frames):
        translation = translation_track[frame_index] if frame_index < len(translation_track) else (0.0, 0.0, 0.0)
        for point in frame.joints.values():
            x = point[0] - translation[0]
            y = point[1] - translation[1]
            z = point[2] - translation[2]
            min_x = min(min_x, x)
            min_y = min(min_y, y)
            min_z = min(min_z, z)
            max_x = max(max_x, x)
            max_y = max(max_y, y)
            max_z = max(max_z, z)

    if not all(math.isfinite(value) for value in (min_x, min_y, min_z, max_x, max_y, max_z)):
        return clip

    center = (
        (min_x + max_x) * 0.5,
        (min_y + max_y) * 0.5,
        (min_z + max_z) * 0.5,
    )
    centered_frames = [
        MotionFrame(
            time_sec=frame.time_sec,
            source_time_sec=frame.source_time_sec,
            source_frame_index=frame.source_frame_index,
                inference_frame_index=frame.inference_frame_index,
            joints={
                joint_name: (
                    point[0] - center[0],
                    point[1] - center[1],
                    point[2] - center[2],
                )
                for joint_name, point in frame.joints.items()
            },
            bone_sides=frame.bone_sides,
            bone_side_provenance=frame.bone_side_provenance,
        )
        for frame in clip.frames
    ]
    metadata = dict(clip.metadata)
    ground = metadata.get("ground")
    if isinstance(ground, dict):
        metadata["ground"] = _translate_ground_payload(ground, translation=center)
    metadata["previewCenterOffset"] = {
        "space": "fixed_root_motion_bounds",
        "point": list(center),
    }
    return MotionClip(
        fps=clip.fps,
        joint_names=clip.joint_names,
        frames=centered_frames,
        source=clip.source,
        metadata=metadata,
    )


def _clip_is_preview_refined(clip: MotionClip) -> bool:
    metadata = clip.metadata if isinstance(clip.metadata, dict) else {}
    refinement_metadata = metadata.get(PREVIEW_REFINEMENT_METADATA_KEY)
    return isinstance(refinement_metadata, dict) and bool(refinement_metadata.get("prepared"))


def _apply_preview_refinement(clip: MotionClip) -> MotionClip:
    flip_vertical = _preview_requires_vertical_flip(clip)
    frames = [_transform_frame_for_preview(frame, flip_vertical=flip_vertical) for frame in clip.frames]
    bone_length_reference_frames = frames
    frames = _suppress_preview_outlier_frames(frames)
    frames = _suppress_translation_bursts(frames)
    frames = _stabilize_unrealistic_segment_motion(frames)
    frames = _smooth_preview_frames(frames)
    frames, bilateral_symmetry = _stabilize_bilateral_joint_symmetry(frames)
    frames, horizontal_torso_stabilization = _stabilize_horizontal_rendered_torso_plane(frames)
    frames, bone_length_preservation = _preserve_preview_bone_lengths(
        frames,
        reference_frames=bone_length_reference_frames,
    )
    metadata = dict(clip.metadata)
    metadata[PREVIEW_REFINEMENT_METADATA_KEY] = {
        "prepared": True,
        "flipVerticalApplied": flip_vertical,
        "supportPlaneAligned": False,
        "motionLineAligned": False,
        "bilateralJointSymmetry": bilateral_symmetry,
        "horizontalRenderedTorsoPlaneStabilization": horizontal_torso_stabilization,
        "boneLengthPreservation": bone_length_preservation,
    }
    ground = metadata.get("ground")
    if isinstance(ground, dict):
        if flip_vertical:
            ground = _flip_ground_payload(ground)
        metadata["ground"] = ground
    return MotionClip(
        fps=clip.fps,
        joint_names=clip.joint_names,
        frames=frames,
        source=clip.source,
        metadata=metadata,
    )


def _frame_root_point(frame: MotionFrame, preferred_root_joint: str | None) -> tuple[float, float, float] | None:
    for candidate in (preferred_root_joint, "pelvis", "spine1"):
        if candidate is None:
            continue
        point = frame.joints.get(candidate)
        if point is not None:
            return point
    return None


def _frame_stable_root_point(frame: MotionFrame, preferred_root_joint: str | None) -> tuple[float, float, float] | None:
    if _is_horizontal_torso_frame(frame):
        points = [
            point
            for joint_name in (
                "pelvis",
                "left_hip",
                "right_hip",
                "spine1",
                "spine2",
                "spine3",
                "left_shoulder",
                "right_shoulder",
            )
            if (point := frame.joints.get(joint_name)) is not None
        ]
        if points:
            return (
                sum(point[0] for point in points) / len(points),
                sum(point[1] for point in points) / len(points),
                sum(point[2] for point in points) / len(points),
            )
    return _frame_root_point(frame, preferred_root_joint)


def _is_horizontal_torso_frame(frame: MotionFrame) -> bool:
    pelvis = frame.joints.get("pelvis")
    neck = frame.joints.get("neck") or frame.joints.get("spine3") or frame.joints.get("head")
    if pelvis is None or neck is None:
        return False
    spine = _subtract_points(neck, pelvis)
    length = math.sqrt(spine[0] * spine[0] + spine[1] * spine[1] + spine[2] * spine[2])
    if length <= 1e-8:
        return False
    return abs(spine[1] / length) < 0.55


def _build_preview_translation_track(
    frames: list[MotionFrame],
    preferred_root_joint: str | None = None,
) -> list[tuple[float, float, float]]:
    if not frames:
        return []
    base_root_point = _frame_root_point(frames[0], preferred_root_joint)
    if base_root_point is None:
        return [(0.0, 0.0, 0.0) for _ in frames]
    translations: list[tuple[float, float, float]] = []
    for frame in frames:
        root_point = _frame_root_point(frame, preferred_root_joint)
        if root_point is None:
            translations.append((0.0, 0.0, 0.0))
            continue
        translations.append((
            root_point[0] - base_root_point[0],
            0.0,
            root_point[2] - base_root_point[2],
        ))
    return translations


def _preview_requires_vertical_flip(clip: MotionClip) -> bool:
    metadata = clip.metadata if isinstance(clip.metadata, dict) else {}
    if metadata.get("upstream") != "gvhmr":
        return False
    pelvis_values = _joint_axis_values(clip, "pelvis", 1)
    if not pelvis_values:
        return False
    head_values = _joint_axis_values(clip, "head", 1) or _joint_axis_values(clip, "neck", 1)
    foot_values = (
        _joint_axis_values(clip, "left_foot", 1)
        + _joint_axis_values(clip, "right_foot", 1)
        + _joint_axis_values(clip, "left_ankle", 1)
        + _joint_axis_values(clip, "right_ankle", 1)
    )
    if not head_values or not foot_values:
        return False
    pelvis_median = _median(pelvis_values)
    head_median = _median(head_values)
    foot_median = _median(foot_values)
    return head_median < pelvis_median and foot_median > pelvis_median


def _joint_axis_values(clip: MotionClip, joint_name: str, axis: int) -> list[float]:
    values: list[float] = []
    for frame in clip.frames:
        point = frame.joints.get(joint_name)
        if point is None:
            continue
        values.append(float(point[axis]))
    return values


def _transform_frame_for_preview(frame: MotionFrame, *, flip_vertical: bool) -> MotionFrame:
    if not flip_vertical:
        return frame
    joints = {
        joint_name: (point[0], -point[1], point[2])
        for joint_name, point in frame.joints.items()
    }
    return MotionFrame(time_sec=frame.time_sec, joints=joints,
                       source_time_sec=frame.source_time_sec, source_frame_index=frame.source_frame_index,
                       inference_frame_index=frame.inference_frame_index,
                       bone_sides=({key: (axis[0], -axis[1], axis[2]) for key, axis in frame.bone_sides.items()}
                                   if frame.bone_sides else None),
                       bone_side_provenance=frame.bone_side_provenance)




















def _estimate_support_profile_yaw_rotation(
    frames: list[MotionFrame],
) -> tuple[tuple[float, float, float], float] | None:
    if not frames:
        return None
    direction = _estimate_average_lateral_direction_2d(frames)
    if direction is None:
        return None
    if direction[0] < 0.0:
        direction = (-direction[0], -direction[1])
    angle = math.atan2(direction[1], direction[0])
    if abs(angle) <= math.radians(2.0):
        return None
    return ((0.0, 1.0, 0.0), angle)


def _estimate_preview_movement_plane_yaw_rotation(
    frames: list[MotionFrame],
) -> tuple[tuple[float, float, float], float] | None:
    alignment_frames = [
        {
            "joints": {
                joint_name: [point[0], point[1], point[2]]
                for joint_name, point in frame.joints.items()
            }
        }
        for frame in frames
    ]
    alignment = _estimate_baked_movement_plane_alignment(alignment_frames)
    if alignment is None or alignment.get("normalSource") != "dominant_movement_plane":
        return None
    yaw_radians = float(alignment.get("yawRadians") or 0.0)
    if abs(math.degrees(yaw_radians)) < BAKED_SAGITTAL_PLANE_ALIGNMENT_MIN_DEGREES:
        return None
    return ((0.0, 1.0, 0.0), yaw_radians)


def _compute_preview_auto_alignment(
    frames: list[MotionFrame],
    *,
    preserve_world_up: bool = False,
) -> list[tuple[tuple[float, float, float], float]]:
    if not frames:
        return []
    if _classify_torso_alignment_mode(frames) == "horizontal_plane":
        rotations: list[tuple[tuple[float, float, float], float]] = []
        # Presentation yaw may change; an explicit floor owns pitch and roll.
        leveling_rotation = None if preserve_world_up else _estimate_horizontal_spine_leveling_rotation(frames)
        aligned_frames = frames
        if leveling_rotation is not None:
            rotations.append(leveling_rotation)
            aligned_frames = [_rotate_frame(frame, leveling_rotation) for frame in frames]
        movement_plane_yaw = _estimate_preview_movement_plane_yaw_rotation(aligned_frames)
        if movement_plane_yaw is not None:
            rotations.append(movement_plane_yaw)
            return rotations
        yaw_rotation = _estimate_support_profile_yaw_rotation(aligned_frames)
        if yaw_rotation is None:
            yaw_rotation = _estimate_horizontal_spine_yaw_rotation(aligned_frames)
        if yaw_rotation is not None:
            rotations.append(yaw_rotation)
        return rotations

    movement_plane_yaw = _estimate_preview_movement_plane_yaw_rotation(frames)
    if movement_plane_yaw is not None:
        return [movement_plane_yaw]

    support_profile_rotation = _estimate_support_profile_yaw_rotation(frames)
    return [support_profile_rotation] if support_profile_rotation is not None else []




























def _preserve_preview_bone_lengths(
    frames: list[MotionFrame],
    *,
    reference_frames: list[MotionFrame],
) -> tuple[list[MotionFrame], dict[str, object]]:
    """Restore one stable reference length per bone after joint-wise cleanup."""
    if not frames or not reference_frames:
        return frames, {"applied": False, "reason": "no_frames", "boneCount": 0}

    joint_names = set().union(*(frame.joints.keys() for frame in reference_frames))
    edges = [
        (parent, child)
        for chain in PREVIEW_BONE_CHAINS_ROOT_OUTWARD
        for parent, child in zip(chain, chain[1:])
        if parent in joint_names and child in joint_names
    ]
    reference_lengths: dict[tuple[str, str], float] = {}
    for parent, child in edges:
        lengths = [
            _point_distance(frame.joints[parent], frame.joints[child])
            for frame in reference_frames
            if parent in frame.joints and child in frame.joints
        ]
        length = _median([value for value in lengths if value > 1e-7])
        if length > 1e-7:
            reference_lengths[(parent, child)] = length
    if not reference_lengths:
        return frames, {"applied": False, "reason": "no_resolved_bones", "boneCount": 0}

    projected_frames: list[MotionFrame] = []
    max_correction = 0.0
    corrected_joint_count = 0
    for frame_index, frame in enumerate(frames):
        joints = dict(frame.joints)
        reference_frame = reference_frames[min(frame_index, len(reference_frames) - 1)]
        for edge in edges:
            target_length = reference_lengths.get(edge)
            if target_length is None:
                continue
            parent_name, child_name = edge
            parent = joints.get(parent_name)
            child = joints.get(child_name)
            if parent is None or child is None:
                continue
            direction = _subtract_points(child, parent)
            direction_length = _vector_length(direction)
            if direction_length <= 1e-7:
                reference_parent = reference_frame.joints.get(parent_name)
                reference_child = reference_frame.joints.get(child_name)
                if reference_parent is None or reference_child is None:
                    continue
                direction = _subtract_points(reference_child, reference_parent)
                direction_length = _vector_length(direction)
            if direction_length <= 1e-7:
                continue
            scale = target_length / direction_length
            projected_child = (
                parent[0] + direction[0] * scale,
                parent[1] + direction[1] * scale,
                parent[2] + direction[2] * scale,
            )
            max_correction = max(max_correction, _point_distance(child, projected_child))
            joints[child_name] = projected_child
            corrected_joint_count += 1
        projected_frames.append(MotionFrame(time_sec=frame.time_sec, joints=joints,
                                             source_time_sec=frame.source_time_sec,
                                             source_frame_index=frame.source_frame_index, inference_frame_index=frame.inference_frame_index))

    return projected_frames, {
        "applied": True,
        "reason": "post_refinement_forward_kinematic_projection",
        "boneCount": len(reference_lengths),
        "correctedJointCount": corrected_joint_count,
        "maxCorrection": max_correction,
        "referenceLengths": {
            f"{parent}:{child}": length
            for (parent, child), length in reference_lengths.items()
        },
    }


def _stabilize_bilateral_joint_symmetry(
    frames: list[MotionFrame],
) -> tuple[list[MotionFrame], dict[str, object]]:
    return frames, {
        "applied": False,
        "reason": "pose_symmetry_requires_independent_source_authority",
        "pairCount": 0,
    }


def _median_motion_body_span(frames: list[MotionFrame]) -> float:
    spans: list[float] = []
    for frame in frames:
        if not frame.joints:
            continue
        xs = [point[0] for point in frame.joints.values()]
        ys = [point[1] for point in frame.joints.values()]
        zs = [point[2] for point in frame.joints.values()]
        spans.append(math.sqrt(
            (max(xs) - min(xs)) ** 2
            + (max(ys) - min(ys)) ** 2
            + (max(zs) - min(zs)) ** 2
        ))
    return _median(spans) if spans else 0.0


def _frame_bilateral_symmetry_plane(
    frame: MotionFrame,
) -> tuple[tuple[float, float, float], tuple[float, float, float]] | None:
    vectors: list[tuple[float, float, float]] = []
    midpoints: list[tuple[float, float, float]] = []
    reference: tuple[float, float, float] | None = None
    for left_name, right_name in (
        ("left_shoulder", "right_shoulder"),
        ("left_hip", "right_hip"),
        ("left_collar", "right_collar"),
    ):
        left = frame.joints.get(left_name)
        right = frame.joints.get(right_name)
        if left is None or right is None:
            continue
        vector = _normalize(_subtract_points(right, left))
        if _vector_length(vector) <= 1e-6:
            continue
        if reference is None:
            reference = vector
        elif _dot(vector, reference) < 0.0:
            vector = _scale_vector(vector, -1.0)
        vectors.append(vector)
        midpoints.append(_midpoint(left, right))
    if not vectors or not midpoints:
        return None
    normal = _normalize(tuple(sum(vector[axis] for vector in vectors) for axis in range(3)))
    if _vector_length(normal) <= 1e-6:
        return None
    return _average_preview_points(midpoints), normal


def _mirror_point_across_plane(
    point: tuple[float, float, float],
    plane_point: tuple[float, float, float],
    plane_normal: tuple[float, float, float],
) -> tuple[float, float, float]:
    signed_distance = _dot(_subtract_points(point, plane_point), plane_normal)
    return _subtract_points(point, _scale_vector(plane_normal, 2.0 * signed_distance))


def _project_point_onto_plane(
    point: tuple[float, float, float],
    plane_point: tuple[float, float, float],
    plane_normal: tuple[float, float, float],
) -> tuple[float, float, float]:
    signed_distance = _dot(_subtract_points(point, plane_point), plane_normal)
    return _subtract_points(point, _scale_vector(plane_normal, signed_distance))


def _midpoint(
    left: tuple[float, float, float],
    right: tuple[float, float, float],
) -> tuple[float, float, float]:
    return tuple((left[axis] + right[axis]) * 0.5 for axis in range(3))


def _lerp_point(
    source: tuple[float, float, float],
    target: tuple[float, float, float],
    blend: float,
) -> tuple[float, float, float]:
    return tuple(source[axis] + (target[axis] - source[axis]) * blend for axis in range(3))


def _stabilize_horizontal_rendered_torso_plane(
    frames: list[MotionFrame],
) -> tuple[list[MotionFrame], dict[str, object]]:
    return frames, {
        "applied": False,
        "reason": "global_pose_rotation_requires_camera_or_floor_authority",
        "frameCount": len(frames),
        "correctedFrameCount": 0,
    }




def _nearest_signed_world_axis(
    direction: tuple[float, float, float],
) -> tuple[float, float, float]:
    normalized = _normalize(direction)
    if _vector_length(normalized) <= 1e-8:
        return (0.0, 1.0, 0.0)
    axes = (
        (1.0, 0.0, 0.0),
        (-1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
        (0.0, -1.0, 0.0),
        (0.0, 0.0, 1.0),
        (0.0, 0.0, -1.0),
    )
    return max(axes, key=lambda candidate: _dot(normalized, candidate))




def _normalize_signed_angle(angle: float) -> float:
    while angle <= -math.pi:
        angle += math.tau
    while angle > math.pi:
        angle -= math.tau
    return angle








def _nearest_signed_world_axis(
    direction: tuple[float, float, float],
) -> tuple[float, float, float]:
    normalized = _normalize(direction)
    axes = (
        (1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
        (0.0, 0.0, 1.0),
    )
    axis = max(axes, key=lambda candidate: abs(_dot(normalized, candidate)))
    return axis if _dot(normalized, axis) >= 0.0 else _scale_vector(axis, -1.0)








def _average_preview_points(points: list[tuple[float, float, float]]) -> tuple[float, float, float]:
    return (
        sum(point[0] for point in points) / len(points),
        sum(point[1] for point in points) / len(points),
        sum(point[2] for point in points) / len(points),
    )


def _axis_angle_degrees(
    left: tuple[float, float, float],
    right: tuple[float, float, float],
) -> float:
    normalized_left = _normalize(left)
    normalized_right = _normalize(right)
    if _vector_length(normalized_left) <= 1e-6 or _vector_length(normalized_right) <= 1e-6:
        return 90.0
    alignment = abs(max(-1.0, min(1.0, _dot(normalized_left, normalized_right))))
    return math.degrees(math.acos(alignment))






















def _classify_torso_alignment_mode(frames: list[MotionFrame]) -> str:
    spine_vectors = _collect_spine_vectors(frames)
    if len(spine_vectors) < 3:
        return "ambiguous"
    verticalities = sorted(abs(vector[1]) for vector in spine_vectors)
    median_verticality = verticalities[len(verticalities) // 2]
    horizontal_count = sum(1 for verticality in verticalities if verticality <= 0.35)
    upright_count = sum(1 for verticality in verticalities if verticality >= 0.65)
    if median_verticality <= 0.35 and horizontal_count >= max(3, int(len(verticalities) * 0.60)):
        return "horizontal_plane"
    if median_verticality >= 0.65 and upright_count >= max(3, int(len(verticalities) * 0.60)):
        return "upright_spine"
    return "ambiguous"


def _has_horizontal_torso_profile(frames: list[MotionFrame]) -> bool:
    return _classify_torso_alignment_mode(frames) == "horizontal_plane"




def _estimate_horizontal_spine_yaw_rotation(
    frames: list[MotionFrame],
) -> tuple[tuple[float, float, float], float] | None:
    projected_vectors: list[tuple[float, float, float]] = []
    for spine_vector in _collect_spine_vectors(frames):
        projected = (spine_vector[0], 0.0, spine_vector[2])
        if _vector_length(projected) <= 1e-5:
            continue
        normalized = _normalize(projected)
        if normalized[2] < 0.0:
            normalized = (-normalized[0], 0.0, -normalized[2])
        projected_vectors.append(normalized)
    if len(projected_vectors) < 3:
        return None
    averaged = _normalize((
        sum(vector[0] for vector in projected_vectors) / len(projected_vectors),
        0.0,
        sum(vector[2] for vector in projected_vectors) / len(projected_vectors),
    ))
    if _vector_length(averaged) <= 1e-6:
        return None
    return _rotation_between_vectors(averaged, (0.0, 0.0, 1.0), minimum_degrees=2.0)


def _estimate_horizontal_spine_leveling_rotation(
    frames: list[MotionFrame],
) -> tuple[tuple[float, float, float], float] | None:
    """Level a horizontal torso in world space while preserving its heading."""
    spine_vectors = [
        vector
        for vector in _collect_rendered_torso_axis_vectors(frames)
        if abs(vector[1]) <= 0.50
    ]
    if len(spine_vectors) < 3:
        return None
    reference = spine_vectors[0]
    oriented_vectors = [
        vector if _dot(vector, reference) >= 0.0 else _scale_vector(vector, -1.0)
        for vector in spine_vectors
    ]
    representative = _normalize((
        _median([vector[0] for vector in oriented_vectors]),
        _median([vector[1] for vector in oriented_vectors]),
        _median([vector[2] for vector in oriented_vectors]),
    ))
    horizontal_target = _normalize((representative[0], 0.0, representative[2]))
    if _vector_length(representative) <= 1e-6 or _vector_length(horizontal_target) <= 1e-6:
        return None
    return _rotation_between_vectors(
        representative,
        horizontal_target,
        minimum_degrees=0.5,
    )


def _collect_rendered_torso_axis_vectors(
    frames: list[MotionFrame],
) -> list[tuple[float, float, float]]:
    """Match the hip-center to shoulder-center axis used by the procedural torso mesh."""
    vectors: list[tuple[float, float, float]] = []
    for frame in frames:
        geometry = _rendered_torso_axis_and_pivot(frame)
        if geometry is None:
            continue
        torso_axis, _pivot = geometry
        vectors.append(torso_axis)
    return vectors


def _rendered_torso_axis_and_pivot(
    frame: MotionFrame,
) -> tuple[tuple[float, float, float], tuple[float, float, float]] | None:
    left_hip = frame.joints.get("left_hip")
    right_hip = frame.joints.get("right_hip")
    pelvis = frame.joints.get("pelvis")
    hip_center = (
        _average_preview_points([left_hip, right_hip])
        if left_hip is not None and right_hip is not None
        else pelvis
    )
    left_shoulder = frame.joints.get("left_shoulder")
    right_shoulder = frame.joints.get("right_shoulder")
    shoulder_center = (
        _average_preview_points([left_shoulder, right_shoulder])
        if left_shoulder is not None and right_shoulder is not None
        else frame.joints.get("neck") or frame.joints.get("spine3") or frame.joints.get("head")
    )
    if hip_center is None or shoulder_center is None:
        return None
    torso_axis = _subtract_points(shoulder_center, hip_center)
    if _vector_length(torso_axis) <= 1e-5:
        return None
    return _normalize(torso_axis), hip_center


def _rendered_torso_plane_normal_and_pivot(
    frame: MotionFrame,
) -> tuple[tuple[float, float, float], tuple[float, float, float]] | None:
    left_hip = frame.joints.get("left_hip")
    right_hip = frame.joints.get("right_hip")
    pelvis = frame.joints.get("pelvis")
    hip_center = (
        _average_preview_points([left_hip, right_hip])
        if left_hip is not None and right_hip is not None
        else pelvis
    )
    left_shoulder = frame.joints.get("left_shoulder")
    right_shoulder = frame.joints.get("right_shoulder")
    if hip_center is None or left_shoulder is None or right_shoulder is None:
        return None
    left_axis = _subtract_points(left_shoulder, hip_center)
    right_axis = _subtract_points(right_shoulder, hip_center)
    normal = _cross(left_axis, right_axis)
    if _vector_length(normal) <= 1e-5:
        return None
    return _normalize(normal), hip_center


















def _collect_spine_vectors(frames: list[MotionFrame]) -> list[tuple[float, float, float]]:
    vectors: list[tuple[float, float, float]] = []
    for frame in frames:
        pelvis = frame.joints.get("pelvis")
        spine_top = frame.joints.get("neck") or frame.joints.get("head") or frame.joints.get("spine3")
        if pelvis is None or spine_top is None:
            continue
        spine_vector = _subtract_points(spine_top, pelvis)
        spine_length = _vector_length(spine_vector)
        if spine_length <= 1e-5:
            continue
        vectors.append((
            spine_vector[0] / spine_length,
            spine_vector[1] / spine_length,
            spine_vector[2] / spine_length,
        ))
    return vectors




def _serialize_preview_rotations(
    rotations: list[tuple[tuple[float, float, float], float]],
) -> list[dict[str, object]]:
    serialized: list[dict[str, object]] = []
    for axis, angle in rotations:
        serialized.append({
            "axis": [float(axis[0]), float(axis[1]), float(axis[2])],
            "angle": float(angle),
        })
    return serialized


def _apply_rotations_to_point(
    point: tuple[float, float, float],
    rotations: list[tuple[tuple[float, float, float], float]],
) -> tuple[float, float, float]:
    rotated = point
    for axis, angle in rotations:
        rotated = _rotate_point(rotated, axis=axis, angle=angle)
    return rotated


def _aligned_body_points_down(
    frames: list[MotionFrame],
    rotations: list[tuple[tuple[float, float, float], float]],
) -> bool:
    y_values: list[float] = []
    for frame in frames:
        pelvis = frame.joints.get("pelvis")
        upper = (
            frame.joints.get("neck")
            or frame.joints.get("spine3")
            or frame.joints.get("head")
        )
        if pelvis is None or upper is None:
            continue
        aligned_pelvis = _apply_rotations_to_point(pelvis, rotations)
        aligned_upper = _apply_rotations_to_point(upper, rotations)
        y_values.append(aligned_upper[1] - aligned_pelvis[1])
    if not y_values:
        return False
    return _median(y_values) < -0.05




def _estimate_average_lateral_direction_2d(
    frames: list[MotionFrame],
) -> tuple[float, float] | None:
    directions: list[tuple[float, float]] = []
    for frame in frames:
        for left_joint, right_joint in YAW_ALIGNMENT_PAIRS:
            left_point = frame.joints.get(left_joint)
            right_point = frame.joints.get(right_joint)
            if left_point is None or right_point is None:
                continue
            delta_x = right_point[0] - left_point[0]
            delta_z = right_point[2] - left_point[2]
            length = math.hypot(delta_x, delta_z)
            if length <= 1e-5:
                continue
            directions.append((delta_x / length, delta_z / length))
    if not directions:
        return None
    averaged = (
        sum(direction[0] for direction in directions) / len(directions),
        sum(direction[1] for direction in directions) / len(directions),
    )
    length = math.hypot(averaged[0], averaged[1])
    if length <= 1e-5:
        return None
    return (averaged[0] / length, averaged[1] / length)




def _smooth_motion_line_path(
    points: list[tuple[float, float, float] | None],
) -> list[tuple[float, float, float] | None]:
    if len(points) < 3:
        return points
    smoothed: list[tuple[float, float, float] | None] = []
    for index, point in enumerate(points):
        if point is None:
            smoothed.append(None)
            continue
        window: list[tuple[float, float, float]] = []
        for neighbor_index in range(max(0, index - 2), min(len(points), index + 3)):
            neighbor = points[neighbor_index]
            if neighbor is not None:
                window.append(neighbor)
        if not window:
            smoothed.append(point)
            continue
        smoothed.append((
            sum(item[0] for item in window) / len(window),
            sum(item[1] for item in window) / len(window),
            sum(item[2] for item in window) / len(window),
        ))
    return smoothed


def _principal_direction_2d(samples: list[tuple[float, float]]) -> tuple[float, float] | None:
    if len(samples) < 2:
        return None
    mean_x = sum(sample[0] for sample in samples) / len(samples)
    mean_z = sum(sample[1] for sample in samples) / len(samples)
    centered = [(sample[0] - mean_x, sample[1] - mean_z) for sample in samples]
    covariance_xx = sum(item[0] * item[0] for item in centered) / len(centered)
    covariance_zz = sum(item[1] * item[1] for item in centered) / len(centered)
    covariance_xz = sum(item[0] * item[1] for item in centered) / len(centered)
    trace = covariance_xx + covariance_zz
    determinant = covariance_xx * covariance_zz - covariance_xz * covariance_xz
    discriminant = max(0.0, trace * trace * 0.25 - determinant)
    largest_eigenvalue = trace * 0.5 + math.sqrt(discriminant)
    direction = (covariance_xz, largest_eigenvalue - covariance_xx)
    if abs(direction[0]) <= 1e-8 and abs(direction[1]) <= 1e-8:
        direction = (largest_eigenvalue - covariance_zz, covariance_xz)
    length = math.hypot(direction[0], direction[1])
    if length <= 1e-8:
        return None
    return (direction[0] / length, direction[1] / length)




def _rotate_frame(
    frame: MotionFrame,
    rotation: tuple[tuple[float, float, float], float],
) -> MotionFrame:
    axis, angle = rotation
    joints = {
        joint_name: _rotate_point(point, axis=axis, angle=angle)
        for joint_name, point in frame.joints.items()
    }
    return MotionFrame(time_sec=frame.time_sec, joints=joints,
                       source_time_sec=frame.source_time_sec, source_frame_index=frame.source_frame_index, inference_frame_index=frame.inference_frame_index)




def _translate_ground_payload(
    ground_payload: dict[str, object],
    *,
    translation: tuple[float, float, float],
) -> dict[str, object]:
    translated = json.loads(json.dumps(ground_payload))
    for plane_key in ("renderGroundPlane", "motionGroundPlane"):
        plane = translated.get(plane_key)
        if not isinstance(plane, dict):
            continue
        normal = plane.get("normal")
        offset = plane.get("offset")
        if not isinstance(normal, list) or len(normal) != 3 or not isinstance(offset, (int, float)):
            continue
        plane["offset"] = float(offset) + sum(
            float(normal[axis]) * float(translation[axis])
            for axis in range(3)
        )
    for origin_key in ("renderGroundOrigin", "motionGroundOrigin"):
        origin = translated.get(origin_key)
        if not isinstance(origin, dict):
            continue
        point = origin.get("point")
        if isinstance(point, list) and len(point) == 3:
            origin["point"] = [
                float(point[axis]) - float(translation[axis])
                for axis in range(3)
            ]
    return translated


def _flip_ground_payload(ground_payload: dict[str, object]) -> dict[str, object]:
    flipped = json.loads(json.dumps(ground_payload))
    render_plane = flipped.get("renderGroundPlane")
    if isinstance(render_plane, dict):
        normal = render_plane.get("normal")
        if isinstance(normal, list) and len(normal) == 3:
            render_plane["normal"] = [normal[0], -normal[1], normal[2]]
        offset = render_plane.get("offset")
        if isinstance(offset, (int, float)):
            render_plane["offset"] = -float(offset)
    render_origin = flipped.get("renderGroundOrigin")
    if isinstance(render_origin, dict):
        point = render_origin.get("point")
        if isinstance(point, list) and len(point) == 3:
            render_origin["point"] = [point[0], -point[1], point[2]]
    return flipped


def _suppress_preview_outlier_frames(frames: list[MotionFrame]) -> list[MotionFrame]:
    if len(frames) < 3:
        return frames
    sanitized = list(frames)
    sanitized = _replace_local_temporal_outliers(sanitized)
    for index in range(1, len(frames) - 1):
        previous_frame = sanitized[index - 1]
        current_frame = sanitized[index]
        next_frame = frames[index + 1]
        midpoint_error = _average_midpoint_error(previous_frame, current_frame, next_frame)
        neighbor_delta = _average_frame_distance(previous_frame, next_frame)
        if midpoint_error <= 0:
            continue
        if midpoint_error <= 0.08:
            continue
        if midpoint_error <= neighbor_delta * 2.2:
            continue
        if neighbor_delta >= 0.18:
            continue
        sanitized[index] = _interpolate_frame(previous_frame, next_frame, current_frame.time_sec)
    return sanitized


def _suppress_translation_bursts(frames: list[MotionFrame]) -> list[MotionFrame]:
    if len(frames) < 5:
        return frames
    sanitized = list(frames)
    centers = [_frame_joint_center(frame) for frame in sanitized]
    index = 1
    while index < len(sanitized) - 2:
        replaced = False
        for burst_length in (3, 2, 1):
            end_index = index + burst_length - 1
            next_index = end_index + 1
            if next_index >= len(sanitized):
                continue
            before_center = centers[index - 1]
            after_center = centers[next_index]
            bridge_distance = _point_distance(before_center, after_center)
            if bridge_distance > 0.45:
                continue
            burst_distances = [
                min(
                    _point_distance(centers[burst_index], before_center),
                    _point_distance(centers[burst_index], after_center),
                )
                for burst_index in range(index, end_index + 1)
            ]
            if max(burst_distances) < 0.6:
                continue
            for offset, burst_index in enumerate(range(index, end_index + 1), start=1):
                alpha = offset / (burst_length + 1)
                sanitized[burst_index] = _interpolate_frame(
                    sanitized[index - 1],
                    sanitized[next_index],
                    sanitized[burst_index].time_sec,
                    alpha_override=alpha,
                )
                centers[burst_index] = _frame_joint_center(sanitized[burst_index])
            index = next_index
            replaced = True
            break
        if not replaced:
            index += 1
    return sanitized


def _smooth_preview_frames(frames: list[MotionFrame]) -> list[MotionFrame]:
    if len(frames) < 3:
        return frames
    smoothed = list(frames)
    for _ in range(3):
        smoothed = _smooth_preview_frames_once(smoothed)
    return smoothed


def _stabilize_unrealistic_segment_motion(frames: list[MotionFrame]) -> list[MotionFrame]:
    if len(frames) < 2:
        return frames
    segment_targets = _segment_target_lengths(frames)
    if not segment_targets:
        return frames
    stabilized = list(frames)
    for frame_index, frame in enumerate(frames):
        joints = dict(frame.joints)
        for start, end, _radius in CANONICAL_CAPSULES:
            start_point = joints.get(start)
            end_point = joints.get(end)
            target_length = segment_targets.get((start, end))
            if start_point is None or end_point is None or target_length is None:
                continue
            current_length = _point_distance(start_point, end_point)
            if current_length <= 1e-6:
                continue
            allowed_delta = max(0.04, target_length * 0.18)
            if abs(current_length - target_length) <= allowed_delta:
                continue
            if not _segment_motion_looks_implausible(
                frames,
                frame_index=frame_index,
                start=start,
                end=end,
                target_length=target_length,
            ):
                continue
            scale = target_length / current_length
            joints[end] = (
                start_point[0] + (end_point[0] - start_point[0]) * scale,
                start_point[1] + (end_point[1] - start_point[1]) * scale,
                start_point[2] + (end_point[2] - start_point[2]) * scale,
            )
        stabilized[frame_index] = MotionFrame(time_sec=frame.time_sec, joints=joints,
                                              source_time_sec=frame.source_time_sec,
                                              source_frame_index=frame.source_frame_index, inference_frame_index=frame.inference_frame_index)
    return stabilized


def _segment_target_lengths(frames: list[MotionFrame]) -> dict[tuple[str, str], float]:
    targets: dict[tuple[str, str], float] = {}
    for start, end, _radius in CANONICAL_CAPSULES:
        lengths = []
        for frame in frames:
            start_point = frame.joints.get(start)
            end_point = frame.joints.get(end)
            if start_point is None or end_point is None:
                continue
            length = _point_distance(start_point, end_point)
            if length > 1e-6:
                lengths.append(length)
        if lengths:
            targets[(start, end)] = _median(lengths)
    return targets


def _segment_motion_looks_implausible(
    frames: list[MotionFrame],
    *,
    frame_index: int,
    start: str,
    end: str,
    target_length: float,
) -> bool:
    current = frames[frame_index].joints
    start_point = current.get(start)
    end_point = current.get(end)
    if start_point is None or end_point is None:
        return False
    current_length = _point_distance(start_point, end_point)
    if abs(current_length - target_length) <= max(0.04, target_length * 0.18):
        return False
    if frame_index <= 0 or frame_index >= len(frames) - 1:
        return True
    previous = frames[frame_index - 1].joints
    following = frames[frame_index + 1].joints
    previous_length = _segment_length(previous, start, end)
    following_length = _segment_length(following, start, end)
    if previous_length is None or following_length is None:
        return True
    midpoint_length = (previous_length + following_length) * 0.5
    return abs(current_length - midpoint_length) > max(0.03, target_length * 0.12)


def _segment_length(joints: dict[str, tuple[float, float, float]], start: str, end: str) -> float | None:
    start_point = joints.get(start)
    end_point = joints.get(end)
    if start_point is None or end_point is None:
        return None
    return _point_distance(start_point, end_point)
def _frame_joint_center(frame: MotionFrame) -> tuple[float, float, float]:
    if not frame.joints:
        return (0.0, 0.0, 0.0)
    xs = [point[0] for point in frame.joints.values()]
    ys = [point[1] for point in frame.joints.values()]
    zs = [point[2] for point in frame.joints.values()]
    return (_median(xs), _median(ys), _median(zs))


def _smooth_preview_frames_once(frames: list[MotionFrame]) -> list[MotionFrame]:
    smoothed = list(frames)
    weights_by_distance = (4.0, 3.0, 2.0, 1.0)
    radius = 3
    for index, current_frame in enumerate(frames):
        start = max(0, index - radius)
        end = min(len(frames), index + radius + 1)
        window = frames[start:end]
        if len(window) < 3:
            continue
        joints: dict[str, tuple[float, float, float]] = {}
        for joint_name in current_frame.joints.keys():
            weighted_points: list[tuple[float, tuple[float, float, float]]] = []
            for window_index, frame in enumerate(window):
                point = frame.joints.get(joint_name)
                if point is None:
                    continue
                absolute_index = start + window_index
                distance = abs(absolute_index - index)
                weight = weights_by_distance[min(distance, radius)]
                weighted_points.append((weight, point))
            if len(weighted_points) < 3:
                joints[joint_name] = current_frame.joints[joint_name]
                continue
            total_weight = sum(weight for weight, _ in weighted_points)
            averaged_point = (
                sum(point[0] * weight for weight, point in weighted_points) / total_weight,
                sum(point[1] * weight for weight, point in weighted_points) / total_weight,
                sum(point[2] * weight for weight, point in weighted_points) / total_weight,
            )
            original_point = current_frame.joints[joint_name]
            displacement = _point_distance(original_point, averaged_point)
            if displacement > 0.22:
                joints[joint_name] = original_point
                continue
            alpha = _preview_smoothing_alpha(
                joint_name,
                displacement,
                _motion_preservation_factor(frames, index=index, joint_name=joint_name),
            )
            joints[joint_name] = (
                original_point[0] * (1 - alpha) + averaged_point[0] * alpha,
                original_point[1] * (1 - alpha) + averaged_point[1] * alpha,
                original_point[2] * (1 - alpha) + averaged_point[2] * alpha,
            )
        smoothed[index] = MotionFrame(time_sec=current_frame.time_sec, joints=joints)
    return smoothed


def _preview_smoothing_alpha(joint_name: str, displacement: float, preservation_factor: float) -> float:
    intensity_boost = 0.12 if displacement < 0.06 else 0.0
    if "wrist" in joint_name or "hand" in joint_name:
        alpha = 0.72 + intensity_boost
    elif "elbow" in joint_name:
        alpha = 0.68 + intensity_boost
    elif "ankle" in joint_name or "foot" in joint_name:
        alpha = 0.62 + intensity_boost
    elif "hip" in joint_name or joint_name in {"pelvis", "spine1", "spine2", "spine3"}:
        alpha = 0.6 + intensity_boost
    elif "shoulder" in joint_name or "collar" in joint_name or joint_name == "neck":
        alpha = 0.56 + intensity_boost
    elif joint_name == "head":
        alpha = 0.52 + intensity_boost
    else:
        alpha = 0.5 + intensity_boost
    return max(0.1, alpha * (1.0 - preservation_factor))


def _motion_preservation_factor(frames: list[MotionFrame], *, index: int, joint_name: str) -> float:
    if index <= 0 or index >= len(frames) - 1:
        return 0.0
    previous_point = frames[index - 1].joints.get(joint_name)
    current_point = frames[index].joints.get(joint_name)
    next_point = frames[index + 1].joints.get(joint_name)
    if previous_point is None or current_point is None or next_point is None:
        return 0.0

    velocity_in = (
        current_point[0] - previous_point[0],
        current_point[1] - previous_point[1],
        current_point[2] - previous_point[2],
    )
    velocity_out = (
        next_point[0] - current_point[0],
        next_point[1] - current_point[1],
        next_point[2] - current_point[2],
    )
    speed_in = _vector_length(velocity_in)
    speed_out = _vector_length(velocity_out)
    if speed_in < 1e-6 or speed_out < 1e-6:
        return 0.0

    alignment = (
        velocity_in[0] * velocity_out[0]
        + velocity_in[1] * velocity_out[1]
        + velocity_in[2] * velocity_out[2]
    ) / (speed_in * speed_out)
    if alignment < 0.45:
        return 0.0

    motion_scale = min(speed_in, speed_out)
    if motion_scale < 0.035:
        return 0.0
    if motion_scale >= 0.12:
        return 0.85
    return min(0.85, (motion_scale - 0.035) / 0.085 * 0.85)


def _vector_length(vector: tuple[float, float, float]) -> float:
    return math.sqrt(vector[0] ** 2 + vector[1] ** 2 + vector[2] ** 2)


def _scale_vector(vector: tuple[float, float, float], scalar: float) -> tuple[float, float, float]:
    return (
        vector[0] * scalar,
        vector[1] * scalar,
        vector[2] * scalar,
    )


def _rotation_between_vectors(
    source: tuple[float, float, float],
    target: tuple[float, float, float],
    *,
    minimum_degrees: float,
) -> tuple[tuple[float, float, float], float] | None:
    normalized_source = _normalize(source)
    normalized_target = _normalize(target)
    if _vector_length(normalized_source) <= 1e-6 or _vector_length(normalized_target) <= 1e-6:
        return None
    alignment = max(-1.0, min(1.0, _dot(normalized_source, normalized_target)))
    if alignment >= math.cos(math.radians(minimum_degrees)):
        return None
    axis = _cross(normalized_source, normalized_target)
    if _vector_length(axis) <= 1e-6:
        axis = (1.0, 0.0, 0.0)
    return (_normalize(axis), math.acos(alignment))


def _replace_local_temporal_outliers(frames: list[MotionFrame]) -> list[MotionFrame]:
    if len(frames) < 4:
        return frames
    sanitized = list(frames)
    radius = 2
    for index, current_frame in enumerate(frames):
        neighbor_indices = [
            neighbor_index
            for neighbor_index in range(max(0, index - radius), min(len(frames), index + radius + 1))
            if neighbor_index != index
        ]
        if len(neighbor_indices) < 2:
            continue
        neighbors = [sanitized[neighbor_index] for neighbor_index in neighbor_indices]
        reference_frame = _average_reference_frame(neighbors, current_frame.time_sec)
        current_error = _average_frame_distance(current_frame, reference_frame)
        if current_error <= 0.06:
            continue
        neighbor_errors = [
            _average_frame_distance(neighbor, reference_frame)
            for neighbor in neighbors
        ]
        neighbor_error = sum(neighbor_errors) / len(neighbor_errors) if neighbor_errors else 0.0
        if current_error <= max(0.08, neighbor_error * 3.0):
            continue
        if neighbor_error >= 0.05:
            continue
        sanitized[index] = reference_frame
    return sanitized


def _average_reference_frame(frames: list[MotionFrame], time_sec: float) -> MotionFrame:
    if not frames:
        return MotionFrame(time_sec=time_sec, joints={})
    joint_names = set()
    for frame in frames:
        joint_names.update(frame.joints.keys())
    joints: dict[str, tuple[float, float, float]] = {}
    for joint_name in joint_names:
        points = [frame.joints[joint_name] for frame in frames if joint_name in frame.joints]
        if not points:
            continue
        joints[joint_name] = (
            sum(point[0] for point in points) / len(points),
            sum(point[1] for point in points) / len(points),
            sum(point[2] for point in points) / len(points),
        )
    return MotionFrame(time_sec=time_sec, joints=joints)


def _interpolate_frame(
    previous_frame: MotionFrame,
    next_frame: MotionFrame,
    time_sec: float,
    *,
    alpha_override: float | None = None,
) -> MotionFrame:
    joints: dict[str, tuple[float, float, float]] = {}
    joint_names = set(previous_frame.joints.keys()) | set(next_frame.joints.keys())
    alpha = 0.5 if alpha_override is None else min(max(alpha_override, 0.0), 1.0)
    for joint_name in joint_names:
        previous_point = previous_frame.joints.get(joint_name)
        next_point = next_frame.joints.get(joint_name)
        if previous_point is not None and next_point is not None:
            joints[joint_name] = (
                previous_point[0] * (1.0 - alpha) + next_point[0] * alpha,
                previous_point[1] * (1.0 - alpha) + next_point[1] * alpha,
                previous_point[2] * (1.0 - alpha) + next_point[2] * alpha,
            )
        elif previous_point is not None:
            joints[joint_name] = previous_point
        elif next_point is not None:
            joints[joint_name] = next_point
    return MotionFrame(time_sec=time_sec, joints=joints)


def _average_frame_distance(left: MotionFrame, right: MotionFrame) -> float:
    shared = set(left.joints.keys()) & set(right.joints.keys())
    if not shared:
        return 0.0
    total = 0.0
    count = 0
    for joint_name in shared:
        total += _point_distance(left.joints[joint_name], right.joints[joint_name])
        count += 1
    return total / count if count > 0 else 0.0


def _average_midpoint_error(previous_frame: MotionFrame, current_frame: MotionFrame, next_frame: MotionFrame) -> float:
    shared = set(previous_frame.joints.keys()) & set(current_frame.joints.keys()) & set(next_frame.joints.keys())
    if not shared:
        return 0.0
    total = 0.0
    count = 0
    for joint_name in shared:
        previous_point = previous_frame.joints[joint_name]
        current_point = current_frame.joints[joint_name]
        next_point = next_frame.joints[joint_name]
        midpoint = (
            (previous_point[0] + next_point[0]) * 0.5,
            (previous_point[1] + next_point[1]) * 0.5,
            (previous_point[2] + next_point[2]) * 0.5,
        )
        total += _point_distance(current_point, midpoint)
        count += 1
    return total / count if count > 0 else 0.0


def _subtract_points(
    left: tuple[float, float, float],
    right: tuple[float, float, float],
) -> tuple[float, float, float]:
    return (
        left[0] - right[0],
        left[1] - right[1],
        left[2] - right[2],
    )


def _add_points(
    left: tuple[float, float, float],
    right: tuple[float, float, float],
) -> tuple[float, float, float]:
    return (
        left[0] + right[0],
        left[1] + right[1],
        left[2] + right[2],
    )


def _dot(left: tuple[float, float, float], right: tuple[float, float, float]) -> float:
    return left[0] * right[0] + left[1] * right[1] + left[2] * right[2]


def _cross(
    left: tuple[float, float, float],
    right: tuple[float, float, float],
) -> tuple[float, float, float]:
    return (
        left[1] * right[2] - left[2] * right[1],
        left[2] * right[0] - left[0] * right[2],
        left[0] * right[1] - left[1] * right[0],
    )


def _normalize(vector: tuple[float, float, float]) -> tuple[float, float, float]:
    length = _vector_length(vector)
    if length <= 1e-8:
        return (0.0, 0.0, 0.0)
    return (vector[0] / length, vector[1] / length, vector[2] / length)


def _rotate_point(
    point: tuple[float, float, float],
    *,
    axis: tuple[float, float, float],
    angle: float,
) -> tuple[float, float, float]:
    axis = _normalize(axis)
    if _vector_length(axis) <= 1e-8 or abs(angle) <= 1e-8:
        return point
    cos_angle = math.cos(angle)
    sin_angle = math.sin(angle)
    axis_dot_point = _dot(axis, point)
    axis_cross_point = _cross(axis, point)
    return (
        point[0] * cos_angle
        + axis_cross_point[0] * sin_angle
        + axis[0] * axis_dot_point * (1.0 - cos_angle),
        point[1] * cos_angle
        + axis_cross_point[1] * sin_angle
        + axis[1] * axis_dot_point * (1.0 - cos_angle),
        point[2] * cos_angle
        + axis_cross_point[2] * sin_angle
        + axis[2] * axis_dot_point * (1.0 - cos_angle),
    )


def _point_distance(left: tuple[float, float, float], right: tuple[float, float, float]) -> float:
    return math.sqrt(
        (left[0] - right[0]) ** 2 +
        (left[1] - right[1]) ** 2 +
        (left[2] - right[2]) ** 2
    )


def _median(values: list[float]) -> float:
    if not values:
        return 0.0
    sorted_values = sorted(values)
    midpoint = len(sorted_values) // 2
    if len(sorted_values) % 2 == 1:
        return float(sorted_values[midpoint])
    return float((sorted_values[midpoint - 1] + sorted_values[midpoint]) * 0.5)


def _build_capsules(clip: MotionClip) -> list[dict[str, object]]:
    resolved = {
        canonical: next((name for name in JOINT_ALIASES.get(canonical, (canonical,)) if name in clip.joint_names), None)
        for canonical in {
            joint_name
            for capsule in CANONICAL_CAPSULES
            for joint_name in capsule[:2]
        }
    }
    capsules: list[dict[str, object]] = []
    for start, end, radius in CANONICAL_CAPSULES:
        resolved_start = resolved.get(start) or (start if start in clip.joint_names else None)
        resolved_end = resolved.get(end) or (end if end in clip.joint_names else None)
        if resolved_start is None or resolved_end is None:
            continue
        capsules.append(
            {
                "start": resolved_start,
                "end": resolved_end,
                "radius": radius,
            }
        )
    return capsules


def _wear_humanoid_geometry() -> dict[str, object]:
    return {
        "style": "wear_filament_low_poly_humanoid",
        "view": {
            "yawDegrees": -28.0,
            "pitchDegrees": 15.0,
        },
        "limbs": {
            "scaleBasis": "segment_length",
            "hipToKnee": {"startWidth": 0.27, "endWidth": 0.215, "depthScale": 0.46, "muscleBulgeScale": 1.24, "muscleBulgePosition": 0.42},
            "kneeToAnkle": {"startWidth": 0.225, "endWidth": 0.165, "depthScale": 0.44, "muscleBulgeScale": 1.18, "muscleBulgePosition": 0.46},
            "shoulderToElbow": {"startWidth": 0.30, "endWidth": 0.225, "depthScale": 0.44, "muscleBulgeScale": 1.26, "muscleBulgePosition": 0.48},
            "elbowToWrist": {"startWidth": 0.235, "endWidth": 0.175, "depthScale": 0.42, "muscleBulgeScale": 1.16, "muscleBulgePosition": 0.40},
            "wristToHand": {
                "scaleBasis": "hand_and_forearm_length",
                "handLengthStartWidth": 0.42,
                "handLengthPalmWidth": 0.50,
                "depthScale": 0.36,
                "muscleBulgeScale": 1.12,
                "muscleBulgePosition": 0.58,
                "fill": "primary",
            },
        },
        "jointCaps": {
            "scaleBasis": "adjacent_limb_width",
            "radialSides": 8,
            "axialRings": 3,
            "hipScale": 0.62,
            "kneeScale": 0.48,
            "elbowScale": 0.48,
            "wristScale": 0.48,
            "ankleScaleWithShoe": 0.42,
        },
        "shoe": {
            "lengthScale": 1.45,
            "widthScale": 0.32,
            "heightScale": 0.28,
        },
        "appearance": {
            "background": "#000000",
            "primaryFill": "#fe6a07",
            "jointFill": "#5a5a5a",
            "material": "unlit_vertex_color",
            "ambientLightLevel": 0.48,
            "keyLightStrength": 0.32,
            "fillLightStrength": 0.15,
            "hemisphereLightStrength": 0.05,
            "keyLightYawOffsetDegrees": -25.0,
            "keyLightElevationDegrees": 50.0,
        },
    }


def _find_root_joint(clip: MotionClip) -> str | None:
    for candidate in ("pelvis", "hips", "root"):
        if candidate in clip.joint_names:
            return candidate
    return None




def _detect_preview_loops(clip: MotionClip) -> list[dict[str, object]]:
    if clip.frame_count < 2:
        return []
    minimum_frames = _preview_minimum_loop_frames(clip)
    if clip.frame_count <= minimum_frames:
        return []
    root_joint = _find_root_joint(clip)
    dominant_groups = _preview_dominant_motion_groups(clip)
    key_joints = _preview_loop_key_joints(clip, dominant_groups=dominant_groups)
    if not key_joints:
        return []
    support_states = _extract_preview_support_states(clip)
    use_support_state_veto = not dominant_groups
    candidates: list[dict[str, object]] = []
    boundary_indexes = _preview_loop_boundary_indexes(clip.frame_count)
    for start_index in boundary_indexes:
        for end_index in boundary_indexes:
            if end_index < start_index + minimum_frames:
                continue
            if not _preview_loop_motion_is_meaningful(
                clip,
                start_index=start_index,
                end_index=end_index,
                key_joints=key_joints,
                root_joint=root_joint,
            ):
                continue
            if use_support_state_veto and not _preview_loop_support_states_are_compatible(
                support_states=support_states,
                start_index=start_index,
                end_index=end_index,
            ):
                continue
            absolute_mismatches = _preview_loop_pose_mismatches(
                clip,
                start_index=start_index,
                end_index=end_index,
                key_joints=key_joints,
                root_joint=root_joint,
                localize=False,
            )
            local_mismatches = _preview_loop_pose_mismatches(
                clip,
                start_index=start_index,
                end_index=end_index,
                key_joints=key_joints,
                root_joint=root_joint,
                localize=True,
            )
            if not _preview_loop_pose_mismatches_are_acceptable(absolute_mismatches, local_mismatches):
                continue
            velocity_cost = _preview_loop_velocity_cost(
                clip,
                start_index=start_index,
                end_index=end_index,
                key_joints=key_joints,
                root_joint=root_joint,
            )
            absolute_cost = _preview_loop_pose_cost(absolute_mismatches)
            local_cost = _preview_loop_pose_cost(local_mismatches)
            score = absolute_cost * 0.65 + local_cost * 0.35 + velocity_cost * 0.4
            duration_sec = clip.frames[end_index].time_sec - clip.frames[start_index].time_sec
            candidates.append(
                {
                    "startFrame": start_index,
                    "endFrame": end_index,
                    "startTimeSec": clip.frames[start_index].time_sec,
                    "endTimeSec": clip.frames[end_index].time_sec,
                    "durationSec": duration_sec,
                    "score": score,
                    "absoluteBoundaryCost": absolute_cost,
                    "localBoundaryCost": local_cost,
                    "velocityBoundaryCost": velocity_cost,
                }
            )
    if not candidates:
        return []
    candidates.sort(key=lambda item: (float(item["score"]), -float(item["durationSec"])))
    selected: list[dict[str, object]] = []
    for candidate in candidates:
        if any(_preview_loop_candidates_overlap(candidate, existing) for existing in selected):
            continue
        selected.append(
            {
                **candidate,
                "label": (
                    f"Loop {len(selected) + 1}: "
                    f"{float(candidate['startTimeSec']):.2f}s -> {float(candidate['endTimeSec']):.2f}s "
                    f"({float(candidate['durationSec']):.2f}s)"
                ),
            }
        )
        if len(selected) >= MAX_DETECTED_LOOPS:
            break
    return selected


def _preview_loop_boundary_indexes(frame_count: int) -> list[int]:
    """Bound exhaustive loop search while retaining the full clip timeline."""
    if frame_count <= 0:
        return []
    if frame_count <= MAX_PREVIEW_LOOP_BOUNDARY_SAMPLES:
        return list(range(frame_count))
    stride = max(1, math.ceil((frame_count - 1) / (MAX_PREVIEW_LOOP_BOUNDARY_SAMPLES - 1)))
    indexes = list(range(0, frame_count, stride))
    if indexes[-1] != frame_count - 1:
        indexes.append(frame_count - 1)
    return indexes


def _preview_loop_motion_is_meaningful(
    clip: MotionClip,
    *,
    start_index: int,
    end_index: int,
    key_joints: list[str],
    root_joint: str | None,
) -> bool:
    frame_span = end_index - start_index + 1
    sample_stride = max(1, math.ceil(frame_span / MAX_PREVIEW_LOOP_MOTION_SAMPLES))
    frames = clip.frames[start_index:end_index + 1:sample_stride]
    if frames and frames[-1] is not clip.frames[end_index]:
        frames = [*frames, clip.frames[end_index]]
    if len(frames) < 2:
        return False
    points = [point for frame in frames for point in frame.joints.values()]
    if not points:
        return False
    body_span = max(
        max(point[axis] for point in points) - min(point[axis] for point in points)
        for axis in range(3)
    )
    if body_span <= 1e-8:
        return False
    max_range = 0.0
    for joint_name in key_joints:
        localized: list[tuple[float, float, float]] = []
        for frame in frames:
            point = frame.joints.get(joint_name)
            if point is None:
                continue
            root = frame.joints.get(root_joint) if root_joint else None
            localized.append(
                (
                    point[0] - (root[0] if root is not None else 0.0),
                    point[1] - (root[1] if root is not None else 0.0),
                    point[2] - (root[2] if root is not None else 0.0),
                )
            )
        if len(localized) < 2:
            continue
        joint_range = math.sqrt(
            sum(
                (max(point[axis] for point in localized) - min(point[axis] for point in localized)) ** 2
                for axis in range(3)
            )
        )
        max_range = max(max_range, joint_range)
    return max_range / body_span >= MIN_PREVIEW_LOOP_MOTION_BODY_RATIO


def _preview_minimum_loop_frames(clip: MotionClip) -> int:
    if clip.frame_count < 2:
        return 2
    duration_sec = max(0.0, clip.frames[-1].time_sec - clip.frames[0].time_sec)
    adaptive_min_seconds = min(
        MIN_LOOP_DURATION_SECONDS,
        max(0.75, duration_sec * 0.50),
    )
    return max(2, int(math.ceil(clip.fps * adaptive_min_seconds)))


def _preview_dominant_motion_groups(clip: MotionClip) -> set[str]:
    metadata = clip.metadata if isinstance(clip.metadata, dict) else {}
    refinement = metadata.get("structuralRefinement") if isinstance(metadata, dict) else None
    dominant_profile = refinement.get("dominantProfile") if isinstance(refinement, dict) else None
    groups = dominant_profile.get("dominantGroups") if isinstance(dominant_profile, dict) else None
    if not isinstance(groups, list):
        return set()
    return {str(group) for group in groups if isinstance(group, str)}


def _preview_loop_key_joints(clip: MotionClip, *, dominant_groups: set[str]) -> list[str]:
    group_candidates = {
        "arms": ("left_elbow", "left_wrist", "left_hand", "right_elbow", "right_wrist", "right_hand"),
        "legs": ("left_knee", "left_ankle", "left_foot", "right_knee", "right_ankle", "right_foot"),
        "torso": ("pelvis", "spine1", "spine2", "spine3", "neck", "head"),
    }
    candidates: list[str] = []
    if not dominant_groups:
        candidates = ["pelvis", "left_foot", "right_foot", "left_hand", "right_hand", "head"]
    if dominant_groups:
        for group_name in ("torso", "arms", "legs"):
            if group_name in dominant_groups:
                candidates.extend(group_candidates[group_name])
    seen: set[str] = set()
    key_joints: list[str] = []
    for joint_name in candidates:
        if joint_name in seen or joint_name not in clip.joint_names:
            continue
        seen.add(joint_name)
        key_joints.append(joint_name)
    return key_joints




def _extract_preview_support_states(clip: MotionClip) -> list[dict[str, object]]:
    metadata = clip.metadata if isinstance(clip.metadata, dict) else {}
    cleanup = metadata.get("cleanup") if isinstance(metadata, dict) else None
    states = cleanup.get("footContacts") if isinstance(cleanup, dict) else None
    if not isinstance(states, list):
        return []
    return [item for item in states if isinstance(item, dict)]


def _preview_loop_candidates_overlap(left: dict[str, object], right: dict[str, object]) -> bool:
    left_start = int(left["startFrame"])
    left_end = int(left["endFrame"])
    right_start = int(right["startFrame"])
    right_end = int(right["endFrame"])
    return not (left_end < right_start or right_end < left_start)


def _preview_loop_support_states_are_compatible(
    *,
    support_states: list[dict[str, object]],
    start_index: int,
    end_index: int,
) -> bool:
    if not support_states:
        return True
    if start_index >= len(support_states) or end_index >= len(support_states):
        return False
    return _preview_support_state_family(support_states[start_index]) == _preview_support_state_family(support_states[end_index])


def _preview_support_state_family(support_state: dict[str, object]) -> str:
    if bool(support_state.get("leftHandInContact")) and bool(support_state.get("rightHandInContact")):
        return "double_hand_support"
    if bool(support_state.get("leftInContact")) and bool(support_state.get("rightInContact")):
        return "double_foot_support"
    if bool(support_state.get("leftHandInContact")) or bool(support_state.get("rightHandInContact")):
        if bool(support_state.get("leftInContact")) or bool(support_state.get("rightInContact")):
            return "mixed_support"
        return "hand_support"
    if bool(support_state.get("leftInContact")) or bool(support_state.get("rightInContact")):
        return "foot_support"
    raw_state = support_state.get("state")
    return str(raw_state) if isinstance(raw_state, str) and raw_state else "airborne"


def _preview_loop_pose_mismatches(
    clip: MotionClip,
    *,
    start_index: int,
    end_index: int,
    key_joints: list[str],
    root_joint: str | None,
    localize: bool,
) -> dict[str, float]:
    start_frame = clip.frames[start_index]
    end_frame = clip.frames[end_index]
    start_root = start_frame.joints.get(root_joint) if root_joint is not None else None
    end_root = end_frame.joints.get(root_joint) if root_joint is not None else None
    mismatches: dict[str, float] = {}
    for joint_name in key_joints:
        start_point = start_frame.joints.get(joint_name)
        end_point = end_frame.joints.get(joint_name)
        if start_point is None or end_point is None:
            continue
        if localize and start_root is not None and end_root is not None:
            start_point = _localize_point(start_point, origin=start_root)
            end_point = _localize_point(end_point, origin=end_root)
        mismatches[joint_name] = _point_distance(start_point, end_point)
    return mismatches


def _preview_loop_pose_cost(pose_mismatches: dict[str, float]) -> float:
    distances = list(pose_mismatches.values())
    return sum(distances) / len(distances) if distances else float("inf")


def _preview_loop_pose_mismatches_are_acceptable(
    absolute_mismatches: dict[str, float],
    local_mismatches: dict[str, float],
) -> bool:
    if not absolute_mismatches or not local_mismatches:
        return False
    if _preview_loop_pose_cost(absolute_mismatches) > 0.055:
        return False
    if _preview_loop_pose_cost(local_mismatches) > 0.050:
        return False
    thresholds = {
        "pelvis": 0.065,
        "spine1": 0.065,
        "spine2": 0.065,
        "spine3": 0.065,
        "neck": 0.075,
        "head": 0.085,
        "left_knee": 0.075,
        "right_knee": 0.075,
        "left_ankle": 0.075,
        "right_ankle": 0.075,
        "left_foot": 0.080,
        "right_foot": 0.080,
        "left_elbow": 0.090,
        "right_elbow": 0.090,
        "left_wrist": 0.095,
        "right_wrist": 0.095,
        "left_hand": 0.100,
        "right_hand": 0.100,
    }
    for joint_name, threshold in thresholds.items():
        absolute_value = absolute_mismatches.get(joint_name)
        if absolute_value is not None and absolute_value > threshold:
            return False
        local_value = local_mismatches.get(joint_name)
        if local_value is not None and local_value > threshold:
            return False
    return True


def _preview_loop_velocity_cost(
    clip: MotionClip,
    *,
    start_index: int,
    end_index: int,
    key_joints: list[str],
    root_joint: str | None,
) -> float:
    if start_index < 0 or end_index >= clip.frame_count or end_index - start_index < 1:
        return float("inf")
    start_frame = clip.frames[start_index]
    next_start = clip.frames[start_index + 1]
    prev_end = clip.frames[end_index - 1]
    end_frame = clip.frames[end_index]
    start_root = start_frame.joints.get(root_joint) if root_joint is not None else None
    next_start_root = next_start.joints.get(root_joint) if root_joint is not None else None
    prev_end_root = prev_end.joints.get(root_joint) if root_joint is not None else None
    end_root = end_frame.joints.get(root_joint) if root_joint is not None else None
    distances: list[float] = []
    for joint_name in key_joints:
        if (
            joint_name not in start_frame.joints
            or joint_name not in next_start.joints
            or joint_name not in prev_end.joints
            or joint_name not in end_frame.joints
        ):
            continue
        start_local = start_frame.joints[joint_name]
        next_start_local = next_start.joints[joint_name]
        prev_end_local = prev_end.joints[joint_name]
        end_local = end_frame.joints[joint_name]
        if start_root is not None and next_start_root is not None and prev_end_root is not None and end_root is not None:
            start_local = _localize_point(start_local, origin=start_root)
            next_start_local = _localize_point(next_start_local, origin=next_start_root)
            prev_end_local = _localize_point(prev_end_local, origin=prev_end_root)
            end_local = _localize_point(end_local, origin=end_root)
        start_velocity = (
            next_start_local[0] - start_local[0],
            next_start_local[1] - start_local[1],
            next_start_local[2] - start_local[2],
        )
        end_velocity = (
            end_local[0] - prev_end_local[0],
            end_local[1] - prev_end_local[1],
            end_local[2] - prev_end_local[2],
        )
        distances.append(_point_distance(start_velocity, end_velocity))
    return sum(distances) / len(distances) if distances else float("inf")


def _localize_point(point: tuple[float, float, float], *, origin: tuple[float, float, float]) -> tuple[float, float, float]:
    return (
        point[0] - origin[0],
        point[1] - origin[1],
        point[2] - origin[2],
    )


def _build_html(
    payload: dict[str, object],
    *,
    three_module_url: str = THREE_MODULE_DOWNLOAD_URL,
) -> str:
    # The bake cache fingerprints this page. Keep solver diagnostics (including
    # wall time and queue time) in the cleaned motion, outside the renderer input.
    refinement = payload.get("structuralRefinement")
    if isinstance(refinement, dict):
        payload = {**payload, "structuralRefinement": {
            key: refinement[key] for key in ("settings", "dominantProfile") if key in refinement
        }}
    payload_json = json.dumps(payload)
    wear_exact_mesh_javascript = (
        Path(__file__).with_name("wear_exact_mesh.js").read_text(encoding="utf-8")
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{payload["title"]}</title>
  <style>
    :root {{
      color-scheme: dark;
      --bg: #101418;
      --panel: #182028;
      --ink: #f3f7fa;
      --muted: #8fa3b5;
      --accent: #8ad7d1;
    }}
    body {{
      margin: 0;
      font-family: "Segoe UI", sans-serif;
      background:
        radial-gradient(circle at top, rgba(62, 96, 102, 0.26), transparent 34%),
        radial-gradient(circle at bottom right, rgba(17, 62, 78, 0.28), transparent 28%),
        linear-gradient(180deg, #0f1519 0%, #0b1014 100%);
      color: var(--ink);
      overflow: hidden;
    }}
    .layout {{
      display: grid;
      grid-template-columns: minmax(280px, 360px) 1fr;
      height: 100vh;
      min-height: 100vh;
      overflow: hidden;
    }}
    .panel {{
      padding: 24px;
      background: rgba(24, 32, 40, 0.94);
      border-right: 1px solid rgba(255, 255, 255, 0.08);
      height: 100vh;
      overflow-y: auto;
      box-sizing: border-box;
    }}
    h1 {{
      font-size: 1.4rem;
      margin: 0 0 12px;
    }}
    p, li {{
      color: var(--muted);
      line-height: 1.45;
    }}
    #viewport {{
      width: 100%;
      height: 100vh;
      display: block;
    }}
    .controls {{
      display: grid;
      gap: 12px;
      margin-top: 20px;
    }}
    .control {{
      display: grid;
      gap: 6px;
      font-size: 0.95rem;
    }}
    .control-row {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      min-height: 28px;
      font-size: 0.95rem;
    }}
    .control-row input[type="checkbox"] {{
      flex: 0 0 auto;
    }}
    .control-group {{
      display: grid;
      gap: 8px;
      padding: 10px 12px;
      border: 1px solid rgba(255, 255, 255, 0.08);
      border-radius: 10px;
      background: rgba(255, 255, 255, 0.03);
    }}
    .control-group-title {{
      color: var(--muted);
      font-size: 0.82rem;
      letter-spacing: 0.02em;
      text-transform: uppercase;
    }}
    .control-inline {{
      display: grid;
      grid-template-columns: 1fr auto;
      gap: 8px;
      align-items: center;
      font-size: 0.88rem;
      color: var(--muted);
    }}
    .control-inline output {{
      min-width: 48px;
      text-align: right;
      color: var(--ink);
      font-variant-numeric: tabular-nums;
    }}
    .control-inline input[type="range"] {{
      grid-column: 1 / -1;
    }}
    .range-grid {{
      display: grid;
      grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
      gap: 8px;
    }}
    .button-row {{
      display: grid;
      grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
      gap: 8px;
    }}
    input[type="number"] {{
      width: 100%;
      min-height: 30px;
      box-sizing: border-box;
      color: var(--ink);
      background: rgba(0, 0, 0, 0.18);
      border: 1px solid rgba(255, 255, 255, 0.14);
      border-radius: 6px;
      padding: 4px 6px;
    }}
    input[type="range"] {{
      width: 100%;
    }}
    select,
    button {{
      width: 100%;
      min-height: 30px;
      box-sizing: border-box;
    }}
    .stat {{
      font-variant-numeric: tabular-nums;
    }}
    @media (max-width: 860px) {{
      body {{
        overflow: auto;
      }}
      .layout {{
        grid-template-columns: 1fr;
        height: auto;
        overflow: visible;
      }}
      .panel {{
        border-right: 0;
        border-bottom: 1px solid rgba(255,255,255,0.08);
        height: auto;
      }}
      #viewport {{
        height: 60vh;
      }}
    }}
  </style>
</head>
<body>
  <div class="layout">
    <aside class="panel">
      <h1>{payload["title"]}</h1>
      <p>Interactive skeleton preview for the recovered motion after cleanup. Drag to rotate. Use this as the manual review gate before retargeting to a final Wear model.</p>
      <div class="controls">
        <label class="control">Playback speed
          <input id="speed" type="range" min="0.25" max="2" step="0.05" value="1" />
        </label>
        <button id="pauseToggle" type="button">Pause</button>
        <label class="control">Zoom
          <input id="zoom" type="range" min="120" max="420" step="10" value="240" />
        </label>
        <label class="control-row" for="autoWorldAlignment">
          <span>Use automatic world alignment</span>
          <input id="autoWorldAlignment" type="checkbox" />
        </label>
        <label class="control-row" for="sceneInverted">
          <span>Invert scene</span>
          <input id="sceneInverted" type="checkbox" />
        </label>
        <div class="control-group">
          <div class="control-group-title">Model rotation</div>
          <label class="control">Pitch X
            <input id="modelRotationX" type="range" min="-90" max="90" step="1" value="0" />
            <span id="modelRotationXValue">0°</span>
          </label>
          <label class="control">Yaw Y
            <input id="modelRotationY" type="range" min="-180" max="180" step="1" value="0" />
            <span id="modelRotationYValue">0°</span>
          </label>
          <label class="control">Roll Z
            <input id="modelRotationZ" type="range" min="-90" max="90" step="1" value="0" />
            <span id="modelRotationZValue">0°</span>
          </label>
          <button id="resetModelRotation" type="button">Reset model rotation</button>
        </div>
        <label class="control-row" for="showComparisonOverlay">
          <span>Show stabilized source-motion overlay</span>
          <input id="showComparisonOverlay" type="checkbox" />
        </label>
        <label class="control-row" for="showRawComparisonOverlay">
          <span>Show raw RECONSTRUCTION overlay</span>
          <input id="showRawComparisonOverlay" type="checkbox" />
        </label>
        <div class="control-group">
          <div class="control-group-title">Motion tuning</div>
          <label class="control">Dominant cutoff
            <input id="previewDominantCutoff" type="range" min="0.10" max="1.00" step="0.01" value="0.65" />
            <span id="previewDominantCutoffValue">0.65</span>
          </label>
          <label class="control">Non-dominant damping
            <input id="previewNonDominantDamping" type="range" min="0.00" max="1.00" step="0.01" value="1.00" />
            <span id="previewNonDominantDampingValue">1.00</span>
          </label>
          <label class="control">Residual motion scale
            <input id="previewResidualScale" type="range" min="0.00" max="2.00" step="0.05" value="1.00" />
            <span id="previewResidualScaleValue">1.00</span>
          </label>
        </div>
        <div class="control-group">
          <div class="control-group-title">Root lock</div>
          <label class="control-row" for="fixedRoot">
            <span id="rootTranslationLabel"></span>
            <input id="fixedRoot" type="checkbox" />
          </label>
          <label class="control-row" for="lockYRoot">
            <span>Lock root Y drift</span>
            <input id="lockYRoot" type="checkbox" />
          </label>
          <label class="control-row" for="lockPlantedFeet">
            <span>Lock planted feet</span>
            <input id="lockPlantedFeet" type="checkbox" />
          </label>
          <label class="control-row" for="lockPlantedHands">
            <span>Lock planted hands</span>
            <input id="lockPlantedHands" type="checkbox" />
          </label>
        </div>
        <label class="control">Preview source
          <select id="loopSelect"></select>
        </label>
        <div class="control-group">
          <div class="control-group-title">Output section</div>
          <div class="range-grid">
            <label class="control">Start seconds
              <input id="sectionStartSeconds" type="number" min="0" step="0.01" value="0" />
            </label>
            <label class="control">End seconds
              <input id="sectionEndSeconds" type="number" min="0" step="0.01" value="0" />
            </label>
          </div>
          <div class="button-row">
            <button id="setSectionStartFromFrame" type="button">Set start</button>
            <button id="setSectionEndFromFrame" type="button">Set end</button>
          </div>
          <div class="button-row">
            <button id="applySectionRange" type="button">Preview section</button>
            <button id="resetSectionRange" type="button">Full clip</button>
          </div>
        </div>
        <button id="downloadWearSkeleton" type="button">Download baked Wear skeleton</button>
        <div class="stat">Source range: <span id="loopCount"></span></div>
        <div class="stat">Active span: <span id="activeLoop">Full clip</span></div>
        <div class="stat">Frames: <span id="frameCount"></span></div>
        <div class="stat">FPS: <span id="fps"></span></div>
        <div class="stat">Current frame: <span id="frameIndex">0</span></div>
      </div>
      <ul>
        <li>This preview is the motion review gate before offline humanoid retargeting.</li>
        <li>If wrists, feet, or loop boundaries still look wrong, reject and re-run with a better source clip.</li>
      </ul>
    </aside>
    <main>
      <div id="viewport"></div>
    </main>
  </div>
    <script type="importmap">
    {{
      "imports": {{
        "three": {json.dumps(three_module_url)}
      }}
    }}
    </script>
    <script type="module">
    import * as THREE from "three";

    const payload = {payload_json};
    function wearValidateNativeFootGeometry(value) {{
      if (value == null) return null;
      const fail = (message) => {{ throw new Error(`Invalid nativeFootGeometry: ${{message}}`); }};
      if (!value || typeof value !== "object" || Array.isArray(value)) fail("expected object");
      if (value.version !== 1 || value.source !== "named_smpl_rest_heel_and_toe_vertices") fail("unsupported version or source");
      if (typeof value.modelSha256 !== "string" || !/^[0-9a-f]{{64}}$/.test(value.modelSha256)) fail("invalid modelSha256");
      const sides = value.sides;
      if (!sides || typeof sides !== "object" || Array.isArray(sides)
        || Object.keys(sides).sort().join(",") !== "left,right") fail("expected left and right sides");
      const normalized = {{}};
      for (const sideName of ["left", "right"]) {{
        const side = sides[sideName];
        const length = Number(side?.ankleToFootJointLengthMeters);
        if (!side || typeof side !== "object" || !Number.isFinite(length) || length <= 0) fail(`invalid ${{sideName}} reference length`);
        const vector = (name) => {{
          const result = side[name];
          if (!Array.isArray(result) || result.length !== 3 || !result.every(Number.isFinite)) fail(`invalid ${{sideName}} ${{name}}`);
          return [...result];
        }};
        const heel = vector("heelFromAnkleLocalMeters");
        const toe = vector("toeFromAnkleLocalMeters");
        if (toe[0] <= 0 || Math.hypot(...toe) <= 1e-9
          || Math.hypot(...toe.map((component, axis) => component - heel[axis])) <= 1e-9) fail(`invalid ${{sideName}} marker span`);
        normalized[sideName] = {{
          ankleToFootJointLengthMeters: length,
          heelFromAnkleLocalMeters: heel,
          toeFromAnkleLocalMeters: toe,
        }};
        if (side.footProfile !== undefined) {{
          const profile = side.footProfile;
          const confidence = {{
            model_region_lateral_extent_v1: "model-derived",
            estimated_sole_span_v1: "estimated",
          }};
          if (!profile || ![1, 2, 3, 4].includes(profile.version)
            || !Number.isFinite(profile.widthMeters) || profile.widthMeters <= 0
            || !Object.hasOwn(confidence, profile.widthMethod)
            || profile.confidence !== confidence[profile.widthMethod]) fail(`invalid ${{sideName}} foot profile`);
          normalized[sideName].footProfile = {{
            version: profile.version, widthMeters: profile.widthMeters,
            widthMethod: profile.widthMethod, confidence: profile.confidence,
          }};
        }}
      }}
      return {{ version: 1, source: value.source, modelSha256: value.modelSha256, sides: normalized }};
    }}
    let activeNativeFootGeometry = wearValidateNativeFootGeometry(payload.nativeFootGeometry);
    const smplPoseSource = payload.smplPoseSource;
    const smplGlobalOrientations = (() => {{
      if (
        !smplPoseSource
        || !Array.isArray(smplPoseSource.poseAxisAngle)
        || !Array.isArray(smplPoseSource.jointNames)
        || !Array.isArray(smplPoseSource.jointParents)
      ) {{
        return null;
      }}
      const outputRotation = new THREE.Quaternion().setFromAxisAngle(
        new THREE.Vector3(0, 0, 1),
        Number(smplPoseSource.outputRotationDegrees || 0) * Math.PI / 180
      );
      return smplPoseSource.poseAxisAngle.map((poseRow) => {{
        const orientations = [];
        for (let jointIndex = 0; jointIndex < smplPoseSource.jointNames.length; jointIndex += 1) {{
          const offset = jointIndex * 3;
          const vector = new THREE.Vector3(
            Number(poseRow[offset]) || 0,
            Number(poseRow[offset + 1]) || 0,
            Number(poseRow[offset + 2]) || 0
          );
          const angle = vector.length();
          const local = angle > 1e-8
            ? new THREE.Quaternion().setFromAxisAngle(vector.multiplyScalar(1 / angle), angle)
            : new THREE.Quaternion();
          const parentIndex = Number(smplPoseSource.jointParents[jointIndex]);
          const global = parentIndex >= 0 && orientations[parentIndex]
            ? orientations[parentIndex].clone().multiply(local)
            : outputRotation.clone().multiply(local);
          orientations.push(global.normalize());
        }}
        return orientations;
      }});
    }})();
    const wearHumanoidGeometry = payload.wearHumanoidGeometry ?? {{}};
    const wearHumanoidParityEnabled =
      wearHumanoidGeometry.style === "wear_filament_low_poly_humanoid";
    const viewport = document.getElementById("viewport");
    const speedInput = document.getElementById("speed");
    const pauseToggleButton = document.getElementById("pauseToggle");
    const zoomInput = document.getElementById("zoom");
    const autoWorldAlignmentInput = document.getElementById("autoWorldAlignment");
    const sceneInvertedInput = document.getElementById("sceneInverted");
    const modelRotationXInput = document.getElementById("modelRotationX");
    const modelRotationYInput = document.getElementById("modelRotationY");
    const modelRotationZInput = document.getElementById("modelRotationZ");
    const modelRotationXValue = document.getElementById("modelRotationXValue");
    const modelRotationYValue = document.getElementById("modelRotationYValue");
    const modelRotationZValue = document.getElementById("modelRotationZValue");
    const resetModelRotationButton = document.getElementById("resetModelRotation");
    const showComparisonOverlayInput = document.getElementById("showComparisonOverlay");
    const showRawComparisonOverlayInput = document.getElementById("showRawComparisonOverlay");
    const previewDominantCutoffInput = document.getElementById("previewDominantCutoff");
    const previewNonDominantDampingInput = document.getElementById("previewNonDominantDamping");
    const previewResidualScaleInput = document.getElementById("previewResidualScale");
    const previewDominantCutoffValue = document.getElementById("previewDominantCutoffValue");
    const previewNonDominantDampingValue = document.getElementById("previewNonDominantDampingValue");
    const previewResidualScaleValue = document.getElementById("previewResidualScaleValue");
    const fixedRootInput = document.getElementById("fixedRoot");
    const lockYRootInput = document.getElementById("lockYRoot");
    const lockPlantedFeetInput = document.getElementById("lockPlantedFeet");
    const lockPlantedHandsInput = document.getElementById("lockPlantedHands");
    const sectionStartSecondsInput = document.getElementById("sectionStartSeconds");
    const sectionEndSecondsInput = document.getElementById("sectionEndSeconds");
    const setSectionStartFromFrameButton = document.getElementById("setSectionStartFromFrame");
    const setSectionEndFromFrameButton = document.getElementById("setSectionEndFromFrame");
    const applySectionRangeButton = document.getElementById("applySectionRange");
    const resetSectionRangeButton = document.getElementById("resetSectionRange");
    const downloadWearSkeletonButton = document.getElementById("downloadWearSkeleton");
    const loopSelect = document.getElementById("loopSelect");
    const loopCountNode = document.getElementById("loopCount");
    const activeLoopNode = document.getElementById("activeLoop");
    const rootTranslationLabel = document.getElementById("rootTranslationLabel");
    const frameIndexNode = document.getElementById("frameIndex");
    document.getElementById("frameCount").textContent = String(payload.frameCount);
    document.getElementById("fps").textContent = String(payload.fps);

    let yaw = (Number(payload.defaultCameraYawDegrees) || 0.0) * Math.PI / 180;
    let pitch = (Number(payload.defaultCameraPitchDegrees) || 0.0) * Math.PI / 180;
    let zoom = parseFloat(zoomInput.value);
    let speed = parseFloat(speedInput.value);
    let fixedRoot = Boolean(payload.defaultFixedRoot);
    let paused = false;
    let frameCursor = 0;
    let playbackDirection = 1;
    // Source sampling rate controls playback time, not display refresh. Joint
    // interpolation supplies the intermediate poses on faster displays.
    const previewMaxRenderFps = Math.max(12, Math.min(60, Number(payload.previewMaxRenderFps) || 60));
    const previewMinRenderIntervalMs = 1000 / previewMaxRenderFps;
    let lastTimestamp = null;
    let lastDrawTimestamp = null;
    let forceNextDraw = true;
    let dragging = false;
    let cameraTouched = false;
    let dragX = 0;
    let dragY = 0;
    let pendingReframeHandle = null;
    let autoWorldAlignmentEnabled = Boolean(payload.defaultAutoWorldAlignment);
    let sceneInverted = Boolean(payload.defaultSceneInverted);
    let manualModelRotationXDegrees = 0.0;
    let manualModelRotationYDegrees = 0.0;
    let manualModelRotationZDegrees = 0.0;
    let showComparisonOverlay = false;
    let showRawComparisonOverlay = false;
    let previewDominantCutoff = Number(payload.structuralRefinement?.settings?.dominantChainRatio ?? 0.65);
    let previewNonDominantDamping = Number(payload.structuralRefinement?.settings?.nonDominantDamping ?? 1.0);
    let previewResidualScale = Number(payload.structuralRefinement?.settings?.nonDominantRadiusScale ?? 1.0);
    let showBoundsHelper = true;
    let lockYRoot = false;
    let lockPlantedFeet = false;
    let lockPlantedHands = false;
    let sourceFootSupportEvidence = null;
    let motionSpaceSupportEvidence = null;
    let activeSourceFootSupportEvidence = null;
    let activeRenderFrame = null;
    let activeHandSupportAnchor = null;
    let activeVerticalMovementAnchor = null;
    let footLockCorrectionsKey = null;
    let footLockCorrections = new Map();
    let lockedJointFrameKey = null;
    let lockedJointPositions = new Map();
    let stableLegPoleVectorsKey = null;
    let stableLegPoleVectors = new Map();
    let frameShoulderLevelingKey = null;
    let frameShoulderLevelingTransform = null;
    let lockedHandMovementAlignmentKey = null;
    let lockedHandMovementAlignmentTransform = null;
    let lockedHandBodyDriftAnchorKey = null;
    let lockedHandBodyDriftAnchor = null;
    const cameraTarget = new THREE.Vector3();
    const defaultAutoAlignment = Array.isArray(payload.defaultAutoAlignment) ? payload.defaultAutoAlignment : [];
    const detectedLoops = Array.isArray(payload.detectedLoops) ? payload.detectedLoops : [];
    const comparisonFrames = Array.isArray(payload.comparisonFrames) ? payload.comparisonFrames : [];
    const rawComparisonFrames = Array.isArray(payload.rawComparisonFrames) ? payload.rawComparisonFrames : [];
    const horizontalTorsoProfile = Boolean(payload.horizontalTorsoProfile);
    const customModelUsesFusedSpine = Boolean(payload.spineposeMotionFusion && Number(payload.spineposeMotionFusion.appliedFrames) > 0);
    let selectedLoopIndex = -1;
    let customTimeRange = null;
    let currentLoop = null;
    let currentAutoAlignment = currentLoop?.autoAlignment ?? defaultAutoAlignment;
    let playbackState = buildPlaybackState(payload.frames, currentLoop);
    let renderingBakedWearPayload = false;
    let bakedWearGroundContactMode = "unknown";
    let comparisonPlaybackState = buildPlaybackState(comparisonFrames, currentLoop);
    let rawComparisonPlaybackState = buildPlaybackState(rawComparisonFrames, currentLoop);
    let activeRootAnchor = null;
    let cachedSceneBoundsKey = null;
    let cachedSceneBounds = null;
    let vlmReviewStyle = false;
    fixedRootInput.checked = fixedRoot;
    lockYRootInput.checked = lockYRoot;
    lockPlantedFeetInput.checked = lockPlantedFeet;
    lockPlantedHandsInput.checked = lockPlantedHands;
    autoWorldAlignmentInput.checked = autoWorldAlignmentEnabled;
    sceneInvertedInput.checked = sceneInverted;
    syncManualModelRotationControls();
    showComparisonOverlayInput.checked = showComparisonOverlay;
    showComparisonOverlayInput.disabled = comparisonFrames.length === 0;
    showRawComparisonOverlayInput.checked = showRawComparisonOverlay;
    showRawComparisonOverlayInput.disabled = rawComparisonFrames.length === 0;
    rootTranslationLabel.textContent = payload.rootTranslationToggleLabel ?? "Lock global root drift";
    loopCountNode.textContent = "Full clip";
    populateLoopSelect();
    refreshActiveLoopLabel();
    syncSectionRangeControlsToActiveRange();

    const renderer = new THREE.WebGLRenderer({{
      antialias: true,
      alpha: false,
      powerPreference: "high-performance",
      preserveDrawingBuffer: true,
    }});
    renderer.setClearColor(0x101418, 1);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.05;
    viewport.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    {wear_exact_mesh_javascript}
    const perspectiveCamera = new THREE.PerspectiveCamera(34, 1, 0.01, 100);
    const bakedWearCamera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.01, 100);
    scene.add(perspectiveCamera);
    scene.add(bakedWearCamera);

    const ambientLight = new THREE.AmbientLight(0x29404b, 0.5);
    scene.add(ambientLight);
    const hemiLight = new THREE.HemisphereLight(0x9ff7ff, 0x03070a, 0.95);
    scene.add(hemiLight);
    const directionalLight = new THREE.DirectionalLight(0xeaffff, 1.8);
    directionalLight.position.set(-4.6, 6.8, 3.2);
    scene.add(directionalLight);
    const rimLight = new THREE.DirectionalLight(0x2df0ff, 1.35);
    rimLight.position.set(3.6, 2.4, -5.2);
    scene.add(rimLight);

    function movementGrid(divisions) {{
      const room = new THREE.Group();
      const floor = new THREE.GridHelper(1, divisions);
      floor.material.vertexColors = false;
      floor.material.color.setHex(0xb9b9b9);
      floor.material.transparent = true;
      floor.material.opacity = 0.3;
      floor.material.depthWrite = false;
      floor.material.toneMapped = false;
      room.add(floor);
      for (const [x, y, z, pitch, roll] of [
        [0, 0.5, -0.5, Math.PI / 2, 0],
        [0, 0.5, 0.5, -Math.PI / 2, 0],
        [-0.5, 0.5, 0, 0, -Math.PI / 2],
        [0.5, 0.5, 0, 0, Math.PI / 2],
        [0, 1, 0, Math.PI, 0],
      ]) {{
        const face = new THREE.LineSegments(floor.geometry, floor.material);
        face.position.set(x, y, z);
        face.rotation.set(pitch, 0, roll);
        room.add(face);
      }}
      room.userData.divisions = divisions;
      return room;
    }}

    function sizeMovementGrid(room, size, divisions) {{
      if (room.userData.divisions !== divisions) {{
        const replacement = new THREE.GridHelper(1, divisions);
        room.children[0].geometry.dispose();
        for (const face of room.children) face.geometry = replacement.geometry;
        replacement.material.dispose();
        room.userData.divisions = divisions;
      }}
      room.scale.setScalar(size);
    }}

    const gridViewDirection = new THREE.Vector3();
    const gridFaceNormal = new THREE.Vector3();
    const gridFacePosition = new THREE.Vector3();
    const gridFaceRotation = new THREE.Quaternion();
    function updateMovementGridVisibility(room, camera) {{
      if (!room.visible) return;
      for (const face of room.children) {{
        if (camera.isOrthographicCamera) {{
          camera.getWorldDirection(gridViewDirection).negate();
        }} else {{
          camera.getWorldPosition(gridViewDirection).sub(face.getWorldPosition(gridFacePosition));
        }}
        gridFaceNormal.set(0, 1, 0).applyQuaternion(face.getWorldQuaternion(gridFaceRotation));
        // GridHelper lines have no back faces to cull, so apply the inward-face test here.
        face.visible = gridFaceNormal.dot(gridViewDirection) > 1e-6;
      }}
    }}

    const grid = movementGrid(10);
    scene.add(grid);
    const bakedWearGrid = movementGrid(4);
    bakedWearGrid.visible = false;
    scene.add(bakedWearGrid);
    const mergedBoundsHelper = new THREE.LineSegments(
      new THREE.EdgesGeometry(new THREE.BoxGeometry(1, 1, 1)),
      new THREE.LineBasicMaterial({{ color: 0x38f7ff, transparent: true, opacity: 0.82 }})
    );
    scene.add(mergedBoundsHelper);

    function createHumanoidMaterial(options) {{
      if (wearHumanoidParityEnabled) {{
        return new THREE.MeshLambertMaterial({{
          color: options.color,
          flatShading: true,
          polygonOffset: options.polygonOffset,
          polygonOffsetFactor: options.polygonOffsetFactor,
          polygonOffsetUnits: options.polygonOffsetUnits,
        }});
      }}
      return new THREE.MeshStandardMaterial(options);
    }}

    const limbMaterial = createHumanoidMaterial({{
        color: 0x081317,
        emissive: 0x35f2ff,
        emissiveIntensity: 0.62,
        roughness: 0.28,
        metalness: 0.2,
        polygonOffset: true,
        polygonOffsetFactor: 1,
        polygonOffsetUnits: 1,
        flatShading: true,
      }});
    const torsoMaterial = createHumanoidMaterial({{
        color: 0x0a1519,
        emissive: 0x47f6ff,
        emissiveIntensity: 0.78,
        roughness: 0.22,
        metalness: 0.24,
        polygonOffset: true,
        polygonOffsetFactor: 1,
        polygonOffsetUnits: 1,
        flatShading: true,
      }});
    const headMaterial = createHumanoidMaterial({{
        color: 0x0d1a1f,
        emissive: 0x8afbff,
        emissiveIntensity: 0.9,
        roughness: 0.16,
        metalness: 0.3,
        polygonOffset: true,
        polygonOffsetFactor: 1,
        polygonOffsetUnits: 1,
        flatShading: true,
      }});
    const limbOutlineMaterial = new THREE.LineBasicMaterial({{
        color: 0x44f7ff,
        transparent: true,
        opacity: 0.95,
      }});
    const torsoOutlineMaterial = new THREE.LineBasicMaterial({{
        color: 0x8bfdff,
        transparent: true,
        opacity: 0.98,
      }});
    const headOutlineMaterial = new THREE.LineBasicMaterial({{
        color: 0xe9ffff,
        transparent: true,
        opacity: 1.0,
      }});
    function createStackedPrismGeometry(levels) {{
      const vertices = [];
      const indices = [];
      for (const level of levels) {{
        const halfWidth = level.width * 0.5;
        const halfDepth = level.depth * 0.5;
        const bevelWidth = halfWidth * 0.72;
        const bevelDepth = halfDepth * 0.72;
        vertices.push(
          -bevelWidth, level.y, -halfDepth,
          bevelWidth, level.y, -halfDepth,
          halfWidth, level.y, -bevelDepth,
          halfWidth, level.y, bevelDepth,
          bevelWidth, level.y, halfDepth,
          -bevelWidth, level.y, halfDepth,
          -halfWidth, level.y, bevelDepth,
          -halfWidth, level.y, -bevelDepth
        );
      }}
      for (let index = 0; index < levels.length - 1; index += 1) {{
        const base = index * 8;
        const next = base + 8;
        for (let side = 0; side < 8; side += 1) {{
          const sideNext = (side + 1) % 8;
          indices.push(base + side, base + sideNext, next + sideNext, base + side, next + sideNext, next + side);
        }}
      }}
      const top = (levels.length - 1) * 8;
      for (let side = 1; side < 7; side += 1) {{
        indices.push(0, side + 1, side);
        indices.push(top, top + side, top + side + 1);
      }}
      const geometry = new THREE.BufferGeometry();
      geometry.setAttribute("position", new THREE.Float32BufferAttribute(vertices, 3));
      geometry.setIndex(indices);
      geometry.computeVertexNormals();
      return geometry;
    }}

    function createFacetedHeadGeometry() {{
      return new THREE.IcosahedronGeometry(0.5, 1);
    }}

    const limbGeometry = createStackedPrismGeometry([
      {{ y: -0.5, width: 0.74, depth: 0.68 }},
      {{ y: -0.12, width: 0.96, depth: 0.82 }},
      {{ y: 0.24, width: 0.84, depth: 0.74 }},
      {{ y: 0.5, width: 0.62, depth: 0.58 }},
    ]);
    const torsoSegmentGeometry = createStackedPrismGeometry([
      {{ y: -0.5, width: 0.7, depth: 0.76 }},
      {{ y: 0.05, width: 0.52, depth: 0.6 }},
      {{ y: 0.5, width: 0.64, depth: 0.66 }},
    ]);
    const pelvisGeometry = createStackedPrismGeometry([
      {{ y: -0.5, width: 0.88, depth: 0.72 }},
      {{ y: -0.08, width: 1.0, depth: 0.84 }},
      {{ y: 0.5, width: 0.62, depth: 0.64 }},
    ]);
    const ribcageGeometry = createStackedPrismGeometry([
      {{ y: -0.5, width: 0.58, depth: 0.64 }},
      {{ y: -0.08, width: 0.78, depth: 0.82 }},
      {{ y: 0.32, width: 1.0, depth: 0.78 }},
      {{ y: 0.5, width: 0.84, depth: 0.68 }},
    ]);
    const clavicleGeometry = createStackedPrismGeometry([
      {{ y: -0.5, width: 1.0, depth: 0.7 }},
      {{ y: 0.5, width: 0.86, depth: 0.58 }},
    ]);
    const shoulderGeometry = createStackedPrismGeometry([
      {{ y: -0.5, width: 0.72, depth: 0.7 }},
      {{ y: 0.0, width: 1.0, depth: 1.0 }},
      {{ y: 0.5, width: 0.72, depth: 0.7 }},
    ]);
    const spineGeometry = createStackedPrismGeometry([
      {{ y: -0.5, width: 0.42, depth: 0.52 }},
      {{ y: 0.0, width: 0.32, depth: 0.4 }},
      {{ y: 0.5, width: 0.38, depth: 0.46 }},
    ]);
    const headGeometry = createFacetedHeadGeometry();
    const axisX = new THREE.Vector3(1, 0, 0);
    const axisY = new THREE.Vector3(0, 1, 0);
    const axisZ = new THREE.Vector3(0, 0, 1);
    const tempVector = new THREE.Vector3();
    const tempMidpoint = new THREE.Vector3();
    const tempQuaternion = new THREE.Quaternion();
    const tempScale = new THREE.Vector3();
    const tempPivotedPoint = new THREE.Vector3();
    const tempMatrix = new THREE.Matrix4();
    const tempBoundsBox = new THREE.Box3();
    const tempUnionBox = new THREE.Box3();
    const tempBoundsCorner = new THREE.Vector3();
    const sceneOriginOffset = new THREE.Vector3();
    let suppressSceneOriginOffset = false;
    let suppressPreviewSagittalPlaneAlignment = false;
    let suppressManualModelRotation = false;
    let previewSagittalPlaneAlignmentKey = null;
    let previewSagittalPlaneAlignment = null;
    const sceneRotationQuaternion = new THREE.Quaternion();
    const sceneUp = new THREE.Vector3(0, 1, 0);
    const sceneRight = new THREE.Vector3(1, 0, 0);
    const sceneForward = new THREE.Vector3(0, 0, 1);
    let bakedWearReviewBounds = null;
    let bakedWearRenderFloorY = null;
    let bakedWearElevatedSurfaceMeshes = [];
    // Optional joint-targeted review framing (see focusJoint render option).
    let bakedWearFocus = null;
    let bakedWearFocusLastFraming = null;

    function refreshBakedWearElevatedSurfaces(exportPayload, visible = false) {{
      for (const mesh of bakedWearElevatedSurfaceMeshes) {{
        scene.remove(mesh);
        mesh.geometry.dispose();
        mesh.material.dispose();
      }}
      bakedWearElevatedSurfaceMeshes = [];
      const surfaces = visible && Array.isArray(exportPayload?.elevatedSupportSurfaces)
        ? exportPayload.elevatedSupportSurfaces
        : [];
      for (const surface of surfaces) {{
        const center = surface?.center;
        const size = Number(surface?.size);
        const depth = Number(surface?.depth ?? surface?.size);
        const thickness = Number(surface?.thickness);
        const topY = Number(surface?.topY);
        if (!Array.isArray(center) || center.length < 3 || !Number.isFinite(size)
            || !Number.isFinite(thickness) || !Number.isFinite(topY)) {{
          continue;
        }}
        const mesh = new THREE.Mesh(
          new THREE.BoxGeometry(size, thickness, depth),
          new THREE.MeshLambertMaterial({{
            color: 0x173f46,
            flatShading: true,
            transparent: true,
            opacity: 0.32,
            depthWrite: false,
          }})
        );
        mesh.renderOrder = -1;
        mesh.position.set(Number(center[0]), topY - thickness * 0.5, Number(center[2]));
        if (Array.isArray(surface.orientationPoint)) {{
          mesh.rotation.y = -Math.atan2(Number(surface.orientationPoint[2]) - Number(center[2]),
                                      Number(surface.orientationPoint[0]) - Number(center[0]));
        }}
        scene.add(mesh);
        bakedWearElevatedSurfaceMeshes.push(mesh);
      }}
    }}

    function isTorsoCapsule(capsule) {{
      const key = `${{capsule.start}}->${{capsule.end}}`;
      return key === "pelvis->spine1"
        || key === "spine1->spine2"
        || key === "spine2->spine3"
        || key === "spine3->neck"
        || key === "neck->left_collar"
        || key === "left_collar->left_shoulder"
        || key === "neck->right_collar"
        || key === "right_collar->right_shoulder";
    }}

    function isLegCapsule(capsule) {{
      const key = `${{capsule.start}}->${{capsule.end}}`;
      return key === "left_hip->left_knee"
        || key === "left_knee->left_ankle"
        || key === "left_ankle->left_foot"
        || key === "right_hip->right_knee"
        || key === "right_knee->right_ankle"
        || key === "right_ankle->right_foot";
    }}

    function isFootCapsule(capsule) {{
      const key = `${{capsule.start}}->${{capsule.end}}`;
      return key === "left_ankle->left_foot" || key === "right_ankle->right_foot";
    }}

    function isArmCapsule(capsule) {{
      const key = `${{capsule.start}}->${{capsule.end}}`;
      return key === "left_shoulder->left_elbow"
        || key === "left_elbow->left_wrist"
        || key === "left_wrist->left_hand"
        || key === "right_shoulder->right_elbow"
        || key === "right_elbow->right_wrist"
        || key === "right_wrist->right_hand";
    }}

    function isForearmCapsule(capsule) {{
      const key = `${{capsule.start}}->${{capsule.end}}`;
      return key === "left_elbow->left_wrist" || key === "right_elbow->right_wrist";
    }}

    function limbProfileForCapsule(capsule, radius) {{
      const key = `${{capsule.start}}->${{capsule.end}}`;
      const profiles = wearHumanoidGeometry.limbs ?? {{}};
      const resolvedProfile = key.includes("hip->") && key.includes("knee")
        ? profiles.hipToKnee
        : key.includes("knee->") && key.includes("ankle")
          ? profiles.kneeToAnkle
          : key.includes("shoulder->") && key.includes("elbow")
            ? profiles.shoulderToElbow
            : key.includes("elbow->") && key.includes("wrist")
              ? profiles.elbowToWrist
              : null;
      if (resolvedProfile) {{
        const width = (Number(resolvedProfile.startWidth) + Number(resolvedProfile.endWidth)) * 0.5;
        return {{
          width,
          depth: width * Number(resolvedProfile.depthScale) * 2.0,
        }};
      }}
      if (key.includes("hip->") && key.includes("knee")) {{
        return {{ width: radius * 1.95, depth: radius * 1.42 }};
      }}
      if (key.includes("knee->") && key.includes("ankle")) {{
        return {{ width: radius * 1.55, depth: radius * 1.12 }};
      }}
      if (key.includes("ankle->") && key.includes("foot")) {{
        return {{ width: radius * 1.28, depth: radius * 0.82 }};
      }}
      if (key.includes("shoulder->") && key.includes("elbow")) {{
        return {{ width: radius * 1.62, depth: radius * 1.08 }};
      }}
      if (key.includes("elbow->") && key.includes("wrist")) {{
        return {{ width: radius * 1.28, depth: radius * 0.88 }};
      }}
      if (key.includes("collar->") && key.includes("shoulder")) {{
        return {{ width: radius * 1.18, depth: radius * 0.82 }};
      }}
      return {{ width: radius * 1.18, depth: radius * 0.9 }};
    }}

    function projectedAxis(axis, planeNormal) {{
      if (!axis || !planeNormal) {{
        return null;
      }}
      const projected = axis.clone().sub(
        planeNormal.clone().multiplyScalar(axis.dot(planeNormal))
      );
      if (projected.lengthSq() <= 1e-8) {{
        return null;
      }}
      return projected.normalize();
    }}

    function attachOutline(mesh, outlineMaterial) {{
      const outline = new THREE.LineSegments(
        new THREE.EdgesGeometry(mesh.geometry),
        outlineMaterial
      );
      outline.renderOrder = 2;
      mesh.userData.outline = outline;
      mesh.userData.outlineMaterial = outlineMaterial;
      mesh.add(outline);
      return mesh;
    }}

    const limbNodes = payload.capsules
        .filter((capsule) => !isTorsoCapsule(capsule))
        .map((capsule) => {{
        const mesh = attachOutline(new THREE.Mesh(limbGeometry, limbMaterial), limbOutlineMaterial);
        scene.add(mesh);
        return {{
          capsule,
          mesh,
        }};
      }});

    const pelvisMesh = attachOutline(new THREE.Mesh(pelvisGeometry, torsoMaterial), torsoOutlineMaterial);
    const coreShellMesh = attachOutline(new THREE.Mesh(torsoSegmentGeometry.clone(), torsoMaterial), torsoOutlineMaterial);
    coreShellMesh.visible = false;
    const spineMeshes = [0, 1, 2, 3].map(() => attachOutline(new THREE.Mesh(spineGeometry, torsoMaterial), torsoOutlineMaterial));
    const abdomenMesh = attachOutline(new THREE.Mesh(torsoSegmentGeometry, torsoMaterial), torsoOutlineMaterial);
    const chestMesh = attachOutline(new THREE.Mesh(ribcageGeometry, torsoMaterial), torsoOutlineMaterial);
    const upperChestMesh = attachOutline(new THREE.Mesh(spineGeometry, torsoMaterial), torsoOutlineMaterial);
    const leftShoulderMassMesh = attachOutline(new THREE.Mesh(shoulderGeometry, torsoMaterial), torsoOutlineMaterial);
    const rightShoulderMassMesh = attachOutline(new THREE.Mesh(shoulderGeometry, torsoMaterial), torsoOutlineMaterial);
    const clavicleMesh = attachOutline(new THREE.Mesh(clavicleGeometry, torsoMaterial), torsoOutlineMaterial);
    scene.add(pelvisMesh);
    scene.add(coreShellMesh);
    for (const mesh of spineMeshes) {{
      scene.add(mesh);
    }}
    scene.add(abdomenMesh);
    scene.add(chestMesh);
    scene.add(upperChestMesh);
    scene.add(leftShoulderMassMesh);
    scene.add(rightShoulderMassMesh);
    scene.add(clavicleMesh);

    const headMesh = attachOutline(new THREE.Mesh(headGeometry, headMaterial), headOutlineMaterial);
    scene.add(headMesh);
    const proceduralBodyMeshes = [
      pelvisMesh,
      coreShellMesh,
      ...spineMeshes,
      abdomenMesh,
      chestMesh,
      upperChestMesh,
      leftShoulderMassMesh,
      rightShoulderMassMesh,
      clavicleMesh,
      headMesh,
      ...limbNodes.map((node) => node.mesh),
    ];
    function createTransparentOriginalMaterial(sourceMaterial) {{
      const material = sourceMaterial.clone();
      if (material.color) {{
        material.color.setHex(0xffb000);
      }}
      if (material.emissive) {{
        material.emissive.setHex(0xff5a00);
        material.emissiveIntensity = 1.15;
      }}
      material.transparent = true;
      material.opacity = 0.54;
      material.depthWrite = false;
      material.depthTest = false;
      material.polygonOffset = true;
      material.polygonOffsetFactor = -1.5;
      material.polygonOffsetUnits = -1.5;
      return material;
    }}
    const comparisonBodyMeshes = proceduralBodyMeshes.map((sourceMesh) => {{
      const mesh = new THREE.Mesh(
        sourceMesh.geometry.clone(),
        createTransparentOriginalMaterial(sourceMesh.material)
      );
      mesh.visible = false;
      mesh.renderOrder = 9;
      scene.add(mesh);
      return {{ sourceMesh, mesh }};
    }});
    const skeletonLineMaterial = new THREE.LineBasicMaterial({{
      color: 0x64f7ff,
      transparent: true,
      opacity: 0.22,
    }});
    const skeletonSurfaceMaterial = new THREE.MeshStandardMaterial({{
      color: 0x071014,
      emissive: 0x4ff7ff,
      emissiveIntensity: 0.58,
      roughness: 0.18,
      metalness: 0.22,
      flatShading: true,
    }});
    const jointNodeMaterial = createHumanoidMaterial({{
      color: 0x0d171c,
      emissive: 0xc7ffff,
      emissiveIntensity: 0.72,
      roughness: 0.14,
      metalness: 0.18,
      flatShading: true,
    }});
    const jointNodeGeometry = new THREE.SphereGeometry(1, 7, 6);
    const skeletonChains = [
      ["left_foot", "left_ankle", "left_knee", "left_hip", "pelvis", "right_hip", "right_knee", "right_ankle", "right_foot"],
      ["pelvis", "spine1", "spine2", "spine3", "neck", "head"],
      ["neck", "left_collar", "left_shoulder", "left_elbow", "left_wrist", "left_hand"],
      ["neck", "right_collar", "right_shoulder", "right_elbow", "right_wrist", "right_hand"],
    ];
    const skeletonLines = skeletonChains.map((jointNames) => {{
      const geometry = new THREE.BufferGeometry().setFromPoints([
        new THREE.Vector3(0, 0, 0),
        new THREE.Vector3(0, 0, 0),
      ]);
      const line = new THREE.Line(geometry, skeletonLineMaterial);
      scene.add(line);
      return {{ jointNames, line }};
    }});
    const skeletonSurfaces = skeletonChains.map((jointNames) => {{
      const curve = new THREE.CatmullRomCurve3([
        new THREE.Vector3(0, 0, 0),
        new THREE.Vector3(0, 1, 0),
      ]);
      const mesh = new THREE.Mesh(
        new THREE.ExtrudeGeometry(new THREE.Shape(), {{ steps: 1, depth: 0.01, bevelEnabled: false }}),
        skeletonSurfaceMaterial
      );
      scene.add(mesh);
      return {{ jointNames, mesh }};
    }});
    const jointNodeNames = Array.from(new Set(skeletonChains.flat()));
    const jointNodeMeshes = jointNodeNames.map((jointName) => {{
      const mesh = new THREE.Mesh(jointNodeGeometry, jointNodeMaterial);
      scene.add(mesh);
      return {{ jointName, mesh }};
    }});
    const comparisonLineMaterial = new THREE.LineBasicMaterial({{
      color: 0xff6b4a,
      transparent: true,
      opacity: 0.0,
      depthTest: false,
    }});
    const comparisonNodeMaterial = new THREE.MeshBasicMaterial({{
      color: 0xff6b4a,
      transparent: true,
      opacity: 0.0,
      depthTest: false,
    }});
    const comparisonLines = skeletonChains.map((jointNames) => {{
      const geometry = new THREE.BufferGeometry().setFromPoints([
        new THREE.Vector3(0, 0, 0),
        new THREE.Vector3(0, 0, 0),
      ]);
      const line = new THREE.Line(geometry, comparisonLineMaterial);
      line.visible = false;
      line.renderOrder = 5;
      scene.add(line);
      return {{ jointNames, line }};
    }});
    const comparisonNodeMeshes = jointNodeNames.map((jointName) => {{
      const mesh = new THREE.Mesh(jointNodeGeometry, comparisonNodeMaterial);
      mesh.visible = false;
      mesh.renderOrder = 6;
      scene.add(mesh);
      return {{ jointName, mesh }};
    }});

    function setLitMaterial(material, color, emissive, emissiveIntensity, roughness, metalness) {{
      if (material.color) {{
        material.color.setHex(color);
      }}
      if (material.emissive) {{
        material.emissive.setHex(emissive);
        material.emissiveIntensity = emissiveIntensity;
      }}
      material.roughness = roughness;
      material.metalness = metalness;
      material.needsUpdate = true;
    }}

    function setLineMaterial(material, color, opacity) {{
      material.color.setHex(color);
      material.opacity = opacity;
      material.needsUpdate = true;
    }}

    function applyVlmReviewStyle() {{
      if (wearHumanoidParityEnabled && !vlmReviewStyle) {{
        const appearance = wearHumanoidGeometry.appearance ?? {{}};
        const primaryFill = new THREE.Color(appearance.primaryFill ?? "#fe6a07").getHex();
        const jointFill = new THREE.Color(appearance.jointFill ?? "#5a5a5a").getHex();
        renderer.setClearColor(appearance.background ?? "#000000", 1);
        renderer.toneMapping = THREE.NoToneMapping;
        renderer.toneMappingExposure = 1.0;
        const ambientLightLevel = Number(appearance.ambientLightLevel ?? 0.48);
        const keyLightStrength = Number(appearance.keyLightStrength ?? 0.32);
        const fillLightStrength = Number(appearance.fillLightStrength ?? 0.15);
        const hemisphereLightStrength = Number(appearance.hemisphereLightStrength ?? 0.05);
        ambientLight.color.setHex(0xffffff);
        ambientLight.intensity = ambientLightLevel;
        hemiLight.intensity = hemisphereLightStrength;
        rimLight.intensity = fillLightStrength;
        directionalLight.color.setHex(0xffffff);
        directionalLight.intensity = keyLightStrength;
        const lightYaw = (
          Number(wearHumanoidGeometry.view?.yawDegrees ?? -28.0)
          + Number(appearance.keyLightYawOffsetDegrees ?? -25.0)
        ) * Math.PI / 180.0;
        const lightElevation = Number(
          appearance.keyLightElevationDegrees ?? 50.0
        ) * Math.PI / 180.0;
        directionalLight.position.set(
          Math.sin(lightYaw) * Math.cos(lightElevation),
          Math.sin(lightElevation),
          Math.cos(lightYaw) * Math.cos(lightElevation)
        );
        for (const material of [limbMaterial, torsoMaterial, headMaterial]) {{
          setLitMaterial(material, primaryFill, 0x000000, 0.0, 1.0, 0.0);
        }}
        setLitMaterial(jointNodeMaterial, jointFill, 0x000000, 0.0, 1.0, 0.0);
        setLineMaterial(limbOutlineMaterial, primaryFill, 0.0);
        setLineMaterial(torsoOutlineMaterial, primaryFill, 0.0);
        setLineMaterial(headOutlineMaterial, primaryFill, 0.0);
        grid.visible = false;
        bakedWearGrid.visible = shouldShowBakedWearGrid();
        refreshMergedBoundsHelper();
        return;
      }}
      renderer.setClearColor(vlmReviewStyle ? 0xf8fafc : 0x101418, 1);
      renderer.toneMappingExposure = vlmReviewStyle ? 1.18 : 1.05;
      ambientLight.color.setHex(vlmReviewStyle ? 0xffffff : 0x29404b);
      ambientLight.intensity = vlmReviewStyle ? 1.25 : 0.5;
      hemiLight.color.setHex(vlmReviewStyle ? 0xffffff : 0x9ff7ff);
      hemiLight.groundColor.setHex(vlmReviewStyle ? 0xd6dde3 : 0x03070a);
      hemiLight.intensity = vlmReviewStyle ? 1.15 : 0.95;
      directionalLight.color.setHex(vlmReviewStyle ? 0xffffff : 0xeaffff);
      directionalLight.intensity = vlmReviewStyle ? 1.45 : 1.8;
      rimLight.color.setHex(vlmReviewStyle ? 0x35526f : 0x2df0ff);
      rimLight.intensity = vlmReviewStyle ? 0.55 : 1.35;
      grid.visible = !renderingBakedWearPayload && !vlmReviewStyle;
      bakedWearGrid.visible = shouldShowBakedWearGrid();

      if (vlmReviewStyle) {{
        setLitMaterial(limbMaterial, 0x2563eb, 0x000000, 0.0, 0.74, 0.0);
        setLitMaterial(torsoMaterial, 0x334155, 0x000000, 0.0, 0.78, 0.0);
        setLitMaterial(headMaterial, 0x7c3aed, 0x000000, 0.0, 0.72, 0.0);
        setLineMaterial(limbOutlineMaterial, 0x0f172a, 1.0);
        setLineMaterial(torsoOutlineMaterial, 0x0f172a, 1.0);
        setLineMaterial(headOutlineMaterial, 0x3b0764, 1.0);
        setLitMaterial(skeletonSurfaceMaterial, 0x2563eb, 0x000000, 0.0, 0.74, 0.0);
        setLitMaterial(jointNodeMaterial, 0xf97316, 0x000000, 0.0, 0.68, 0.0);
        setLineMaterial(skeletonLineMaterial, 0x0f172a, 0.72);
      }} else {{
        setLitMaterial(limbMaterial, 0x081317, 0x35f2ff, 0.62, 0.28, 0.2);
        setLitMaterial(torsoMaterial, 0x0a1519, 0x47f6ff, 0.78, 0.22, 0.24);
        setLitMaterial(headMaterial, 0x0d1a1f, 0x8afbff, 0.9, 0.16, 0.3);
        setLineMaterial(limbOutlineMaterial, 0x44f7ff, 0.95);
        setLineMaterial(torsoOutlineMaterial, 0x8bfdff, 0.98);
        setLineMaterial(headOutlineMaterial, 0xe9ffff, 1.0);
        setLitMaterial(skeletonSurfaceMaterial, 0x071014, 0x4ff7ff, 0.58, 0.18, 0.22);
        setLitMaterial(jointNodeMaterial, 0x0d171c, 0xc7ffff, 0.72, 0.14, 0.18);
        setLineMaterial(skeletonLineMaterial, 0x64f7ff, 0.22);
      }}
      refreshMergedBoundsHelper();
    }}

    const previewBoundsObjects = [
      ...proceduralBodyMeshes,
      ...skeletonLines.map((entry) => entry.line),
      ...skeletonSurfaces.map((entry) => entry.mesh),
      ...jointNodeMeshes.map((entry) => entry.mesh),
      ...comparisonLines.map((entry) => entry.line),
      ...comparisonNodeMeshes.map((entry) => entry.mesh),
    ];

    function computeBaseSceneBounds(currentFixedRoot) {{
      const frames = playbackState.boundsFrames;
      if (frames.length === 0) {{
        return {{
          minX: -0.8,
          maxX: 0.8,
          minY: -0.2,
          maxY: 1.4,
          minZ: -0.8,
          maxZ: 0.8,
        }};
      }}
      let minX = Number.POSITIVE_INFINITY;
      let maxX = Number.NEGATIVE_INFINITY;
      let minY = Number.POSITIVE_INFINITY;
      let maxY = Number.NEGATIVE_INFINITY;
      let minZ = Number.POSITIVE_INFINITY;
      let maxZ = Number.NEGATIVE_INFINITY;
      for (const frame of frames) {{
        activeRenderFrame = frame;
        const frameTranslation = currentFixedRoot ? getFrameTranslation(frame) : [0, 0, 0];
        for (const jointName of payload.jointNames) {{
          const point = frame.joints[jointName];
          if (!Array.isArray(point) || point.length < 3) {{
            continue;
          }}
          const worldPoint = toBaseWorldPoint(point, frameTranslation, false, jointName, currentFixedRoot);
          minX = Math.min(minX, worldPoint.x);
          maxX = Math.max(maxX, worldPoint.x);
          minY = Math.min(minY, worldPoint.y);
          maxY = Math.max(maxY, worldPoint.y);
          minZ = Math.min(minZ, worldPoint.z);
          maxZ = Math.max(maxZ, worldPoint.z);
        }}
      }}
      if (!Number.isFinite(minX) || !Number.isFinite(maxX)) {{
        return {{
          minX: -0.8,
          maxX: 0.8,
          minY: -0.2,
          maxY: 1.4,
          minZ: -0.8,
          maxZ: 0.8,
        }};
      }}
      return {{ minX, maxX, minY, maxY, minZ, maxZ }};
    }}

    function buildProfileShape(width, depth) {{
      const shape = new THREE.Shape();
      const halfWidth = width * 0.5;
      const halfDepth = depth * 0.5;
      shape.moveTo(-halfWidth, -halfDepth);
      shape.lineTo(halfWidth, -halfDepth);
      shape.quadraticCurveTo(halfWidth * 1.08, 0, halfWidth, halfDepth);
      shape.lineTo(-halfWidth, halfDepth);
      shape.quadraticCurveTo(-halfWidth * 1.08, 0, -halfWidth, -halfDepth);
      return shape;
    }}

    function chainProfileDimensions(jointNames) {{
      if (jointNames.length >= 8) {{
        return {{ width: 0.14, depth: 0.09 }};
      }}
      if (jointNames.includes("head")) {{
        return {{ width: 0.1, depth: 0.08 }};
      }}
      return {{ width: 0.08, depth: 0.055 }};
    }}

    function computeSceneBounds(currentFixedRoot) {{
      const frames = playbackState.boundsFrames;
      if (frames.length === 0) {{
        return computeBaseSceneBounds(currentFixedRoot);
      }}
      let minX = Number.POSITIVE_INFINITY;
      let maxX = Number.NEGATIVE_INFINITY;
      let minY = Number.POSITIVE_INFINITY;
      let maxY = Number.NEGATIVE_INFINITY;
      let minZ = Number.POSITIVE_INFINITY;
      let maxZ = Number.NEGATIVE_INFINITY;
      for (const frame of frames) {{
        activeRenderFrame = frame;
        const frameTranslation = currentFixedRoot ? getFrameTranslation(frame) : [0, 0, 0];
        for (const jointName of payload.jointNames) {{
          const point = frame.joints[jointName];
          if (!Array.isArray(point) || point.length < 3) {{
            continue;
          }}
          const worldPoint = toWorldPoint(point, frameTranslation, currentFixedRoot, false, jointName);
          minX = Math.min(minX, worldPoint.x);
          maxX = Math.max(maxX, worldPoint.x);
          minY = Math.min(minY, worldPoint.y);
          maxY = Math.max(maxY, worldPoint.y);
          minZ = Math.min(minZ, worldPoint.z);
          maxZ = Math.max(maxZ, worldPoint.z);
        }}
      }}
      if (!Number.isFinite(minX) || !Number.isFinite(maxX)) {{
        return computeBaseSceneBounds(currentFixedRoot);
      }}
      return {{ minX, maxX, minY, maxY, minZ, maxZ }};
    }}

    function computeOrientedSceneBounds(currentFixedRoot) {{
      const frames = playbackState.boundsFrames;
      if (frames.length === 0) {{
        return computeSceneBounds(currentFixedRoot);
      }}
      refreshSceneBasis();
      const inverseSceneRotation = sceneRotationQuaternion.clone().invert();
      let minX = Number.POSITIVE_INFINITY;
      let maxX = Number.NEGATIVE_INFINITY;
      let minY = Number.POSITIVE_INFINITY;
      let maxY = Number.NEGATIVE_INFINITY;
      let minZ = Number.POSITIVE_INFINITY;
      let maxZ = Number.NEGATIVE_INFINITY;
      suppressSceneOriginOffset = true;
      for (const frame of frames) {{
        updateSceneForFrame(frame);
        scene.updateMatrixWorld(true);
        tempUnionBox.makeEmpty();
        for (const object of previewBoundsObjects) {{
          if (!object.visible) {{
            continue;
          }}
          tempBoundsBox.setFromObject(object);
          if (tempBoundsBox.isEmpty()) {{
            continue;
          }}
          tempUnionBox.union(tempBoundsBox);
        }}
        if (tempUnionBox.isEmpty()) {{
          continue;
        }}
        for (const x of [tempUnionBox.min.x, tempUnionBox.max.x]) {{
          for (const y of [tempUnionBox.min.y, tempUnionBox.max.y]) {{
            for (const z of [tempUnionBox.min.z, tempUnionBox.max.z]) {{
              tempBoundsCorner.set(x, y, z).applyQuaternion(inverseSceneRotation);
              minX = Math.min(minX, tempBoundsCorner.x);
              maxX = Math.max(maxX, tempBoundsCorner.x);
              minY = Math.min(minY, tempBoundsCorner.y);
              maxY = Math.max(maxY, tempBoundsCorner.y);
              minZ = Math.min(minZ, tempBoundsCorner.z);
              maxZ = Math.max(maxZ, tempBoundsCorner.z);
            }}
          }}
        }}
      }}
      suppressSceneOriginOffset = false;
      if (!Number.isFinite(minX) || !Number.isFinite(maxX) || !Number.isFinite(minY) || !Number.isFinite(maxY)) {{
        return computeSceneBounds(currentFixedRoot);
      }}
      const horizontalPadding = 0.08;
      const verticalPadding = 0.08;
      const bounds = {{
        minX: minX - horizontalPadding,
        maxX: maxX + horizontalPadding,
        minY: minY - verticalPadding,
        maxY: maxY + verticalPadding,
        minZ: minZ - horizontalPadding,
        maxZ: maxZ + horizontalPadding,
      }};
      return bounds;
    }}

    function getFrameBounds(frame) {{
      let minX = Number.POSITIVE_INFINITY;
      let maxX = Number.NEGATIVE_INFINITY;
      let minY = Number.POSITIVE_INFINITY;
      let maxY = Number.NEGATIVE_INFINITY;
      let minZ = Number.POSITIVE_INFINITY;
      let maxZ = Number.NEGATIVE_INFINITY;
      for (const jointName of payload.jointNames) {{
        const point = frame.joints[jointName];
        if (!Array.isArray(point) || point.length < 3) {{
          continue;
        }}
        minX = Math.min(minX, point[0]);
        maxX = Math.max(maxX, point[0]);
        minY = Math.min(minY, point[1]);
        maxY = Math.max(maxY, point[1]);
        minZ = Math.min(minZ, point[2]);
        maxZ = Math.max(maxZ, point[2]);
      }}
      if (!Number.isFinite(minX) || !Number.isFinite(maxX)) {{
        return null;
      }}
      return {{ minX, maxX, minY, maxY, minZ, maxZ }};
    }}

    function getFrameRootPoint(frame, preferredRootJoint) {{
      const rootCandidates = [
        preferredRootJoint,
        "pelvis",
        "spine1",
      ];
      for (const jointName of rootCandidates) {{
        if (typeof jointName !== "string" || jointName.length === 0) {{
          continue;
        }}
        const point = frame.joints[jointName];
        if (Array.isArray(point) && point.length >= 3) {{
          return {{
            x: point[0],
            y: point[1],
            z: point[2],
          }};
        }}
      }}
      return null;
    }}

    function boundsCenterToWorld(bounds) {{
      const localCenter = new THREE.Vector3(
        (bounds.minX + bounds.maxX) * 0.5,
        (bounds.minY + bounds.maxY) * 0.5,
        (bounds.minZ + bounds.maxZ) * 0.5
      );
      localCenter.sub(sceneOriginOffset);
      refreshSceneBasis();
      localCenter.applyQuaternion(sceneRotationQuaternion);
      return localCenter;
    }}

    function estimateSceneOrigin(currentFixedRoot) {{
      const bounds = getCachedSceneBounds(currentFixedRoot);
      const worldCenter = boundsCenterToWorld(bounds);
      return [worldCenter.x, worldCenter.y, worldCenter.z];
    }}

    function shouldShowBakedWearGrid() {{
      return renderingBakedWearPayload && !vlmReviewStyle && bakedWearGroundContactMode !== "none";
    }}

    function bakedWearFloorCenter() {{
      const bounds = bakedWearReviewBounds.sourceBounds;
      return {{ x: (bounds.minX + bounds.maxX) * 0.5, z: (bounds.minZ + bounds.maxZ) * 0.5 }};
    }}

    function refreshGroundPlacement() {{
      if (renderingBakedWearPayload && bakedWearReviewBounds?.sourceBounds) {{
        const bounds = bakedWearReviewBounds.sourceBounds;
        const height = Math.max(0.001, bounds.maxY - bounds.minY);
        const cellSize = 0.25;
        const floorY = Number.isFinite(bakedWearRenderFloorY)
          ? bakedWearRenderFloorY
          : bakedWearGroundContactMode === "none"
          ? bounds.minY - {UNIFORM_CAPSULE_RADIUS} - height * 0.04
          : bounds.minY;
        const framingDivisions = Math.max(1, Math.ceil(
          Math.max(bounds.maxX - bounds.minX, bounds.maxZ - bounds.minZ) * 1.24 / cellSize
        ));
        const divisions = Math.max(framingDivisions, Math.ceil((bounds.maxY - floorY + cellSize * 0.5) / cellSize));
        const floorCenter = bakedWearFloorCenter();
        bakedWearGrid.position.set(
          floorCenter.x,
          floorY,
          floorCenter.z
        );
        bakedWearGrid.quaternion.identity();
        sizeMovementGrid(bakedWearGrid, divisions * cellSize, divisions);
        bakedWearGrid.userData.framingSize = framingDivisions * cellSize;
        bakedWearGrid.visible = shouldShowBakedWearGrid();
        grid.visible = false;
        return;
      }}
      bakedWearGrid.visible = false;
      const bounds = getCachedSceneBounds(fixedRoot);
      refreshSceneBasis();
      const renderGroundPlane = payload.ground?.renderGroundPlane;
      const groundNormal = renderGroundPlane?.normal;
      const groundOffset = Number(renderGroundPlane?.offset);
      const normalY = Array.isArray(groundNormal) && groundNormal.length >= 3
        ? Number(groundNormal[1])
        : Number.NaN;
      const authoritativeFloorY = Number.isFinite(groundOffset)
        && Number.isFinite(normalY)
        && Math.abs(normalY) >= 0.8
        ? -groundOffset / normalY
        : null;
      const visualClearance = Math.max(0, Number(payload.groundVisualClearance) || 0);
      const floorY = authoritativeFloorY == null
        ? bounds.minY + 0.08 - visualClearance
        : authoritativeFloorY - visualClearance;
      const localCenter = new THREE.Vector3(
        (bounds.minX + bounds.maxX) * 0.5,
        floorY,
        (bounds.minZ + bounds.maxZ) * 0.5
      );
      localCenter.sub(sceneOriginOffset);
      localCenter.applyQuaternion(sceneRotationQuaternion);
      grid.position.copy(localCenter);
      grid.quaternion.copy(sceneRotationQuaternion);
      const rawDivisions = Math.ceil(Math.max(
        3.5, (bounds.maxX - bounds.minX) * 1.24, (bounds.maxZ - bounds.minZ) * 1.24, bounds.maxY - floorY
      ) / 0.35);
      sizeMovementGrid(grid, rawDivisions * 0.35, rawDivisions);
      grid.visible = !vlmReviewStyle;
    }}

    function refreshMergedBoundsHelper() {{
      if (vlmReviewStyle || !showBoundsHelper) {{
        mergedBoundsHelper.visible = false;
        return;
      }}
      const bounds = getCachedSceneBounds(fixedRoot);
      if (!bounds) {{
        mergedBoundsHelper.visible = false;
        return;
      }}
      refreshSceneBasis();
      mergedBoundsHelper.visible = true;
      mergedBoundsHelper.position.set(
        (bounds.minX + bounds.maxX) * 0.5,
        (bounds.minY + bounds.maxY) * 0.5,
        (bounds.minZ + bounds.maxZ) * 0.5
      ).sub(sceneOriginOffset).applyQuaternion(sceneRotationQuaternion);
      mergedBoundsHelper.quaternion.copy(sceneRotationQuaternion);
      mergedBoundsHelper.scale.set(
        Math.max(0.001, bounds.maxX - bounds.minX),
        Math.max(0.001, bounds.maxY - bounds.minY),
        Math.max(0.001, bounds.maxZ - bounds.minZ)
      );
    }}

    function buildActiveRangeCacheKey() {{
      const frames = playbackState.frames ?? [];
      const firstFrame = frames[0] ?? null;
      const lastFrame = frames.length > 0 ? frames[frames.length - 1] : null;
      return [
        selectedLoopIndex,
        currentLoop?.startFrame ?? "",
        currentLoop?.endFrame ?? "",
        currentLoop?.startTimeSec ?? "",
        currentLoop?.endTimeSec ?? "",
        frames.length,
        frameFootLockKey(firstFrame),
        frameFootLockKey(lastFrame),
      ].join("|");
    }}

    function buildSceneBoundsCacheKey(currentFixedRoot) {{
      return `${{currentFixedRoot}}|${{lockYRoot}}|${{lockPlantedFeet}}|${{lockPlantedHands}}|${{autoWorldAlignmentEnabled}}|${{sceneInverted}}|${{manualModelRotationCacheKey()}}|${{buildActiveRangeCacheKey()}}|previewSagittalPlaneGridAlignment:v1`;
    }}

    function invalidateSceneBoundsCache() {{
      wearStableSidesByFrame = null;
      wearStableBodyAxesByFrame = null;
      cachedSceneBoundsKey = null;
      cachedSceneBounds = null;
      previewSagittalPlaneAlignmentKey = null;
      previewSagittalPlaneAlignment = null;
      footLockCorrectionsKey = null;
      footLockCorrections = new Map();
      lockedJointFrameKey = null;
      lockedJointPositions = new Map();
      stableLegPoleVectorsKey = null;
      stableLegPoleVectors = new Map();
    }}

    function getCachedSceneBounds(currentFixedRoot) {{
      const key = buildSceneBoundsCacheKey(currentFixedRoot);
      if (cachedSceneBoundsKey !== key || cachedSceneBounds == null) {{
        cachedSceneBounds = computeOrientedSceneBounds(currentFixedRoot);
        cachedSceneBoundsKey = key;
        sceneOriginOffset.set(
          (cachedSceneBounds.minX + cachedSceneBounds.maxX) * 0.5,
          (cachedSceneBounds.minY + cachedSceneBounds.maxY) * 0.5,
          (cachedSceneBounds.minZ + cachedSceneBounds.maxZ) * 0.5
        );
      }}
      return cachedSceneBounds;
    }}

    function findFrameCursorClosestToBoundsCenter() {{
      const frames = playbackState.frames;
      if (!frames || frames.length === 0) {{
        return 0;
      }}
      const bounds = getCachedSceneBounds(fixedRoot);
      const targetX = (bounds.minX + bounds.maxX) * 0.5;
      const targetY = (bounds.minY + bounds.maxY) * 0.5;
      const targetZ = (bounds.minZ + bounds.maxZ) * 0.5;
      refreshSceneBasis();
      const inverseSceneRotation = sceneRotationQuaternion.clone().invert();
      let bestIndex = 0;
      let bestDistance = Number.POSITIVE_INFINITY;
      frames.forEach((frame, index) => {{
        activeRenderFrame = frame;
        const frameTranslation = fixedRoot ? getFrameTranslation(frame) : [0, 0, 0];
        let minX = Number.POSITIVE_INFINITY;
        let maxX = Number.NEGATIVE_INFINITY;
        let minY = Number.POSITIVE_INFINITY;
        let maxY = Number.NEGATIVE_INFINITY;
        let minZ = Number.POSITIVE_INFINITY;
        let maxZ = Number.NEGATIVE_INFINITY;
        for (const jointName of payload.jointNames) {{
          const point = frame.joints[jointName];
          if (!Array.isArray(point) || point.length < 3) {{
            continue;
          }}
          tempBoundsCorner.copy(toWorldPoint(point, frameTranslation, fixedRoot, false, jointName)).applyQuaternion(inverseSceneRotation);
          minX = Math.min(minX, tempBoundsCorner.x);
          maxX = Math.max(maxX, tempBoundsCorner.x);
          minY = Math.min(minY, tempBoundsCorner.y);
          maxY = Math.max(maxY, tempBoundsCorner.y);
          minZ = Math.min(minZ, tempBoundsCorner.z);
          maxZ = Math.max(maxZ, tempBoundsCorner.z);
        }}
        if (!Number.isFinite(minX) || !Number.isFinite(maxX)) {{
          return;
        }}
        const centerX = (minX + maxX) * 0.5;
        const centerY = (minY + maxY) * 0.5;
        const centerZ = (minZ + maxZ) * 0.5;
        const distance =
          (centerX - targetX) ** 2
          + (centerY - targetY) ** 2
          + (centerZ - targetZ) ** 2;
        if (distance < bestDistance) {{
          bestDistance = distance;
          bestIndex = index;
        }}
      }});
      return bestIndex;
    }}

    function refreshCameraTarget() {{
      cameraTarget.copy(boundsCenterToWorld(getCachedSceneBounds(fixedRoot)));
    }}

    function resetCameraOrbitFromBounds() {{
      const bounds = getCachedSceneBounds(fixedRoot);
      const width = Math.max(0.001, bounds.maxX - bounds.minX);
      const height = Math.max(0.001, bounds.maxY - bounds.minY);
      const depth = Math.max(0.001, bounds.maxZ - bounds.minZ);
      const horizontalAspect = width / Math.max(0.001, depth);
      yaw = horizontalAspect >= 1.15 ? 0.0 : 0.22;
      pitch = height >= Math.max(width, depth) * 0.95 ? 0.16 : 0.22;
      cameraTarget.copy(boundsCenterToWorld(bounds));
    }}

    function refreshSceneFrame() {{
      refreshMergedBoundsHelper();
      refreshGroundPlacement();
      refreshCameraTarget();
      requestPreviewRedraw();
    }}

    function recalculateSceneBoundsAndFrame() {{
      invalidateSceneBoundsCache();
      refreshSceneFrame();
    }}

    function applySceneReframe() {{
      if (pendingReframeHandle != null) {{
        cancelAnimationFrame(pendingReframeHandle);
        pendingReframeHandle = null;
      }}
      recalculateSceneBoundsAndFrame();
      if (!cameraTouched) {{
        resetCameraOrbitFromBounds();
      }}
      updateCamera();
    }}

    function scheduleSceneReframe() {{
      if (pendingReframeHandle != null) {{
        return;
      }}
      pendingReframeHandle = requestAnimationFrame(() => {{
        pendingReframeHandle = null;
        applySceneReframe();
      }});
    }}

    function buildPlaybackFrames(frames, loop) {{
      if (!loop) {{
        return frames;
      }}
      const startFrame = Number.isInteger(loop.startFrame) ? loop.startFrame : 0;
      const endFrame = Number.isInteger(loop.endFrame) ? loop.endFrame : (frames.length - 1);
      const activeFrames = frames.slice(
        Math.max(0, Math.min(frames.length - 1, startFrame)),
        Math.max(0, Math.min(frames.length, endFrame + 1))
      );
      if (activeFrames.length < 2) {{
        return activeFrames;
      }}
      return activeFrames;
    }}

    function smoothJointTracks(frames, loopable) {{
      // Display-only shimmer damping: a wrapped [0.25, 0.5, 0.25] temporal
      // filter per joint track. Neighbour steps beyond 0.10 are cuts or
      // missing-track fallbacks and stay untouched.
      if (!Array.isArray(frames) || frames.length < 3) {{
        return frames;
      }}
      const count = frames.length;
      const maxStep = 0.10;
      const neighbour = (index) => frames[loopable
        ? ((index % count) + count) % count
        : Math.max(0, Math.min(count - 1, index))];
      return frames.map((frame, index) => {{
        const previous = neighbour(index - 1);
        const next = neighbour(index + 1);
        const joints = {{}};
        for (const [jointName, point] of Object.entries(frame.joints ?? {{}})) {{
          const before = previous.joints?.[jointName];
          const after = next.joints?.[jointName];
          if (!Array.isArray(before) || !Array.isArray(after) || before.length < 3 || after.length < 3) {{
            joints[jointName] = point;
            continue;
          }}
          const stepBefore = Math.hypot(before[0] - point[0], before[1] - point[1], before[2] - point[2]);
          const stepAfter = Math.hypot(after[0] - point[0], after[1] - point[1], after[2] - point[2]);
          joints[jointName] = stepBefore > maxStep || stepAfter > maxStep
            ? point
            : [
                before[0] * 0.25 + point[0] * 0.5 + after[0] * 0.25,
                before[1] * 0.25 + point[1] * 0.5 + after[1] * 0.25,
                before[2] * 0.25 + point[2] * 0.5 + after[2] * 0.25,
              ];
        }}
        return {{ ...frame, joints }};
      }});
    }}

    function buildPlaybackState(frames, loop) {{
      const baseFrames = buildPlaybackFrames(frames, loop);
      const activeFrames = smoothJointTracks(baseFrames, Boolean(loop));
      return {{
        frames: activeFrames,
        // Raw geometry for the export path: the placement-reference arrays
        // must stay an exact rigid map of the retained source, and the
        // stabilizer/validators judge the payload itself. Smoothing is
        // display-only.
        rawFrames: baseFrames,
        boundsFrames: activeFrames,
        loopable: Boolean(loop),
      }};
    }}

    function interpolateSyntheticLoopFrame(startFrame, endFrame, alpha, bridgeIndex) {{
      const joints = {{}};
      for (const jointName of payload.jointNames) {{
        const startPoint = startFrame?.joints?.[jointName];
        const endPoint = endFrame?.joints?.[jointName];
        if (!Array.isArray(startPoint) || startPoint.length < 3 || !Array.isArray(endPoint) || endPoint.length < 3) {{
          continue;
        }}
        joints[jointName] = [
          startPoint[0] * (1 - alpha) + endPoint[0] * alpha,
          startPoint[1] * (1 - alpha) + endPoint[1] * alpha,
          startPoint[2] * (1 - alpha) + endPoint[2] * alpha,
        ];
      }}
      const startTime = Number(startFrame?.timeSec) || 0;
      const endTime = Number(endFrame?.timeSec) || startTime;
      return {{
        ...startFrame,
        frameIndex: `bridge-${{bridgeIndex}}`,
        sourceIndexA: frameSourceIndexForMotionTuning(startFrame),
        sourceIndexB: frameSourceIndexForMotionTuning(endFrame),
        sourceAlpha: alpha,
        timeSec: startTime * (1 - alpha) + endTime * alpha,
        syntheticLoopBridge: true,
        joints,
        shoeOrientation: interpolateShoeOrientation(startFrame, endFrame, alpha),
      }};
    }}

    function frameSourceIndexForMotionTuning(frame) {{
      const value = frame?.sourceIndexA ?? frame?.frameIndex;
      return resolveSourceFrameIndex(value, 0);
    }}

    function computeActiveRootAnchor(frames) {{
      if (!frames || frames.length === 0) {{
        return null;
      }}
      const rootPoints = frames
        .map((frame) => getFrameStableRootPoint(frame))
        .filter((point) => point != null);
      if (rootPoints.length === 0) {{
        return null;
      }}
      return {{
        x: rootPoints.reduce((total, point) => total + point.x, 0) / rootPoints.length,
        y: rootPoints.reduce((total, point) => total + point.y, 0) / rootPoints.length,
        z: rootPoints.reduce((total, point) => total + point.z, 0) / rootPoints.length,
      }};
    }}

    function getFrameStableRootPoint(frame) {{
      const jointNames = horizontalTorsoProfile
        ? ["pelvis", "left_hip", "right_hip", "spine1", "spine2", "spine3", "left_shoulder", "right_shoulder"]
        : [payload.rootJoint, "pelvis", "spine1"];
      const points = [];
      for (const jointName of jointNames) {{
        if (typeof jointName !== "string" || jointName.length === 0) {{
          continue;
        }}
        const point = frame.joints[jointName];
        if (Array.isArray(point) && point.length >= 3) {{
          points.push(new THREE.Vector3(point[0], point[1], point[2]));
        }}
      }}
      if (points.length === 0) {{
        return getFrameRootPoint(frame, payload.rootJoint);
      }}
      const center = new THREE.Vector3();
      points.forEach((point) => center.add(point));
      center.multiplyScalar(1 / points.length);
      return center;
    }}

    function isHorizontalTorsoFrame(frame) {{
      const pelvis = frame.joints.pelvis;
      const neck = frame.joints.neck ?? frame.joints.spine3 ?? frame.joints.head;
      if (!Array.isArray(pelvis) || !Array.isArray(neck)) {{
        return false;
      }}
      const spine = new THREE.Vector3(neck[0] - pelvis[0], neck[1] - pelvis[1], neck[2] - pelvis[2]);
      if (spine.lengthSq() <= 1e-8) {{
        return false;
      }}
      spine.normalize();
      return Math.abs(spine.y) < 0.55;
    }}

    function populateLoopSelect() {{
      loopSelect.innerHTML = "";
      const fullOption = document.createElement("option");
      fullOption.value = "-1";
      fullOption.textContent = "Full clip";
      loopSelect.appendChild(fullOption);
      loopSelect.value = String(selectedLoopIndex);
    }}

    function refreshActiveLoopLabel() {{
      activeLoopNode.textContent = currentLoop?.label ?? "Full clip";
    }}

    function sourceTimeBounds() {{
      const frames = Array.isArray(payload.frames) ? payload.frames : [];
      if (frames.length === 0) {{
        return {{ startSeconds: 0, endSeconds: 0 }};
      }}
      const first = frames.find((frame) => Number.isFinite(Number(frame?.timeSec)));
      const last = frames.slice().reverse().find((frame) => Number.isFinite(Number(frame?.timeSec)));
      const startSeconds = Number(first?.timeSec) || 0;
      const endSeconds = Number(last?.timeSec);
      return {{
        startSeconds,
        endSeconds: Number.isFinite(endSeconds) ? Math.max(startSeconds, endSeconds) : startSeconds,
      }};
    }}

    function formatSectionSeconds(value) {{
      const parsed = Number(value);
      return Number.isFinite(parsed) ? parsed.toFixed(2) : "0.00";
    }}

    function activeRangeSeconds() {{
      if (currentLoop) {{
        return {{
          startSeconds: Number(currentLoop.startTimeSec) || 0,
          endSeconds: Number(currentLoop.endTimeSec) || 0,
        }};
      }}
      return sourceTimeBounds();
    }}

    function syncSectionRangeControlsToActiveRange() {{
      const bounds = sourceTimeBounds();
      const activeRange = activeRangeSeconds();
      sectionStartSecondsInput.min = formatSectionSeconds(bounds.startSeconds);
      sectionStartSecondsInput.max = formatSectionSeconds(bounds.endSeconds);
      sectionEndSecondsInput.min = formatSectionSeconds(bounds.startSeconds);
      sectionEndSecondsInput.max = formatSectionSeconds(bounds.endSeconds);
      sectionStartSecondsInput.value = formatSectionSeconds(activeRange.startSeconds);
      sectionEndSecondsInput.value = formatSectionSeconds(activeRange.endSeconds);
      sectionStartSecondsInput.setCustomValidity("");
      sectionEndSecondsInput.setCustomValidity("");
    }}

    function currentPlaybackFrame() {{
      const frames = playbackState.frames ?? [];
      if (frames.length === 0) {{
        return null;
      }}
      const index = playbackState.loopable
        ? ((Math.floor(frameCursor) % frames.length) + frames.length) % frames.length
        : Math.max(0, Math.min(frames.length - 1, Math.floor(frameCursor)));
      return frames[index] ?? null;
    }}

    function currentPlaybackSourceSeconds() {{
      const frame = currentPlaybackFrame();
      const value = Number(frame?.timeSec);
      return Number.isFinite(value) ? value : null;
    }}

    function setSectionBoundaryFromCurrentFrame(boundary) {{
      const seconds = currentPlaybackSourceSeconds();
      if (seconds == null) {{
        return;
      }}
      if (boundary === "start") {{
        sectionStartSecondsInput.value = formatSectionSeconds(seconds);
      }} else {{
        sectionEndSecondsInput.value = formatSectionSeconds(seconds);
      }}
      sectionStartSecondsInput.setCustomValidity("");
      sectionEndSecondsInput.setCustomValidity("");
    }}

    function applySectionRangeFromInputs() {{
      const start = Number(sectionStartSecondsInput.value);
      const end = Number(sectionEndSecondsInput.value);
      if (!Number.isFinite(start)) {{
        sectionStartSecondsInput.setCustomValidity("Invalid start seconds");
        sectionStartSecondsInput.reportValidity();
        return;
      }}
      if (!Number.isFinite(end) || end <= start) {{
        sectionEndSecondsInput.setCustomValidity("End must be after start");
        sectionEndSecondsInput.reportValidity();
        return;
      }}
      sectionStartSecondsInput.setCustomValidity("");
      sectionEndSecondsInput.setCustomValidity("");
      selectCustomTimeRange(start, end);
    }}

    function resetSectionRangeToFullClip() {{
      setSelectedLoop(-1);
    }}

    function setSelectedLoop(nextIndex) {{
      selectedLoopIndex = nextIndex;
      customTimeRange = null;
      currentLoop = selectedLoopIndex >= 0 && selectedLoopIndex < detectedLoops.length
        ? detectedLoops[selectedLoopIndex]
        : null;
      applyActiveRange();
    }}

    function selectCustomTimeRange(startSeconds, endSeconds) {{
      const start = Number(startSeconds);
      const end = Number(endSeconds);
      if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) {{
        throw new Error(`Invalid preview time range: ${{startSeconds}} -> ${{endSeconds}}`);
      }}
      customTimeRange = buildCustomTimeRange(start, end);
      selectedLoopIndex = -1;
      currentLoop = customTimeRange;
      loopSelect.value = "-1";
      applyActiveRange();
      return {{
        startSeconds: customTimeRange.startTimeSec,
        endSeconds: customTimeRange.endTimeSec,
        startFrame: customTimeRange.startFrame,
        endFrame: customTimeRange.endFrame,
        durationSec: customTimeRange.durationSec,
      }};
    }}

    function selectCustomFrameRange(startFrame, endFrame) {{
      const frames = Array.isArray(payload.frames) ? payload.frames : [];
      const first = Number(startFrame);
      const last = Number(endFrame);
      if (!Number.isInteger(first) || !Number.isInteger(last)
          || first < 0 || last <= first || last >= frames.length) {{
        throw new Error(`Invalid preview frame range: ${{startFrame}} -> ${{endFrame}}`);
      }}
      const startTimeSec = Number(frames[first]?.timeSec);
      const endTimeSec = Number(frames[last]?.timeSec);
      if (!Number.isFinite(startTimeSec) || !Number.isFinite(endTimeSec)
          || endTimeSec <= startTimeSec) {{
        throw new Error(`Preview frame range has invalid timestamps: ${{first}} -> ${{last}}`);
      }}
      customTimeRange = {{
        type: "exact_source_movement_instance",
        startFrame: first,
        endFrame: last,
        startTimeSec,
        endTimeSec,
        durationSec: endTimeSec - startTimeSec,
        label: `Exact source frames: ${{first}} -> ${{last}}`,
      }};
      selectedLoopIndex = -1;
      currentLoop = customTimeRange;
      loopSelect.value = "-1";
      applyActiveRange();
      return {{
        startSeconds: startTimeSec,
        endSeconds: endTimeSec,
        startFrame: first,
        endFrame: last,
        durationSec: customTimeRange.durationSec,
      }};
    }}

    function buildCustomTimeRange(startSeconds, endSeconds) {{
      const frames = Array.isArray(payload.frames) ? payload.frames : [];
      if (frames.length < 2) {{
        throw new Error("Cannot cut a preview time range without at least two frames.");
      }}
      let startFrame = frames.findIndex((frame) => Number(frame.timeSec) >= startSeconds);
      if (startFrame < 0) {{
        startFrame = frames.length - 2;
      }}
      let endFrame = -1;
      for (let index = frames.length - 1; index >= 0; index -= 1) {{
        if (Number(frames[index].timeSec) <= endSeconds) {{
          endFrame = index;
          break;
        }}
      }}
      if (endFrame <= startFrame) {{
        endFrame = Math.min(frames.length - 1, startFrame + 1);
      }}
      const resolvedStart = Number(frames[startFrame].timeSec) || 0;
      const resolvedEnd = Number(frames[endFrame].timeSec) || resolvedStart;
      return {{
        type: "llm_selected_time_range",
        startFrame,
        endFrame,
        startTimeSec: resolvedStart,
        endTimeSec: resolvedEnd,
        durationSec: Math.max(0, resolvedEnd - resolvedStart),
        label: `Selected section: ${{resolvedStart.toFixed(2)}}s -> ${{resolvedEnd.toFixed(2)}}s`,
      }};
    }}

    function rebaseSourceFootSupportEvidence(
      startFrame,
      endFrame,
      fullFrameCount,
      evidenceSource = sourceFootSupportEvidence,
      sourceFrames = payload.frames
    ) {{
      if (!evidenceSource || typeof evidenceSource !== "object") {{
        return null;
      }}
      const count = Math.max(0, Math.trunc(Number(fullFrameCount) || 0));
      const evidence = JSON.parse(JSON.stringify(evidenceSource));
      if (count === 0) {{
        return evidence;
      }}
      const first = Math.max(0, Math.min(count - 1, Math.trunc(Number(startFrame) || 0)));
      const last = Math.max(first, Math.min(
        count - 1,
        Number.isFinite(Number(endFrame)) ? Math.trunc(Number(endFrame)) : count - 1
      ));
      const activeCount = last - first + 1;
      const denominator = Math.max(1, count - 1);
      const localDenominator = Math.max(1, activeCount - 1);
      const timelineMapping = payload.bakedWearPayload?.sourcePoseCameraReference?.sourceTimelineMapping
        ?? payload.bakedWearPayload?.sourceTimelineMapping
        ?? null;
      const selectedSegmentSha = String(timelineMapping?.selectedSegmentSha256 ?? "").toLowerCase();
      const parentSourceSha = String(timelineMapping?.parentSourceSha256 ?? "").toLowerCase();
      const evidenceSourceSha = String(evidence.sourceVideoSha256 ?? "").toLowerCase();
      const lineage = Array.isArray(timelineMapping?.selectedFrameLineage)
        ? timelineMapping.selectedFrameLineage
        : null;
      const selectedOutputFps = Number(timelineMapping?.selectedOutputFps);
      const parentSourceFps = Number(timelineMapping?.parentSourceFps);
      const receiptSha = String(timelineMapping?.selectedFrameClockReceiptSha256 ?? "").toLowerCase();
      const lineageVerified = Boolean(
        timelineMapping?.schemaVersion === 1
        && timelineMapping?.verified === true
        && timelineMapping?.mappingKind === "selected_segment_to_parent_source"
        && /^[0-9a-f]{{64}}$/.test(selectedSegmentSha)
        && /^[0-9a-f]{{64}}$/.test(parentSourceSha)
        && /^[0-9a-f]{{64}}$/.test(receiptSha)
        && Number.isFinite(selectedOutputFps) && selectedOutputFps > 0
        && Number.isFinite(parentSourceFps) && parentSourceFps > 0
        && Array.isArray(lineage)
        && lineage.length === Number(timelineMapping?.selectedFrameCount)
        && lineage.length > 0
        && lineage.every((row, index) => Number.isInteger(row?.selectedFrameIndex)
          && row.selectedFrameIndex === index
          && Number.isFinite(Number(row?.selectedFrameTimeSec))
          && Math.abs(Number(row.selectedFrameTimeSec) - index / selectedOutputFps) <= 1e-6
          && Number.isInteger(row?.parentSourceFrameIndex) && row.parentSourceFrameIndex >= 0
          && Number.isFinite(Number(row?.parentSourceTimeSec))
          && (index === 0 || Number(row.parentSourceTimeSec) >= Number(lineage[index - 1].parentSourceTimeSec)))
      );
      const mappingVerified = Boolean(
        lineageVerified
        && (evidenceSourceSha === selectedSegmentSha || evidenceSourceSha === parentSourceSha)
      );
      const patchEvidence = evidence.footPatchEvidence && typeof evidence.footPatchEvidence === "object"
        ? evidence.footPatchEvidence
        : null;
      const patchSourceSha = String(patchEvidence?.sourceVideoSha256 ?? evidenceSourceSha).toLowerCase();
      const mapSelectedTimeToParent = (selectedTime) => {{
        const sourceFps = Number(patchEvidence?.sourceFps);
        if (!mappingVerified || !Number.isFinite(sourceFps) || sourceFps <= 0
            || !Number.isFinite(selectedTime)) {{
          return null;
        }}
        const selectedIndex = Math.round(selectedTime * sourceFps);
        if (selectedIndex < 0 || selectedIndex >= lineage.length
            || Math.abs(selectedTime - selectedIndex / sourceFps) > 1e-6) {{
          return null;
        }}
        const row = lineage[selectedIndex];
        if (row.selectedFrameIndex !== selectedIndex
            || Math.abs(Number(row.selectedFrameTimeSec) - selectedTime) > 1e-6) {{
          return null;
        }}
        return Number(row.parentSourceTimeSec);
      }};
      const parentExposureByIndex = new Map();
      const parentExposureTimes = new Set();
      if (lineageVerified) {{
        for (const row of lineage) {{
          const parentIndex = Number(row.parentSourceFrameIndex);
          const parentTime = Number(row.parentSourceTimeSec);
          const times = parentExposureByIndex.get(parentIndex) ?? new Set();
          times.add(parentTime);
          parentExposureByIndex.set(parentIndex, times);
          parentExposureTimes.add(parentTime);
        }}
      }}
      const nativeSourceTimes = Array.isArray(sourceFrames) ? sourceFrames.slice(first, last + 1).map((frame) => {{
        if (frame?.syntheticLoopBridge === true || !Number.isFinite(Number(frame?.sourceTimeSec))
            || !mappingVerified) {{
          return null;
        }}
        const sourceTime = Number(frame.sourceTimeSec);
        const sourceIndex = Number.isInteger(frame?.sourceFrameIndex) ? frame.sourceFrameIndex : null;
        const candidates = sourceIndex == null
          ? parentExposureTimes
          : (parentExposureByIndex.get(sourceIndex) ?? new Set());
        return [...candidates].some((time) => Math.abs(time - sourceTime) <= 1e-6)
          ? sourceTime
          : null;
      }}) : [];
      const patchTimes = Array.isArray(patchEvidence?.sourceTimesSec)
        ? patchEvidence.sourceTimesSec.map(Number)
        : [];
      const patchTimesValid = patchTimes.length >= 2
        && patchTimes.every(Number.isFinite)
        && patchTimes.every((time, index) => index === 0 || time >= patchTimes[index - 1]);
      const parentPatchTimes = patchTimesValid && patchSourceSha === selectedSegmentSha
        ? patchTimes.map(mapSelectedTimeToParent)
        : (patchSourceSha === parentSourceSha ? patchTimes : []);
      const exactTimeline = Boolean(mappingVerified
        && patchSourceSha === evidenceSourceSha
        && nativeSourceTimes.length === activeCount
        && patchTimesValid
        && parentPatchTimes.length === patchTimes.length
        && parentPatchTimes.every(Number.isFinite));
      const patchStartTime = exactTimeline ? parentPatchTimes[0] : Number.NaN;
      const patchEndTime = exactTimeline ? parentPatchTimes[parentPatchTimes.length - 1] : Number.NaN;
      const patchTimeTolerance = 0.500001 / parentSourceFps + 1e-7;
      const exactContactBounds = (contact) => {{
        const ratioStart = Number(contact?.startRatio);
        const ratioEnd = Number(contact?.endRatio);
        if (!Number.isFinite(patchStartTime) || !Number.isFinite(patchEndTime)
            || patchEndTime < patchStartTime || !Number.isFinite(ratioStart)
            || !Number.isFinite(ratioEnd) || ratioStart < 0 || ratioEnd > 1 || ratioEnd < ratioStart) {{
          return null;
        }}
        const explicitStart = Number(contact?.sourceStartTimeSec);
        const explicitEnd = Number(contact?.sourceEndTimeSec);
        if (Number.isFinite(explicitStart) && Number.isFinite(explicitEnd) && explicitEnd >= explicitStart) {{
          const mappedStart = patchSourceSha === selectedSegmentSha
            ? mapSelectedTimeToParent(explicitStart) : explicitStart;
          const mappedEnd = patchSourceSha === selectedSegmentSha
            ? mapSelectedTimeToParent(explicitEnd) : explicitEnd;
          return Number.isFinite(mappedStart) && Number.isFinite(mappedEnd) && mappedEnd >= mappedStart
            ? [mappedStart, mappedEnd]
            : null;
        }}
        return [
          patchStartTime + ratioStart * (patchEndTime - patchStartTime),
          patchStartTime + ratioEnd * (patchEndTime - patchStartTime),
        ];
      }};
      const rebaseContacts = (records) => {{
        if (!Array.isArray(records)) {{
          return records;
        }}
        return records.flatMap((contact) => {{
          if (!contact || typeof contact !== "object") {{
            return [];
          }}
          if (timelineMapping && !exactTimeline) {{
            return [];
          }}
          if (exactTimeline) {{
            const bounds = exactContactBounds(contact);
            if (!bounds) {{
              return [];
            }}
            const [contactStartTime, contactEndTime] = bounds;
            const activeIndices = nativeSourceTimes.flatMap((time, index) =>
              time !== null && Number.isFinite(time)
                && time >= contactStartTime - patchTimeTolerance
                && time <= contactEndTime + patchTimeTolerance
                ? [index]
                : []
            );
            if (activeIndices.length === 0) {{
              return [];
            }}
            const localStart = activeIndices[0];
            const localEnd = activeIndices[activeIndices.length - 1];
            const rebased = {{
              ...contact,
              startFrame: localStart,
              endFrame: localEnd,
              startRatio: localStart / localDenominator,
              endRatio: localEnd / localDenominator,
              sourceStartTimeSec: contactStartTime,
              sourceEndTimeSec: contactEndTime,
            }};
            if (contact.continuousSupport === true) {{
              rebased.continuousSupport = activeIndices.length === activeCount;
            }}
            return [rebased];
          }}
          const startValue = Number(contact.startRatio);
          const endValue = Number(contact.endRatio);
          const originalStart = Number.isFinite(startValue)
            ? Math.round(startValue * denominator)
            : Math.trunc(Number(contact.startFrame) || 0);
          const originalEnd = Number.isFinite(endValue)
            ? Math.round(endValue * denominator)
            : (Number.isFinite(Number(contact.endFrame))
              ? Math.trunc(Number(contact.endFrame)) : count - 1);
          const boundedStart = Math.max(0, Math.min(count - 1, originalStart));
          const boundedEnd = Math.max(0, Math.min(count - 1, originalEnd));
          const clippedStart = Math.max(first, boundedStart);
          const clippedEnd = Math.min(last, boundedEnd);
          if (clippedEnd < clippedStart) {{
            return [];
          }}
          const localStart = clippedStart - first;
          const localEnd = clippedEnd - first;
          const rebased = {{
            ...contact,
            startFrame: localStart,
            endFrame: localEnd,
            startRatio: localStart / localDenominator,
            endRatio: localEnd / localDenominator,
          }};
          if (contact.continuousSupport === true) {{
            rebased.continuousSupport = clippedStart <= first && clippedEnd >= last;
          }}
          return [rebased];
        }});
      }};

      for (const key of ["contacts", "supportContacts", "footContactCandidates"]) {{
        if (Array.isArray(evidence[key])) {{
          evidence[key] = rebaseContacts(evidence[key]);
        }}
      }}
      // Keep footPatchEvidence as an immutable source-timeline record. Its
      // states, patch observations, image rays, and sourceTimesSec share one
      // native clock; slicing only one of those arrays would corrupt that
      // evidence. The browser solver consumes the rebased top-level contact
      // windows above, while this nested record remains auditable in source
      // coordinates.
      evidence.previewCrop = {{
        sourceStartFrame: first,
        sourceEndFrame: last,
        sourceFrameCount: count,
        ...(mappingVerified ? {{
          sourceTimelineMapping: "verified_selected_cut_to_parent",
          sourceStartTimeSec: nativeSourceTimes.find((time) => Number.isFinite(time)) ?? null,
          sourceEndTimeSec: [...nativeSourceTimes].reverse().find((time) => Number.isFinite(time)) ?? null,
          selectedCutStartSeconds: Number(timelineMapping?.selectedStartSeconds),
          selectedFrameClockReceiptSha256: receiptSha,
        }} : {{}}),
        ...(timelineMapping && !exactTimeline ? {{
          sourceTimelineMapping: "unresolved",
          sourceTimelineMappingReason: "contact_evidence_clock_or_video_identity_mismatch",
        }} : {{}}),
      }};
      return evidence;
    }}

    function activeSupportEvidenceForRange(
      startFrame,
      endFrame,
      fullFrameCount,
      sourceEvidence = sourceFootSupportEvidence,
      motionEvidence = motionSpaceSupportEvidence
    ) {{
      return rebaseSourceFootSupportEvidence(
        startFrame,
        endFrame,
        fullFrameCount,
        motionEvidence || sourceEvidence
      );
    }}

    function applyActiveRange() {{
      currentAutoAlignment = currentLoop?.autoAlignment ?? defaultAutoAlignment;
      playbackState = buildPlaybackState(payload.frames, currentLoop);
      activeSourceFootSupportEvidence = activeSupportEvidenceForRange(
        currentLoop?.startFrame ?? 0,
        currentLoop?.endFrame ?? Math.max(0, payload.frames.length - 1),
        payload.frames.length,
        sourceFootSupportEvidence,
        motionSpaceSupportEvidence
      );
      comparisonPlaybackState = buildPlaybackState(comparisonFrames, currentLoop);
      rawComparisonPlaybackState = buildPlaybackState(rawComparisonFrames, currentLoop);
      activeRootAnchor = computeActiveRootAnchor(playbackState.boundsFrames);
      activeHandSupportAnchor = computeActiveHandSupportAnchor(playbackState.boundsFrames);
      activeVerticalMovementAnchor = computeActiveVerticalMovementAnchor(playbackState.boundsFrames);
      invalidateSceneBoundsCache();
      frameCursor = findFrameCursorClosestToBoundsCenter();
      playbackDirection = 1;
      refreshActiveLoopLabel();
      syncSectionRangeControlsToActiveRange();
      applySceneReframe();
    }}

    function resize() {{
      const width = viewport.clientWidth;
      const height = viewport.clientHeight;
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
      renderer.setSize(width, height, false);
      const aspect = width / Math.max(1, height);
      perspectiveCamera.aspect = aspect;
      perspectiveCamera.updateProjectionMatrix();
      refreshSceneFrame();
      updateCamera();
    }}

    function getFrameTranslation(frame, currentFixedRoot = fixedRoot) {{
      if (!currentFixedRoot || payload.hasAuthoritativePlantedSupport) {{
        return [0, 0, 0];
      }}
      const rootPoint = getFrameStableRootPoint(frame);
      if (!rootPoint || !activeRootAnchor) {{
        return [0, 0, 0];
      }}
      const translation = [
        rootPoint.x - activeRootAnchor.x,
        lockYRoot ? rootPoint.y - activeRootAnchor.y : 0,
        rootPoint.z - activeRootAnchor.z,
      ];
      return clampFrameRootTranslation(frame, translation, lockYRoot);
    }}

    function computeActiveHandSupportAnchor(frames) {{
      if (!frames || frames.length === 0) {{
        return null;
      }}
      const points = frames
        .map((frame) => getFrameHandSupportPoint(frame))
        .filter((point) => point != null);
      if (points.length === 0) {{
        return null;
      }}
      return {{
        x: points.reduce((total, point) => total + point.x, 0) / points.length,
        y: points.reduce((total, point) => total + point.y, 0) / points.length,
        z: points.reduce((total, point) => total + point.z, 0) / points.length,
      }};
    }}

    function getFrameHandSupportPoint(frame) {{
      const points = [];
      for (const jointName of ["left_wrist", "right_wrist", "left_hand", "right_hand"]) {{
        const point = frame?.joints?.[jointName];
        if (Array.isArray(point) && point.length >= 3) {{
          points.push(new THREE.Vector3(point[0], point[1], point[2]));
        }}
      }}
      if (points.length === 0) {{
        return null;
      }}
      const center = new THREE.Vector3();
      points.forEach((point) => center.add(point));
      center.multiplyScalar(1 / points.length);
      return center;
    }}

    function computeActiveHandJointAnchors(frames) {{
      const anchors = new Map();
      if (!frames || frames.length === 0) {{
        return anchors;
      }}
      for (const jointName of availableHandJoints()) {{
        const xValues = [];
        const yValues = [];
        const zValues = [];
        for (const frame of frames) {{
          const point = frame?.joints?.[jointName];
          if (!Array.isArray(point) || point.length < 3) {{
            continue;
          }}
          const frameTranslation = fixedRoot ? getFrameTranslation(frame) : [0, 0, 0];
          const scenePoint = toUncorrectedWorldPoint(point, frameTranslation, frame);
          xValues.push(scenePoint.x);
          yValues.push(scenePoint.y);
          zValues.push(scenePoint.z);
        }}
        if (xValues.length >= 3) {{
          anchors.set(jointName, new THREE.Vector3(
            medianValue(xValues),
            medianValue(yValues),
            medianValue(zValues)
          ));
        }}
      }}
      return anchors;
    }}

    function getFrameMovementReferencePoint(frame) {{
      const preferredJoints = [
        "pelvis",
        "spine1",
        "spine2",
        "spine3",
        "neck",
        "head",
        "left_collar",
        "right_collar",
        "left_shoulder",
        "right_shoulder",
        "left_hip",
        "right_hip",
        "left_knee",
        "right_knee",
        "left_ankle",
        "right_ankle",
        "left_elbow",
        "right_elbow",
      ];
      const points = [];
      for (const jointName of preferredJoints) {{
        const point = frame?.joints?.[jointName];
        if (Array.isArray(point) && point.length >= 3) {{
          points.push(new THREE.Vector3(point[0], point[1], point[2]));
        }}
      }}
      if (points.length === 0) {{
        return getFrameStableRootPoint(frame);
      }}
      const center = new THREE.Vector3();
      points.forEach((point) => center.add(point));
      center.multiplyScalar(1 / points.length);
      return center;
    }}

    function computeActiveVerticalMovementAnchor(frames) {{
      if (!frames || frames.length < 3) {{
        return null;
      }}
      const points = [];
      for (const frame of frames) {{
        const point = getFrameMovementReferencePoint(frame);
        if (!point) {{
          continue;
        }}
        const frameTranslation = fixedRoot ? getFrameTranslation(frame) : [0, 0, 0];
        points.push(toUncorrectedWorldPoint([point.x, point.y, point.z], frameTranslation));
      }}
      if (points.length < 3) {{
        return null;
      }}
      const ranges = {{
        x: Math.max(...points.map((point) => point.x)) - Math.min(...points.map((point) => point.x)),
        y: Math.max(...points.map((point) => point.y)) - Math.min(...points.map((point) => point.y)),
        z: Math.max(...points.map((point) => point.z)) - Math.min(...points.map((point) => point.z)),
      }};
      if (ranges.y < Math.max(ranges.x, ranges.z) * 1.25) {{
        return null;
      }}
      return {{
        x: points.reduce((total, point) => total + point.x, 0) / points.length,
        z: points.reduce((total, point) => total + point.z, 0) / points.length,
      }};
    }}

    function verticalMovementCorrectionForFrame(frame, frameTranslation, jointName, includeSupportJoints = false) {{
      if (
        payload.preserveAuthoritativeHorizontalTravel
        || manualModelRotationOverridesAutoOrientation()
        || !autoWorldAlignmentEnabled
        || !activeVerticalMovementAnchor
        || !frame
      ) {{
        return null;
      }}
      if (lockPlantedHands) {{
        return null;
      }}
      if (!includeSupportJoints && (
        (lockPlantedHands && isHandSupportJoint(jointName))
        || (lockPlantedFeet && isFootSupportJoint(jointName))
      )) {{
        return null;
      }}
      const point = getFrameMovementReferencePoint(frame);
      if (!point) {{
        return null;
      }}
      const worldPoint = toUncorrectedWorldPoint([point.x, point.y, point.z], frameTranslation);
      return new THREE.Vector3(
        worldPoint.x - activeVerticalMovementAnchor.x,
        0,
        worldPoint.z - activeVerticalMovementAnchor.z
      );
    }}

    function isHandSupportJoint(jointName) {{
      return typeof jointName === "string" && (
        jointName === "left_wrist"
        || jointName === "right_wrist"
        || jointName === "left_hand"
        || jointName === "right_hand"
      );
    }}

    function isFootSupportJoint(jointName) {{
      return typeof jointName === "string" && (
        jointName === "left_ankle"
        || jointName === "right_ankle"
        || jointName === "left_foot"
        || jointName === "right_foot"
      );
    }}

    function getFrameBakeTranslation(frame, lockYDrift) {{
      if (!fixedRoot) {{
        return [0, 0, 0];
      }}
      const rootPoint = getFrameStableRootPoint(frame);
      if (!rootPoint || !activeRootAnchor) {{
        return [0, 0, 0];
      }}
      const translation = [
        rootPoint.x - activeRootAnchor.x,
        lockYDrift ? rootPoint.y - activeRootAnchor.y : 0,
        rootPoint.z - activeRootAnchor.z,
      ];
      return clampFrameRootTranslation(frame, translation, lockYDrift);
    }}

    function clampFrameRootTranslation(frame, translation, lockYDrift) {{
      if (!horizontalTorsoProfile) {{
        return translation;
      }}
      return [
        clampRootTranslationValue(translation[0], 0.06),
        lockYDrift ? clampRootTranslationValue(translation[1], 0.018) : 0,
        clampRootTranslationValue(translation[2], 0.06),
      ];
    }}

    function clampRootTranslationValue(value, limit) {{
      if (!Number.isFinite(value)) {{
        return 0;
      }}
      return Math.max(-limit, Math.min(limit, value));
    }}

    function getFrameFloorMotionPoint(frame) {{
      const primarySupportJointNames = ["left_foot", "right_foot", "left_hand", "right_hand"];
      const fallbackSupportJointNames = ["left_ankle", "right_ankle", "left_wrist", "right_wrist"];
      const collectPoints = (jointNames) => {{
        const collected = [];
        for (const jointName of jointNames) {{
          const point = frame.joints[jointName];
          if (!Array.isArray(point) || point.length < 3) {{
            continue;
          }}
          collected.push(toBaseWorldPoint(point, [0, 0, 0], false));
        }}
        return collected;
      }};
      let points = collectPoints(primarySupportJointNames);
      if (points.length === 0) {{
        points = collectPoints(fallbackSupportJointNames);
      }}
      if (points.length === 0) {{
        const rootPoint = getFrameRootPoint(frame, payload.rootJoint);
        if (!rootPoint) {{
          return null;
        }}
        const worldPoint = toBaseWorldPoint([rootPoint.x, rootPoint.y, rootPoint.z], [0, 0, 0], false);
        return {{ x: worldPoint.x, z: worldPoint.z }};
      }}
      return {{
        x: points.reduce((total, point) => total + point.x, 0) / points.length,
        z: points.reduce((total, point) => total + point.z, 0) / points.length,
      }};
    }}

    function refreshSceneBasis() {{
      sceneRotationQuaternion.identity();
      sceneUp.copy(axisY).applyQuaternion(sceneRotationQuaternion).normalize();
      sceneRight.copy(axisX).applyQuaternion(sceneRotationQuaternion).normalize();
      sceneForward.copy(axisZ).applyQuaternion(sceneRotationQuaternion).normalize();
    }}

    function applyAutoAlignment(point) {{
      if (
        manualModelRotationOverridesAutoOrientation()
        || !autoWorldAlignmentEnabled
        || !Array.isArray(currentAutoAlignment)
        || currentAutoAlignment.length === 0
      ) {{
        return point.clone();
      }}
      tempPivotedPoint.copy(point);
      for (const rotation of currentAutoAlignment) {{
        const axis = rotation?.axis;
        const angle = rotation?.angle;
        if (!Array.isArray(axis) || axis.length !== 3 || typeof angle !== "number") {{
          continue;
        }}
        tempVector.set(axis[0], axis[1], axis[2]);
        if (tempVector.lengthSq() <= 1e-8) {{
          continue;
        }}
        tempVector.normalize();
        tempQuaternion.setFromAxisAngle(tempVector, angle);
        tempPivotedPoint.applyQuaternion(tempQuaternion);
      }}
      return tempPivotedPoint.clone();
    }}

    function toRootAdjustedPoint(point, frameTranslation) {{
      const tx = frameTranslation?.[0] ?? 0;
      const ty = frameTranslation?.[1] ?? 0;
      const tz = frameTranslation?.[2] ?? 0;
      return new THREE.Vector3(
        point[0] - tx,
        point[1] - ty,
        point[2] - tz
      );
    }}

    function applySceneTransform(point) {{
      const transformedPoint = applyAutoAlignment(point);
      if (sceneInverted) {{
        transformedPoint.applyAxisAngle(axisX, Math.PI);
      }}
      return transformedPoint;
    }}

    function sanitizeManualModelRotationDegrees(value, minDegrees, maxDegrees) {{
      const numeric = Number(value);
      if (!Number.isFinite(numeric)) {{
        return 0.0;
      }}
      return Math.max(minDegrees, Math.min(maxDegrees, numeric));
    }}

    function manualModelRotationCacheKey() {{
      return [
        manualModelRotationXDegrees.toFixed(3),
        manualModelRotationYDegrees.toFixed(3),
        manualModelRotationZDegrees.toFixed(3),
      ].join(",");
    }}

    function manualModelRotationPayload() {{
      return {{
        x: manualModelRotationXDegrees,
        y: manualModelRotationYDegrees,
        z: manualModelRotationZDegrees,
      }};
    }}

    function manualModelRotationAxisSemanticsPayload() {{
      return {{
        x: "body_lateral_axis_sagittal_plane_normal",
        y: "world_y_axis",
        z: "body_sagittal_forward_axis",
      }};
    }}

    function manualModelRotationIsActive() {{
      return (
        Math.abs(manualModelRotationXDegrees) > 1e-6
        || Math.abs(manualModelRotationYDegrees) > 1e-6
        || Math.abs(manualModelRotationZDegrees) > 1e-6
      );
    }}

    function manualYawRotationIsActive() {{
      return Math.abs(manualModelRotationYDegrees) > 1e-6;
    }}

    function manualModelRotationOverridesAutoOrientation() {{
      return manualYawRotationIsActive() && !suppressManualModelRotation;
    }}

    function averageManualRotationVectors(vectors) {{
      const valid = vectors.filter((vector) => vector && vector.lengthSq() > 1e-8);
      if (valid.length === 0) {{
        return null;
      }}
      const averaged = new THREE.Vector3();
      for (const vector of valid) {{
        averaged.add(vector);
      }}
      averaged.multiplyScalar(1 / valid.length);
      return averaged.lengthSq() > 1e-8 ? averaged : null;
    }}

    function transformedManualRotationReferencePoint(frame, jointName, frameTranslation, currentFixedRoot = fixedRoot) {{
      const rawPoint = frame?.joints?.[jointName];
      if (!Array.isArray(rawPoint) || rawPoint.length < 3) {{
        return null;
      }}
      const transformed = toUncorrectedWorldPoint(rawPoint, frameTranslation, frame);
      if (!manualModelRotationOverridesAutoOrientation() && !suppressPreviewSagittalPlaneAlignment) {{
        applyPreviewSagittalPlaneAlignment(transformed, currentFixedRoot);
      }}
      return transformed;
    }}

    function bodyRelativeManualRotationAxes(frame, frameTranslation, currentFixedRoot = fixedRoot) {{
      if (!frame) {{
        return {{
          lateral: axisX.clone(),
          forward: axisZ.clone(),
        }};
      }}
      const transformedPoints = new Map();
      const pointForJoint = (jointName) => {{
        if (!transformedPoints.has(jointName)) {{
          transformedPoints.set(
            jointName,
            transformedManualRotationReferencePoint(frame, jointName, frameTranslation, currentFixedRoot)
          );
        }}
        return transformedPoints.get(jointName);
      }};
      const lateral = new THREE.Vector3();
      let lateralWeight = 0.0;
      for (const [leftName, rightName, pairWeight] of sagittalPlaneAlignmentPairs) {{
        const left = pointForJoint(leftName);
        const right = pointForJoint(rightName);
        if (!left || !right) {{
          continue;
        }}
        const direction = right.clone().sub(left);
        const length = direction.length();
        if (!Number.isFinite(length) || length <= 1e-5) {{
          continue;
        }}
        const weight = Number(pairWeight) * length;
        lateral.addScaledVector(direction.multiplyScalar(1 / length), weight);
        lateralWeight += weight;
      }}
      if (lateralWeight <= 1e-6 || lateral.lengthSq() <= 1e-8) {{
        lateral.copy(axisX);
      }} else {{
        lateral.normalize();
      }}

      const shoulderCenter = averageManualRotationVectors([
        pointForJoint("left_shoulder"),
        pointForJoint("right_shoulder"),
        pointForJoint("left_collar"),
        pointForJoint("right_collar"),
      ]);
      const hipCenter = averageManualRotationVectors([
        pointForJoint("left_hip"),
        pointForJoint("right_hip"),
        pointForJoint("pelvis"),
      ]);
      let bodyUp = null;
      if (shoulderCenter && hipCenter) {{
        bodyUp = shoulderCenter.clone().sub(hipCenter);
      }}
      if (!bodyUp || bodyUp.lengthSq() <= 1e-8) {{
        const neck = pointForJoint("neck") ?? pointForJoint("spine3") ?? pointForJoint("head");
        const pelvis = pointForJoint("pelvis");
        if (neck && pelvis) {{
          bodyUp = neck.clone().sub(pelvis);
        }}
      }}
      if (!bodyUp || bodyUp.lengthSq() <= 1e-8) {{
        bodyUp = axisY.clone();
      }}
      bodyUp.addScaledVector(lateral, -bodyUp.dot(lateral));
      if (bodyUp.lengthSq() <= 1e-8) {{
        bodyUp.copy(axisY).addScaledVector(lateral, -axisY.dot(lateral));
      }}
      if (bodyUp.lengthSq() <= 1e-8) {{
        bodyUp.copy(axisZ);
      }} else {{
        bodyUp.normalize();
      }}
      const forward = new THREE.Vector3().crossVectors(bodyUp, lateral);
      if (forward.lengthSq() <= 1e-8) {{
        forward.copy(axisZ);
      }} else {{
        forward.normalize();
      }}
      return {{
        lateral,
        forward,
      }};
    }}

    function applyManualModelRotation(point, frame = activeRenderFrame, frameTranslation = [0, 0, 0], currentFixedRoot = fixedRoot) {{
      if (suppressManualModelRotation || !manualModelRotationIsActive()) {{
        return point;
      }}
      const bodyAxes = (
        Math.abs(manualModelRotationXDegrees) > 1e-6
        || Math.abs(manualModelRotationZDegrees) > 1e-6
      )
        ? bodyRelativeManualRotationAxes(frame, frameTranslation, currentFixedRoot)
        : null;
      if (Math.abs(manualModelRotationXDegrees) > 1e-6) {{
        point.applyAxisAngle(bodyAxes?.lateral ?? axisX, manualModelRotationXDegrees * Math.PI / 180);
      }}
      if (Math.abs(manualModelRotationYDegrees) > 1e-6) {{
        point.applyAxisAngle(axisY, manualModelRotationYDegrees * Math.PI / 180);
      }}
      if (Math.abs(manualModelRotationZDegrees) > 1e-6) {{
        point.applyAxisAngle(bodyAxes?.forward ?? axisZ, manualModelRotationZDegrees * Math.PI / 180);
      }}
      return point;
    }}

    function syncManualModelRotationControls() {{
      manualModelRotationXDegrees = sanitizeManualModelRotationDegrees(manualModelRotationXDegrees, -90, 90);
      manualModelRotationYDegrees = sanitizeManualModelRotationDegrees(manualModelRotationYDegrees, -180, 180);
      manualModelRotationZDegrees = sanitizeManualModelRotationDegrees(manualModelRotationZDegrees, -90, 90);
      modelRotationXInput.value = String(manualModelRotationXDegrees);
      modelRotationYInput.value = String(manualModelRotationYDegrees);
      modelRotationZInput.value = String(manualModelRotationZDegrees);
      modelRotationXValue.textContent = `${{manualModelRotationXDegrees.toFixed(0)}}°`;
      modelRotationYValue.textContent = `${{manualModelRotationYDegrees.toFixed(0)}}°`;
      modelRotationZValue.textContent = `${{manualModelRotationZDegrees.toFixed(0)}}°`;
    }}

    function updateManualModelRotationFromControls() {{
      manualModelRotationXDegrees = sanitizeManualModelRotationDegrees(modelRotationXInput.value, -90, 90);
      manualModelRotationYDegrees = sanitizeManualModelRotationDegrees(modelRotationYInput.value, -180, 180);
      manualModelRotationZDegrees = sanitizeManualModelRotationDegrees(modelRotationZInput.value, -90, 90);
      syncManualModelRotationControls();
      activeVerticalMovementAnchor = computeActiveVerticalMovementAnchor(playbackState.boundsFrames);
      invalidateSceneBoundsCache();
      applySceneReframe();
    }}

    function toUncorrectedWorldPoint(point, frameTranslation, frame = activeRenderFrame) {{
      return applySceneTransform(toRootAdjustedPoint(point, frameTranslation));
    }}

    function computeLockedHandBodyDriftCorrection(frame) {{
      if (!lockPlantedHands || !frame) {{
        return null;
      }}
      const anchor = computeLockedHandBodyDriftAnchor();
      if (!anchor) {{
        return null;
      }}
      const bodyPoint = getFrameBodyMotionPointForHandLock(frame);
      const handSupportPoint = getFrameHandSupportPoint(frame);
      if (!bodyPoint || !handSupportPoint || !activeHandSupportAnchor) {{
        return null;
      }}
      const handLockedBodyPoint = new THREE.Vector3(
        bodyPoint.x - (handSupportPoint.x - activeHandSupportAnchor.x),
        bodyPoint.y - (handSupportPoint.y - activeHandSupportAnchor.y),
        bodyPoint.z - (handSupportPoint.z - activeHandSupportAnchor.z)
      );
      const alignedBodyPoint = applySceneTransform(handLockedBodyPoint);
      return {{
        x: alignedBodyPoint.x - anchor.x,
        z: alignedBodyPoint.z - anchor.z,
      }};
    }}

    function computeLockedHandBodyDriftAnchor() {{
      if (!lockPlantedHands || !activeHandSupportAnchor) {{
        return null;
      }}
      const cacheKey = `${{selectedLoopIndex}}|${{playbackState.frames?.length ?? 0}}|${{activeHandSupportAnchor.x}},${{activeHandSupportAnchor.y}},${{activeHandSupportAnchor.z}}|${{autoWorldAlignmentEnabled}}|${{sceneInverted}}|${{manualModelRotationCacheKey()}}`;
      if (lockedHandBodyDriftAnchorKey === cacheKey) {{
        return lockedHandBodyDriftAnchor;
      }}
      lockedHandBodyDriftAnchorKey = cacheKey;
      lockedHandBodyDriftAnchor = null;
      const xValues = [];
      const zValues = [];
      for (const frame of playbackState.frames ?? []) {{
        const bodyPoint = getFrameBodyMotionPointForHandLock(frame);
        const handSupportPoint = getFrameHandSupportPoint(frame);
        if (!bodyPoint || !handSupportPoint) {{
          continue;
        }}
        const handLockedBodyPoint = new THREE.Vector3(
          bodyPoint.x - (handSupportPoint.x - activeHandSupportAnchor.x),
          bodyPoint.y - (handSupportPoint.y - activeHandSupportAnchor.y),
          bodyPoint.z - (handSupportPoint.z - activeHandSupportAnchor.z)
        );
        const alignedBodyPoint = applySceneTransform(handLockedBodyPoint);
        xValues.push(alignedBodyPoint.x);
        zValues.push(alignedBodyPoint.z);
      }}
      if (xValues.length < 3 || zValues.length < 3) {{
        return null;
      }}
      lockedHandBodyDriftAnchor = {{
        x: medianValue(xValues),
        z: medianValue(zValues),
      }};
      return lockedHandBodyDriftAnchor;
    }}

    function applyLockedHandMovementAlignment(point) {{
      const transform = computeLockedHandMovementAlignmentTransform();
      if (!transform) {{
        return point;
      }}
      point.sub(transform.pivot);
      point.applyQuaternion(transform.quaternion);
      point.add(transform.pivot);
      return point;
    }}

    function computeLockedHandMovementAlignmentTransform() {{
      if (!lockPlantedHands || !activeHandSupportAnchor) {{
        return null;
      }}
      const cacheKey = `${{selectedLoopIndex}}|${{playbackState.frames?.length ?? 0}}|${{activeHandSupportAnchor.x}},${{activeHandSupportAnchor.y}},${{activeHandSupportAnchor.z}}|${{autoWorldAlignmentEnabled}}|${{sceneInverted}}|${{manualModelRotationCacheKey()}}`;
      if (lockedHandMovementAlignmentKey === cacheKey) {{
        return lockedHandMovementAlignmentTransform;
      }}
      lockedHandMovementAlignmentKey = cacheKey;
      lockedHandMovementAlignmentTransform = null;
      const points = [];
      for (const frame of playbackState.frames ?? []) {{
        const handSupportPoint = getFrameHandSupportPoint(frame);
        const bodyPoint = getFrameBodyMotionPointForHandLock(frame);
        if (!handSupportPoint || !bodyPoint) {{
          continue;
        }}
        points.push(applySceneTransform(new THREE.Vector3(
          bodyPoint.x - (handSupportPoint.x - activeHandSupportAnchor.x),
          bodyPoint.y - (handSupportPoint.y - activeHandSupportAnchor.y),
          bodyPoint.z - (handSupportPoint.z - activeHandSupportAnchor.z)
        )));
      }}
      if (points.length < 3) {{
        return null;
      }}
      const direction = visibleMovementDirectionFromPoints(points);
      if (!direction || direction.lengthSq() <= 1e-8) {{
        return null;
      }}
      direction.normalize();
      const target = direction.y >= 0 ? axisY.clone() : axisY.clone().multiplyScalar(-1);
      const rotationAxis = new THREE.Vector3().crossVectors(direction, target);
      rotationAxis.y = 0;
      if (rotationAxis.lengthSq() <= 1e-8) {{
        return null;
      }}
      rotationAxis.normalize();
      const horizontalError = Math.hypot(direction.x, direction.z);
      const angle = Math.atan2(horizontalError, Math.max(1e-8, Math.abs(direction.y)));
      if (!Number.isFinite(angle) || angle <= THREE.MathUtils.degToRad(0.5)) {{
        return null;
      }}
      lockedHandMovementAlignmentTransform = {{
        pivot: applySceneTransform(new THREE.Vector3(activeHandSupportAnchor.x, activeHandSupportAnchor.y, activeHandSupportAnchor.z)),
        quaternion: new THREE.Quaternion().setFromAxisAngle(rotationAxis, angle),
      }};
      return lockedHandMovementAlignmentTransform;
    }}

    function getFrameBodyMotionPointForHandLock(frame) {{
      const jointNames = [
        "pelvis",
        "spine1",
        "spine2",
        "spine3",
        "neck",
        "head",
        "left_hip",
        "right_hip",
        "left_shoulder",
        "right_shoulder",
      ];
      const points = [];
      for (const jointName of jointNames) {{
        const point = frame?.joints?.[jointName];
        if (Array.isArray(point) && point.length >= 3) {{
          points.push(new THREE.Vector3(point[0], point[1], point[2]));
        }}
      }}
      if (points.length === 0) {{
        return null;
      }}
      const center = new THREE.Vector3();
      points.forEach((point) => center.add(point));
      center.multiplyScalar(1 / points.length);
      return center;
    }}

    function principalDirectionFromPoints(points) {{
      if (!Array.isArray(points) || points.length < 3) {{
        return null;
      }}
      const center = new THREE.Vector3();
      points.forEach((point) => center.add(point));
      center.multiplyScalar(1 / points.length);
      let direction = points[points.length - 1].clone().sub(points[0]);
      if (direction.lengthSq() <= 1e-8) {{
        direction.set(0, 1, 0);
      }} else {{
        direction.normalize();
      }}
      for (let iteration = 0; iteration < 8; iteration += 1) {{
        const next = new THREE.Vector3();
        for (const point of points) {{
          const centered = point.clone().sub(center);
          next.addScaledVector(centered, centered.dot(direction));
        }}
        if (next.lengthSq() <= 1e-8) {{
          return null;
        }}
        direction.copy(next.normalize());
      }}
      const displacement = points[points.length - 1].clone().sub(points[0]);
      if (direction.dot(displacement) < 0) {{
        direction.multiplyScalar(-1);
      }}
      return direction;
    }}

    function visibleMovementDirectionFromPoints(points) {{
      if (!Array.isArray(points) || points.length < 2) {{
        return null;
      }}
      const displacement = points[points.length - 1].clone().sub(points[0]);
      if (displacement.lengthSq() > 1e-8) {{
        return displacement.normalize();
      }}
      return principalDirectionFromPoints(points);
    }}

    function applyFrameShoulderLeveling(point, frame, frameTranslation) {{
      const transform = computeFrameShoulderLevelingTransform(frame, frameTranslation);
      if (!transform) {{
        return point;
      }}
      point.sub(transform.pivot);
      point.applyQuaternion(transform.quaternion);
      point.add(transform.pivot);
      return point;
    }}

    function computeFrameShoulderLevelingTransform(frame, frameTranslation) {{
      if (
        manualModelRotationOverridesAutoOrientation()
        || lockPlantedFeet
        || lockPlantedHands
        || availableGenericSupportJoints().length > 0
        || !autoWorldAlignmentEnabled
        || !frame
      ) {{
        return null;
      }}
      const cacheKey = `${{frameFootLockKey(frame)}}|${{frameTranslation?.join(",") ?? ""}}|${{autoWorldAlignmentEnabled}}|${{sceneInverted}}|${{manualModelRotationCacheKey()}}`;
      if (frameShoulderLevelingKey === cacheKey) {{
        return frameShoulderLevelingTransform;
      }}
      frameShoulderLevelingKey = cacheKey;
      frameShoulderLevelingTransform = null;
      const left = frame.joints?.left_shoulder;
      const right = frame.joints?.right_shoulder;
      if (!Array.isArray(left) || left.length < 3 || !Array.isArray(right) || right.length < 3) {{
        return null;
      }}
      const tx = frameTranslation?.[0] ?? 0;
      const ty = frameTranslation?.[1] ?? 0;
      const tz = frameTranslation?.[2] ?? 0;
      const leftPoint = applySceneTransform(new THREE.Vector3(left[0] - tx, left[1] - ty, left[2] - tz));
      const rightPoint = applySceneTransform(new THREE.Vector3(right[0] - tx, right[1] - ty, right[2] - tz));
      const shoulderAxis = rightPoint.clone().sub(leftPoint);
      const horizontalAxis = new THREE.Vector3(shoulderAxis.x, 0, shoulderAxis.z);
      if (shoulderAxis.lengthSq() <= 1e-8 || horizontalAxis.lengthSq() <= 1e-8) {{
        return null;
      }}
      shoulderAxis.normalize();
      horizontalAxis.normalize();
      const angle = shoulderAxis.angleTo(horizontalAxis);
      if (!Number.isFinite(angle) || angle <= THREE.MathUtils.degToRad(0.25)) {{
        return null;
      }}
      const rotationAxis = new THREE.Vector3().crossVectors(shoulderAxis, horizontalAxis);
      if (rotationAxis.lengthSq() <= 1e-8) {{
        return null;
      }}
      rotationAxis.normalize();
      frameShoulderLevelingTransform = {{
        pivot: leftPoint.clone().add(rightPoint).multiplyScalar(0.5),
        quaternion: new THREE.Quaternion().setFromAxisAngle(rotationAxis, angle),
      }};
      return frameShoulderLevelingTransform;
    }}

    function frameFootLockKey(frame) {{
      return Number.isInteger(frame?.frameIndex) ? `frame:${{frame.frameIndex}}` : `time:${{frame?.timeSec ?? 0}}`;
    }}

    function medianValue(values) {{
      if (values.length === 0) {{
        return 0;
      }}
      const sorted = values.slice().sort((left, right) => left - right);
      const mid = Math.floor(sorted.length / 2);
      return sorted.length % 2 === 1 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) * 0.5;
    }}

    function availableFootJoints() {{
      if (String(payload.groundContactMode ?? "unknown").trim().toLowerCase() === "none") {{
        return [];
      }}
      return ["left_ankle", "left_foot", "right_ankle", "right_foot"]
        .filter((jointName) => payload.jointNames.includes(jointName));
    }}

    function availableHandJoints() {{
      return ["left_wrist", "right_wrist", "left_hand", "right_hand"].filter((jointName) => payload.jointNames.includes(jointName));
    }}

    function availableGenericSupportJoints() {{
      const contacts = Array.isArray(activeSourceFootSupportEvidence?.supportContacts)
        ? activeSourceFootSupportEvidence.supportContacts
        : [];
      return [...new Set(contacts
        .filter((contact) => !String(contact?.surfaceKind || "").startsWith("contract_")
          && (contact?.continuousSupport || contact?.sourceStationarySupportCandidate))
        .map((contact) => String(contact.jointName || ""))
        .filter((jointName) => payload.jointNames.includes(jointName)))];
    }}

    function isFootLockTarget(target) {{
      return lockPlantedFeet
        && String(payload.groundContactMode ?? "unknown").trim().toLowerCase() !== "none"
        && typeof target?.jointName === "string"
        && (
          target.jointName === "left_ankle"
          || target.jointName === "left_foot"
          || target.jointName === "right_ankle"
          || target.jointName === "right_foot"
        );
    }}

    function computeLockedFootBodyTranslation(activeTargets, basePositions) {{
      if (
        (!lockPlantedFeet && availableGenericSupportJoints().length === 0)
        || !Array.isArray(activeTargets)
        || activeTargets.length === 0
      ) {{
        return null;
      }}
      const weightedTranslation = new THREE.Vector3();
      let totalWeight = 0;
      const sourceConfirmedTargets = activeTargets.filter((target) =>
        target.sourceConfirmedContinuousSupport || target.sourceConfirmedContact
      );
      const proximalSupportTargets = sourceConfirmedTargets.filter((target) =>
        !/(?:foot|ankle|hand|wrist)$/.test(String(target.jointName || ""))
      );
      const allContinuousSupportTargets = sourceConfirmedTargets.filter((target) =>
        target.sourceConfirmedContinuousSupport
      );
      const continuousSupportTargets = allContinuousSupportTargets.filter((target) => {{
        const jointName = String(target.jointName || "");
        const footMatch = /^(left|right)_foot$/.exec(jointName);
        if (!footMatch) {{
          return true;
        }}
        return !allContinuousSupportTargets.some(
          (candidate) => String(candidate.jointName || "") === `${{footMatch[1]}}_ankle`
        );
      }});
      const bodyTranslationTargets = proximalSupportTargets.length > 0
        ? proximalSupportTargets
        : continuousSupportTargets.length > 0
        ? continuousSupportTargets
        : sourceConfirmedTargets.length > 0
        ? sourceConfirmedTargets
        : activeTargets;
      for (const target of bodyTranslationTargets) {{
        if (
          !basePositions.has(target.jointName)
        ) {{
          continue;
        }}
        const targetWeight = Math.max(0, Math.min(1, Number(target.weight) || 0));
        if (targetWeight <= 0) {{
          continue;
        }}
        const currentPoint = basePositions.get(target.jointName);
        const targetPoint = new THREE.Vector3(target.anchorX, target.anchorY, target.anchorZ);
        const desiredTranslation = targetPoint.sub(currentPoint);
        if (!target.sourceConfirmedContinuousSupport) {{
          desiredTranslation.y = 0;
        }}
        weightedTranslation.addScaledVector(desiredTranslation, targetWeight);
        totalWeight += targetWeight;
      }}
      if (totalWeight <= 1e-6) {{
        return null;
      }}
      weightedTranslation.multiplyScalar(1 / totalWeight);
      if (weightedTranslation.lengthSq() <= 1e-10) {{
        return null;
      }}
      return weightedTranslation;
    }}

    function footSampleForFrame(frame, jointName) {{
      const point = frame?.joints?.[jointName];
      if (!Array.isArray(point) || point.length < 3) {{
        return null;
      }}
      const translation = fixedRoot ? getFrameTranslation(frame) : [0, 0, 0];
      const worldPoint = toUncorrectedWorldPoint(point, translation, frame);
      const verticalCorrection = verticalMovementCorrectionForFrame(
        frame,
        translation,
        jointName,
        true
      );
      if (verticalCorrection) {{
        worldPoint.sub(verticalCorrection);
      }}
      return worldPoint;
    }}

    function lockSampleForFrame(frame, jointName) {{
      return footSampleForFrame(frame, jointName);
    }}

    function sourceConfirmsContinuousFootSupport(jointName) {{
      if (!activeSourceFootSupportEvidence || typeof activeSourceFootSupportEvidence !== "object") {{
        return false;
      }}
      const side = String(jointName).startsWith("left_")
        ? "left"
        : (String(jointName).startsWith("right_") ? "right" : null);
      const evidence = side ? activeSourceFootSupportEvidence?.feet?.[side] : null;
      if (evidence?.continuousSupport) {{
        return true;
      }}
      const contacts = Array.isArray(activeSourceFootSupportEvidence?.supportContacts)
        ? activeSourceFootSupportEvidence.supportContacts
        : [];
      return contacts.some((contact) =>
        contact?.continuousSupport && String(contact.jointName || "") === String(jointName)
      );
    }}

    function sourceConfirmedContactFrameIndexes(jointName, frameCount) {{
      if (!activeSourceFootSupportEvidence || typeof activeSourceFootSupportEvidence !== "object" || frameCount <= 0) {{
        return new Set();
      }}
      const requestedSide = String(jointName).startsWith("left_")
        ? "left"
        : (String(jointName).startsWith("right_") ? "right" : null);
      const records = [
        ...(Array.isArray(activeSourceFootSupportEvidence.contacts) ? activeSourceFootSupportEvidence.contacts : []),
        ...(Array.isArray(activeSourceFootSupportEvidence.supportContacts) ? activeSourceFootSupportEvidence.supportContacts : []),
      ];
      const indexes = new Set();
      for (const contact of records) {{
        if (contact?.contactState === "heel_only" || contact?.allowSliding === true
            || ["sliding", "rolling", "moving", "unknown"].includes(String(contact?.contactMotion || "").toLowerCase())) {{
          continue;
        }}
        const contactName = String(contact?.jointName || "");
        const contactSide = contactName.startsWith("left_")
          ? "left"
          : (contactName.startsWith("right_") ? "right" : null);
        const exactMatch = contactName === String(jointName);
        const sameFootChain = !contact?.verticalOnly && requestedSide != null
          && requestedSide === contactSide
          && /_(?:ankle|foot)$/.test(contactName)
          && /_(?:ankle|foot)$/.test(String(jointName));
        if (!exactMatch && !sameFootChain) {{
          continue;
        }}
        const startRatio = Number(contact?.startRatio);
        const endRatio = Number(contact?.endRatio);
        if (!Number.isFinite(startRatio) || !Number.isFinite(endRatio)) {{
          continue;
        }}
        const startIndex = Math.max(0, Math.min(frameCount - 1, Math.round(startRatio * (frameCount - 1))));
        const endIndex = Math.max(startIndex, Math.min(frameCount - 1, Math.round(endRatio * (frameCount - 1))));
        for (let index = startIndex; index <= endIndex; index += 1) {{
          indexes.add(index);
        }}
      }}
      return indexes;
    }}

    function sourceConfirmedVerticalContactFrameIndexes(jointName, frameCount) {{
      const indexes = new Set();
      const records = [
        ...(Array.isArray(activeSourceFootSupportEvidence?.contacts) ? activeSourceFootSupportEvidence.contacts : []),
        ...(Array.isArray(activeSourceFootSupportEvidence?.supportContacts) ? activeSourceFootSupportEvidence.supportContacts : []),
      ];
      for (const contact of records) {{
        if (contact?.contactState === "heel_only" || !contact?.verticalOnly || String(contact.jointName || "") !== String(jointName)) {{
          continue;
        }}
        const start = Math.max(0, Math.min(frameCount - 1, Math.round(Number(contact.startRatio) * (frameCount - 1))));
        const end = Math.max(start, Math.min(frameCount - 1, Math.round(Number(contact.endRatio) * (frameCount - 1))));
        for (let index = start; index <= end; index += 1) {{
          indexes.add(index);
        }}
      }}
      return indexes;
    }}

    function buildLockTargetsForJoint(frames, jointName, targetsByFrameKey) {{
      const samples = frames.map((frame, index) => {{
        const point = lockSampleForFrame(frame, jointName);
        return point ? {{ frame, index, point }} : null;
      }});
      const validSamples = samples.filter((sample) => sample != null);
      if (validSamples.length === 0) {{
        return;
      }}
      const isHandJoint = jointName.includes("hand") || jointName.includes("wrist");
      const sourceConfirmedContinuousSupport = sourceConfirmsContinuousFootSupport(jointName);
      const sourceConfirmedContactIndexes = sourceConfirmedContactFrameIndexes(
        jointName,
        samples.length
      );
      const verticalContactIndexes = sourceConfirmedVerticalContactFrameIndexes(
        jointName,
        samples.length
      );
      const groundSamples = frames.flatMap((frame) => ["left_foot", "right_foot"]
        .map((name) => footSampleForFrame(frame, name))
        .filter((point) => point != null));
      const supportPlaneY = groundSamples.length > 0
        ? Math.min(...groundSamples.map((point) => point.y))
        : null;
      const contactSpeedMetersPerSecond = isHandJoint ? 0.25 : 0.32;
      const edgeSpeeds = samples.slice(0, -1).map((sample, index) => {{
        const next = samples[index + 1];
        if (!sample || !next) {{
          return null;
        }}
        const deltaSeconds = Math.max(
          Math.abs(Number(next.frame.timeSec) - Number(sample.frame.timeSec)),
          1 / Math.max(1, Number(payload.fps) || 30)
        );
        return next.point.distanceTo(sample.point) / deltaSeconds;
      }});
      const plantedSamples = sourceConfirmedContinuousSupport ? validSamples : samples.filter((sample, index) => {{
        if (!sample) {{
          return false;
        }}
        if (sourceConfirmedContactIndexes.has(index)) {{
          return true;
        }}
        if (activeSourceFootSupportEvidence?.footPatchEvidence?.available && /_(?:ankle|foot)$/.test(jointName)) {{
          return false;
        }}
        const localSpeeds = edgeSpeeds
          .slice(Math.max(0, index - 2), Math.min(edgeSpeeds.length, index + 2))
          .filter((speed) => Number.isFinite(speed));
        return localSpeeds.length > 0
          && medianValue(localSpeeds) <= contactSpeedMetersPerSecond;
      }});
      if (plantedSamples.length === 0) {{
        return;
      }}
      const plantedIndexes = new Set(plantedSamples.map((sample) => sample.index));
      const xRange = Math.max(...validSamples.map((sample) => sample.point.x))
        - Math.min(...validSamples.map((sample) => sample.point.x));
      const yRange = Math.max(...validSamples.map((sample) => sample.point.y))
        - Math.min(...validSamples.map((sample) => sample.point.y));
      const zRange = Math.max(...validSamples.map((sample) => sample.point.z))
        - Math.min(...validSamples.map((sample) => sample.point.z));
      const fullRangeRatio = Math.hypot(xRange, yRange, zRange)
        / Math.max(estimateAlignmentSkeletonScale(frames), 1e-6);
      const observedFootPatches = activeSourceFootSupportEvidence?.footPatchEvidence?.available
        && /_(?:ankle|foot)$/.test(jointName);
      const continuousSupport = sourceConfirmedContinuousSupport
        || (!observedFootPatches && (plantedSamples.length / validSamples.length >= 0.8
        || fullRangeRatio <= 0.10));
      if (continuousSupport) {{
        for (const sample of validSamples) {{
          plantedIndexes.add(sample.index);
        }}
      }}
      const sortedPlantedIndexes = [...plantedIndexes].sort((left, right) => left - right);
      for (let index = 1; index < sortedPlantedIndexes.length; index += 1) {{
        const previous = sortedPlantedIndexes[index - 1];
        const next = sortedPlantedIndexes[index];
        if (!observedFootPatches && next - previous <= 5) {{
          for (let fillIndex = previous + 1; fillIndex < next; fillIndex += 1) {{
            if (samples[fillIndex]) {{
              plantedIndexes.add(fillIndex);
            }}
          }}
        }}
      }}
      if (!observedFootPatches && sortedPlantedIndexes.length > 0 && sortedPlantedIndexes[0] <= 4) {{
        for (let index = 0; index < sortedPlantedIndexes[0]; index += 1) {{
          if (samples[index]) {{
            plantedIndexes.add(index);
          }}
        }}
      }}
      const lastPlantedIndex = sortedPlantedIndexes[sortedPlantedIndexes.length - 1];
      if (!observedFootPatches && Number.isInteger(lastPlantedIndex) && samples.length - 1 - lastPlantedIndex <= 4) {{
        for (let index = lastPlantedIndex + 1; index < samples.length; index += 1) {{
          if (samples[index]) {{
            plantedIndexes.add(index);
          }}
        }}
      }}
      const contactRuns = [];
      let currentRun = [];
      for (const sample of validSamples) {{
        if (plantedIndexes.has(sample.index)) {{
          if (currentRun.length > 0 && sample.index !== currentRun[currentRun.length - 1].index + 1) {{
            contactRuns.push(currentRun);
            currentRun = [];
          }}
          currentRun.push(sample);
        }} else if (currentRun.length > 0) {{
          contactRuns.push(currentRun);
          currentRun = [];
        }}
      }}
      if (currentRun.length > 0) {{
        contactRuns.push(currentRun);
      }}
      const minimumContactFrames = Math.max(2, Math.round((Number(payload.fps) || 30) * 0.12));
      for (const run of contactRuns) {{
        if (run.length < minimumContactFrames) {{
          continue;
        }}
        const anchorSamples = sourceConfirmedContinuousSupport
          ? run.slice(0, Math.max(3, Math.round((Number(payload.fps) || 30) * 0.15)))
          : run;
        const anchorPoint = new THREE.Vector3(
          medianValue(anchorSamples.map((sample) => sample.point.x)),
          medianValue(anchorSamples.map((sample) => sample.point.y)),
          medianValue(anchorSamples.map((sample) => sample.point.z))
        );
        const touchesStart = run[0].index === 0;
        const touchesEnd = run[run.length - 1].index === frames.length - 1;
        for (let runIndex = 0; runIndex < run.length; runIndex += 1) {{
          const sample = run[runIndex];
          const startWeight = touchesStart ? 1 : Math.min(1, (runIndex + 1) / 3);
          const endWeight = touchesEnd ? 1 : Math.min(1, (run.length - runIndex) / 3);
          const targets = targetsByFrameKey.get(frameFootLockKey(sample.frame));
          if (!targets) {{
            continue;
          }}
          targets.push({{
            jointName,
            anchorX: verticalContactIndexes.has(sample.index) ? sample.point.x : anchorPoint.x,
            anchorY: verticalContactIndexes.has(sample.index) && Number.isFinite(supportPlaneY)
              ? supportPlaneY
              : anchorPoint.y,
            anchorZ: verticalContactIndexes.has(sample.index) ? sample.point.z : anchorPoint.z,
            weight: Math.min(startWeight, endWeight),
            sourceConfirmedContinuousSupport,
            sourceConfirmedContact: sourceConfirmedContactIndexes.has(sample.index),
            verticalOnlyContact: verticalContactIndexes.has(sample.index),
          }});
        }}
      }}
    }}

    function computeFootLockCorrections() {{
      const key = buildSceneBoundsCacheKey(fixedRoot);
      if (footLockCorrectionsKey === key) {{
        return footLockCorrections;
      }}
      footLockCorrectionsKey = key;
      footLockCorrections = new Map();
      if (!lockPlantedFeet && !lockPlantedHands && availableGenericSupportJoints().length === 0) {{
        return footLockCorrections;
      }}
      const frames = playbackState.frames ?? [];
      const lockJoints = [
        ...(lockPlantedFeet ? availableFootJoints() : []),
        ...availableGenericSupportJoints(),
      ];
      if (frames.length === 0 || lockJoints.length === 0) {{
        return footLockCorrections;
      }}
      const loopTargets = [];
      const targetsByFrameKey = new Map(frames.map((frame) => {{
        const targets = [];
        loopTargets.push(targets);
        return [frameFootLockKey(frame), targets];
      }}));
      for (const jointName of lockJoints) {{
        buildLockTargetsForJoint(frames, jointName, targetsByFrameKey);
      }}
      if (lockPlantedHands) {{
        normalizeHandLockTargetHeights(targetsByFrameKey);
      }}
      for (const frame of frames) {{
        footLockCorrections.set(frameFootLockKey(frame), targetsByFrameKey.get(frameFootLockKey(frame)) ?? []);
      }}
      return footLockCorrections;
    }}

    function normalizeHandLockTargetHeights(targetsByFrameKey) {{
      const handTargets = [];
      for (const targets of targetsByFrameKey.values()) {{
        for (const target of targets) {{
          if (typeof target?.jointName === "string" && (target.jointName.includes("hand") || target.jointName.includes("wrist"))) {{
            handTargets.push(target);
          }}
        }}
      }}
      if (handTargets.length === 0) {{
        return;
      }}
      const sharedY = medianValue(handTargets.map((target) => Number(target.anchorY)).filter((value) => Number.isFinite(value)));
      for (const target of handTargets) {{
        target.anchorY = sharedY;
      }}
      const frames = playbackState.boundsFrames ?? playbackState.frames ?? [];
      const lateralSamples = [];
      let lateralReference = null;
      for (const frame of frames) {{
        const leftShoulder = lockSampleForFrame(frame, "left_shoulder");
        const rightShoulder = lockSampleForFrame(frame, "right_shoulder");
        if (!leftShoulder || !rightShoulder) {{
          continue;
        }}
        const lateral = rightShoulder.clone().sub(leftShoulder);
        if (lateral.lengthSq() <= 1e-10) {{
          continue;
        }}
        lateral.normalize();
        if (!lateralReference) {{
          lateralReference = lateral.clone();
        }} else if (lateral.dot(lateralReference) < 0) {{
          lateral.negate();
        }}
        lateralSamples.push(lateral);
      }}
      if (lateralSamples.length < 3) {{
        return;
      }}
      const stableLateral = new THREE.Vector3(
        medianValue(lateralSamples.map((axis) => axis.x)),
        medianValue(lateralSamples.map((axis) => axis.y)),
        medianValue(lateralSamples.map((axis) => axis.z))
      );
      if (stableLateral.lengthSq() <= 1e-10) {{
        return;
      }}
      stableLateral.normalize();
      for (const endpoint of ["wrist", "hand"]) {{
        const leftTargets = handTargets.filter((target) => target.jointName === `left_${{endpoint}}`);
        const rightTargets = handTargets.filter((target) => target.jointName === `right_${{endpoint}}`);
        if (leftTargets.length === 0 || rightTargets.length === 0) {{
          continue;
        }}
        const leftAnchor = new THREE.Vector3(
          medianValue(leftTargets.map((target) => target.anchorX)),
          sharedY,
          medianValue(leftTargets.map((target) => target.anchorZ))
        );
        const rightAnchor = new THREE.Vector3(
          medianValue(rightTargets.map((target) => target.anchorX)),
          sharedY,
          medianValue(rightTargets.map((target) => target.anchorZ))
        );
        const center = leftAnchor.clone().add(rightAnchor).multiplyScalar(0.5);
        const halfSpacing = leftAnchor.distanceTo(rightAnchor) * 0.5;
        const symmetricLeft = center.clone().addScaledVector(stableLateral, -halfSpacing);
        const symmetricRight = center.clone().addScaledVector(stableLateral, halfSpacing);
        for (const target of leftTargets) {{
          target.anchorX = symmetricLeft.x;
          target.anchorY = symmetricLeft.y;
          target.anchorZ = symmetricLeft.z;
        }}
        for (const target of rightTargets) {{
          target.anchorX = symmetricRight.x;
          target.anchorY = symmetricRight.y;
          target.anchorZ = symmetricRight.z;
        }}
      }}
    }}

    function getFootLockTargets(frame) {{
      if ((!lockPlantedFeet && !lockPlantedHands && availableGenericSupportJoints().length === 0) || !frame) {{
        return null;
      }}
      return computeFootLockCorrections().get(frameFootLockKey(frame)) ?? null;
    }}

    function computeStableLegPoleVectors() {{
      const cacheKey = `${{buildSceneBoundsCacheKey(fixedRoot)}}|stable-leg-bend|${{manualModelRotationCacheKey()}}`;
      if (stableLegPoleVectorsKey === cacheKey) {{
        return stableLegPoleVectors;
      }}
      stableLegPoleVectorsKey = cacheKey;
      stableLegPoleVectors = new Map();
      const frames = playbackState.boundsFrames ?? playbackState.frames ?? [];
      const bodyLateralSamples = [];
      let referenceBodyLateral = null;
      for (const frame of frames) {{
        for (const [leftName, rightName] of [
          ["left_hip", "right_hip"],
          ["left_shoulder", "right_shoulder"],
        ]) {{
          const left = lockSampleForFrame(frame, leftName);
          const right = lockSampleForFrame(frame, rightName);
          if (!left || !right) {{
            continue;
          }}
          const lateral = right.clone().sub(left);
          lateral.y = 0;
          if (lateral.lengthSq() <= 1e-8) {{
            continue;
          }}
          lateral.normalize();
          if (!referenceBodyLateral) {{
            referenceBodyLateral = lateral.clone();
          }} else if (lateral.dot(referenceBodyLateral) < 0) {{
            lateral.negate();
          }}
          bodyLateralSamples.push(lateral);
        }}
      }}
      let stableBodyLateral = null;
      if (bodyLateralSamples.length >= 3) {{
        stableBodyLateral = new THREE.Vector3(
          medianValue(bodyLateralSamples.map((axis) => axis.x)),
          medianValue(bodyLateralSamples.map((axis) => axis.y)),
          medianValue(bodyLateralSamples.map((axis) => axis.z))
        );
        if (stableBodyLateral.lengthSq() <= 1e-8) {{
          stableBodyLateral = null;
        }} else {{
          stableBodyLateral.normalize();
        }}
      }}
      stableBodyLateral = stableBodyLateral ?? sceneRight.clone();
      const stableBodyUp = axisY.clone();
      const stableBodyForward = new THREE.Vector3().crossVectors(
        stableBodyUp,
        stableBodyLateral
      ).normalize();
      for (const side of ["left", "right"]) {{
        const poleComponents = [];
        let referencePole = null;
        for (const frame of frames) {{
          const hip = lockSampleForFrame(frame, `${{side}}_hip`);
          const knee = lockSampleForFrame(frame, `${{side}}_knee`);
          const ankle = lockSampleForFrame(frame, `${{side}}_ankle`);
          if (!hip || !knee || !ankle) {{
            continue;
          }}
          const legAxis = ankle.clone().sub(hip);
          if (legAxis.lengthSq() <= 1e-8) {{
            continue;
          }}
          legAxis.normalize();
          const kneeOffset = knee.clone().sub(hip);
          const bendDirection = kneeOffset
            .clone()
            .sub(legAxis.clone().multiplyScalar(kneeOffset.dot(legAxis)));
          if (bendDirection.lengthSq() <= 1e-8) {{
            continue;
          }}
          bendDirection.normalize();
          if (!referencePole) {{
            referencePole = bendDirection.clone();
          }} else if (bendDirection.dot(referencePole) < 0) {{
            bendDirection.negate();
          }}
          poleComponents.push([
            bendDirection.dot(stableBodyLateral),
            bendDirection.dot(stableBodyUp),
            bendDirection.dot(stableBodyForward),
          ]);
        }}
        if (poleComponents.length < 3) {{
          continue;
        }}
        const stablePoleVector = new THREE.Vector3()
          .addScaledVector(
            stableBodyLateral,
            medianValue(poleComponents.map((components) => components[0]))
          )
          .addScaledVector(
            stableBodyUp,
            medianValue(poleComponents.map((components) => components[1]))
          )
          .addScaledVector(
            stableBodyForward,
            medianValue(poleComponents.map((components) => components[2]))
          );
        if (stablePoleVector.lengthSq() > 1e-8) {{
          stableLegPoleVectors.set(side, stablePoleVector.normalize());
        }}
      }}
      return stableLegPoleVectors;
    }}

    function computeLockedJointPositions(frame, frameTranslation) {{
      if ((!lockPlantedFeet && !lockPlantedHands && availableGenericSupportJoints().length === 0) || !frame) {{
        lockedJointFrameKey = null;
        lockedJointPositions = new Map();
        return lockedJointPositions;
      }}
      const cacheKey = `${{frameFootLockKey(frame)}}|${{frameTranslation?.join(",") ?? ""}}|${{lockPlantedFeet}}|${{lockPlantedHands}}|${{autoWorldAlignmentEnabled}}|${{sceneInverted}}|${{manualModelRotationCacheKey()}}`;
      if (lockedJointFrameKey === cacheKey) {{
        return lockedJointPositions;
      }}
      lockedJointFrameKey = cacheKey;
      lockedJointPositions = new Map();
      const targets = getFootLockTargets(frame);
      const activeTargets = targets ? targets.slice() : [];
      if (lockPlantedHands) {{
        const handAnchors = computeActiveHandJointAnchors(playbackState.boundsFrames);
        for (const [jointName, anchor] of handAnchors.entries()) {{
          activeTargets.push({{
            jointName,
            anchorX: anchor.x,
            anchorY: anchor.y,
            anchorZ: anchor.z,
            weight: 1,
          }});
        }}
      }}
      if (activeTargets.length === 0) {{
        return lockedJointPositions;
      }}
      const basePositions = new Map();
      for (const jointName of payload.jointNames) {{
        const point = frame.joints[jointName];
        if (Array.isArray(point) && point.length >= 3) {{
          const worldPoint = toUncorrectedWorldPoint(point, frameTranslation, frame);
          const verticalCorrection = verticalMovementCorrectionForFrame(
            frame,
            frameTranslation,
            jointName,
            true
          );
          if (verticalCorrection) {{
            worldPoint.sub(verticalCorrection);
          }}
          basePositions.set(jointName, worldPoint);
        }}
      }}
      const bodyTranslation = computeLockedFootBodyTranslation(activeTargets, basePositions);
      if (bodyTranslation) {{
        for (const [jointName, point] of basePositions.entries()) {{
          const translatedPoint = point.clone().add(bodyTranslation);
          basePositions.set(jointName, translatedPoint);
          lockedJointPositions.set(jointName, translatedPoint.clone());
        }}
      }}
      const hasProximalBodyTranslationOwner = activeTargets.some((target) =>
        (target.sourceConfirmedContinuousSupport || target.sourceConfirmedContact)
        && !/(?:foot|ankle|hand|wrist)$/.test(String(target.jointName || ""))
      );
      const stablePoleVectors = computeStableLegPoleVectors();
      const anatomicallyConstrainedFootVector = (vector, tibiaToKnee) => {{
        const length = vector.length();
        if (length <= 1e-8) {{
          return vector.clone();
        }}
        const vertical = vector.dot(axisY);
        const horizontal = tibiaToKnee.clone().addScaledVector(
          axisY,
          -tibiaToKnee.dot(axisY)
        );
        if (horizontal.lengthSq() <= 1e-10) {{
          horizontal.copy(sceneForward);
        }}
        horizontal.normalize();
        const maximumPitchRadians = 55 * Math.PI / 180;
        const constrainedVertical = Math.max(
          -length * Math.sin(maximumPitchRadians),
          Math.min(length * Math.sin(maximumPitchRadians), vertical)
        );
        const constrainedHorizontal = Math.sqrt(Math.max(
          0,
          length * length - constrainedVertical * constrainedVertical
        ));
        return horizontal
          .multiplyScalar(constrainedHorizontal)
          .addScaledVector(axisY, constrainedVertical);
      }};
      for (const side of ["left", "right"]) {{
        const ankleName = `${{side}}_ankle`;
        const footName = `${{side}}_foot`;
        const ankleTarget = activeTargets.find((candidate) => candidate.jointName === ankleName);
        const footTarget = activeTargets.find((candidate) => candidate.jointName === footName);
        const target = ankleTarget ?? footTarget;
        if (!target) {{
          continue;
        }}
        if (target.sourceConfirmedContinuousSupport && !hasProximalBodyTranslationOwner) {{
          // The rigid-body pass already satisfies the continuous support.
          // Re-solving this leg changes its articulated endpoint pose and can
          // create a loop seam without improving the planted contact. When a
          // proximal support owns the rigid translation, however, the distal
          // support still needs local IK to satisfy both contacts together.
          continue;
        }}
        const chain = [`${{side}}_hip`, `${{side}}_knee`, ankleName];
        if (chain.some((jointName) => !basePositions.has(jointName))) {{
          continue;
        }}
        const targetWeight = Math.max(0, Math.min(1, Number(target.weight) || 0));
        if (targetWeight <= 0) {{
          continue;
        }}
        const originalAnkle = basePositions.get(ankleName);
        const originalHip = basePositions.get(`${{side}}_hip`);
        const originalKnee = basePositions.get(`${{side}}_knee`);
        let desiredAnkle = ankleTarget
          ? new THREE.Vector3(ankleTarget.anchorX, ankleTarget.anchorY, ankleTarget.anchorZ)
          : originalAnkle.clone();
        let plantedFootDirection = null;
        if (footTarget && basePositions.has(footName)) {{
          const originalFootDirection = basePositions.get(footName).clone().sub(originalAnkle);
          const anchoredDirection = ankleTarget
            ? new THREE.Vector3(
                footTarget.anchorX - ankleTarget.anchorX,
                footTarget.anchorY - ankleTarget.anchorY,
                footTarget.anchorZ - ankleTarget.anchorZ
              )
            : originalFootDirection;
          if (anchoredDirection.lengthSq() > 1e-10) {{
            plantedFootDirection = anatomicallyConstrainedFootVector(
              anchoredDirection,
              originalKnee.clone().sub(originalAnkle)
            );
            plantedFootDirection.setLength(originalFootDirection.length());
            desiredAnkle = new THREE.Vector3(
              footTarget.anchorX,
              footTarget.anchorY,
              footTarget.anchorZ
            ).sub(plantedFootDirection);
          }}
        }}
        const ankleCorrection = desiredAnkle
          .sub(originalAnkle)
          .multiplyScalar(targetWeight);
        const maxLocalCorrection = 0.025;
        // Source-confirmed contacts already passed source-space stationarity.
        // Only heuristic speed-derived contacts use the conservative cap.
        if (!target.sourceConfirmedContinuousSupport
            && !target.sourceConfirmedContact
            && ankleCorrection.length() > maxLocalCorrection) {{
          ankleCorrection.setLength(maxLocalCorrection);
        }}
        const blendedTarget = originalAnkle.clone().add(ankleCorrection);
        const solved = solveLegIkChain(
          chain.map((jointName) => basePositions.get(jointName).clone()),
          blendedTarget,
          stablePoleVectors.get(side) ?? null,
          null,
          Number.POSITIVE_INFINITY
        );
        chain.forEach((jointName, index) => {{
          lockedJointPositions.set(jointName, solved[index]);
        }});
        if (basePositions.has(footName)) {{
          const originalAnkle = basePositions.get(ankleName);
          const originalFoot = basePositions.get(footName);
          const ankleToFoot = originalFoot.clone().sub(originalAnkle);
          if (footTarget && ankleToFoot.lengthSq() > 1e-10) {{
            if (plantedFootDirection && plantedFootDirection.lengthSq() > 1e-10) {{
              plantedFootDirection.setLength(ankleToFoot.length());
              lockedJointPositions.set(
                footName,
                solved[solved.length - 1].clone().add(plantedFootDirection)
              );
            }} else {{
              lockedJointPositions.set(footName, solved[solved.length - 1].clone().add(ankleToFoot));
            }}
          }} else {{
            lockedJointPositions.set(footName, solved[solved.length - 1].clone().add(ankleToFoot));
          }}
        }}
      }}
      const pairedArmPoleVectors = computePairedSupportedArmPoleVectors(
        activeTargets,
        basePositions
      );
      for (const side of ["left", "right"]) {{
        const shoulderName = `${{side}}_shoulder`;
        const elbowName = `${{side}}_elbow`;
        const wristName = `${{side}}_wrist`;
        const handName = `${{side}}_hand`;
        const target = activeTargets.find((candidate) => candidate.jointName === wristName)
          ?? activeTargets.find((candidate) => candidate.jointName === handName);
        if (!target) {{
          continue;
        }}
        const targetWeight = Math.max(0, Math.min(1, Number(target.weight) || 0));
        if (targetWeight <= 0) {{
          continue;
        }}
        if ([shoulderName, elbowName, wristName].every((jointName) => basePositions.has(jointName))) {{
          const originalWrist = basePositions.get(wristName);
          let targetPoint = new THREE.Vector3(target.anchorX, target.anchorY, target.anchorZ);
          if (target.jointName === handName && basePositions.has(handName)) {{
            const wristToHand = basePositions.get(handName).clone().sub(originalWrist);
            targetPoint = targetPoint.clone().sub(wristToHand);
          }}
          const blendedTarget = originalWrist.clone().lerp(targetPoint, targetWeight);
          const solved = solveLegIkChain(
            [shoulderName, elbowName, wristName].map((jointName) => basePositions.get(jointName).clone()),
            blendedTarget,
            pairedArmPoleVectors.get(side) ?? null,
            null,
            Number.POSITIVE_INFINITY,
            pairedArmPoleVectors.has(side)
          );
          [shoulderName, elbowName, wristName].forEach((jointName, index) => {{
            lockedJointPositions.set(jointName, solved[index]);
          }});
          if (basePositions.has(handName)) {{
            const originalHand = basePositions.get(handName);
            const wristToHand = originalHand.clone().sub(originalWrist);
            lockedJointPositions.set(handName, solved[solved.length - 1].clone().add(wristToHand));
          }}
        }} else if (basePositions.has(target.jointName)) {{
          const originalPoint = basePositions.get(target.jointName);
          lockedJointPositions.set(
            target.jointName,
            originalPoint.clone().lerp(new THREE.Vector3(target.anchorX, target.anchorY, target.anchorZ), targetWeight)
          );
        }}
      }}
      return lockedJointPositions;
    }}

    function computePairedSupportedArmPoleVectors(activeTargets, basePositions) {{
      const result = new Map();
      const supportedSides = ["left", "right"].filter((side) =>
        activeTargets.some((target) =>
          (target.jointName === `${{side}}_wrist` || target.jointName === `${{side}}_hand`)
          && (target.sourceConfirmedContinuousSupport || target.sourceConfirmedContact)
        )
      );
      const required = [
        "left_shoulder", "right_shoulder", "left_elbow", "right_elbow",
      ];
      if (supportedSides.length !== 2 || required.some((name) => !basePositions.has(name))) {{
        return result;
      }}
      const leftShoulder = basePositions.get("left_shoulder");
      const rightShoulder = basePositions.get("right_shoulder");
      const planePoint = leftShoulder.clone().add(rightShoulder).multiplyScalar(0.5);
      const planeNormal = rightShoulder.clone().sub(leftShoulder);
      if (planeNormal.lengthSq() <= 1e-10) {{
        return result;
      }}
      planeNormal.normalize();
      const mirrorAcrossBodyPlane = (point) => point.clone().sub(
        planeNormal.clone().multiplyScalar(
          2 * point.clone().sub(planePoint).dot(planeNormal)
        )
      );
      const symmetricLeftElbow = basePositions.get("left_elbow")
        .clone()
        .add(mirrorAcrossBodyPlane(basePositions.get("right_elbow")))
        .multiplyScalar(0.5);
      const symmetricRightElbow = mirrorAcrossBodyPlane(symmetricLeftElbow);
      result.set("left", symmetricLeftElbow.clone().sub(leftShoulder));
      result.set("right", symmetricRightElbow.clone().sub(rightShoulder));
      return result;
    }}

    function solveLegIkChain(
      points,
      target,
      stablePoleVector = null,
      kneeLateralConstraint = null,
      maximumExtensionDelta = Number.POSITIVE_INFINITY,
      preferStablePoleVector = false
    ) {{
      if (points.length < 3) {{
        return points.map((point) => point.clone());
      }}
      const root = points[0].clone();
      const originalKnee = points[1].clone();
      const originalAnkle = points[2].clone();
      const upperLength = Math.max(root.distanceTo(originalKnee), 1e-6);
      const lowerLength = Math.max(originalKnee.distanceTo(originalAnkle), 1e-6);
      const rootToTarget = target.clone().sub(root);
      let targetDistance = rootToTarget.length();
      if (targetDistance <= 1e-6) {{
        rootToTarget.copy(originalAnkle).sub(root);
        targetDistance = rootToTarget.length();
      }}
      if (targetDistance <= 1e-6) {{
        rootToTarget.copy(sceneForward);
        targetDistance = 1;
      }}
      const targetAxis = rootToTarget.normalize();
      const originalReach = root.distanceTo(originalAnkle);
      const anatomicalMaxReach = Math.max(upperLength + lowerLength - 1e-4, 1e-6);
      const maxReach = Math.min(
        anatomicalMaxReach,
        originalReach + Math.max(0, Number(maximumExtensionDelta) || 0)
      );
      const minReach = Math.max(Math.abs(upperLength - lowerLength) + 1e-4, 1e-6);
      const solvedDistance = Math.min(Math.max(targetDistance, minReach), maxReach);
      const solvedAnkle = root.clone().addScaledVector(targetAxis, solvedDistance);

      const originalAxis = originalAnkle.clone().sub(root);
      if (originalAxis.lengthSq() > 1e-8) {{
        originalAxis.normalize();
      }} else {{
        originalAxis.copy(targetAxis);
      }}
      const sourceKneeOffset = originalKnee.clone().sub(root);
      const sourceBendDirection = sourceKneeOffset
        .clone()
        .sub(originalAxis.clone().multiplyScalar(sourceKneeOffset.dot(originalAxis)));
      const hasStablePole = stablePoleVector instanceof THREE.Vector3
        && stablePoleVector.lengthSq() > 1e-8;
      const preferredBendDirection = preferStablePoleVector && hasStablePole
        ? stablePoleVector.clone()
        : sourceBendDirection.lengthSq() > 1e-8
          ? sourceBendDirection.clone()
          : hasStablePole
            ? stablePoleVector.clone()
            : sourceBendDirection.clone();
      let bendDirection = preferredBendDirection
        .clone()
        .sub(targetAxis.clone().multiplyScalar(preferredBendDirection.dot(targetAxis)));
      if (bendDirection.lengthSq() <= 1e-8) {{
        bendDirection = sourceBendDirection
          .clone()
          .sub(targetAxis.clone().multiplyScalar(sourceBendDirection.dot(targetAxis)));
      }}
      if (bendDirection.lengthSq() <= 1e-8) {{
        bendDirection = projectedAxis(sceneRight, targetAxis)
          ?? projectedAxis(sceneForward, targetAxis)
          ?? projectedAxis(axisY, targetAxis)
          ?? new THREE.Vector3(1, 0, 0);
      }}
      bendDirection.normalize();

      const kneeAlongAxis = (
        (upperLength * upperLength) - (lowerLength * lowerLength) + (solvedDistance * solvedDistance)
      ) / (2 * solvedDistance);
      const kneeBendDistance = Math.sqrt(Math.max(
        (upperLength * upperLength) - (kneeAlongAxis * kneeAlongAxis),
        0
      ));
      if (
        kneeBendDistance > 1e-6
        && kneeLateralConstraint?.bodyLateralAxis instanceof THREE.Vector3
        && Number.isFinite(Number(kneeLateralConstraint.signedDeviation))
      ) {{
        const lateralAxis = kneeLateralConstraint.bodyLateralAxis.clone().normalize();
        const lateralInBendPlane = lateralAxis
          .clone()
          .sub(targetAxis.clone().multiplyScalar(lateralAxis.dot(targetAxis)));
        const lateralProjectionMagnitude = lateralInBendPlane.length();
        if (lateralProjectionMagnitude > 1e-6) {{
          lateralInBendPlane.normalize();
          const desiredLateralCoefficient = Math.max(-0.98, Math.min(
            0.98,
            Number(kneeLateralConstraint.signedDeviation)
              / (kneeBendDistance * lateralProjectionMagnitude)
          ));
          const orthogonalBendDirection = new THREE.Vector3()
            .crossVectors(targetAxis, lateralInBendPlane)
            .normalize();
          if (orthogonalBendDirection.dot(bendDirection) < 0) {{
            orthogonalBendDirection.negate();
          }}
          bendDirection = lateralInBendPlane
            .clone()
            .multiplyScalar(desiredLateralCoefficient)
            .addScaledVector(
              orthogonalBendDirection,
              Math.sqrt(Math.max(0, 1 - desiredLateralCoefficient * desiredLateralCoefficient))
            )
            .normalize();
        }}
      }}
      const solvedKnee = root
        .clone()
        .addScaledVector(targetAxis, kneeAlongAxis)
        .addScaledVector(bendDirection, kneeBendDistance);
      return [root, solvedKnee, solvedAnkle];
    }}

    function previewSagittalPlaneAlignmentBasePayload(
      sampleCount,
      normalSource = "robust_torso_bilateral_axis",
      status = "not_enough_torso_bilateral_evidence"
    ) {{
      return {{
        enabled: true,
        targetAxis: "positive_x",
        targetForward: [1.0, 0.0, 0.0],
        targetNormal: [0.0, 0.0, 1.0],
        targetAxisMeaning: "body_sagittal_forward_axis",
        normalSource,
        applied: false,
        status,
        sampleCount,
      }};
    }}

    function manualModelRotationSkippedAlignmentPayload(sampleCount = 0) {{
      return {{
        ...previewSagittalPlaneAlignmentBasePayload(
          sampleCount,
          "manual_model_rotation",
          "skipped_manual_model_rotation"
        ),
        skippedReason: "manual_model_rotation_is_orientation_override",
        manualModelRotationDegrees: manualModelRotationPayload(),
      }};
    }}

    function sagittalAlignmentPayloadFromNormal(frames, basePayload, normalX, normalZ, coherence, extra = {{}}) {{
      const normalLength = Math.hypot(normalX, normalZ);
      if (!Number.isFinite(normalLength) || normalLength <= 1e-5) {{
        return {{
          ...basePayload,
          status: "ambiguous_alignment_normal",
          coherence,
          ...extra,
        }};
      }}
      const resolvedNormalX = normalX / normalLength;
      const resolvedNormalZ = normalZ / normalLength;
      // RECONSTRUCTION/SMPL facing is world-up x (right - left), not the inverse.
      const forwardX = resolvedNormalZ;
      const forwardZ = -resolvedNormalX;
      const currentAngle = Math.atan2(forwardZ, forwardX);
      const targetDirection = "+x";
      const yawRadians = normalizeSignedRadians(currentAngle);
      const yawDegrees = yawRadians * 180 / Math.PI;
      const applied = Math.abs(yawDegrees) >= 0.5;
      const bounds = computeBakedWearBounds(frames);
      const pivot = bounds.center ?? [0, 0, 0];
      return {{
        ...basePayload,
        applied,
        status: applied ? "applied" : "already_aligned",
        targetDirection,
        yawRadians: applied ? yawRadians : 0.0,
        yawDegrees: applied ? yawDegrees : 0.0,
        horizontalNormalBefore: [resolvedNormalX, 0.0, resolvedNormalZ],
        horizontalForwardBefore: [forwardX, 0.0, forwardZ],
        horizontalNormalAfter: applied
          ? [0.0, 0.0, 1.0]
          : [resolvedNormalX, 0.0, resolvedNormalZ],
        horizontalForwardAfter: applied
          ? [1.0, 0.0, 0.0]
          : [forwardX, 0.0, forwardZ],
        pivot,
        coherence,
        ...extra,
      }};
    }}

    function sagittalAlignmentPayloadFrom3dNormal(frames, basePayload, normal, coherence, extra = {{}}) {{
      const source = new THREE.Vector3(
        Number(normal?.[0]),
        Number(normal?.[1]),
        Number(normal?.[2])
      );
      if (![source.x, source.y, source.z].every(Number.isFinite) || source.length() <= 1e-5) {{
        return {{ ...basePayload, status: "ambiguous_alignment_normal", coherence, ...extra }};
      }}
      source.normalize();
      // A plane normal has no direction: n and -n identify the same plane.
      // Resolve to the nearest antipode so alignment cannot needlessly rotate
      // an upright athlete onto their side.
      const targetSign = source.z >= 0.0 ? 1.0 : -1.0;
      const target = new THREE.Vector3(0.0, 0.0, targetSign);
      const alignment = Math.max(-1.0, Math.min(1.0, source.dot(target)));
      const rotationRadians = Math.acos(alignment);
      const levelingApplied = Math.abs(rotationRadians * 180 / Math.PI) >= 0.5;
      const facingYawRadians = targetSign < 0.0 ? Math.PI : 0.0;
      const applied = levelingApplied || facingYawRadians !== 0.0;
      const rotationAxis = new THREE.Vector3().crossVectors(source, target);
      if (rotationAxis.length() <= 1e-6) {{
        rotationAxis.set(0.0, 1.0, 0.0);
      }} else {{
        rotationAxis.normalize();
      }}
      const horizontalLength = Math.hypot(source.x, source.z);
      const horizontalNormal = horizontalLength > 1e-5
        ? [source.x / horizontalLength, 0.0, source.z / horizontalLength]
        : [0.0, 0.0, 0.0];
      const horizontalForward = [horizontalNormal[2], 0.0, -horizontalNormal[0]];
      const yawRadians = normalizeSignedRadians(Math.atan2(horizontalForward[2], horizontalForward[0]));
      const bounds = computeBakedWearBounds(frames);
      return {{
        ...basePayload,
        applied,
        status: applied ? "applied" : "already_aligned",
        targetDirection: "+x",
        resolvedTargetNormal: [target.x, target.y, target.z],
        targetNormalSign: targetSign,
        rotationSequence: [
          ...(levelingApplied ? [{{ axis: [rotationAxis.x, rotationAxis.y, rotationAxis.z], radians: rotationRadians, reason: "level_sagittal_plane" }}] : []),
          ...(facingYawRadians !== 0.0 ? [{{ axis: [0.0, 1.0, 0.0], radians: facingYawRadians, reason: "resolve_positive_x_facing" }}] : []),
        ],
        facingYawRadians,
        facingYawDegrees: facingYawRadians * 180 / Math.PI,
        rotationAxis: [rotationAxis.x, rotationAxis.y, rotationAxis.z],
        rotationRadians: applied ? rotationRadians : 0.0,
        rotationDegrees: applied ? rotationRadians * 180 / Math.PI : 0.0,
        yawRadians,
        yawDegrees: yawRadians * 180 / Math.PI,
        normalBefore: [source.x, source.y, source.z],
        normalAfter: applied ? [0.0, 0.0, 1.0] : [source.x, source.y, source.z],
        horizontalNormalBefore: horizontalNormal,
        horizontalForwardBefore: horizontalForward,
        horizontalNormalAfter: applied ? [0.0, 0.0, 1.0] : horizontalNormal,
        horizontalForwardAfter: applied ? [1.0, 0.0, 0.0] : horizontalForward,
        pivot: bounds.center ?? [0, 0, 0],
        coherence,
        ...extra,
      }};
    }}

    function medianNumber(values) {{
      const sorted = values.filter((value) => Number.isFinite(value)).sort((left, right) => left - right);
      if (sorted.length === 0) {{
        return 0.0;
      }}
      const middle = Math.floor(sorted.length / 2);
      return sorted.length % 2 === 1
        ? sorted[middle]
        : (sorted[middle - 1] + sorted[middle]) * 0.5;
    }}

    function averageSerializedPoints(points) {{
      if (!Array.isArray(points) || points.length === 0) {{
        return null;
      }}
      return [
        points.reduce((total, point) => total + Number(point[0]), 0) / points.length,
        points.reduce((total, point) => total + Number(point[1]), 0) / points.length,
        points.reduce((total, point) => total + Number(point[2]), 0) / points.length,
      ];
    }}

    function subtractSerializedPoints(left, right) {{
      return [
        Number(left[0]) - Number(right[0]),
        Number(left[1]) - Number(right[1]),
        Number(left[2]) - Number(right[2]),
      ];
    }}

    function smoothSerializedPointPath(points) {{
      if (!Array.isArray(points) || points.length < 3) {{
        return points;
      }}
      return points.map((point, index) => {{
        if (!point) {{
          return null;
        }}
        const window = [];
        for (let neighborIndex = Math.max(0, index - 2); neighborIndex < Math.min(points.length, index + 3); neighborIndex += 1) {{
          const neighbor = points[neighborIndex];
          if (neighbor) {{
            window.push(neighbor);
          }}
        }}
        return window.length > 0 ? averageSerializedPoints(window) : point;
      }});
    }}

    function principalDirection2dAlignment(samples) {{
      if (!Array.isArray(samples) || samples.length < 2) {{
        return null;
      }}
      const meanX = samples.reduce((total, sample) => total + Number(sample[0]), 0) / samples.length;
      const meanZ = samples.reduce((total, sample) => total + Number(sample[1]), 0) / samples.length;
      const centered = samples.map((sample) => [Number(sample[0]) - meanX, Number(sample[1]) - meanZ]);
      const covarianceXX = centered.reduce((total, sample) => total + sample[0] * sample[0], 0) / centered.length;
      const covarianceZZ = centered.reduce((total, sample) => total + sample[1] * sample[1], 0) / centered.length;
      const covarianceXZ = centered.reduce((total, sample) => total + sample[0] * sample[1], 0) / centered.length;
      const trace = covarianceXX + covarianceZZ;
      const determinant = covarianceXX * covarianceZZ - covarianceXZ * covarianceXZ;
      const discriminant = Math.max(0.0, trace * trace * 0.25 - determinant);
      const largestEigenvalue = trace * 0.5 + Math.sqrt(discriminant);
      let direction = [covarianceXZ, largestEigenvalue - covarianceXX];
      if (Math.abs(direction[0]) <= 1e-8 && Math.abs(direction[1]) <= 1e-8) {{
        direction = [largestEigenvalue - covarianceZZ, covarianceXZ];
      }}
      const length = Math.hypot(direction[0], direction[1]);
      if (!Number.isFinite(length) || length <= 1e-8) {{
        return null;
      }}
      return [direction[0] / length, direction[1] / length];
    }}

    function pointTrackRange2dAlignment(samples) {{
      if (!Array.isArray(samples) || samples.length < 2) {{
        return 0.0;
      }}
      const centerX = samples.reduce((total, sample) => total + Number(sample[0]), 0) / samples.length;
      const centerZ = samples.reduce((total, sample) => total + Number(sample[1]), 0) / samples.length;
      return Math.max(...samples.map((sample) => Math.hypot(Number(sample[0]) - centerX, Number(sample[1]) - centerZ))) * 2.0;
    }}

    function pointTrackRangeAlongDirection2dAlignment(samples, direction) {{
      const length = Math.hypot(Number(direction?.[0]), Number(direction?.[1]));
      if (!Array.isArray(samples) || samples.length < 2 || !Number.isFinite(length) || length <= 1e-8) {{
        return 0.0;
      }}
      const normalized = [Number(direction[0]) / length, Number(direction[1]) / length];
      const projections = samples.map((sample) => Number(sample[0]) * normalized[0] + Number(sample[1]) * normalized[1]);
      return Math.max(...projections) - Math.min(...projections);
    }}

    function movementPlaneGroupTrack(frames, jointNames, rootRelative) {{
      const rawPoints = [];
      for (const frame of frames) {{
        const points = [];
        for (const jointName of jointNames) {{
          const point = serializedJointPoint(frame, jointName);
          if (point) {{
            points.push(point);
          }}
        }}
        let averaged = averageSerializedPoints(points);
        const root = rootRelative ? serializedJointPoint(frame, "pelvis") : null;
        if (averaged && root) {{
          averaged = subtractSerializedPoints(averaged, root);
        }}
        rawPoints.push(averaged);
      }}
      return smoothSerializedPointPath(rawPoints).filter(Boolean);
    }}

    function movementPlaneJointTrack(frames, jointName, rootRelative) {{
      const rawPoints = [];
      for (const frame of frames) {{
        let point = serializedJointPoint(frame, jointName);
        const root = rootRelative ? serializedJointPoint(frame, "pelvis") : null;
        if (point && root) {{
          point = subtractSerializedPoints(point, root);
        }}
        rawPoints.push(point);
      }}
      return smoothSerializedPointPath(rawPoints).filter(Boolean);
    }}

    function estimateAlignmentSkeletonScale(frames) {{
      const lengths = [];
      const pairs = [
        ["left_shoulder", "right_shoulder"],
        ["left_hip", "right_hip"],
        ["pelvis", "neck"],
        ["pelvis", "spine3"],
        ["left_hip", "left_knee"],
        ["right_hip", "right_knee"],
        ["left_knee", "left_ankle"],
        ["right_knee", "right_ankle"],
      ];
      for (const frame of frames) {{
        for (const [firstName, secondName] of pairs) {{
          const first = serializedJointPoint(frame, firstName);
          const second = serializedJointPoint(frame, secondName);
          if (!first || !second) {{
            continue;
          }}
          const length = Math.hypot(
            Number(second[0]) - Number(first[0]),
            Number(second[1]) - Number(first[1]),
            Number(second[2]) - Number(first[2])
          );
          if (Number.isFinite(length) && length > 1e-5) {{
            lengths.push(length);
          }}
        }}
      }}
      return Math.max(0.25, medianNumber(lengths) * 4.0 || 1.0);
    }}

    function scoreMovementPlaneTrack(points, label, priority, scale) {{
      if (!Array.isArray(points) || points.length < 4) {{
        return null;
      }}
      const horizontalSamples = points.map((point) => [Number(point[0]), Number(point[2])]);
      const direction = principalDirection2dAlignment(horizontalSamples);
      if (!direction) {{
        return null;
      }}
      const horizontalRange = pointTrackRange2dAlignment(horizontalSamples);
      if (!Number.isFinite(horizontalRange) || horizontalRange <= 1e-6) {{
        return null;
      }}
      const rangeRatio = horizontalRange / Math.max(Number(scale) || 1.0, 1e-6);
      if (rangeRatio < movementPlaneAlignmentMinRangeRatio) {{
        return null;
      }}
      const axisRange = pointTrackRangeAlongDirection2dAlignment(horizontalSamples, direction);
      const coherence = axisRange / Math.max(horizontalRange, 1e-6);
      if (coherence < movementPlaneAlignmentMinCoherence) {{
        return null;
      }}
      const confidence = Math.min(1.0, (rangeRatio / 0.16) * 0.55 + coherence * 0.45);
      return {{
        label,
        sampleCount: points.length,
        direction,
        horizontalRange,
        rangeRatio,
        coherence: Math.min(1.0, coherence),
        confidence,
        score: horizontalRange * coherence * Math.max(0.0, Number(priority) || 0.0),
      }};
    }}

    function estimateMovementPlaneSagittalAlignment(frames) {{
      const scale = estimateAlignmentSkeletonScale(frames);
      const candidates = [];
      for (const [label, jointNames, rootRelative, priority] of movementPlaneAlignmentGroups) {{
        const candidate = scoreMovementPlaneTrack(
          movementPlaneGroupTrack(frames, jointNames, rootRelative),
          label,
          priority,
          scale
        );
        if (candidate) {{
          candidates.push(candidate);
        }}
      }}
      for (const [jointName, rootRelative, priority] of movementPlaneAlignmentJoints) {{
        const candidate = scoreMovementPlaneTrack(
          movementPlaneJointTrack(frames, jointName, rootRelative),
          jointName,
          priority,
          scale
        );
        if (candidate) {{
          candidates.push(candidate);
        }}
      }}
      candidates.sort((left, right) => right.score - left.score);
      const best = candidates[0];
      if (!best || best.confidence < movementPlaneAlignmentMinConfidence) {{
        return null;
      }}
      const directionX = Number(best.direction[0]);
      const directionZ = Number(best.direction[1]);
      const directionLength = Math.hypot(directionX, directionZ);
      if (!Number.isFinite(directionLength) || directionLength <= 1e-5) {{
        return null;
      }}
      const basePayload = previewSagittalPlaneAlignmentBasePayload(
        best.sampleCount,
        "dominant_movement_plane",
        "not_enough_movement_plane_evidence"
      );
      return sagittalAlignmentPayloadFromNormal(
        frames,
        basePayload,
        directionX / directionLength,
        directionZ / directionLength,
        best.coherence,
        {{
          alignmentAxisSource: "dominant_movement_direction",
          movementPlaneConfidence: best.confidence,
          movementPlaneTrack: best.label,
          movementPlaneRangeRatio: best.rangeRatio,
          movementPlaneHorizontalRange: best.horizontalRange,
          movementPlaneDirection: [directionX / directionLength, 0.0, directionZ / directionLength],
          fallbackNormalSource: "robust_torso_bilateral_axis",
        }}
      );
    }}

    function estimatePreviewSagittalPlaneAlignment(currentFixedRoot = fixedRoot) {{
      const frames = playbackState.boundsFrames ?? playbackState.frames ?? [];
      const alignmentFrames = [];
      const previousActiveFrame = activeRenderFrame;
      const previousSuppressPreviewSagittalPlaneAlignment = suppressPreviewSagittalPlaneAlignment;
      const previousSuppressManualModelRotation = suppressManualModelRotation;
      suppressPreviewSagittalPlaneAlignment = true;
      suppressManualModelRotation = true;
      try {{
        for (const frame of frames) {{
          activeRenderFrame = frame;
          const frameTranslation = currentFixedRoot ? getFrameTranslation(frame, currentFixedRoot) : [0, 0, 0];
          const transformedJoints = {{}};
          for (const jointName of payload.jointNames) {{
            const point = frame?.joints?.[jointName];
            if (!Array.isArray(point) || point.length < 3) {{
              continue;
            }}
            const worldPoint = toBaseWorldPoint(point, frameTranslation, false, jointName, currentFixedRoot);
            transformedJoints[jointName] = [worldPoint.x, worldPoint.y, worldPoint.z];
          }}
          if (Object.keys(transformedJoints).length > 0) {{
            alignmentFrames.push({{ joints: transformedJoints }});
          }}
        }}
      }} finally {{
        suppressPreviewSagittalPlaneAlignment = previousSuppressPreviewSagittalPlaneAlignment;
        suppressManualModelRotation = previousSuppressManualModelRotation;
        activeRenderFrame = previousActiveFrame;
      }}

      const estimate = estimateRobustTorsoBilateralNormal(alignmentFrames);
      const basePayload = previewSagittalPlaneAlignmentBasePayload(
        estimate.frameNormals.length,
        "robust_torso_bilateral_axis",
        "not_enough_torso_bilateral_evidence"
      );
      if (!estimate.normal) {{
        return basePayload;
      }}

      // Alignment only chooses the horizontal facing direction. A vertical
      // component in the bilateral axis is anatomical pose evidence, not a
      // camera roll correction; rotating it away tilts asymmetric exercises.
      return sagittalAlignmentPayloadFromNormal(
        alignmentFrames,
        basePayload,
        Number(estimate.normal[0]),
        Number(estimate.normal[2]),
        estimate.coherence,
        {{
          normalBefore: estimate.normal,
          verticalNormalComponentIgnored: Number(estimate.normal[1]),
          estimator: "component_median_of_per_frame_3d_torso_axes",
          pairSampleCount: estimate.pairSampleCount,
          torsoPairs: sagittalPlaneAlignmentPairs.map(([leftName, rightName]) => [leftName, rightName]),
        }}
      );
    }}

    function getPreviewSagittalPlaneAlignment(currentFixedRoot = fixedRoot) {{
      if (manualModelRotationOverridesAutoOrientation()) {{
        return manualModelRotationSkippedAlignmentPayload(playbackState.boundsFrames?.length ?? 0);
      }}
      const key = buildSceneBoundsCacheKey(currentFixedRoot);
      if (previewSagittalPlaneAlignmentKey !== key || previewSagittalPlaneAlignment == null) {{
        previewSagittalPlaneAlignment = estimatePreviewSagittalPlaneAlignment(currentFixedRoot);
        previewSagittalPlaneAlignmentKey = key;
      }}
      return previewSagittalPlaneAlignment;
    }}

    function applyPreviewSagittalPlaneAlignment(point, currentFixedRoot = fixedRoot) {{
      const alignment = getPreviewSagittalPlaneAlignment(currentFixedRoot);
      if (!alignment?.applied) {{
        return point;
      }}
      const pivot = Array.isArray(alignment.pivot) && alignment.pivot.length >= 3
        ? alignment.pivot
        : [0.0, 0.0, 0.0];
      const rotationSequence = Array.isArray(alignment.rotationSequence)
        ? alignment.rotationSequence
        : [{{ axis: alignment.rotationAxis ?? [0.0, 1.0, 0.0], radians: alignment.rotationRadians ?? alignment.yawRadians }}];
      point.sub(new THREE.Vector3(...pivot.map(Number)));
      for (const rotation of rotationSequence) {{
        const axisValues = Array.isArray(rotation?.axis) && rotation.axis.length >= 3
          ? rotation.axis.map(Number)
          : [0.0, 1.0, 0.0];
        const angle = Number(rotation?.radians ?? 0.0);
        const axis = new THREE.Vector3(...axisValues);
        if (axis.lengthSq() > 1e-12 && Number.isFinite(angle) && Math.abs(angle) > 1e-12) {{
          point.applyAxisAngle(axis.normalize(), angle);
        }}
      }}
      point.add(new THREE.Vector3(...pivot.map(Number)));
      return point;
    }}

    function toBaseWorldPoint(point, frameTranslation, applySceneOriginOffset = true, jointName = null, currentFixedRoot = fixedRoot) {{
      if (renderingBakedWearPayload) {{
        return new THREE.Vector3(Number(point[0]), Number(point[1]), Number(point[2]));
      }}
      const lockedPositions = computeLockedJointPositions(activeRenderFrame, frameTranslation);
      const lockedPosition = typeof jointName === "string" && lockedPositions.has(jointName)
        ? lockedPositions.get(jointName)
        : null;
      const transformedPoint = lockedPosition
        ? lockedPosition.clone()
        : toUncorrectedWorldPoint(point, frameTranslation);
      const verticalCorrection = lockedPosition
        ? null
        : verticalMovementCorrectionForFrame(activeRenderFrame, frameTranslation, jointName);
      if (verticalCorrection) {{
        transformedPoint.sub(verticalCorrection);
      }}
      if (!manualModelRotationOverridesAutoOrientation() && !suppressPreviewSagittalPlaneAlignment) {{
        applyPreviewSagittalPlaneAlignment(transformedPoint, currentFixedRoot);
      }}
      applyManualModelRotation(transformedPoint, activeRenderFrame, frameTranslation, currentFixedRoot);
      if (applySceneOriginOffset && !suppressSceneOriginOffset) {{
        transformedPoint.sub(sceneOriginOffset);
      }}
      return transformedPoint;
    }}

    function toWorldPoint(point, frameTranslation, currentFixedRoot = fixedRoot, applySceneOriginOffset = true, jointName = null) {{
      return toBaseWorldPoint(point, frameTranslation, applySceneOriginOffset, jointName, currentFixedRoot);
    }}

    function computeBakedWearBounds(frames) {{
      let minX = Number.POSITIVE_INFINITY;
      let maxX = Number.NEGATIVE_INFINITY;
      let minY = Number.POSITIVE_INFINITY;
      let maxY = Number.NEGATIVE_INFINITY;
      let minZ = Number.POSITIVE_INFINITY;
      let maxZ = Number.NEGATIVE_INFINITY;
      for (const frame of frames) {{
        for (const point of Object.values(frame.joints ?? {{}})) {{
          if (!Array.isArray(point) || point.length < 3) {{
            continue;
          }}
          minX = Math.min(minX, point[0]);
          maxX = Math.max(maxX, point[0]);
          minY = Math.min(minY, point[1]);
          maxY = Math.max(maxY, point[1]);
          minZ = Math.min(minZ, point[2]);
          maxZ = Math.max(maxZ, point[2]);
        }}
      }}
      if (!Number.isFinite(minX) || !Number.isFinite(maxX)) {{
        minX = -0.5;
        maxX = 0.5;
        minY = -0.5;
        maxY = 0.5;
        minZ = -0.5;
        maxZ = 0.5;
      }}
      return {{
        minX,
        maxX,
        minY,
        maxY,
        minZ,
        maxZ,
        center: [
          (minX + maxX) * 0.5,
          (minY + maxY) * 0.5,
          (minZ + maxZ) * 0.5,
        ],
        size: [
          maxX - minX,
          maxY - minY,
          maxZ - minZ,
        ],
      }};
    }}

    function stableWearReviewBounds(exportPayload, frames) {{
      const points = bakedMeshFitPoints(frames);
      const fallback = computeBakedWearBounds([{{joints: Object.fromEntries(
        points.map((point, index) => [index, [point.x, point.y, point.z]])
      )}}]);
      const exported = fallback; // Joint corrections can invalidate saved bounds.
      const finiteOrFallback = (name) => {{
        const value = Number(exported[name]);
        return Number.isFinite(value) ? value : Number(fallback[name]);
      }};
      const minX = finiteOrFallback("minX");
      const maxX = finiteOrFallback("maxX");
      const minY = finiteOrFallback("minY");
      const maxY = finiteOrFallback("maxY");
      const minZ = finiteOrFallback("minZ");
      const maxZ = finiteOrFallback("maxZ");
      const height = Math.max(0.001, maxY - minY);
      const width = Math.max(0.001, maxX - minX);
      const depth = Math.max(0.001, maxZ - minZ);
      const horizontalPadding = Math.max(width, depth) * 0.28;
      const groundContactMode = String(
        exportPayload?.groundContactMode ?? "unknown"
      ).trim().toLowerCase();
      const bottomPadding = groundContactMode === "none"
        ? {UNIFORM_CAPSULE_RADIUS} + height * 0.08
        : height * 0.04;
      const topPadding = height * 0.20;
      const stable = {{
        minX: minX - horizontalPadding,
        maxX: maxX + horizontalPadding,
        minY: minY - bottomPadding,
        maxY: maxY + topPadding,
        minZ: minZ - horizontalPadding,
        maxZ: maxZ + horizontalPadding,
        sourceBounds: {{ minX, maxX, minY, maxY, minZ, maxZ }},
      }};
      stable.center = new THREE.Vector3(
        (minX + maxX) * 0.5,
        (minY + maxY) * 0.5,
        (minZ + maxZ) * 0.5
      );
      const halfWidth = Math.max(0.001, (stable.maxX - stable.minX) * 0.5);
      const halfHeight = Math.max(0.001, (stable.maxY - stable.minY) * 0.5);
      const halfDepth = Math.max(0.001, (stable.maxZ - stable.minZ) * 0.5);
      stable.radius = Math.max(
        0.001,
        Math.sqrt(halfWidth ** 2 + halfHeight ** 2 + halfDepth ** 2)
      );
      return stable;
    }}

    function sanitizedPlaybackSpeed(value) {{
      const parsed = Number(value);
      if (!Number.isFinite(parsed)) {{
        return 1.0;
      }}
      return Math.max(0.5, Math.min(1.5, parsed));
    }}

    function normalizeBakedWearSkeletonCoordinates(frames, removeSceneInversion) {{
      const normalizedHeadFootOrder = frames.flatMap((frame) => {{
        const joints = frame.joints ?? {{}};
        const head = joints.head;
        const pelvis = joints.pelvis;
        const neck = joints.neck ?? joints.spine3 ?? head;
        if (Array.isArray(pelvis) && Array.isArray(neck)) {{
          const torso = neck.map((value, axis) => Number(value) - Number(pelvis[axis]));
          const torsoLength = Math.hypot(...torso);
          if (torsoLength > 1e-8 && Math.abs(torso[1]) / torsoLength < 0.55) return [];
        }}
        const feet = [joints.left_foot, joints.right_foot].filter(
          (point) => Array.isArray(point) && point.length >= 3
        );
        if (!Array.isArray(head) || head.length < 3 || feet.length === 0) return [];
        const ys = Object.values(joints)
          .filter((point) => Array.isArray(point) && point.length >= 3)
          .map((point) => Number(point[1]))
          .filter(Number.isFinite);
        if (ys.length === 0) return [];
        const height = Math.max(...ys) - Math.min(...ys);
        if (!(height > 1e-6)) return [];
        const feetY = feet.reduce((sum, point) => sum + Number(point[1]), 0) / feet.length;
        return [(Number(head[1]) - feetY) / height];
      }}).sort((a, b) => a - b);
      const medianOrder = normalizedHeadFootOrder.length === 0
        ? 0
        : normalizedHeadFootOrder[Math.floor(normalizedHeadFootOrder.length / 2)];
      const anatomyRequiresCorrection = medianOrder < -0.25;
      if (!removeSceneInversion && !anatomyRequiresCorrection) {{
        return {{
          frames,
          metadata: {{
            canonicalWorldUp: true,
            sceneInversionRemoved: false,
            transform: "none",
          }},
        }};
      }}
      const normalizeJointMap = (points) => {{
        const joints = {{}};
        for (const [jointName, point] of Object.entries(points ?? {{}})) {{
          if (!Array.isArray(point) || point.length < 3) {{
            continue;
          }}
          joints[jointName] = [point[0], -point[1], -point[2]];
        }}
        return joints;
      }};
      const normalizedFrames = frames.map((frame) => {{
        const joints = normalizeJointMap(frame.joints);
        const boneSides = {{}};
        for (const [boneKey, side] of Object.entries(frame.boneSides ?? {{}})) {{
          if (Array.isArray(side) && side.length >= 3) {{
            boneSides[boneKey] = [side[0], -side[1], -side[2]];
          }}
        }}
        const shoeOrientation = {{}};
        for (const [footSide, orientation] of Object.entries(frame.shoeOrientation ?? {{}})) {{
          if (Array.isArray(orientation?.forward) && orientation.forward.length >= 3
            && Array.isArray(orientation?.side) && orientation.side.length >= 3) {{
            shoeOrientation[footSide] = {{
              forward: [orientation.forward[0], -orientation.forward[1], -orientation.forward[2]],
              side: [orientation.side[0], -orientation.side[1], -orientation.side[2]],
            }};
          }}
        }}
        return {{
          ...frame,
          joints,
          ...(frame.sourceJoints ? {{
            sourceJoints: normalizeJointMap(frame.sourceJoints),
          }} : {{}}),
          ...(frame.cameraPlacementReferenceJoints ? {{
            cameraPlacementReferenceJoints: normalizeJointMap(frame.cameraPlacementReferenceJoints),
          }} : {{}}),
          boneSides,
          shoeOrientation,
        }};
      }});
      return {{
        frames: normalizedFrames,
        metadata: {{
          canonicalWorldUp: true,
          sceneInversionRemoved: true,
          transform: "rotate_x_pi",
          reason: anatomyRequiresCorrection && !removeSceneInversion
            ? "corrected_anatomically_inverted_wear_coordinates"
            : "removed_display_scene_inversion_from_wear_coordinates",
        }},
      }};
    }}

    const sagittalPlaneAlignmentPairs = [
      ["left_shoulder", "right_shoulder", 2.0],
      ["left_collar", "right_collar", 1.5],
      ["left_hip", "right_hip", 1.8],
    ];

    const movementPlaneAlignmentMinRangeRatio = 0.035;
    const movementPlaneAlignmentMinCoherence = 0.55;
    const movementPlaneAlignmentMinConfidence = 0.58;
    const movementPlaneAlignmentGroups = [
      ["shoulder_center", ["left_shoulder", "right_shoulder", "left_collar", "right_collar", "neck", "spine3"], false, 1.35],
      ["torso", ["pelvis", "spine1", "spine2", "spine3", "neck", "left_hip", "right_hip", "left_shoulder", "right_shoulder"], false, 1.25],
      ["hip_center", ["pelvis", "left_hip", "right_hip"], false, 1.10],
      ["upper_body_relative", ["left_shoulder", "right_shoulder", "left_collar", "right_collar", "neck", "spine3"], true, 1.05],
      ["left_arm_relative", ["left_shoulder", "left_elbow", "left_wrist", "left_hand"], true, 0.95],
      ["right_arm_relative", ["right_shoulder", "right_elbow", "right_wrist", "right_hand"], true, 0.95],
      ["left_leg_relative", ["left_hip", "left_knee", "left_ankle", "left_foot"], true, 0.92],
      ["right_leg_relative", ["right_hip", "right_knee", "right_ankle", "right_foot"], true, 0.92],
      ["hand_center_relative", ["left_hand", "right_hand", "left_wrist", "right_wrist"], true, 0.86],
      ["foot_center_relative", ["left_foot", "right_foot", "left_ankle", "right_ankle"], true, 0.80],
    ];
    const movementPlaneAlignmentJoints = [
      ["left_shoulder", true, 0.90],
      ["right_shoulder", true, 0.90],
      ["left_elbow", true, 0.86],
      ["right_elbow", true, 0.86],
      ["left_wrist", true, 0.82],
      ["right_wrist", true, 0.82],
      ["left_hand", true, 0.82],
      ["right_hand", true, 0.82],
      ["left_knee", true, 0.84],
      ["right_knee", true, 0.84],
      ["left_ankle", true, 0.78],
      ["right_ankle", true, 0.78],
      ["left_foot", true, 0.76],
      ["right_foot", true, 0.76],
    ];

    function normalizeSignedRadians(angle) {{
      let normalized = Number(angle) || 0;
      while (normalized <= -Math.PI) {{
        normalized += Math.PI * 2;
      }}
      while (normalized > Math.PI) {{
        normalized -= Math.PI * 2;
      }}
      return normalized;
    }}

    function serializedJointPoint(frame, jointName) {{
      const point = frame?.joints?.[jointName];
      return Array.isArray(point) && point.length >= 3 ? point : null;
    }}

    function estimateRobustTorsoBilateralNormal(frames) {{
      const frameNormals = [];
      let pairSampleCount = 0;

      for (const frame of frames) {{
        let frameX = 0.0;
        let frameY = 0.0;
        let frameZ = 0.0;
        let frameWeight = 0.0;
        for (const [leftName, rightName, pairWeight] of sagittalPlaneAlignmentPairs) {{
          const left = serializedJointPoint(frame, leftName);
          const right = serializedJointPoint(frame, rightName);
          if (!left || !right) {{
            continue;
          }}
          const dx = Number(right[0]) - Number(left[0]);
          const dy = Number(right[1]) - Number(left[1]);
          const dz = Number(right[2]) - Number(left[2]);
          const length = Math.hypot(dx, dy, dz);
          if (!Number.isFinite(length) || length <= 1e-5) {{
            continue;
          }}
          const weight = Number(pairWeight);
          frameX += dx / length * weight;
          frameY += dy / length * weight;
          frameZ += dz / length * weight;
          frameWeight += weight;
          pairSampleCount += 1;
        }}
        const frameLength = Math.hypot(frameX, frameY, frameZ);
        if (frameWeight > 0.0 && Number.isFinite(frameLength) && frameLength > 1e-5) {{
          frameNormals.push([frameX / frameLength, frameY / frameLength, frameZ / frameLength]);
        }}
      }}

      if (frameNormals.length === 0) {{
        return {{ frameNormals, pairSampleCount, normal: null, coherence: 0.0 }};
      }}

      const robust = new THREE.Vector3(
        medianNumber(frameNormals.map((normal) => normal[0])),
        medianNumber(frameNormals.map((normal) => normal[1])),
        medianNumber(frameNormals.map((normal) => normal[2]))
      ).normalize();
      const coherence = Math.max(0.0, Math.min(
        1.0,
        frameNormals.reduce(
          (total, normal) => total + robust.x * normal[0] + robust.y * normal[1] + robust.z * normal[2],
          0.0
        ) / frameNormals.length
      ));
      return {{
        frameNormals,
        pairSampleCount,
        normal: [robust.x, robust.y, robust.z],
        coherence,
      }};
    }}

    function estimateBakedSagittalPlaneAlignment(frames) {{
      const estimate = estimateRobustTorsoBilateralNormal(frames);
      const basePayload = previewSagittalPlaneAlignmentBasePayload(
        estimate.frameNormals.length,
        "robust_torso_bilateral_axis",
        "not_enough_torso_bilateral_evidence"
      );
      if (!estimate.normal) {{
        return basePayload;
      }}

      return sagittalAlignmentPayloadFromNormal(
        frames,
        basePayload,
        Number(estimate.normal[0]),
        Number(estimate.normal[2]),
        estimate.coherence,
        {{
          normalBefore: estimate.normal,
          verticalNormalComponentIgnored: Number(estimate.normal[1]),
          estimator: "component_median_of_per_frame_3d_torso_axes",
          pairSampleCount: estimate.pairSampleCount,
          torsoPairs: sagittalPlaneAlignmentPairs.map(([leftName, rightName]) => [leftName, rightName]),
        }}
      );
    }}

    function rotateBakedWearFramesToSagittalPlane(frames, alignment) {{
      if (!alignment?.applied) {{
        return frames;
      }}
      const axis = Array.isArray(alignment.rotationAxis) && alignment.rotationAxis.length >= 3
        ? new THREE.Vector3(...alignment.rotationAxis.map(Number)).normalize()
        : new THREE.Vector3(0.0, 1.0, 0.0);
      const angle = Number(alignment.rotationRadians ?? alignment.yawRadians) || 0.0;
      const pivot = Array.isArray(alignment.pivot) && alignment.pivot.length >= 3
        ? alignment.pivot
        : [0.0, 0.0, 0.0];
      const pivotVector = new THREE.Vector3(...pivot.map(Number));
      const rotationSequence = Array.isArray(alignment.rotationSequence)
        ? alignment.rotationSequence
        : [{{ axis: [axis.x, axis.y, axis.z], radians: angle }}];
      const rotateJointMap = (points) => {{
        const joints = {{}};
        for (const [jointName, point] of Object.entries(points ?? {{}})) {{
          if (!Array.isArray(point) || point.length < 3) {{
            continue;
          }}
          const rotated = new THREE.Vector3(...point.map(Number)).sub(pivotVector);
          for (const step of rotationSequence) {{
            const axis = Array.isArray(step?.axis) && step.axis.length >= 3
              ? new THREE.Vector3(...step.axis.map(Number)).normalize()
              : new THREE.Vector3(0.0, 1.0, 0.0);
            rotated.applyAxisAngle(axis, Number(step?.radians) || 0.0);
          }}
          rotated.add(pivotVector);
          joints[jointName] = [rotated.x, rotated.y, rotated.z];
        }}
        return joints;
      }};
      return frames.map((frame) => {{
        const joints = rotateJointMap(frame.joints);
        const boneSides = {{}};
        for (const [boneKey, side] of Object.entries(frame.boneSides ?? {{}})) {{
          if (!Array.isArray(side) || side.length < 3) {{
            continue;
          }}
          const rotated = new THREE.Vector3(...side.map(Number));
          for (const step of rotationSequence) {{
            const axis = Array.isArray(step?.axis) && step.axis.length >= 3
              ? new THREE.Vector3(...step.axis.map(Number)).normalize()
              : new THREE.Vector3(0.0, 1.0, 0.0);
            rotated.applyAxisAngle(axis, Number(step?.radians) || 0.0);
          }}
          boneSides[boneKey] = [rotated.x, rotated.y, rotated.z];
        }}
        const shoeOrientation = {{}};
        for (const [footSide, orientation] of Object.entries(frame.shoeOrientation ?? {{}})) {{
          if (!Array.isArray(orientation?.forward) || orientation.forward.length < 3
            || !Array.isArray(orientation?.side) || orientation.side.length < 3) continue;
          const rotateAxis = (axis) => {{
            const rotated = new THREE.Vector3(...axis.map(Number));
            for (const step of rotationSequence) {{
              const rotationAxis = Array.isArray(step?.axis) && step.axis.length >= 3
                ? new THREE.Vector3(...step.axis.map(Number)).normalize()
                : new THREE.Vector3(0.0, 1.0, 0.0);
              rotated.applyAxisAngle(rotationAxis, Number(step?.radians) || 0.0);
            }}
            return [rotated.x, rotated.y, rotated.z];
          }};
          shoeOrientation[footSide] = {{
            forward: rotateAxis(orientation.forward),
            side: rotateAxis(orientation.side),
          }};
        }}
        return {{
          ...frame,
          joints,
          ...(frame.sourceJoints ? {{
            sourceJoints: rotateJointMap(frame.sourceJoints),
          }} : {{}}),
          ...(frame.cameraPlacementReferenceJoints ? {{
            cameraPlacementReferenceJoints: rotateJointMap(frame.cameraPlacementReferenceJoints),
          }} : {{}}),
          boneSides,
          shoeOrientation,
        }};
      }});
    }}

    function normalizeViewYawDegrees(value) {{
      const degrees = Number(value) || 0.0;
      return ((degrees + 180.0) % 360.0 + 360.0) % 360.0 - 180.0;
    }}

    function alignBakedSagittalPlaneToGridAxis(frames) {{
      const alignment = estimateBakedSagittalPlaneAlignment(frames);
      if (manualModelRotationOverridesAutoOrientation()) {{
        return {{
          frames,
          alignment: {{
            ...alignment,
            applied: false,
            status: "skipped_manual_model_rotation",
            skippedReason: "manual_model_rotation_is_orientation_override",
            suggestedRotationAxis: alignment?.rotationAxis ?? null,
            suggestedRotationRadians: Number(alignment?.rotationRadians) || 0.0,
            suggestedRotationDegrees: Number(alignment?.rotationDegrees) || 0.0,
            suggestedYawRadians: Number(alignment?.yawRadians) || 0.0,
            suggestedYawDegrees: Number(alignment?.yawDegrees) || 0.0,
            rotationAxis: [0.0, 1.0, 0.0],
            rotationRadians: 0.0,
            rotationDegrees: 0.0,
            yawRadians: 0.0,
            yawDegrees: 0.0,
            horizontalNormalAfter: alignment?.horizontalNormalBefore ?? alignment?.horizontalNormalAfter,
            manualModelRotationDegrees: manualModelRotationPayload(),
          }},
        }};
      }}
      return {{
        frames: rotateBakedWearFramesToSagittalPlane(frames, alignment),
        alignment,
      }};
    }}

    function buildBakedWearSkeletonPayload() {{
      // Export the raw geometry: the placement-reference arrays must remain
      // an exact rigid map of the retained source (the rigidity gate checks
      // them at 1e-5), and validators judge the payload itself. The visual
      // smoothing stays in the display path only.
      const activeFrames = playbackState.rawFrames ?? playbackState.frames ?? [];
      const lockYDrift = Boolean(lockYRootInput.checked);
      const exportPlaybackSpeed = sanitizedPlaybackSpeed(speed);
      const exportFps = Math.max(1, Number(payload.fps) * exportPlaybackSpeed);
      const exportCameraYawDegrees = yaw * 180 / Math.PI;
      const exportCameraPitchDegrees = pitch * 180 / Math.PI;
      const selectedPreviewSettings = {{
        fixedRoot,
        autoWorldAlignment: autoWorldAlignmentEnabled,
        lockYDrift,
        lockPlantedFeet,
        lockPlantedHands,
        sourceFootSupportEvidence: rebaseSourceFootSupportEvidence(
          currentLoop?.startFrame ?? 0,
          currentLoop?.endFrame ?? Math.max(0, payload.frames.length - 1),
          payload.frames.length,
          sourceFootSupportEvidence
        ),
        motionSpaceSupportEvidence: activeSourceFootSupportEvidence,
        sceneInverted,
        manualModelRotationDegrees: manualModelRotationPayload(),
        manualModelRotationAxisSemantics: manualModelRotationAxisSemanticsPayload(),
        cameraYawDegrees: exportCameraYawDegrees,
        cameraPitchDegrees: exportCameraPitchDegrees,
        playbackSpeed: exportPlaybackSpeed,
      }};
      getCachedSceneBounds(fixedRoot);
      const previewSagittalPlaneAlignmentForExport = getPreviewSagittalPlaneAlignment(selectedPreviewSettings.fixedRoot);
      const firstSourceTime = activeFrames.length > 0 ? activeFrames[0].timeSec : 0;
      let frames = activeFrames.map((frame, index) => {{
        activeRenderFrame = frame;
        const translation = getFrameBakeTranslation(frame, lockYDrift);
        const syntheticLoopBridge = Boolean(frame.syntheticLoopBridge);
        const localPayloadFrameIndex = Number.isInteger(frame.frameIndex) ? frame.frameIndex : index;
        const sourceFrameIndex = Number.isInteger(frame.sourceFrameIndex) && !syntheticLoopBridge
          ? frame.sourceFrameIndex
          : null;
        const inferenceFrameIndex = Number.isInteger(frame.inferenceFrameIndex) && !syntheticLoopBridge
          ? frame.inferenceFrameIndex
          : null;
        const sourcePayloadFrame = !syntheticLoopBridge && Array.isArray(payload.frames)
          ? payload.frames[localPayloadFrameIndex]
          : null;
        const joints = {{}};
        const cameraPlacementReferenceJoints = {{}};
        const sourceJoints = {{}};
        const rawSourceJoints = syntheticLoopBridge
          ? null
          : (sourcePayloadFrame?.sourceJoints ?? frame.sourceJoints) ?? null;
        for (const jointName of payload.jointNames) {{
          const point = frame.joints[jointName];
          if (!Array.isArray(point) || point.length < 3) {{
            continue;
          }}
          const transformed = toBaseWorldPoint(point, translation, true, jointName, selectedPreviewSettings.fixedRoot);
          joints[jointName] = [transformed.x, transformed.y, transformed.z];
          // Preserve rigid camera placement before joint-specific contact IK.
          const reference = toBaseWorldPoint(point, translation, true, null, selectedPreviewSettings.fixedRoot);
          cameraPlacementReferenceJoints[jointName] = [reference.x, reference.y, reference.z];
          // Map the pre-IK articulation target through the SAME world
          // placement: sourceJoints must share the exact frame (rotation
          // AND translation) of the placement reference, or the retained-
          // camera restoration applies the wrong constant origin.
          const sourcePoint = rawSourceJoints?.[jointName];
          if (Array.isArray(sourcePoint) && sourcePoint.length >= 3) {{
            const sourceReference = toBaseWorldPoint(sourcePoint, translation, true, null, selectedPreviewSettings.fixedRoot);
            sourceJoints[jointName] = [sourceReference.x, sourceReference.y, sourceReference.z];
          }}
        }}
        const placementOrigin = toBaseWorldPoint(
          [0.0, 0.0, 0.0], translation, false, null, selectedPreviewSettings.fixedRoot
        );
        const transformShoeDirection = (axis) => {{
          const values = Array.isArray(axis) ? axis.map(Number) : [];
          if (values.length < 3 || !values.slice(0, 3).every(Number.isFinite)) return null;
          // Difference two points through the same placement to retain only
          // its rotation. Translations and root offsets must not affect axes.
          const endpoint = toBaseWorldPoint(
            values, translation, false, null, selectedPreviewSettings.fixedRoot
          );
          const direction = endpoint.sub(placementOrigin).normalize();
          return direction.lengthSq() > 1e-12 ? direction : null;
        }};
        const boneSides = {{}};
        const boneSideProvenance = {{}};
        const nativeSideProvenance = "gvhmr_ankle_global_smpl_rotation";
        const carriedKeys = new Set([
          ...Object.keys(frame.boneSides ?? {{}}),
          ...Object.keys(sourcePayloadFrame?.boneSides ?? {{}}),
        ]);
        for (const boneKey of carriedKeys) {{
          // Keep each axis paired with the provenance from the same frame.
          // The raw payload fallback is valid only for the exact indexed time.
          let axisSource = null;
          let side = null;
          let provenance = null;
          if (frame.boneSideProvenance?.[boneKey] === nativeSideProvenance
              && Array.isArray(frame.boneSides?.[boneKey])) {{
            axisSource = frame;
            side = frame.boneSides[boneKey];
            provenance = frame.boneSideProvenance[boneKey];
          }} else if (sourcePayloadFrame?.boneSideProvenance?.[boneKey] === nativeSideProvenance
              && Array.isArray(sourcePayloadFrame.boneSides?.[boneKey])
              && Number.isFinite(Number(frame.timeSec))
              && Number.isFinite(Number(sourcePayloadFrame.timeSec))
              && Math.abs(Number(frame.timeSec) - Number(sourcePayloadFrame.timeSec)) <= 1e-6) {{
            axisSource = sourcePayloadFrame;
            side = sourcePayloadFrame.boneSides[boneKey];
            provenance = sourcePayloadFrame.boneSideProvenance[boneKey];
          }}
          if (provenance !== nativeSideProvenance) continue;
          const [startJoint, endJoint] = boneKey.split("->", 2);
          const oldStart = axisSource?.joints?.[startJoint];
          const oldEnd = axisSource?.joints?.[endJoint];
          if (!Array.isArray(side) || side.length < 3
              || !side.slice(0, 3).map(Number).every(Number.isFinite)
              || !startJoint || !endJoint || !Array.isArray(oldStart) || !Array.isArray(oldEnd)
              || !Array.isArray(joints[startJoint]) || !Array.isArray(joints[endJoint])) {{
            throw new Error(`Qualified native bone side is incomplete: ${{boneKey}}`);
          }}
          const oldForward = transformShoeDirection(
            new THREE.Vector3(...oldEnd).sub(new THREE.Vector3(...oldStart)).toArray()
          );
          const newForward = new THREE.Vector3(...joints[endJoint])
            .sub(new THREE.Vector3(...joints[startJoint]));
          const worldSide = transformShoeDirection(side);
          if (!oldForward || newForward.lengthSq() <= 1e-12 || !worldSide) {{
            throw new Error(`Qualified native bone side cannot be transported: ${{boneKey}}`);
          }}
          newForward.normalize();
          worldSide.applyQuaternion(new THREE.Quaternion().setFromUnitVectors(oldForward, newForward));
          worldSide.addScaledVector(newForward, -worldSide.dot(newForward));
          if (worldSide.lengthSq() <= 1e-12) {{
            throw new Error(`Qualified native bone side became collinear: ${{boneKey}}`);
          }}
          boneSides[boneKey] = worldSide.normalize().toArray();
          boneSideProvenance[boneKey] = provenance;
        }}
        for (const spec of smplPoseSource?.twistSpecs ?? []) {{
          const boneKey = `${{spec.start}}->${{spec.end}}`;
          if (boneSideProvenance[boneKey]) continue;
          const side = smplBoneCrossSectionReference(
            frame,
            spec.start,
            spec.end,
            translation
          );
          if (side) {{
            boneSides[boneKey] = [side.x, side.y, side.z];
          }}
        }}
        const shoeOrientation = {{}};
        for (const [footSide, orientation] of Object.entries(frame.shoeOrientation ?? {{}})) {{
          const forward = transformShoeDirection(orientation?.forward);
          const side = transformShoeDirection(orientation?.side);
          if (!forward || !side) continue;
          side.addScaledVector(forward, -side.dot(forward));
          if (side.lengthSq() <= 1e-12) continue;
          side.normalize();
          shoeOrientation[footSide] = {{ forward: forward.toArray(), side: side.toArray() }};
        }}
        for (const [boneKey, provenance] of Object.entries(boneSideProvenance)) {{
          if (provenance !== nativeSideProvenance) continue;
          const [ankleName, footName] = boneKey.split("->", 2);
          const footSide = ankleName?.replace(/_ankle$/, "");
          if (!['left', 'right'].includes(footSide) || footName !== `${{footSide}}_foot`) continue;
          const forward = new THREE.Vector3(...joints[`${{footSide}}_foot`])
            .sub(new THREE.Vector3(...joints[`${{footSide}}_ankle`])).normalize();
          shoeOrientation[footSide] = {{
            ...(shoeOrientation[footSide] ?? {{}}),
            forward: forward.toArray(),
            side: boneSides[boneKey],
          }};
        }}
        return {{
          ...(sourceFrameIndex != null ? {{ sourceFrameIndex }} : {{}}),
          ...(inferenceFrameIndex != null ? {{ inferenceFrameIndex }} : {{}}),
          timeSec: ((frame.timeSec ?? 0) - firstSourceTime) / exportPlaybackSpeed,
          ...(Number.isFinite(Number(frame.sourceTimeSec)) && !syntheticLoopBridge
            ? {{ sourceTimeSec: Number(frame.sourceTimeSec) }}
            : {{}}),
          syntheticLoopBridge,
          rootTranslationApplied: translation,
          sourceJoints: Object.keys(sourceJoints).length > 0 ? sourceJoints : (rawSourceJoints ?? null),
          joints,
          cameraPlacementReferenceJoints,
          boneSides,
          boneSideProvenance,
          shoeOrientation,
        }};
      }});
      let elevatedSupportSurfaces = (
        Array.isArray(payload.elevatedSupportSurfaces)
          ? payload.elevatedSupportSurfaces
          : []
      ).map((surface) => {{
        const sourceCenter = Array.isArray(surface?.center) && surface.center.length >= 3
          ? surface.center.map(Number)
          : [0.0, Number(surface?.topY) || 0.0, 0.0];
        const transformedCenter = toBaseWorldPoint(
          sourceCenter,
          [0.0, 0.0, 0.0],
          true,
          null,
          false
        );
        const orientationPoint = Array.isArray(surface.orientationPoint)
          ? toBaseWorldPoint(surface.orientationPoint, [0.0, 0.0, 0.0], true, null, false)
          : null;
        return {{
          ...surface,
          center: [transformedCenter.x, transformedCenter.y, transformedCenter.z],
          topY: transformedCenter.y,
          orientationPoint: orientationPoint ? [orientationPoint.x, orientationPoint.y, orientationPoint.z] : null,
        }};
      }});
      const wearCoordinateNormalization = normalizeBakedWearSkeletonCoordinates(
        frames,
        selectedPreviewSettings.sceneInverted
      );
      frames = wearCoordinateNormalization.frames;
      if (wearCoordinateNormalization.metadata?.transform === "rotate_x_pi") {{
        elevatedSupportSurfaces = elevatedSupportSurfaces.map((surface) => ({{
          ...surface,
          center: [surface.center[0], -surface.center[1], -surface.center[2]],
          topY: -surface.center[1],
          orientationPoint: Array.isArray(surface.orientationPoint)
            ? [surface.orientationPoint[0], -surface.orientationPoint[1], -surface.orientationPoint[2]] : null,
        }}));
      }}
      const bakedSagittalPlaneAlignment = alignBakedSagittalPlaneToGridAxis(frames);
      frames = bakedSagittalPlaneAlignment.frames;
      if (bakedSagittalPlaneAlignment.alignment?.applied && elevatedSupportSurfaces.length > 0) {{
        const surfaceFrames = elevatedSupportSurfaces.map((surface) => ({{
          joints: {{ support_surface_center: surface.center,
                     support_surface_orientation: surface.orientationPoint ?? surface.center }},
        }}));
        const alignedSurfaceFrames = rotateBakedWearFramesToSagittalPlane(
          surfaceFrames,
          bakedSagittalPlaneAlignment.alignment
        );
        elevatedSupportSurfaces = elevatedSupportSurfaces.map((surface, index) => {{
          const center = alignedSurfaceFrames[index].joints.support_surface_center;
          return {{ ...surface, center, topY: center[1],
                    orientationPoint: alignedSurfaceFrames[index].joints.support_surface_orientation }};
        }});
      }}
      const bakedSagittalYawDegrees = bakedSagittalPlaneAlignment.alignment?.applied
        ? Number(bakedSagittalPlaneAlignment.alignment.yawDegrees) || 0.0
        : 0.0;
      const wearViewYawDegrees = normalizeViewYawDegrees(
        selectedPreviewSettings.cameraYawDegrees + bakedSagittalYawDegrees
      );
      const sourceTimelineFrames = frames.filter((frame) => !frame.syntheticLoopBridge);
      const timelineFrames = sourceTimelineFrames.length > 0 ? sourceTimelineFrames : frames;
      const sourceStartFrame = Number.isInteger(timelineFrames[0]?.sourceFrameIndex)
        ? timelineFrames[0].sourceFrameIndex
        : null;
      const sourceEndFrame = Number.isInteger(timelineFrames[timelineFrames.length - 1]?.sourceFrameIndex)
        ? timelineFrames[timelineFrames.length - 1].sourceFrameIndex
        : null;
      const sourceStartTimeSec = Number.isFinite(Number(timelineFrames[0]?.sourceTimeSec))
        ? Number(timelineFrames[0].sourceTimeSec)
        : null;
      const sourceEndTimeSec = Number.isFinite(Number(timelineFrames[timelineFrames.length - 1]?.sourceTimeSec))
        ? Number(timelineFrames[timelineFrames.length - 1].sourceTimeSec)
        : null;
      const firstPlaybackTimeSec = Number(timelineFrames[0]?.timeSec) || 0;
      const lastPlaybackTimeSec = Number(timelineFrames[timelineFrames.length - 1]?.timeSec) || firstPlaybackTimeSec;
      const durationSec = Math.max(0, lastPlaybackTimeSec - firstPlaybackTimeSec);
      const bakedBounds = computeBakedWearBounds(frames);
      refreshGroundPlacement();
      const floorPoint = grid.position.clone().applyQuaternion(sceneRotationQuaternion.clone().invert());
      const hasAuthoritativeFloor = payload.ground?.renderGroundPlane?.offset != null;
      const renderFloorY = hasAuthoritativeFloor
        ? floorPoint.y * (wearCoordinateNormalization.metadata?.transform === "rotate_x_pi" ? -1 : 1)
        : null;
      return {{
        schemaVersion: 1,
        kind: "wearPreviewSkeleton",
        renderFloorY,
        groundContactMode: String(
          payload.groundContactMode ?? "unknown"
        ).trim().toLowerCase(),
        elevatedSupportSurfaces,
        title: payload.title,
        source: {{
          fps: payload.fps,
          frameCount: payload.frameCount,
          activeStartFrame: sourceStartFrame,
          activeEndFrame: sourceEndFrame,
        }},
        fps: exportFps,
        frameCount: frames.length,
        jointNames: payload.jointNames,
        rootJoint: payload.rootJoint,
        selectedPreviewSettings,
        sourceFootMarkerPrior: payload.sourceFootMarkerPrior ?? null,
        bakedPreviewConfiguration: {{
          autoWorldAlignment: selectedPreviewSettings.autoWorldAlignment,
          lockGlobalRootDrift: selectedPreviewSettings.fixedRoot,
          lockYDrift: selectedPreviewSettings.lockYDrift,
          lockPlantedFeet: selectedPreviewSettings.lockPlantedFeet,
          lockPlantedHands: selectedPreviewSettings.lockPlantedHands,
          sourceFootSupportEvidence: selectedPreviewSettings.sourceFootSupportEvidence,
          motionSpaceSupportEvidence: selectedPreviewSettings.motionSpaceSupportEvidence,
          invertScene: selectedPreviewSettings.sceneInverted,
          manualModelRotationDegrees: selectedPreviewSettings.manualModelRotationDegrees,
          manualModelRotationAxisSemantics: selectedPreviewSettings.manualModelRotationAxisSemantics,
          canonicalWorldUp: true,
          wearCoordinateNormalization: wearCoordinateNormalization.metadata,
          previewSagittalPlaneAlignment: previewSagittalPlaneAlignmentForExport,
          bakedSagittalPlaneAlignment: bakedSagittalPlaneAlignment.alignment,
          cameraYawDegrees: selectedPreviewSettings.cameraYawDegrees,
          cameraPitchDegrees: selectedPreviewSettings.cameraPitchDegrees,
          playbackSpeed: selectedPreviewSettings.playbackSpeed,
          selectedLoopIndex,
          rawReconstructionPassthrough: Boolean(payload.rawReconstructionPassthrough),
        }},
        wearDisplay: {{
          viewYawDegrees: wearViewYawDegrees,
          viewPitchDegrees: selectedPreviewSettings.cameraPitchDegrees,
          source: "selected_preview_camera_compensated_for_baked_sagittal_alignment",
          selectedPreviewYawDegrees: selectedPreviewSettings.cameraYawDegrees,
          bakedSagittalYawDegrees,
        }},
        loop: {{
          enabled: currentLoop != null,
          sourceStartFrame,
          sourceEndFrame,
          sourceStartTimeSec,
          sourceEndTimeSec,
          durationSec,
        }},
        bounds: bakedBounds,
        frames,
      }};
    }}

    function downloadBakedWearSkeleton() {{
      const exportPayload = buildBakedWearSkeletonPayload();
      const blob = new Blob([JSON.stringify(exportPayload, null, 2)], {{ type: "application/json" }});
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      const loopLabel = customTimeRange
        ? `section-${{formatSectionSeconds(customTimeRange.startTimeSec).replace(".", "p")}}-${{formatSectionSeconds(customTimeRange.endTimeSec).replace(".", "p")}}`
        : (selectedLoopIndex >= 0 ? `loop-${{selectedLoopIndex + 1}}` : "full-clip");
      const yLabel = lockYRootInput.checked ? "-lock-y" : "";
      const footLabel = lockPlantedFeetInput.checked ? "-lock-feet" : "";
      const handLabel = lockPlantedHandsInput.checked ? "-lock-hands" : "";
      link.href = url;
      link.download = `${{payload.title}}-${{loopLabel}}${{yLabel}}${{footLabel}}${{handLabel}}.wear-skeleton.json`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    }}

    function applyAutomationSettings(options = {{}}) {{
      if (renderingBakedWearPayload) {{
        renderingBakedWearPayload = false;
        bakedWearReviewBounds = null;
        applyActiveRange();
      }}
      if (Object.prototype.hasOwnProperty.call(options, "fixedRoot")) {{
        fixedRoot = Boolean(options.fixedRoot);
        fixedRootInput.checked = fixedRoot;
      }}
      if (Object.prototype.hasOwnProperty.call(options, "lockYDrift")) {{
        lockYRoot = Boolean(options.lockYDrift);
        lockYRootInput.checked = lockYRoot;
      }}
      if (Object.prototype.hasOwnProperty.call(options, "lockPlantedFeet")) {{
        lockPlantedFeet = Boolean(options.lockPlantedFeet);
        lockPlantedFeetInput.checked = lockPlantedFeet;
      }}
      if (Object.prototype.hasOwnProperty.call(options, "lockPlantedHands")) {{
        lockPlantedHands = Boolean(options.lockPlantedHands);
        lockPlantedHandsInput.checked = lockPlantedHands;
      }}
      if (Object.prototype.hasOwnProperty.call(options, "autoWorldAlignment")) {{
        autoWorldAlignmentEnabled = Boolean(options.autoWorldAlignment);
        autoWorldAlignmentInput.checked = autoWorldAlignmentEnabled;
      }}
      if (Object.prototype.hasOwnProperty.call(options, "sceneInverted")) {{
        sceneInverted = Boolean(options.sceneInverted);
        sceneInvertedInput.checked = sceneInverted;
      }}
      if (Object.prototype.hasOwnProperty.call(options, "sourceFootSupportEvidence")) {{
        sourceFootSupportEvidence = options.sourceFootSupportEvidence
          && typeof options.sourceFootSupportEvidence === "object"
          ? options.sourceFootSupportEvidence
          : null;
        if (!Object.prototype.hasOwnProperty.call(options, "motionSpaceSupportEvidence")) {{
          motionSpaceSupportEvidence = null;
        }}
      }}
      if (Object.prototype.hasOwnProperty.call(options, "motionSpaceSupportEvidence")) {{
        motionSpaceSupportEvidence = options.motionSpaceSupportEvidence
          && typeof options.motionSpaceSupportEvidence === "object"
          ? options.motionSpaceSupportEvidence
          : null;
      }}
      if (
        Object.prototype.hasOwnProperty.call(options, "sourceFootSupportEvidence")
        || Object.prototype.hasOwnProperty.call(options, "motionSpaceSupportEvidence")
      ) {{
        activeSourceFootSupportEvidence = options.motionSpaceEvidenceCurrentRange === true
          && motionSpaceSupportEvidence
          ? JSON.parse(JSON.stringify(motionSpaceSupportEvidence))
          : activeSupportEvidenceForRange(
              currentLoop?.startFrame ?? 0,
              currentLoop?.endFrame ?? Math.max(0, payload.frames.length - 1),
              payload.frames.length,
              sourceFootSupportEvidence,
              motionSpaceSupportEvidence
            );
      }}
      const manualRotation = options.manualModelRotationDegrees;
      if (manualRotation && typeof manualRotation === "object") {{
        if (Number.isFinite(Number(manualRotation.x))) {{
          manualModelRotationXDegrees = sanitizeManualModelRotationDegrees(manualRotation.x, -90, 90);
        }}
        if (Number.isFinite(Number(manualRotation.y))) {{
          manualModelRotationYDegrees = sanitizeManualModelRotationDegrees(manualRotation.y, -180, 180);
        }}
        if (Number.isFinite(Number(manualRotation.z))) {{
          manualModelRotationZDegrees = sanitizeManualModelRotationDegrees(manualRotation.z, -90, 90);
        }}
      }}
      if (Number.isFinite(Number(options.modelRotationXDegrees))) {{
        manualModelRotationXDegrees = sanitizeManualModelRotationDegrees(options.modelRotationXDegrees, -90, 90);
      }}
      if (Number.isFinite(Number(options.modelRotationYDegrees))) {{
        manualModelRotationYDegrees = sanitizeManualModelRotationDegrees(options.modelRotationYDegrees, -180, 180);
      }}
      if (Number.isFinite(Number(options.modelRotationZDegrees))) {{
        manualModelRotationZDegrees = sanitizeManualModelRotationDegrees(options.modelRotationZDegrees, -90, 90);
      }}
      syncManualModelRotationControls();
      if (Object.prototype.hasOwnProperty.call(options, "showBoundsHelper")) {{
        showBoundsHelper = Boolean(options.showBoundsHelper);
      }}
      const nextVlmReviewStyle = Boolean(options.vlmReviewStyle);
      if (vlmReviewStyle !== nextVlmReviewStyle) {{
        vlmReviewStyle = nextVlmReviewStyle;
        applyVlmReviewStyle();
      }}
      if (Number.isFinite(Number(options.playbackSpeed))) {{
        speed = sanitizedPlaybackSpeed(options.playbackSpeed);
        speedInput.value = String(speed);
      }}
      invalidateSceneBoundsCache();
      activeRootAnchor = computeActiveRootAnchor(playbackState.boundsFrames);
      // Bake options change the very inputs these anchors are derived from
      // (fixedRoot/lockYDrift/autoWorldAlignment/manual rotation). Recompute
      // them here so an export cannot inherit an anchor that was classified
      // under the previous page state: bakeLoop() selects the range before
      // applying options, which otherwise leaks a stale vertical-movement
      // anchor into the exported poses.
      activeHandSupportAnchor = computeActiveHandSupportAnchor(playbackState.boundsFrames);
      activeVerticalMovementAnchor = computeActiveVerticalMovementAnchor(playbackState.boundsFrames);
      applySceneReframe();
      if (Number.isFinite(Number(options.cameraYawDegrees))) {{
        yaw = Number(options.cameraYawDegrees) * Math.PI / 180;
        cameraTouched = true;
      }}
      if (Number.isFinite(Number(options.cameraPitchDegrees))) {{
        pitch = Math.max(-Math.PI / 2, Math.min(Math.PI / 2, Number(options.cameraPitchDegrees) * Math.PI / 180));
        cameraTouched = true;
      }}
      refreshMergedBoundsHelper();
      updateCamera();
    }}

    function nextAnimationFrame() {{
      return new Promise((resolve) => requestAnimationFrame(resolve));
    }}

    async function renderDeterministicFrame(frameIndex, settledBatch = false) {{
      const frames = playbackState.frames ?? [];
      const requested = Number(frameIndex) || 0;
      const boundedIndex = playbackState.loopable && frames.length > 0
        ? ((requested % frames.length) + frames.length) % frames.length
        : Math.max(0, Math.min(Math.max(0, frames.length - 1), requested));
      paused = true;
      refreshPauseLabel();
      frameCursor = boundedIndex;
      // A paused batch has a fixed layout after its first frame. draw()
      // updates the full pose and camera; PNG readback synchronizes WebGL.
      if (!settledBatch) {{
        draw();
        await nextAnimationFrame();
      }}
      draw();
      return renderer.domElement.toDataURL("image/png");
    }}

    function configureBakedWearPayloadForReview(exportPayload, options = {{}}) {{
      const frames = Array.isArray(exportPayload?.frames) ? exportPayload.frames : [];
      if (frames.length === 0) {{
        throw new Error("Cannot review an empty baked Wear payload.");
      }}
      const digest = exportPayload.sourcePoseCameraReference?.sourcePose?.sourceVideoSha256;
      const exposureKeys = frames.map(frame => [frame.sourceFrameIndex, frame.sourceTimeSec]);
      const validExposureKeys = keys => JSON.stringify(keys) === JSON.stringify(exposureKeys)
        && exposureKeys.every(([index, time], i) => Number.isInteger(index) && index >= 0
          && Number.isFinite(time) && (!i || index > exposureKeys[i-1][0] && time > exposureKeys[i-1][1]));
      function validatePhaseBinding(binding) {{
        if (!/^[a-f0-9]{{64}}$/.test(digest ?? "") || binding?.sourceVideoSha256 !== digest
            || !validExposureKeys(binding.keys)) {{
          throw new Error("Material phase source binding mismatch");
        }}
      }}
      if (Object.hasOwn(exportPayload.fixedRig ?? {{}}, "materialPhaseTrack")) {{
        const track = exportPayload.fixedRig.materialPhaseTrack;
        validatePhaseBinding(track?.sourceBinding);
        const cyclic = exportPayload.loop?.enabled;
        const count = frames.length, slots = exportPayload.fixedRig.rotationJointNames.length;
        const intervals = cyclic ? count : count - 1;
        const vector = (row, width) => Array.isArray(row) && row.length === width
          && row.every(Number.isFinite);
        const rows = (data, validRow) => Array.isArray(data) && data.length === intervals
          && data.every(interval => Array.isArray(interval) && interval.length === 4 && interval.every(validRow));
        if (typeof cyclic !== "boolean" || track.cyclic !== cyclic || intervals < 1 || slots < 1
            || !rows(track.coefficients, row => vector(row, 3 + 4 * slots))
            || (track.version === 1
              ? Object.hasOwn(track, "rotationDelta") || Object.hasOwn(track, "rotationTopology")
              : track.version !== 2 || !rows(track.rotationDelta, row => Array.isArray(row)
                && row.length === slots && row.every(entry => vector(entry, 3))))) {{
          throw new Error("Invalid material phase track");
        }}
        if (track.version === 2) {{
          const rig = exportPayload.fixedRig;
          const slotByName = new Map(rig.rotationJointNames.map((name, slot) => [name, slot]));
          const inherited = new Map(), expectedParents = new Map();
          for (const joint of rig.order) {{
            const parent = inherited.get(rig.parents[joint]) ?? -1;
            const slot = slotByName.get(rig.jointNames[joint]);
            inherited.set(joint, slot ?? parent);
            if (slot != null) expectedParents.set(slot, parent);
          }}
          if (!Array.isArray(track.rotationTopology) || track.rotationTopology.some(entry =>
            !Array.isArray(entry) || entry.length !== 2 || expectedParents.get(entry[0]) !== entry[1])) {{
            throw new Error("Invalid compact phase rotation topology");
          }}
        }}
        sampleSerializedMaterialPhase(track, 0, cyclic, count, 3 + 4 * slots);
      }}
      const object = exportPayload.equipmentConstraints?.sharedObject;
      const equipmentScene = exportPayload.equipmentConstraints?.scene;
      if (object && equipmentScene) throw new Error("Legacy sharedObject and procedural equipment scene are mutually exclusive");
      const grasp = object?.inferredGrasp;
      if (grasp) {{
        const keys = ["sourceVideoSha256", "candidateSha256", "clockSha256"];
        if (keys.some(key => !/^[0-9a-f]{{64}}$/.test(grasp.sourceBinding?.[key] ?? "")
              || grasp.sourceBinding[key] !== exportPayload.sourceObjectBinding?.[key])
            || !validExposureKeys(grasp.sourceClock))
          throw new Error("Inferred grasp source identity/clock mismatch");
      }}
      if (Object.hasOwn(object ?? {{}}, "materialPhaseTrack")) {{
        if (!exportPayload.fixedRig) throw new Error("Object phase requires fixed-rig playback");
        validateSerializedObjectPhase(object, exportPayload.loop?.enabled, frames.length);
        const phase = object.materialPhaseTrack;
        if (Object.hasOwn(phase, "sourceBinding")) validatePhaseBinding(phase.sourceBinding);
        else if (grasp) {{
          if (Object.entries(grasp.sourceBinding).some(([key, value]) => object.sourceBinding?.[key] !== value))
            throw new Error("Object phase source identity mismatch");
        }} else validatePhaseBinding(exportPayload.fixedRig.materialPhaseTrack?.sourceBinding);
      }}
      renderingBakedWearPayload = true;
      bakedWearGroundContactMode = String(
        exportPayload?.groundContactMode ?? "unknown"
      ).trim().toLowerCase();
      setWearNativeFootGeometry(exportPayload.nativeFootGeometry);
      playbackState = {{ frames, boundsFrames: frames, loopable: exportPayload.loop?.enabled === true,
        sharedObject: exportPayload.equipmentConstraints?.sharedObject ?? null,
        equipmentScene: equipmentScene ?? null,
        fixedRig: exportPayload.fixedRig ? {{ ...exportPayload.fixedRig,
          _canonicalExecutionForSampling: exportPayload.canonicalExecution
            ?? exportPayload.bakedWearPayload?.canonicalExecution ?? {{}} }} : null,
        footRestPitchRadians: exportPayload.footRestPitchRadians ?? {{}} }};
      const exportedRenderFloorY = exportPayload?.renderFloorY == null
        ? Number.NaN : Number(exportPayload.renderFloorY);
      bakedWearRenderFloorY = Number.isFinite(exportedRenderFloorY)
        ? exportedRenderFloorY
        : null;
      // Support surfaces remain part of the motion/contact payload, but they
      // are diagnostic geometry rather than part of the Wear character. Keep
      // them hidden in ordinary review/export renders unless explicitly
      // requested by a debugging caller.
      refreshBakedWearElevatedSurfaces(
        exportPayload,
        Boolean(options.showElevatedSupportSurfaces)
      );
      fixedRoot = false;
      lockYRoot = false;
      lockPlantedFeet = false;
      lockPlantedHands = false;
      autoWorldAlignmentEnabled = false;
      sceneInverted = false;
      manualModelRotationXDegrees = 0.0;
      manualModelRotationYDegrees = 0.0;
      manualModelRotationZDegrees = 0.0;
      currentAutoAlignment = [];
      sceneOriginOffset.set(0.0, 0.0, 0.0);
      activeRootAnchor = null;
      activeHandSupportAnchor = null;
      activeVerticalMovementAnchor = null;
      const nextVlmReviewStyle = Boolean(options.vlmReviewStyle);
      if (vlmReviewStyle !== nextVlmReviewStyle) {{
        vlmReviewStyle = nextVlmReviewStyle;
        applyVlmReviewStyle();
      }}
      showBoundsHelper = Boolean(options.showBoundsHelper);
      const wearDisplay = exportPayload.wearDisplay ?? {{}};
      const reviewYaw = Number(options.cameraYawDegrees);
      const reviewPitch = Number(options.cameraPitchDegrees);
      yaw = (options.cameraYawDegrees != null && Number.isFinite(reviewYaw)
        ? reviewYaw : (Number(wearDisplay.viewYawDegrees) || 0.0)) * Math.PI / 180.0;
      pitch = Math.max(
        -Math.PI / 2,
        Math.min(Math.PI / 2, (options.cameraPitchDegrees != null && Number.isFinite(reviewPitch)
          ? reviewPitch : (Number(wearDisplay.viewPitchDegrees) || 0.0)) * Math.PI / 180.0)
      );
      cameraTouched = true;
      const focusJointOption = typeof options.focusJoint === "string"
        ? options.focusJoint.trim() : "";
      const requestedFocusJoint = focusJointOption && frames.some((frame) => (
        frame?.joints && Array.isArray(frame.joints[focusJointOption])
      )) ? focusJointOption : null;
      const requestedPadding = Number(options.focusPaddingScale);
      bakedWearFocus = requestedFocusJoint ? {{
        jointName: requestedFocusJoint,
        paddingScale: Math.min(4.0, Math.max(
          1.2, Number.isFinite(requestedPadding) ? requestedPadding : 1.7
        )),
      }} : null;
      bakedWearFocusLastFraming = null;
      const layoutNode = document.querySelector(".layout");
      const panelNode = document.querySelector(".panel");
      if (layoutNode && !options.interactive) {{
        layoutNode.style.gridTemplateColumns = "1fr";
      }}
      if (panelNode && !options.interactive) {{
        panelNode.style.display = "none";
      }}
      if (!options.interactive) {{
        viewport.style.width = "100vw";
        viewport.style.height = "100vh";
      }}
      bakedWearReviewBounds = stableWearReviewBounds(exportPayload, frames);
      resize();
      invalidateSceneBoundsCache();
      applySceneReframe();
    }}

    const automationBakeOptions = [
      {{
        id: "fixedRoot",
        label: rootTranslationLabel.textContent || "Lock global root drift",
        type: "boolean",
        defaultValue: Boolean(payload.defaultFixedRoot),
        description: "Keeps the rendered body centered by removing global root translation.",
        useWhen: "Use for most Wear animations when camera-space translation makes the character slide away.",
        risk: "Can hide real traveling movement and make lunges or carries look too anchored.",
      }},
      {{
        id: "lockYDrift",
        label: "Lock root Y drift",
        type: "boolean",
        defaultValue: false,
        description: "Suppresses vertical root drift while preserving other root handling.",
        useWhen: "Use when the pelvis slowly floats up or down across the loop.",
        risk: "Can flatten real vertical motion such as squat depth if overused.",
      }},
      {{
        id: "lockPlantedFeet",
        label: "Lock planted feet",
        type: "boolean",
        defaultValue: false,
        description: "Blends detected support-foot joints toward stable anchors during planted phases.",
        useWhen: "Use when the support foot visibly slides during a static or mostly static lower-body exercise.",
        risk: "Can distort the leg chain if RECONSTRUCTION contact timing is wrong.",
      }},
      {{
        id: "lockPlantedHands",
        label: "Lock planted hands",
        type: "boolean",
        defaultValue: false,
        description: "Blends detected support-hand joints toward stable anchors during planted phases.",
        useWhen: "Use for push-ups, planks, hand-supported rows, or clips where hands should stay fixed.",
        risk: "Can distort arm motion for free-hand exercises or barbell movements.",
      }},
      {{
        id: "autoWorldAlignment",
        label: "Auto world alignment",
        type: "boolean",
        defaultValue: Boolean(payload.defaultAutoWorldAlignment),
        description: "Rotates the preview into a stable readable orientation based on the active loop.",
        useWhen: "Use when the camera-space skeleton faces an awkward angle on the Wear preview.",
        risk: "Can choose a worse orientation if the pose estimate is noisy.",
      }},
      {{
        id: "sceneInverted",
        label: "Invert scene",
        type: "boolean",
        defaultValue: Boolean(payload.defaultSceneInverted),
        description: "Flips the rendered scene orientation.",
        useWhen: "Use only when the skeleton is clearly facing backward after alignment.",
        risk: "Can make an otherwise correct view backwards.",
      }},
      {{
        id: "modelRotationXDegrees",
        label: "Model pitch X degrees",
        type: "number",
        defaultValue: 0.0,
        range: [-90.0, 90.0],
        description: "Rotates the model around the body lateral axis, which is the sagittal-plane normal after alignment.",
        useWhen: "Use when the body/floor relationship is tilted forward or backward in the movement plane.",
        risk: "Can make a correct floor contact look wrong if overused.",
      }},
      {{
        id: "modelRotationYDegrees",
        label: "Model yaw Y degrees",
        type: "number",
        defaultValue: 0.0,
        range: [-180.0, 180.0],
        description: "Rotates the model around the world Y axis after automatic alignment.",
        useWhen: "Use when the body faces the wrong grid direction after alignment.",
        risk: "Can fight the automatic sagittal-plane grid alignment if overused.",
      }},
      {{
        id: "modelRotationZDegrees",
        label: "Model roll Z degrees",
        type: "number",
        defaultValue: 0.0,
        range: [-90.0, 90.0],
        description: "Rotates the model around the body sagittal-forward axis after alignment.",
        useWhen: "Use when the body/floor relationship is tilted sideways relative to the movement plane.",
        risk: "Can create visible leaning if overused.",
      }},
      {{
        id: "cameraYawDegrees",
        label: "Camera yaw degrees",
        type: "number",
        defaultValue: 135.0,
        range: [-180.0, 180.0],
        description: "Changes the review camera around the rendered skeleton.",
        useWhen: "Use to make the movement readable when the chosen viewing angle hides the limbs.",
        risk: "Only affects review/export framing, not the underlying motion.",
      }},
      {{
        id: "cameraPitchDegrees",
        label: "Camera pitch degrees",
        type: "number",
        defaultValue: 30.0,
        range: [-68.0, 68.0],
        description: "Tilts the review camera up or down.",
        useWhen: "Use to keep feet and head visible while preserving movement readability.",
        risk: "Only affects review/export framing, not the underlying motion.",
      }},
      {{
        id: "playbackSpeed",
        label: "Playback speed",
        type: "number",
        defaultValue: 1.0,
        range: [0.5, 1.5],
        description: "Changes the exported animation timing without changing the pose geometry.",
        useWhen: "Use below 1.0 when the rep looks rushed, or above 1.0 when the rep is too slow for a compact Wear animation.",
        risk: "Too slow can feel sluggish; too fast can hide exercise range or make the loop hard to read.",
      }},
    ];

    window.exerciseMotionAutomation = {{
      getRenderedSupportSurfaces() {{
        return bakedWearElevatedSurfaceMeshes.map((mesh) => ({{
          center: [mesh.position.x, mesh.position.y + mesh.geometry.parameters.height * .5, mesh.position.z],
          size: mesh.geometry.parameters.width, depth: mesh.geometry.parameters.depth,
          thickness: mesh.geometry.parameters.height,
          axisX: new THREE.Vector3(1, 0, 0).applyQuaternion(mesh.quaternion).toArray(),
        }}));
      }},
      getAvailableBakeOptions() {{
        return automationBakeOptions.map((option) => ({{ ...option }}));
      }},
      getPayloadSummary() {{
        return {{
          title: payload.title,
          fps: payload.fps,
          frameCount: payload.frameCount,
          motionTuningEnabled: payload.motionTuningEnabled,
          rawReconstructionPassthrough: payload.rawReconstructionPassthrough,
          previewMode: "full_clip_source_with_optional_time_range_cut",
          sourceRange: sourceTimeBounds(),
          activeRange: currentLoop ? {{
            startSeconds: currentLoop.startTimeSec ?? 0,
            endSeconds: currentLoop.endTimeSec ?? 0,
            startFrame: currentLoop.startFrame ?? 0,
            endFrame: currentLoop.endFrame ?? Math.max(0, payload.frameCount - 1),
            label: currentLoop.label ?? "Selected section",
          }} : null,
          selectedLoopIndex,
          availableBakeOptions: automationBakeOptions.map((option) => ({{ ...option }})),
        }};
      }},
      getRotationReconciliationCoverage(frameIndex = 0) {{
        const boundedIndex = Math.max(
          0,
          Math.min(Math.max(0, payload.frames.length - 1), Math.floor(Number(frameIndex) || 0))
        );
        const frame = payload.frames[boundedIndex];
        if (!frame || !Array.isArray(smplPoseSource?.twistSpecs)) {{
          return {{ frameIndex: boundedIndex, available: false, bones: [] }};
        }}
        const frameTranslation = getFrameTranslation(frame);
        const bones = smplPoseSource.twistSpecs.map((spec) => ({{
          start: spec.start,
          end: spec.end,
          rotationJoint: spec.rotationJoint,
          reconciled: smplBoneCrossSectionReference(
            frame,
            spec.start,
            spec.end,
            frameTranslation
          ) != null,
        }}));
        return {{
          frameIndex: boundedIndex,
          available: true,
          reconciledCount: bones.filter((bone) => bone.reconciled).length,
          bones,
        }};
      }},
      getRenderedJointPositions(frameIndex = 0, jointNames = []) {{
        const boundedIndex = Math.max(
          0,
          Math.min(Math.max(0, payload.frames.length - 1), Math.floor(Number(frameIndex) || 0))
        );
        const frame = payload.frames[boundedIndex];
        const frameTranslation = getFrameTranslation(frame);
        const requestedNames = Array.isArray(jointNames) && jointNames.length > 0
          ? jointNames
          : payload.jointNames;
        const joints = {{}};
        for (const jointName of requestedNames) {{
          const point = frame?.joints?.[jointName];
          if (!Array.isArray(point) || point.length < 3) {{
            continue;
          }}
          const rendered = toWorldPoint(
            point, frameTranslation, fixedRoot, true, jointName
          );
          joints[jointName] = [rendered.x, rendered.y, rendered.z];
        }}
        return {{
          frameIndex: boundedIndex,
          fixedRoot,
          autoWorldAlignmentEnabled,
          joints,
        }};
      }},
      configure(options = {{}}) {{
        applyAutomationSettings(options);
        return this.getPayloadSummary();
      }},
      selectLoop(loopIndex) {{
        const nextIndex = Number(loopIndex);
        if (!Number.isInteger(nextIndex) || nextIndex < -1 || nextIndex >= detectedLoops.length) {{
          throw new Error(`Invalid loop index: ${{loopIndex}}`);
        }}
        setSelectedLoop(nextIndex);
        loopSelect.value = String(selectedLoopIndex);
        return this.getPayloadSummary();
      }},
      selectTimeRange(startSeconds, endSeconds) {{
        return selectCustomTimeRange(startSeconds, endSeconds);
      }},
      exportWearSkeleton(options = {{}}) {{
        applyAutomationSettings(options);
        return buildBakedWearSkeletonPayload();
      }},
      bakeLoop(loopIndex, options = {{}}) {{
        this.selectLoop(loopIndex);
        return this.exportWearSkeleton(options);
      }},
      bakeTimeRange(startSeconds, endSeconds, options = {{}}) {{
        selectCustomTimeRange(startSeconds, endSeconds);
        return this.exportWearSkeleton(options);
      }},
      bakeFrameRange(startFrame, endFrame, options = {{}}) {{
        selectCustomFrameRange(startFrame, endFrame);
        return this.exportWearSkeleton(options);
      }},
      inspectFixedRigFrame(cursor) {{
        const rig = playbackState.fixedRig;
        if (!rig) return null;
        if (Object.hasOwn(rig, "materialPhaseTrack")
            && (!Number.isFinite(cursor) || (!playbackState.loopable
              && (cursor < 0 || cursor > rig.coordinates.length - 1)))) {{
          throw new Error("Invalid material phase cursor");
        }}
        const requested = Number(cursor) || 0;
        const value = playbackState.loopable
          ? ((requested % rig.coordinates.length) + rig.coordinates.length) % rig.coordinates.length
          : Math.max(0, Math.min(rig.coordinates.length - 1, requested));
        const first = Math.floor(value);
        const last = playbackState.loopable ? (first + 1) % rig.coordinates.length : Math.min(first + 1, rig.coordinates.length - 1);
        return interpolateFixedRig(rig, first, last, value - first);
      }},
      inspectRenderedWearOrientations(frameIndex) {{
        paused = true;
        const requested = Number(frameIndex) || 0;
        frameCursor = playbackState.loopable
          ? ((requested % playbackState.frames.length) + playbackState.frames.length) % playbackState.frames.length
          : Math.max(0, Math.min(playbackState.frames.length - 1, requested));
        const frame = getInterpolatedFrame();
        updateSceneForFrame(frame);
        const translation = getFrameTranslation(frame);
        updateWearExactMesh(frame, translation);
        return {{
          floorCenter: bakedWearGrid.position.toArray(),
          joints: Object.fromEntries(Object.entries(frame.joints).map(([name, point]) =>
            [name, toWorldPoint(point, translation, fixedRoot, true, name).toArray()])),
          boneSides: Object.fromEntries([...wearCurrentSides].map(([key, side]) => [key, side.toArray()])),
        }};
      }},
      inspectLimbOrientations(frameIndex, options = {{}}) {{
        applyAutomationSettings(options);
        const boundedFrameIndex = Math.max(
          0,
          Math.min(playbackState.frames.length - 1, Math.trunc(Number(frameIndex) || 0))
        );
        frameCursor = boundedFrameIndex;
        const frame = getInterpolatedFrame();
        updateSceneForFrame(frame);
        return limbNodes.map((node) => {{
          const localX = new THREE.Vector3(1, 0, 0).applyQuaternion(node.mesh.quaternion);
          const localY = new THREE.Vector3(0, 1, 0).applyQuaternion(node.mesh.quaternion);
          const localZ = new THREE.Vector3(0, 0, 1).applyQuaternion(node.mesh.quaternion);
          return {{
            start: node.capsule.start,
            end: node.capsule.end,
            localX: [localX.x, localX.y, localX.z],
            localY: [localY.x, localY.y, localY.z],
            localZ: [localZ.x, localZ.y, localZ.z],
            quaternion: node.mesh.quaternion.toArray(),
          }};
        }});
      }},
      inspectWearExactLimbOrientations(frameIndex, options = {{}}) {{
        applyAutomationSettings(options);
        paused = true;
        refreshPauseLabel();
        const boundedFrameIndex = Math.max(
          0,
          Math.min(playbackState.frames.length - 1, Math.trunc(Number(frameIndex) || 0))
        );
        frameCursor = boundedFrameIndex;
        updateSceneForFrame(getInterpolatedFrame());
        return inspectWearExactLimbOrientations();
      }},
      async renderFrame(frameIndex, options = {{}}) {{
        applyAutomationSettings(options);
        return await renderDeterministicFrame(frameIndex);
      }},
      async renderBakedWearFrame(exportPayload, frameIndex, options = {{}}) {{
        configureBakedWearPayloadForReview(exportPayload, options);
        return await renderDeterministicFrame(frameIndex);
      }},
      getBakedWearFocusProjection() {{
        return bakedWearFocusProjection();
      }},
      async renderBakedWearFrames(exportPayload, frameIndices, options = {{}}) {{
        configureBakedWearPayloadForReview(exportPayload, options);
        const renderedFrames = [];
        for (const frameIndex of frameIndices) {{
          renderedFrames.push(await renderDeterministicFrame(frameIndex, renderedFrames.length > 0));
        }}
        return renderedFrames;
      }},
    }};

    function applyUrlPreviewParameters() {{
      const params = new URLSearchParams(window.location.search);
      if ([...params.keys()].length === 0) {{
        return;
      }}
      const startSeconds = Number(params.get("startSeconds") ?? params.get("start"));
      const endSeconds = Number(params.get("endSeconds") ?? params.get("end"));
      if (Number.isFinite(startSeconds) && Number.isFinite(endSeconds) && endSeconds > startSeconds) {{
        selectCustomTimeRange(startSeconds, endSeconds);
      }}
      const options = {{}};
      const optionsJson = params.get("options");
      if (optionsJson) {{
        try {{
          const parsed = JSON.parse(optionsJson);
          if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {{
            Object.assign(options, parsed);
          }}
        }} catch (_error) {{
          // Ignore malformed URL option payloads; direct option params below can still apply.
        }}
      }}
      for (const option of automationBakeOptions) {{
        if (!params.has(option.id)) {{
          continue;
        }}
        const parsedValue = parseUrlPreviewOption(params.get(option.id), option.type);
        if (parsedValue !== null) {{
          options[option.id] = parsedValue;
        }}
      }}
      if (Object.keys(options).length > 0) {{
        applyAutomationSettings(options);
      }}
      requestPreviewRedraw();
    }}

    function parseUrlPreviewOption(value, type) {{
      if (value == null) {{
        return null;
      }}
      if (type === "boolean") {{
        const normalized = String(value).trim().toLowerCase();
        if (["1", "true", "yes", "on"].includes(normalized)) {{
          return true;
        }}
        if (["0", "false", "no", "off"].includes(normalized)) {{
          return false;
        }}
        return null;
      }}
      if (type === "number") {{
        const parsed = Number(value);
        return Number.isFinite(parsed) ? parsed : null;
      }}
      return value;
    }}

    function setOrientedEllipsoid(mesh, center, xAxis, yAxis, width, height, depth) {{
        if (!center || !xAxis || !yAxis) {{
          mesh.visible = false;
          return;
      }}
      const xDir = xAxis.clone().normalize();
      const yDir = yAxis.clone().normalize();
      const zDir = new THREE.Vector3().crossVectors(xDir, yDir);
      if (xDir.lengthSq() <= 1e-8 || yDir.lengthSq() <= 1e-8 || zDir.lengthSq() <= 1e-8) {{
        mesh.visible = false;
        return;
      }}
      zDir.normalize();
      yDir.copy(new THREE.Vector3().crossVectors(zDir, xDir)).normalize();
      mesh.visible = true;
      mesh.position.copy(center);
      applyStableMeshOrientation(mesh, xDir, yDir, zDir);
        mesh.scale.set(
          Math.max(0.001, width),
          Math.max(0.001, height),
          Math.max(0.001, depth)
        );
      }}

      function setOrientedCylinder(mesh, start, end, radius, lateralAxis = null) {{
        if (!start || !end) {{
          mesh.visible = false;
          return;
        }}
        tempVector.subVectors(end, start);
        const length = tempVector.length();
        if (length <= 1e-6) {{
          mesh.visible = false;
          return;
        }}
        const yDir = tempVector.clone().normalize();
        let xDir = lateralAxis
          ? projectedAxis(lateralAxis, yDir)
          : null;
        if (!xDir) {{
          xDir = projectedAxis(sceneRight, yDir) ?? projectedAxis(sceneForward, yDir);
        }}
        if (!xDir) {{
          mesh.visible = false;
          return;
        }}
        const zDir = new THREE.Vector3().crossVectors(xDir, yDir).normalize();
        if (zDir.lengthSq() <= 1e-8) {{
          mesh.visible = false;
          return;
        }}
        xDir = new THREE.Vector3().crossVectors(yDir, zDir).normalize();
        tempMidpoint.copy(start).add(end).multiplyScalar(0.5);
        mesh.visible = true;
        mesh.position.copy(tempMidpoint);
        tempMatrix.makeBasis(xDir, yDir, zDir);
        mesh.quaternion.setFromRotationMatrix(tempMatrix);
        mesh.userData.previousQuaternion = null;
        mesh.scale.set(Math.max(0.001, radius), Math.max(0.001, length), Math.max(0.001, radius));
      }}

      function chooseRollStableQuaternion(previousQuaternion, xDir, yDir, zDir) {{
        const candidateMatrixA = new THREE.Matrix4().makeBasis(xDir, yDir, zDir);
        const candidateMatrixB = new THREE.Matrix4().makeBasis(
          xDir.clone().multiplyScalar(-1),
          yDir,
          zDir.clone().multiplyScalar(-1)
        );
        const candidateA = new THREE.Quaternion().setFromRotationMatrix(candidateMatrixA);
        const candidateB = new THREE.Quaternion().setFromRotationMatrix(candidateMatrixB);
        if (!previousQuaternion) {{
          return candidateA;
        }}
        const dotA = Math.abs(candidateA.dot(previousQuaternion));
        const dotB = Math.abs(candidateB.dot(previousQuaternion));
        return dotB > dotA ? candidateB : candidateA;
      }}

      function applyStableMeshOrientation(mesh, xDir, yDir, zDir) {{
        const previousQuaternion = mesh.userData.previousQuaternion ?? null;
        const resolvedQuaternion = chooseRollStableQuaternion(previousQuaternion, xDir, yDir, zDir);
        mesh.quaternion.copy(resolvedQuaternion);
        mesh.userData.previousQuaternion = resolvedQuaternion.clone();
      }}

      function setOrientedLimbBox(mesh, start, end, lateralAxis, width, depth) {{
        if (!start || !end) {{
          mesh.visible = false;
          return;
        }}
        const yDir = end.clone().sub(start);
        const length = yDir.length();
        if (length <= 1e-6) {{
          mesh.visible = false;
          return;
        }}
        yDir.normalize();
        let xDir = projectedAxis(lateralAxis, yDir);
        if (!xDir) {{
          xDir = projectedAxis(sceneRight, yDir) ?? projectedAxis(sceneForward, yDir);
        }}
        if (!xDir) {{
          mesh.visible = false;
          return;
        }}
        const zDir = new THREE.Vector3().crossVectors(xDir, yDir).normalize();
        if (zDir.lengthSq() <= 1e-8) {{
          mesh.visible = false;
          return;
        }}
        xDir = new THREE.Vector3().crossVectors(yDir, zDir).normalize();
        tempMidpoint.copy(start).add(end).multiplyScalar(0.5);
        mesh.visible = true;
        mesh.position.copy(tempMidpoint);
        applyStableMeshOrientation(mesh, xDir, yDir, zDir);
        mesh.scale.set(
          Math.max(0.001, width),
          Math.max(0.001, length),
          Math.max(0.001, depth)
        );
      }}

      function setOrientedFrameVolume(mesh, center, xAxis, yAxis, width, height, depth) {{
        if (!center || !xAxis || !yAxis) {{
          mesh.visible = false;
          return;
        }}
        const xDir = xAxis.clone().normalize();
        const yDir = yAxis.clone().normalize();
        const zDir = new THREE.Vector3().crossVectors(xDir, yDir);
        if (xDir.lengthSq() <= 1e-8 || yDir.lengthSq() <= 1e-8 || zDir.lengthSq() <= 1e-8) {{
          mesh.visible = false;
          return;
        }}
        zDir.normalize();
        yDir.copy(new THREE.Vector3().crossVectors(zDir, xDir)).normalize();
        mesh.visible = true;
        mesh.position.copy(center);
        applyStableMeshOrientation(mesh, xDir, yDir, zDir);
        mesh.scale.set(
          Math.max(0.001, width),
          Math.max(0.001, height),
          Math.max(0.001, depth)
        );
      }}

      function setOrientedBar(mesh, center, xAxis, yAxis, width, height, depth) {{
        if (!center || !xAxis || !yAxis) {{
          mesh.visible = false;
          return;
        }}
        const xDir = xAxis.clone().normalize();
        const yDir = yAxis.clone().normalize();
        const zDir = new THREE.Vector3().crossVectors(xDir, yDir);
        if (xDir.lengthSq() <= 1e-8 || yDir.lengthSq() <= 1e-8 || zDir.lengthSq() <= 1e-8) {{
          mesh.visible = false;
          return;
        }}
        zDir.normalize();
        yDir.copy(new THREE.Vector3().crossVectors(zDir, xDir)).normalize();
        mesh.visible = true;
        mesh.position.copy(center);
        applyStableMeshOrientation(mesh, xDir, yDir, zDir);
        mesh.scale.set(
          Math.max(0.001, width),
          Math.max(0.001, height),
          Math.max(0.001, depth)
        );
      }}

      function quaternionFromBodyAxes(xAxis, yAxis) {{
        const xDir = xAxis.clone().normalize();
        const yDir = yAxis.clone().normalize();
        const zDir = new THREE.Vector3().crossVectors(xDir, yDir);
        if (xDir.lengthSq() <= 1e-8 || yDir.lengthSq() <= 1e-8 || zDir.lengthSq() <= 1e-8) {{
          return null;
        }}
        zDir.normalize();
        yDir.copy(new THREE.Vector3().crossVectors(zDir, xDir)).normalize();
        tempMatrix.makeBasis(xDir, yDir, zDir);
        return new THREE.Quaternion().setFromRotationMatrix(tempMatrix);
      }}

      const rotationMinimizingReferenceCache = new WeakMap();

      function initialLimbCrossSectionReference(frame, startJointName, axis) {{
        const joints = frame?.joints ?? {{}};
        const bodyReferenceNames = startJointName.includes("shoulder")
          || startJointName.includes("elbow")
          || startJointName.includes("wrist")
          ? ["left_shoulder", "right_shoulder"]
          : ["left_hip", "right_hip"];
        const from = joints[bodyReferenceNames[0]];
        const to = joints[bodyReferenceNames[1]];
        if (Array.isArray(from) && Array.isArray(to)) {{
          const bodyReference = new THREE.Vector3(...to.map(Number)).sub(
            new THREE.Vector3(...from.map(Number))
          );
          const projectedBodyReference = projectedAxis(bodyReference, axis);
          if (projectedBodyReference) {{
            return projectedBodyReference;
          }}
        }}
        const fallbackAxes = [
          new THREE.Vector3(1, 0, 0),
          new THREE.Vector3(0, 1, 0),
          new THREE.Vector3(0, 0, 1),
        ].sort((left, right) => Math.abs(left.dot(axis)) - Math.abs(right.dot(axis)));
        for (const fallbackAxis of fallbackAxes) {{
          const projectedFallback = projectedAxis(fallbackAxis, axis);
          if (projectedFallback) {{
            return projectedFallback;
          }}
        }}
        return null;
      }}

      function rotationMinimizingBoneCrossSectionReference(
        frame,
        startJointName,
        endJointName,
        frameTranslation
      ) {{
        const activeFrames = playbackState.frames;
        if (!Array.isArray(activeFrames) || activeFrames.length === 0) {{
          return null;
        }}
        const targetIndex = Number.isInteger(frame.playbackIndex)
          ? frame.playbackIndex : activeFrames.indexOf(frame);
        if (targetIndex < 0) {{
          return null;
        }}
        let frameCache = rotationMinimizingReferenceCache.get(activeFrames);
        if (!frameCache) {{
          frameCache = new Map();
          rotationMinimizingReferenceCache.set(activeFrames, frameCache);
        }}
        const cacheKey = `${{startJointName}}->${{endJointName}}`;
        let references = frameCache.get(cacheKey);
        if (!references) {{
          references = [];
          frameCache.set(cacheKey, references);
        }}
        for (let index = references.length; index <= targetIndex; index += 1) {{
          const candidateFrame = activeFrames[index];
          const start = candidateFrame?.joints?.[startJointName];
          const end = candidateFrame?.joints?.[endJointName];
          if (!Array.isArray(start) || !Array.isArray(end)) {{
            references.push(index > 0 ? references[index - 1]?.clone() ?? null : null);
            continue;
          }}
          const axis = new THREE.Vector3(...end.map(Number)).sub(
            new THREE.Vector3(...start.map(Number))
          );
          if (axis.lengthSq() <= 1e-8) {{
            references.push(index > 0 ? references[index - 1]?.clone() ?? null : null);
            continue;
          }}
          axis.normalize();
          const previousReference = index > 0 ? references[index - 1] : null;
          let reference = previousReference
            ? projectedAxis(previousReference, axis)
            : initialLimbCrossSectionReference(candidateFrame, startJointName, axis);
          if (!reference) {{
            reference = initialLimbCrossSectionReference(candidateFrame, startJointName, axis);
          }}
          if (reference && previousReference && reference.dot(previousReference) < 0) {{
            reference.multiplyScalar(-1);
          }}
          references.push(reference?.clone() ?? null);
        }}
        let sourceReference = references[targetIndex]?.clone();
        if (sourceReference) {{
          const baseJoints = activeFrames[targetIndex].joints;
          const oldAxis = new THREE.Vector3(...baseJoints[endJointName]).sub(new THREE.Vector3(...baseJoints[startJointName])).normalize();
          const newAxis = new THREE.Vector3(...frame.joints[endJointName]).sub(new THREE.Vector3(...frame.joints[startJointName])).normalize();
          sourceReference.applyQuaternion(new THREE.Quaternion().setFromUnitVectors(oldAxis, newAxis));
        }}
        const sourcePoint = frame.joints[endJointName];
        if (!sourceReference || !Array.isArray(sourcePoint)) {{
          return null;
        }}
        const referencePoint = [
          Number(sourcePoint[0]) + sourceReference.x,
          Number(sourcePoint[1]) + sourceReference.y,
          Number(sourcePoint[2]) + sourceReference.z,
        ];
        const worldOrigin = toWorldPoint(
          sourcePoint,
          frameTranslation,
          fixedRoot,
          true,
          endJointName
        );
        const worldReference = toWorldPoint(
          referencePoint,
          frameTranslation,
          fixedRoot,
          true,
          endJointName
        ).sub(worldOrigin);
        return worldReference.lengthSq() > 1e-8 ? worldReference.normalize() : null;
      }}

      function smplBoneCrossSectionReference(frame, startJointName, endJointName, frameTranslation) {{
        const dynamicAxialTwistAllowed = (
          (startJointName === "left_elbow" && endJointName === "left_wrist")
          || (startJointName === "right_elbow" && endJointName === "right_wrist")
        );
        if (!dynamicAxialTwistAllowed) {{
          return null;
        }}
        const referenceFrames = smplPoseSource?.referenceFrames;
        const twistSpecs = smplPoseSource?.twistSpecs;
        if (!smplGlobalOrientations || !Array.isArray(referenceFrames) || !Array.isArray(twistSpecs)) {{
          return null;
        }}
        const spec = twistSpecs.find(
          (candidate) => candidate.start === startJointName && candidate.end === endJointName
        );
        if (!spec) {{
          return null;
        }}
        const requiredJointNames = [
          spec.start,
          spec.end,
          "pelvis", "neck", "left_shoulder", "right_shoulder",
        ];
        if (requiredJointNames.some((name) => !frame?.joints?.[name])) {{
          return null;
        }}
        const jointIndex = smplPoseSource.jointNames.indexOf(spec.rotationJoint);
        if (jointIndex < 0) {{
          return null;
        }}
        const mapping = frameSourceMapping(frame, Number(frame.frameIndex) || 0);
        const frameIndexA = Math.max(0, Math.min(smplGlobalOrientations.length - 1, mapping.sourceIndexA));
        const frameIndexB = Math.max(0, Math.min(smplGlobalOrientations.length - 1, mapping.sourceIndexB));
        const orientationA = smplGlobalOrientations[frameIndexA]?.[jointIndex];
        const orientationB = smplGlobalOrientations[frameIndexB]?.[jointIndex] ?? orientationA;
        if (!orientationA || !orientationB) {{
          return null;
        }}
        const referenceFrameA = referenceFrames[frameIndexA];
        const referenceFrameB = referenceFrames[frameIndexB] ?? referenceFrameA;
        if (!referenceFrameA || !referenceFrameB) {{
          return null;
        }}
        const alpha = Math.max(0, Math.min(1, Number(mapping.sourceAlpha) || 0));
        const interpolateReferenceJoint = (name) => {{
          const start = referenceFrameA[name];
          const end = referenceFrameB[name] ?? start;
          if (!Array.isArray(start) || start.length < 3 || !Array.isArray(end) || end.length < 3) {{
            return null;
          }}
          return new THREE.Vector3(
            Number(start[0]) * (1 - alpha) + Number(end[0]) * alpha,
            Number(start[1]) * (1 - alpha) + Number(end[1]) * alpha,
            Number(start[2]) * (1 - alpha) + Number(end[2]) * alpha
          );
        }};
        const rawStart = interpolateReferenceJoint(spec.start);
        const rawEnd = interpolateReferenceJoint(spec.end);
        if (!rawStart || !rawEnd) {{
          return null;
        }}
        const orientation = orientationA.clone().slerp(
          orientationB,
          alpha
        );
        const projectPerpendicular = (vector, axis) => vector
          .clone()
          .addScaledVector(axis, -vector.dot(axis));
        const rawAxis = rawEnd.clone().sub(rawStart).normalize();
        const localAxis = spec.localAxis === "y"
          ? new THREE.Vector3(0, 1, 0)
          : spec.localAxis === "z"
            ? new THREE.Vector3(0, 0, 1)
            : new THREE.Vector3(1, 0, 0);
        const rawRotationReference = projectPerpendicular(
          localAxis.applyQuaternion(orientation),
          rawAxis
        );
        if (rawRotationReference.lengthSq() <= 1e-8) return null;
        // Map the body frame first, then minimally align the bone. Projecting
        // an elbow/shoulder reference onto a nearly parallel forearm created
        // arbitrary axial flips even when the SMPL rotation was continuous.
        const bodyQuaternion = (joint) => {{
          const left = joint("left_shoulder"), right = joint("right_shoulder");
          const pelvis = joint("pelvis"), neck = joint("neck");
          if (!left || !right || !pelvis || !neck) return null;
          const up = neck.clone().sub(pelvis).normalize();
          const side = projectPerpendicular(right.clone().sub(left), up);
          if (side.lengthSq() <= 1e-8) return null;
          side.normalize();
          const forward = new THREE.Vector3().crossVectors(side, up).normalize();
          return new THREE.Quaternion().setFromRotationMatrix(new THREE.Matrix4().makeBasis(side, up, forward));
        }};
        const rawBody = bodyQuaternion(interpolateReferenceJoint);
        const cleanedBody = bodyQuaternion((name) => frame.joints[name]
          ? new THREE.Vector3(...frame.joints[name]) : null);
        if (!rawBody || !cleanedBody) return null;
        const bodyRotation = cleanedBody.multiply(rawBody.invert());
        const cleanedAxis = new THREE.Vector3(...frame.joints[spec.end])
          .sub(new THREE.Vector3(...frame.joints[spec.start])).normalize();
        const mappedAxis = rawAxis.clone().applyQuaternion(bodyRotation);
        const reconciledReference = rawRotationReference.normalize()
          .applyQuaternion(bodyRotation)
          .applyQuaternion(new THREE.Quaternion().setFromUnitVectors(mappedAxis, cleanedAxis));
        const sourcePoint = frame.joints[spec.end];
        const referencePoint = [
          Number(sourcePoint[0]) + reconciledReference.x,
          Number(sourcePoint[1]) + reconciledReference.y,
          Number(sourcePoint[2]) + reconciledReference.z,
        ];
        const worldOrigin = toWorldPoint(
          sourcePoint,
          frameTranslation,
          fixedRoot,
          true,
          spec.end
        );
        const worldReference = toWorldPoint(
          referencePoint,
          frameTranslation,
          fixedRoot,
          true,
          spec.end
        );
        const direction = worldReference.sub(worldOrigin);
        return direction.lengthSq() > 1e-8 ? direction.normalize() : null;
      }}

      function hideProceduralBody() {{
        pelvisMesh.visible = false;
        coreShellMesh.visible = false;
        for (const mesh of spineMeshes) {{
          mesh.visible = false;
        }}
        abdomenMesh.visible = false;
        chestMesh.visible = false;
        upperChestMesh.visible = false;
        leftShoulderMassMesh.visible = false;
        rightShoulderMassMesh.visible = false;
        clavicleMesh.visible = false;
        headMesh.visible = false;
        for (const node of limbNodes) {{
          node.mesh.visible = false;
        }}
      }}

      let connectedSkeletonHidden = false;
      let comparisonOverlayHidden = false;

      function hideConnectedSkeleton() {{
        if (connectedSkeletonHidden) {{
          hideComparisonOverlay();
          return;
        }}
        for (const entry of skeletonLines) {{
          entry.line.visible = false;
        }}
        for (const entry of skeletonSurfaces) {{
          entry.mesh.visible = false;
        }}
        for (const entry of jointNodeMeshes) {{
          entry.mesh.visible = false;
        }}
        connectedSkeletonHidden = true;
        hideComparisonOverlay();
      }}

      function hideComparisonOverlay() {{
        if (comparisonOverlayHidden) {{
          return;
        }}
        for (const entry of comparisonLines) {{
          entry.line.visible = false;
        }}
        for (const entry of comparisonNodeMeshes) {{
          entry.mesh.visible = false;
        }}
        for (const entry of comparisonBodyMeshes) {{
          entry.mesh.visible = false;
        }}
        comparisonOverlayHidden = true;
      }}

      function updateConnectedSkeleton(frame, frameTranslation) {{
        connectedSkeletonHidden = false;
        for (const entry of skeletonLines) {{
          if (wearHumanoidParityEnabled) {{
            entry.line.visible = false;
            continue;
          }}
          const points = entry.jointNames
            .map((jointName) => frame.joints[jointName]
              ? toWorldPoint(frame.joints[jointName], frameTranslation, fixedRoot, true, jointName)
              : null)
            .filter((point) => point != null);
          if (points.length < 2) {{
            entry.line.visible = false;
            continue;
          }}
          entry.line.visible = true;
          entry.line.geometry.setFromPoints(points);
          entry.line.geometry.computeBoundingSphere();
        }}
        for (const entry of skeletonSurfaces) {{
          if (wearHumanoidParityEnabled) {{
            entry.mesh.visible = false;
            continue;
          }}
          const points = entry.jointNames
            .map((jointName) => frame.joints[jointName]
              ? toWorldPoint(frame.joints[jointName], frameTranslation, fixedRoot, true, jointName)
              : null)
            .filter((point) => point != null);
          if (points.length < 2) {{
            entry.mesh.visible = false;
            continue;
          }}
          const curve = new THREE.CatmullRomCurve3(points);
          const profile = chainProfileDimensions(entry.jointNames);
          const nextGeometry = new THREE.ExtrudeGeometry(
            buildProfileShape(profile.width, profile.depth),
            {{
              steps: Math.max(8, points.length * 4),
              bevelEnabled: false,
              extrudePath: curve,
            }}
          );
          entry.mesh.visible = true;
          entry.mesh.geometry.dispose();
          entry.mesh.geometry = nextGeometry;
        }}
        for (const entry of jointNodeMeshes) {{
          const point = frame.joints[entry.jointName]
            ? toWorldPoint(frame.joints[entry.jointName], frameTranslation, fixedRoot, true, entry.jointName)
            : null;
          if (!point) {{
            entry.mesh.visible = false;
            continue;
          }}
          const jointCaps = wearHumanoidGeometry.jointCaps ?? {{}};
          const capScale = entry.jointName.includes("hip")
            ? Number(jointCaps.hip)
            : entry.jointName.includes("knee")
              ? Number(jointCaps.knee)
              : entry.jointName.includes("elbow")
                ? Number(jointCaps.elbow)
                : entry.jointName.includes("ankle")
                  ? Number(jointCaps.ankle)
                  : Number.NaN;
          if (wearHumanoidParityEnabled && !Number.isFinite(capScale)) {{
            entry.mesh.visible = false;
            continue;
          }}
          entry.mesh.visible = true;
          entry.mesh.position.copy(point);
          const scale = wearHumanoidParityEnabled
            ? capScale
            : entry.jointName === "head"
            ? 0.028
            : entry.jointName === "pelvis"
              ? 0.022
              : 0.011;
          entry.mesh.scale.setScalar(scale);
        }}
      }}

      function updateComparisonOverlay(frame, frameTranslation) {{
        if ((!showComparisonOverlay && !showRawComparisonOverlay) || !frame) {{
          hideComparisonOverlay();
          return;
        }}
        comparisonOverlayHidden = false;
        const savedShowComparisonOverlay = showComparisonOverlay;
        const savedShowRawComparisonOverlay = showRawComparisonOverlay;
        showComparisonOverlay = false;
        showRawComparisonOverlay = false;
        updateSceneForFrame(frame);
        for (const entry of comparisonBodyMeshes) {{
          const source = entry.sourceMesh;
          const target = entry.mesh;
          target.visible = source.visible;
          target.position.copy(source.position);
          target.quaternion.copy(source.quaternion);
          target.scale.copy(source.scale);
          if (target.geometry) {{
            target.geometry.dispose();
          }}
          target.geometry = source.geometry.clone();
        }}
        showComparisonOverlay = savedShowComparisonOverlay;
        showRawComparisonOverlay = savedShowRawComparisonOverlay;
        comparisonOverlayHidden = false;
        for (const entry of comparisonLines) {{
          const points = entry.jointNames
            .map((jointName) => frame.joints[jointName]
              ? toWorldPoint(frame.joints[jointName], frameTranslation, fixedRoot, true, jointName)
              : null)
            .filter((point) => point != null);
          if (points.length < 2) {{
            entry.line.visible = false;
            continue;
          }}
          entry.line.visible = true;
          entry.line.geometry.setFromPoints(points);
          entry.line.geometry.computeBoundingSphere();
        }}
        for (const entry of comparisonNodeMeshes) {{
          const point = frame.joints[entry.jointName]
            ? toWorldPoint(frame.joints[entry.jointName], frameTranslation, fixedRoot, true, entry.jointName)
            : null;
          if (!point) {{
            entry.mesh.visible = false;
            continue;
          }}
          entry.mesh.visible = true;
          entry.mesh.position.copy(point);
          entry.mesh.scale.setScalar(entry.jointName === "head" ? 0.022 : 0.009);
        }}
      }}

    function getFrameJointWorld(frame, frameTranslation, jointName) {{
      const point = frame.joints[jointName];
      return point ? toWorldPoint(point, frameTranslation, fixedRoot, true, jointName) : null;
    }}

    function getCameraFitDistance() {{
      const bounds = getCachedSceneBounds(fixedRoot);
      const width = Math.max(0.001, bounds.maxX - bounds.minX);
      const height = Math.max(0.001, bounds.maxY - bounds.minY);
      const depth = Math.max(0.001, bounds.maxZ - bounds.minZ);
      const verticalFov = THREE.MathUtils.degToRad(perspectiveCamera.fov);
      const horizontalFov = 2 * Math.atan(Math.tan(verticalFov * 0.5) * perspectiveCamera.aspect);
      const boundingRadius = Math.sqrt(width * width + height * height + depth * depth) * 0.5;
      const fitHeightDistance = boundingRadius / Math.tan(verticalFov * 0.5);
      const fitWidthDistance = boundingRadius / Math.tan(horizontalFov * 0.5);
      return Math.max(0.7, fitHeightDistance, fitWidthDistance);
    }}

    let bakedMeshFitCache = new WeakMap();
    let bakedMeshProjectionCache = new WeakMap();
    function setWearNativeFootGeometry(value) {{
      activeNativeFootGeometry = wearValidateNativeFootGeometry(value);
      bakedMeshFitCache = new WeakMap();
      bakedMeshProjectionCache = new WeakMap();
    }}
    function bakedMeshFitPoints(frames) {{
      wearBindClipDimensions(frames);
      if (bakedMeshFitCache.has(frames)) return bakedMeshFitCache.get(frames);
      if (wearStableFrames !== frames) {{
        wearStableFrames = frames;
        wearStableSidesByFrame = wearBuildStableSidesByFrame();
        wearStableBodyAxesByFrame = wearBuildStableBodyAxesByFrame();
      }}
      const points = [];
      frames.forEach((frame, index) => {{
        const joints = Object.fromEntries(Object.entries(frame.joints ?? {{}})
          .map(([name, point]) => [name, new THREE.Vector3(...point)]));
        const sides = new Map(wearStableSidesByFrame?.[index] ?? []);
        for (const side of ["left", "right"]) {{
          const key = `${{side}}_elbow->${{side}}_wrist`;
          if (frame.boneSides?.[key]) sides.set(key, new THREE.Vector3(...frame.boneSides[key]));
        }}
        wearApplyExportedSoleSides(frame, sides);
        wearApplyInferredGraspSides(joints, sides, playbackState.sharedObject?.inferredGrasp);
        const mesh = wearBuildHumanoid(joints, sides, wearStableBodyAxesByFrame?.[index], playbackState.footRestPitchRadians ?? {{}}, frame.shoeOrientation ?? {{}});
        points.push(...(mesh?.vertices ?? Object.values(joints)));
      }});
      // Fit the complete clip, including plate edges, pads and fixed anchors.
      // Use each part separately so a long bar does not inflate the side view.
      for (const item of playbackState.equipmentScene?.objects ?? []) {{
        const corners = [];
        for (const part of item.parts) {{
          const box = new THREE.Box3().setFromPoints([
            new THREE.Vector3(...part.start), new THREE.Vector3(...part.end),
          ]);
          if (part.shape !== "box") box.expandByScalar(part.radius);
          for (const x of [box.min.x, box.max.x])
            for (const y of [box.min.y, box.max.y])
              for (const z of [box.min.z, box.max.z]) corners.push(new THREE.Vector3(x, y, z));
        }}
        for (const pose of item.poses) {{
          const rotation = new THREE.Quaternion(...pose.quaternionXYZW).normalize();
          const translation = new THREE.Vector3(...pose.translation);
          for (const corner of corners) points.push(corner.clone().applyQuaternion(rotation).add(translation));
        }}
        if (item.tetherAnchor) {{
          const anchor = new THREE.Vector3(...item.tetherAnchor);
          points.push(anchor.clone().addScalar(.05), anchor.clone().addScalar(-.05));
        }}
      }}
      bakedMeshFitCache.set(frames, points);
      return points;
    }}

    function fitBakedWearOrthographicFrustum(bounds, camera, aspect, margin = 1.12) {{
      // Fit the ortho window to joints projected onto the camera plane, not the
      // world bounding sphere. A sphere or world AABB around a long thin pose
      // (rollout, plank, get-up) leaves most of the frame empty and trips
      // blank-frame QA even though the skeleton rendered.
      camera.updateMatrixWorld(true);
      const right = new THREE.Vector3().setFromMatrixColumn(camera.matrixWorld, 0);
      const camUp = new THREE.Vector3().setFromMatrixColumn(camera.matrixWorld, 1);
      if (right.lengthSq() > 1e-12) {{
        right.normalize();
      }}
      if (camUp.lengthSq() > 1e-12) {{
        camUp.normalize();
      }}
      const center = bounds.center;
      // Fit once per configured scene. Orbiting must not change model scale.
      // A new review configuration creates new bounds and receives a fresh fit.
      const cachedFit = bakedMeshProjectionCache.get(bounds);
      let maxRight = 0.001;
      let maxUp = 0.001;
      let sampled = false;
      const fitPoints = cachedFit ? [] : [...bakedMeshFitPoints(playbackState.frames ?? [])];
      if (!cachedFit && bakedWearGrid.visible) {{
        const halfSize = (bakedWearGrid.userData.framingSize ?? bakedWearGrid.scale.x) * 0.5;
        for (const x of [-halfSize, halfSize]) {{
          for (const z of [-halfSize, halfSize]) {{
            fitPoints.push(new THREE.Vector3(
              bakedWearGrid.position.x + x, bakedWearGrid.position.y, bakedWearGrid.position.z + z
            ));
          }}
        }}
      }}
      for (const point of fitPoints) {{
          sampled = true;
          const offsetX = point.x - center.x;
          const offsetY = point.y - center.y;
          const offsetZ = point.z - center.z;
          maxRight = Math.max(maxRight, Math.abs(offsetX * right.x + offsetY * right.y + offsetZ * right.z));
          maxUp = Math.max(maxUp, Math.abs(offsetX * camUp.x + offsetY * camUp.y + offsetZ * camUp.z));
      }}
      if (cachedFit) {{
        maxRight = cachedFit.maxRight;
        maxUp = cachedFit.maxUp;
        sampled = true;
      }}
      if (!sampled) {{
        const corners = [
          new THREE.Vector3(bounds.minX, bounds.minY, bounds.minZ),
          new THREE.Vector3(bounds.minX, bounds.minY, bounds.maxZ),
          new THREE.Vector3(bounds.minX, bounds.maxY, bounds.minZ),
          new THREE.Vector3(bounds.minX, bounds.maxY, bounds.maxZ),
          new THREE.Vector3(bounds.maxX, bounds.minY, bounds.minZ),
          new THREE.Vector3(bounds.maxX, bounds.minY, bounds.maxZ),
          new THREE.Vector3(bounds.maxX, bounds.maxY, bounds.minZ),
          new THREE.Vector3(bounds.maxX, bounds.maxY, bounds.maxZ),
        ];
        for (const corner of corners) {{
          const offset = corner.sub(center);
          maxRight = Math.max(maxRight, Math.abs(offset.dot(right)));
          maxUp = Math.max(maxUp, Math.abs(offset.dot(camUp)));
        }}
      }}
      if (!cachedFit) {{
        bakedMeshProjectionCache.set(bounds, {{ maxRight, maxUp }});
      }}
      let halfWidth = maxRight * margin;
      let halfHeight = maxUp * margin;
      const safeAspect = Math.max(0.001, aspect);
      halfHeight = Math.max(halfHeight, halfWidth / safeAspect);
      halfWidth = halfHeight * safeAspect;
      camera.left = -halfWidth;
      camera.right = halfWidth;
      camera.bottom = -halfHeight;
      camera.top = halfHeight;
      camera.near = 0.01;
      camera.far = Math.max(1.0, bounds.radius * 9.0);
      camera.zoom = Math.max(120, zoom) / 240;
      camera.updateProjectionMatrix();
    }}

    function bakedWearFocusCameraBasis() {{
      const sinYaw = Math.sin(yaw), cosYaw = Math.cos(yaw);
      const sinPitch = Math.sin(pitch), cosPitch = Math.cos(pitch);
      const direction = new THREE.Vector3(
        -sinYaw * cosPitch,
        -sinPitch,
        -cosYaw * cosPitch
      ).normalize();
      // Horizontal camera lateral axis from the yaw alone. Deriving it from
      // cross(direction, up) degenerates at top-down pitches, which is exactly
      // where a plan view of the foot is requested.
      const right = new THREE.Vector3(cosYaw, 0.0, -sinYaw);
      if (right.lengthSq() <= 1e-12) right.set(1.0, 0.0, 0.0);
      right.normalize();
      const up = new THREE.Vector3().crossVectors(right, direction);
      if (up.lengthSq() <= 1e-12) up.copy(axisZ);
      up.normalize();
      return {{ direction, right, up }};
    }}

    function bakedWearFocusFootPoints(focus) {{
      const frame = activeRenderFrame;
      const joints = frame?.joints ?? null;
      if (!joints) return null;
      const targetName = focus.jointName;
      const side = targetName.startsWith("left_") ? "left"
        : targetName.startsWith("right_") ? "right" : null;
      if (!side) return null;
      const otherSide = side === "left" ? "right" : "left";
      const vector = (name) => {{
        const point = joints[name];
        return Array.isArray(point) && point.length >= 3 && point.every(Number.isFinite)
          ? new THREE.Vector3(Number(point[0]), Number(point[1]), Number(point[2]))
          : null;
      }};
      const ankle = vector(`${{side}}_ankle`) ?? vector(`${{side}}_foot`);
      const foot = vector(`${{side}}_foot`) ?? ankle;
      if (!ankle || !foot) return null;
      const knee = vector(`${{side}}_knee`);
      const otherPoints = [vector(`${{otherSide}}_ankle`), vector(`${{otherSide}}_foot`)]
        .filter(Boolean);
      const footLength = Math.max(ankle.distanceTo(foot), 0.06);
      const includeRadius = Math.max(0.16, footLength * 1.9);
      const points = [ankle.clone(), foot.clone()];
      if (knee) {{
        const shin = knee.clone().sub(ankle);
        const shinLength = Math.max(shin.length(), 1e-6);
        const shinReach = Math.min(shinLength, Math.max(0.08, footLength * 1.15));
        points.push(ankle.clone().addScaledVector(shin, shinReach / shinLength));
      }}
      // The rendered wear mesh is authoritative: select its world-space
      // vertices by nearest real ankle/foot joint so the framed region can
      // never be a hand or the opposite foot of the same color.
      const position = wearExactGeometry?.attributes?.position;
      const footVertices = [];
      const shinVertices = [];
      let vertexCount = 0;
      if (position && position.count > 0) {{
        const vertex = new THREE.Vector3();
        const targetChain = [
          ["ankle", ankle], ["foot", foot], ["knee", knee],
        ].filter((entry) => entry[1]);
        for (let index = 0; index < position.count; index += 1) {{
          vertex.fromBufferAttribute(position, index);
          if (otherPoints.length > 0 && Math.min(
            ...otherPoints.map((other) => vertex.distanceToSquared(other))
          ) < vertex.distanceToSquared(ankle)) {{
            continue;
          }}
          const ankleDistance = vertex.distanceTo(ankle);
          if (ankleDistance > includeRadius) continue;
          let nearest = "ankle", nearestDistance = Number.POSITIVE_INFINITY;
          for (const [name, point] of targetChain) {{
            const distance = vertex.distanceToSquared(point);
            if (distance < nearestDistance) {{ nearest = name; nearestDistance = distance; }}
          }}
          // Keep only the shin segment adjacent to the ankle; the full
          // lower leg would dominate the foot-focused frame.
          if (nearest === "knee" && ankleDistance > footLength * 1.35) continue;
          points.push(vertex.clone());
          vertexCount += 1;
          (nearest === "knee" ? shinVertices : footVertices).push(vertex.clone());
        }}
      }}
      if (footVertices.length === 0) return null;
      return {{
        points, footVertices, shinVertices, vertexCount, ankle, foot, knee, otherPoints,
      }};
    }}

    function bakedWearFocusFraming(focus) {{
      const region = bakedWearFocusFootPoints(focus);
      if (!region) return null;
      const basis = bakedWearFocusCameraBasis();
      const center = new THREE.Box3().setFromPoints(region.points).getCenter(new THREE.Vector3());
      let minRight = Number.POSITIVE_INFINITY, maxRight = Number.NEGATIVE_INFINITY;
      let minUp = Number.POSITIVE_INFINITY, maxUp = Number.NEGATIVE_INFINITY;
      let minDepth = Number.POSITIVE_INFINITY, maxDepth = Number.NEGATIVE_INFINITY;
      for (const point of region.points) {{
        const offset = point.clone().sub(center);
        const rightOffset = offset.dot(basis.right);
        const upOffset = offset.dot(basis.up);
        const depthOffset = offset.dot(basis.direction);
        minRight = Math.min(minRight, rightOffset);
        maxRight = Math.max(maxRight, rightOffset);
        minUp = Math.min(minUp, upOffset);
        maxUp = Math.max(maxUp, upOffset);
        minDepth = Math.min(minDepth, depthOffset);
        maxDepth = Math.max(maxDepth, depthOffset);
      }}
      center
        .addScaledVector(basis.right, (minRight + maxRight) * 0.5)
        .addScaledVector(basis.up, (minUp + maxUp) * 0.5);
      const halfRight = Math.max(0.001, (maxRight - minRight) * 0.5 * focus.paddingScale);
      const halfUp = Math.max(0.001, (maxUp - minUp) * 0.5 * focus.paddingScale);
      const depth = Math.max(0.001, maxDepth - minDepth);
      return {{
        ...basis, center, halfRight, halfUp, depth,
        radius: Math.hypot(halfRight, halfUp), region,
      }};
    }}

    function bakedWearFocusProjection() {{
      const framing = bakedWearFocusLastFraming;
      if (!bakedWearFocus || !framing) return null;
      const toNdc = (point) => {{
        const offset = point.clone().sub(framing.center);
        return [
          offset.dot(framing.right) / framing.halfWidth,
          offset.dot(framing.up) / framing.halfHeight,
        ];
      }};
      const joints = activeRenderFrame?.joints ?? {{}};
      const world = {{}};
      const ndc = {{}};
      for (const name of [
        "left_ankle", "left_foot", "right_ankle", "right_foot",
        "left_hand", "right_hand", "left_knee", "right_knee",
      ]) {{
        const point = joints[name];
        if (Array.isArray(point) && point.length >= 3 && point.every(Number.isFinite)) {{
          world[name] = new THREE.Vector3(Number(point[0]), Number(point[1]), Number(point[2]));
          ndc[name] = toNdc(world[name]);
        }}
      }}
      // Identity evidence: every framed vertex must be nearest to the target
      // limb chain, never to a hand or the opposite foot.
      const identityNames = [
        "left_ankle", "left_foot", "left_knee", "right_ankle", "right_foot", "right_knee",
      ].filter((name) => world[name]);
      const nearestJointCounts = {{}};
      for (const point of framing.region.points) {{
        let bestName = null, bestDistance = Number.POSITIVE_INFINITY;
        for (const name of identityNames) {{
          const distance = point.distanceToSquared(world[name]);
          if (distance < bestDistance) {{ bestDistance = distance; bestName = name; }}
        }}
        if (bestName) nearestJointCounts[bestName] = (nearestJointCounts[bestName] ?? 0) + 1;
      }}
      const regionWorldBox = new THREE.Box3().setFromPoints(framing.region.points);
      const regionSize = regionWorldBox.getSize(new THREE.Vector3());
      const regionNdc = framing.region.points.map(toNdc);
      const box = {{
        minX: Math.min(...regionNdc.map((entry) => entry[0])),
        maxX: Math.max(...regionNdc.map((entry) => entry[0])),
        minY: Math.min(...regionNdc.map((entry) => entry[1])),
        maxY: Math.max(...regionNdc.map((entry) => entry[1])),
      }};
      // The reported foot box is the actual rendered target-foot mesh
      // subset (nearest-rendered-joint identity), not joint positions.
      const footNdc = framing.region.footVertices.map(toNdc);
      const footBox = {{
        minX: Math.min(...footNdc.map((entry) => entry[0])),
        maxX: Math.max(...footNdc.map((entry) => entry[0])),
        minY: Math.min(...footNdc.map((entry) => entry[1])),
        maxY: Math.max(...footNdc.map((entry) => entry[1])),
      }};
      const width = Math.max(1, viewport.clientWidth);
      const height = Math.max(1, viewport.clientHeight);
      const toPixels = ([x, y]) => [(x * 0.5 + 0.5) * width, (0.5 - y * 0.5) * height];
      return {{
        focusJoint: bakedWearFocus.jointName,
        targetSide: bakedWearFocus.jointName.startsWith("left_") ? "left"
          : bakedWearFocus.jointName.startsWith("right_") ? "right" : null,
        paddingScale: bakedWearFocus.paddingScale,
        vertexCount: framing.region.vertexCount,
        jointNdc: ndc,
        jointWorld: Object.fromEntries(
          Object.entries(world).map(([name, point]) => [name, point.toArray()])
        ),
        jointPixels: Object.fromEntries(
          Object.entries(ndc).map(([name, entry]) => [name, toPixels(entry)])
        ),
        nearestJointCounts,
        regionWorldSize: regionSize.toArray(),
        regionCentroidWorld: regionWorldBox.getCenter(new THREE.Vector3()).toArray(),
        targetAnkleFootDistance: framing.region.ankle.distanceTo(framing.region.foot),
        regionBoxNdc: box,
        regionBoxPixels: {{
          minX: (box.minX * 0.5 + 0.5) * width,
          maxX: (box.maxX * 0.5 + 0.5) * width,
          minY: (0.5 - box.maxY * 0.5) * height,
          maxY: (0.5 - box.minY * 0.5) * height,
        }},
        footMeshVertexCount: framing.region.footVertices.length,
        shinMeshVertexCount: framing.region.shinVertices.length,
        footMeshBoxNdc: footBox,
        footMeshBoxPixels: {{
          minX: (footBox.minX * 0.5 + 0.5) * width,
          maxX: (footBox.maxX * 0.5 + 0.5) * width,
          minY: (0.5 - footBox.maxY * 0.5) * height,
          maxY: (0.5 - footBox.minY * 0.5) * height,
        }},
        bboxInsideFrame: box.minX > -1 && box.maxX < 1 && box.minY > -1 && box.maxY < 1,
        footBoxInsideFrame: footBox.minX > -1 && footBox.maxX < 1
          && footBox.minY > -1 && footBox.maxY < 1,
        edgeMarginNdc: Math.min(box.minX + 1, 1 - box.maxX, box.minY + 1, 1 - box.maxY),
        footEdgeMarginNdc: Math.min(
          footBox.minX + 1, 1 - footBox.maxX, footBox.minY + 1, 1 - footBox.maxY
        ),
        image: {{ width, height }},
      }};
    }}

    function updateCamera() {{
      if (renderingBakedWearPayload && bakedWearReviewBounds) {{
        if (bakedWearFocus) {{
          const focusFraming = bakedWearFocusFraming(bakedWearFocus);
          if (focusFraming) {{
            const focusDistance = Math.max(
              0.4, focusFraming.radius * 3.4 + focusFraming.depth * 1.2
            );
            bakedWearCamera.position.copy(focusFraming.center)
              .addScaledVector(focusFraming.direction, -focusDistance);
            bakedWearCamera.up.copy(axisY);
            bakedWearCamera.lookAt(focusFraming.center);
            const focusAspect = viewport.clientWidth / Math.max(1, viewport.clientHeight);
            const safeAspect = Math.max(0.001, focusAspect);
            let focusHalfWidth = focusFraming.halfRight;
            let focusHalfHeight = focusFraming.halfUp;
            focusHalfHeight = Math.max(focusHalfHeight, focusHalfWidth / safeAspect);
            focusHalfWidth = focusHalfHeight * safeAspect;
            bakedWearCamera.left = -focusHalfWidth;
            bakedWearCamera.right = focusHalfWidth;
            bakedWearCamera.bottom = -focusHalfHeight;
            bakedWearCamera.top = focusHalfHeight;
            bakedWearCamera.near = 0.01;
            bakedWearCamera.far = focusDistance + focusFraming.depth * 4.0 + 1.0;
            bakedWearCamera.zoom = 1.0;
            bakedWearCamera.updateProjectionMatrix();
            bakedWearFocusLastFraming = {{
              ...focusFraming, halfWidth: focusHalfWidth, halfHeight: focusHalfHeight,
            }};
            return;
          }}
        }}
        bakedWearFocusLastFraming = null;
        const bounds = bakedWearReviewBounds;
        const distance = Math.max(0.25, bounds.radius * 4.2);
        const horizontalDistance = Math.cos(pitch) * distance;
        cameraTarget.copy(bounds.center);
        bakedWearCamera.position.copy(cameraTarget)
          .addScaledVector(axisX, Math.sin(yaw) * horizontalDistance)
          .addScaledVector(axisZ, Math.cos(yaw) * horizontalDistance)
          .addScaledVector(axisY, Math.sin(pitch) * distance);
        bakedWearCamera.up.copy(axisY);
        bakedWearCamera.lookAt(cameraTarget);
        const aspect = viewport.clientWidth / Math.max(1, viewport.clientHeight);
        fitBakedWearOrthographicFrustum(bounds, bakedWearCamera, aspect);
        return;
      }}
      const zoomScale = 240 / Math.max(120, zoom);
      const framingMargin = vlmReviewStyle ? 1.05 : 1.28;
      const distance = getCameraFitDistance() * zoomScale * framingMargin;
      const horizontalDistance = Math.cos(pitch) * distance;
      refreshSceneBasis();
      perspectiveCamera.position.copy(cameraTarget)
        .addScaledVector(sceneRight, Math.sin(yaw) * horizontalDistance)
        .addScaledVector(sceneForward, Math.cos(yaw) * horizontalDistance)
        .addScaledVector(sceneUp, Math.sin(pitch) * distance);
      perspectiveCamera.up.copy(sceneUp);
      perspectiveCamera.lookAt(cameraTarget);
    }}

    function limitedRigTangent(previous, current, following, quaternion, smoothLimiter) {{
      const dot = (a, b) => a.reduce((sum, v, i) => sum + v * b[i], 0);
      if (quaternion) {{
        previous = previous.map(v => v * (dot(previous, current) < 0 ? -1 : 1));
        following = following.map(v => v * (dot(following, current) < 0 ? -1 : 1));
      }}
      let incoming = current.map((v, i) => v - previous[i]);
      let outgoing = current.map((v, i) => following[i] - v);
      if (quaternion) {{
        const a = dot(incoming, current), b = dot(outgoing, current);
        incoming = incoming.map((v, i) => v - a * current[i]);
        outgoing = outgoing.map((v, i) => v - b * current[i]);
      }}
      if (dot(incoming, outgoing) <= 0) return current.map(() => 0);
      const tangent = incoming.map((v, i) => (v + outgoing[i]) / 2);
      const limit = 2 * Math.min(Math.hypot(...incoming), Math.hypot(...outgoing));
      const scale = Math.min(1, limit / Math.max(Math.hypot(...tangent), 1e-12));
      const alignment = smoothLimiter ? Math.min(1, dot(incoming, outgoing) /
        Math.max(Math.hypot(...incoming) * Math.hypot(...outgoing), 1e-12)) : 1;
      return tangent.map(v => v * scale * alignment);
    }}

    const rigSplineCache = new WeakMap();
    function rigSpline(rig, quaternion) {{
      const wrap = playbackState.loopable;
      const contactFootTracks = rig.contactFootTracks ?? null;
      let cache = rigSplineCache.get(rig);
      if (cache?.wrap === wrap && cache.contactFootTracks === contactFootTracks
          && cache.supportContract === rig.supportJointTracks
          && cache.materialContract === rig.materialFrames) return cache;
      const roots = rig.coordinates.map(row => row.slice(0, 3));
      const rotations = rig.rotationJointNames.map((name, j) => rig.coordinates.map(row => quaternion(row, 3 + j * 3).toArray()));
      const tangents = (track, isQuaternion, trackWrap = wrap) => track.map((row, i) => limitedRigTangent(
        track[trackWrap ? (i - 1 + track.length) % track.length : Math.max(0, i - 1)], row,
        track[trackWrap ? (i + 1) % track.length : Math.min(track.length - 1, i + 1)], isQuaternion,
        rig.interpolation === 'limited_quaternion_hermite_v2'));
      let materialFrames = null;
      if (Object.prototype.hasOwnProperty.call(rig, 'materialFrames')) {{
        const binding = rig.materialFrames, count = rig.coordinates.length;
        const keys = ['left_ankle->left_foot', 'right_ankle->right_foot'];
        const vector = row => Array.isArray(row) && row.length === 3 && row.every(Number.isFinite);
        if (!binding || binding.version !== 1 || !Array.isArray(binding.referenceCoordinates)
            || binding.referenceCoordinates.length !== count
            || binding.referenceCoordinates.some(row => !Array.isArray(row) || row.length !== rig.coordinates[0].length || !row.every(Number.isFinite))
            || !binding.referenceBoneSides || Object.keys(binding.referenceBoneSides).length !== 2
            || keys.some(key => !Array.isArray(binding.referenceBoneSides[key])
              || binding.referenceBoneSides[key].length !== count || binding.referenceBoneSides[key].some(row => !vector(row))))
          throw new Error('Malformed materialFrames v1');
        const bindings = binding.stationaryLocalBindings ?? {{}};
        if (typeof bindings !== 'object' || Array.isArray(bindings) || Object.keys(bindings).some(key => !keys.includes(key)))
          throw new Error('Malformed stationaryLocalBindings');
        for (const key of keys) {{
          const occupied = new Set();
          if (bindings[key] != null && !Array.isArray(bindings[key])) throw new Error('Malformed stationaryLocalBindings');
          for (const episode of bindings[key] ?? []) {{
            const frames = episode.activeFrames;
            if (!Number.isInteger(episode.startFrame) || !Number.isInteger(episode.endFrame)
                || episode.startFrame < 0 || episode.endFrame >= count || episode.endFrame < episode.startFrame
                || !Array.isArray(frames) || frames.length < 2
                || frames.some((frame, i) => !Number.isInteger(frame) || frame < episode.startFrame || frame > episode.endFrame
                  || (i > 0 && frame <= frames[i-1]) || occupied.has(frame))
                || !vector(episode.localSideAxis) || Math.hypot(...episode.localSideAxis) < 1e-8)
              throw new Error('Malformed stationary local material binding');
            frames.forEach(frame => occupied.add(frame));
          }}
        }}
        const referenceRotations = rig.rotationJointNames.map((name, j) => binding.referenceCoordinates.map(row => quaternion(row, 3+j*3).toArray()));
        for (let frame = 0; frame < count; frame++) {{
          const world = [];
          for (const index of rig.order) {{
            const j = rig.rotationJointNames.indexOf(rig.jointNames[index]);
            const local = j < 0 ? new THREE.Quaternion() : new THREE.Quaternion(...referenceRotations[j][frame]);
            world[index] = rig.parents[index] < 0 ? local : world[rig.parents[index]].clone().multiply(local);
          }}
          for (const key of keys) {{
            const foot = rig.jointNames.indexOf(key.split('->')[1]);
            if (foot < 0 || !world[foot]) throw new Error('materialFrames missing foot chain');
            const direction = new THREE.Vector3(...rig.offsets[foot]).applyQuaternion(world[foot]).normalize();
            const side = new THREE.Vector3(...binding.referenceBoneSides[key][frame]);
            if (side.addScaledVector(direction, -side.dot(direction)).length() < 1e-8)
              throw new Error('Degenerate material reference side');
          }}
        }}
        for (const key of keys) {{
          const direction = new THREE.Vector3(...rig.offsets[rig.jointNames.indexOf(key.split('->')[1])]).normalize();
          for (const episode of bindings[key] ?? []) {{
            const side = new THREE.Vector3(...episode.localSideAxis);
            if (side.addScaledVector(direction, -side.dot(direction)).length() < 1e-8)
              throw new Error('Degenerate stationary local material side');
          }}
        }}
        materialFrames = {{binding, referenceRotations,
          rotationTangents: referenceRotations.map(track => tangents(track, true)),
          sideTangents: Object.fromEntries(keys.map(key => [key, tangents(binding.referenceBoneSides[key], false)]))}};
      }}
      let contactFeet = null;
      let supportJointTracks = null;
      if (rig.supportJointTracks != null) {{
        const source = rig.supportJointTracks;
        const count = rig.coordinates.length;
        if (source.version !== 1 || source.source !== 'validated_stationary_body_support'
            || Object.keys(source).some(key => !['version', 'source', 'joints'].includes(key))
            || !source.joints || typeof source.joints !== 'object' || Array.isArray(source.joints)) {{
          throw new Error('supportJointTracks has an unsupported or malformed contract');
        }}
        supportJointTracks = {{}};
        for (const [name, track] of Object.entries(source.joints)) {{
          if (!rig.jointNames.includes(name) || !track || !Array.isArray(track.episodeIds)
              || Object.keys(track).some(key => key !== 'episodeIds')
              || track.episodeIds.length !== count
              || track.episodeIds.some(id => id !== null && (typeof id !== 'string' || !id))) {{
            throw new Error(`supportJointTracks has malformed episode identity for ${{name}}`);
          }}
          supportJointTracks[name] = track.episodeIds;
        }}
      }}
      if (contactFootTracks != null) {{
        const contactVersion = contactFootTracks.version;
        if (!['key_preserving', 'continuous'].includes(contactFootTracks.projectionMode ?? 'key_preserving')) {{
          throw new Error('Unsupported native contact projectionMode');
        }}
        if (![1, 2].includes(contactVersion) || !contactFootTracks.left && !contactFootTracks.right
            || (contactVersion === 2 && !activeNativeFootGeometry)) {{
          throw new Error('contactFootTracks has an unsupported or malformed version');
        }}
        const count = rig.coordinates.length;
        // Legacy v1 contact tracks are geometry-free and must not depend on the
        // wear binding. Only the v2 native material sampler consumes the
        // canonical foot scale, so keep that dependency scoped to v2.
        let canonicalFootScale = null;
        if (contactVersion === 2) {{
          wearBindClipDimensions(playbackState.frames);
          canonicalFootScale = Math.max(
            wearStableBodyProportions.hipWidth * .98,
            wearStableBodyProportions.shoulderWidth * .58,
          );
          if (!Number.isFinite(canonicalFootScale) || canonicalFootScale < 0) {{
            throw new Error('Native material contact has no valid canonical rig foot scale');
          }}
        }}
        const trianglesForMesh = mesh => mesh.faces.flatMap(face => {{
          const indices = face.indices;
          if (indices.length === 3) return [indices];
          if (indices.length === 4) return [[indices[0], indices[1], indices[2]], [indices[0], indices[2], indices[3]]];
          throw new Error('Native shoe mesh has unsupported face topology');
        }});
        const canonicalNativeShoeTriangles = (() => {{
          const result = [];
          for (const lower of [0, 8]) for (let corner = 0; corner < 8; corner++) {{
            const next = (corner + 1) % 8;
            const a = lower + corner, b = lower + 8 + corner;
            const c = lower + 8 + next, d = lower + next;
            result.push([a, b, c], [a, c, d]);
          }}
          for (let corner = 0; corner < 8; corner++) {{
            const next = (corner + 1) % 8;
            result.push([24, corner, next], [25, 16 + next, 16 + corner]);
          }}
          return result;
        }})();
        const validateNativeBinding = (side, episode, sideAxes, directions, footLength) => {{
          const sideGeometry = activeNativeFootGeometry?.sides?.[side];
          if (!sideGeometry || episode.triangleIndex >= 48) throw new Error(`${{side}} episode has no valid native shoe triangle`);
          const vector = values => new THREE.Vector3(...values);
          for (let frame = episode.startFrame; frame <= episode.endFrame; frame++) {{
            const forward = vector(directions[frame]).normalize();
            const lateral = vector(sideAxes[frame]).addScaledVector(forward, -vector(sideAxes[frame]).dot(forward)).normalize();
            const up = lateral.clone().cross(forward).normalize();
            const ankle = new THREE.Vector3(0, 0, 0);
            const foot = forward.clone().multiplyScalar(footLength);
            const mesh = wearPhysicalShoeMesh(
              ankle, foot, {{ forward, side: lateral, up }}, canonicalFootScale, sideGeometry);
            const triangles = trianglesForMesh(mesh);
            const renderedTriangles = new Set(triangles.map(indices => [...indices].sort((a, b) => a - b).join(',')));
            if (triangles.length !== 48 || canonicalNativeShoeTriangles.some(indices =>
              !renderedTriangles.has([...indices].sort((a, b) => a - b).join(',')))) {{
              throw new Error('Native shoe mesh triangle topology changed');
            }}
            const triangle = canonicalNativeShoeTriangles[episode.triangleIndex];
            const point = new THREE.Vector3();
            for (let i = 0; i < 3; i++) point.addScaledVector(mesh.vertices[triangle[i]], episode.barycentric[i]);
            const scale = episode.referenceLengthMeters / footLength;
            const expected = [point.dot(forward) * scale, point.dot(lateral) * scale, point.dot(up) * scale];
            if (expected.some((value, axis) => Math.abs(value - episode.materialOffsetLocalMeters[axis]) > 2e-5)) {{
              throw new Error(`${{side}} episode material offset does not match its native shoe triangle+barycentric binding`);
            }}
          }}
        }};
        const scalarTangents = values => tangents(values.map(value => [value]), false);
        contactFeet = {{}};
        for (const side of ['left', 'right']) {{
          const source = contactFootTracks[side];
          if (source == null) continue;
          if (!Array.isArray(source.active) || source.active.length !== count
              || source.active.some(value => typeof value !== 'boolean')
              || !Array.isArray(source.directions) || source.directions.length !== count
              || source.directions.some(row => !Array.isArray(row) || row.length !== 3
                || row.some(value => !Number.isFinite(value)))) {{
            throw new Error(`${{side}} contact foot track has incompatible or non-finite frame data`);
          }}
          if (contactVersion === 1 && (!Array.isArray(source.toes) || source.toes.length !== count
              || source.toes.some(row => !Array.isArray(row) || row.length !== 3 || row.some(value => !Number.isFinite(value))))) {{
            throw new Error(`${{side}} contact foot track has incompatible or non-finite frame data`);
          }}
          const directions = source.directions.map(row => {{
            const length = Math.hypot(...row);
            if (!Number.isFinite(length) || length <= 1e-9 || Math.abs(length - 1) > 1e-4) {{
              throw new Error(`${{side}} contact foot directions must be normalized`);
            }}
            return row.map(value => value / length);
          }});
          const rawYaw = directions.map(direction => Math.atan2(direction[0], direction[2]));
          const yawSource = wrap ? rawYaw.concat(rawYaw, rawYaw) : rawYaw;
          let previousYaw = null;
          const yaw = yawSource.map(value => {{
            if (previousYaw != null) {{
              while (value - previousYaw > Math.PI) value -= 2 * Math.PI;
              while (value - previousYaw < -Math.PI) value += 2 * Math.PI;
            }}
            previousYaw = value;
            return value;
          }});
          const pitch = directions.map(direction => Math.atan2(
            direction[1], Math.hypot(direction[0], direction[2])));
          const jointNames = [`${{side}}_hip`, `${{side}}_knee`, `${{side}}_ankle`, `${{side}}_foot`];
          if (jointNames.some(name => !rig.jointNames.includes(name))) {{
            throw new Error(`${{side}} contact foot track requires a complete leg chain`);
          }}
          const kneeIndex = rig.jointNames.indexOf(`${{side}}_knee`);
          const ankleIndex = rig.jointNames.indexOf(`${{side}}_ankle`);
          const footIndex = rig.jointNames.indexOf(`${{side}}_foot`);
          const legLengths = [kneeIndex, ankleIndex, footIndex].map(index =>
            Math.hypot(...rig.offsets[index]));
          if (legLengths.some(length => !Number.isFinite(length) || length <= 1e-9)) {{
            throw new Error(`${{side}} fixed-rig leg lengths are invalid`);
          }}
          const yawTrack = yaw.map(value => [value]), pitchTrack = pitch.map(value => [value]);
          const track = {{
            version: contactVersion,
            active: source.active,
            yaw,
            yawTrack,
            yawTangents: tangents(yawTrack, false, false),
            yawOffset: wrap ? count : 0,
            pitch,
            pitchTrack,
            pitchTangents: scalarTangents(pitch),
            thighLength: legLengths[0],
            shinLength: legLengths[1],
            footLength: legLengths[2],
          }};
          if (contactVersion === 1) {{
            track.toes = source.toes;
            track.toeTangents = tangents(source.toes, false);
          }} else {{
            if (!Array.isArray(source.anchorIds) || source.anchorIds.length !== count
                || !Array.isArray(source.episodes) || !Array.isArray(source.sideAxes) || source.sideAxes.length !== count
                || source.sideAxes.some(row => !Array.isArray(row) || row.length !== 3 || row.some(value => !Number.isFinite(value)))) {{
              throw new Error(`${{side}} v2 contact track is missing identity, episode, or side-axis data`);
            }}
            const sideAxes = source.sideAxes.map((row, frame) => {{
              const axis = new THREE.Vector3(...row), magnitude = axis.length();
              if (!Number.isFinite(magnitude) || magnitude <= 1e-9 || Math.abs(magnitude - 1) > 1e-4) {{
                throw new Error(`${{side}} contact side axes must be normalized`);
              }}
              // Side hints follow the producer's stored material forward
              // authority. Project onto its perpendicular plane exactly as the
              // shared native frame (and wear_exact_mesh.js) does instead of
              // rejecting a representable pair whose serialized direction
              // drifted from the authored axis. Perpendicular inputs are
              // byte-identical after projection.
              const forward = new THREE.Vector3(...directions[frame]);
              const lateral = axis.clone().addScaledVector(forward, -axis.dot(forward));
              const lateralLength = lateral.length();
              if (!Number.isFinite(lateralLength) || lateralLength <= 1e-6) {{
                throw new Error(`${{side}} contact side axes must not be parallel to direction`);
              }}
              return lateral.divideScalar(lateralLength).toArray();
            }});
            const episodes = source.episodes.map((episode, index) => {{
              const integer = value => Number.isInteger(value);
              const vector = value => Array.isArray(value) && value.length === 3 && value.every(Number.isFinite);
              if (!episode || !integer(episode.startFrame) || !integer(episode.endFrame)
                  || episode.startFrame < 0 || episode.endFrame >= count || episode.startFrame > episode.endFrame
                  || (index > 0 && episode.startFrame <= source.episodes[index - 1].endFrame)
                  || typeof episode.anchorId !== 'string' || !episode.anchorId
                  || !['forefoot', 'heel', 'full_sole'].includes(episode.regionRole)
                  || !['stationary', 'verticalOnly'].includes(episode.mode)
                  || episode.primitiveId !== `wearShoe:${{side}}_ankle->${{side}}_foot`
                  || !integer(episode.triangleIndex) || episode.triangleIndex < 0 || episode.triangleIndex >= 48
                  || !Array.isArray(episode.barycentric) || episode.barycentric.length !== 3
                  || episode.barycentric.some(value => !Number.isFinite(value) || value < 0)
                  || Math.abs(episode.barycentric.reduce((sum, value) => sum + value, 0) - 1) > 1e-6
                  || !vector(episode.materialOffsetLocalMeters)
                  || !Number.isFinite(episode.referenceLengthMeters) || episode.referenceLengthMeters <= 0) {{
                throw new Error(`${{side}} contact episode ${{index}} is malformed`);
              }}
              if (episode.mode === 'stationary') {{
                if (!vector(episode.targetWorld)) throw new Error(`${{side}} stationary episode needs targetWorld`);
              }} else {{
                if (episode.targetWorld !== undefined || !vector(episode.surfaceNormal)
                    || !Number.isFinite(episode.planeOffsetMeters)) throw new Error(`${{side}} verticalOnly episode needs a plane and no targetWorld`);
                const normalLength = Math.hypot(...episode.surfaceNormal);
                if (Math.abs(normalLength - 1) > 1e-4) throw new Error(`${{side}} verticalOnly surface normal must be normalized`);
              }}
              validateNativeBinding(side, episode, sideAxes, directions, legLengths[2]);
              return episode;
            }});
            const episodeByFrame = Array(count).fill(null);
            for (const episode of episodes) for (let frame = episode.startFrame; frame <= episode.endFrame; frame++) {{
              if (episodeByFrame[frame] != null || source.anchorIds[frame] !== episode.anchorId) throw new Error(`${{side}} contact episode mapping is overlapping or inconsistent`);
              episodeByFrame[frame] = episode;
            }}
            for (let frame = 0; frame < count; frame++) {{
              if (source.active[frame] !== (episodeByFrame[frame] != null)
                  || (!source.active[frame] && source.anchorIds[frame] != null)) throw new Error(`${{side}} active frame lacks exactly one episode`);
            }}
            track.episodes = episodes;
            track.episodeByFrame = episodeByFrame;
            track.anchorIds = source.anchorIds;
            track.sideAxes = sideAxes;
            // Shared rolling-interval evaluation needs the same calibrated
            // native shoe geometry and foot scale Python sampling uses.
            track.footScale = canonicalFootScale;
            track.sideGeometry = activeNativeFootGeometry?.sides?.[side] ?? null;
            track.sideAxisTangents = tangents(sideAxes, false);
          }}
          contactFeet[side] = track;
        }}
      }}
      cache = {{wrap, materialFrames, materialContract: rig.materialFrames, contactFootTracks, contactFeet, supportContract: rig.supportJointTracks, supportJointTracks, roots, rotations,
        rootTangents: tangents(roots, false), rotationTangents: rotations.map(track => tangents(track, true))}};
      rigSplineCache.set(rig, cache);
      return cache;
    }}

    function rigHermite(track, tangents, first, last, t, quaternion) {{
      const a = track[first], b = track[last], ma = tangents[first], mb = tangents[last];
      const sign = quaternion && a.reduce((sum, v, i) => sum + v * b[i], 0) < 0 ? -1 : 1;
      const result = a.map((v, i) => (2*t*t*t-3*t*t+1)*v + (t*t*t-2*t*t+t)*ma[i]
        + (-2*t*t*t+3*t*t)*b[i]*sign + (t*t*t-t*t)*mb[i]*sign);
      const norm = quaternion ? Math.max(Math.hypot(...result), 1e-12) : 1;
      return result.map(v => v / norm);
    }}

    const mirroredLegSourceAuthorityCache = new WeakMap();
    function mirroredLegSourceAuthority(rig, quaternion) {{
      const cached = mirroredLegSourceAuthorityCache.get(rig);
      if (cached?.coordinates === rig.coordinates && cached?.offsets === rig.offsets
          && cached?.tracks === rig.contactFootTracks) return cached.value;
      const slots = new Map(rig.rotationJointNames.map((name, i) => [name, 3 + i * 3]));
      const points = [];
      let value = true;
      for (let frame = 0; frame < rig.coordinates.length && value; frame++) {{
        const row = rig.coordinates[frame], world = [];
        for (const index of rig.order) {{
          const slot = slots.get(rig.jointNames[index]);
          const local = slot == null ? new THREE.Quaternion() : quaternion(row, slot);
          world[index] = rig.parents[index] < 0 ? local : world[rig.parents[index]].clone().multiply(local);
          points[index] = rig.parents[index] < 0
            ? new THREE.Vector3(...row.slice(0, 3))
            : new THREE.Vector3(...rig.offsets[index]).applyQuaternion(world[index]).add(points[rig.parents[index]]);
        }}
        const leftHip = rig.jointNames.indexOf('left_hip'), rightHip = rig.jointNames.indexOf('right_hip');
        if (leftHip < 0 || rightHip < 0) {{ value = false; break; }}
        const normal = points[rightHip].clone().sub(points[leftHip]);
        if (normal.length() <= 1e-9) {{ value = false; break; }}
        normal.normalize();
        const reconstructed = new Map([[leftHip, points[leftHip]], [rightHip, points[rightHip]]]);
        for (const part of [['knee', 'hip'], ['ankle', 'knee'], ['foot', 'ankle']]) {{
          const left = rig.jointNames.indexOf(`left_${{part[0]}}`);
          const leftParent = rig.jointNames.indexOf(`left_${{part[1]}}`);
          const right = rig.jointNames.indexOf(`right_${{part[0]}}`);
          const rightParent = rig.jointNames.indexOf(`right_${{part[1]}}`);
          if (Math.min(left, leftParent, right, rightParent) < 0) {{ value = false; break; }}
          const leftBone = points[left].clone().sub(points[leftParent]);
          const rightBone = points[right].clone().sub(points[rightParent]);
          rightBone.addScaledVector(normal, -2 * rightBone.dot(normal));
          if (!Object.hasOwn(rig, "materialPhaseTrack")) {{
            if (leftBone.distanceTo(rightBone) > 5e-4) {{ value = false; break; }}
            continue;
          }}
          const length = (leftBone.length() + rightBone.length()) / 2;
          const shared = leftBone.add(rightBone).multiplyScalar(0.5);
          if (shared.length() <= 1e-9) {{ value = false; break; }}
          shared.setLength(length);
          const reconstructedLeft = reconstructed.get(leftParent).clone().add(shared);
          const reconstructedRight = reconstructed.get(rightParent).clone().add(shared)
            .addScaledVector(normal, -2 * shared.dot(normal));
          if (points[left].distanceTo(reconstructedLeft) > 5e-4
              || points[right].distanceTo(reconstructedRight) > 5e-4) {{ value = false; break; }}
          reconstructed.set(left, reconstructedLeft);
          reconstructed.set(right, reconstructedRight);
        }}
      }}
      mirroredLegSourceAuthorityCache.set(rig, {{
        coordinates: rig.coordinates, offsets: rig.offsets,
        tracks: rig.contactFootTracks, value}});
      return value;
    }}
    // Keep in sync with sample_rig_pose_coordinates and Android projectNeckSocket.
    function projectRigNeckSocket(rig, slots, rotations) {{
      const [neck, head, left, right] = ['neck', 'head', 'left_collar', 'right_collar']
        .map(name => rig.jointNames.indexOf(name));
      if (Math.min(neck, head, left, right) < 0 || !slots.has('neck') ||
          !slots.has('head') || rig.parents[head] !== neck) return;
      const parent = rig.parents[neck];
      const parentRotation = parent < 0 ? new THREE.Quaternion() : rotations[parent];
      const siblings = rig.parents[left] === parent && rig.parents[right] === parent;
      const collar = i => new THREE.Vector3(...rig.offsets[i])
        .applyQuaternion(siblings ? rotations[i] : parentRotation);
      const a = collar(left), b = collar(right);
      const lateral = b.clone().sub(a);
      const width = lateral.length();
      if (width <= 1e-12) return;
      lateral.multiplyScalar(1 / width);
      const center = a.add(b).multiplyScalar(0.5).dot(lateral);
      const oldNeck = new THREE.Vector3(...rig.offsets[neck]).applyQuaternion(rotations[neck]);
      const component = oldNeck.dot(lateral), limit = 0.0599 * width;
      if (Math.abs(component - center) <= limit) return;
      const length = new THREE.Vector3(...rig.offsets[neck]).length();
      if (length <= 1e-12) return;
      const clamp = THREE.MathUtils.clamp;
      const corrected = clamp(center + clamp(component - center, -limit, limit), -length, length);
      const direction = oldNeck.clone().addScaledVector(lateral, -component);
      if (direction.length() <= 1e-12) {{
        const local = lateral.clone().applyQuaternion(parentRotation.clone().invert()).toArray();
        let basis = 0;
        for (let i = 1; i < 3; i++) if (Math.abs(local[i]) < Math.abs(local[basis])) basis = i;
        const axis = new THREE.Vector3().setComponent(basis, 1).applyQuaternion(parentRotation);
        direction.crossVectors(lateral, axis);
      }}
      const target = direction.normalize()
        .multiplyScalar(Math.sqrt(Math.max(length * length - corrected * corrected, 0)))
        .addScaledVector(lateral, corrected).normalize();
      const delta = new THREE.Quaternion().setFromUnitVectors(oldNeck.normalize(), target);
      const affected = new Set([neck]);
      for (const index of rig.order) {{
        if (index !== head && affected.has(rig.parents[index])) affected.add(index);
        if (affected.has(index)) rotations[index].premultiply(delta);
      }}
    }}

    function interpolateFixedRig(rig, first, last, alpha) {{
      const a = rig.coordinates[first], b = rig.coordinates[last];
      if (!a || !b) return null;
      const slots = new Map(rig.rotationJointNames.map((name, i) => [name, 3 + i * 3]));
      const rotations = [], positions = [], joints = {{}};
      const quaternion = (values, slot) => {{
        const axis = new THREE.Vector3(...values.slice(slot, slot + 3));
        const angle = axis.length();
        return angle < 1e-12 ? new THREE.Quaternion() : new THREE.Quaternion().setFromAxisAngle(axis.multiplyScalar(1 / angle), angle);
      }};
      const useHermite = ['limited_quaternion_hermite_v1', 'limited_quaternion_hermite_v2'].includes(rig.interpolation);
      const phase = Object.hasOwn(rig, "materialPhaseTrack")
        ? sampleSerializedMaterialPhase(rig.materialPhaseTrack, first + alpha,
            playbackState.loopable, rig.coordinates.length, 3 + 4 * slots.size) : null;
      const spline = useHermite || rig.contactFootTracks != null || Object.prototype.hasOwnProperty.call(rig, 'materialFrames') ? rigSpline(rig, quaternion) : null;
      const sampleIsExactKey = Math.abs(alpha) <= 1e-12;
      // Serialized order is parent-first, independent of external joint order.
      for (const index of rig.order) {{
        const name = rig.jointNames[index], parent = rig.parents[index];
        const slot = slots.get(name);
        const rotationIndex = slot == null ? -1 : (slot - 3) / 3;
        const phaseSlot = 3 + 4 * rotationIndex;
        const local = slot == null ? new THREE.Quaternion()
          : phase ? new THREE.Quaternion(...phase.slice(phaseSlot, phaseSlot + 4)) : useHermite
          ? new THREE.Quaternion(...rigHermite(spline.rotations[rotationIndex], spline.rotationTangents[rotationIndex], first, last, alpha, true))
          : quaternion(a, slot).slerp(quaternion(b, slot), alpha);
        rotations[index] = parent < 0 ? local : rotations[parent].clone().multiply(local);
      }}
      projectRigNeckSocket(rig, slots, rotations);
      for (const index of rig.order) {{
        const name = rig.jointNames[index], parent = rig.parents[index];
        positions[index] = parent < 0
          ? (phase ? new THREE.Vector3(...phase.slice(0, 3))
                   : useHermite ? new THREE.Vector3(...rigHermite(spline.roots, spline.rootTangents, first, last, alpha, false))
                    : new THREE.Vector3(...a.slice(0, 3)).lerp(new THREE.Vector3(...b.slice(0, 3)), alpha))
          : new THREE.Vector3(...rig.offsets[index]).applyQuaternion(rotations[index]).add(positions[parent]);
        joints[name] = positions[index].toArray();
      }}
      const originalJoints = {{ ...joints }};
      const contactSideAxes = {{}};
      const materialBaseline = {{}};
      if (spline?.materialFrames) {{
        const material = spline.materialFrames, referenceWorld = [];
        for (const index of rig.order) {{
          const slot = slots.get(rig.jointNames[index]), j = slot == null ? -1 : (slot-3)/3;
          const local = slot == null ? new THREE.Quaternion() : useHermite
            ? new THREE.Quaternion(...rigHermite(material.referenceRotations[j], material.rotationTangents[j], first, last, alpha, true))
            : quaternion(material.binding.referenceCoordinates[first], slot).slerp(quaternion(material.binding.referenceCoordinates[last], slot), alpha);
          referenceWorld[index] = rig.parents[index] < 0 ? local : referenceWorld[rig.parents[index]].clone().multiply(local);
        }}
        for (const side of ['left', 'right']) {{
          const key = `${{side}}_ankle->${{side}}_foot`, foot = rig.jointNames.indexOf(`${{side}}_foot`);
          if (foot < 0 || !referenceWorld[foot]) throw new Error('materialFrames missing foot chain');
          const track = material.binding.referenceBoneSides[key];
          let local = useHermite ? new THREE.Vector3(...rigHermite(track, material.sideTangents[key], first, last, alpha, false))
            : new THREE.Vector3(...track[first]).lerp(new THREE.Vector3(...track[last]), alpha);
          local.applyQuaternion(referenceWorld[foot].clone().invert());
          for (const episode of material.binding.stationaryLocalBindings?.[key] ?? []) {{
            const position = first + alpha;
            if (position >= episode.startFrame && position <= episode.endFrame && episode.activeFrames.includes(first)
                && (alpha === 0 || episode.activeFrames.includes(last))) local = new THREE.Vector3(...episode.localSideAxis);
          }}
          const axis = local.applyQuaternion(rotations[foot]);
          const forward = new THREE.Vector3(...rig.offsets[foot]).applyQuaternion(rotations[foot]).normalize();
          axis.addScaledVector(forward, -axis.dot(forward));
          if (!Number.isFinite(axis.length()) || axis.length() < 1e-8) throw new Error('Degenerate material frame');
          materialBaseline[side] = axis.normalize();
          contactSideAxes[key] = axis.toArray();
        }}
      }}
      const originalMaterialSide = (side, fallback) => {{
        if (materialBaseline[side]) return materialBaseline[side].clone();
        const current = playbackState.frames?.[first], next = playbackState.frames?.[last];
        const orientation = current?.shoeOrientation && next?.shoeOrientation
          ? interpolateShoeOrientation(current, next, alpha)[side]?.side : null;
        const boneSide = current?.boneSides && next?.boneSides
          ? interpolateBoneSides(current, next, originalJoints, alpha)[`${{side}}_ankle->${{side}}_foot`] : null;
        return orientation || boneSide ? new THREE.Vector3(...(orientation ?? boneSide)) : fallback.clone();
      }};
      // Python's legacy native v2 sampler fades between-key contact projection with
      // 16*a^2*(1-a)^2 so the correction meets preserved keys with zero slope.
      // Continuous-contact producers already retract keys onto the manifold;
      // their correction fades only with contact activity, not at every key.
      const nativeContactProjectionWeight = (track, exactKey) => {{
        const smooth = alpha * alpha * (3 - 2 * alpha);
        const bothActive = track.active[first] && track.active[last];
        const raw = bothActive ? 1
          : track.active[first] ? 1 - smooth : track.active[last] ? smooth : 0;
        if (track.version !== 2 || exactKey || raw <= 0
            || rig.contactFootTracks?.projectionMode === 'continuous') return raw;
        return raw * 16 * alpha * alpha * (1 - alpha) * (1 - alpha);
      }};
      // Support continuity is separate from material-point identity: adjacent
      // evidence-qualified height-only episodes share one rolling interval.
      const sameNativeRollingInterval = (firstEpisode, lastEpisode) => {{
        if (!firstEpisode || !lastEpisode) return false;
        if (firstEpisode === lastEpisode) {{
          return firstEpisode.mode === 'verticalOnly'
            && typeof firstEpisode.supportIntervalId === 'string'
            && firstEpisode.supportIntervalId.length > 0;
        }}
        if (firstEpisode.mode !== 'verticalOnly' || lastEpisode.mode !== 'verticalOnly') return false;
        if (!firstEpisode.supportIntervalId
            || firstEpisode.supportIntervalId !== lastEpisode.supportIntervalId) return false;
        if (lastEpisode.startFrame !== firstEpisode.endFrame + 1) return false;
        const leftNormal = firstEpisode.surfaceNormal, rightNormal = lastEpisode.surfaceNormal;
        if (!Array.isArray(leftNormal) || !Array.isArray(rightNormal)) return false;
        const dot = leftNormal[0] * rightNormal[0] + leftNormal[1] * rightNormal[1]
          + leftNormal[2] * rightNormal[2];
        return Math.abs(Math.abs(dot) - 1) <= 1e-6
          && Math.abs(firstEpisode.planeOffsetMeters - lastEpisode.planeOffsetMeters) <= 1e-6;
      }};
      // Anchor identity alone does not grant interval ownership: a stationary
      // point can become height-only while retaining its material identity.
      // Match Python's _native_interval_contact_mask and Android's gate for
      // both direct projection and mirrored propagation.
      const sameNativeContactInterval = (track, firstIndex, lastIndex) => {{
        const start = track.episodeByFrame[firstIndex], end = track.episodeByFrame[lastIndex];
        if (!start || !end || start.mode !== end.mode) return false;
        const startAnchor = track.anchorIds[firstIndex], endAnchor = track.anchorIds[lastIndex];
        const sharedAnchor = startAnchor != null && endAnchor != null && startAnchor === endAnchor;
        if (start.mode !== 'verticalOnly') return sharedAnchor;
        const a = new THREE.Vector3(...start.surfaceNormal), b = new THREE.Vector3(...end.surfaceNormal);
        const samePlane = (a.distanceTo(b) <= 1e-6
            && Math.abs(start.planeOffsetMeters - end.planeOffsetMeters) <= 1e-6)
          || (a.clone().add(b).length() <= 1e-6
            && Math.abs(start.planeOffsetMeters + end.planeOffsetMeters) <= 1e-6);
        if (!samePlane) return false;
        return start === end
          || (start.startFrame === end.startFrame && start.endFrame === end.endFrame)
          || sameNativeRollingInterval(start, end) || sharedAnchor;
      }};
      const rollingSolePoint = (track, episode, ankle, toe, sideAxis) => {{
        const forward = toe.clone().sub(ankle).normalize();
        const mesh = wearPhysicalShoeMesh(
          ankle, toe,
          {{ forward, side: sideAxis,
             up: new THREE.Vector3().crossVectors(sideAxis, forward).normalize() }},
          track.footScale, track.sideGeometry);
        const point = wearLowestRegionSolePoint(
          mesh, ankle, toe, sideAxis, episode.regionRole,
          new THREE.Vector3(...episode.surfaceNormal));
        if (!point) throw new Error('rolling interval has no admissible sole point');
        return point;
      }};
      if (spline?.contactFeet) {{
        for (const side of ['left', 'right']) {{
          const track = spline.contactFeet[side];
          if (!track) continue;
          if (alpha <= 1e-12 && track.version === 1) continue;
          const startActive = track.active[first], endActive = track.active[last];
          const weight = phase && track.version === 2 && !sampleIsExactKey
            && !(startActive && endActive && sameNativeContactInterval(track, first, last))
            ? 0 : nativeContactProjectionWeight(track, sampleIsExactKey);
          if (weight <= 0) continue;
          let goalToe = null;
          let yawFirst = first + track.yawOffset, yawLast = last + track.yawOffset;
          if (spline.wrap && last <= first) yawLast += track.yawTrack.length / 3;
          const yaw = rigHermite(track.yawTrack, track.yawTangents, yawFirst, yawLast, alpha, false)[0];
          const pitch = rigHermite(track.pitchTrack, track.pitchTangents, first, last, alpha, false)[0];
          const targetDirection = new THREE.Vector3(
            Math.cos(pitch) * Math.sin(yaw), Math.sin(pitch), Math.cos(pitch) * Math.cos(yaw));
          const hip = new THREE.Vector3(...joints[`${{side}}_hip`]);
          const knee = new THREE.Vector3(...joints[`${{side}}_knee`]);
          const sourceAnkle = new THREE.Vector3(...joints[`${{side}}_ankle`]);
          const sourceToe = new THREE.Vector3(...joints[`${{side}}_foot`]);
          let toe = sourceToe.clone();
          const sourceDirection = sourceToe.clone().sub(sourceAnkle);
          if (sourceDirection.length() <= 1e-9) throw new Error(`${{side}} sampled contact foot direction is zero`);
          sourceDirection.normalize();
          // Phase FK owns fractional material orientation, not anchor placement.
          const phaseOwnsContactFrame = phase && spline.materialFrames
            && track.version === 2 && !sampleIsExactKey;
          if (phaseOwnsContactFrame) targetDirection.copy(sourceDirection);
          const direction = sourceDirection.multiplyScalar(1 - weight)
            .addScaledVector(targetDirection, weight);
          if (direction.length() <= 1e-9) throw new Error(`${{side}} contact foot direction is undefined`);
          direction.normalize();
          let ankle;
          let materialPivot = null;
          let protectedEpisodeId = null;
          if (track.version === 2) {{
            const firstEpisode = track.episodeByFrame[first], lastEpisode = track.episodeByFrame[last];
            if (startActive && endActive && !sameNativeContactInterval(track, first, last)
                && rig.contactFootTracks?.projectionMode !== 'continuous') continue;
            const episode = startActive ? firstEpisode : lastEpisode;
            if (!episode) throw new Error(`${{side}} active contact has no bound episode`);
            const kneeName = `${{side}}_knee`;
            const supportIds = spline.supportJointTracks?.[kneeName];
            protectedEpisodeId = supportIds && (sampleIsExactKey
              ? (supportIds[first] || null)
              : (supportIds[first] && supportIds[first] === supportIds[last] ? supportIds[first] : null));
            if (sampleIsExactKey && !protectedEpisodeId) {{
              if (!spline.materialFrames) contactSideAxes[`${{side}}_ankle->${{side}}_foot`] = new THREE.Vector3(...track.sideAxes[first]).toArray();
              continue;
            }}
            const sampledSideRaw = new THREE.Vector3(...rigHermite(track.sideAxes, track.sideAxisTangents, first, last, alpha, false));
            if (phaseOwnsContactFrame) sampledSideRaw.copy(originalMaterialSide(side, sampledSideRaw));
            const sampledSide = sampledSideRaw.clone();
            const sourceFootDirection = sourceToe.clone().sub(sourceAnkle).normalize();
            const baselineTrackSide = sampledSideRaw.clone().addScaledVector(
              targetDirection, -sampledSideRaw.dot(targetDirection)).normalize();
            const baselineSide = originalMaterialSide(side, baselineTrackSide);
            baselineSide.addScaledVector(sourceFootDirection, -baselineSide.dot(sourceFootDirection));
            if (baselineSide.length() <= 1e-9) throw new Error(`${{side}} original material frame is degenerate`);
            baselineSide.normalize();
            const materialDirection = protectedEpisodeId || alpha <= 1e-12 ? sourceFootDirection : direction;
            sampledSide.addScaledVector(materialDirection, -sampledSide.dot(materialDirection));
            if (sampledSide.length() <= 1e-9) throw new Error(`${{side}} contact side axis is undefined at sample`);
            sampledSide.normalize();
            if (protectedEpisodeId) {{
              sampledSide.multiplyScalar(weight).addScaledVector(baselineSide, 1 - weight);
              if (sampledSide.length() <= 1e-9) throw new Error(`${{side}} blended material frame is degenerate`);
              sampledSide.normalize();
            }}
            const rawAnkle = new THREE.Vector3(...joints[`${{side}}_ankle`]);
            const up = new THREE.Vector3().crossVectors(sampledSide, materialDirection).normalize();
            const ratio = track.footLength / episode.referenceLengthMeters;
            const local = episode.materialOffsetLocalMeters.map(value => value * ratio);
            const rollingInterval = !sampleIsExactKey
              && sameNativeRollingInterval(firstEpisode, lastEpisode)
              && track.sideGeometry && track.footScale;
            let materialPoint;
            if (rollingInterval) {{
              // Evaluate the actual lowest admissible sole point on the
              // sampled shoe at this fractional frame. No fixed XYZ anchor and
              // no flattened sole normal is imposed; the source orientation is
              // preserved by the rigid shoe construction and the active point
              // is restricted to the episode's anatomical sole region, exactly
              // like Python's native_lowest_admissible_sole_point.
              materialPoint = rollingSolePoint(
                track, episode, rawAnkle, sourceToe, sampledSide);
            }} else {{
              const offset = materialDirection.clone().multiplyScalar(local[0])
                .addScaledVector(sampledSide, local[1]).addScaledVector(up, local[2]);
              materialPoint = rawAnkle.clone().add(offset);
            }}
            let target;
            if (episode.mode === 'stationary') target = new THREE.Vector3(...episode.targetWorld);
            else target = materialPoint.clone().addScaledVector(new THREE.Vector3(...episode.surfaceNormal),
              episode.planeOffsetMeters - new THREE.Vector3(...episode.surfaceNormal).dot(materialPoint));
            const targetPoint = materialPoint.clone().lerp(target, weight);
            if (protectedEpisodeId) {{
              const fixedKnee = new THREE.Vector3(...joints[kneeName]);
              const firstLength = fixedKnee.distanceTo(rawAnkle);
              const secondLength = rawAnkle.distanceTo(materialPoint);
              const reach = targetPoint.clone().sub(fixedKnee), distance = reach.length();
              if (!(distance > 1e-9 && distance >= Math.abs(firstLength - secondLength) - 1e-8
                  && distance <= firstLength + secondLength + 1e-8)) {{
                throw new Error(`${{side}} supported native contact is unreachable with fixed knee`);
              }}
              const axis = reach.multiplyScalar(1 / distance);
              const along = (firstLength * firstLength - secondLength * secondLength + distance * distance) / (2 * distance);
              const heightSquared = firstLength * firstLength - along * along;
              if (heightSquared < -1e-8) throw new Error(`${{side}} supported native contact has invalid knee geometry`);
              const sourceAxis = materialPoint.clone().sub(fixedKnee).normalize();
              const pole = rawAnkle.clone().sub(fixedKnee).addScaledVector(sourceAxis,
                -rawAnkle.clone().sub(fixedKnee).dot(sourceAxis));
              if (pole.length() <= 1e-9) throw new Error(`${{side}} supported native contact has undefined knee pole`);
              pole.normalize();
              const cross = sourceAxis.clone().cross(axis);
              const sine = cross.length(), cosine = Math.max(-1, Math.min(1, sourceAxis.dot(axis)));
              let transported = pole;
              if (sine > 1e-8) {{
                const turnAxis = cross.multiplyScalar(1 / sine);
                transported = pole.clone().multiplyScalar(cosine)
                  .add(turnAxis.clone().cross(pole).multiplyScalar(sine))
                  .addScaledVector(turnAxis, turnAxis.dot(pole) * (1 - cosine));
              }}
              const bend = transported.addScaledVector(axis, -transported.dot(axis));
              if (bend.length() <= 1e-9) throw new Error(`${{side}} supported native contact has undefined knee plane`);
              bend.normalize();
              const newAnkle = fixedKnee.clone().addScaledVector(axis, along)
                .addScaledVector(bend, Math.sqrt(Math.max(heightSquared, 0)));
              const from = materialPoint.clone().sub(rawAnkle).normalize();
              const to = targetPoint.clone().sub(newAnkle).normalize();
              const turn = new THREE.Quaternion().setFromUnitVectors(from, to);
              const distal = new THREE.Vector3(...joints[`${{side}}_foot`]).sub(rawAnkle).applyQuaternion(turn);
              ankle = newAnkle;
              toe.copy(newAnkle).add(distal);
              sampledSide.applyQuaternion(turn);
              // The protected knee stays fixed, but the projected distal pose
              // still owns the ankle and foot, matching the Python support
              // projection instead of leaving the stored key untouched.
              joints[`${{side}}_foot`] = toe.toArray();
              joints[`${{side}}_ankle`] = ankle.toArray();
            }} else {{
              // Legacy v2 projection mirrors the Python frame blend: the raw
              // foot heading and the sampled material heading, plus the raw and
              // sampled side axes, are mixed with the same projection weight.
              // At zero weight this reconstructs the raw key pose exactly, so
              // the contact correction fades out instead of jumping frames.
              const targetLateral = sampledSideRaw.clone().addScaledVector(
                targetDirection, -sampledSideRaw.dot(targetDirection));
              if (targetLateral.length() <= 1e-9) throw new Error(`${{side}} contact side axis is undefined at sample`);
              targetLateral.normalize();
              const rawLateral = baselineSide.clone();
              if (rawLateral.length() <= 1e-9) throw new Error(`${{side}} contact side axis is degenerate against the sampled foot direction`);
              rawLateral.normalize();
              const blendedForward = direction;
              const blendedLateral = rawLateral.multiplyScalar(1 - weight)
                .addScaledVector(targetLateral, weight);
              blendedLateral.addScaledVector(blendedForward, -blendedLateral.dot(blendedForward));
              if (blendedLateral.length() <= 1e-9) throw new Error(`${{side}} contact side axis is undefined at sample`);
              blendedLateral.normalize();
              const blendedUp = new THREE.Vector3().crossVectors(blendedLateral, blendedForward);
              const blendedOffset = blendedForward.clone().multiplyScalar(local[0])
                .addScaledVector(blendedLateral, local[1]).addScaledVector(blendedUp, local[2]);
              let blendedMaterialPoint = rawAnkle.clone().add(blendedOffset);
              if (episode.mode === 'verticalOnly'
                  && typeof episode.supportIntervalId === 'string'
                  && episode.supportIntervalId.length > 0) {{
                // This branch owns its blended shoe frame. The rolling point
                // computed above in the unblended frame is not its contact,
                // and the cached triangle is not necessarily its lowest sole.
                // Match Python's unprotected rolling projection without
                // manufacturing any tangential anchor.
                const blendedToe = rawAnkle.clone().addScaledVector(
                  blendedForward, track.footLength);
                blendedMaterialPoint = rollingSolePoint(
                  track, episode, rawAnkle, blendedToe, blendedLateral);
                blendedOffset.copy(blendedMaterialPoint).sub(rawAnkle);
              }}
              let blendedTarget;
              if (episode.mode === 'stationary') blendedTarget = new THREE.Vector3(...episode.targetWorld);
              else blendedTarget = blendedMaterialPoint.clone().addScaledVector(
                new THREE.Vector3(...episode.surfaceNormal),
                episode.planeOffsetMeters - new THREE.Vector3(...episode.surfaceNormal).dot(blendedMaterialPoint));
              const blendedTargetPoint = blendedMaterialPoint.clone().lerp(blendedTarget, weight);
              materialPivot = blendedTargetPoint.clone();
              ankle = blendedTargetPoint.sub(blendedOffset);
              if (rig.contactFootTracks?.projectionMode === 'continuous' && startActive && endActive) {{
                const projection = contact => {{
                  const local = contact.materialOffsetLocalMeters.map(
                    value => value * track.footLength / contact.referenceLengthMeters);
                  let point = rawAnkle.clone().addScaledVector(blendedForward, local[0])
                    .addScaledVector(blendedLateral, local[1]).addScaledVector(blendedUp, local[2]);
                  if (contact.mode === 'verticalOnly' && contact.supportIntervalId) {{
                    point = rollingSolePoint(track, contact, rawAnkle,
                      rawAnkle.clone().addScaledVector(blendedForward, track.footLength), blendedLateral);
                  }}
                  const normal = new THREE.Vector3(...contact.surfaceNormal);
                  const shift = contact.mode === 'stationary'
                    ? new THREE.Vector3(...contact.targetWorld).sub(point)
                    : normal.multiplyScalar(contact.planeOffsetMeters - normal.dot(point));
                  return {{point, shift}};
                }};
                const a = projection(firstEpisode), b = projection(lastEpisode);
                const blend = alpha * alpha * (3 - 2 * alpha);
                const shift = a.shift.lerp(b.shift, blend);
                ankle = rawAnkle.clone().add(shift);
                materialPivot = a.point.lerp(b.point, blend).add(shift);
              }}
              toe.set(...ankle.clone().addScaledVector(blendedForward, track.footLength).toArray());
              sampledSide.copy(blendedLateral);
            }}
            contactSideAxes[`${{side}}_ankle->${{side}}_foot`] = sampledSide.toArray();
          }} else {{
            goalToe = new THREE.Vector3(...rigHermite(track.toes, track.toeTangents, first, last, alpha, false));
            toe = sourceToe.clone().lerp(goalToe, weight);
            ankle = toe.clone().addScaledVector(direction, -track.footLength);
            materialPivot = toe.clone();
          }}
          if (!protectedEpisodeId) {{
          const thigh = track.thighLength, shin = track.shinLength;
          // Match Python's bounded rigid-foot repair, not an ankle clamp:
          // preserve the material pivot and rotate the complete shoe frame.
          const upperExcess = ankle.distanceTo(hip) - thigh - shin;
          if (upperExcess > 1e-8 && upperExcess <= 0.003 + 1e-12 && materialPivot) {{
            const radius = ankle.clone().sub(materialPivot), arm = hip.clone().sub(materialPivot);
            const radiusLength = radius.length(), armLength = arm.length();
            if (radiusLength <= 1e-9 || armLength <= 1e-9) throw new Error('Degenerate contact reach repair');
            const target = (thigh + shin) * (1 - 1e-9);
            const cosine = Math.max(-1, Math.min(1,
              (radiusLength**2 + armLength**2 - target**2) / (2 * radiusLength * armLength)));
            const currentCosine = Math.max(-1, Math.min(1, radius.dot(arm) / (radiusLength * armLength)));
            const angle = Math.acos(currentCosine) - Math.acos(cosine);
            const turnAxis = radius.clone().multiplyScalar(1 / radiusLength).cross(arm);
            if (turnAxis.length() <= 1e-12) throw new Error('Undefined contact reach repair axis');
            turnAxis.normalize();
            ankle = materialPivot.clone().add(radius.applyAxisAngle(turnAxis, angle));
            toe = materialPivot.clone().add(toe.clone().sub(materialPivot).applyAxisAngle(turnAxis, angle));
            const key = `${{side}}_ankle->${{side}}_foot`;
            if (contactSideAxes[key]) contactSideAxes[key] = new THREE.Vector3(...contactSideAxes[key])
              .applyAxisAngle(turnAxis, angle).toArray();
          }}
          const reach = ankle.clone().sub(hip), distance = reach.length();
          if (!(distance > 1e-9 && distance >= Math.abs(thigh - shin) - 1e-8
              && distance <= thigh + shin + 1e-8)) {{
            throw new Error(`${{side}} contact foot IK is unreachable at sample ${{first}}+${{alpha}}`);
          }}
          const unchangedAnkle = ankle.distanceTo(sourceAnkle) <= 1e-9;
          const axis = reach.multiplyScalar(1 / distance);
          const along = (thigh * thigh - shin * shin + distance * distance) / (2 * distance);
          const heightSquared = thigh * thigh - along * along;
          if (heightSquared < -1e-8) throw new Error(`${{side}} contact foot IK has invalid knee geometry`);
          let solvedKnee = knee;
          const sourceAxis = sourceAnkle.clone().sub(hip);
          const pole = knee.clone().sub(hip);
          if (sourceAxis.length() > 1e-9) {{
            sourceAxis.normalize();
            pole.addScaledVector(sourceAxis, -pole.dot(sourceAxis));
          }}
          if (sourceAxis.length() <= 1e-9 || pole.length() <= 1e-9) {{
            if (!unchangedAnkle) throw new Error(`${{side}} contact foot IK needs an undefined source knee pole`);
          }} else {{
            pole.normalize();
            const cross = sourceAxis.clone().cross(axis);
            const sine = cross.length(), cosine = Math.max(-1, Math.min(1, sourceAxis.dot(axis)));
            let transported = pole;
            if (sine > 1e-8) {{
              const turnAxis = cross.multiplyScalar(1 / sine);
              transported = pole.clone().multiplyScalar(cosine)
                .add(turnAxis.clone().cross(pole).multiplyScalar(sine))
                .addScaledVector(turnAxis, turnAxis.dot(pole) * (1 - cosine));
            }}
            const bend = transported.addScaledVector(axis, -transported.dot(axis));
            if (bend.length() <= 1e-9) throw new Error(`${{side}} contact foot IK has an undefined transported knee plane`);
            bend.normalize();
            solvedKnee = hip.clone().addScaledVector(axis, along)
              .addScaledVector(bend, Math.sqrt(Math.max(heightSquared, 0)));
          }}
          joints[`${{side}}_foot`] = toe.toArray();
          joints[`${{side}}_ankle`] = ankle.toArray();
          joints[`${{side}}_knee`] = solvedKnee.toArray();
          }}
        }}
      }}
      const nativeContactWeight = side => {{
        const track = spline?.contactFeet?.[side];
        if (track?.version !== 2) return 0;
        if (phase && !sampleIsExactKey
            && Boolean(track.active[first]) !== Boolean(track.active[last])) return 0;
        if (track.active[first] && track.active[last]
            && !sameNativeContactInterval(track, first, last)) return 0;
        return nativeContactProjectionWeight(track, sampleIsExactKey);
      }};
      const leftContactWeight = nativeContactWeight('left');
      const rightContactWeight = nativeContactWeight('right');
      const mirroredLegAuthority = rig._canonicalExecutionForSampling?.legs === 'mirrored'
        && mirroredLegSourceAuthority(rig, quaternion);
      // For a phase path, one owner must govern the entire clip. An opposing
      // episode or activity elsewhere in the clock cannot grant local authority.
      const hasPhaseMirrorOwner = !phase || (() => {{
        const left = spline?.contactFeet?.left, right = spline?.contactFeet?.right;
        const leftOwns = left?.version === 2 && left.active.some(Boolean);
        const rightOwns = right?.version === 2 && right.active.some(Boolean);
        return leftOwns !== rightOwns && !(leftOwns ? right : left)?.episodes?.length;
      }})();
      const contactTouches = side => {{
        const track = spline?.contactFeet?.[side];
        return track?.version === 2 && Boolean(track.active[first] || track.active[last]);
      }};
      const protectedSupportJoint = (side, joint) => {{
        const ids = spline?.supportJointTracks?.[`${{side}}_${{joint}}`];
        return Boolean(ids && (sampleIsExactKey ? ids[first] : ids[first] && ids[first] === ids[last]));
      }};
      const leftDrives = mirroredLegAuthority ? contactTouches('left') : leftContactWeight > 0;
      const rightDrives = mirroredLegAuthority ? contactTouches('right') : rightContactWeight > 0;
      const driverActive = spline?.contactFeet?.[leftDrives ? 'left' : 'right']?.active;
      const oppositeTrack = spline?.contactFeet?.[leftDrives ? 'right' : 'left'];
      const count = rig.coordinates.length;
      const mirrorAtKey = sampleIsExactKey && phase && mirroredLegAuthority
        && (spline.wrap || first > 0 && first < count - 1)
        && driverActive?.[(first + count - 1) % count]
        && driverActive[first] && driverActive[last]
        && !oppositeTrack?.active?.some(Boolean) && !oppositeTrack?.episodes?.length;
      if (hasPhaseMirrorOwner && (!sampleIsExactKey || mirrorAtKey) && rig._canonicalExecutionForSampling?.legs === 'mirrored'
          && leftDrives !== rightDrives) {{
        const activeSide = leftDrives ? 'left' : 'right';
        const driverTrack = spline.contactFeet[activeSide];
        if (mirroredLegAuthority || nativeContactWeight(activeSide) > 0) {{
          const oppositeSide = activeSide === 'left' ? 'right' : 'left';
          const oppositeTrack = spline.contactFeet[oppositeSide];
          if (oppositeTrack?.episodes?.length) {{
            Object.defineProperty(joints, 'contactSideAxes', {{value: contactSideAxes}});
            return joints;
          }}
          if (protectedSupportJoint(oppositeSide, 'ankle') || protectedSupportJoint(oppositeSide, 'foot')) {{
            Object.defineProperty(joints, 'contactSideAxes', {{value: contactSideAxes}});
            return joints;
          }}
          const protectedKnee = protectedSupportJoint(oppositeSide, 'knee');
          const normal = new THREE.Vector3(...joints.right_hip).sub(new THREE.Vector3(...joints.left_hip));
          if (normal.length() <= 1e-9) throw new Error('mirrored native contact sampling requires distinct hip anchors');
          normal.normalize();
          const reflect = vector => vector.addScaledVector(normal, -2 * vector.dot(normal));
          const parts = ['hip', 'knee', 'ankle', 'foot'];
          const mirrorWeight = mirroredLegAuthority ? 1 : nativeContactWeight(activeSide);
          // Python's sampler owns the between-key side axis: Hermite-sample the
          // stored axes and orthogonalize them against the sampled stored foot
          // direction. The transition interval has zero projection weight, so
          // contactSideAxes is absent there; using the raw first-key axis would
          // twist the opposite shoe differently from Python.
          const sampledTrackAxis = side => {{
            const track = spline.contactFeet?.[side];
            if (!track?.sideAxes) return null;
            const axis = new THREE.Vector3(...rigHermite(
              track.sideAxes, track.sideAxisTangents, first, last, alpha, false));
            let yawFirst = first + track.yawOffset, yawLast = last + track.yawOffset;
            if (spline.wrap && last <= first) yawLast += track.yawTrack.length / 3;
            const yaw = rigHermite(track.yawTrack, track.yawTangents, yawFirst, yawLast, alpha, false)[0];
            const pitch = rigHermite(track.pitchTrack, track.pitchTangents, first, last, alpha, false)[0];
            const direction = new THREE.Vector3(
              Math.cos(pitch) * Math.sin(yaw), Math.sin(pitch), Math.cos(pitch) * Math.cos(yaw));
            axis.addScaledVector(direction, -axis.dot(direction));
            if (!Number.isFinite(axis.length()) || axis.length() <= 1e-9) {{
              throw new Error(`${{side}} sampled contact side axis is undefined`);
            }}
            return axis.normalize();
          }};
          const driver = parts.map(part => new THREE.Vector3(...joints[`${{activeSide}}_${{part}}`]));
          const opposite = parts.map(part => new THREE.Vector3(...joints[`${{oppositeSide}}_${{part}}`]));
          const originalOpposite = parts.map(part => new THREE.Vector3(...originalJoints[`${{oppositeSide}}_${{part}}`]));
          for (let index = protectedKnee ? 2 : 1; index < parts.length; index++) {{
            const original = originalOpposite[index].clone().sub(originalOpposite[index - 1]);
            const mirrored = reflect(driver[index].clone().sub(driver[index - 1]));
            const rotation = new THREE.Quaternion().setFromUnitVectors(original.clone().normalize(), mirrored.normalize());
            original.applyQuaternion(new THREE.Quaternion().slerp(rotation, mirrorWeight));
            opposite[index].copy(opposite[index - 1]).add(original);
            joints[`${{oppositeSide}}_${{parts[index]}}`] = opposite[index].toArray();
          }}
          const driverKey = `${{activeSide}}_ankle->${{activeSide}}_foot`;
          const driverAxis = contactSideAxes[driverKey]
            ? new THREE.Vector3(...contactSideAxes[driverKey])
            : sampledTrackAxis(activeSide);
          if (!driverAxis) throw new Error(`${{activeSide}} contact side axis is unavailable`);
          const inferred = reflect(driverAxis).negate();
          const forward = opposite[3].clone().sub(opposite[2]);
          if (forward.length() <= 1e-9) throw new Error('mirrored native contact sampling produced a zero-length foot bone');
          forward.normalize();
          inferred.addScaledVector(forward, -inferred.dot(forward));
          if (inferred.length() <= 1e-9) throw new Error('mirrored native contact side axis became collinear');
          inferred.normalize();
          const oppositeKey = `${{oppositeSide}}_ankle->${{oppositeSide}}_foot`;
          const fallbackAxis = spline.contactFeet[oppositeSide]?.sideAxes
            ? sampledTrackAxis(oppositeSide)
            : reflect(sampledTrackAxis(activeSide).clone()).negate();
          const originalAxis = originalMaterialSide(oppositeSide, fallbackAxis);
          const originalForward = originalOpposite[3].clone().sub(originalOpposite[2]).normalize();
          originalAxis.applyQuaternion(new THREE.Quaternion().setFromUnitVectors(originalForward, forward));
          originalAxis.addScaledVector(forward, -originalAxis.dot(forward)).normalize();
          const twist = Math.atan2(forward.dot(new THREE.Vector3().crossVectors(originalAxis, inferred)), originalAxis.dot(inferred));
          contactSideAxes[oppositeKey] = originalAxis.applyAxisAngle(forward, twist * mirrorWeight).toArray();
        }}
      }}
      Object.defineProperty(joints, 'contactSideAxes', {{value: contactSideAxes}});
      return joints;
    }}

    function getInterpolatedFrame() {{
      const frames = playbackState.frames;
      if (frames.length === 0) {{
        return null;
      }}
      const normalizedCursor = playbackState.loopable
        ? ((frameCursor % frames.length) + frames.length) % frames.length
        : Math.max(0, Math.min(frames.length - 1, frameCursor));
      const baseIndex = Math.max(0, Math.min(frames.length - 1, Math.floor(normalizedCursor)));
      const nextIndex = playbackState.loopable
        ? (baseIndex + 1) % frames.length
        : Math.max(0, Math.min(frames.length - 1, baseIndex + 1));
      const alpha = normalizedCursor - Math.floor(normalizedCursor);
      const current = frames[baseIndex];
      const next = frames[nextIndex];
      if (!next || alpha <= 1e-6) {{
        const exactPose = playbackState.fixedRig
          ? interpolateFixedRig(playbackState.fixedRig, baseIndex, baseIndex, 0) : null;
        const boneSides = {{ ...(current.boneSides ?? {{}}), ...(exactPose?.contactSideAxes ?? {{}}) }};
        const shoeOrientation = {{ ...(current.shoeOrientation ?? {{}}) }};
        for (const [key, sideAxis] of Object.entries(exactPose?.contactSideAxes ?? {{}})) {{
          const side = key.slice(0, key.indexOf('_ankle->'));
          if (shoeOrientation[side]) shoeOrientation[side] = {{ ...shoeOrientation[side], side: sideAxis }};
        }}
        return {{ ...applyPreviewMotionTuning({{ ...current, ...(playbackState.fixedRig?.materialFrames && exactPose ? {{joints: exactPose}} : {{}}), boneSides, shoeOrientation }}), playbackIndex: baseIndex }};
      }}
      const fixedPose = playbackState.fixedRig ? interpolateFixedRig(playbackState.fixedRig, baseIndex, nextIndex, alpha) : null;
      const fixedJoints = fixedPose;
      const joints = fixedJoints ?? {{}};
      for (const jointName of fixedJoints ? [] : payload.jointNames) {{
        const start = current.joints[jointName];
        const end = next.joints[jointName];
        if (!start && !end) {{
          continue;
        }}
        if (!start) {{
          joints[jointName] = end;
          continue;
        }}
        if (!end) {{
          joints[jointName] = start;
          continue;
        }}
        joints[jointName] = [
          start[0] * (1 - alpha) + end[0] * alpha,
          start[1] * (1 - alpha) + end[1] * alpha,
          start[2] * (1 - alpha) + end[2] * alpha,
        ];
      }}
      const boneSides = interpolateBoneSides(current, next, joints, alpha);
      Object.assign(boneSides, fixedPose?.contactSideAxes ?? {{}});
      const boneSideProvenance = {{}};
      for (const [key, provenance] of Object.entries(current.boneSideProvenance ?? {{}})) {{
        if (next.boneSideProvenance?.[key] === provenance && boneSides[key]) {{
          boneSideProvenance[key] = provenance;
        }}
      }}
      const shoeOrientation = interpolateShoeOrientation(current, next, alpha);
      for (const [key, sideAxis] of Object.entries(fixedPose?.contactSideAxes ?? {{}})) {{
        const side = key.slice(0, key.indexOf('_ankle->'));
        if (shoeOrientation[side]) shoeOrientation[side] = {{ ...shoeOrientation[side], side: sideAxis }};
      }}
      return applyPreviewMotionTuning({{
        playbackIndex: baseIndex,
        playbackNextIndex: nextIndex,
        playbackAlpha: alpha,
        frameIndex: current.frameIndex ?? baseIndex,
        ...interpolateFrameSourceMapping(current, next, baseIndex, nextIndex, alpha),
        timeSec: current.timeSec * (1 - alpha) + next.timeSec * alpha,
        joints,
        boneSides,
        boneSideProvenance,
        shoeOrientation,
      }});
    }}

    function interpolateShoeOrientation(current, next, alpha) {{
      const result = {{}};
      for (const [footSide, first] of Object.entries(current.shoeOrientation ?? {{}})) {{
        const second = next.shoeOrientation?.[footSide];
        if (!Array.isArray(first?.forward) || !Array.isArray(first?.side)
          || !Array.isArray(second?.forward) || !Array.isArray(second?.side)) continue;
        const interpolateAxis = (a, b) => new THREE.Vector3(...a).lerp(new THREE.Vector3(...b), alpha).normalize();
        const forward = interpolateAxis(first.forward, second.forward);
        const side = interpolateAxis(first.side, second.side)
          .addScaledVector(forward, -new THREE.Vector3(...first.side).lerp(new THREE.Vector3(...second.side), alpha).dot(forward))
          .normalize();
        result[footSide] = {{ forward: forward.toArray(), side: side.toArray() }};
      }}
      return result;
    }}

    function interpolateBoneSides(current, next, joints, alpha) {{
      const result = {{}};
      for (const [key, value] of Object.entries(current.boneSides ?? {{}})) {{
        const [start, end] = key.split("->");
        if (!joints[start] || !joints[end] || !next.boneSides?.[key]) continue;
        const axis = new THREE.Vector3(...joints[end]).sub(new THREE.Vector3(...joints[start])).normalize();
        const transport = (frame, side) => {{
          const old = new THREE.Vector3(...frame.joints[end]).sub(new THREE.Vector3(...frame.joints[start])).normalize();
          return new THREE.Vector3(...side).applyQuaternion(new THREE.Quaternion().setFromUnitVectors(old, axis)).normalize();
        }};
        const a = transport(current, value), b = transport(next, next.boneSides[key]);
        const angle = Math.atan2(axis.dot(new THREE.Vector3().crossVectors(a, b)), a.dot(b));
        result[key] = a.applyAxisAngle(axis, angle * alpha).toArray();
      }}
      return result;
    }}

    function interpolateFrameSourceMapping(current, next, baseIndex, nextIndex, alpha) {{
      const currentMapping = frameSourceMapping(current, baseIndex);
      const nextMapping = frameSourceMapping(next, nextIndex);
      if (
        currentMapping.sourceIndexA === nextMapping.sourceIndexA
        && currentMapping.sourceIndexB === nextMapping.sourceIndexB
      ) {{
        return {{
          sourceIndexA: currentMapping.sourceIndexA,
          sourceIndexB: currentMapping.sourceIndexB,
          sourceAlpha: currentMapping.sourceAlpha * (1 - alpha) + nextMapping.sourceAlpha * alpha,
        }};
      }}
      if (
        currentMapping.sourceIndexA === currentMapping.sourceIndexB
        && currentMapping.sourceIndexA === nextMapping.sourceIndexA
      ) {{
        return {{
          sourceIndexA: nextMapping.sourceIndexA,
          sourceIndexB: nextMapping.sourceIndexB,
          sourceAlpha: nextMapping.sourceAlpha * alpha,
        }};
      }}
      if (
        nextMapping.sourceIndexA === nextMapping.sourceIndexB
        && currentMapping.sourceIndexB === nextMapping.sourceIndexA
      ) {{
        return {{
          sourceIndexA: currentMapping.sourceIndexA,
          sourceIndexB: currentMapping.sourceIndexB,
          sourceAlpha: currentMapping.sourceAlpha * (1 - alpha) + alpha,
        }};
      }}
      return {{
        sourceIndexA: currentMapping.sourceIndexA,
        sourceIndexB: nextMapping.sourceIndexA,
        sourceAlpha: alpha,
      }};
    }}

    function frameSourceMapping(frame, fallbackIndex) {{
      if (
        Number.isFinite(Number(frame?.sourceIndexA))
        && Number.isFinite(Number(frame?.sourceIndexB))
      ) {{
        return {{
          sourceIndexA: resolveSourceFrameIndex(frame.sourceIndexA, fallbackIndex),
          sourceIndexB: resolveSourceFrameIndex(frame.sourceIndexB, fallbackIndex),
          sourceAlpha: Math.max(0, Math.min(1, Number(frame.sourceAlpha) || 0)),
        }};
      }}
      const sourceIndex = resolveSourceFrameIndex(frame?.frameIndex, fallbackIndex);
      return {{
        sourceIndexA: sourceIndex,
        sourceIndexB: sourceIndex,
        sourceAlpha: 0,
      }};
    }}

    function applyPreviewMotionTuning(frame) {{
      // Final support stabilization owns the displayed joint positions. Blending
      // the raw source back in here would reintroduce the foot sliding that the
      // structural pass explicitly removed.
      if (renderingBakedWearPayload || payload.hasAuthoritativePlantedSupport) {{
        return frame;
      }}
      const sourceFrame = getInterpolatedSourceMotionFrame(frame);
      if (!sourceFrame) {{
        return frame;
      }}
      const dominantGroups = previewDominantGroups();
      const tunedJoints = {{}};
      let changed = false;
      for (const jointName of payload.jointNames) {{
        const cleaned = frame.joints?.[jointName];
        const source = sourceFrame.joints?.[jointName];
        if (!Array.isArray(cleaned) || cleaned.length < 3 || !Array.isArray(source) || source.length < 3) {{
          if (cleaned) {{
            tunedJoints[jointName] = cleaned;
          }}
          continue;
        }}
        const group = jointMotionGroup(jointName);
        const sourceBlend = dominantGroups.has(group)
          ? 0.0
          : Math.max(0.0, Math.min(1.0, (1.0 - previewNonDominantDamping) * previewResidualScale));
        if (sourceBlend <= 1e-6) {{
          tunedJoints[jointName] = cleaned;
          continue;
        }}
        tunedJoints[jointName] = [
          cleaned[0] * (1 - sourceBlend) + source[0] * sourceBlend,
          cleaned[1] * (1 - sourceBlend) + source[1] * sourceBlend,
          cleaned[2] * (1 - sourceBlend) + source[2] * sourceBlend,
        ];
        changed = true;
      }}
      return changed ? {{ ...frame, joints: tunedJoints, previewMotionTuned: true }} : frame;
    }}

    function getInterpolatedSourceMotionFrame(frame) {{
      const sourceFrames = payload.comparisonFrames ?? [];
      if (!Array.isArray(sourceFrames) || sourceFrames.length === 0) {{
        return null;
      }}
      const indexA = resolveSourceFrameIndex(frame.sourceIndexA ?? frame.frameIndex);
      const indexB = resolveSourceFrameIndex(frame.sourceIndexB ?? frame.frameIndex);
      const alpha = Number(frame.sourceAlpha) || 0;
      const current = sourceFrames[indexA];
      const next = sourceFrames[indexB] ?? current;
      if (!current) {{
        return null;
      }}
      if (!next || alpha <= 1e-6) {{
        return current;
      }}
      const joints = {{}};
      for (const jointName of payload.jointNames) {{
        const start = current.joints?.[jointName];
        const end = next.joints?.[jointName];
        if (!Array.isArray(start) || start.length < 3 || !Array.isArray(end) || end.length < 3) {{
          continue;
        }}
        joints[jointName] = [
          start[0] * (1 - alpha) + end[0] * alpha,
          start[1] * (1 - alpha) + end[1] * alpha,
          start[2] * (1 - alpha) + end[2] * alpha,
        ];
      }}
      return {{ ...current, joints }};
    }}

    function resolveSourceFrameIndex(value, fallbackIndex = 0) {{
      const sourceFrames = payload.comparisonFrames ?? [];
      const parsed = Number(value);
      const fallback = Number.isFinite(Number(fallbackIndex)) ? Number(fallbackIndex) : 0;
      const index = Number.isFinite(parsed) ? parsed : fallback;
      return Math.max(0, Math.min(Math.max(0, sourceFrames.length - 1), Math.floor(index)));
    }}

    function previewDominantGroups() {{
      const groupMotion = payload.structuralRefinement?.dominantProfile?.groupMotion ?? {{}};
      const values = Object.values(groupMotion).map(Number).filter((value) => Number.isFinite(value));
      const strongest = Math.max(0, ...values);
      const groups = new Set();
      if (strongest <= 1e-8) {{
        return groups;
      }}
      for (const [group, motion] of Object.entries(groupMotion)) {{
        if (Number(motion) >= strongest * previewDominantCutoff) {{
          groups.add(group);
        }}
      }}
      return groups;
    }}

    function jointMotionGroup(jointName) {{
      if (jointName.includes("shoulder") || jointName.includes("elbow") || jointName.includes("wrist") || jointName.includes("hand") || jointName.includes("collar")) {{
        return "arms";
      }}
      if (jointName.includes("hip") || jointName.includes("knee") || jointName.includes("ankle") || jointName.includes("foot")) {{
        return "legs";
      }}
      if (jointName === "pelvis" || jointName.includes("spine") || jointName === "neck" || jointName === "head") {{
        return "torso";
      }}
      return "other";
    }}

    function getInterpolatedComparisonFrame() {{
      const state = showRawComparisonOverlay ? rawComparisonPlaybackState : comparisonPlaybackState;
      const frames = state.frames;
      if ((!showComparisonOverlay && !showRawComparisonOverlay) || !frames || frames.length === 0) {{
        return null;
      }}
      const normalizedCursor = state.loopable
        ? ((frameCursor % frames.length) + frames.length) % frames.length
        : Math.max(0, Math.min(frames.length - 1, frameCursor));
      const baseIndex = Math.max(0, Math.min(frames.length - 1, Math.floor(normalizedCursor)));
      const nextIndex = state.loopable
        ? (baseIndex + 1) % frames.length
        : Math.max(0, Math.min(frames.length - 1, baseIndex + 1));
      const alpha = normalizedCursor - Math.floor(normalizedCursor);
      const current = frames[baseIndex];
      const next = frames[nextIndex];
      if (!next || alpha <= 1e-6) {{
        return current;
      }}
      const joints = {{}};
      for (const jointName of payload.jointNames) {{
        const start = current.joints[jointName];
        const end = next.joints[jointName];
        if (!start && !end) {{
          continue;
        }}
        if (!start) {{
          joints[jointName] = end;
          continue;
        }}
        if (!end) {{
          joints[jointName] = start;
          continue;
        }}
        joints[jointName] = [
          start[0] * (1 - alpha) + end[0] * alpha,
          start[1] * (1 - alpha) + end[1] * alpha,
          start[2] * (1 - alpha) + end[2] * alpha,
        ];
      }}
      return {{
        frameIndex: current.frameIndex ?? baseIndex,
        timeSec: current.timeSec * (1 - alpha) + next.timeSec * alpha,
        joints,
      }};
    }}

      function updateEquipmentScene(frameTranslation) {{
        const scenePayload = playbackState.equipmentScene;
        if (!updateEquipmentScene.groups) updateEquipmentScene.groups = [];
        const groups = updateEquipmentScene.groups;
        const valid = scenePayload?.version === 1 && scenePayload.provenance === "inferred"
          && Array.isArray(scenePayload.objects) && !playbackState.sharedObject;
        while (groups.length > (valid ? scenePayload.objects.length : 0)) {{
          const removed = groups.pop();
          removed.traverse(child => {{
            child.geometry?.dispose();
            if (Array.isArray(child.material)) child.material.forEach(material => material.dispose());
            else child.material?.dispose();
          }});
          scene.remove(removed);
        }}
        if (!valid) return;
        const count = playbackState.frames.length;
        const cursor = playbackState.loopable
          ? ((frameCursor % count) + count) % count
          : Math.max(0, Math.min(count - 1, frameCursor));
        const first = Math.floor(cursor);
        const last = playbackState.loopable ? (first + 1) % count : Math.min(count - 1, first + 1);
        const fraction = cursor - first;
        const interpolateQuaternion = (left, right, amount) => {{
          const a = new THREE.Quaternion(...left).normalize();
          const b = new THREE.Quaternion(...right).normalize();
          if (a.dot(b) < 0) b.set(-b.x, -b.y, -b.z, -b.w);
          return a.slerp(b, amount);
        }};
        // Loaded setup guide colors; the rounded profile defines the edge in 3D.
        const colorByRole = {{ grip: 0xe1e1e1, weight: 0xfe6a07, frame: 0xe1e1e1,
          pad: 0xfe6a07, cable: 0xe1e1e1 }};
        function equipmentGeometry(part) {{
          if (part.shape === "box") return new THREE.BoxGeometry();
          if (part.shape === "sphere") return new THREE.SphereGeometry(1, 16, 12);
          if (!part.profile) return new THREE.CylinderGeometry(1, 1, 1, 12);
          const rings = part.profile.map(([u, r]) => new THREE.Vector2(r, u - .5));
          rings.unshift(new THREE.Vector2(0, -.5));
          rings.push(new THREE.Vector2(0, .5));
          const lathe = new THREE.LatheGeometry(rings, 24);
          const geometry = lathe.toNonIndexed();
          lathe.dispose();
          geometry.computeVertexNormals();
          const colors = [];
          for (let i = 0; i < geometry.attributes.position.count; i += 6) {{
            const shade = .68 + .32 * Math.abs(geometry.attributes.normal.getY(i));
            for (let k = 0; k < 6; k++) colors.push(shade, shade, shade);
          }}
          geometry.setAttribute("color", new THREE.Float32BufferAttribute(colors, 3));
          return geometry;
        }}
        scenePayload.objects.forEach((item, objectIndex) => {{
          let group = groups[objectIndex];
          if (!group) {{
            group = new THREE.Group();
            group.userData.parts = [];
            scene.add(group);
            groups.push(group);
          }}
          if (!Array.isArray(item.poses) || !(item.poses.length === 1 || item.poses.length === count)
              || !Array.isArray(item.parts)) {{ group.visible = false; return; }}
          const poses = item.poses.length === 1 ? [item.poses[0], item.poses[0]]
            : [item.poses[first], item.poses[last]];
          const translation = new THREE.Vector3(...poses[0].translation)
            .lerp(new THREE.Vector3(...poses[1].translation), fraction);
          const rotation = interpolateQuaternion(poses[0].quaternionXYZW, poses[1].quaternionXYZW, fraction);
          group.position.copy(translation);
          group.quaternion.copy(rotation);
          group.visible = true;
          const parts = [...item.parts];
          if (item.tetherAnchor) {{
            const anchor = new THREE.Vector3(...item.tetherAnchor).sub(translation)
              .applyQuaternion(rotation.clone().invert()).toArray();
            parts.push({{shape:"cylinder", role:"cable", start:[0,0,0], end:anchor, radius:.006}},
              {{shape:"sphere", role:"frame", start:anchor, end:anchor,
                radius:item.kind === "RESISTANCE_BAND" ? .018 : .05}});
          }}
          while (group.userData.parts.length > parts.length) {{
            const old = group.userData.parts.pop();
            old.geometry.dispose(); old.material.dispose(); group.remove(old);
          }}
          parts.forEach((part, partIndex) => {{
            let mesh = group.userData.parts[partIndex];
            const sphere = part.shape === "sphere";
            const profileKey = JSON.stringify([part.shape, part.role, part.profile]);
            if (!mesh || mesh.userData.profileKey !== profileKey) {{
              if (mesh) {{ mesh.geometry.dispose(); mesh.material.dispose(); group.remove(mesh); }}
              mesh = new THREE.Mesh(equipmentGeometry(part), new THREE.MeshBasicMaterial({{
                color: colorByRole[part.role], toneMapped: false, vertexColors: Boolean(part.profile),
              }}));
              mesh.userData.profileKey = profileKey;
              group.add(mesh);
              group.userData.parts[partIndex] = mesh;
            }}
            const start = new THREE.Vector3(...part.start);
            const end = new THREE.Vector3(...part.end);
            const length = start.distanceTo(end);
            mesh.position.copy(start).lerp(end, 0.5);
            if (part.shape === "box") {{
              mesh.scale.copy(end).sub(start);
              return;
            }}
            mesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0),
              length > 1e-12 ? end.clone().sub(start).normalize() : new THREE.Vector3(0, 1, 0));
            const radius = Number(part.radius);
            if (Number.isFinite(radius) && radius > 0) {{
              mesh.scale.set(radius, sphere ? radius : Math.max(length, radius * 0.01), radius);
            }}
          }});
        }});
      }}

      function updateInferredSharedObject(frameTranslation) {{
        updateEquipmentScene(frameTranslation);
        // Render the independently serialized object, never a hand-following
        // proxy. Markers/segment display inferred local attachment geometry;
        // they do not claim measured dumbbell dimensions.
        if (!updateInferredSharedObject.group) {{
          const group = new THREE.Group();
          const material = new THREE.MeshBasicMaterial({{ color: 0xffb347 }});
          for (let i = 0; i < 2; i++) {{
            group.add(new THREE.Mesh(new THREE.SphereGeometry(0.012, 10, 8), material));
          }}
          group.add(new THREE.Line(
            new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(), new THREE.Vector3()]),
            new THREE.LineBasicMaterial({{ color: 0xffb347 }})));
          scene.add(group);
          updateInferredSharedObject.group = group;
        }}
        const group = updateInferredSharedObject.group;
        const object = playbackState.sharedObject;
        group.visible = Boolean(object && object.geometryProvenance === "inferred"
          && object.poses?.length === playbackState.frames.length);
        if (!group.visible) return;
        const count = object.poses.length;
        const cursor = playbackState.loopable
          ? ((frameCursor % count) + count) % count
          : Math.max(0, Math.min(count - 1, frameCursor));
        const first = Math.floor(cursor);
        const last = playbackState.loopable ? (first + 1) % count : Math.min(count - 1, first + 1);
        const fraction = cursor - first;
        const a = object.poses[first], b = object.poses[last];
        const phase = Object.hasOwn(object, "materialPhaseTrack")
          ? sampleSerializedMaterialPhase(object.materialPhaseTrack, cursor, playbackState.loopable, count, 7)
          : null;
        const position = phase ? new THREE.Vector3(...phase.slice(0, 3))
          : new THREE.Vector3().fromArray(a.translation)
          .lerp(new THREE.Vector3().fromArray(b.translation), fraction);
        const rotation = phase ? new THREE.Quaternion(...phase.slice(3))
          : new THREE.Quaternion().fromArray(a.quaternionXYZW)
          .slerp(new THREE.Quaternion().fromArray(b.quaternionXYZW), fraction);
        const points = Object.values(object.localContacts).map((local) => {{
          const point = new THREE.Vector3().fromArray(local).applyQuaternion(rotation).add(position);
          return toWorldPoint(point.toArray(), frameTranslation);
        }});
        if (points.length !== 2) {{ group.visible = false; return; }}
        points.forEach((point, i) => group.children[i].position.copy(point));
        group.children[2].geometry.setFromPoints(points);
        // Optional explicit inferred capsule union. No dimensions are guessed
        // by the renderer and no hand-following correction is applied.
        const solid = object.solidGeometry;
        if (group.userData.solid !== solid) {{
          while (group.children.length > 3) {{
            const old = group.children[group.children.length - 1];
            old.geometry.dispose();
            old.material.dispose();
            group.remove(old);
          }}
          group.userData.solid = solid;
          if (solid?.version === 1 && solid.provenance === "inferred"
              && typeof solid.inferenceBasis === "string" && solid.inferenceBasis.trim()
              && Array.isArray(solid.capsules)) {{
            for (const capsule of solid.capsules) {{
              if (![capsule.start, capsule.end].every(v => Array.isArray(v)
                  && v.length === 3 && v.every(Number.isFinite))
                  || !Number.isFinite(capsule.radiusMeters) || capsule.radiusMeters <= 0) continue;
              const mesh = new THREE.Mesh(new THREE.CapsuleGeometry(1, 1, 4, 12),
                new THREE.MeshStandardMaterial({{ color: 0xffb347, roughness: .75 }}));
              mesh.userData.capsule = capsule;
              group.add(mesh);
            }}
          }}
        }}
        const worldLocal = local => toWorldPoint(new THREE.Vector3().fromArray(local)
          .applyQuaternion(rotation).add(position).toArray(), frameTranslation);
        for (const mesh of group.children.slice(3)) {{
          const capsule = mesh.userData.capsule;
          const start = worldLocal(capsule.start), end = worldLocal(capsule.end);
          const radius = worldLocal([capsule.start[0] + capsule.radiusMeters,
            capsule.start[1], capsule.start[2]]).distanceTo(start);
          const length = start.distanceTo(end);
          // Rebuild only if dimensions change; endpoint pose changes just the
          // rigid transform. Capsule ends match the consumer's local centers.
          const key = `${{radius.toFixed(12)}}:${{length.toFixed(12)}}`;
          if (mesh.userData.dimensions !== key) {{
            mesh.geometry.dispose();
            mesh.geometry = new THREE.CapsuleGeometry(radius, length, 4, 12);
            mesh.userData.dimensions = key;
          }}
          mesh.position.copy(start).lerp(end, .5);
          mesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0),
            length > 1e-12 ? end.clone().sub(start).normalize() : new THREE.Vector3(0, 1, 0));
        }}
      }}

      function updateSceneForFrame(frame) {{
        activeRenderFrame = frame;
        const frameTranslation = getFrameTranslation(frame);
        updateInferredSharedObject(frameTranslation);
        hideConnectedSkeleton();
        if (wearHumanoidParityEnabled) {{
          proceduralBodyMeshes.forEach((mesh) => {{
            mesh.visible = false;
          }});
          updateComparisonOverlay(getInterpolatedComparisonFrame(), frameTranslation);
          updateWearExactMesh(frame, frameTranslation);
          return;
        }}
        wearExactMesh.visible = false;
        proceduralBodyMeshes.forEach((mesh) => {{
          mesh.visible = true;
        }});
        updateComparisonOverlay(getInterpolatedComparisonFrame(), frameTranslation);
        activeRenderFrame = frame;
      const pelvisJoint = getFrameJointWorld(frame, frameTranslation, "pelvis");
      const spine1Joint = getFrameJointWorld(frame, frameTranslation, "spine1");
      const spine2Joint = getFrameJointWorld(frame, frameTranslation, "spine2");
      const spine3Joint = getFrameJointWorld(frame, frameTranslation, "spine3");
      const neckJoint = getFrameJointWorld(frame, frameTranslation, "neck");
      const leftHipJoint = getFrameJointWorld(frame, frameTranslation, "left_hip");
      const rightHipJoint = getFrameJointWorld(frame, frameTranslation, "right_hip");
      const leftShoulderJoint = getFrameJointWorld(frame, frameTranslation, "left_shoulder");
      const rightShoulderJoint = getFrameJointWorld(frame, frameTranslation, "right_shoulder");
      const hipAxis = leftHipJoint && rightHipJoint
        ? rightHipJoint.clone().sub(leftHipJoint)
        : null;
      const shoulderAxis = leftShoulderJoint && rightShoulderJoint
        ? rightShoulderJoint.clone().sub(leftShoulderJoint)
        : null;
      const pelvisTwistAxis = smplBoneCrossSectionReference(
        frame, "pelvis", "spine1", frameTranslation
      );
      const abdomenTwistAxis = smplBoneCrossSectionReference(
        frame, "spine1", "spine2", frameTranslation
      );
      const chestTwistAxis = smplBoneCrossSectionReference(
        frame, "spine2", "spine3", frameTranslation
      );
      const upperChestTwistAxis = smplBoneCrossSectionReference(
        frame, "spine3", "neck", frameTranslation
      );

      if (pelvisJoint && leftHipJoint && rightHipJoint && spine1Joint) {{
        const hipCenter = leftHipJoint.clone().add(rightHipJoint).multiplyScalar(0.5);
          const pelvisCenter = hipCenter.clone().lerp(pelvisJoint, 0.44);
          const hipAxis = rightHipJoint.clone().sub(leftHipJoint);
          const pelvisHeight = Math.max(0.105, pelvisJoint.distanceTo(hipCenter) * 1.32);
          const pelvisWidth = Math.max(0.165, hipAxis.length() * 1.08);
            setOrientedFrameVolume(
              pelvisMesh,
              pelvisCenter,
              pelvisTwistAxis || hipAxis,
              spine1Joint.clone().sub(hipCenter),
              pelvisWidth,
              pelvisHeight,
              pelvisWidth * 0.78
            );
        }} else {{
          pelvisMesh.visible = false;
        }}

        let coreShellVisible = false;
        if (!customModelUsesFusedSpine && pelvisJoint && spine1Joint && spine2Joint && neckJoint && hipAxis && shoulderAxis) {{
          const hipCenter = leftHipJoint && rightHipJoint
            ? leftHipJoint.clone().add(rightHipJoint).multiplyScalar(0.5)
            : pelvisJoint;
          const shoulderCenter = leftShoulderJoint.clone().add(rightShoulderJoint).multiplyScalar(0.5);
          const spineAxis = neckJoint.clone().sub(pelvisJoint);
          const shellForwardAxis = new THREE.Vector3().crossVectors(shoulderAxis, spineAxis);
          if (shellForwardAxis.lengthSq() > 1e-8) {{
            shellForwardAxis.normalize();
            const hipWidth = hipAxis.length();
            const shoulderWidth = shoulderAxis.length();
            const torsoCenter = hipCenter.clone().lerp(shoulderCenter, 0.54);
            const torsoHeight = Math.max(0.24, hipCenter.distanceTo(shoulderCenter));
            const torsoWidth = Math.max(0.18, Math.max(hipWidth * 0.92, shoulderWidth * 0.78));
            const torsoDepth = Math.max(0.1, Math.max(hipWidth * 0.58, shoulderWidth * 0.4));
            setOrientedFrameVolume(
              coreShellMesh,
              torsoCenter,
              chestTwistAxis || shoulderAxis,
              spineAxis,
              torsoWidth,
              torsoHeight,
              torsoDepth
            );
            coreShellVisible = true;
          }}
        }}
        if (!coreShellVisible) {{
          coreShellMesh.visible = false;
        }}

          const spineSegments = [
            [pelvisJoint, spine1Joint],
            [spine1Joint, spine2Joint],
            [spine2Joint, spine3Joint ?? neckJoint],
            [spine3Joint, neckJoint],
          ].filter(([segmentStart, segmentEnd]) => segmentStart && segmentEnd && segmentStart !== segmentEnd);
          const spineLateralAxes = [
            pelvisTwistAxis,
            abdomenTwistAxis,
            chestTwistAxis,
            upperChestTwistAxis,
          ];
        spineSegments.forEach((segment, index) => {{
          const [segmentStart, segmentEnd] = segment;
          const mesh = spineMeshes[index];
          if (coreShellVisible) {{
            mesh.visible = false;
            return;
          }}
          const spineLateralAxis = spineLateralAxes[index] ?? shoulderAxis ?? hipAxis;
          if (!segmentStart || !segmentEnd || !spineLateralAxis) {{
            mesh.visible = false;
            return;
          }}
          const segmentAxis = segmentEnd.clone().sub(segmentStart);
          const segmentLength = segmentAxis.length();
          if (segmentLength < 1e-4) {{
            mesh.visible = false;
            return;
          }}
          const spineWidth = Math.max(0.055, (index === 0 ? hipAxis?.length() ?? 0 : shoulderAxis?.length() ?? 0) * 0.2);
          setOrientedFrameVolume(
            mesh,
            segmentStart.clone().lerp(segmentEnd, 0.5),
            spineLateralAxis,
            segmentAxis,
            spineWidth,
            Math.max(0.055, segmentLength * 0.82),
            spineWidth * 0.84
          );
        }});
        if (spineSegments.length < spineMeshes.length) {{
          spineMeshes.slice(spineSegments.length).forEach((mesh) => {{
            mesh.visible = false;
          }});
        }}

          if (spine1Joint && spine2Joint && leftShoulderJoint && rightShoulderJoint) {{
            const shoulderAxis = rightShoulderJoint.clone().sub(leftShoulderJoint);
            const abdomenHeight = spine1Joint.distanceTo(spine2Joint);
            const abdomenWidth = Math.max(0.11, shoulderAxis.length() * 0.28);
          if (coreShellVisible) {{
            abdomenMesh.visible = false;
          }} else {{
          setOrientedFrameVolume(
            abdomenMesh,
            spine1Joint.clone().lerp(spine2Joint, 0.42),
            abdomenTwistAxis || shoulderAxis,
            spine2Joint.clone().sub(spine1Joint),
            abdomenWidth,
            Math.max(0.12, abdomenHeight * 0.86),
            abdomenWidth * 0.84
          );
          }}
        }} else {{
          abdomenMesh.visible = false;
        }}
  
          if (spine2Joint && neckJoint && leftShoulderJoint && rightShoulderJoint) {{
            const shoulderCenter = leftShoulderJoint.clone().add(rightShoulderJoint).multiplyScalar(0.5);
            const chestCenter = shoulderCenter.clone().lerp(spine2Joint, 0.52);
            const shoulderAxis = rightShoulderJoint.clone().sub(leftShoulderJoint);
            const chestAxis = neckJoint.clone().sub(spine2Joint);
            const shoulderSpan = shoulderAxis.length();
            const chestWidth = Math.max(0.18, shoulderSpan * 0.76);
            const chestHeight = Math.max(0.18, chestAxis.length() * 0.96);
            const chestDepth = Math.max(0.105, chestWidth * 0.56);
          setOrientedFrameVolume(
            chestMesh,
            chestCenter,
            chestTwistAxis || shoulderAxis,
            chestAxis,
            chestWidth,
            chestHeight,
            chestDepth
          );
          setOrientedCylinder(
            upperChestMesh,
            spine3Joint ? spine3Joint.clone().lerp(neckJoint, 0.35) : chestCenter.clone().lerp(neckJoint, 0.55),
            neckJoint,
              Math.max(0.045, chestWidth * 0.11),
              upperChestTwistAxis || shoulderAxis
            );
            setOrientedBar(
              clavicleMesh,
              shoulderCenter.clone().lerp(neckJoint, 0.08),
              upperChestTwistAxis || shoulderAxis,
              chestAxis,
              Math.max(0.15, shoulderSpan * 0.72),
              Math.max(0.03, chestHeight * 0.09),
              Math.max(0.06, chestDepth * 0.38)
            );
            setOrientedEllipsoid(
              leftShoulderMassMesh,
              leftShoulderJoint.clone().lerp(neckJoint, 0.08),
              shoulderAxis,
              chestAxis,
              Math.max(0.075, shoulderSpan * 0.14),
              Math.max(0.07, chestHeight * 0.24),
              Math.max(0.07, chestDepth * 0.78)
            );
            setOrientedEllipsoid(
              rightShoulderMassMesh,
              rightShoulderJoint.clone().lerp(neckJoint, 0.08),
              shoulderAxis,
              chestAxis,
              Math.max(0.075, shoulderSpan * 0.14),
              Math.max(0.07, chestHeight * 0.24),
              Math.max(0.07, chestDepth * 0.78)
            );
          }} else {{
            chestMesh.visible = false;
            upperChestMesh.visible = false;
            leftShoulderMassMesh.visible = false;
            rightShoulderMassMesh.visible = false;
            clavicleMesh.visible = false;
          }}

      for (const node of limbNodes) {{
          const start = frame.joints[node.capsule.start];
          const end = frame.joints[node.capsule.end];
          if (!start || !end) {{
          node.mesh.visible = false;
            continue;
          }}
          const startVector = toWorldPoint(start, frameTranslation, fixedRoot, true, node.capsule.start);
          const endVector = toWorldPoint(end, frameTranslation, fixedRoot, true, node.capsule.end);
          tempVector.subVectors(endVector, startVector);
          const fullLength = tempVector.length();
          const direction = tempVector.clone().normalize();
          if (fullLength < 1e-4) {{
          node.mesh.visible = false;
            continue;
          }}
          const radius = node.capsule.radius;
        const limbProfile = limbProfileForCapsule(node.capsule, radius);
        const jointInset = Math.min(radius * 0.35, fullLength * 0.08);
        const startInset = startVector.clone().addScaledVector(direction, jointInset);
        const endInset = endVector.clone().addScaledVector(direction, -jointInset);
          tempVector.subVectors(endInset, startInset);
          const length = tempVector.length();
          if (length < 1e-4) {{
          node.mesh.visible = false;
            continue;
          }}
        node.mesh.visible = true;
        const reconciledCrossSectionReference = smplBoneCrossSectionReference(
          frame,
          node.capsule.start,
          node.capsule.end,
          frameTranslation
        );
        const rotationMinimizingCrossSectionReference = reconciledCrossSectionReference
          || rotationMinimizingBoneCrossSectionReference(
            frame,
            node.capsule.start,
            node.capsule.end,
            frameTranslation
          );
        if (isFootCapsule(node.capsule)) {{
          const shoe = wearHumanoidGeometry.shoe ?? {{}};
          const shoeLength = fullLength * Number(shoe.lengthScale ?? 1.45);
          const shoeStart = startVector.clone().addScaledVector(direction, -shoeLength * 0.12);
          const shoeEnd = shoeStart.clone().addScaledVector(direction, shoeLength);
          const soleLateralAxis = new THREE.Vector3().crossVectors(direction, sceneUp);
          setOrientedLimbBox(
            node.mesh,
            shoeStart,
            shoeEnd,
            soleLateralAxis.lengthSq() > 1e-8
              ? soleLateralAxis.normalize()
              : hipAxis || sceneRight,
            fullLength * Number(shoe.widthScale ?? 0.32) * 2.0,
            fullLength * Number(shoe.heightScale ?? 0.28) * 2.0
          );
          continue;
        }}
        if (isLegCapsule(node.capsule) && (rotationMinimizingCrossSectionReference || hipAxis)) {{
          setOrientedLimbBox(
            node.mesh,
            startInset,
            endInset,
            rotationMinimizingCrossSectionReference || hipAxis,
            limbProfile.width,
            limbProfile.depth
          );
          continue;
        }}
        if ((rotationMinimizingCrossSectionReference || shoulderAxis) && isArmCapsule(node.capsule)) {{
          setOrientedLimbBox(
            node.mesh,
            startInset,
            endInset,
            rotationMinimizingCrossSectionReference || shoulderAxis,
            limbProfile.width,
            limbProfile.depth
          );
          continue;
        }}
        if (rotationMinimizingCrossSectionReference) {{
          setOrientedLimbBox(
            node.mesh,
            startInset,
            endInset,
            rotationMinimizingCrossSectionReference,
            limbProfile.width,
            limbProfile.depth
          );
          continue;
        }}
        setOrientedCylinder(
          node.mesh,
          startInset,
          endInset,
          Math.max(limbProfile.width, limbProfile.depth) * 0.5,
          shoulderAxis ?? hipAxis ?? sceneRight
        );
        }}

      const headJointName = frame.joints.head ? "head" : frame.joints.neck ? "neck" : null;
      const headJoint = headJointName ? getFrameJointWorld(frame, frameTranslation, headJointName) : null;
      if (headJoint) {{
        headMesh.visible = true;
        const neckSourceJoint = getFrameJointWorld(frame, frameTranslation, "neck");
        const upperSpineJoint = getFrameJointWorld(frame, frameTranslation, "spine3")
          ?? getFrameJointWorld(frame, frameTranslation, "spine2");
        const measuredHeadAxis = neckSourceJoint ? headJoint.clone().sub(neckSourceJoint) : axisY.clone();
        const torsoHeadAxis = neckSourceJoint && upperSpineJoint
          ? neckSourceJoint.clone().sub(upperSpineJoint)
          : measuredHeadAxis;
        // Remove the same fixed SMPL rest offset as the exact browser/app mesh.
        const rawHeadAxis = measuredHeadAxis.lengthSq() > 1e-8 ? measuredHeadAxis : torsoHeadAxis;
        let headAxis = rawHeadAxis;
        const leftHeadShoulder = getFrameJointWorld(frame, frameTranslation, "left_shoulder");
        const rightHeadShoulder = getFrameJointWorld(frame, frameTranslation, "right_shoulder");
        if (neckSourceJoint && upperSpineJoint && leftHeadShoulder && rightHeadShoulder
            && rawHeadAxis.lengthSq() > 1e-8 && torsoHeadAxis.lengthSq() > 1e-8) {{
          const torsoDirection = torsoHeadAxis.clone().normalize();
          const pitchAxis = leftHeadShoulder.clone().sub(rightHeadShoulder);
          pitchAxis.addScaledVector(torsoDirection, -pitchAxis.dot(torsoDirection));
          if (pitchAxis.lengthSq() > 1e-12) {{
            headAxis = rawHeadAxis.clone().applyAxisAngle(pitchAxis.normalize(), -Math.PI / 6);
          }}
        }}
        const headDistance = neckSourceJoint ? headJoint.distanceTo(neckSourceJoint) : 0.135;
        const headScale = neckSourceJoint
            ? Math.max(0.115, Math.min(0.165, headDistance * 0.68))
            : 0.135;
        const headCenter = neckSourceJoint
          ? neckSourceJoint.clone().add(
              headAxis.clone().normalize().multiplyScalar(Math.max(headDistance * 0.70, headScale * 0.54))
            )
          : headJoint.clone();
        const headTwistAxis = smplBoneCrossSectionReference(
          frame,
          "neck",
          "head",
          frameTranslation
        );
        setOrientedFrameVolume(
          headMesh,
          headCenter,
          headTwistAxis ?? shoulderAxis ?? hipAxis ?? sceneRight,
          headAxis.lengthSq() > 1e-8 ? headAxis : axisY,
          headScale * 0.86,
          headScale * 1.16,
          headScale * 0.78
        );
      }} else {{
        headMesh.visible = false;
      }}
    }}

    function draw() {{
      const frame = getInterpolatedFrame();
      if (!frame) {{
        return;
      }}
      updateSceneForFrame(frame);
      updateCamera();
      frameIndexNode.textContent = String(Math.max(0, Math.min(playbackState.frames.length - 1, Math.floor(frameCursor))));
      const camera = renderingBakedWearPayload ? bakedWearCamera : perspectiveCamera;
      updateMovementGridVisibility(renderingBakedWearPayload ? bakedWearGrid : grid, camera);
      renderer.render(scene, camera);
    }}

    function requestPreviewRedraw() {{
      forceNextDraw = true;
    }}

    function previewDrawSchedule(timestamp, previousTimestamp, intervalMs) {{
      if (previousTimestamp == null) return {{ due: true, clock: timestamp }};
      // Keep the deadline phase. Resetting it to each RAF timestamp discards
      // the remainder and turns a 30 FPS cap into uneven 20-30 FPS playback.
      // RAF timestamps are rounded; allow half a millisecond at the boundary.
      const steps = Math.max(0, Math.floor((timestamp - previousTimestamp + 0.5) / intervalMs));
      return {{ due: steps > 0, clock: previousTimestamp + steps * intervalMs }};
    }}

    function animate(timestamp) {{
      if (lastTimestamp == null) {{
        lastTimestamp = timestamp;
      }}
      const deltaSeconds = Math.max(0, (timestamp - lastTimestamp) / 1000);
      lastTimestamp = timestamp;
      const cursorAdvanced = !paused && playbackState.frames.length > 0;
      if (cursorAdvanced) {{
        frameCursor += deltaSeconds * payload.fps * speed;
        if (!playbackState.loopable && frameCursor >= playbackState.frames.length - 1) {{
          frameCursor = playbackState.frames.length - 1;
          paused = true;
          forceNextDraw = true;
          refreshPauseLabel();
        }} else if (playbackState.frames.length > 0) {{
          while (frameCursor >= playbackState.frames.length) {{
            frameCursor -= playbackState.frames.length;
          }}
        }}
      }}
      const drawSchedule = previewDrawSchedule(timestamp, lastDrawTimestamp, previewMinRenderIntervalMs);
      const shouldDraw = forceNextDraw
        || dragging
        || lastDrawTimestamp == null
        || (cursorAdvanced && drawSchedule.due);
      if (shouldDraw) {{
        draw();
        lastDrawTimestamp = drawSchedule.clock;
        forceNextDraw = false;
      }}
      requestAnimationFrame(animate);
    }}

    renderer.domElement.addEventListener("pointerdown", (event) => {{
      dragging = true;
      cameraTouched = true;
      dragX = event.clientX;
      dragY = event.clientY;
      renderer.domElement.setPointerCapture(event.pointerId);
    }});
    renderer.domElement.addEventListener("pointermove", (event) => {{
      if (!dragging) {{
        return;
      }}
      const deltaX = event.clientX - dragX;
      const deltaY = event.clientY - dragY;
      dragX = event.clientX;
      dragY = event.clientY;
      cameraTouched = true;
      yaw -= deltaX * 0.01;
      pitch = Math.max(-1.2, Math.min(1.2, pitch - deltaY * 0.01));
      requestPreviewRedraw();
    }});
    renderer.domElement.addEventListener("pointerup", () => {{
      dragging = false;
    }});
    speedInput.addEventListener("input", () => {{
      speed = parseFloat(speedInput.value);
      requestPreviewRedraw();
    }});
    function refreshPauseLabel() {{
      const ended = !playbackState.loopable && frameCursor >= playbackState.frames.length - 1;
      pauseToggleButton.textContent = paused ? (ended ? "Replay" : "Resume") : "Pause";
    }}
    function togglePlayback() {{
      if (paused && !playbackState.loopable && frameCursor >= playbackState.frames.length - 1) {{
        frameCursor = 0;
      }}
      paused = !paused;
      lastTimestamp = null;
      refreshPauseLabel();
      requestPreviewRedraw();
    }}
    pauseToggleButton.addEventListener("click", () => {{
      togglePlayback();
    }});
    fixedRootInput.addEventListener("change", () => {{
      fixedRoot = fixedRootInput.checked;
      activeVerticalMovementAnchor = computeActiveVerticalMovementAnchor(playbackState.boundsFrames);
      invalidateSceneBoundsCache();
      applySceneReframe();
    }});
    lockYRootInput.addEventListener("change", () => {{
      lockYRoot = lockYRootInput.checked;
      activeVerticalMovementAnchor = computeActiveVerticalMovementAnchor(playbackState.boundsFrames);
      invalidateSceneBoundsCache();
      applySceneReframe();
    }});
    lockPlantedFeetInput.addEventListener("change", () => {{
      lockPlantedFeet = lockPlantedFeetInput.checked;
      activeVerticalMovementAnchor = computeActiveVerticalMovementAnchor(playbackState.boundsFrames);
      invalidateSceneBoundsCache();
      applySceneReframe();
    }});
    lockPlantedHandsInput.addEventListener("change", () => {{
      lockPlantedHands = lockPlantedHandsInput.checked;
      activeHandSupportAnchor = computeActiveHandSupportAnchor(playbackState.boundsFrames);
      activeVerticalMovementAnchor = computeActiveVerticalMovementAnchor(playbackState.boundsFrames);
      invalidateSceneBoundsCache();
      applySceneReframe();
    }});
    autoWorldAlignmentInput.addEventListener("change", () => {{
      autoWorldAlignmentEnabled = autoWorldAlignmentInput.checked;
      activeVerticalMovementAnchor = computeActiveVerticalMovementAnchor(playbackState.boundsFrames);
      invalidateSceneBoundsCache();
      applySceneReframe();
    }});
    sceneInvertedInput.addEventListener("change", () => {{
      sceneInverted = sceneInvertedInput.checked;
      activeVerticalMovementAnchor = computeActiveVerticalMovementAnchor(playbackState.boundsFrames);
      invalidateSceneBoundsCache();
      applySceneReframe();
    }});
    modelRotationXInput.addEventListener("input", updateManualModelRotationFromControls);
    modelRotationYInput.addEventListener("input", updateManualModelRotationFromControls);
    modelRotationZInput.addEventListener("input", updateManualModelRotationFromControls);
    resetModelRotationButton.addEventListener("click", () => {{
      manualModelRotationXDegrees = 0.0;
      manualModelRotationYDegrees = 0.0;
      manualModelRotationZDegrees = 0.0;
      syncManualModelRotationControls();
      activeVerticalMovementAnchor = computeActiveVerticalMovementAnchor(playbackState.boundsFrames);
      invalidateSceneBoundsCache();
      applySceneReframe();
    }});
    showComparisonOverlayInput.addEventListener("change", () => {{
      showComparisonOverlay = showComparisonOverlayInput.checked && comparisonFrames.length > 0;
      if (!showComparisonOverlay) {{
        hideComparisonOverlay();
      }}
      invalidateSceneBoundsCache();
      applySceneReframe();
    }});
    showRawComparisonOverlayInput.addEventListener("change", () => {{
      showRawComparisonOverlay = showRawComparisonOverlayInput.checked && rawComparisonFrames.length > 0;
      if (!showRawComparisonOverlay) {{
        hideComparisonOverlay();
      }}
      invalidateSceneBoundsCache();
      applySceneReframe();
    }});
    function syncPreviewTuningControls() {{
      previewDominantCutoff = Math.max(0.1, Math.min(1.0, Number(previewDominantCutoffInput.value) || 0.65));
      previewNonDominantDamping = Math.max(0.0, Math.min(1.0, Number(previewNonDominantDampingInput.value) || 0.0));
      previewResidualScale = Math.max(0.0, Math.min(2.0, Number(previewResidualScaleInput.value) || 0.0));
      previewDominantCutoffValue.textContent = previewDominantCutoff.toFixed(2);
      previewNonDominantDampingValue.textContent = previewNonDominantDamping.toFixed(2);
      previewResidualScaleValue.textContent = previewResidualScale.toFixed(2);
      invalidateSceneBoundsCache();
      refreshSceneFrame();
    }}
    previewDominantCutoffInput.value = previewDominantCutoff.toFixed(2);
    previewNonDominantDampingInput.value = previewNonDominantDamping.toFixed(2);
    previewResidualScaleInput.value = previewResidualScale.toFixed(2);
    previewDominantCutoffInput.addEventListener("input", syncPreviewTuningControls);
    previewNonDominantDampingInput.addEventListener("input", syncPreviewTuningControls);
    previewResidualScaleInput.addEventListener("input", syncPreviewTuningControls);
    loopSelect.addEventListener("change", () => {{
      setSelectedLoop(parseInt(loopSelect.value, 10));
    }});
    setSectionStartFromFrameButton.addEventListener("click", () => {{
      setSectionBoundaryFromCurrentFrame("start");
    }});
    setSectionEndFromFrameButton.addEventListener("click", () => {{
      setSectionBoundaryFromCurrentFrame("end");
    }});
    applySectionRangeButton.addEventListener("click", () => {{
      applySectionRangeFromInputs();
    }});
    resetSectionRangeButton.addEventListener("click", () => {{
      resetSectionRangeToFullClip();
    }});
    downloadWearSkeletonButton.addEventListener("click", () => {{
      downloadBakedWearSkeleton();
    }});
    zoomInput.addEventListener("input", () => {{
      cameraTouched = true;
      zoom = parseFloat(zoomInput.value);
      resize();
    }});
    window.addEventListener("keydown", (event) => {{
      if (event.code !== "Space") {{
        return;
      }}
      const tagName = document.activeElement?.tagName ?? "";
      if (tagName === "INPUT" || tagName === "SELECT" || tagName === "BUTTON") {{
        return;
      }}
      event.preventDefault();
      togglePlayback();
    }});
    window.addEventListener("resize", resize);
    refreshPauseLabel();
    activeRootAnchor = computeActiveRootAnchor(playbackState.boundsFrames);
    activeHandSupportAnchor = computeActiveHandSupportAnchor(playbackState.boundsFrames);
    activeVerticalMovementAnchor = computeActiveVerticalMovementAnchor(playbackState.boundsFrames);
    syncPreviewTuningControls();
    applyUrlPreviewParameters();
    if (payload.bakedWearPayload) {{
      configureBakedWearPayloadForReview(payload.bakedWearPayload, {{ interactive: true }});
    }}
    frameCursor = findFrameCursorClosestToBoundsCenter();
    refreshSceneFrame();
    resize();
    draw();
    requestAnimationFrame(animate);
    </script>
</body>
</html>
"""
