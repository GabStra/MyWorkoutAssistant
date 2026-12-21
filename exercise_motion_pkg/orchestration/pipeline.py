from __future__ import annotations

from exercise_motion_pkg.reconstruction_compat import loads_reconstruction_metadata, retained_reconstruction_path

import importlib.util
import hashlib
import json
import os
import shutil
import statistics
import subprocess
import sys
import time
import uuid
from dataclasses import asdict, fields, replace
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from exercise_motion_pkg.contracts.source_paths import source_inputs
from exercise_motion_pkg.cleanup import (
    CleanupStats,
    cleanup_motion_clip,
    ground_contact_mode_allows_floor_support,
)
from exercise_motion_pkg.gpu_lock import exclusive_gpu_device, gpu_stage_lock, resolve_stage_cuda_device
from exercise_motion_pkg.stage_cache import (
    cache_key, cache_key_with_components, load_stage, record_key_components, save_stage, stage_lock,
)
from exercise_motion_pkg.ground import (
    GroundMetadata,
    estimate_native_ground_plane_from_source_support,
    generate_ground_metadata,
)
from exercise_motion_pkg.motion_io import load_motion_json, save_motion_json
from exercise_motion_pkg.models import MotionClip, MotionFrame
from exercise_motion_pkg.paths import PipelinePaths
from exercise_motion_pkg.preview import (
    ensure_three_module_asset,
    write_preview_html,
    write_wear_skeleton_json,
)
from exercise_motion_pkg.retarget_contract import build_target_rig_contract
from exercise_motion_pkg.spinepose_reconstruction_correction import apply_spinepose_to_motion_clip
from exercise_motion_pkg.structural_refinement import refine_motion_clip_structurally
from exercise_motion_pkg.reconstruction_convert import normalize_reconstruction_output
from exercise_motion_pkg.reconstruction_retarget_source import export_reconstruction_retarget_source
from exercise_motion_pkg.reconstruction_runner import (
    DEFAULT_RECONSTRUCTION_DOCKER_IMAGE,
    DEFAULT_RECONSTRUCTION_DOCKER_SHM_SIZE,
)
from exercise_motion_pkg.reconstruction_smpl_preview import (
    load_reconstruction_smpl_mesh_sequence,
    write_baked_reconstruction_smpl_preview_json,
)
from exercise_motion_pkg.video_world_alignment import (
    align_motion_clip_to_video,
    assess_gvhmr_scene_depth_registration,
    discover_source_pose_reference_path,
    load_source_pose_payload,
)
from exercise_motion_pkg.discovery_contract import download_youtube
from exercise_motion_pkg.youtube_sanitization import sanitize_video_for_processing
from exercise_motion_pkg.video_materialization_cache import default_reconstruction_global_cache_dir
from exercise_motion_pkg.video_utils import read_basic_video_metadata, trim_video


RECONSTRUCTION_COORDINATE_SPACE = "camera"
SPINEPOSE_COMMAND_ENV_VAR = "EXERCISE_MOTION_SPINEPOSE_COMMAND"
SPINEPOSE_CONDA_ENV_ENV_VAR = "EXERCISE_MOTION_SPINEPOSE_CONDA_ENV"
DEFAULT_SPINEPOSE_OUTPUT_DIR_NAME = "spinepose_json"
SPINEPOSE_CLI_NAME = "spinepose"
DEFAULT_SPINEPOSE_CONDA_ENV_NAME = "spinepose"
RECONSTRUCTION_GLOBAL_CACHE_VERSION = 5
RECONSTRUCTION_LOCAL_CACHE_MANIFEST_NAME = "cache_manifest.json"
RUNTIME_SOURCE_SUFFIXES = frozenset({
    ".py", ".pyi", ".yaml", ".yml", ".json", ".toml", ".cfg", ".ini",
    ".sh", ".bat", ".ps1", ".c", ".cc", ".cpp", ".h", ".hpp", ".txt",
})
RUNTIME_SOURCE_EXCLUDED_DIRS = frozenset({
    ".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    ".venv", "venv", "checkpoints", "dataset", "datasets",
    "output", "outputs", "results", "logs",
})
SPINEPOSE_NO_DISPLAY_BOOTSTRAP = (
    "import ctypes, os, pathlib, site; "
    "_dll_dirs=[str(_p) for _root in site.getsitepackages() "
    "for _rel in ('cuda_runtime/bin','cublas/bin','cufft/bin','cudnn/bin','cuda_nvrtc/bin','nvjitlink/bin') "
    "for _p in (pathlib.Path(_root)/'nvidia'/_rel,) if _p.exists()]; "
    "[os.add_dll_directory(_d) for _d in _dll_dirs if hasattr(os, 'add_dll_directory')]; "
    "os.environ['PATH']=os.pathsep.join(_dll_dirs+[os.environ.get('PATH','')]); "
    "[ctypes.WinDLL(str(_dll)) for _d in _dll_dirs for _dll in pathlib.Path(_d).glob('*.dll') if 'cudnn' in _dll.name.lower()]; "
    "import onnxruntime as ort; "
    "getattr(ort, 'preload_dlls', lambda **kwargs: None)(directory=''); "
    "import cv2; "
    "cv2.imshow=lambda *args, **kwargs: None; "
    "cv2.waitKey=lambda *args, **kwargs: -1; "
    "cv2.destroyAllWindows=lambda *args, **kwargs: None; "
    "from spinepose.inference import main; "
    "main()"
)
SPINEPOSE_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp"}
EQUIPMENT_SUPPORTED_MODES = {"seated", "lying"}


def support_mode_allows_video_floor_alignment(support_mode_hint: str | None) -> bool:
    return str(support_mode_hint or "").strip().casefold() not in EQUIPMENT_SUPPORTED_MODES


def assert_equipment_supported_orientation(
    clip: MotionClip,
    *,
    support_mode_hint: str | None,
) -> None:
    """Reject post-processing that turns a contractually lying body upright."""
    if str(support_mode_hint or "").strip().casefold() != "lying":
        return
    torso_axes = []
    for frame in clip.frames:
        pelvis = frame.joints.get("pelvis")
        neck = frame.joints.get("neck")
        if pelvis is None or neck is None:
            continue
        torso_axes.append(
            (
                abs(neck[1] - pelvis[1]),
                ((neck[0] - pelvis[0]) ** 2 + (neck[2] - pelvis[2]) ** 2) ** 0.5,
            )
        )
    if not torso_axes:
        return
    median_vertical = statistics.median(axis[0] for axis in torso_axes)
    median_horizontal = statistics.median(axis[1] for axis in torso_axes)
    if median_horizontal <= median_vertical:
        raise ValueError(
            "Lying support orientation was lost during motion post-processing: "
            f"median horizontal torso span {median_horizontal:.4f} is not greater "
            f"than vertical span {median_vertical:.4f}."
        )


class IncompleteReconstructionTrackingError(ValueError):
    """RECONSTRUCTION returned motion, but its selected subject track misses part of the requested cut."""

    def __init__(
        self,
        message: str,
        *,
        requested_start_seconds: float,
        requested_end_seconds: float | None,
        retained_start_seconds: float,
        retained_end_seconds: float,
    ) -> None:
        super().__init__(message)
        self.requested_start_seconds = requested_start_seconds
        self.requested_end_seconds = requested_end_seconds
        self.retained_start_seconds = retained_start_seconds
        self.retained_end_seconds = retained_end_seconds


@dataclass(frozen=True)
class GenerateRequest:
    exercise_slug: str
    workspace: Path
    youtube_url: str | None = None
    video_path: Path | None = None
    source_frame_clock_path: Path | None = None
    reconstruction_results_pkl: Path | None = None
    reuse_reconstruction_cache: bool = True
    reconstruction_global_cache_dir: Path | None = None
    body_model_root: Path | None = None
    use_reconstruction_docker: bool = True
    reconstruction_docker_image: str = DEFAULT_RECONSTRUCTION_DOCKER_IMAGE
    reconstruction_docker_gpus: str = "all"
    reconstruction_docker_shm_size: str = DEFAULT_RECONSTRUCTION_DOCKER_SHM_SIZE
    use_warm_gvhmr_worker: bool = False
    gvhmr_stage_split: bool = False
    gvhmr_worker_session_dir: Path | None = None
    gvhmr_worker_mount_root: Path | None = None
    gvhmr_worker_timeout_seconds: float | None = None
    reconstruction_timeout_seconds: float | None = None
    require_reconstruction_cache: bool = False
    motion_reconstruction_backend: str = "gvhmr"
    structural_refinement_enabled: bool = True
    structural_refinement_vertical_only: bool = False
    spinepose_enabled: bool = False
    spinepose_json_dir: Path | None = None
    spinepose_command: str | None = None
    spinepose_output_dir: Path | None = None
    spinepose_mode: str = "large"
    spinepose_model_version: str = "v2"
    spinepose_device: str = "cuda"
    spinepose_reuse_cache: bool = True
    spinepose_gain: float = 1.0
    spinepose_max_degrees: float = 35.0
    spinepose_invert: bool = False
    spinepose_smoothing_window: int = 9
    spinepose_merge_mode: str = "motion"
    normalized_motion_json: Path | None = None
    one_euro_min_cutoff: float = 0.6
    one_euro_beta: float = 0.05
    one_euro_derivative_cutoff: float = 1.0
    motion_threshold: float = 0.015
    padding_frames: int = 3
    dominant_chain_ratio: float = 0.65
    non_dominant_damping: float = 1.0
    non_dominant_radius_scale: float = 1.0
    motion_tuning_enabled: bool = True
    gvhmr_scene_depth_preflight: bool = False
    ground_contact_mode: str = "unknown"
    support_mode_hint: str | None = None
    source_foot_support_evidence: dict[str, Any] | None = None
    source_foot_support_video_path: Path | None = None
    rigid_paired_hands_required: bool = False
    horizontal_torso_required: bool = False
    export_reconstruction_smpl_preview: bool = False
    source_start_seconds: float | None = None
    source_end_seconds: float | None = None
    output_crop_start_seconds: float | None = None
    output_crop_end_seconds: float | None = None
    allow_incomplete_reconstruction_boundary_crop: bool = False
    stage_identity: dict[str, Any] | None = None
    reconstruction_output_rotation_degrees: float = 0.0
    youtube_cookies: Path | None = None
    source_pose_reference_path: Path | None = None
    video_world_alignment_enabled: bool = True
    candidate_deadline: float | None = None
    # Attach to the supervisor-owned shared llama.cpp server for any vision
    # inference (SHARED_LLAMA_SERVER.md); default off keeps per-session servers.
    shared_llama_server: bool = False
    shared_llama_server_session_dir: Path | None = None

    def __post_init__(self) -> None:
        if self.gvhmr_stage_split and not (self.use_warm_gvhmr_worker and self.shared_llama_server):
            raise ValueError("GVHMR stage split requires warm workers and a supervised shared llama server.")
        if self.motion_reconstruction_backend != "gvhmr":
            raise ValueError("Only the GVHMR reconstruction backend is supported.")
        if self.spinepose_merge_mode != "motion":
            raise ValueError("GVHMR SpinePose correction requires motion merge mode.")


@dataclass(frozen=True)
class GenerateResult:
    manifest_path: Path
    preview_html_path: Path
    raw_preview_html_path: Path
    wear_skeleton_json_path: Path
    cleaned_motion_json_path: Path
    raw_motion_json_path: Path
    target_rig_contract_path: Path
    retarget_source_path: Path | None
    smpl_preview_json_path: Path | None
    copied_input_video_path: Path
    cleanup_stats: CleanupStats
    ground_metadata_path: Path | None
    motion_tuning_enabled: bool
    reconstruction_results_pkl: Path | None = None
    reconstruction_cache_status: str = "not_used"
    timings: dict[str, Any] | None = None


@dataclass(frozen=True)
class ReconstructionResultsSource:
    path: Path
    cache_status: str
    should_run_reconstruction: bool


def _source_pose_on_motion_clock(
    source_pose: dict[str, Any] | None,
    *,
    source_pose_reference_path: Path | None,
    source_frame_clock_path: Path | None,
    input_video_path: Path,
    source_workspace_path: Path | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str | None]:
    """Bind cut-local pose samples to the exact parent exposures used by motion.

    A requested cut start is not an exposure timestamp. The mapping is accepted
    only when the selected video, pose reference, parent video, and both frame
    clock receipts agree through the shared verifier.
    """
    if not isinstance(source_pose, dict):
        return None, None, None
    if source_pose_reference_path is None:
        return None, None, "source_pose_reference_path_unavailable"
    try:
        from exercise_motion_pkg.pose_fidelity import _canonical_source_pose_timeline
        from exercise_motion_pkg.source_frame_clock import (
            load_verified_source_frame_clock,
            source_frame_clock_path_for_video,
            verified_source_timeline_mapping,
        )

        clock_path = source_frame_clock_path or source_frame_clock_path_for_video(input_video_path)
        receipt = load_verified_source_frame_clock(clock_path, expected_video_path=input_video_path)
        mapping = verified_source_timeline_mapping(
            workspace=(source_workspace_path or
                       source_pose_reference_path.expanduser().resolve().parent.parent),
            source_pose=source_pose,
            clock_receipt=receipt,
            expected_motion_video_path=input_video_path,
            source_pose_reference_path=source_pose_reference_path,
        )
        if mapping is None:
            return None, None, "source_timeline_mapping_unavailable"
        mapped_pose, mapping_error = _canonical_source_pose_timeline(
            source_pose,
            {"sourcePoseCameraReference": {"sourceTimelineMapping": mapping}},
        )
        if mapping_error or not isinstance(mapped_pose, dict):
            return None, None, mapping_error or "source_timeline_mapping_unavailable"
        return mapped_pose, mapping, None
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError) as error:
        return None, None, f"source_timeline_mapping_unavailable:{type(error).__name__}"


def retain_source_camera_for_passthrough(
    clip: MotionClip,
    *,
    source_pose_reference_path: Path | None,
    source_frame_clock_path: Path | None,
    input_video_path: Path,
    source_workspace_path: Path | None = None,
) -> tuple[MotionClip, dict[str, Any]]:
    """Attach verified camera calibration metadata without changing motion.

    The raw-preview profile skips cleanup and structural IK, but downstream
    source-camera checks still need a calibrated projection tied to the exact
    source-pose timeline. Reuse the same pose/clock verifier and camera
    calibration owner as the normal tuned path; the returned clip shares the
    input frames unchanged. An external refreshed observation receipt may use
    the original source workspace for video/selection/clock provenance. The clip
    must still be immutable pre-cleanup calibration geometry, not a fitted
    candidate whose errors could steer the camera.
    """
    if source_pose_reference_path is None or not source_pose_reference_path.is_file():
        return clip, {"available": False, "reason": "source_pose_reference_unavailable"}
    source_pose = load_source_pose_payload(source_pose_reference_path.expanduser().resolve())
    if not isinstance(source_pose, dict):
        return clip, {"available": False, "reason": "source_pose_payload_unavailable"}
    from exercise_motion_pkg.fitting.anatomy.pose_reference import verify_source_pose

    source_pose = verify_source_pose(source_pose, input_video_path)
    mapped_pose, mapping, mapping_error = _source_pose_on_motion_clock(
        source_pose,
        source_pose_reference_path=source_pose_reference_path,
        source_frame_clock_path=source_frame_clock_path,
        input_video_path=input_video_path,
        source_workspace_path=source_workspace_path,
    )
    if not isinstance(mapped_pose, dict) or not isinstance(mapping, dict):
        return clip, {
            "available": False,
            "reason": mapping_error or "source_timeline_mapping_unavailable",
        }

    calibrated_input = replace(
        clip,
        metadata={**clip.metadata, "sourceTimelineMapping": mapping},
    )
    from exercise_motion_pkg.structural_refinement import retain_camera_through_cleanup

    calibrated = retain_camera_through_cleanup(calibrated_input, calibrated_input, mapped_pose)
    registration = calibrated.metadata.get("sourcePoseRegistration")
    camera = registration.get("camera") if isinstance(registration, dict) else None
    if calibrated.frames is not calibrated_input.frames:
        raise RuntimeError("passthrough camera calibration unexpectedly changed motion frames")
    if not isinstance(camera, dict) or camera.get("available") is not True \
            or not camera.get("cameraImageTransform"):
        from exercise_motion_pkg.pose_fidelity import source_timeline_mapping_identity

        return calibrated, {
            "available": False,
            "reason": (camera or {}).get("reason", "source_camera_calibration_unavailable"),
            "sourceTimelineMappingIdentity": source_timeline_mapping_identity(mapping),
        }
    return calibrated, {
        "available": True,
        "sourceTimelineMappingIdentity": camera.get("sourceTimelineMappingIdentity"),
    }


def record_gvhmr_scene_depth_preflight(
    *,
    enabled: bool,
    backend: str,
    raw_clip: MotionClip,
    registered_clip: MotionClip,
    video_path: Path,
    clock_path: Path | None,
    timings: dict[str, Any],
) -> None:
    if not enabled or backend != "gvhmr":
        return
    started = time.perf_counter()
    timings["gvhmrSceneDepth"] = assess_gvhmr_scene_depth_registration(
        raw_clip, registered_clip=registered_clip, video_path=video_path, clock_path=clock_path,
    )
    timings["gvhmrSceneDepthPreflightSeconds"] = round(time.perf_counter() - started, 4)


def _rebind_normalized_motion_source_frame_clock_paths(
    motion_json_path: Path,
    *,
    source_frame_clock_path: Path | None,
    input_video_path: Path,
) -> bool:
    """Rebind relocated clock paths only when every non-path receipt field matches."""
    if source_frame_clock_path is None:
        return False
    from exercise_motion_pkg.source_frame_clock import load_verified_source_frame_clock

    receipt = load_verified_source_frame_clock(
        source_frame_clock_path,
        expected_video_path=input_video_path,
    )
    payload = json.loads(motion_json_path.read_text(encoding="utf-8"))
    reconstruction = (payload.get("metadata") or {}).get("reconstruction")
    embedded = reconstruction.get("sourceFrameClock") if isinstance(reconstruction, dict) else None
    if not isinstance(embedded, dict):
        return False
    if any(
        embedded.get(key) != receipt.get(key)
        for key in ("sourceVideoSha256", "outputVideoSha256")
    ):
        return False
    frames = payload.get("frames")
    clock_frames = receipt.get("frames")
    if not isinstance(frames, list) or not frames or not isinstance(clock_frames, list):
        return False
    for frame in frames:
        if not isinstance(frame, dict):
            return False
        inference_index = frame.get("inferenceFrameIndex")
        if type(inference_index) is not int or not 0 <= inference_index < len(clock_frames):
            return False
        source_reference = clock_frames[inference_index]
        if (
            frame.get("sourceFrameIndex") != source_reference.get("sourceFrameIndex")
            or not isinstance(frame.get("sourceTimeSec"), (int, float))
            or abs(float(frame["sourceTimeSec"]) - float(source_reference["sourceTimeSec"])) > 1e-6
        ):
            return False
    path_fields = {"sourceVideoPath", "outputVideoPath"}
    if all(embedded.get(key) == receipt.get(key) for key in path_fields):
        return False
    embedded.update({key: receipt[key] for key in path_fields})
    temporary_path = motion_json_path.with_name(f"{motion_json_path.name}.tmp")
    temporary_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary_path.replace(motion_json_path)
    return True


@dataclass(frozen=True)
class SpinePoseJsonSource:
    json_dir: Path | None
    payload: dict[str, Any]


def default_reconstruction_results_pkl(reconstruction_output_dir: Path, input_video_path: Path) -> Path:
    return retained_reconstruction_path(
        reconstruction_output_dir / input_video_path.stem / "reconstruction_output.pkl"
    )


def reconstruction_output_dir_for_uncached_generation(
    output_root: Path,
    *,
    cache_key_value: str,
    input_video_path: Path,
    request: GenerateRequest,
) -> Path:
    """Choose a content-keyed root, isolating unvalidated final outputs."""
    output_dir = output_root / cache_key_value
    has_stale_reconstruction_result = default_reconstruction_results_pkl(output_dir, input_video_path).exists()
    has_stale_gvhmr_prediction = (
        request.motion_reconstruction_backend == "gvhmr"
        and (
            output_dir / "demo" / input_video_path.stem / "hmr4d_results.pt"
        ).exists()
    )
    if not request.reuse_reconstruction_cache or has_stale_reconstruction_result or has_stale_gvhmr_prediction:
        # GVHMR trusts hmr4d_results.pt existence as proof that inference has
        # completed. A RECONSTRUCTION pkl without a valid cache manifest is similarly
        # untrusted, so neither may be reused as an intermediate on a cache miss.
        # Keep content-keyed preprocessed features reusable when no final output
        # exists and the request permits cache reuse.
        output_dir = output_dir / f"attempt-{uuid.uuid4().hex}"
    return output_dir


def _sha256_file(path: Path) -> str:
    resolved = path.expanduser().resolve()
    digest = hashlib.sha256()
    with resolved.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    result = digest.hexdigest()
    return result


def _runtime_source_tree_identity(source_root: Path) -> str | None:
    """Hash runtime source/config content, independent of size or mtime."""
    source_root = source_root.expanduser().resolve()
    if not source_root.is_dir():
        return None
    digest = hashlib.sha256()
    file_count = 0
    try:
        for current_root, directory_names, file_names in os.walk(source_root):
            directory_names[:] = sorted(
                name for name in directory_names
                if name not in RUNTIME_SOURCE_EXCLUDED_DIRS
            )
            for file_name in sorted(file_names):
                path = Path(current_root) / file_name
                if (
                    (path.suffix.lower() not in RUNTIME_SOURCE_SUFFIXES and path.suffix)
                    or not path.is_file()
                ):
                    continue
                relative = path.relative_to(source_root).as_posix().encode("utf-8")
                digest.update(len(relative).to_bytes(8, "big"))
                digest.update(relative)
                with path.open("rb") as stream:
                    for block in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(block)
                file_count += 1
    except OSError:
        return None
    return f"source-tree-v1:{file_count}:{digest.hexdigest()}"


def _git_worktree_content_identity(repository_root: Path) -> str | None:
    """Identify a repository's commit plus tracked and untracked worktree bytes."""
    repository_root = repository_root.expanduser().resolve()
    try:
        revision = subprocess.run(
            ["git", "-C", str(repository_root), "rev-parse", "HEAD"],
            capture_output=True, text=True, check=False, timeout=5.0,
        )
        if revision.returncode != 0 or not revision.stdout.strip():
            return None
        diff = subprocess.run(
            ["git", "-C", str(repository_root), "diff", "--binary", "--submodule=diff", "HEAD"],
            capture_output=True, check=False, timeout=15.0,
        )
        untracked = subprocess.run(
            ["git", "-C", str(repository_root), "ls-files", "--others", "--exclude-standard", "-z"],
            capture_output=True, check=False, timeout=5.0,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if diff.returncode != 0 or untracked.returncode != 0:
        return None
    digest = hashlib.sha256()
    revision_bytes = revision.stdout.strip().encode("ascii", errors="replace")
    digest.update(revision_bytes)
    digest.update(diff.stdout)
    try:
        for encoded_path in untracked.stdout.split(b"\0"):
            if not encoded_path:
                continue
            relative = os.fsdecode(encoded_path)
            path = repository_root / relative
            relative_bytes = encoded_path
            digest.update(len(relative_bytes).to_bytes(8, "big"))
            digest.update(relative_bytes)
            if path.is_symlink():
                target = os.fsencode(os.readlink(path))
                digest.update(b"symlink\0")
                digest.update(target)
            elif path.is_file():
                digest.update(b"file\0")
                with path.open("rb") as stream:
                    for block in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(block)
            else:
                return None
    except OSError:
        return None
    return f"git-worktree-v1:{revision_bytes.decode('ascii', errors='replace')}:{digest.hexdigest()}"


def _repository_runtime_identity(
    repository_root: Path,
    *,
    runtime_files: tuple[Path, ...] = (),
) -> str | None:
    """Combine repository state with byte hashes for runtime assets outside Git."""
    source_identity = _runtime_source_tree_identity(repository_root)
    if source_identity is None:
        return None
    git_identity = _git_worktree_content_identity(repository_root)
    digest = hashlib.sha256()
    digest.update(source_identity.encode("utf-8"))
    digest.update((git_identity or "git-identity-unavailable").encode("utf-8"))
    for path in sorted((p.expanduser().resolve() for p in runtime_files), key=str):
        digest.update(str(path).encode("utf-8"))
        if not path.is_file():
            digest.update(b"missing")
            continue
        try:
            digest.update(_sha256_file(path).encode("ascii"))
        except OSError:
            return None
    return f"repository-runtime-v1:{digest.hexdigest()}"


def docker_image_identity(image: str) -> str | None:
    """Resolve a tag to Docker's immutable image config ID."""
    try:
        inspected = subprocess.run(
            ["docker", "image", "inspect", "--format", "{{.Id}}", image],
            capture_output=True,
            text=True,
            check=False,
            timeout=10.0,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    identity = inspected.stdout.strip()
    if inspected.returncode != 0 or not identity.startswith("sha256:"):
        return None
    return identity


def reconstruction_runtime_identity(request: GenerateRequest) -> dict[str, Any]:
    """Return content identity for the reconstruction runtime and cache safety."""
    if request.motion_reconstruction_backend != "gvhmr":
        raise ValueError("Only the GVHMR reconstruction backend is supported.")
    identity: dict[str, Any] = {
        "backend": request.motion_reconstruction_backend,
        "dockerImageTag": request.reconstruction_docker_image if request.use_reconstruction_docker else None,
        "dockerImageId": None,
        "repositoryIdentity": None,
        "cacheable": True,
    }
    if request.normalized_motion_json is not None:
        identity["backend"] = "normalized_motion"
        return identity
    if request.reconstruction_results_pkl is not None:
        identity["backend"] = "explicit_reconstruction_results"
        return identity
    if request.use_warm_gvhmr_worker and not request.gvhmr_stage_split:
        from exercise_motion_pkg.gvhmr_runner import read_worker_startup, resolve_gvhmr_warm_worker_session_dir

        session = resolve_gvhmr_warm_worker_session_dir(request.gvhmr_worker_session_dir)
        startup = read_worker_startup(session) or {}
        # A lazy worker has no ready record when the first cache key is computed.
        # The launcher owns placement. Verify the actual job before publishing.
        planned = os.environ.get("EXERCISE_MOTION_GVHMR_FEATURE_DEVICES")
        pose_device = startup.get("vitPoseGpuDevice")
        if planned:
            identity["gvhmrFeatureDevices"] = planned.split(",")
        elif pose_device is not None and pose_device != startup.get("gpuDevice"):
            # Separate numerically distinct dual-GPU outputs without hashing volatile startup times.
            identity["gvhmrFeatureDevices"] = [startup["gpuDevice"], pose_device]
    if request.use_reconstruction_docker:
        image_id = docker_image_identity(request.reconstruction_docker_image)
        identity["dockerImageId"] = image_id
        if image_id is None:
            identity["cacheable"] = False
            identity["unresolvedIdentityNonce"] = uuid.uuid4().hex
    if request.motion_reconstruction_backend == "gvhmr":
        identity["gvhmrSourceTreeIdentity"] = gvhmr_source_tree_identity()
        if identity["gvhmrSourceTreeIdentity"] in (None, "unavailable"):
            identity["cacheable"] = False
            identity["unresolvedIdentityNonce"] = uuid.uuid4().hex
    return identity


def _verify_feature_devices(identity: dict[str, Any], startup: dict[str, Any] | None) -> None:
    startup = startup or {}
    device = startup.get("gpuDevice")
    pose = startup.get("vitPoseGpuDevice", device)
    actual = [device, pose] if device != pose else None
    if actual != identity.get("gvhmrFeatureDevices"):
        raise RuntimeError(f"GVHMR feature placement changed before cache publication: "
                           f"expected {identity.get('gvhmrFeatureDevices')}, got {actual}")


def reconstruction_content_cache_key(
    request: GenerateRequest,
    input_video_path: Path,
    *,
    runtime_identity: dict[str, Any] | None = None,
) -> str:
    runtime_identity = runtime_identity or reconstruction_runtime_identity(request)
    digest = hashlib.sha256()
    digest.update(f"reconstruction-global-cache-v{RECONSTRUCTION_GLOBAL_CACHE_VERSION}\n".encode("utf-8"))
    digest.update(
        json.dumps(
            {
                "motionReconstructionBackend": request.motion_reconstruction_backend,
                "runtimeIdentity": runtime_identity,
                "gvhmrBetasExport": (
                    "neutral_smpl_v2"
                    if request.motion_reconstruction_backend == "gvhmr"
                    else None
                ),
                "outputRotationDegrees": request.reconstruction_output_rotation_degrees,
            },
            sort_keys=True,
        ).encode("utf-8")
    )
    if request.motion_reconstruction_backend == "gvhmr":
        for path in source_inputs(gvhmr_runtime_dependency_paths()):
            digest.update(str(path).encode("utf-8"))
            if path.is_file():
                with path.open("rb") as handle:
                    while chunk := handle.read(1024 * 1024):
                        digest.update(chunk)
        digest.update(str(runtime_identity.get("gvhmrSourceTreeIdentity")).encode("utf-8"))
    with input_video_path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def gvhmr_runtime_dependency_paths() -> tuple[Path, ...]:
    """Logical inputs expanded once by the reconstruction and processing key builders."""
    repository_root = Path(__file__).resolve().parents[2]
    return (
        repository_root / "exercise_motion_pkg" / "gvhmr_runner.py",
        repository_root / "exercise_motion_pkg" / "gvhmr_inference.py",
        repository_root / "exercise_motion_pkg" / "gvhmr_warm_worker.py",
        repository_root / "exercise_motion_pkg" / "gvhmr_pkl_export.py",
        repository_root / "docker" / "gvhmr" / "Dockerfile",
    )


def gvhmr_source_tree_identity() -> str:
    source_root = Path(__file__).resolve().parents[2] / "third_party" / "GVHMR"
    return _repository_runtime_identity(source_root) or "unavailable"


def global_reconstruction_results_pkl(
    request: GenerateRequest,
    input_video_path: Path,
    *,
    runtime_identity: dict[str, Any] | None = None,
) -> Path:
    cache_dir = request.reconstruction_global_cache_dir or default_reconstruction_global_cache_dir(request.workspace)
    return cache_dir.expanduser().resolve() / reconstruction_content_cache_key(
        request, input_video_path, runtime_identity=runtime_identity
    ) / "reconstruction_output.pkl"


def local_reconstruction_cache_matches_input(
    request: GenerateRequest,
    *,
    input_video_path: Path,
    results_pkl: Path,
    runtime_identity: dict[str, Any] | None = None,
) -> bool:
    runtime_identity = runtime_identity or reconstruction_runtime_identity(request)
    if not runtime_identity.get("cacheable", False):
        return False
    manifest_path = results_pkl.with_name(RECONSTRUCTION_LOCAL_CACHE_MANIFEST_NAME)
    try:
        payload = loads_reconstruction_metadata(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return False
    return payload.get("cacheKey") == reconstruction_content_cache_key(
        request, input_video_path, runtime_identity=runtime_identity
    )


def write_local_reconstruction_cache_manifest(
    request: GenerateRequest,
    *,
    input_video_path: Path,
    results_pkl: Path,
    runtime_identity: dict[str, Any] | None = None,
) -> Path:
    runtime_identity = runtime_identity or reconstruction_runtime_identity(request)
    manifest_path = results_pkl.with_name(RECONSTRUCTION_LOCAL_CACHE_MANIFEST_NAME)
    payload = {
        "schemaVersion": 1,
        "cacheKey": reconstruction_content_cache_key(
            request, input_video_path, runtime_identity=runtime_identity
        ),
        "sourceInputVideo": str(input_video_path),
        "resultsPkl": str(results_pkl),
    }
    manifest_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return manifest_path


def reusable_reconstruction_results_pkl(
    request: GenerateRequest,
    input_video_path: Path,
    *,
    runtime_identity: dict[str, Any] | None = None,
) -> Path | None:
    if not request.reuse_reconstruction_cache:
        return None
    runtime_identity = runtime_identity or reconstruction_runtime_identity(request)
    if not runtime_identity.get("cacheable", False):
        return None
    cache_key = reconstruction_content_cache_key(request, input_video_path, runtime_identity=runtime_identity)
    output_root = PipelinePaths.create(request.workspace, request.exercise_slug).raw_dir / "reconstruction"
    for root in (output_root / cache_key, output_root):
        local = default_reconstruction_results_pkl(root, input_video_path)
        if (local.is_file() and local.stat().st_size > 0
                and local_reconstruction_cache_matches_input(
                    request, input_video_path=input_video_path, results_pkl=local,
                    runtime_identity=runtime_identity,
                )):
            return local
    shared = global_reconstruction_results_pkl(request, input_video_path, runtime_identity=runtime_identity)
    if shared.is_file() and shared.stat().st_size > 0:
        return shared
    return None


def publish_global_reconstruction_results(
    request: GenerateRequest,
    *,
    input_video_path: Path,
    results_pkl: Path,
    runtime_identity: dict[str, Any] | None = None,
) -> Path:
    runtime_identity = runtime_identity or reconstruction_runtime_identity(request)
    if not runtime_identity.get("cacheable", False):
        return results_pkl
    destination = global_reconstruction_results_pkl(
        request, input_video_path, runtime_identity=runtime_identity
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(f".tmp-{os.getpid()}-{uuid.uuid4().hex}.pkl")
    shutil.copy2(results_pkl, temporary)
    temporary.replace(destination)
    metadata = {
        "schemaVersion": 1,
        "cacheKey": destination.parent.name,
        "sourceInputVideo": str(input_video_path),
        "sourceResultsPkl": str(results_pkl),
        "dockerImage": request.reconstruction_docker_image if request.use_reconstruction_docker else None,
    }
    destination.with_name("cache_manifest.json").write_text(
        json.dumps(metadata, indent=2) + "\n",
        encoding="utf-8",
    )
    return destination


def resolve_reconstruction_results_source(
    *,
    explicit_results_pkl: Path | None,
    reconstruction_output_dir: Path,
    input_video_path: Path,
    reuse_reconstruction_cache: bool,
) -> ReconstructionResultsSource:
    if explicit_results_pkl is not None:
        return ReconstructionResultsSource(
            path=explicit_results_pkl.expanduser().resolve(),
            cache_status="explicit",
            should_run_reconstruction=False,
        )

    cached_results_pkl = default_reconstruction_results_pkl(reconstruction_output_dir, input_video_path)
    if reuse_reconstruction_cache and cached_results_pkl.exists():
        return ReconstructionResultsSource(
            path=cached_results_pkl,
            cache_status="reused",
            should_run_reconstruction=False,
        )

    return ReconstructionResultsSource(
        path=cached_results_pkl,
        cache_status="generated",
        should_run_reconstruction=True,
    )


def run_generation_pipeline(
    request: GenerateRequest,
    *,
    run_reconstruction_exclusive: Callable[[Callable[[], Any]], Any] | None = None,
    run_processing_exclusive: Callable[[Callable[[], Any]], Any] | None = None,
    raw_motion_validator: Callable[[Path], None] | None = None,
) -> GenerateResult:
    """Reuse finished processing independently of later rendering/review policy."""
    checkpoint = request.workspace / request.exercise_slug / "generation_checkpoint.json"
    settings = asdict(request)
    runtime_identity = reconstruction_runtime_identity(request)
    settings["reconstructionRuntimeIdentity"] = runtime_identity
    for name in ("require_reconstruction_cache", "reuse_reconstruction_cache", "stage_identity",
                 "reconstruction_timeout_seconds", "candidate_deadline"):
        settings.pop(name, None)
    inputs = [value for value in settings.values() if isinstance(value, Path) and value.is_file()]
    inputs.extend(Path(__file__).resolve().parents[1] / name for name in (
        "pipeline.py", "cleanup.py", "temporal_contact_solver.py", "structural_refinement.py", "video_world_alignment.py",
        "leg_geometry.py", "body_frame.py", "support_contacts.py", "contact_exposures.py",
        "unidepth_runner.py",
        "preview.py", "reconstruction_convert.py", "reconstruction_retarget_source.py", "ground.py", "models.py",
        "source_frame_clock.py",
        "spinepose_reconstruction_correction.py", "foot_kinematics.py", "contact_constraints.py", "contact_trajectory.py", "articulation_trajectory.py",
        "motion_io.py", "reconstruction_compat.py", "retarget_contract.py", "reconstruction_runner.py", "pose_fidelity.py",
        "anatomical_repair.py", "chain_depth_correction.py",
    ))
    if request.motion_reconstruction_backend == "gvhmr":
        inputs.extend(gvhmr_runtime_dependency_paths())
    if request.body_model_root is not None:
        # smplx.create(..., gender="neutral") reads this asset from the
        # configured model directory. Hash the file itself because the request
        # setting contains a directory path, which cache_key intentionally does
        # not treat as a file input.
        model_root = request.body_model_root.expanduser().resolve()
        inputs.extend((
            model_root / "SMPL_NEUTRAL.pkl",
            model_root / "smpl" / "SMPL_NEUTRAL.pkl",
        ))
    key, key_components = cache_key_with_components(settings, inputs)
    with stage_lock(checkpoint):
        cached = (
            load_stage(checkpoint, key)
            if request.reuse_reconstruction_cache and runtime_identity.get("cacheable", False)
            else None
        )
        # Why a repeat call missed: the settings/inputs that differ from the previous call's key.
        changed_components = record_key_components(
            checkpoint.with_name("generation_key_components.jsonl"), key, key_components,
            hit=cached is not None)
        if cached is not None:
            path_fields = {field.name for field in fields(GenerateResult)
                           if "Path" in str(field.type)}
            values = {name: Path(value) if name in path_fields and value is not None else value
                      for name, value in cached.items()}
            values["cleanup_stats"] = CleanupStats(**values["cleanup_stats"])
            result = GenerateResult(**values)
            if raw_motion_validator is not None:
                raw_motion_validator(result.raw_motion_json_path)
            return replace(result, timings={"generationCheckpoint": "reused", "totalSeconds": 0.0},
                           reconstruction_cache_status="reused_processed")
        def generate() -> GenerateResult:
            from exercise_motion_pkg.storage import require_storage_reserve
            require_storage_reserve(request.workspace)
            return _run_generation_pipeline_uncached(
                request, run_reconstruction_exclusive=run_reconstruction_exclusive,
                raw_motion_validator=raw_motion_validator,
                runtime_identity=runtime_identity,
            )
        result = run_processing_exclusive(generate) if run_processing_exclusive is not None else generate()
        outputs = [getattr(result, field.name) for field in fields(result)
                   if isinstance(getattr(result, field.name), Path)]
        if runtime_identity.get("cacheable", False):
            save_stage(checkpoint, key, asdict(result), outputs)
        if changed_components:
            result = replace(result, timings={**(result.timings or {}), "generationKeyChangedComponents": changed_components})
        return result


def _prepare_reconstruction_source(
    request: GenerateRequest,
    *,
    raw_dir: Path,
    input_video_path: Path,
    runtime_identity: dict[str, Any],
) -> tuple[ReconstructionResultsSource, Path, str]:
    reconstruction_output_dir = raw_dir / "reconstruction"
    reconstruction_output_dir.mkdir(parents=True, exist_ok=True)
    reusable_results_pkl = reusable_reconstruction_results_pkl(
        request, input_video_path, runtime_identity=runtime_identity
    )
    # RECONSTRUCTION caches detections/features below this directory, so key it by
    # source and runtime identity. If an unvalidated final output remains,
    # the helper gives the model runner a clean attempt directory.
    if reusable_results_pkl is None and request.reconstruction_results_pkl is None:
        reconstruction_output_dir = reconstruction_output_dir_for_uncached_generation(
            reconstruction_output_dir,
            cache_key_value=reconstruction_content_cache_key(
                request, input_video_path, runtime_identity=runtime_identity
            ),
            input_video_path=input_video_path,
            request=request,
        )
    reconstruction_source = resolve_reconstruction_results_source(
        explicit_results_pkl=request.reconstruction_results_pkl or reusable_results_pkl,
        reconstruction_output_dir=reconstruction_output_dir,
        input_video_path=input_video_path,
        reuse_reconstruction_cache=False,
    )
    if reusable_results_pkl is not None and request.reconstruction_results_pkl is None:
        reconstruction_cache_status = (
            "reused_local" if reusable_results_pkl.resolve().is_relative_to((raw_dir / "reconstruction").resolve())
            else "reused_global"
        )
    else:
        reconstruction_cache_status = reconstruction_source.cache_status
    if reconstruction_source.should_run_reconstruction and request.require_reconstruction_cache:
        raise FileNotFoundError(
            "Staged finalization requires a precomputed RECONSTRUCTION cache, but none was found "
            f"for {input_video_path}."
        )
    return reconstruction_source, reconstruction_output_dir, reconstruction_cache_status


def _run_generation_pipeline_uncached(
    request: GenerateRequest,
    *,
    run_reconstruction_exclusive: Callable[[Callable[[], Any]], Any] | None = None,
    raw_motion_validator: Callable[[Path], None] | None = None,
    runtime_identity: dict[str, Any] | None = None,
) -> GenerateResult:
    runtime_identity = runtime_identity or reconstruction_runtime_identity(request)
    pipeline_started = time.perf_counter()
    timings: dict[str, Any] = {}
    if request.spinepose_merge_mode != "motion":
        raise ValueError("GVHMR SpinePose correction requires motion merge mode.")

    def record_timing(name: str, started: float) -> None:
        timings[name] = round(time.perf_counter() - started, 3)

    paths = PipelinePaths.create(request.workspace, request.exercise_slug)
    # If the caller already provides normalized motion JSON, we should not run
    # video-based world alignment stages. This keeps the post-processing
    # pipeline consistent with the “normalized-only” contract.
    video_world_alignment_should_run = (
        request.video_world_alignment_enabled
        and request.normalized_motion_json is None
        # Gravity-aligned reconstructions already provide the world basis the
        # alignment stage would estimate from video pose evidence.
        and request.motion_reconstruction_backend != "gvhmr"
    )
    stage_started = time.perf_counter()
    three_module_path = ensure_three_module_asset()
    record_timing("preparePreviewRuntimeSeconds", stage_started)
    stage_started = time.perf_counter()
    input_video_path = prepare_input_video(request, paths)
    from exercise_motion_pkg.source_frame_clock import source_frame_clock_path_for_video

    prepared_source_frame_clock_path = source_frame_clock_path_for_video(input_video_path)
    if not prepared_source_frame_clock_path.is_file():
        prepared_source_frame_clock_path = None
    _validate_prepared_source_frame_clock(
        input_video_path,
        prepared_source_frame_clock_path,
        required=request.source_frame_clock_path is not None,
    )
    record_timing("prepareInputVideoSeconds", stage_started)
    spinepose_source = resolve_spinepose_json_source(
        request=request,
        paths=paths,
        input_video_path=input_video_path,
        run_extraction_exclusive=run_reconstruction_exclusive,
    )
    active_spinepose_json_dir = spinepose_source.json_dir
    timings["spineposeSource"] = spinepose_source.payload
    raw_motion_json_path = paths.raw_dir / "motion.raw.json"
    retarget_source_path: Path | None = None
    smpl_preview_sequence = None
    smpl_preview_reference_clip = None
    smpl_preview_json_path: Path | None = None
    reconstruction_results_pkl: Path | None = None
    reconstruction_cache_status = "not_used_normalized_motion"
    if request.normalized_motion_json is not None:
        stage_started = time.perf_counter()
        shutil.copy2(request.normalized_motion_json, raw_motion_json_path)
        _rebind_normalized_motion_source_frame_clock_paths(
            raw_motion_json_path,
            source_frame_clock_path=prepared_source_frame_clock_path,
            input_video_path=input_video_path,
        )
        record_timing("copyNormalizedMotionSeconds", stage_started)
    else:
        if request.body_model_root is None:
            raise ValueError("body_model_root is required when using RECONSTRUCTION output.")
        reconstruction_source, reconstruction_output_dir, reconstruction_cache_status = (
            _prepare_reconstruction_source(
                request,
                raw_dir=paths.raw_dir,
                input_video_path=input_video_path,
                runtime_identity=runtime_identity,
            )
        )
        reconstruction_results_pkl = reconstruction_source.path
        if reconstruction_source.should_run_reconstruction:
            stage_started = time.perf_counter()
            if request.motion_reconstruction_backend == "gvhmr":
                if not request.use_reconstruction_docker:
                    raise ValueError(
                        "The GVHMR reconstruction backend currently requires Docker execution."
                    )
                def invoke_reconstruction() -> Any:
                    from exercise_motion_pkg.gvhmr_runner import run_gvhmr_locally

                    return run_gvhmr_locally(
                        input_video=input_video_path,
                        output_root=reconstruction_output_dir,
                        logs_dir=paths.logs_dir,
                        docker_image=request.reconstruction_docker_image,
                        docker_gpus=request.reconstruction_docker_gpus,
                        docker_shm_size=request.reconstruction_docker_shm_size,
                        timeout_seconds=request.reconstruction_timeout_seconds,
                        use_warm_worker=request.use_warm_gvhmr_worker,
                        **({"stage_split": True,
                            "shared_llama_session_dir": request.shared_llama_server_session_dir}
                           if request.gvhmr_stage_split else {}),
                        warm_worker_session_dir=request.gvhmr_worker_session_dir,
                        warm_worker_mount_root=request.gvhmr_worker_mount_root,
                        warm_worker_timeout_seconds=request.gvhmr_worker_timeout_seconds,
                        candidate_deadline=request.candidate_deadline,
                        **({"stage_identity": request.stage_identity} if request.stage_identity else {}),
                    )

            reconstruction_result = (
                run_reconstruction_exclusive(invoke_reconstruction)
                if run_reconstruction_exclusive is not None and not request.gvhmr_stage_split
                else invoke_reconstruction()
            )
            record_timing("reconstructionRunSeconds", stage_started)
            timings["reconstruction"] = reconstruction_result.timing_payload()
            if request.use_warm_gvhmr_worker and not request.gvhmr_stage_split:
                _verify_feature_devices(runtime_identity, timings["reconstruction"].get("workerStartup"))
            reconstruction_results_pkl = reconstruction_result.results_pkl
            local_cache_manifest_path = write_local_reconstruction_cache_manifest(
                request,
                input_video_path=input_video_path,
                results_pkl=reconstruction_results_pkl,
                runtime_identity=runtime_identity,
            )
            timings["reconstruction"]["localCacheManifestPath"] = str(local_cache_manifest_path)
            global_cache_path = publish_global_reconstruction_results(
                request,
                input_video_path=input_video_path,
                results_pkl=reconstruction_results_pkl,
                runtime_identity=runtime_identity,
            )
            timings["reconstruction"]["globalCachePath"] = str(global_cache_path)
        else:
            timings["reconstruction"] = {
                "elapsedSeconds": 0.0,
                "cacheStatus": reconstruction_cache_status,
                "resultsPkl": str(reconstruction_results_pkl),
            }
        stage_started = time.perf_counter()
        # RECONSTRUCTION frame_ids refer to decoded input frames. Their timestamps must
        # use that video's rate before trimming inference-only context.
        reconstruction_source_fps = read_basic_video_metadata(input_video_path).fps
        # GVHMR exports gravity-aligned world coordinates from its own
        # gravity-view representation, so no post-hoc rotation applies.
        motion_coordinate_space = (
            "world"
            if request.motion_reconstruction_backend == "gvhmr"
            else RECONSTRUCTION_COORDINATE_SPACE
        )
        motion_output_rotation_degrees = (
            0.0
            if request.motion_reconstruction_backend == "gvhmr"
            else request.reconstruction_output_rotation_degrees
        )
        normalize_reconstruction_output(
            reconstruction_results_pkl=reconstruction_results_pkl,
            body_model_root=request.body_model_root.expanduser().resolve(),
            output_json=raw_motion_json_path,
            coordinate_space=motion_coordinate_space,
            output_rotation_degrees=motion_output_rotation_degrees,
            fps=reconstruction_source_fps,
            extractor=(
                "GVHMR"
                if request.motion_reconstruction_backend == "gvhmr"
                else "RECONSTRUCTION"
            ),
            source_frame_clock_path=prepared_source_frame_clock_path,
        )
        record_timing("normalizeReconstructionOutputSeconds", stage_started)
        stage_started = time.perf_counter()
        retarget_source_path = export_reconstruction_retarget_source(
            reconstruction_results_pkl=reconstruction_results_pkl,
            output_json=paths.retarget_dir / "reconstruction.retarget_source.json",
            coordinate_space=motion_coordinate_space,
            fps=reconstruction_source_fps,
        )
        record_timing("exportReconstructionRetargetSourceSeconds", stage_started)
        if request.export_reconstruction_smpl_preview:
            stage_started = time.perf_counter()
            smpl_preview_sequence = load_reconstruction_smpl_mesh_sequence(
                reconstruction_results_pkl=reconstruction_results_pkl,
                body_model_root=request.body_model_root.expanduser().resolve(),
                coordinate_space=motion_coordinate_space,
                fps=reconstruction_source_fps,
            )
            record_timing("loadReconstructionSmplMeshSeconds", stage_started)
        else:
            timings["loadReconstructionSmplMeshSeconds"] = 0.0
            timings["reconstructionSmplPreview"] = {"enabled": False, "status": "disabled"}

    if active_spinepose_json_dir is not None and request.spinepose_merge_mode == "motion":
        stage_started = time.perf_counter()
        source_spinepose_json_dir = active_spinepose_json_dir
        fusion_input_clip = load_motion_json(raw_motion_json_path)
        smpl_preview_reference_clip = fusion_input_clip if smpl_preview_sequence is not None else None
        source_video_fps = _source_video_fps_for_spinepose_alignment(input_video_path, fusion_input_clip)
        fused_clip, stats = apply_spinepose_to_motion_clip(
            fusion_input_clip,
            spinepose_json_dir=source_spinepose_json_dir,
            gain=request.spinepose_gain,
            max_degrees=request.spinepose_max_degrees,
            invert=request.spinepose_invert,
            smoothing_window=request.spinepose_smoothing_window,
            source_fps=source_video_fps,
        )
        save_motion_json(raw_motion_json_path, fused_clip)
        reconstruction_cache_status = f"{reconstruction_cache_status}_spinepose_motion_fused"
        timings["spineposeMotionFusion"] = {
            "elapsedSeconds": round(time.perf_counter() - stage_started, 3),
            "sourceJsonDir": str(source_spinepose_json_dir),
            "frames": stats.frame_count,
            "sourceFrames": stats.source_frame_count,
            "validSourceFrames": stats.valid_source_frame_count,
            "appliedFrames": stats.applied_frame_count,
            "fusedJointNames": list(stats.fused_joint_names),
            "maxDisplacement": stats.max_displacement,
            "meanAbsDisplacement": stats.mean_abs_displacement,
            "gain": stats.gain,
            "maxDegrees": stats.max_degrees,
            "invert": stats.inverted,
            "smoothingWindow": stats.smoothing_window,
            "mergeMode": request.spinepose_merge_mode,
            "alignmentMode": stats.alignment_mode,
            "sourceVideoFps": stats.source_fps,
            "curveSource": stats.curve_source,
            "curveQualityScore": stats.curve_quality_score,
            "curveSelectionReason": stats.curve_selection_reason,
            "propagatedJointNames": list(stats.propagated_joint_names),
            "maxPropagatedDisplacement": stats.max_propagated_displacement,
            "meanAbsPropagatedDisplacement": stats.mean_abs_propagated_displacement,
            "lowerTorsoFollow": stats.lower_torso_follow,
            "upperTorsoFollow": stats.upper_torso_follow,
            "candidateQuality": stats.candidate_quality,
        }

    stage_started = time.perf_counter()
    raw_clip = load_motion_json(raw_motion_json_path)
    record_timing("loadRawMotionSeconds", stage_started)
    if request.output_crop_start_seconds is not None or request.output_crop_end_seconds is not None:
        stage_started = time.perf_counter()
        raw_clip = crop_motion_clip_to_input_window(
            raw_clip,
            start_seconds=request.output_crop_start_seconds,
            end_seconds=request.output_crop_end_seconds,
            allow_boundary_truncation=request.allow_incomplete_reconstruction_boundary_crop,
        )
        save_motion_json(raw_motion_json_path, raw_clip)
        record_timing("cropInferenceContextSeconds", stage_started)
    if raw_motion_validator is not None:
        stage_started = time.perf_counter()
        raw_motion_validator(raw_motion_json_path)
        record_timing("earlyRawMotionGateSeconds", stage_started)
    raw_preview_html_path = paths.preview_dir / "motion_preview.raw.html"
    stage_started = time.perf_counter()
    raw_preview_clip = replace(
        raw_clip,
        metadata={
            **raw_clip.metadata,
            "motionTuning": _motion_tuning_metadata(enabled=False),
        },
    )
    raw_smpl_pose_source = None
    if retarget_source_path is not None and retarget_source_path.is_file():
        try:
            loaded_retarget_source = loads_reconstruction_metadata(
                retarget_source_path.read_text(encoding="utf-8")
            )
            if isinstance(loaded_retarget_source, dict):
                loaded_retarget_source["outputRotationDegrees"] = float(
                    raw_clip.source.get("outputRotationDegrees") or 0.0
                )
                raw_smpl_pose_source = loaded_retarget_source
        except (OSError, ValueError, TypeError):
            raw_smpl_pose_source = None
    write_preview_html(
        raw_preview_html_path,
        raw_preview_clip,
        title=f"{request.exercise_slug}-raw",
        three_module_path=three_module_path,
        smpl_pose_source=raw_smpl_pose_source,
    )
    record_timing("writeRawPreviewSeconds", stage_started)

    if request.motion_tuning_enabled:
        video_alignment_metadata: dict[str, object] | None = None
        source_pose_reference_path = request.source_pose_reference_path
        if source_pose_reference_path is None:
            source_pose_reference_path = discover_source_pose_reference_path(paths.root)
        source_pose_payload = (
            load_source_pose_payload(source_pose_reference_path.expanduser().resolve())
            if source_pose_reference_path is not None and source_pose_reference_path.is_file()
            else None
        )
        source_pose_temporal_extent_authorized = isinstance(source_pose_payload, dict)
        from exercise_motion_pkg.fitting.anatomy.pose_reference import verify_source_pose
        source_pose_payload = verify_source_pose(source_pose_payload, input_video_path)
        # Keep the validated source timeline intact during reconstruction and
        # cleanup. Candidate review owns the single movement-instance cut;
        # cropping here as well rebases motion before source-video selection.
        if (
            video_world_alignment_should_run
            and ground_contact_mode_allows_floor_support(request.ground_contact_mode)
            and support_mode_allows_video_floor_alignment(request.support_mode_hint)
        ):
            stage_started = time.perf_counter()
            alignment_result = align_motion_clip_to_video(
                raw_clip,
                video_path=input_video_path,
                source_pose_payload=source_pose_payload,
                support_mode_hint=request.support_mode_hint,
            )
            raw_clip = alignment_result.clip
            save_motion_json(raw_motion_json_path, raw_clip)
            video_alignment_metadata = alignment_result.to_metadata()
            record_timing("videoWorldAlignmentSeconds", stage_started)
            timings["videoWorldAlignment"] = video_alignment_metadata
        elif request.motion_reconstruction_backend == "gvhmr":
            video_alignment_metadata = {
                "applied": False,
                "reason": "gvhmr_gravity_aligned_input",
            }
        elif video_world_alignment_should_run:
            video_alignment_metadata = {
                "applied": False,
                "reason": (
                    f"{str(request.support_mode_hint or '').strip().casefold()}_"
                    "equipment_support_is_not_floor_support"
                    if str(request.support_mode_hint or "").strip().casefold()
                    in EQUIPMENT_SUPPORTED_MODES
                    else "ground_contact_mode_does_not_allow_floor_alignment"
                ),
                "groundContactMode": str(request.ground_contact_mode or "unknown")
                .strip()
                .casefold(),
            }
            timings["videoWorldAlignment"] = video_alignment_metadata
        source_timeline_mapping = None
        if isinstance(source_pose_payload, dict):
            source_pose_payload, source_timeline_mapping, source_timeline_error = (
                _source_pose_on_motion_clock(
                    source_pose_payload,
                    source_pose_reference_path=source_pose_reference_path,
                    source_frame_clock_path=prepared_source_frame_clock_path,
                    input_video_path=input_video_path,
                )
            )
            timings["sourcePoseTimeline"] = {
                "available": source_timeline_mapping is not None,
                **({"reason": source_timeline_error} if source_timeline_error else {}),
                **({"mappingKind": source_timeline_mapping.get("mappingKind")}
                   if source_timeline_mapping else {}),
            }
        stage_started = time.perf_counter()
        tuning_input_clip = canonicalize_camera_motion_clip(
            raw_clip,
            source_basis=(
                "gvhmr_gravity_world"
                if request.motion_reconstruction_backend == "gvhmr"
                else "reconstruction_opencv_camera"
            ),
        )
        if source_timeline_mapping is not None:
            tuning_input_clip = replace(
                tuning_input_clip,
                metadata={
                    **tuning_input_clip.metadata,
                    "sourceTimelineMapping": source_timeline_mapping,
                },
            )
        source_native_ground = estimate_native_ground_plane_from_source_support(
            tuning_input_clip,
            request.source_foot_support_evidence,
            selected_video_path=request.source_foot_support_video_path,
        )
        reconstruction_metadata = (tuning_input_clip.metadata.get("reconstruction")
                                   if isinstance(tuning_input_clip.metadata, dict) else None)
        native_foot_geometry_available = (
            isinstance(reconstruction_metadata, dict)
            and ("footMarkerPrior" in reconstruction_metadata
                 or "nativeFootGeometry" in reconstruction_metadata)
        )
        record_timing("canonicalizeMotionCoordinatesSeconds", stage_started)
        stage_started = time.perf_counter()
        cleaned_clip, cleanup_stats = cleanup_motion_clip(
            tuning_input_clip,
            one_euro_min_cutoff=request.one_euro_min_cutoff,
            one_euro_beta=request.one_euro_beta,
            one_euro_derivative_cutoff=request.one_euro_derivative_cutoff,
            motion_threshold=request.motion_threshold,
            padding_frames=request.padding_frames,
            ground_contact_mode=request.ground_contact_mode,
            support_mode_hint=request.support_mode_hint,
            native_ground_plane=source_native_ground,
            native_foot_geometry_available=native_foot_geometry_available,
            # Source-reviewed timing belongs to the source selection stage.
            # Static trimming here would invalidate every downstream time map.
            preserve_temporal_extent=source_pose_temporal_extent_authorized,
        )
        record_timing("cleanupMotionSeconds", stage_started)
        stage_started = time.perf_counter()
        from exercise_motion_pkg.structural_refinement import retain_camera_through_cleanup
        cleaned_clip = retain_camera_through_cleanup(tuning_input_clip, cleaned_clip, source_pose_payload)
        record_timing("cleanupCameraRegistrationSeconds", stage_started)
        if request.structural_refinement_enabled or request.structural_refinement_vertical_only:
            stage_started = time.perf_counter()
            cleaned_clip = refine_motion_clip_structurally(
                cleaned_clip,
                source_pose_payload=source_pose_payload,
                rigid_paired_hands_required=request.rigid_paired_hands_required,
                horizontal_torso_required=request.horizontal_torso_required,
                dominant_chain_ratio=request.dominant_chain_ratio,
                non_dominant_damping=request.non_dominant_damping,
                non_dominant_radius_scale=request.non_dominant_radius_scale,
                stages=(
                    "full"
                    if request.structural_refinement_enabled
                    else "source_vertical_only"
                ),
            )
            record_timing("structuralRefinementSeconds", stage_started)
        else:
            # Fast profile: skip the repair pass; deterministic gates still run.
            timings["structuralRefinement"] = {"enabled": False, "reason": "skipped_by_request"}
        stage_started = time.perf_counter()
        from exercise_motion_pkg.chain_depth_correction import correct_distal_chain_depth
        cleaned_clip, chain_depth_report = correct_distal_chain_depth(
            cleaned_clip, source_pose_payload
        )
        record_timing("chainDepthCorrectionSeconds", stage_started)
        if chain_depth_report.get("applied"):
            timings["chainDepthCorrection"] = chain_depth_report
        if request.motion_reconstruction_backend == "gvhmr":
            # GVHMR joints carry pose-dependent bilateral span jitter and a
            # systematic neck socket offset, and structural refinement's
            # source-guided steps re-introduce both, so this consistency pass
            # must run AFTER refinement. Shoulders/hips are anatomically rigid
            # and socket centers belong on their pair's bisector plane.
            # Promote to all backends once RECONSTRUCTION identity is re-baselined.
            import numpy as np

            from exercise_motion_pkg.anatomical_repair import (
                enforce_bilateral_chain_symmetry,
                enforce_bilateral_span_rigidity,
                enforce_rigid_bone_lengths,
                enforce_socket_centering,
                enforce_spine_axis_alignment,
            )

            joint_names = list(cleaned_clip.joint_names)
            stage_started = time.perf_counter()
            points = np.asarray(
                [[frame.joints[name] for name in joint_names] for frame in cleaned_clip.frames],
                dtype=float,
            )
            corrected, socket_report = enforce_socket_centering(points, joint_names)
            corrected, symmetry_report = enforce_bilateral_chain_symmetry(corrected, joint_names)
            corrected, span_report = enforce_bilateral_span_rigidity(corrected, joint_names)
            # Spans move shoulders/hips; a second chain pass restores symmetry.
            corrected, symmetry_pass2 = enforce_bilateral_chain_symmetry(corrected, joint_names)
            corrected, span_pass2 = enforce_bilateral_span_rigidity(corrected, joint_names)
            # The regression's spine curve can sit past the anatomy gate's
            # deviation bound; the fit enforces the same bound on fitted
            # artifacts, so the no-fit bake path gets the identical repair.
            corrected, spine_report = enforce_spine_axis_alignment(corrected, joint_names)
            # Final rigidity: the joint regressor's pose-dependent bone drift
            # (and any residual from the passes above) is rescaled away along
            # each bone's own direction, parents first.
            corrected = enforce_rigid_bone_lengths(
                corrected, joint_names
            )
            symmetry_report = {**symmetry_report, 'secondPass': symmetry_pass2}
            span_report = {**span_report, 'secondPass': span_pass2, 'socketCentering': socket_report,
                           'spineAxisAlignment': spine_report}
            span_report = {**span_report, 'bilateralChains': symmetry_report}
            cleaned_clip = replace(
                cleaned_clip,
                frames=[
                    frame.with_joints(
                        {name: tuple(map(float, row[i])) for i, name in enumerate(joint_names)})
                    for frame, row in zip(cleaned_clip.frames, corrected)
                ],
                metadata={
                    **cleaned_clip.metadata,
                    "bilateralSpanRigidity": span_report,
                },
            )
            record_timing("bilateralSpanRigiditySeconds", stage_started)
        assert_equipment_supported_orientation(
            cleaned_clip,
            support_mode_hint=request.support_mode_hint,
        )
        ground_metadata_path = paths.cleaned_dir / "ground.metadata.json"
        stage_started = time.perf_counter()
        ground_metadata: GroundMetadata | None = generate_ground_metadata(
            video_path=input_video_path,
            cleaned_clip=cleaned_clip,
            output_path=ground_metadata_path,
            video_alignment_metadata=video_alignment_metadata,
        )
        record_timing("groundMetadataSeconds", stage_started)
        cleaned_clip = replace(
            cleaned_clip,
            metadata={
                **cleaned_clip.metadata,
                "ground": ground_metadata.to_dict(),
                "motionTuning": _motion_tuning_metadata(enabled=True),
                **(
                    {"videoWorldAlignment": video_alignment_metadata}
                    if isinstance(video_alignment_metadata, dict)
                    else {}
                ),
            },
        )
        post_processing_steps = [
            *(
                ["video_depth_yolo_world_alignment"]
                if video_world_alignment_should_run
                else []
            ),
            "camera_to_canonical_world_coordinates",
            "ground_plane_fitting",
            "support_global_translation_stabilization",
            "root_translation_one_euro_xz",
            "contract_aware_vertical_grounding",
            "structural_ik_refinement",
        ]
    else:
        source_pose_reference_path = request.source_pose_reference_path
        if source_pose_reference_path is None:
            source_pose_reference_path = discover_source_pose_reference_path(paths.root)
        stage_started = time.perf_counter()
        calibrated_clip, camera_registration_status = retain_source_camera_for_passthrough(
            raw_clip,
            source_pose_reference_path=source_pose_reference_path,
            source_frame_clock_path=prepared_source_frame_clock_path,
            input_video_path=input_video_path,
        )
        cleaned_clip = replace(
            calibrated_clip,
            metadata={
                **calibrated_clip.metadata,
                "motionTuning": _motion_tuning_metadata(enabled=False),
            },
        )
        record_timing("cleanupCameraRegistrationSeconds", stage_started)
        timings["passthroughCameraRegistration"] = camera_registration_status
        cleanup_stats = _identity_cleanup_stats(raw_clip)
        ground_metadata_path = None
        ground_metadata = None
        post_processing_steps = []

    record_gvhmr_scene_depth_preflight(
        enabled=request.gvhmr_scene_depth_preflight,
        backend=request.motion_reconstruction_backend,
        raw_clip=raw_clip,
        registered_clip=cleaned_clip,
        video_path=input_video_path,
        clock_path=prepared_source_frame_clock_path,
        timings=timings,
    )

    cleaned_motion_json_path = paths.cleaned_dir / "motion.cleaned.json"
    stage_started = time.perf_counter()
    save_motion_json(cleaned_motion_json_path, cleaned_clip)
    record_timing("saveCleanedMotionSeconds", stage_started)

    preview_html_path = paths.preview_dir / "motion_preview.html"
    if smpl_preview_sequence is not None:
        smpl_preview_json_path = paths.retarget_dir / "reconstruction.smpl_preview.baked.json"
        stage_started = time.perf_counter()
        write_baked_reconstruction_smpl_preview_json(
            smpl_preview_json_path,
            sequence=smpl_preview_sequence,
            raw_clip=raw_clip,
            cleaned_clip=cleaned_clip,
            mesh_reference_clip=smpl_preview_reference_clip,
            title=request.exercise_slug,
        )
        record_timing("writeSmplPreviewJsonSeconds", stage_started)
    stage_started = time.perf_counter()
    write_preview_html(
        preview_html_path,
        cleaned_clip,
        title=request.exercise_slug,
        three_module_path=three_module_path,
        smpl_pose_source=raw_smpl_pose_source,
        smpl_reference_clip=raw_preview_clip,
    )
    record_timing("writeCleanedPreviewSeconds", stage_started)
    wear_skeleton_json_path = paths.wear_dir / "skeleton.preview.json"
    stage_started = time.perf_counter()
    write_wear_skeleton_json(wear_skeleton_json_path, cleaned_clip, title=request.exercise_slug)
    record_timing("writeWearSkeletonSeconds", stage_started)
    target_rig_contract_path = paths.retarget_dir / "target_rig.contract.json"
    stage_started = time.perf_counter()
    target_rig_contract_path.write_text(
        json.dumps(build_target_rig_contract(), indent=2),
        encoding="utf-8",
    )
    record_timing("writeTargetRigContractSeconds", stage_started)

    manifest_path = paths.root / "manifest.json"
    timings["totalSeconds"] = round(time.perf_counter() - pipeline_started, 3)
    manifest_payload = {
        "exerciseSlug": request.exercise_slug,
        "inputVideoPath": str(input_video_path),
        "rawMotionJsonPath": str(raw_motion_json_path),
        "cleanedMotionJsonPath": str(cleaned_motion_json_path),
        "rawPreviewHtmlPath": str(raw_preview_html_path),
        "previewHtmlPath": str(preview_html_path),
        "wearSkeletonJsonPath": str(wear_skeleton_json_path),
        "groundMetadataPath": str(ground_metadata_path) if ground_metadata_path is not None else None,
        "targetRigContractPath": str(target_rig_contract_path),
        "retargetSourcePath": str(retarget_source_path) if retarget_source_path is not None else None,
        "reconstructionRetargetSourcePath": str(retarget_source_path) if retarget_source_path is not None else None,
        "reconstructionSmplPreviewJsonPath": str(smpl_preview_json_path) if smpl_preview_json_path is not None else None,
        "reconstructionResultsPkl": str(reconstruction_results_pkl) if reconstruction_results_pkl is not None else None,
        "reconstructionCacheStatus": reconstruction_cache_status,
        "spineposeSource": spinepose_source.payload,
        "motionTuningEnabled": request.motion_tuning_enabled,
        "cleanupStats": {
            "inputFrames": cleanup_stats.input_frames,
            "outputFrames": cleanup_stats.output_frames,
            "trimmedStartFrames": cleanup_stats.trimmed_start_frames,
            "trimmedEndFrames": cleanup_stats.trimmed_end_frames,
            "averageRootHeightBefore": cleanup_stats.average_root_height_before,
            "averageRootHeightAfter": cleanup_stats.average_root_height_after,
        },
        "groundMetadata": ground_metadata.to_dict() if ground_metadata is not None else None,
        "postProcessing": {
            "applied": request.motion_tuning_enabled,
            "steps": post_processing_steps,
        },
        "timings": timings,
        "nextStage": {
            "status": "wear_preview_skeleton_ready",
            "description": (
                "Render the baked preview skeleton directly on Wear. It already includes preview alignment, root-drift lock, active loop selection, and centering."
                if request.motion_tuning_enabled
                else "Raw camera-space RECONSTRUCTION motion was passed through without cleanup, ground fitting, or structural tuning."
            ),
            "cleanedMotionJsonPath": str(cleaned_motion_json_path),
            "wearSkeletonJsonPath": str(wear_skeleton_json_path),
            "retargetSourcePath": str(retarget_source_path) if retarget_source_path is not None else None,
            "reconstructionRetargetSourcePath": str(retarget_source_path) if retarget_source_path is not None else None,
            "targetRigContractPath": str(target_rig_contract_path),
            "reconstructionSmplPreviewJsonPath": str(smpl_preview_json_path) if smpl_preview_json_path is not None else None,
            "reconstructionResultsPkl": str(reconstruction_results_pkl) if reconstruction_results_pkl is not None else None,
            "reconstructionCacheStatus": reconstruction_cache_status,
        },
    }
    manifest_path.write_text(json.dumps(manifest_payload, indent=2), encoding="utf-8")
    return GenerateResult(
        manifest_path=manifest_path,
        preview_html_path=preview_html_path,
        raw_preview_html_path=raw_preview_html_path,
        wear_skeleton_json_path=wear_skeleton_json_path,
        cleaned_motion_json_path=cleaned_motion_json_path,
        raw_motion_json_path=raw_motion_json_path,
        target_rig_contract_path=target_rig_contract_path,
        retarget_source_path=retarget_source_path,
        smpl_preview_json_path=smpl_preview_json_path,
        copied_input_video_path=input_video_path,
        cleanup_stats=cleanup_stats,
        ground_metadata_path=ground_metadata_path,
        motion_tuning_enabled=request.motion_tuning_enabled,
            reconstruction_results_pkl=reconstruction_results_pkl,
            reconstruction_cache_status=reconstruction_cache_status,
            timings=timings,
    )


def crop_motion_clip_to_input_window(
    clip: MotionClip,
    *,
    start_seconds: float | None,
    end_seconds: float | None,
    allow_boundary_truncation: bool = False,
) -> MotionClip:
    """Remove inference-only video context and rebase retained motion to zero."""
    start = max(0.0, float(start_seconds or 0.0))
    end = float(end_seconds) if end_seconds is not None else float("inf")
    if end <= start:
        raise ValueError("Motion output crop end must be after crop start.")
    retained = [
        frame
        for frame in clip.frames
        if frame.time_sec + 1e-6 >= start and frame.time_sec < end
    ]
    if not retained:
        raise ValueError(
            f"RECONSTRUCTION produced no motion frames inside the requested output window {start:.3f}-{end:.3f}s."
        )
    frame_duration_seconds = 1.0 / max(float(clip.fps), 1.0)
    requested_duration_seconds = None if end == float("inf") else end - start
    frame_tolerance_seconds = max(
        3.0 * frame_duration_seconds,
        0.05 * requested_duration_seconds if requested_duration_seconds is not None else 0.0,
    )
    boundary_coverage_failures: list[str] = []
    if retained[0].time_sec > start + frame_tolerance_seconds:
        boundary_coverage_failures.append(
            f"starts at {retained[0].time_sec:.3f}s instead of {start:.3f}s"
        )
    if end != float("inf") and retained[-1].time_sec < end - frame_tolerance_seconds:
        boundary_coverage_failures.append(
            f"ends at {retained[-1].time_sec:.3f}s instead of {end:.3f}s"
        )
    largest_internal_gap_seconds = max(
        (
            current.time_sec - previous.time_sec
            for previous, current in zip(retained, retained[1:])
        ),
        default=0.0,
    )
    internal_gap_tolerance_seconds = 2.5 * frame_duration_seconds
    internal_gap_failure = largest_internal_gap_seconds > internal_gap_tolerance_seconds + 1e-6
    coverage_failures = list(boundary_coverage_failures)
    if internal_gap_failure:
        coverage_failures.append(f"contains an internal {largest_internal_gap_seconds:.3f}s tracking gap")
    if internal_gap_failure or (boundary_coverage_failures and not allow_boundary_truncation):
        raise IncompleteReconstructionTrackingError(
            "RECONSTRUCTION tracking does not cover the complete requested output window: "
            + "; ".join(coverage_failures)
            + ". The subject track was likely fragmented or lost.",
            requested_start_seconds=start,
            requested_end_seconds=None if end == float("inf") else end,
            retained_start_seconds=retained[0].time_sec,
            retained_end_seconds=retained[-1].time_sec,
        )
    first_time = retained[0].time_sec
    return MotionClip(
        fps=clip.fps,
        joint_names=clip.joint_names,
        frames=[
            frame.with_joints(frame.joints, time_sec=max(0.0, frame.time_sec - first_time))
            for frame in retained
        ],
        source=clip.source,
        metadata={
            **clip.metadata,
            "inferenceContextCrop": {
                "requestedStartSeconds": start,
                "requestedEndSeconds": None if end == float("inf") else end,
                "retainedInputStartSeconds": retained[0].time_sec,
                "retainedInputEndSeconds": retained[-1].time_sec,
                "inputFrameCount": clip.frame_count,
                "outputFrameCount": len(retained),
                "boundaryToleranceSeconds": frame_tolerance_seconds,
                "missingStartSeconds": max(0.0, retained[0].time_sec - start),
                "missingEndSeconds": (
                    None
                    if end == float("inf")
                    else max(0.0, end - retained[-1].time_sec)
                ),
                "largestInternalGapSeconds": largest_internal_gap_seconds,
                "boundaryTruncationAccepted": bool(boundary_coverage_failures),
                "boundaryCoverageFailures": boundary_coverage_failures,
            },
        },
    )


def canonicalize_camera_motion_clip(
    clip: MotionClip, *, source_basis: str = "reconstruction_opencv_camera"
) -> MotionClip:
    """Convert reconstruction coordinates into the preview's Y-up world basis.

    RECONSTRUCTION camera coordinates use positive Y down and positive Z forward.  The
    renderer uses positive Y up and the opposite Z direction.  Converting the
    motion once during post-processing keeps world orientation out of preview
    settings and avoids camera-dependent scene inversion heuristics.
    Gravity-aligned world reconstructions (GVHMR) already use this basis and
    only record their normalization for downstream consumers.
    """
    if source_basis == "gvhmr_gravity_world":
        normalization = {
            "source": source_basis,
            "target": "canonical_y_up_world",
            "transform": "identity_y_up_world",
        }
        frames = clip.frames
    else:
        normalization = {
            "source": source_basis,
            "target": "canonical_y_up_world",
            "transform": "rotate_x_180_degrees",
        }
        frames = [frame.with_joints(
            {joint_name: (point[0], -point[1], -point[2])
             for joint_name, point in frame.joints.items()},
            rigid_rotation=((1., 0., 0.), (0., -1., 0.), (0., 0., -1.)))
            for frame in clip.frames]
    return replace(
        clip,
        frames=frames,
        metadata={**clip.metadata, "coordinateNormalization": normalization},
    )


def _motion_tuning_metadata(*, enabled: bool) -> dict[str, object]:
    if enabled:
        return {
            "enabled": True,
            "mode": "cleanup_structural_refinement_grounding",
        }
    return {
        "enabled": False,
        "mode": "raw_reconstruction_camera_space_passthrough",
        "skippedSteps": [
            "cleanup_static_trim",
            "ground_plane_fitting",
            "root_translation_one_euro_xz",
            "support_contact_detection",
            "structural_ik_refinement",
        ],
        "reviewIntent": "Compare the generated preview directly against raw RECONSTRUCTION camera-space motion.",
    }


def _identity_cleanup_stats(clip) -> CleanupStats:
    average_root_height = _average_root_height(clip)
    return CleanupStats(
        input_frames=clip.frame_count,
        output_frames=clip.frame_count,
        trimmed_start_frames=0,
        trimmed_end_frames=0,
        average_root_height_before=average_root_height,
        average_root_height_after=average_root_height,
    )


def _average_root_height(clip) -> float:
    root_joint = next((joint for joint in ("pelvis", "hips", "root") if joint in clip.joint_names), None)
    if root_joint is None or not clip.frames:
        return 0.0
    values = [frame.joints[root_joint][1] for frame in clip.frames if root_joint in frame.joints]
    if not values:
        return 0.0
    return sum(values) / len(values)


def _source_video_fps_for_spinepose_alignment(input_video_path: Path, clip: object) -> float | None:
    metadata = getattr(clip, "metadata", None)
    if not isinstance(metadata, dict) or not isinstance(metadata.get("reconstruction"), dict):
        return None
    try:
        video_metadata = read_basic_video_metadata(input_video_path)
    except RuntimeError:
        return None
    if video_metadata.fps <= 0 or video_metadata.frame_count <= 1:
        return None
    return video_metadata.fps


def resolve_spinepose_json_source(
    *,
    request: GenerateRequest,
    paths: PipelinePaths,
    input_video_path: Path,
    run_extraction_exclusive: Callable[[Callable[[], Any]], Any] | None = None,
) -> SpinePoseJsonSource:
    if not request.spinepose_enabled:
        return SpinePoseJsonSource(
            json_dir=None,
            payload={
                "enabled": False,
                "status": "disabled",
            },
        )

    if request.spinepose_json_dir is not None:
        source_json_dir = request.spinepose_json_dir.expanduser().resolve()
        if not _has_spinepose_json_frames(source_json_dir):
            raise ValueError(f"No SpinePose JSON frames found in {source_json_dir}.")
        return SpinePoseJsonSource(
            json_dir=source_json_dir,
            payload={
                "enabled": True,
                "status": "explicit_json_dir",
                "jsonDir": str(source_json_dir),
                "mergeMode": request.spinepose_merge_mode,
            },
        )

    output_dir = (
        request.spinepose_output_dir.expanduser().resolve()
        if request.spinepose_output_dir is not None
        else paths.root / DEFAULT_SPINEPOSE_OUTPUT_DIR_NAME
    )
    if request.spinepose_reuse_cache and _has_spinepose_json_frames(output_dir):
        return SpinePoseJsonSource(
            json_dir=output_dir,
            payload={
                "enabled": True,
                "status": "reused_cached_json",
                "jsonDir": str(output_dir),
                "mergeMode": request.spinepose_merge_mode,
            },
        )

    command, command_source = resolve_spinepose_command(request.spinepose_command)
    if command is None or not command.strip():
        return SpinePoseJsonSource(
            json_dir=None,
            payload={
                "enabled": True,
                "status": "skipped_no_command",
                "jsonDir": str(output_dir),
                "mergeMode": request.spinepose_merge_mode,
                "commandEnvVar": SPINEPOSE_COMMAND_ENV_VAR,
                "condaEnvVar": SPINEPOSE_CONDA_ENV_ENV_VAR,
                "commandSource": command_source,
            },
        )

    def extract():
        return run_spinepose_extraction(
            command=command,
            input_video_path=input_video_path,
            output_dir=output_dir,
            logs_dir=paths.logs_dir,
            mode=request.spinepose_mode,
            model_version=request.spinepose_model_version,
            device=request.spinepose_device,
        )

    result_payload = (
        run_extraction_exclusive(extract)
        if run_extraction_exclusive is not None and _spinepose_uses_gpu(request.spinepose_device)
        else extract()
    )
    if not _has_spinepose_json_frames(output_dir):
        raise RuntimeError(f"SpinePose command finished but produced no JSON frames in {output_dir}.")

    return SpinePoseJsonSource(
        json_dir=output_dir,
        payload={
            "enabled": True,
            "status": "generated",
            "jsonDir": str(output_dir),
            "mergeMode": request.spinepose_merge_mode,
            "commandSource": command_source,
            **result_payload,
        },
    )


def resolve_spinepose_command(explicit_command: str | None) -> tuple[str | None, str]:
    if explicit_command is not None and explicit_command.strip():
        return explicit_command.strip(), "request"

    env_command = os.environ.get(SPINEPOSE_COMMAND_ENV_VAR)
    if env_command is not None and env_command.strip():
        return env_command.strip(), "env"

    path_command = shutil.which(SPINEPOSE_CLI_NAME)
    if path_command:
        return _spinepose_command_from_executable(path_command), "path"

    conda_env_command = _spinepose_conda_env_command()
    if conda_env_command is not None:
        return conda_env_command, "conda_env"

    module_command = _spinepose_module_command()
    if module_command is not None:
        return module_command, "python_module"

    return None, "not_found"


def _spinepose_module_command() -> str | None:
    try:
        module_spec = importlib.util.find_spec("spinepose.inference")
    except (ImportError, ModuleNotFoundError, ValueError):
        return None
    if module_spec is None:
        return None
    return _spinepose_python_inference_command(Path(sys.executable))


def _spinepose_conda_env_command() -> str | None:
    env_name = os.environ.get(SPINEPOSE_CONDA_ENV_ENV_VAR, DEFAULT_SPINEPOSE_CONDA_ENV_NAME).strip()
    if not env_name:
        return None
    for conda_root in _candidate_conda_roots():
        env_root = conda_root / "envs" / env_name
        for script_dir_name in ("Scripts", "bin"):
            script_dir = env_root / script_dir_name
            for executable_name in (f"{SPINEPOSE_CLI_NAME}.exe", SPINEPOSE_CLI_NAME):
                candidate = script_dir / executable_name
                if candidate.exists():
                    return _spinepose_command_from_executable(candidate)
    return None


def _spinepose_command_from_executable(executable: str | Path) -> str:
    executable_path = Path(executable).expanduser()
    if executable_path.exists():
        env_root = executable_path.parent.parent
        for python_name in ("python.exe", "python"):
            python_path = env_root / python_name
            if python_path.exists():
                return _spinepose_python_inference_command(python_path)
    return _format_shell_executable(executable)


def _spinepose_python_inference_command(python_executable: str | Path) -> str:
    return subprocess.list2cmdline([str(python_executable), "-c", SPINEPOSE_NO_DISPLAY_BOOTSTRAP])


def _candidate_conda_roots() -> list[Path]:
    roots: list[Path] = []

    conda_prefix = os.environ.get("CONDA_PREFIX")
    if conda_prefix:
        prefix_path = Path(conda_prefix).expanduser()
        roots.append(_conda_root_from_prefix(prefix_path))

    executable_parent = Path(sys.executable).expanduser().resolve().parent
    roots.append(_conda_root_from_prefix(executable_parent))

    home = Path.home()
    roots.extend([home / "miniconda3", home / "anaconda3", home / "mambaforge", home / "miniforge3"])

    unique_roots: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        root_text = str(root)
        if root_text in seen:
            continue
        seen.add(root_text)
        unique_roots.append(root)
    return unique_roots


def _conda_root_from_prefix(prefix_path: Path) -> Path:
    if prefix_path.parent.name.lower() == "envs":
        return prefix_path.parent.parent
    return prefix_path


def run_spinepose_extraction(
    *,
    command: str,
    input_video_path: Path,
    output_dir: Path,
    logs_dir: Path,
    mode: str,
    model_version: str,
    device: str,
) -> dict[str, Any]:
    # Bare "cuda" means "the exclusive-lane GPU" when a secondary lane is
    # configured; the extraction subprocess cannot inherit torch's current
    # device, so the index must be explicit in the command.
    device = resolve_stage_cuda_device(device)
    output_dir.mkdir(parents=True, exist_ok=True)
    logs_dir.mkdir(parents=True, exist_ok=True)
    for existing_json in output_dir.glob("*.json"):
        existing_json.unlink()

    command_line = _format_spinepose_command(
        command=command,
        input_video_path=input_video_path,
        output_dir=output_dir,
        mode=mode,
        model_version=model_version,
        device=device,
    )
    log_path = logs_dir / "spinepose.log"
    started = time.perf_counter()
    gpu_lock_wait_seconds = 0.0
    with log_path.open("w", encoding="utf-8", errors="replace") as log_file:
        with gpu_stage_lock(
            stage="spinepose",
            enabled=_spinepose_uses_gpu(device),
            device=exclusive_gpu_device() if _spinepose_uses_gpu(device) else None,
        ) as lock_wait_seconds:
            gpu_lock_wait_seconds = lock_wait_seconds
            completed = subprocess.run(
                command_line,
                shell=True,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                text=True,
            )
    elapsed_seconds = round(time.perf_counter() - started, 3)
    if completed.returncode != 0:
        raise RuntimeError(
            f"SpinePose command failed with exit code {completed.returncode}. See log: {log_path}"
        )

    return {
        "elapsedSeconds": elapsed_seconds,
        "command": command_line,
        "logPath": str(log_path),
        "mode": mode,
        "modelVersion": model_version,
        "device": device,
        "gpuLockWaitSeconds": round(gpu_lock_wait_seconds, 3),
    }


def _format_spinepose_command(
    *,
    command: str,
    input_video_path: Path,
    output_dir: Path,
    mode: str,
    model_version: str,
    device: str,
) -> str:
    values = {
        "video": str(input_video_path),
        "input_video": str(input_video_path),
        "input_path": str(input_video_path),
        "output": str(output_dir),
        "output_dir": str(output_dir),
        "save_path": str(_spinepose_save_path(input_video_path, output_dir)),
        "mode": mode,
        "model_version": model_version,
        "device": device,
        "hardware_acceleration": _spinepose_hardware_acceleration_arg(device),
        "enable_lifting": "--enable-lifting",
    }
    if "{" in command and "}" in command:
        return command.format(**values)
    hardware_acceleration_arg = _spinepose_hardware_acceleration_arg(device)
    save_path = _spinepose_save_path(input_video_path, output_dir)
    visualization_path = _spinepose_visualization_path(input_video_path, output_dir)
    visualization_arg = (
        f" --vis-path {_format_shell_arg(visualization_path)}"
        if visualization_path is not None
        else ""
    )
    return (
        f"{_format_shell_executable(command)} "
        f"--input_path {_format_shell_arg(input_video_path)} "
        f"--save-path {_format_shell_arg(save_path)} "
        f"--mode {mode} --model-version {model_version} "
        f"{hardware_acceleration_arg} --enable-lifting --no-lifting-panel"
        " --spine-only --max-detections 1"
        f"{visualization_arg}"
    )


def _spinepose_hardware_acceleration_arg(device: str) -> str:
    normalized = device.strip().lower()
    if normalized in {"cpu", "none", "false", "off"}:
        return "--no-hardware-acceleration"
    return "--hardware-acceleration"


def _spinepose_uses_gpu(device: str) -> bool:
    normalized = device.strip().lower()
    return normalized not in {"cpu", "none", "false", "off"}


def _format_shell_executable(command: str | Path) -> str:
    command_text = str(command).strip()
    if not command_text:
        return command_text
    if command_text.startswith('"') or command_text.startswith("'"):
        return command_text
    if any(character.isspace() for character in command_text):
        candidate = Path(command_text).expanduser()
        if candidate.exists():
            return _format_shell_arg(candidate)
    return command_text


def _format_shell_arg(value: str | Path) -> str:
    return subprocess.list2cmdline([str(value)])


def _spinepose_save_path(input_path: Path, output_dir: Path) -> Path:
    if input_path.suffix.lower() in SPINEPOSE_IMAGE_EXTENSIONS:
        return output_dir / "frame_00000.json"
    return output_dir


def _spinepose_visualization_path(input_path: Path, output_dir: Path) -> Path | None:
    if input_path.suffix.lower() in SPINEPOSE_IMAGE_EXTENSIONS:
        return output_dir / "spinepose_preview.jpg"
    return None


def _has_spinepose_json_frames(path: Path) -> bool:
    return path.exists() and any(path.glob("*.json"))


def prepare_input_video(request: GenerateRequest, paths: PipelinePaths) -> Path:
    from exercise_motion_pkg.source_frame_clock import (
        rebind_existing_source_frame_clock_for_video_copy,
    )

    def maybe_trim_segment(path: Path) -> Path:
        if request.source_start_seconds is None and request.source_end_seconds is None:
            return path
        if request.source_start_seconds is None or request.source_end_seconds is None:
            raise ValueError("Both source_start_seconds and source_end_seconds are required for source segment trimming.")
        if request.source_start_seconds < 0:
            raise ValueError("source_start_seconds must be >= 0.")
        if request.source_end_seconds <= request.source_start_seconds:
            raise ValueError("source_end_seconds must be greater than source_start_seconds.")
        trimmed = paths.input_dir / "selected_segment.mp4"
        return trim_video(
            source_path=path,
            output_path=trimmed,
            start_seconds=request.source_start_seconds,
            end_seconds=request.source_end_seconds,
        )

    if request.youtube_url:
        source_video = download_youtube(
            request.youtube_url,
            paths.input_dir,
            request.youtube_cookies,
        )
        return maybe_trim_segment(source_video)
    if request.video_path:
        source = request.video_path.expanduser().resolve()
        if not source.exists():
            raise FileNotFoundError(f"Input video not found: {source}")
        destination = paths.input_dir / source.name
        if source != destination.resolve():
            shutil.copy2(source, destination)
        rebind_existing_source_frame_clock_for_video_copy(
            source_video_path=source,
            output_video_path=destination,
            source_clock_path=request.source_frame_clock_path,
            transform="prepare_input_video_copy",
        )
        sanitized = sanitize_video_for_processing(destination)
        return maybe_trim_segment(sanitized)
    raise ValueError("Either youtube_url or video_path must be provided.")


def _validate_prepared_source_frame_clock(
    prepared_video: Path,
    clock_path: Path | None,
    *,
    required: bool,
) -> None:
    """Fail before reconstruction when prepared video bytes lack their clock."""
    if clock_path is None or not Path(clock_path).is_file():
        if required:
            raise ValueError("prepared source video has no verified source frame clock")
        return
    from exercise_motion_pkg.source_frame_clock import load_verified_source_frame_clock

    prepared_video = Path(prepared_video).expanduser().resolve()
    clock_path = Path(clock_path).expanduser().resolve()
    clock = load_verified_source_frame_clock(clock_path, expected_video_path=prepared_video)
    metadata = read_basic_video_metadata(prepared_video)
    expected_count = clock.get("outputFrameCount")
    expected_fps = float(clock.get("outputFps", 0.0))
    frames = clock.get("frames")
    if (type(expected_count) is not int
            or expected_count != metadata.frame_count
            or not isinstance(frames, list)
            or len(frames) != metadata.frame_count):
        raise ValueError(
            "prepared source frame clock frame count does not match the final prepared video"
        )
    if expected_fps <= 0.0 or abs(expected_fps - float(metadata.fps)) > 0.02:
        raise ValueError(
            "prepared source frame clock fps does not match the final prepared video"
        )
