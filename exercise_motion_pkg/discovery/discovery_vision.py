"""Vision review, model settings and evidence scoring shared with source selection."""
from __future__ import annotations

import hashlib
import httpx
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import traceback
from copy import deepcopy
from dataclasses import dataclass, field, replace as dataclass_replace
from datetime import datetime, timezone
from exercise_motion_pkg.gpu_lock import (
    GlobalGpuLock, exclusive_gpu_device, resolve_llama_server_cuda_visibility,
)
from exercise_motion_pkg.llama_defaults import (
    DEFAULT_LLAMA_CPP_BATCH_SIZE, DEFAULT_LLAMA_CPP_CACHE_TYPE_K, DEFAULT_LLAMA_CPP_CACHE_TYPE_V,
    DEFAULT_LLAMA_CPP_CTX_SIZE, DEFAULT_LLAMA_CPP_FIT, DEFAULT_LLAMA_CPP_FIT_CTX,
    DEFAULT_LLAMA_CPP_FIT_TARGET, DEFAULT_LLAMA_CPP_FLASH_ATTN, DEFAULT_LLAMA_CPP_IMAGE_MAX_TOKENS,
    DEFAULT_LLAMA_CPP_IMAGE_MIN_TOKENS, DEFAULT_LLAMA_CPP_MLOCK, DEFAULT_LLAMA_CPP_MMAP,
    DEFAULT_LLAMA_CPP_MMPROJ, DEFAULT_LLAMA_CPP_MODEL, DEFAULT_LLAMA_CPP_MTMD_BATCH_MAX_TOKENS,
    DEFAULT_LLAMA_CPP_MTP_MODEL, DEFAULT_LLAMA_CPP_NGRAM_MOD_ARGS, DEFAULT_LLAMA_CPP_N_CPU_MOE,
    DEFAULT_LLAMA_CPP_OVERRIDE_TENSOR, DEFAULT_LLAMA_CPP_PARALLEL, DEFAULT_LLAMA_CPP_REASONING_BUDGET,
    DEFAULT_LLAMA_CPP_REASONING_BUDGET_MESSAGE, DEFAULT_LLAMA_CPP_SERVER_COMMAND,
    DEFAULT_LLAMA_CPP_SPEC_DRAFT_N_MAX, DEFAULT_LLAMA_CPP_SPEC_TYPE, DEFAULT_LLAMA_CPP_SPLIT_MODE,
    DEFAULT_LLAMA_CPP_TEMPERATURE, DEFAULT_LLAMA_CPP_TENSOR_SPLIT, DEFAULT_LLAMA_CPP_TOP_K,
    DEFAULT_LLAMA_CPP_TOP_P, DEFAULT_LLAMA_CPP_UBATCH_SIZE, DEFAULT_TEXT_LLAMA_CPP_MMPROJ,
    DEFAULT_TEXT_LLAMA_CPP_MODEL, resolve_llama_cpp_mmproj_device, resolve_llama_cpp_model_device,
)
from exercise_motion_pkg.model_response import parse_optional_bool as parse_optional_bool_value
from exercise_motion_pkg.pose_prefilter import normalize_yolo_cuda_device
from exercise_motion_pkg.shared_llama_server import (
    detach_shared_llama_request_publisher, install_shared_llama_request_publisher,
    live_foreign_generation_holders, resolve_shared_llama_session_dir,
)
from exercise_motion_pkg.target_motion import (
    TARGET_MOTION_PREFILTER_BLOCKING_ISSUE, normalize_observable_motion_axis,
    normalize_observable_motion_pattern, normalize_observable_motion_regions,
    normalize_observable_motion_spec, parse_contract_bool,
)
from exercise_motion_pkg.vlm_errors import (
    CriticalVlmInteractionError, add_vlm_context, vlm_error_payload, wrap_vlm_infrastructure_error,
)
from functools import lru_cache
from exercise_motion_pkg.contracts.source_paths import FileStamp, file_stamp
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse
from exercise_motion_pkg.infrastructure.stage_claim import stage_claim
from exercise_motion_pkg.contracts.exercise_definition import (
    EXERCISE_MOTION_CONTRACT_POLICY_VERSION, EXERCISE_MOTION_CONTRACT_PROMPT_FIELD_KEYS,
    EXERCISE_POSE_CONSTRAINT_VALUES, ExerciseEntry, _project_reviewed_action,
    canonicalize_exercise_motion_context, cleaned_contract_advisory_text, cleaned_contract_string_list,
    complete_contract_description, exercise_motion_context_action_definition,
    exercise_motion_contract_has_specific_topology, exercise_motion_contract_is_usable,
    exercise_motion_contract_prompt_identity_matches, exercise_motion_contract_quality_issues,
    exercise_motion_contract_uses_candidate_evidence, explicit_contract_text_value,
    first_contract_value, normalize_body_support_requirements, normalize_exercise_completion_mode,
    normalize_exercise_movement_type, normalize_exercise_name, normalize_required_phase_labels,
    synthesize_exercise_motion_advisory_text, truncate_text,
)


# A supervised shared-server restart can be delayed by an overlapping wave's
# whole generation phase; attached clients keep extending their wait while a
# live foreign generation holder owns the GPU, bounded by this ceiling.
FOREIGN_GENERATION_MAX_WAIT_SECONDS = 20 * 60.0
EXERCISE_MOTION_CONTRACT_LLAMA_MAX_TOKENS = 1280
SEMANTIC_GATE_DURATION_RANK_DEFAULT_WEIGHT = 0.15
LLAMA_CPP_CHAT_READY_PROBE_TIMEOUT_SECONDS = 5.0
# Consecutive failed chat probes (while /v1/models still answers) before the
# recovery path force-restarts a wedged server instead of waiting it out.
DEFAULT_YOUTUBE_SEARCH_TIMEOUT_SECONDS = 60.0
DEFAULT_DISCOVERY_CANDIDATE_BUDGET = 48
DEFAULT_DISCOVERY_TIME_BUDGET_SECONDS = 180.0
SOURCE_REVIEW_NEAR_DUPLICATE_FRAME_DELTA = 0.005
SOURCE_REVIEW_NEAR_DUPLICATE_PAIR_RATIO = 0.80
SOURCE_REVIEW_MAX_STATIC_TEMPORAL_RANGE = 0.03
SOURCE_REVIEW_COMPRESSION_NOISE_PIXEL_DELTA = 4.0
SOURCE_REVIEW_TEMPORAL_ANALYSIS_WIDTH = 160
SOURCE_REVIEW_TEMPORAL_ANALYSIS_HEIGHT = 90


def youtube_preview_cache_stem(url: str) -> str:
    parsed = urlparse(url)
    video_id = ""
    query_ids = parse_qs(parsed.query).get("v")
    if query_ids:
        video_id = str(query_ids[0])
    elif parsed.netloc.endswith("youtu.be"):
        video_id = parsed.path.strip("/")
    digest = hashlib.sha1(url.encode("utf-8", errors="replace")).hexdigest()[:12]
    safe_id = re.sub(r"[^A-Za-z0-9_.-]+", "-", video_id).strip("-")[:64]
    return f"{safe_id}-{digest}" if safe_id else f"preview-{digest}"


@lru_cache(maxsize=256)
def _preview_decodes(path: str, stamp: FileStamp) -> bool:
    """Memoize successful reads by file identity, never failed reads."""
    import cv2
    capture = cv2.VideoCapture(path)
    try:
        opened = capture.isOpened()
        ok, frame = capture.read() if opened else (False, None)
        if not ok or frame is None or frame.size == 0:
            # lru_cache does not retain exceptions: a transient read failure must
            # not poison a file until its next modification.
            raise ValueError('Preview has no decodable first frame')
        return True
    finally:
        capture.release()


def youtube_preview_is_readable(path: Path) -> bool:
    if path.suffix.lower() not in {'.mp4', '.webm', '.mkv', '.mov', '.m4v', '.avi'}:
        return False
    try:
        stat = path.stat()
        return path.is_file() and stat.st_size > 0 and _preview_decodes(
            str(path.resolve()), file_stamp(stat))
    except (OSError, ValueError):
        return False


def find_cached_youtube_preview(cache_dir: Path, cache_stem: str) -> Path | None:
    if not cache_dir.exists():
        return None
    for candidate in sorted(cache_dir.glob(f"{cache_stem}.*")):
        if youtube_preview_is_readable(candidate):
            return candidate
    return None


@dataclass(frozen=True)
class YouTubeCandidate:
    url: str
    video_id: str | None
    title: str
    channel: str | None
    duration_seconds: int | None
    view_count: int | None
    upload_date: str | None
    description_snippet: str | None
    thumbnail: str | None
    vision_score: float | None = None
    final_score: float = 0.0
    status: str = "candidate"
    score_reasons: list[str] = field(default_factory=list)
    vision_payload: dict[str, Any] | None = None
    source_window_hint: dict[str, Any] | None = None
    source_video_path: str | None = None
    source_window_attempt_index: int | None = None

    def key(self) -> str:
        if self.video_id:
            return self.video_id
        return self.url

    def to_manifest_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "url": self.url,
            "videoId": self.video_id,
            "title": self.title,
            "channel": self.channel,
            "durationSeconds": self.duration_seconds,
            "viewCount": self.view_count,
            "uploadDate": self.upload_date,
            "descriptionSnippet": self.description_snippet,
            "thumbnail": self.thumbnail,
            "visionScore": None if self.vision_score is None else round(self.vision_score, 4),
            "finalScore": round(self.final_score, 4),
            "status": self.status,
            "scoreReasons": self.score_reasons,
        }
        if self.vision_payload is not None:
            payload["visionPayload"] = self.vision_payload
        if self.source_window_hint is not None:
            payload["sourceWindowHint"] = self.source_window_hint
        if self.source_video_path is not None:
            payload["videoPath"] = self.source_video_path
        if self.source_window_attempt_index is not None:
            payload["sourceWindowAttemptIndex"] = self.source_window_attempt_index
        return payload


@dataclass(frozen=True)
class YouTubeRankingSettings:
    results_per_query: int = 100
    youtube_search_empty_retries: int = 5
    youtube_search_timeout_seconds: float = DEFAULT_YOUTUBE_SEARCH_TIMEOUT_SECONDS
    youtube_cookies: Path | None = None
    youtube_preview_cache_dir: Path | None = None
    source_outcome_index: Path | None = None
    excluded_candidate_keys: tuple[str, ...] = ()
    max_candidates: int = 8
    discovery_candidate_budget: int = DEFAULT_DISCOVERY_CANDIDATE_BUDGET
    discovery_time_budget_seconds: float = DEFAULT_DISCOVERY_TIME_BUDGET_SECONDS
    candidate_review_batch_size: int | None = 12
    candidate_review_target_suitable_count: int = 2
    min_duration_seconds: int = 0
    max_duration_seconds: int = 120
    single_exercise_name_query: bool = False
    use_deepseek_query_planner: bool = False
    deepseek_api_key: str | None = None
    deepseek_base_url: str = "https://opencode.ai/zen/go/v1"
    deepseek_model: str = "deepseek-v4.1-flash"
    deepseek_max_queries: int = 4
    deepseek_timeout_seconds: float = 60.0
    use_llama_cpp_query_planner: bool = False
    rank_with_vision: bool = False
    exercise_name_rewrite_enabled: bool = True
    exercise_motion_contract_enabled: bool = True
    exercise_motion_contract_critic_enabled: bool = False
    exercise_motion_contract_cache_dir: Path | None = None
    semantic_gate_enabled: bool = False
    semantic_gate_candidates_per_exercise: int | None = 24
    semantic_gate_max_candidates_per_exercise: int | None = 24
    semantic_gate_min_score: float = 0.55
    semantic_gate_duration_rank_weight: float = SEMANTIC_GATE_DURATION_RANK_DEFAULT_WEIGHT
    semantic_gate_llm_workers: int | None = None
    pose_prefilter_enabled: bool = False
    pose_prefilter_model: str = "yolo26x-pose.pt"
    pose_prefilter_candidates_per_exercise: int | None = None
    # Discovery pose-prefilter sampling is intentionally bounded; the goal is
    # to keep YOLO invocation counts low for long videos.
    pose_prefilter_sample_fps: float = 2.0
    pose_prefilter_max_seconds: float = 32.0
    pose_prefilter_scan_strategy: str = "spread"
    pose_prefilter_window_seconds: float = 8.0
    pose_prefilter_overlap_seconds: float = 4.0
    pose_prefilter_min_score: float = 0.45
    pose_prefilter_min_keypoint_confidence: float = 0.35
    pose_prefilter_min_body_scale: float = 0.18
    pose_prefilter_workers: int = 1
    pose_prefilter_device: str = "cuda"
    pose_prefilter_batch_size: int = 16
    vision_candidates_per_exercise: int = 8
    vision_frames_per_candidate: int | None = None
    vision_chunk_seconds: float | None = None
    vision_chunk_overlap_seconds: float | None = None
    vision_max_chunks_per_candidate: int | None = None
    vision_adaptive_chunk_review: bool = True
    vision_initial_chunks_per_candidate: int = 3
    vision_expand_chunks_per_candidate: int = 5
    vision_motion_scan_sample_fps: float = 0.5
    vision_motion_scan_max_seconds: float = 90.0
    vision_contact_sheet_columns: int = 4
    vision_contact_sheet_tile_width: int = 320
    vision_contact_sheet_frames_per_sheet: int = 8
    vision_contact_sheet_jpeg_quality: int = 82
    vision_download_workers: int = 8
    vision_llm_workers: int = 4
    vision_model: str = DEFAULT_LLAMA_CPP_MODEL
    llama_cpp_base_url: str | None = "http://127.0.0.1:8090"
    llama_cpp_model: str = DEFAULT_LLAMA_CPP_MODEL
    llama_cpp_server_command: str | None = None
    llama_cpp_mmproj: str | None = DEFAULT_LLAMA_CPP_MMPROJ
    llama_cpp_mtp_model: str | None = DEFAULT_LLAMA_CPP_MTP_MODEL
    llama_cpp_spec_draft_n_max: int = DEFAULT_LLAMA_CPP_SPEC_DRAFT_N_MAX
    llama_cpp_backend: str = "gpu"
    llama_cpp_n_predict: int = 512
    llama_cpp_temperature: float = DEFAULT_LLAMA_CPP_TEMPERATURE
    llama_cpp_top_p: float | None = DEFAULT_LLAMA_CPP_TOP_P
    llama_cpp_top_k: int | None = DEFAULT_LLAMA_CPP_TOP_K
    llama_cpp_disable_reasoning: bool = False
    llama_cpp_reasoning_budget: int | None = DEFAULT_LLAMA_CPP_REASONING_BUDGET
    llama_cpp_reasoning_budget_message: str | None = DEFAULT_LLAMA_CPP_REASONING_BUDGET_MESSAGE
    llama_cpp_ctx_size: int | None = DEFAULT_LLAMA_CPP_CTX_SIZE
    llama_cpp_batch_size: int | None = DEFAULT_LLAMA_CPP_BATCH_SIZE
    llama_cpp_ubatch_size: int | None = DEFAULT_LLAMA_CPP_UBATCH_SIZE
    llama_cpp_flash_attn: str | None = DEFAULT_LLAMA_CPP_FLASH_ATTN
    llama_cpp_kv_unified: bool = False
    llama_cpp_cache_type_k: str | None = DEFAULT_LLAMA_CPP_CACHE_TYPE_K
    llama_cpp_cache_type_v: str | None = DEFAULT_LLAMA_CPP_CACHE_TYPE_V
    llama_cpp_parallel: int | None = DEFAULT_LLAMA_CPP_PARALLEL
    llama_cpp_threads_http: int | None = None
    llama_cpp_cache_reuse: int | None = None
    llama_cpp_fit: str | None = DEFAULT_LLAMA_CPP_FIT
    llama_cpp_fit_ctx: int | None = DEFAULT_LLAMA_CPP_FIT_CTX
    llama_cpp_fit_target: int | None = DEFAULT_LLAMA_CPP_FIT_TARGET
    llama_cpp_mmap: bool = DEFAULT_LLAMA_CPP_MMAP
    llama_cpp_mlock: bool = DEFAULT_LLAMA_CPP_MLOCK
    llama_cpp_mmproj_offload: bool = True
    llama_cpp_cont_batching: bool = True
    llama_cpp_image_min_tokens: int | None = DEFAULT_LLAMA_CPP_IMAGE_MIN_TOKENS
    llama_cpp_image_max_tokens: int | None = DEFAULT_LLAMA_CPP_IMAGE_MAX_TOKENS
    llama_cpp_mtmd_batch_max_tokens: int | None = DEFAULT_LLAMA_CPP_MTMD_BATCH_MAX_TOKENS
    llama_cpp_auto_start_server: bool = True
    keep_llama_cpp_server: bool = False
    # Attach to the supervisor-owned shared server (SHARED_LLAMA_SERVER.md):
    # never spawn, adopt, or stop a server; exclusive phases are coordinated by
    # the shared session dir quiesce protocol instead of the GPU lock lease.
    llama_cpp_shared_server: bool = False
    llama_cpp_server_startup_timeout_seconds: float = 180.0
    llama_cpp_request_timeout_seconds: float = 240.0
    text_llama_cpp_model: str | None = DEFAULT_TEXT_LLAMA_CPP_MODEL
    text_llama_cpp_mmproj: str | None = DEFAULT_TEXT_LLAMA_CPP_MMPROJ
    exercise_contract_llama_cpp_model: str | None = None
    exercise_contract_llama_cpp_mmproj: str | None = None
    include_disabled: bool = False
    vision_early_stop_score: float = 0.95

    # (lookup length, draft length); included in the visual evidence identity.
    llama_cpp_ngram_draft: tuple[int, int] | None = None

    def for_source_review(self) -> "YouTubeRankingSettings":
        """Only an owned, single-slot source server can change its decoder."""
        if (os.environ.get("EXERCISE_MOTION_SOURCE_NGRAM") != "1"
                or self.llama_cpp_shared_server or self.keep_llama_cpp_server
                or not self.llama_cpp_auto_start_server or self.llama_cpp_mtp_model
                or DEFAULT_LLAMA_CPP_SPEC_TYPE or self.llama_cpp_parallel != 1
                or self.llama_cpp_temperature != 0):
            return self
        return dataclass_replace(self, llama_cpp_ngram_draft=(4, 10))

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "semantic_gate_duration_rank_weight",
            clamp_score(self.semantic_gate_duration_rank_weight),
        )
        if self.pose_prefilter_enabled:
            object.__setattr__(
                self,
                "pose_prefilter_device",
                normalize_yolo_cuda_device(self.pose_prefilter_device),
            )

    def resolved_candidate_review_batch_size(self) -> int:
        if self.candidate_review_batch_size is not None:
            return max(1, self.candidate_review_batch_size)
        return max(1, self.max_candidates)

    def resolved_candidate_review_target_suitable_count(self) -> int:
        return max(1, self.candidate_review_target_suitable_count)

    def resolved_pose_prefilter_candidates_per_exercise(self) -> int:
        if self.pose_prefilter_candidates_per_exercise is not None:
            return max(1, self.pose_prefilter_candidates_per_exercise)
        return max(self.max_candidates, self.vision_candidates_per_exercise)

    def resolved_semantic_gate_candidates_per_exercise(self) -> int:
        if self.semantic_gate_candidates_per_exercise is not None:
            return max(1, self.semantic_gate_candidates_per_exercise)
        if self.pose_prefilter_enabled:
            return max(
                self.resolved_pose_prefilter_candidates_per_exercise(),
                self.max_candidates,
                self.vision_candidates_per_exercise,
            )
        return max(self.max_candidates, self.vision_candidates_per_exercise)

    def resolved_semantic_gate_max_candidates_per_exercise(self) -> int:
        batch_size = self.resolved_semantic_gate_candidates_per_exercise()
        if self.semantic_gate_max_candidates_per_exercise is not None:
            return max(batch_size, self.semantic_gate_max_candidates_per_exercise)
        return batch_size

    def resolved_semantic_gate_target_pass_count(self) -> int:
        review_target = self.resolved_candidate_review_target_suitable_count()
        if self.pose_prefilter_enabled:
            return max(1, min(self.resolved_pose_prefilter_candidates_per_exercise(), review_target))
        if self.rank_with_vision:
            return max(1, min(max(1, self.vision_candidates_per_exercise), review_target))
        return max(1, min(max(1, self.max_candidates), review_target))

    def resolved_semantic_gate_llm_workers(self) -> int:
        if self.semantic_gate_llm_workers is not None:
            return max(1, self.semantic_gate_llm_workers)
        return max(1, min(self.vision_llm_workers, 4))


@dataclass
class PreparedVisionReview:
    candidate: YouTubeCandidate
    temp_dir: tempfile.TemporaryDirectory[str]
    frame_paths: list[Path]
    frame_path_chunks: list[list[Path]]
    chunk_windows: list[tuple[float, float]]
    chunk_count: int
    prompt: str
    exercise_motion_contract: dict[str, Any] | None = None
    video_path: Path | None = None
    review_windows: list[PreparedReviewWindow] = field(default_factory=list)
    frames_per_chunk: int = 0
    preview_preparation_elapsed_seconds: float = 0.0
    preview_download_elapsed_seconds: float = 0.0
    motion_scan_elapsed_seconds: float = 0.0
    window_planning_elapsed_seconds: float = 0.0
    artifact_dir: Path | None = None
    rendered_chunk_cache: dict[int, tuple[list[Path], float]] = field(default_factory=dict)

    def close(self) -> None:
        self.temp_dir.cleanup()


def write_prepared_vision_critical_vlm_error(
    prepared: PreparedVisionReview,
    exc: BaseException,
    *,
    context: dict[str, Any] | None = None,
) -> Path | None:
    critical = add_vlm_context(exc, **(context or {}))
    if critical is None:
        return None
    output_dir = prepared.artifact_dir or Path(prepared.temp_dir.name)
    report_path = output_dir / "vlm_critical_error.json"
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps(
                {
                    "schemaVersion": 1,
                    "error": vlm_error_payload(critical),
                    "context": context or {},
                    "traceback": "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        critical.add_details(criticalErrorReportPath=str(report_path))
        return report_path
    except Exception as report_exc:
        critical.add_details(criticalErrorReportWriteError=str(report_exc))
        return None


VisionRankResult = tuple[float, list[str]] | tuple[float, list[str], dict[str, Any] | None]


def resolved_vision_chunk_review_limit(settings: YouTubeRankingSettings) -> int | None:
    value = settings.vision_max_chunks_per_candidate
    if value is None or value <= 0:
        return None
    return max(1, value)


def as_optional_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def coerce_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def dedupe_reasons(reasons: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for reason in reasons:
        if reason not in seen:
            seen.add(reason)
            result.append(reason)
    return result


POSE_PREFILTER_HARD_REJECT_ISSUES = {
    "required_ground_support_cropped",
    "multiple_people",
    "no_person_detected",
    "low_keypoint_coverage",
    "low_required_joint_visibility",
    "cropped_body",
    "camera_or_track_instability",
    "weak_body_joint_motion",
    "low_active_chain_visibility",
    TARGET_MOTION_PREFILTER_BLOCKING_ISSUE,
}


def pose_prefilter_blocking_issues(pose_payload: dict[str, Any]) -> list[str]:
    value = pose_payload.get("blockingIssues")
    if isinstance(value, str):
        raw_items = [value]
    elif isinstance(value, list):
        raw_items = value
    else:
        return []
    issues: list[str] = []
    for item in raw_items:
        text = str(item).strip().lower()
        if text and text not in issues:
            issues.append(text)
    return issues


def clamp_score(score: float) -> float:
    return max(0.0, min(1.0, score))


def round_elapsed(seconds: float) -> float:
    return round(max(0.0, seconds), 3)


VISION_HARD_GATE_REASONS = {
    "correct_exercise",
    "usable_for_motion_extraction",
    "complete_repetition_visible",
    "exercise_only_chunk",
    "normal_speed_execution",
    "not_broken_into_steps",
    "continuous_motion",
    "no_step_breakdown",
    "movement_start_posture_visible",
    "primary_effort_phase_visible",
    "movement_action_path_visible",
    "movement_end_posture_visible",
    "no_setup_or_talking_frames",
    "contract_start_state_match",
    "contract_end_state_match",
    "all_required_phases_visible",
}
VISION_DETERMINISTIC_SOURCE_GATES = {
    "athlete_fully_in_frame_throughout",
    "static_camera_throughout",
    "single_camera_angle",
    "no_camera_cuts",
    "unobstructed_motion",
    "key_joints_visible",
    "large_body_visible",
    "pose_friendly_camera_angle",
    "body_joint_motion_visible",
    "low_equipment_occlusion",
    "critical_moving_joints_visible",
    "low_critical_joint_occlusion",
    "reconstruction_suitable",
    "single_person_chunk",
}
MIN_MOVING_SUBJECT_REALISM_SCORE = 0.85
LOW_MOVING_SUBJECT_REALISM_SCORE_CAP = 0.34
VISION_SEMANTIC_BLOCKING_ISSUES = {
    "wrong_exercise",
    "wrong_variant",
    "partial_movement",
    "slow_instruction",
    "setup_or_talking",
    "unclear",
}


def single_dumbbell_naming_requirement(exercise_name: str, context=None) -> str:
    from exercise_motion_pkg.contract_authority import shared_dumbbell_hold
    if shared_dumbbell_hold(context):
        return ("Reviewed requirement: both hands hold the same single dumbbell. "
                "Set handRelationship to rigid_pair. Separate weights or one working hand are invalid.\n")
    if normalize_exercise_name(exercise_name).startswith("single dumbbell "):
        return ("Library naming requirement: Single Dumbbell means exactly one dumbbell and one working arm. "
                "Only one hand grips and moves the dumbbell; the other arm is not a second working arm and may "
                "support the body only when needed. Set handRelationship to single. A two-handed grip or bilateral "
                "dumbbell action is a different movement and is not valid for this target.\n")
    return ""


def build_exercise_motion_contract_prompt(exercise: ExerciseEntry) -> str:
    context_json = json.dumps(exercise.motion_context, ensure_ascii=True, sort_keys=True)
    return (
        f"Target exercise: {exercise.name}\n"
        f"Authoritative equipment and definition: {context_json}\n"
        f"{single_dumbbell_naming_requirement(exercise.name, exercise.motion_context)}"
        "Classify the requested exercise from its definition, before any video is selected. "
        "Describe only its movement type, natural completion boundary, broad body action, "
        "and implement relationship. Preserve named variants and required accessories. "
        "Do not infer observed support contacts, stance, joint angles, pauses, phase timing, or duration from the target definition; "
        "record only explicitly required or prohibited target support contacts in bodySupportRequirements. "
        "Define the exercise action separately from its return or stopping boundary. "
        "Return one concise definingAction sentence and actionDefinitionStatus as defined only when the action is "
        "clear from the target name and supplied context; otherwise return uncertain and an empty definingAction. "
        "Model-proposed definitions and phases are provisional evidence checklists, never authoritative definitions by themselves. "
        "The exercise name alone does not establish authority. For a discrete action, include its defining lift, press, pull, transition, or "
        "other target action even when it does not return to its start. Do not describe support contacts as action phases. "
        "Do not emit validStartState, validEndState, startPoseConstraints, endPoseConstraints, or "
        "singleExecutionDurationSeconds.\n"
        "Return one minified JSON object with exactly these keys: definingAction, variantQualifiers, bodySupportRequirements, movementType, "
        "groundContactMode, implementSupportMode, handRelationship, completionMode, "
        "requiredPhases, actionDefinitionStatus, primaryMovingRegions, referenceRegions, "
        "primaryAxis, motionPattern, mustBeVisibleRegions.\n"
        "movementType: repetition|cyclic|hold|carry|transition_sequence. "
        "completionMode: return_to_start|distinct_end_state|stable_hold|active_travel|"
        "representative_cycle|alternating_pair. A movement ending after a distinct "
        "one-way action is distinct_end_state even if the athlete later resets. "
        "groundContactMode: continuous|intermittent|none.\n"
        "handRelationship: rigid_pair only for both hands fixed on the same rigid "
        "implement; independent for separate implements; single for one working "
        "hand; none or unknown otherwise. implementSupportMode describes support "
        "of one rigid implement: hands_only|body_supported|mixed|external|none. "
        "Separate dumbbells or kettlebells have implementSupportMode none.\n"
        "bodySupportRequirements is a typed projection of support intent stated by the authoritative definition only, never a guess from a candidate video. "
        "Use {required:[{region:<specific_body_region>,side:left|right|both|either|center,surface?:any|external_anchor|fixed_bar|floor|bench|seat|wall|other|ground|raised_surface|moving_implement,contactMode?:stationary|sliding|rolling}],prohibited:[same entries]}. "
        "Required means the named body region must be stationary on that support; prohibited means that support contact must not occur. "
        "Use a concise specific body-region name (for example shin, shoulder, elbow, or upper_back); do not rename one region to another. Use center for centered regions; optional contactMode describes the contact motion and may be omitted when unspecified. Use an empty object when the definition states no support requirements.\n"
        "Regions: hands|elbows|shoulders|torso|head|hips|knees|feet|upper_limb|"
        "lower_limb. primaryAxis: vertical|horizontal|depth|any. motionPattern: "
        "joint_travel|body_toward_anchor|body_away_from_anchor|limb_toward_body|"
        "limb_away_from_body|distal_limb_vertical|joint_flex_extend|other. "
        "Use the smallest region set that identifies the action. definingAction is one concise description of what "
        "the athlete does; variantQualifiers lists only named target distinctions such as grip or implement variant. "
        "requiredPhases is an optional short ordered evidence checklist, not a prescribed pose sequence. Use an empty "
        "definingAction, [] phases, and actionDefinitionStatus uncertain when the defining action is unclear. No explanation."
    )


def text_llama_cpp_settings(settings: YouTubeRankingSettings) -> YouTubeRankingSettings:
    text_model = settings.text_llama_cpp_model or settings.llama_cpp_model
    text_mmproj = settings.text_llama_cpp_mmproj
    if text_model == settings.llama_cpp_model and text_mmproj == settings.llama_cpp_mmproj:
        return settings
    return dataclass_replace(
        settings,
        llama_cpp_model=text_model,
        llama_cpp_mmproj=text_mmproj,
        llama_cpp_disable_reasoning=False,
        keep_llama_cpp_server=False,
    )


def exercise_contract_llama_cpp_settings(settings: YouTubeRankingSettings) -> YouTubeRankingSettings:
    if settings.exercise_contract_llama_cpp_model is None and settings.exercise_contract_llama_cpp_mmproj is None:
        return text_llama_cpp_settings(settings)
    contract_model = settings.exercise_contract_llama_cpp_model or settings.text_llama_cpp_model or settings.llama_cpp_model
    contract_mmproj = (
        settings.exercise_contract_llama_cpp_mmproj
        if settings.exercise_contract_llama_cpp_mmproj is not None
        else settings.text_llama_cpp_mmproj
    )
    return text_llama_cpp_settings(
        dataclass_replace(
            settings,
            text_llama_cpp_model=contract_model,
            text_llama_cpp_mmproj=contract_mmproj,
        )
    )


def normalize_exercise_motion_contract_text(
    payload: Any,
    *,
    exercise: ExerciseEntry,
    source: str,
) -> dict[str, Any]:
    advisory_text = cleaned_contract_advisory_text(payload)
    if not advisory_text:
        raise ValueError("exercise motion guidance generator returned empty text.")
    return {
        "schemaVersion": 1,
        "enabled": True,
        "status": "generated",
        "source": source,
        "exerciseName": exercise.name,
        "advisoryText": advisory_text,
    }


def extract_exercise_motion_contract_json_payload(payload: Any) -> dict[str, Any] | None:
    if isinstance(payload, dict):
        return unpack_nested_exercise_motion_contract_payload(payload)
    if not isinstance(payload, str):
        return None
    try:
        from exercise_motion_pkg.segment_detection import extract_json_object
    except Exception:
        return None
    extracted = extract_json_object(payload)
    return unpack_nested_exercise_motion_contract_payload(extracted) if isinstance(extracted, dict) else None


def unpack_nested_exercise_motion_contract_payload(payload: dict[str, Any]) -> dict[str, Any]:
    nested = nested_exercise_motion_contract_payload(payload)
    if nested is None:
        return payload
    merged = dict(nested)
    for key, value in payload.items():
        if key == "advisoryText" and isinstance(value, str):
            continue
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        if isinstance(value, (list, dict)) and not value:
            continue
        merged[key] = value
    return merged


def nested_exercise_motion_contract_payload(payload: dict[str, Any]) -> dict[str, Any] | None:
    try:
        from exercise_motion_pkg.segment_detection import extract_json_object
    except Exception:
        return None
    for key in ("advisoryText", "guidance", "text", "contract", "plainText"):
        value = payload.get(key)
        if not isinstance(value, str) or not value.strip():
            continue
        extracted = extract_json_object(value)
        if isinstance(extracted, dict) and normalized_exercise_motion_contract_fields(extracted):
            return extracted
    return None


def normalize_exercise_motion_contract_response(
    payload: Any,
    *,
    exercise: ExerciseEntry,
    source: str,
) -> dict[str, Any]:
    structured_payload = extract_exercise_motion_contract_json_payload(payload)
    if structured_payload is not None:
        return normalize_exercise_motion_contract(structured_payload, exercise=exercise, source=source)
    return normalize_exercise_motion_contract_text(payload, exercise=exercise, source=source)


def normalize_definition_exercise_motion_contract_response(
    payload: Any, *, exercise: ExerciseEntry, source: str,
) -> dict[str, Any]:
    """Keep only definition-level requirements before any video has been seen."""
    raw = extract_exercise_motion_contract_json_payload(payload)
    if raw is None:
        raise ValueError("exercise definition contract must be a JSON object")
    movement_type = normalize_exercise_movement_type(raw.get("movementType"))
    if movement_type in (None, "unknown"):
        raise ValueError("exercise definition contract needs a movement type")
    completion_mode = normalize_exercise_completion_mode(raw.get("completionMode"))
    if completion_mode is None:
        raise ValueError("exercise definition contract needs a completion mode")
    support_requirements = normalize_body_support_requirements(
        raw.get("bodySupportRequirements", {"required": [], "prohibited": []}))
    if support_requirements is None:
        raise ValueError("exercise definition contract has invalid bodySupportRequirements")
    definition = {
        key: raw[key]
        for key in (
            "definingAction", "variantQualifiers", "bodySupportRequirements", "movementType", "groundContactMode", "implementSupportMode", "handRelationship",
            "completionMode", "requiredPhases", "actionDefinitionStatus", "primaryMovingRegions",
            "referenceRegions", "primaryAxis", "motionPattern", "mustBeVisibleRegions",
        )
        if key in raw
    }
    definition.update({
        "contractScope": "definition_only",
        "requiresReturnToStart": completion_mode == "return_to_start",
        "actionDefinitionAuthority": "structured_definition"
        if exercise_motion_context_has_action_definition(exercise.motion_context)
        else "unresolved",
    })
    trusted_definition = exercise_motion_context_action_definition(exercise.motion_context)
    if trusted_definition is not None:
        definition.update(trusted_definition)
        definition["requiresReturnToStart"] = trusted_definition["completionMode"] == "return_to_start"
        if "bodySupportRequirements" not in trusted_definition:
            # Bind the model's pre-video discovery hints to this exact
            # definition. Reconciliation owns hard support independently.
            definition[_BODY_SUPPORT_PROJECTION_AUTHORITY_FIELD] = (
                _BODY_SUPPORT_PROJECTION_AUTHORITY
            )
            definition[_BODY_SUPPORT_PROJECTION_DIGEST_FIELD] = (
                exercise_motion_definition_support_projection_digest(exercise)
            )
    return normalize_exercise_motion_contract(definition, exercise=exercise, source=source)


_BODY_SUPPORT_PROJECTION_AUTHORITY = "definition_projection"
_BODY_SUPPORT_DISCOVERY_HINTS_FIELD = "bodySupportDiscoveryHints"
_BODY_SUPPORT_PROJECTION_AUTHORITY_FIELD = "bodySupportDiscoveryHintsAuthority"
_BODY_SUPPORT_PROJECTION_DIGEST_FIELD = "bodySupportDiscoveryHintsDefinitionDigest"


def exercise_motion_definition_support_projection_digest(exercise: ExerciseEntry) -> str:
    """Hash the current approved structured definition a projection derives from."""
    context = canonicalize_exercise_motion_context(
        exercise.motion_context if isinstance(exercise.motion_context, dict) else None
    )
    definition = context.get("exerciseDefinition") if isinstance(context, dict) else None
    payload = definition if isinstance(definition, dict) else {}
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def exercise_motion_definition_support_projection_is_current(
    contract: dict[str, Any],
    exercise: ExerciseEntry,
) -> bool:
    """Accept a support projection only from a definition-only extraction of this definition."""
    if contract.get("contractScope") != "definition_only":
        return False
    if exercise_motion_context_action_definition(exercise.motion_context) is None:
        return False
    if contract.get(_BODY_SUPPORT_PROJECTION_AUTHORITY_FIELD) != _BODY_SUPPORT_PROJECTION_AUTHORITY:
        return False
    digest = contract.get(_BODY_SUPPORT_PROJECTION_DIGEST_FIELD)
    return (
        isinstance(digest, str)
        and bool(digest)
        and digest == exercise_motion_definition_support_projection_digest(exercise)
    )


def exercise_motion_context_has_action_definition(context: Any) -> bool:
    return exercise_motion_context_action_definition(context) is not None


def _compile_approved_legacy_body_support(
    definition: dict[str, Any],
) -> dict[str, list[dict[str, str]]]:
    """Compile affirmative setup phrases, not equipment or movement implications."""
    requirements: dict[str, list[dict[str, str]]] = {"required": [], "prohibited": []}
    review = definition.get("review")
    if not isinstance(review, dict) or review.get("status") != "approved":
        return requirements
    action = " ".join(definition["definingAction"].casefold().split())
    # Only match unambiguous setup instructions anchored at the start of
    # the action. Free-form, negative and conditional prose stays untyped.
    boundary = r"(?=,|[.;]?$| with | and (?!/?or\b))"
    bench = re.match(
        r"(?:(?:support|rest) (?:the |your )?upper[- ]back|"
        r"(?:keep )?(?:the |your )?upper[- ]back (?:supported|resting))"
        r" on (?:a |the )?bench" + boundary,
        action,
    )
    feet_setup = action[bench.end():].removeprefix(" with ") if bench else action
    feet = re.match(
        r"(?:plant (?:both |the |your )?feet|"
        r"(?:keep |stand with |with )?(?:both |the |your )?feet planted)"
        r"(?: (?:on|against) (?:a |the )?(?P<surface>ground|floor|bench|wall))?"
        + boundary,
        feet_setup,
    )
    if feet:
        surface = feet["surface"] or "ground"
        requirements["required"].append({
            "region": "foot", "side": "both",
            "surface": "ground" if surface == "floor" else surface,
            "contactMode": "stationary",
        })
    if bench:
        requirements["required"].append({"region": "upper_back", "side": "center", "surface": "bench"})
    return requirements


def reconcile_exercise_motion_contract_definition(
    contract: dict[str, Any], exercise: ExerciseEntry,
) -> dict[str, Any]:
    """Bind trusted action and support intent to this exercise on every admission path."""
    contract_context = contract.get("motionContext")
    if isinstance(contract_context, dict) and not exercise_motion_context_identity_matches(
        contract_context, exercise.motion_context, exercise.name,
    ):
        raise ValueError("exercise motion contract belongs to a different exercise definition")
    result = dict(contract)
    # Runtime intent always comes from the current structured definition.
    result.pop("bilateralExecution", None)
    result.pop("bilateralExecutionAuthority", None)
    result.pop("demonstrationMembers", None)
    result.pop("demonstrationMembersAuthority", None)
    context = exercise.motion_context if isinstance(exercise.motion_context, dict) else {}
    source_definition = context.get("exerciseDefinition")
    definition = exercise_motion_context_action_definition(exercise.motion_context)
    if definition is not None and "demonstrationMembers" in definition:
        result["demonstrationMembers"] = definition["demonstrationMembers"]
        result["demonstrationMembersAuthority"] = "structured_definition"
    explicit_definition_support = (
        isinstance(source_definition, dict) and "bodySupportRequirements" in source_definition
    )
    projected_support = exercise_motion_definition_support_projection_is_current(contract, exercise)
    hard_support: dict[str, list[dict[str, str]]] | None = None
    discovery_hints: dict[str, list[dict[str, str]]] | None = None
    if explicit_definition_support:
        hard_support = normalize_body_support_requirements(
            source_definition["bodySupportRequirements"]
        )
        if hard_support is None:
            raise ValueError("exercise definition bodySupportRequirements is invalid")
    elif definition is not None:
        compiled_support = _compile_approved_legacy_body_support(source_definition)
        if compiled_support["required"] or contract.get("contractScope") == "definition_only":
            hard_support = compiled_support
        if projected_support:
            candidate_hints = contract.get(_BODY_SUPPORT_DISCOVERY_HINTS_FIELD)
            if candidate_hints is None:
                candidate_hints = contract.get("bodySupportRequirements")
            normalized_hints = (
                normalize_body_support_requirements(candidate_hints)
                if candidate_hints is not None else None
            )
            if normalized_hints is not None and (
                normalized_hints["required"] or normalized_hints["prohibited"]
            ):
                discovery_hints = normalized_hints
    # Model-proposed contacts never become hard obligations. Only explicit
    # reviewed definition intent does; inferred contacts survive as hints.
    for field_name in (
        "bodySupportRequirements",
        _BODY_SUPPORT_DISCOVERY_HINTS_FIELD,
        _BODY_SUPPORT_PROJECTION_AUTHORITY_FIELD,
        _BODY_SUPPORT_PROJECTION_DIGEST_FIELD,
    ):
        result.pop(field_name, None)
    if hard_support is not None:
        result["bodySupportRequirements"] = hard_support
    if discovery_hints is not None:
        result[_BODY_SUPPORT_DISCOVERY_HINTS_FIELD] = discovery_hints
        result[_BODY_SUPPORT_PROJECTION_AUTHORITY_FIELD] = _BODY_SUPPORT_PROJECTION_AUTHORITY
        result[_BODY_SUPPORT_PROJECTION_DIGEST_FIELD] = (
            exercise_motion_definition_support_projection_digest(exercise)
        )
    if definition is None:
        if result.get("actionDefinitionAuthority") == "structured_definition":
            result["actionDefinitionAuthority"] = "unresolved"
        return result
    result.update({key: value for key, value in definition.items() if value or key not in {
        "variantQualifiers", "requiredPhases",
    }})
    if definition.get("requiredPhases"):
        approved_phases = normalize_required_phase_labels(definition["requiredPhases"])
        result["requiredPhases"] = approved_phases
        result["requiredPhasesAuthority"] = "structured_definition"
        topology = result.get("movementTopology")
        if isinstance(topology, dict):
            # A cached generated topology may still hold the old collapsed
            # model graph. The reviewed phase labels are authoritative, so
            # rebuild only its phase nodes and preserve endpoint policy.
            result["movementTopology"] = {
                **topology,
                "phases": [
                    {"id": f"phase_{index + 1:02d}", "label": label}
                    for index, label in enumerate(approved_phases)
                ],
            }
    elif result.get("requiredPhases"):
        result["requiredPhasesAuthority"] = "contract_proposal"
        if normalize_exercise_movement_type(result.get("movementType")) == "transition_sequence" and len(
            normalize_required_phase_labels(result["requiredPhases"])
        ) < 2:
            result.pop("requiredPhases", None)
            result.pop("movementTopology", None)
            result["requiredPhasesAuthority"] = "unresolved"
    result["actionDefinitionAuthority"] = "structured_definition"
    result["requiresReturnToStart"] = definition["completionMode"] == "return_to_start"
    result["motionContext"] = exercise.motion_context
    _project_reviewed_action(result)
    result["advisoryText"] = synthesize_exercise_motion_advisory_text(result)
    return result


def exercise_motion_context_identity_matches(
    left: dict[str, Any], right: dict[str, Any], exercise_name: str,
) -> bool:
    if left == right:
        return True
    return exercise_motion_contract_prompt_identity_matches(
        {"exerciseName": exercise_name, "advisoryText": "context identity", "motionContext": left},
        {"exerciseName": exercise_name, "advisoryText": "context identity", "motionContext": right},
    )


def normalize_exercise_motion_contract(
    payload: dict[str, Any] | None,
    *,
    exercise: ExerciseEntry,
    source: str,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("exercise motion contract payload must be a JSON object.")
    if exercise_motion_contract_uses_candidate_evidence(payload):
        raise ValueError("Candidate observations cannot define the requested exercise contract.")
    payload = unpack_nested_exercise_motion_contract_payload(payload)
    if exercise_motion_contract_uses_candidate_evidence(payload) or source in {
        "support_mode_correction", "source_observed_completion_boundary"
    }:
        raise ValueError("Candidate observations cannot define the requested exercise contract.")
    validate_contract_text_shapes(payload)
    supplied_context = payload.get("motionContext")
    if isinstance(supplied_context, dict) and not exercise_motion_context_identity_matches(
        supplied_context, exercise.motion_context, exercise.name,
    ):
        raise ValueError("exercise motion contract belongs to a different exercise definition")
    if payload.get("contractScope") == "definition_only":
        definition_keys = {
            "contractScope", "advisoryText", "movementType", "groundContactMode",
            "implementSupportMode", "handRelationship", "completionMode",
            "requiresReturnToStart", "definingAction", "variantQualifiers", "requiredPhases", "actionDefinitionStatus",
            "bodySupportRequirements",
            _BODY_SUPPORT_DISCOVERY_HINTS_FIELD,
            _BODY_SUPPORT_PROJECTION_AUTHORITY_FIELD,
            _BODY_SUPPORT_PROJECTION_DIGEST_FIELD,
            "actionDefinitionAuthority",
            "primaryMovingRegions", "referenceRegions",
            "primaryAxis", "motionPattern", "mustBeVisibleRegions", "observableMotionSpec",
        }
        payload = {key: value for key, value in payload.items() if key in definition_keys}
        payload["advisoryText"] = f"Target exercise: {exercise.name}"
    payload = {**payload, "exerciseName": exercise.name}
    if exercise.motion_context:
        payload["motionContext"] = exercise.motion_context
    structured_fields = normalized_exercise_motion_contract_fields(payload)
    structured_advisory_text = synthesize_exercise_motion_advisory_text(structured_fields)
    advisory_text = ""
    for key in ("advisoryText", "guidance", "text", "contract", "plainText"):
        advisory_text = cleaned_contract_advisory_text(payload.get(key))
        if advisory_text:
            break
    if structured_fields and structured_advisory_text:
        advisory_text = structured_advisory_text
    elif not advisory_text:
        advisory_text = structured_advisory_text
    if not advisory_text:
        raise ValueError("exercise motion contract payload must include plain guidance text.")
    contract = normalize_exercise_motion_contract_text(advisory_text, exercise=exercise, source=source)
    contract.update(structured_fields)
    if payload.get("contractScope") == "definition_only":
        contract["contractScope"] = "definition_only"
    contract["contractPolicyVersion"] = EXERCISE_MOTION_CONTRACT_POLICY_VERSION
    contract = reconcile_exercise_motion_contract_definition(contract, exercise)
    return contract


def normalize_ground_contact_mode(value: Any) -> str | None:
    text = re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().casefold()).strip("_")
    aliases = {
        "always": "continuous",
        "always_supported": "continuous",
        "floor_supported": "continuous",
        "sometimes": "intermittent",
        "airborne": "intermittent",
        "flight": "intermittent",
        "hanging": "none",
        "suspended": "none",
        "unsupported": "none",
    }
    text = aliases.get(text, text)
    return text if text in {"continuous", "intermittent", "none"} else None


def normalize_implement_support_mode(value: Any) -> str | None:
    text = re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().casefold()).strip("_")
    aliases = {
        "hands": "hands_only",
        "hand_supported": "hands_only",
        "rigid_two_hand": "hands_only",
        "body": "body_supported",
        "rests_on_body": "body_supported",
        "body_and_hands": "mixed",
        "hands_and_body": "mixed",
        "machine": "external",
        "rack": "external",
        "not_applicable": "none",
    }
    text = aliases.get(text, text)
    return text if text in {"hands_only", "body_supported", "mixed", "external", "none"} else None


def normalize_exercise_pose_constraints(value: Any) -> dict[str, str] | None:
    if not isinstance(value, dict):
        return None
    normalized: dict[str, str] = {}
    for key, allowed in EXERCISE_POSE_CONSTRAINT_VALUES.items():
        raw = re.sub(r"[^a-z0-9]+", "_", str(value.get(key) or "").strip().casefold()).strip("_")
        aliases = {
            "shoulder_width_stance": "shoulder_width",
            "shoulder_or_chest": "shoulder_chest",
            "chest": "shoulder_chest",
            "hips": "hip",
            "below_hip": "below_hips",
            "deep": "deep_flexion",
            "bent": "flexed",
            "straight": "extended",
        }
        normalized_value = aliases.get(raw, raw)
        normalized[key] = normalized_value if normalized_value in allowed else "any"
    if (
        normalized.get("supportMode") == "lying"
        and normalized.get("torsoOrientation") == "upright"
    ):
        normalized["torsoOrientation"] = "horizontal"
    if (
        normalized.get("supportMode") == "kneeling"
        and normalized.get("kneeState") == "extended"
    ):
        # A kneeling support state necessarily requires at least one flexed
        # knee. Keep generated constraints physically self-consistent without
        # encoding any exercise-name-specific posture.
        normalized["kneeState"] = "flexed"
    if normalized.get("supportMode") in {"lying", "hanging"}:
        # Stance width is not an observable constraint when the feet are not
        # the support base.
        normalized["stance"] = "any"
    return normalized


def explicit_torso_orientation_from_state(state: Any) -> str | None:
    """Read only clear torso-orientation statements from an endpoint description."""
    text = re.sub(r"\s+", " ", str(state or "").strip().casefold())
    cues = {
        "upright": (
            r"\b(?:torso|trunk|upper body)\s+(?:is\s+)?(?:upright|vertical|erect)\b",
            r"\bstanding\s+upright\b",
            r"\bupright\s+(?:standing\s+)?(?:posture|position|stance)\b",
        ),
        "hinged": (
            r"\bhip\s+hinge\b",
            r"\b(?:torso|trunk)\s+(?:is\s+)?hinged\b",
            r"\b(?:torso|trunk)\s+(?:is\s+)?(?:angled|leaning|inclined)\s+forward\b",
        ),
        "horizontal": (
            r"\b(?:torso|trunk)\s+(?:is\s+)?horizontal\b",
            r"\b(?:torso|trunk)\s+(?:is\s+)?parallel\s+to\s+(?:the\s+)?(?:floor|ground)\b",
            r"\blying\s+(?:flat|horizontally)\b",
            r"\b(?:prone|supine)\s+(?:position|posture)?\b",
        ),
    }
    matches = {
        orientation
        for orientation, patterns in cues.items()
        if any(re.search(pattern, text) for pattern in patterns)
    }
    return next(iter(matches)) if len(matches) == 1 else None


def reconcile_pose_constraints_with_endpoint_state(fields: dict[str, Any]) -> None:
    """Keep an explicit endpoint description authoritative over a conflicting torso enum."""
    for endpoint, state_key in (
        ("startPoseConstraints", "validStartState"),
        ("endPoseConstraints", "validEndState"),
    ):
        constraints = fields.get(endpoint)
        if not isinstance(constraints, dict):
            continue
        orientation = explicit_torso_orientation_from_state(fields.get(state_key))
        if orientation is not None:
            constraints["torsoOrientation"] = orientation


def infer_exercise_completion_mode(
    *,
    movement_type: str | None,
    requires_return: bool | None,
    payload: dict[str, Any],
) -> str:
    phase_text = " ".join(
        cleaned_contract_string_list(
            first_contract_value(payload, "requiredPhases", "phases", "completePhases"),
            limit=8,
            item_limit=120,
        )
    ).casefold()
    if "alternat" in phase_text or "left and right" in phase_text or "right and left" in phase_text:
        return "alternating_pair"
    if movement_type == "hold":
        return "stable_hold"
    if movement_type == "carry":
        return "active_travel"
    if movement_type == "cyclic":
        return "representative_cycle"
    if movement_type == "transition_sequence":
        return "distinct_end_state"
    if requires_return is True:
        return "return_to_start"
    if requires_return is False:
        return "distinct_end_state"
    return "representative_cycle"


def normalize_single_execution_duration_hint(value: Any) -> dict[str, float] | None:
    """Normalize the optional one-execution duration hint (seconds)."""
    min_sec: Any = None
    max_sec: Any = None
    if isinstance(value, dict):
        min_sec = value.get("minSec", value.get("min", value.get("minSeconds")))
        max_sec = value.get("maxSec", value.get("max", value.get("maxSeconds")))
    elif isinstance(value, list) and len(value) == 2:
        min_sec, max_sec = value
    if min_sec is None or max_sec is None:
        return None
    try:
        min_sec = float(min_sec)
        max_sec = float(max_sec)
    except (TypeError, ValueError):
        return None
    min_sec = min(max(min_sec, 1.0), 60.0)
    max_sec = min(max(max_sec, min_sec), 90.0)
    return {"minSec": round(min_sec, 2), "maxSec": round(max_sec, 2)}


def normalized_exercise_motion_contract_fields(payload: dict[str, Any]) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    motion_context = payload.get("motionContext")
    if isinstance(motion_context, dict) and motion_context:
        # Runtime library context (especially the concrete equipment type) is
        # deterministic input, not model-authored guidance. Preserve it while
        # normalizing so downstream reconstruction gates can enforce constraints
        # such as rigid two-hand equipment fidelity.
        fields["motionContext"] = dict(motion_context)
    movement_type = normalize_exercise_movement_type(first_contract_value(payload, "movementType", "movement_type"))
    primary_equipment = (
        motion_context.get("primaryEquipment")
        if isinstance(motion_context, dict)
        else None
    )
    cardio_machine_context = bool(
        isinstance(primary_equipment, dict)
        and str(primary_equipment.get("type") or "").strip().casefold() == "cardio_machine"
    )
    if cardio_machine_context:
        # Cardio-machine output is a representative slice of continuous
        # locomotion. It is not a single strength repetition even when a text
        # model describes one pedal or stride returning to its start pose.
        movement_type = "cyclic"
    if movement_type is not None:
        fields["movementType"] = movement_type

    ground_contact_mode = normalize_ground_contact_mode(
        first_contract_value(payload, "groundContactMode", "ground_contact_mode")
    )
    if ground_contact_mode is not None:
        fields["groundContactMode"] = ground_contact_mode

    implement_support_mode = normalize_implement_support_mode(
        first_contract_value(payload, "implementSupportMode", "implement_support_mode")
    )
    if implement_support_mode is not None:
        fields["implementSupportMode"] = implement_support_mode
    if "bodySupportRequirements" in payload:
        requirements = normalize_body_support_requirements(payload["bodySupportRequirements"])
        if requirements is None:
            raise ValueError("bodySupportRequirements must contain valid required/prohibited contact lists")
        fields["bodySupportRequirements"] = requirements
    if payload.get("contractScope") == "definition_only":
        projection_authority = payload.get(_BODY_SUPPORT_PROJECTION_AUTHORITY_FIELD)
        projection_digest = payload.get(_BODY_SUPPORT_PROJECTION_DIGEST_FIELD)
        if (
            projection_authority == _BODY_SUPPORT_PROJECTION_AUTHORITY
            and isinstance(projection_digest, str)
            and projection_digest
        ):
            fields[_BODY_SUPPORT_PROJECTION_AUTHORITY_FIELD] = projection_authority
            fields[_BODY_SUPPORT_PROJECTION_DIGEST_FIELD] = projection_digest
        if _BODY_SUPPORT_DISCOVERY_HINTS_FIELD in payload:
            hints = normalize_body_support_requirements(
                payload[_BODY_SUPPORT_DISCOVERY_HINTS_FIELD]
            )
            if hints is None:
                raise ValueError(
                    "bodySupportDiscoveryHints must contain valid required/prohibited contact lists"
                )
            # Hints only persist with their provenance so a stale projection
            # cannot be reintroduced without its exact definition binding.
            if (
                projection_authority == _BODY_SUPPORT_PROJECTION_AUTHORITY
                and isinstance(projection_digest, str)
                and projection_digest
            ):
                fields[_BODY_SUPPORT_DISCOVERY_HINTS_FIELD] = hints
    from exercise_motion_pkg.contracts.equipment_relationships import HAND_RELATIONSHIPS, normalized_equipment_relationships
    if isinstance(payload.get("handRelationship"), str) and payload["handRelationship"] in HAND_RELATIONSHIPS:
        fields["handRelationship"] = payload["handRelationship"]
    fields.update(normalized_equipment_relationships({**fields, "exerciseName": payload.get("exerciseName")}))

    explicit_completion_mode = normalize_exercise_completion_mode(
        first_contract_value(payload, "completionMode", "completion_mode", "movementCompletionMode")
    )
    if cardio_machine_context:
        explicit_completion_mode = "representative_cycle"


    requires_return = parse_contract_bool(
        first_contract_value(payload, "requiresReturnToStart", "requires_return_to_start")
    )
    completion_mode = explicit_completion_mode
    if completion_mode is None:
        if requires_return is None:
            if movement_type in {"repetition", "cyclic"}:
                requires_return = True
            elif movement_type in {"hold", "carry", "transition_sequence"}:
                requires_return = False
        completion_mode = infer_exercise_completion_mode(
            movement_type=movement_type,
            requires_return=requires_return,
            payload=payload,
        )
    else:
        # The completion mode describes the observable boundary of the movement
        # and is therefore authoritative when a model emits contradictory flags.
        # Only return_to_start requires the final posture to match the start.
        requires_return = completion_mode == "return_to_start"
    fields["requiresReturnToStart"] = requires_return
    fields["completionMode"] = completion_mode

    for output_key, aliases in {
        "startPoseConstraints": ("startPoseConstraints", "start_pose_constraints"),
        "endPoseConstraints": ("endPoseConstraints", "end_pose_constraints"),
    }.items():
        constraints = normalize_exercise_pose_constraints(first_contract_value(payload, *aliases))
        if constraints is not None:
            fields[output_key] = constraints

    if ground_contact_mode == "continuous":
        for key in ("startPoseConstraints", "endPoseConstraints"):
            constraints = fields.get(key)
            if isinstance(constraints, dict) and constraints.get("supportMode") == "hanging":
                constraints["supportMode"] = "any"

    string_fields = {
        "definingAction": ("definingAction", "actionDefinition", "movementAction"),
        "validStartState": ("validStartState", "requiredStartPosture", "startState"),
        "validEndState": ("validEndState", "requiredEndPosture", "endState", "finishState"),
        "boundaryRule": ("boundaryRule", "boundary"),
    }
    for output_key, aliases in string_fields.items():
        text = complete_contract_description(
            explicit_contract_text_value(first_contract_value(payload, *aliases)), 1024,
        )
        if text:
            fields[output_key] = text
    if requires_return is True and isinstance(fields.get("validStartState"), str):
        # A complete repetition/cycle ends at its observable start posture. Derive
        # this invariant in code instead of asking a small model to restate it.
        fields["validEndState"] = fields["validStartState"]

    reconcile_pose_constraints_with_endpoint_state(fields)
    if completion_mode == "return_to_start":
        start_constraints = fields.get("startPoseConstraints")
        if isinstance(start_constraints, dict):
            # A completed return repetition has the same endpoint posture.
            # Keep this invariant in the normalized contract instead of
            # trusting two independently generated enum objects.
            fields["endPoseConstraints"] = dict(start_constraints)

    list_fields = {
        "allowedExerciseTransitions": ("allowedExerciseTransitions", "allowedTransitions"),
        "excludedSetupOrCleanup": ("excludedSetupOrCleanup", "excludedSetupCleanup", "rejectSetupCleanup"),
        "commonWrongVariants": ("commonWrongVariants", "wrongVariants", "rejectIf"),
        "reviewNotes": ("reviewNotes", "notes"),
    }
    for output_key, aliases in list_fields.items():
        values = cleaned_contract_string_list(first_contract_value(payload, *aliases), limit=8, item_limit=180)
        if values:
            fields[output_key] = values

    required_phases = normalize_required_phase_labels(
        first_contract_value(payload, "requiredPhases", "phases", "completePhases")
    )
    if required_phases:
        fields["requiredPhasesAuthority"] = "contract_proposal"
    variant_qualifiers = cleaned_contract_string_list(
        first_contract_value(payload, "variantQualifiers", "requiredVariantQualifiers"),
        limit=6,
        item_limit=120,
    )
    if variant_qualifiers:
        fields["variantQualifiers"] = variant_qualifiers
    action_definition_status = str(payload.get("actionDefinitionStatus") or "").strip().casefold()
    if action_definition_status not in {"defined", "uncertain"}:
        action_definition_status = "defined" if required_phases or fields.get("definingAction") else "uncertain"
    if not required_phases and not fields.get("definingAction"):
        action_definition_status = "uncertain"
    fields["actionDefinitionStatus"] = action_definition_status
    if payload.get("actionDefinitionAuthority") in {"structured_definition", "trusted", "unresolved"}:
        fields["actionDefinitionAuthority"] = payload["actionDefinitionAuthority"]
    duration_hint = normalize_single_execution_duration_hint(
        first_contract_value(
            payload,
            "singleExecutionDurationSeconds",
            "singleExecutionDurationSec",
            "repDurationSeconds",
        )
    )
    if duration_hint is not None:
        fields["singleExecutionDurationSeconds"] = duration_hint
    if requires_return is True and not fields.get("definingAction") and required_phases and not any(
        re.search(r"\b(?:return|returns|returned|back)\b", phase.casefold())
        for phase in required_phases
    ):
        # The final observable phase already ends at validStartState; label that
        # existing phase explicitly instead of inventing an additional action.
        required_phases[-1] = complete_contract_description(
            f"Return to start: {required_phases[-1]}", 512,
        )
    if required_phases:
        fields["requiredPhases"] = required_phases

    primary_regions = normalize_observable_motion_regions(
        first_contract_value(payload, "primaryMovingRegions", "primaryMotionRegions"),
        limit=8,
    )
    reference_regions = normalize_observable_motion_regions(first_contract_value(payload, "referenceRegions"), limit=8)
    visible_regions = normalize_observable_motion_regions(
        first_contract_value(payload, "mustBeVisibleRegions", "mustBeVisible", "visibleRegions"),
        limit=8,
    )
    if primary_regions:
        fields["primaryMovingRegions"] = primary_regions
    if reference_regions:
        fields["referenceRegions"] = reference_regions
    if visible_regions:
        fields["mustBeVisibleRegions"] = visible_regions

    observable_spec = normalize_observable_motion_spec(payload.get("observableMotionSpec"))
    if observable_spec is None:
        spec_payload: dict[str, Any] = {}
        if primary_regions:
            spec_payload["primaryMovingRegions"] = primary_regions
        if reference_regions:
            spec_payload["referenceRegions"] = reference_regions
        if visible_regions:
            spec_payload["mustBeVisibleRegions"] = visible_regions
        axis = normalize_observable_motion_axis(first_contract_value(payload, "primaryAxis", "motionAxis"))
        pattern = normalize_observable_motion_pattern(first_contract_value(payload, "motionPattern"))
        if axis != "any":
            spec_payload["primaryAxis"] = axis
        if pattern != "other":
            spec_payload["motionPattern"] = pattern
        if requires_return is not None:
            spec_payload["requiresReturnToStart"] = requires_return
            spec_payload["oneWayPartialIsInvalid"] = requires_return
            spec_payload["mustShowFullCycle"] = requires_return
        observable_spec = normalize_observable_motion_spec(spec_payload)
    if observable_spec is not None:
        observable_spec = dict(observable_spec)
        observable_spec["requiresReturnToStart"] = requires_return
        observable_spec["oneWayPartialIsInvalid"] = requires_return
        observable_spec["mustShowFullCycle"] = requires_return
        fields["observableMotionSpec"] = observable_spec
    required_phases = fields.get("requiredPhases")
    valid_start_state = fields.get("validStartState")
    valid_end_state = fields.get("validEndState")
    if (
        isinstance(required_phases, list)
        and required_phases
        and isinstance(valid_start_state, str)
        and valid_start_state
        and isinstance(valid_end_state, str)
        and valid_end_state
    ):
        fields["movementTopology"] = {
            "schemaVersion": 1,
            "completionMode": completion_mode,
            "startState": {"id": "start_state", "label": valid_start_state},
            "phases": [
                {"id": f"phase_{index + 1:02d}", "label": str(label)}
                for index, label in enumerate(required_phases)
            ],
            "endState": {"id": "end_state", "label": valid_end_state},
        }
    return fields


EXERCISE_MOTION_CONTRACT_CACHE_VERSION = 16


def exercise_motion_contract_cache_key_payload(
    exercise: ExerciseEntry,
    settings: YouTubeRankingSettings,
) -> dict[str, Any]:
    """Stable identity of a definition contract's semantic inputs.

    The prompt's fixed instruction text evolves with generation policy, so
    hashing the whole prompt orphaned the entire cache on every advisory
    wording change even when the exercise definition, model, and policy lever
    were unchanged. Key on those inputs instead; prompt wording is represented
    by the contract policy version, which is the deliberate invalidation
    lever for contract-generation requirements.
    """
    contract_settings = exercise_contract_llama_cpp_settings(settings)
    return {
        "schemaVersion": EXERCISE_MOTION_CONTRACT_CACHE_VERSION,
        "contractPolicyVersion": EXERCISE_MOTION_CONTRACT_POLICY_VERSION,
        "exerciseName": exercise.name,
        "motionContext": canonicalize_exercise_motion_context(exercise.motion_context),
        "model": contract_settings.llama_cpp_model,
        "mmproj": contract_settings.llama_cpp_mmproj,
    }


def exercise_motion_contract_cache_path_for_key_payload(
    cache_dir: Path,
    key_payload: dict[str, Any],
) -> Path:
    cache_key = hashlib.sha256(
        json.dumps(key_payload, ensure_ascii=True, sort_keys=True).encode("utf-8")
    ).hexdigest()
    return cache_dir.expanduser().resolve() / f"{cache_key}.json"


def exercise_motion_contract_cache_path(
    exercise: ExerciseEntry,
    settings: YouTubeRankingSettings,
) -> Path | None:
    cache_dir = settings.exercise_motion_contract_cache_dir
    if cache_dir is None:
        return None
    return exercise_motion_contract_cache_path_for_key_payload(
        cache_dir,
        exercise_motion_contract_cache_key_payload(exercise, settings),
    )


def exercise_motion_contract_legacy_cache_path(
    exercise: ExerciseEntry,
    settings: YouTubeRankingSettings,
) -> Path | None:
    """Read-only pre-stable-key location keyed by the full prompt text."""
    cache_dir = settings.exercise_motion_contract_cache_dir
    if cache_dir is None:
        return None
    contract_settings = exercise_contract_llama_cpp_settings(settings)
    legacy_key_payload = {
        "schemaVersion": EXERCISE_MOTION_CONTRACT_CACHE_VERSION,
        "prompt": build_exercise_motion_contract_prompt(exercise),
        "model": contract_settings.llama_cpp_model,
        "mmproj": contract_settings.llama_cpp_mmproj,
    }
    return exercise_motion_contract_cache_path_for_key_payload(cache_dir, legacy_key_payload)


def _read_exercise_motion_contract_cache_payload(
    cache_path: Path | None,
) -> dict[str, Any] | None:
    if cache_path is None or not cache_path.exists():
        return None
    try:
        payload = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    return payload if isinstance(payload, dict) else None


def _write_exercise_motion_contract_cache_payload(
    cache_path: Path,
    payload: dict[str, Any],
) -> None:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = cache_path.with_name(
        f"{cache_path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    )
    temporary_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(temporary_path, cache_path)


def load_cached_exercise_motion_contract(
    exercise: ExerciseEntry,
    settings: YouTubeRankingSettings,
) -> dict[str, Any] | None:
    cache_path = exercise_motion_contract_cache_path(exercise, settings)
    payload = _read_exercise_motion_contract_cache_payload(cache_path)
    if payload is None and cache_path is not None:
        previous_key = exercise_motion_contract_cache_key_payload(exercise, settings)
        previous_key["contractPolicyVersion"] = 34
        previous_path = exercise_motion_contract_cache_path_for_key_payload(
            settings.exercise_motion_contract_cache_dir, previous_key,
        )
        previous_payload = _read_exercise_motion_contract_cache_payload(previous_path)
        previous_contract = previous_payload.get("contract") if isinstance(previous_payload, dict) else None
        current_definition = (
            exercise.motion_context.get("exerciseDefinition")
            if isinstance(exercise.motion_context, dict) else None
        )
        current_has_explicit_support = (
            isinstance(current_definition, dict)
            and "bodySupportRequirements" in current_definition
        )
        if (isinstance(previous_contract, dict)
                and previous_payload.get("schemaVersion") == EXERCISE_MOTION_CONTRACT_CACHE_VERSION
                and previous_contract.get("contractScope") == "definition_only"
                and not exercise_motion_contract_uses_candidate_evidence(previous_contract)
                and previous_contract.get("contractPolicyVersion") == 34
                and previous_contract.get("status") == "generated"
                and previous_contract.get("exerciseName") == exercise.name
                and previous_contract.get("motionContext", {}) == exercise.motion_context
                # Policy 34 discarded model support proposals as an empty
                # obligation. Only a current explicit definition requirement
                # may migrate; an empty old cache must not become a hint.
                and current_has_explicit_support):
            spec = previous_contract.get("observableMotionSpec")
            spec = spec if isinstance(spec, dict) else {}
            try:
                migrated = normalize_definition_exercise_motion_contract_response(
                    {**previous_contract, "primaryAxis": spec.get("primaryAxis"),
                     "motionPattern": spec.get("motionPattern")},
                    exercise=exercise, source="migrated_definition_contract",
                )
            except ValueError:
                migrated = None
            if migrated is not None:
                cache_exercise_motion_contract(exercise, settings, migrated)
                payload = _read_exercise_motion_contract_cache_payload(cache_path)
    if payload is None:
        # The key scheme changed, not necessarily the artifact: a legacy
        # prompt-keyed entry stays reusable when its contract was generated
        # under the current policy lever. Carry it forward under the stable
        # key so the legacy entry can age out; a policy-bumped legacy entry
        # must not be resurrected by the fallback.
        legacy_path = exercise_motion_contract_legacy_cache_path(exercise, settings)
        legacy_payload = _read_exercise_motion_contract_cache_payload(legacy_path)
        legacy_contract = (
            legacy_payload.get("contract") if isinstance(legacy_payload, dict) else None
        )
        if (
            isinstance(legacy_contract, dict)
            and int(legacy_contract.get("contractPolicyVersion") or 0)
            >= EXERCISE_MOTION_CONTRACT_POLICY_VERSION
        ):
            payload = legacy_payload
            if cache_path is not None:
                _write_exercise_motion_contract_cache_payload(cache_path, legacy_payload)
    if payload is None:
        return None
    if int(payload.get("schemaVersion") or 0) != EXERCISE_MOTION_CONTRACT_CACHE_VERSION:
        return None
    contract = payload.get("contract")
    if not isinstance(contract, dict):
        return None
    try:
        contract = reconcile_exercise_motion_contract_definition(dict(contract), exercise)
    except ValueError:
        return None
    reconcile_pose_constraints_with_endpoint_state(contract)
    if not exercise_motion_contract_is_usable(contract, exercise=exercise):
        return None
    return {
        **contract,
        "cacheStatus": "reused",
        "cachePath": str(cache_path),
    }


def cache_exercise_motion_contract(
    exercise: ExerciseEntry,
    settings: YouTubeRankingSettings,
    contract: dict[str, Any],
) -> Path | None:
    if not exercise_motion_contract_is_usable(contract, exercise=exercise):
        return None
    cache_path = exercise_motion_contract_cache_path(exercise, settings)
    if cache_path is None:
        return None
    cached_contract = {
        **contract,
        "cacheStatus": "generated",
        "cachePath": str(cache_path),
    }
    payload = {
        "schemaVersion": EXERCISE_MOTION_CONTRACT_CACHE_VERSION,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "exerciseName": exercise.name,
        "contract": cached_contract,
    }
    _write_exercise_motion_contract_cache_payload(cache_path, payload)
    return cache_path


def validate_contract_text_shapes(payload: dict[str, Any]) -> None:
    for field, aliases in {
        "validStartState": ("validStartState", "requiredStartPosture", "startState"),
        "validEndState": ("validEndState", "requiredEndPosture", "endState", "finishState"),
    }.items():
        value = first_contract_value(payload, *aliases)
        if value is not None and explicit_contract_text_value(value) is None:
            raise ValueError(
                f"{field} must be a string or an object with a string label or description."
            )

    phases = first_contract_value(payload, "requiredPhases", "phases", "completePhases")
    action = first_contract_value(payload, "definingAction", "actionDefinition", "movementAction")
    if action is not None and explicit_contract_text_value(action) is None:
        raise ValueError("definingAction must be a string or an object with a string label or description.")
    if phases is None or isinstance(phases, str):
        return
    if not isinstance(phases, list):
        raise ValueError("requiredPhases must be a string or an array of strings or labeled descriptions.")
    for index, phase in enumerate(phases):
        if explicit_contract_text_value(phase) is None:
            raise ValueError(
                f"requiredPhases[{index}] must be a string or an object with a string label or description."
            )


def exercise_motion_contract_unusable_reason(
    contract: dict[str, Any] | None, *, exercise: ExerciseEntry | None = None
) -> str:
    if not isinstance(contract, dict):
        return "exercise motion contract response was not a JSON object"
    explicit_error = str(contract.get("error") or "").strip()
    if explicit_error:
        return explicit_error
    status = str(contract.get("status") or "missing").strip()
    if status != "generated":
        return f"exercise motion contract status was {status}"
    if not cleaned_contract_advisory_text(contract.get("advisoryText")):
        return "generated exercise motion contract had no usable guidance text"
    quality_issues = exercise_motion_contract_quality_issues(contract, exercise=exercise)
    if quality_issues:
        return "; ".join(quality_issues)
    if (contract.get("contractScope") == "definition_only"
            and contract.get("contractPolicyVersion") != EXERCISE_MOTION_CONTRACT_POLICY_VERSION):
        return "definition contract uses an outdated policy version"
    if contract.get("contractScope") == "definition_only":
        return "definition contract had no valid broad body action"
    if (not exercise_motion_contract_has_specific_topology(contract)
            and contract.get("contractScope") != "definition_only"
            and not contract.get("youtubeQueryAliases")):
        return "generated exercise motion contract had no specific movement topology"
    return "generated exercise motion contract was not cacheable"


def exercise_motion_contract_prompt_body(prompt_contract: dict[str, Any]) -> str:
    from exercise_motion_pkg.contract_authority import contract_field_authority

    # Canonical technique preferences belong to the 3D fitting stage.
    prompt_contract = deepcopy(prompt_contract)
    prompt_contract.pop("bilateralExecution", None)
    prompt_contract.pop("bilateralExecutionAuthority", None)
    context = prompt_contract.get("motionContext")
    if isinstance(context, dict) and isinstance(context.get("exerciseDefinition"), dict):
        context["exerciseDefinition"].pop("bilateralExecution", None)
    if prompt_contract.get("contractScope") == "definition_only":
        name = str(prompt_contract.get("exerciseName") or "")
        context = prompt_contract.get("motionContext") or {}
        return (
            f"Exact target exercise: {name}\n"
            "Authoritative equipment and exercise definition: "
            + json.dumps(context, ensure_ascii=True, sort_keys=True)
            + "\nJudge the actual action, supports, and natural boundaries from the source frames. "
            "The definition contract contains no observed posture, contact, phase timing, or endpoint claims.\n"
        )

    advisory_text = cleaned_contract_advisory_text(prompt_contract.get("advisoryText"))
    structured = {
        key: prompt_contract[key]
        for key in EXERCISE_MOTION_CONTRACT_PROMPT_FIELD_KEYS
        if key in prompt_contract
    }
    authority = {
        key: field
        for key, field in contract_field_authority(
            str(prompt_contract.get("exerciseName") or ""), structured, motion_context=context
        ).items()
        if field["required"]
    }
    # Omit only the synthesized summary; custom prose may contain additional requirements.
    if advisory_text == synthesize_exercise_motion_advisory_text(structured):
        advisory_text = ""
    return (
        (f"{advisory_text}\n" if advisory_text else "")
        + f"{single_dumbbell_naming_requirement(str(prompt_contract.get('exerciseName') or ''), context)}"
        "All structured fields are generated advisory expectations unless listed in Field authority, "
        "including carry position and endpoint expectations. "
        "Only explicit target requirements can establish a variant mismatch. "
        "Check equipment and implement count in the source video; the skeleton intentionally omits equipment. "
        "An obscured implement count is uncertain, not a mismatch. Apart from explicit naming requirements, "
        "one implement alone does not imply one acting arm.\n"
        "Field authority: " + json.dumps(authority, ensure_ascii=True, sort_keys=True) + "\n"
        "Structured movement contract: "
        + json.dumps(structured, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    )


def vision_payload_has_legacy_boundary_override(payload: Any) -> bool:
    """Boundary-only observations cannot establish exercise identity."""
    return isinstance(payload, dict) and bool(payload.get("sourceObservedBoundaryAuthoritative"))


EXERCISE_SUPPORT_MODE_TERMS = ("standing", "seated", "lying", "kneeling", "hanging")


def contract_pose_support_mode(
    contract: dict[str, Any] | None,
    *keys: str,
) -> str | None:
    if not isinstance(contract, dict):
        return None
    lookup_keys = keys or ("startPoseConstraints", "endPoseConstraints")
    for key in lookup_keys:
        constraints = contract.get(key)
        if not isinstance(constraints, dict):
            continue
        mode = str(constraints.get("supportMode") or "").strip().casefold()
        if mode in EXERCISE_SUPPORT_MODE_TERMS and mode != "any":
            return mode
    return None


def default_llama_cpp_server_path() -> str:
    return DEFAULT_LLAMA_CPP_SERVER_COMMAND


def resolve_llama_cpp_server_command(
    *,
    configured_command: str | None,
) -> str:
    if configured_command:
        return configured_command
    fallback = Path(default_llama_cpp_server_path())
    if fallback.exists():
        return str(fallback)
    found = shutil.which("llama-server")
    return found or "llama-server"


def parse_llama_cpp_base_url(base_url: str | None) -> dict[str, object]:
    if not base_url:
        raise ValueError("llama.cpp server mode requires a base URL.")
    parsed = urlparse(base_url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 8090
    return {"host": host, "port": port}


def llama_cpp_model_basename(model_id: str) -> str:
    return re.split(r"[\\/]", str(model_id).strip())[-1].casefold()


def extract_llama_cpp_server_model_ids(payload: dict[str, Any]) -> list[str]:
    data = payload.get("data")
    if not isinstance(data, list):
        return []
    model_ids: list[str] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        model_id = item.get("id") or item.get("model")
        if isinstance(model_id, str) and model_id.strip():
            model_ids.append(model_id.strip())
    return model_ids


def llama_cpp_server_models_match_expected(payload: dict[str, Any], expected_model: str) -> bool:
    expected_name = llama_cpp_model_basename(expected_model)
    if not expected_name:
        return False
    for model_id in extract_llama_cpp_server_model_ids(payload):
        model_name = llama_cpp_model_basename(model_id)
        if model_name == expected_name:
            return True
    return False


def _netstat_listener_pids_for_port(port: int) -> list[int]:
    if os.name != "nt":
        # psutil resolves the owning PID without relying on Windows netstat output.
        try:
            import psutil
        except ImportError:
            return []
        try:
            return sorted({c.pid for c in psutil.net_connections(kind="tcp")
                           if c.status == psutil.CONN_LISTEN and c.laddr
                           and c.laddr.port == port and c.pid is not None})
        except (OSError, psutil.Error):
            return []
    try:
        completed = subprocess.run(
            ["netstat", "-ano", "-p", "TCP"],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if completed.returncode != 0:
        return []
    pids: list[int] = []
    listener_pattern = re.compile(
        rf"^\s*TCP\s+\S+:{re.escape(str(port))}\s+\S+\s+LISTENING\s+(\d+)\s*$",
        re.IGNORECASE,
    )
    for line in completed.stdout.splitlines():
        match = listener_pattern.match(line)
        if not match:
            continue
        try:
            pid = int(match.group(1))
        except ValueError:
            continue
        if pid not in pids:
            pids.append(pid)
    return pids


def _process_command_line_for_pid(pid: int) -> str | None:
    if pid <= 0:
        return None
    proc_cmdline = Path("/proc") / str(pid) / "cmdline"
    try:
        raw = proc_cmdline.read_bytes()
    except OSError:
        raw = b""
    if raw:
        return raw.replace(b"\x00", b" ").decode("utf-8", errors="replace").strip()
    if os.name != "nt":
        return None
    powershell = shutil.which("powershell") or shutil.which("pwsh")
    if not powershell:
        return None
    command = (
        f"(Get-CimInstance Win32_Process -Filter \"ProcessId = {pid}\" "
        "| Select-Object -ExpandProperty CommandLine)"
    )
    try:
        completed = subprocess.run(
            [powershell, "-NoProfile", "-Command", command],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if completed.returncode != 0:
        return None
    command_line = completed.stdout.strip()
    return command_line or None


def llama_cpp_server_command_lines_for_base_url(base_url: str | None) -> list[str]:
    try:
        port = int(parse_llama_cpp_base_url(base_url)["port"])
    except (TypeError, ValueError):
        return []
    command_lines: list[str] = []
    for pid in _netstat_listener_pids_for_port(port):
        command_line = _process_command_line_for_pid(pid)
        if command_line and command_line not in command_lines:
            command_lines.append(command_line)
    return command_lines


def _looks_like_basalt_server_command(command_line: str | None) -> bool:
    if not command_line:
        return False
    normalized = re.sub(r"\s+", " ", command_line).casefold()
    if "serve.server" in normalized and "basalt" in normalized:
        return True
    return bool(re.search(r"(?:^|[\s/\\])basalt(?:\.exe)?(?:\s|$)", normalized))


def _looks_like_llama_cpp_server_command(
    command_line: str | None,
    *,
    expected_command: str | None,
    expected_model: str | None,
) -> bool:
    if not command_line:
        return False
    normalized = re.sub(r"\s+", " ", command_line).casefold()
    expected_command_name = Path(expected_command).name.casefold() if expected_command else ""
    expected_model_name = Path(expected_model).name.casefold() if expected_model else ""
    if expected_model_name and expected_model_name in normalized:
        return True
    if expected_command_name and expected_command_name in normalized:
        return True
    return "llama-server" in normalized


def _terminate_process_for_gpu_exclusive_phase(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            completed = subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                check=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
        return completed.returncode == 0
    try:
        os.kill(pid, 15)
    except OSError:
        return False
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except OSError:
            return True
        time.sleep(0.2)
    try:
        os.kill(pid, 9)
    except OSError:
        return True
    return True


def _is_local_project_llama_process(
    pid: int, *, expected_command: str | None, expected_model: str | None
) -> bool:
    """Only target a server started with this project's executable and model.

    Linux wrappers exec the binary from a sibling bin/ directory. Require both
    exact paths so another session's llama-server is never selected by name.
    """
    if not expected_command or not expected_model:
        return False
    try:
        import psutil
    except ImportError:
        return False
    try:
        process = psutil.Process(pid)
        args = process.cmdline()
        executable = Path(process.exe()).resolve()
        wrapper = Path(expected_command).resolve()
        allowed = {wrapper, (wrapper.parent / "bin" / wrapper.name).resolve()}
        model = Path(expected_model).resolve()
        return executable in allowed and any(
            Path(arg).resolve() == model for arg in args[1:] if not arg.startswith("-")
        )
    except (OSError, ValueError, psutil.Error):
        return False


def stop_llama_cpp_servers_for_base_url(
    base_url: str | None,
    *,
    expected_command: str | None = None,
    expected_model: str | None = None,
) -> list[int]:
    try:
        endpoint = parse_llama_cpp_base_url(base_url)
        port = int(endpoint["port"])
    except (TypeError, ValueError):
        return []
    # Never act on a local listener for a remote server's coincidentally equal port.
    if str(endpoint["host"]).casefold() not in {"localhost", "127.0.0.1", "::1"}:
        return []
    stopped: list[int] = []
    for pid in _netstat_listener_pids_for_port(port):
        command_line = _process_command_line_for_pid(pid)
        if os.name != "nt" and not _is_local_project_llama_process(
            pid, expected_command=expected_command, expected_model=expected_model
        ):
            continue
        if not _looks_like_llama_cpp_server_command(
            command_line,
            expected_command=expected_command,
            expected_model=expected_model,
        ):
            continue
        if _terminate_process_for_gpu_exclusive_phase(pid):
            stopped.append(pid)
    return stopped


def llama_cpp_server_reasoning_flag_conflict(command_line: str, *, disable_reasoning: bool) -> str | None:
    normalized = re.sub(r"\s+", " ", command_line).casefold()
    reasoning_off = bool(
        re.search(r"(?:^|\s)--reasoning(?:\s+|=)off(?:\s|$)", normalized)
        or re.search(r"(?:^|\s)--reasoning-format(?:\s+|=)none(?:\s|$)", normalized)
    )
    reasoning_on = bool(
        re.search(r"(?:^|\s)--reasoning(?:\s+|=)on(?:\s|$)", normalized)
        or re.search(r"(?:^|\s)--reasoning-format(?:\s+|=)deepseek(?:\s|$)", normalized)
    )
    # Per-request enable_thinking=false allows no-reasoning calls to reuse this
    # server; reasoning_format controls tag parsing rather than model thinking.
    if not disable_reasoning and reasoning_off:
        return "started with reasoning disabled"
    return None


def llama_cpp_server_reasoning_budget(command_line: str) -> int | None:
    normalized = re.sub(r"\s+", " ", command_line).casefold()
    match = re.search(r"(?:^|\s)--reasoning-budget(?:\s+|=)(-?\d+)(?:\s|$)", normalized)
    if not match:
        return None
    try:
        return int(match.group(1))
    except ValueError:
        return None


def llama_cpp_server_reasoning_budget_conflict(
    command_line: str,
    *,
    expected_budget: int | None,
    disable_reasoning: bool,
) -> str | None:
    if disable_reasoning or expected_budget is None:
        return None
    actual_budget = llama_cpp_server_reasoning_budget(command_line)
    if actual_budget == expected_budget:
        return None
    actual = "unrestricted or unspecified" if actual_budget is None else str(actual_budget)
    return f"started with reasoning budget {actual}"


def llama_cpp_server_parallel(command_line: str) -> int | None:
    normalized = re.sub(r"\s+", " ", command_line).casefold()
    match = re.search(r"(?:^|\s)--parallel(?:\s+|=)(\d+)(?:\s|$)", normalized)
    if not match:
        return None
    try:
        return int(match.group(1))
    except ValueError:
        return None


def llama_cpp_server_mtp_conflict(command_line: str, *, expected_model: str | None) -> str | None:
    normalized = re.sub(r"\s+", " ", command_line).casefold()
    has_mtp = "--spec-type draft-mtp" in normalized and "--model-draft" in normalized
    if expected_model is None:
        return "started with MTP enabled" if has_mtp else None
    expected_name = Path(expected_model).name.casefold()
    if not has_mtp:
        return "started without MTP enabled"
    if expected_name not in normalized:
        return f"started with a different MTP model than {Path(expected_model).name}"
    return None


def _discovery_answer(directory, identity, frames, prompt, max_tokens, ask):
    """Reuse a completed model answer only; scoring and contradiction checks run again."""
    from exercise_motion_pkg.review_questions import answer_question
    from exercise_motion_pkg.segment_detection import extract_json_object

    def operation():
        raw = ask()
        return raw, extract_json_object(raw)

    def complete(value):
        return (isinstance(value, dict)
                and all(isinstance(value.get(key), bool) for key in (
                    "correct_exercise", "usable_for_motion_extraction",
                    "complete_repetition_visible"))
                and not any(key in value for key in ("error", "timeout", "unavailable")))

    raw, _ = answer_question(
        directory=directory, name="discovery-questions", frames=frames, prompt=prompt,
        max_tokens=max_tokens, identity=identity, operation=operation, reusable=complete)
    return raw


class LlamaCppVisionRanker:
    def __init__(
        self,
        settings: YouTubeRankingSettings,
        *,
        startup_timeout_seconds: float | None = None,
    ) -> None:
        from exercise_motion_pkg.segment_detection import LlamaCppVisionClient

        self.settings = settings
        self._source_startup_deadline = (
            None if startup_timeout_seconds is None
            else time.monotonic() + max(0.0, float(startup_timeout_seconds))
        )
        self.process: subprocess.Popen[str] | None = None
        self._server_process_owner = None
        self.server_log_path: Path | None = None
        self._server_recovery_lock = threading.Lock()
        self.gpu_lock: GlobalGpuLock | None = None
        self.gpu_lock_wait_seconds = 0.0
        try:
            if settings.llama_cpp_base_url is not None:
                external_dual_gpu_server = (
                    not self.settings.llama_cpp_auto_start_server
                    and exclusive_gpu_device() is not None
                )
                if (
                    self._uses_gpu()
                    and not self._attaches_shared_server()
                    and not external_dual_gpu_server
                ):
                    gpu_lock = GlobalGpuLock(
                        stage="llama_cpp_server",
                        on_force_release=self._emergency_release_gpu,
                        deadline=(
                            None if startup_timeout_seconds is None
                            else time.perf_counter() + max(0.0, float(startup_timeout_seconds))
                        ),
                    )
                    self.gpu_lock_wait_seconds = gpu_lock.__enter__()
                    self.gpu_lock = gpu_lock
                if self._attaches_shared_server():
                    # Publishing-only attachment (SHARED_LLAMA_SERVER.md): count
                    # this process's in-flight caption requests so any quiescing
                    # client drains them before stopping the shared server.
                    # Discovery never drives the quiesce protocol itself.
                    install_shared_llama_request_publisher(
                        base_url=settings.llama_cpp_base_url
                    )
                self._ensure_server()
            self.client = LlamaCppVisionClient(
                base_url=settings.llama_cpp_base_url,
                model=settings.llama_cpp_model,
                backend=settings.llama_cpp_backend,
                n_predict=settings.llama_cpp_n_predict,
                temperature=settings.llama_cpp_temperature,
                top_p=settings.llama_cpp_top_p,
                top_k=settings.llama_cpp_top_k,
                disable_reasoning=settings.llama_cpp_disable_reasoning,
                image_min_tokens=settings.llama_cpp_image_min_tokens,
                image_max_tokens=settings.llama_cpp_image_max_tokens,
                request_timeout_seconds=settings.llama_cpp_request_timeout_seconds,
                recovery_callback=self._recover_llama_cpp_server_after_vlm_failure,
            )
        except Exception:
            # A server can have bound the port or allocated GPU resources before
            # its readiness probe fails. Do not let that partial process poison
            # subsequent discovery retries.
            self._detach_shared_publisher()
            self._stop_owned_llama_cpp_server(force=True)
            self._release_gpu_lock()
            raise

    def close(self, *, force_stop_server: bool = False) -> None:
        try:
            self.client.close()
        finally:
            try:
                self._stop_owned_llama_cpp_server(force=force_stop_server)
            finally:
                self._detach_shared_publisher()
                self._release_gpu_lock()

    def _detach_shared_publisher(self) -> None:
        if self._attaches_shared_server():
            detach_shared_llama_request_publisher()

    def _uses_gpu(self) -> bool:
        return str(self.settings.llama_cpp_backend or "").strip().lower() != "cpu"

    def _attaches_shared_server(self) -> bool:
        # Tolerate duck-typed settings (tests, legacy callers): a missing flag
        # simply means today's own-the-server behavior.
        return bool(getattr(self.settings, "llama_cpp_shared_server", False))

    def _release_gpu_lock(self) -> None:
        if self.gpu_lock is None:
            return
        gpu_lock = self.gpu_lock
        self.gpu_lock = None
        gpu_lock.__exit__(None, None, None)

    def _startup_deadline(self, timeout_seconds: float) -> float:
        deadline = time.monotonic() + max(0.0, float(timeout_seconds))
        if self._source_startup_deadline is not None:
            deadline = min(deadline, self._source_startup_deadline)
        return deadline

    def _startup_probe_timeout(self, max_timeout_seconds: float) -> float:
        if self._source_startup_deadline is None:
            return max_timeout_seconds
        remaining = self._source_startup_deadline - time.monotonic()
        if remaining <= 0.0:
            raise TimeoutError("Source review wait budget expired during llama.cpp startup.")
        return min(max_timeout_seconds, remaining)

    def _emergency_release_gpu(self) -> None:
        # The global GPU lock force-released this ranker after it starved other
        # GPU stages. Stop the owned server so it cannot keep GPU memory while
        # the starved stage runs; in-flight requests fail and the client's
        # recovery path restarts the server on the next caption call.
        self._stop_owned_llama_cpp_server(force=True)

    def _stop_owned_llama_cpp_server(self, *, force: bool = False) -> None:
        if self._attaches_shared_server():
            # The supervisor owns the shared server; an attached session never
            # stops it. Exclusive-phase stops run through the shared session
            # dir quiesce protocol instead.
            return
        if self.process is None:
            if force and self.settings.llama_cpp_auto_start_server:
                stop_llama_cpp_servers_for_base_url(
                    self.settings.llama_cpp_base_url,
                    expected_command=self.settings.llama_cpp_server_command,
                    expected_model=self.settings.llama_cpp_model,
                )
            return
        if self.settings.keep_llama_cpp_server and not force:
            return
        process = self.process
        if force:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=10.0)
        else:
            process.terminate()
            try:
                process.wait(timeout=10.0)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10.0)
        self.process = None
        if self._server_process_owner is not None:
            self._server_process_owner.close()
            self._server_process_owner = None

    def _recover_llama_cpp_server_after_vlm_failure(self) -> None:
        # Parallel VLM workers can fail together. Serialize stop/start so one
        # worker cannot clear self.process while another is polling its restart.
        with self._server_recovery_lock:
            if self._server_models_payload() is not None:
                # Inference probes compete with the request that timed out.
                # Their timeout is not evidence of a wedged compute backend;
                # restarting here discards peer work and repeats model startup.
                # An unresponsive models endpoint still follows recovery below.
                return
            if self._attaches_shared_server() or (
                not self.settings.llama_cpp_auto_start_server
                and exclusive_gpu_device() is not None
            ):
                self._ensure_server()
                return
            if self.process is not None and not self.settings.keep_llama_cpp_server:
                self._stop_owned_llama_cpp_server()
                self._ensure_server()
                return
            # A foreign or kept server cannot be stopped through self.process;
            # kill whatever holds the port so the next ensure starts cleanly.
            stop_llama_cpp_servers_for_base_url(
                self.settings.llama_cpp_base_url,
                expected_command=self.settings.llama_cpp_server_command,
                expected_model=self.settings.llama_cpp_model,
            )
            self._ensure_server()

    def _ensure_server(self) -> None:
        if (
            self._source_startup_deadline is not None
            and time.monotonic() >= self._source_startup_deadline
        ):
            raise TimeoutError("Source review wait budget expired during llama.cpp startup.")
        server_payload = self._server_models_payload()
        if server_payload is not None:
            try:
                self._raise_if_server_model_mismatch(server_payload)
                self._raise_if_server_runtime_mismatch()
                if not self._attaches_shared_server():
                    self._wait_for_chat_completions_ready()
                return
            except RuntimeError:
                if (
                    self._attaches_shared_server()
                    or not self.settings.llama_cpp_auto_start_server
                ):
                    # An attached session must not evict the supervisor's
                    # server over a configuration mismatch; surface it.
                    raise
                stopped = stop_llama_cpp_servers_for_base_url(
                    self.settings.llama_cpp_base_url,
                    expected_command=self.settings.llama_cpp_server_command,
                    expected_model=self.settings.llama_cpp_model,
                )
                if not stopped:
                    raise
                deadline = self._startup_deadline(10.0)
                while time.monotonic() < deadline and self._server_models_payload() is not None:
                    time.sleep(min(0.2, max(0.0, deadline - time.monotonic())))
        if self._attaches_shared_server():
            # Attach mode never spawns a server; wait for the supervisor's
            # (re)start - e.g. after an exclusive phase released the GPU.
            self._wait_for_supervised_server()
            return
        if not self.settings.llama_cpp_auto_start_server:
            response = httpx.get(f"{self.settings.llama_cpp_base_url.rstrip('/')}/v1/models", timeout=5.0)
            response.raise_for_status()
            self._raise_if_server_model_mismatch(response.json())
            self._raise_if_server_runtime_mismatch()
            self._wait_for_chat_completions_ready()
            return
        command = resolve_llama_cpp_server_command(
            configured_command=self.settings.llama_cpp_server_command,
        )
        model_path = Path(self.settings.llama_cpp_model)
        mmproj_path = Path(self.settings.llama_cpp_mmproj) if self.settings.llama_cpp_mmproj else None
        mtp_model_path = Path(self.settings.llama_cpp_mtp_model) if self.settings.llama_cpp_mtp_model else None
        if not model_path.exists():
            raise FileNotFoundError(f"Could not find llama.cpp model file: {model_path}")
        if mmproj_path is not None and not mmproj_path.exists():
            raise FileNotFoundError(f"Could not find llama.cpp mmproj file: {mmproj_path}")
        if mtp_model_path is not None and not mtp_model_path.exists():
            raise FileNotFoundError(f"Could not find llama.cpp MTP model file: {mtp_model_path}")
        if shutil.which(command) is None and not Path(command).exists():
            raise FileNotFoundError(f"Could not find llama-server binary: {command}")
        parsed = parse_llama_cpp_base_url(self.settings.llama_cpp_base_url)
        args = [
            command,
            "-m",
            str(model_path),
            "--host",
            parsed["host"],
            "--port",
            str(parsed["port"]),
            "--parallel",
            str(max(1, self.settings.llama_cpp_parallel or self.settings.vision_llm_workers)),
        ]
        if mmproj_path is not None:
            args.extend(["--mmproj", str(mmproj_path)])
        if mtp_model_path is not None:
            args.extend(
                [
                    "--model-draft",
                    str(mtp_model_path),
                    "--spec-type",
                    "draft-mtp",
                    "--spec-draft-n-max",
                    str(max(1, self.settings.llama_cpp_spec_draft_n_max)),
                    "--gpu-layers-draft",
                    "all" if self.settings.llama_cpp_backend == "gpu" else "0",
                ]
            )
        elif getattr(self.settings, "llama_cpp_ngram_draft", None):
            lookup, draft = self.settings.llama_cpp_ngram_draft
            args.extend(["--spec-type", "ngram-simple",
                         "--spec-ngram-simple-size-n", str(lookup),
                         "--spec-ngram-simple-size-m", str(draft)])
        elif DEFAULT_LLAMA_CPP_SPEC_TYPE:
            # No draft model configured; n-gram drafting costs neither a second model nor VRAM.
            args.extend(["--spec-type", DEFAULT_LLAMA_CPP_SPEC_TYPE])
            if DEFAULT_LLAMA_CPP_SPEC_TYPE == "ngram-mod":
                args.extend(DEFAULT_LLAMA_CPP_NGRAM_MOD_ARGS)
        if self.settings.llama_cpp_ctx_size is not None:
            args.extend(["--ctx-size", str(max(1, self.settings.llama_cpp_ctx_size))])
        if self.settings.llama_cpp_batch_size is not None:
            args.extend(["--batch-size", str(max(1, self.settings.llama_cpp_batch_size))])
        if self.settings.llama_cpp_ubatch_size is not None:
            args.extend(["--ubatch-size", str(max(1, self.settings.llama_cpp_ubatch_size))])
        if self.settings.llama_cpp_flash_attn is not None:
            args.extend(["--flash-attn", self.settings.llama_cpp_flash_attn])
        if self.settings.llama_cpp_kv_unified:
            args.append("--kv-unified")
        if self.settings.llama_cpp_cache_type_k is not None:
            args.extend(["--cache-type-k", self.settings.llama_cpp_cache_type_k])
        if self.settings.llama_cpp_cache_type_v is not None:
            args.extend(["--cache-type-v", self.settings.llama_cpp_cache_type_v])
        if self.settings.llama_cpp_disable_reasoning:
            args.extend(["--reasoning", "off", "--reasoning-format", "none", "--reasoning-budget", "0"])
        else:
            args.extend(["--reasoning", "on", "--reasoning-format", "deepseek"])
            if self.settings.llama_cpp_reasoning_budget is not None:
                args.extend(["--reasoning-budget", str(self.settings.llama_cpp_reasoning_budget)])
                if self.settings.llama_cpp_reasoning_budget >= 0 and self.settings.llama_cpp_reasoning_budget_message:
                    args.extend(
                        [
                            "--reasoning-budget-message",
                            self.settings.llama_cpp_reasoning_budget_message,
                        ]
                    )
        if self.settings.llama_cpp_threads_http is not None:
            args.extend(["--threads-http", str(max(1, self.settings.llama_cpp_threads_http))])
        if self.settings.llama_cpp_cache_reuse is not None:
            args.extend(["--cache-reuse", str(max(0, self.settings.llama_cpp_cache_reuse))])
        if self.settings.llama_cpp_fit is not None:
            args.extend(["--fit", self.settings.llama_cpp_fit])
        if self.settings.llama_cpp_fit_ctx is not None:
            args.extend(["--fit-ctx", str(max(1, self.settings.llama_cpp_fit_ctx))])
        if self.settings.llama_cpp_fit_target is not None:
            args.extend(["--fit-target", str(max(0, self.settings.llama_cpp_fit_target))])
        if mmproj_path is not None and self.settings.llama_cpp_image_min_tokens is not None:
            args.extend(["--image-min-tokens", str(max(1, self.settings.llama_cpp_image_min_tokens))])
        if mmproj_path is not None and self.settings.llama_cpp_image_max_tokens is not None:
            args.extend(["--image-max-tokens", str(max(1, self.settings.llama_cpp_image_max_tokens))])
        if mmproj_path is not None and self.settings.llama_cpp_mtmd_batch_max_tokens is not None:
            args.extend(["--mtmd-batch-max-tokens", str(max(1, self.settings.llama_cpp_mtmd_batch_max_tokens))])
        if not self.settings.llama_cpp_mmap:
            # llama.cpp b11xxx+ replaced --no-mmap/--mlock with --load-mode.
            args.extend(
                ["--load-mode", "mlock" if self.settings.llama_cpp_mlock else "none"]
            )
        elif self.settings.llama_cpp_mlock:
            args.extend(["--load-mode", "mmap+mlock"])
        if mmproj_path is not None:
            args.append("--mmproj-offload" if self.settings.llama_cpp_mmproj_offload else "--no-mmproj-offload")
            mmproj_device = resolve_llama_cpp_mmproj_device()
            if (
                mmproj_device
                and exclusive_gpu_device() is None
                and not os.environ.get("CUDA_VISIBLE_DEVICES")
            ):
                # Encode on the otherwise idle second card so vision encoding overlaps
                # decode. Unusable when the exclusive lane pins the server to GPU 0,
                # and unsafe when no second GPU exists (llama-server exits at startup
                # on --mmproj-device CUDA1). The resolver keeps that hardware check.
                args.extend(["--mmproj-device", mmproj_device])
        args.append("--cont-batching" if self.settings.llama_cpp_cont_batching else "--no-cont-batching")
        if self.settings.llama_cpp_backend == "gpu":
            gpu_layers = "all" if self.settings.llama_cpp_fit == "off" else "auto"
            model_device = resolve_llama_cpp_model_device()
            split_mode = DEFAULT_LLAMA_CPP_SPLIT_MODE or "none"
            args.extend(["--gpu-layers", gpu_layers, "--split-mode", split_mode])
            if DEFAULT_LLAMA_CPP_TENSOR_SPLIT and split_mode != "none":
                args.extend(["--tensor-split", DEFAULT_LLAMA_CPP_TENSOR_SPLIT])
            if DEFAULT_LLAMA_CPP_N_CPU_MOE:
                args.extend(["--n-cpu-moe", DEFAULT_LLAMA_CPP_N_CPU_MOE])
            if DEFAULT_LLAMA_CPP_OVERRIDE_TENSOR:
                args.extend(["-ot", DEFAULT_LLAMA_CPP_OVERRIDE_TENSOR])
            if (
                model_device
                and exclusive_gpu_device() is None
                and not os.environ.get("CUDA_VISIBLE_DEVICES")
            ):
                args.extend(["--device", model_device])
        else:
            args.extend(["--gpu-layers", "0"])
        args_without_mtp: list[str] | None = None
        if mtp_model_path is not None:
            mtp_option_names = {
                "--model-draft",
                "--spec-type",
                "--spec-draft-n-max",
                "--gpu-layers-draft",
            }
            args_without_mtp = []
            skip_next = False
            for argument in args:
                if skip_next:
                    skip_next = False
                    continue
                if argument in mtp_option_names:
                    skip_next = True
                    continue
                args_without_mtp.append(argument)
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        deadline = self._startup_deadline(self.settings.llama_cpp_server_startup_timeout_seconds)
        last_chat_error: str | None = None
        active_args = args
        mtp_fallback_used = False
        while time.monotonic() < deadline:
            log_directory = Path(tempfile.gettempdir()) / "myworkoutassistant-llama-server"
            log_directory.mkdir(parents=True, exist_ok=True)
            self.server_log_path = log_directory / f"llama-server-{os.getpid()}-{time.time_ns()}.log"
            server_env = os.environ.copy()
            exclusive_device = exclusive_gpu_device()
            llama_cuda_visibility = resolve_llama_server_cuda_visibility(exclusive_device)
            if llama_cuda_visibility is not None:
                # Keep the resident server off the exclusive stages' device;
                # pinning also beats layer-splitting both cards on decode speed.
                server_env["CUDA_VISIBLE_DEVICES"] = llama_cuda_visibility
            with self.server_log_path.open("w", encoding="utf-8", errors="replace") as server_log:
                self.process = subprocess.Popen(
                    active_args,
                    stdout=server_log,
                    stderr=subprocess.STDOUT,
                    text=True,
                    creationflags=creationflags,
                    env=server_env,
                )
                from exercise_motion_pkg.child_process import ChildProcessOwner

                self._server_process_owner = ChildProcessOwner(self.process)
            while time.monotonic() < deadline:
                if self.process.poll() is not None:
                    break
                if self._is_healthy():
                    chat_ready, last_chat_error = self._chat_completions_ready()
                    if chat_ready:
                        return
                time.sleep(min(1.0, max(0.0, deadline - time.monotonic())))
            if self.process.poll() is None:
                break
            self.process.wait()
            self.process = None
            if self._server_process_owner is not None:
                self._server_process_owner.close()
                self._server_process_owner = None
            server_log_tail = self._server_log_tail()
            if (
                args_without_mtp is not None
                and not mtp_fallback_used
                and "failed to load draft model" in server_log_tail.lower()
            ):
                active_args = args_without_mtp
                mtp_fallback_used = True
                continue
            time.sleep(1.0)
        detail_parts = []
        if last_chat_error:
            detail_parts.append(f"Last chat readiness error: {last_chat_error}")
        server_log_tail = self._server_log_tail()
        if server_log_tail:
            detail_parts.append(f"Server log tail ({self.server_log_path}): {server_log_tail}")
        detail = f" {' '.join(detail_parts)}" if detail_parts else ""
        raise RuntimeError(
            f"llama-server did not become healthy at {self.settings.llama_cpp_base_url} "
            f"within {self.settings.llama_cpp_server_startup_timeout_seconds:.0f} seconds.{detail}"
        )

    def _server_log_tail(self) -> str:
        if self.server_log_path is None:
            return ""
        try:
            lines = self.server_log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return ""
        return " | ".join(line.strip() for line in lines[-12:] if line.strip())

    def _wait_for_supervised_server(self) -> None:
        """Attach mode: wait for the supervisor's server (re)start; never spawn."""
        startup_timeout = self.settings.llama_cpp_server_startup_timeout_seconds
        deadline = self._startup_deadline(startup_timeout)
        hard_deadline = time.monotonic() + max(startup_timeout, FOREIGN_GENERATION_MAX_WAIT_SECONDS)
        if self._source_startup_deadline is not None:
            hard_deadline = min(hard_deadline, self._source_startup_deadline)
        shared_session_dir = resolve_shared_llama_session_dir(
            None, base_url=self.settings.llama_cpp_base_url
        )
        while time.monotonic() < deadline:
            server_payload = self._server_models_payload()
            if server_payload is not None:
                self._raise_if_server_model_mismatch(server_payload)
                self._raise_if_server_runtime_mismatch()
                return
            if live_foreign_generation_holders(shared_session_dir):
                # An overlapping wave's generation phase holds the GPU (and
                # quiesced this server); the supervised restart lands when it
                # ends, so keep waiting instead of failing the attach.
                deadline = min(hard_deadline, time.monotonic() + startup_timeout)
            time.sleep(min(1.0, max(0.0, deadline - time.monotonic())))
        raise RuntimeError(
            "Shared llama.cpp server at "
            f"{self.settings.llama_cpp_base_url} did not become ready within "
            f"{self.settings.llama_cpp_server_startup_timeout_seconds:.0f} seconds. "
            "The supervisor must start (or restart) it; attached sessions never "
            "spawn a server themselves."
        )

    def _wait_for_chat_completions_ready(self) -> None:
        if self.settings.llama_cpp_base_url is None:
            return
        deadline = self._startup_deadline(self.settings.llama_cpp_server_startup_timeout_seconds)
        last_error: str | None = None
        while time.monotonic() < deadline:
            ready, last_error = self._chat_completions_ready()
            if ready:
                return
            time.sleep(min(1.0, max(0.0, deadline - time.monotonic())))
        detail = f" Last chat readiness error: {last_error}" if last_error else ""
        raise RuntimeError(
            f"llama-server chat completions endpoint at {self.settings.llama_cpp_base_url} "
            f"was not ready within {self.settings.llama_cpp_server_startup_timeout_seconds:.0f} seconds.{detail}"
        )

    def _chat_completions_ready(self) -> tuple[bool, str | None]:
        if self.settings.llama_cpp_base_url is None:
            return False, "llama.cpp base URL is not configured"
        timeout = min(
            LLAMA_CPP_CHAT_READY_PROBE_TIMEOUT_SECONDS,
            max(1.0, float(self.settings.llama_cpp_request_timeout_seconds)),
        )
        timeout = self._startup_probe_timeout(timeout)
        payload: dict[str, Any] = {
            "model": self.settings.llama_cpp_model,
            "messages": [{"role": "user", "content": "Reply with OK."}],
            "temperature": 0,
            "max_tokens": 1,
            "reasoning_format": "none",
            "chat_template_kwargs": {"enable_thinking": False},
        }
        try:
            response = httpx.post(
                f"{self.settings.llama_cpp_base_url.rstrip('/')}/v1/chat/completions",
                json=payload,
                timeout=timeout,
            )
            if response.status_code >= 500:
                return False, f"status={response.status_code}"
            if response.status_code >= 400:
                fallback_payload = dict(payload)
                fallback_payload.pop("reasoning_format", None)
                fallback_payload.pop("chat_template_kwargs", None)
                response = httpx.post(
                    f"{self.settings.llama_cpp_base_url.rstrip('/')}/v1/chat/completions",
                    json=fallback_payload,
                    timeout=timeout,
                )
            response.raise_for_status()
            return True, None
        except httpx.HTTPError as exc:
            return False, truncate_text(str(exc), 240)

    def _is_healthy(self) -> bool:
        if self.settings.llama_cpp_base_url is None:
            return False
        try:
            response = httpx.get(
                f"{self.settings.llama_cpp_base_url.rstrip('/')}/v1/models",
                timeout=self._startup_probe_timeout(5.0),
            )
            return response.status_code < 500
        except httpx.HTTPError:
            return False

    def _server_models_payload(self) -> dict[str, Any] | None:
        if self.settings.llama_cpp_base_url is None:
            return None
        try:
            timeout = self._startup_probe_timeout(5.0)
            health = httpx.get(f"{self.settings.llama_cpp_base_url.rstrip('/')}/health", timeout=timeout)
            if health.status_code != 200:
                return None
            response = httpx.get(f"{self.settings.llama_cpp_base_url.rstrip('/')}/v1/models", timeout=timeout)
            if response.status_code >= 500:
                return None
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError):
            return None
        return payload if isinstance(payload, dict) else None

    def _server_props_payload(self) -> dict[str, Any] | None:
        if self.settings.llama_cpp_base_url is None:
            return None
        try:
            response = httpx.get(f"{self.settings.llama_cpp_base_url.rstrip('/')}/props", timeout=5.0)
            if response.status_code >= 500:
                return None
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError):
            return None
        return payload if isinstance(payload, dict) else None

    def _raise_if_server_model_mismatch(self, payload: dict[str, Any]) -> None:
        if llama_cpp_server_models_match_expected(payload, self.settings.llama_cpp_model):
            return
        served_models = extract_llama_cpp_server_model_ids(payload)
        served = ", ".join(served_models) if served_models else "unknown model"
        expected = Path(self.settings.llama_cpp_model).name
        raise CriticalVlmInteractionError(
            f"Existing llama.cpp server at {self.settings.llama_cpp_base_url} is serving {served}, "
            f"but this run expects {expected}. Stop the existing server or use a different --llama-cpp-base-url.",
            interaction="llama_cpp_server_configuration",
            recoverable=False,
            details={"servedModels": served_models, "expectedModel": expected},
        )

    def _raise_if_server_runtime_mismatch(self) -> None:
        expected_parallel = max(1, self.settings.llama_cpp_parallel or self.settings.vision_llm_workers)
        props_payload = self._server_props_payload()
        is_basalt_server = bool(
            isinstance(props_payload, dict)
            and (
                props_payload.get("basalt") is not None
                or str(props_payload.get("build_info") or "").casefold().startswith("basalt")
            )
        )
        if props_payload is not None:
            total_slots = as_optional_int(props_payload.get("total_slots"))
            if total_slots is not None and total_slots != expected_parallel:
                raise RuntimeError(
                    f"Existing llama.cpp server at {self.settings.llama_cpp_base_url} exposes "
                    f"{total_slots} slots, but this run expects --parallel {expected_parallel}. "
                    "Stop the existing server or use a different --llama-cpp-base-url."
                )
        for command_line in llama_cpp_server_command_lines_for_base_url(self.settings.llama_cpp_base_url):
            if is_basalt_server or _looks_like_basalt_server_command(command_line):
                continue
            actual_parallel = llama_cpp_server_parallel(command_line)
            if actual_parallel is not None and actual_parallel != expected_parallel:
                raise RuntimeError(
                    f"Existing llama.cpp server at {self.settings.llama_cpp_base_url} was started "
                    f"with --parallel {actual_parallel}, but this run expects --parallel {expected_parallel}. "
                    "Stop the existing server or use a different --llama-cpp-base-url."
                )
            mtp_conflict = llama_cpp_server_mtp_conflict(
                command_line,
                expected_model=self.settings.llama_cpp_mtp_model,
            )
            if mtp_conflict is not None:
                raise RuntimeError(
                    f"Existing llama.cpp server at {self.settings.llama_cpp_base_url} was {mtp_conflict}. "
                    "Stop the existing server or use a different --llama-cpp-base-url."
                )
            conflict = llama_cpp_server_reasoning_flag_conflict(
                command_line,
                disable_reasoning=self.settings.llama_cpp_disable_reasoning,
            )
            if conflict is None:
                continue
            expected = "disabled" if self.settings.llama_cpp_disable_reasoning else "enabled"
            raise RuntimeError(
                f"Existing llama.cpp server at {self.settings.llama_cpp_base_url} was {conflict}, "
                f"but this run expects reasoning {expected}. Stop the existing server or use a different "
                "--llama-cpp-base-url."
            )
        for command_line in llama_cpp_server_command_lines_for_base_url(self.settings.llama_cpp_base_url):
            if is_basalt_server or _looks_like_basalt_server_command(command_line):
                continue
            budget_conflict = llama_cpp_server_reasoning_budget_conflict(
                command_line,
                expected_budget=self.settings.llama_cpp_reasoning_budget,
                disable_reasoning=self.settings.llama_cpp_disable_reasoning,
            )
            if budget_conflict is None:
                continue
            raise RuntimeError(
                f"Existing llama.cpp server at {self.settings.llama_cpp_base_url} was {budget_conflict}, "
                f"but this run expects reasoning budget {self.settings.llama_cpp_reasoning_budget}. "
                "Stop the existing server or use a different --llama-cpp-base-url."
            )

    def _discovery_reviewer_identity(self):
        # A remote/borrowed server cannot prove which weights it loaded.
        if self.process is None or self.process.poll() is not None:
            return None
        from exercise_motion_pkg.source_pose_metrics import source_review_model_identity
        identity = source_review_model_identity(self.settings)
        for key in ("llama_cpp_model", "llama_cpp_mmproj", "llama_cpp_server_command"):
            file = (identity or {}).get(key)
            if not isinstance(file, dict) or not file.get("sha256"):
                return None
        if self.settings.llama_cpp_mtp_model:
            return None
        return {"policy": 1, "reviewer": identity, "disableReasoning": True}

    def rank_prepared(
        self,
        prepared: PreparedVisionReview,
        settings: YouTubeRankingSettings,
        *,
        stop_event: threading.Event | None = None,
    ) -> VisionRankResult:
        def caption_images_without_reasoning(*, frame_paths, prompt):
            def ask():
                return self.client.caption_images(
                    disable_reasoning=True, frame_paths=frame_paths, prompt=prompt)

            if prepared.artifact_dir is None or not frame_paths:
                return ask()
            identity = self._discovery_reviewer_identity()
            if identity is None or not all(path.is_file() for path in frame_paths):
                return ask()
            return _discovery_answer(prepared.artifact_dir, identity, frame_paths, prompt,
                                     self.settings.llama_cpp_n_predict, ask)

        return score_prepared_vision_review(
            prepared=prepared,
            settings=settings,
            caption_images=caption_images_without_reasoning,
            stop_event=stop_event,
        )


class PreparedVisionReviewCancelled(RuntimeError):
    """An in-flight candidate stopped after another candidate satisfied the wave."""


def source_review_needs_contradiction_check(
    payload: Any, pose_motion_evidence: dict[str, Any] | None,
) -> bool:
    """Request one independent review, never substitute pose evidence for approval."""
    if not isinstance(payload, dict) or not isinstance(pose_motion_evidence, dict):
        return False
    if not pose_motion_evidence.get("strongMotion"):
        return False
    score, _reasons = score_candidate_vision_payload(payload)
    if score > 0.0:
        return False
    return any(payload.get(key) is False for key in (
        "correct_exercise", "complete_repetition_visible", "primary_effort_phase_visible",
        "movement_action_path_visible", "continuous_motion",
    ))


def score_prepared_vision_review(
    *,
    prepared: PreparedVisionReview,
    settings: YouTubeRankingSettings,
    caption_images: Callable[..., str],
    stop_event: threading.Event | None = None,
) -> VisionRankResult:
    from exercise_motion_pkg.segment_detection import extract_json_object

    review_started = time.monotonic()
    chunk_scores: list[float] = []
    chunk_results: list[tuple[float, list[str], dict[str, Any], int]] = []
    reviewed_chunks: list[dict[str, Any]] = []
    invalid_json_count = 0
    failed_count = 0
    render_elapsed_total = 0.0
    vlm_elapsed_total = 0.0
    chunk_indexes = planned_adaptive_chunk_indexes(prepared, settings)
    early_stop_reason: str | None = None
    contradiction_review_used = False
    for review_order, chunk_index in enumerate(chunk_indexes):
        if stop_event is not None and stop_event.is_set():
            raise PreparedVisionReviewCancelled
        chunk_paths, render_elapsed = get_prepared_chunk_paths(prepared, chunk_index, settings)
        render_elapsed_total += render_elapsed
        if not chunk_paths:
            continue
        chunk_start, chunk_end = (
            prepared.chunk_windows[chunk_index]
            if chunk_index < len(prepared.chunk_windows)
            else (0.0, 0.0)
        )
        window_source = (
            prepared.review_windows[chunk_index].source
            if chunk_index < len(prepared.review_windows)
            else "pre_rendered"
        )
        full_timeline_note = (
            "The full candidate timeline is being reviewed chunk by chunk; this is one chunk from that full scan. "
            if resolved_vision_chunk_review_limit(settings) is None
            else ""
        )
        chunk_prompt = (
            f"{prepared.prompt}\n"
            f"These contact-sheet images are from chunk {chunk_index + 1} of {prepared.chunk_count} "
            f"covering {chunk_start:.3f}s to {chunk_end:.3f}s in the preview video. "
            f"{full_timeline_note}"
            "Treat multiple attached contact sheets as consecutive context segments from the same chunk. "
            "Score only this chunk as evidence that the source video contains a usable target-exercise segment. "
            "The final single-rep trim will be found later by detect_exercise_segment."
        )
        pose_motion_evidence = source_review_pose_motion_evidence(
            prepared.candidate,
            start_seconds=chunk_start,
            end_seconds=chunk_end,
        )
        temporal_change = source_review_temporal_change_metrics(
            chunk_paths,
            pose_motion_evidence=pose_motion_evidence,
        )
        if bool(temporal_change.get("nearIdenticalFrames")):
            reasons = [
                "near_duplicate_source_frames",
                "deterministic_temporal_change_gate_failed",
            ]
            payload = static_source_chunk_vision_payload(temporal_change)
            debug_artifacts = write_prepared_vision_chunk_debug(
                prepared,
                chunk_index=chunk_index,
                chunk_start=chunk_start,
                chunk_end=chunk_end,
                window_source=window_source,
                frame_paths=chunk_paths,
                prompt=chunk_prompt,
                parsed_payload=payload,
                score=0.0,
                reasons=reasons,
                error={
                    "type": "near_duplicate_source_frames",
                    "message": "The sampled source frames contain no meaningful temporal visual change.",
                    "temporalChangeMetrics": temporal_change,
                },
            )
            chunk_scores.append(0.0)
            chunk_results.append((0.0, reasons, payload, chunk_index))
            reviewed_chunks.append(
                build_reviewed_chunk_timing(
                    chunk_index=chunk_index,
                    chunk_start=chunk_start,
                    chunk_end=chunk_end,
                    window_source=window_source,
                    render_elapsed=render_elapsed,
                    vlm_elapsed=0.0,
                    score=0.0,
                    valid=False,
                    failure="near_duplicate_source_frames",
                    debug_artifacts=debug_artifacts,
                    temporal_change_metrics=temporal_change,
                )
            )
            # A cheap frozen-frame diagnostic must not consume the candidate's
            # useful review budget. Try the next motion-ranked window.
            if review_order >= len(chunk_indexes) - 1:
                early_stop_reason = "all_planned_chunks_near_duplicate"
            continue
        # Temporal checks need the original exposures; the model prompt instead
        # describes the labeled contact sheets produced by this same render.
        chunk_paths = source_review_images(chunk_paths)
        vlm_started = time.monotonic()
        contradiction_review = None
        json_repair_attempted = False
        prior_invalid_json_response = None
        try:
            raw = caption_images(frame_paths=chunk_paths, prompt=chunk_prompt)
            initial_payload = extract_json_object(raw)
            if not isinstance(initial_payload, dict):
                json_repair_attempted = True
                prior_invalid_json_response = raw
                raw = caption_images(
                    frame_paths=chunk_paths,
                    prompt=(
                        chunk_prompt
                        + "\nYour previous response did not follow this task's required JSON schema. "
                        "Reinspect the same attached frames and answer source suitability only. "
                        "Return exactly one JSON object using the keys and value types specified above. "
                        "Do not summarize or reproduce the exercise contract or its generated guidance. "
                        "Do not use markdown or prose outside the JSON object."
                    ),
                )
                initial_payload = extract_json_object(raw)
            if not contradiction_review_used and source_review_needs_contradiction_check(initial_payload, pose_motion_evidence):
                contradiction_review_used = True
                initial_raw = raw
                raw = caption_images(
                    frame_paths=chunk_paths,
                    prompt=chunk_prompt + "\nIndependent evidence check: inspect ALL attached sheets in chronological order, including frames after any title overlay. Identify the implement and compare limb positions across the full sequence before deciding whether the subject is idle or whether a lifting phase is absent. A pose detector found articulated movement; this does NOT prove exercise identity, completeness, or suitability. Apply the original requirements and return the same JSON schema. Do not assume approval.",
                )
                second_payload = extract_json_object(raw)
                contradiction_review = {"attemptCount": 1, "initialResponse": initial_raw, "reviewResponse": raw,
                                        "validResponse": isinstance(second_payload, dict)}
                if not isinstance(second_payload, dict):
                    raw = initial_raw
        except Exception as exc:
            vlm_elapsed = time.monotonic() - vlm_started
            critical = wrap_vlm_infrastructure_error(
                exc,
                interaction="source_video_suitability_chunk_review",
                timeout_seconds=settings.llama_cpp_request_timeout_seconds,
            )
            if critical is not None:
                critical.add_details(
                    stage="source_video_suitability_chunk_review",
                    videoId=prepared.candidate.video_id,
                    title=prepared.candidate.title,
                    chunkIndex=chunk_index,
                    chunkStartSeconds=chunk_start,
                    chunkEndSeconds=chunk_end,
                    windowSource=window_source,
                    framePaths=[str(path) for path in chunk_paths],
                    frameCount=len(chunk_paths),
                    promptChars=len(chunk_prompt),
                    elapsedSeconds=round(vlm_elapsed, 3),
                )
                write_prepared_vision_critical_vlm_error(
                    prepared,
                    critical,
                    context={
                        "stage": "source_video_suitability_chunk_review",
                        "videoId": prepared.candidate.video_id,
                        "title": prepared.candidate.title,
                        "chunkIndex": chunk_index,
                        "chunkStartSeconds": chunk_start,
                        "chunkEndSeconds": chunk_end,
                        "windowSource": window_source,
                        "framePaths": [str(path) for path in chunk_paths],
                        "frameCount": len(chunk_paths),
                        "promptChars": len(chunk_prompt),
                        "elapsedSeconds": round(vlm_elapsed, 3),
                    },
                )
                if critical is exc:
                    raise
                raise critical from exc
            vlm_elapsed_total += vlm_elapsed
            failed_count += 1
            debug_artifacts = write_prepared_vision_chunk_debug(
                prepared,
                chunk_index=chunk_index,
                chunk_start=chunk_start,
                chunk_end=chunk_end,
                window_source=window_source,
                frame_paths=chunk_paths,
                raw_response=raw if json_repair_attempted else None,
                prior_raw_response=prior_invalid_json_response,
                prompt=chunk_prompt,
                error={"type": type(exc).__name__, "message": str(exc)},
            )
            reviewed_chunks.append(
                build_reviewed_chunk_timing(
                    chunk_index=chunk_index,
                    chunk_start=chunk_start,
                    chunk_end=chunk_end,
                    window_source=window_source,
                    render_elapsed=render_elapsed,
                    vlm_elapsed=vlm_elapsed,
                    failure="vlm_exception",
                    debug_artifacts=debug_artifacts,
                )
            )
            if json_repair_attempted:
                reviewed_chunks[-1]["jsonRepairAttempted"] = True
                reviewed_chunks[-1]["jsonRepairSucceeded"] = False
            continue
        vlm_elapsed = time.monotonic() - vlm_started
        vlm_elapsed_total += vlm_elapsed
        payload = extract_json_object(raw)
        if not isinstance(payload, dict):
            invalid_json_count += 1
            debug_artifacts = write_prepared_vision_chunk_debug(
                prepared,
                chunk_index=chunk_index,
                chunk_start=chunk_start,
                chunk_end=chunk_end,
                window_source=window_source,
                frame_paths=chunk_paths,
                prompt=chunk_prompt,
                raw_response=raw,
                prior_raw_response=prior_invalid_json_response,
                error={"type": "invalid_json", "message": "VLM response did not contain a JSON object."},
            )
            reviewed_chunk = build_reviewed_chunk_timing(
                chunk_index=chunk_index,
                chunk_start=chunk_start,
                chunk_end=chunk_end,
                window_source=window_source,
                render_elapsed=render_elapsed,
                vlm_elapsed=vlm_elapsed,
                failure="invalid_json",
                debug_artifacts=debug_artifacts,
            )
            if json_repair_attempted:
                reviewed_chunk["jsonRepairAttempted"] = True
                reviewed_chunk["jsonRepairSucceeded"] = False
            reviewed_chunks.append(reviewed_chunk)
            continue
        score, reasons = score_candidate_vision_payload(payload)
        if contradiction_review is not None:
            payload["contradictionReview"] = contradiction_review
        debug_artifacts = write_prepared_vision_chunk_debug(
            prepared,
            chunk_index=chunk_index,
            chunk_start=chunk_start,
            chunk_end=chunk_end,
            window_source=window_source,
            frame_paths=chunk_paths,
            prompt=chunk_prompt,
            raw_response=raw,
            prior_raw_response=prior_invalid_json_response,
            parsed_payload=payload,
            score=score,
            reasons=reasons,
        )
        chunk_scores.append(score)
        chunk_results.append((score, reasons, payload, chunk_index))
        reviewed_chunk = build_reviewed_chunk_timing(
            chunk_index=chunk_index,
            chunk_start=chunk_start,
            chunk_end=chunk_end,
            window_source=window_source,
            render_elapsed=render_elapsed,
            vlm_elapsed=vlm_elapsed,
            score=score,
            valid=score >= 0.50,
            debug_artifacts=debug_artifacts,
        )
        if json_repair_attempted:
            reviewed_chunk["jsonRepairAttempted"] = True
            reviewed_chunk["jsonRepairSucceeded"] = True
        reviewed_chunks.append(reviewed_chunk)
        early_stop_reason = adaptive_review_stop_reason(
            chunk_scores=chunk_scores,
            chunk_results=chunk_results,
            review_order=review_order,
            settings=settings,
            is_final_planned_chunk=review_order >= len(chunk_indexes) - 1,
        )
        if early_stop_reason is not None:
            break

    if not chunk_results:
        reasons = ["vision_review_failed"]
        if invalid_json_count:
            reasons.append("vision_invalid_json")
        payload = build_failed_vision_payload(
            prepared=prepared,
            settings=settings,
            reviewed_chunks=reviewed_chunks,
            failed_count=failed_count,
            invalid_json_count=invalid_json_count,
            render_elapsed_total=render_elapsed_total,
            vlm_elapsed_total=vlm_elapsed_total,
            review_elapsed=time.monotonic() - review_started,
            early_stop_reason=early_stop_reason or "no_valid_vlm_payload",
        )
        return 0.0, reasons, payload

    best_score, best_reasons, best_payload, best_chunk_index = max(chunk_results, key=lambda item: item[0])
    average_score = sum(chunk_scores) / len(chunk_scores)
    valid_chunk_count = sum(1 for score in chunk_scores if score >= 0.50)
    # A strong interval is an intentional terminal decision, so unreviewed
    # budget slots are not missing evidence. Otherwise retain the planned
    # denominator so an interrupted or exhausted review cannot overclaim
    # coverage from one isolated chunk.
    planned_chunk_count = (
        len(chunk_scores)
        if early_stop_reason == "strong_source_interval"
        else len(chunk_indexes) or prepared.chunk_count or len(chunk_scores)
    )
    valid_chunk_ratio_raw = valid_chunk_count / max(1, planned_chunk_count)
    final_score = clamp_score(
        (best_score * 0.88) + (average_score * 0.07) + (valid_chunk_ratio_raw * 0.05)
    )
    final_score, evidence_reasons = apply_chunk_evidence_caps(
        final_score,
        scored_chunk_count=len(chunk_scores),
        valid_chunk_count=valid_chunk_count,
        valid_chunk_ratio=valid_chunk_ratio_raw,
        best_chunk_score=best_score,
        candidate_duration_seconds=prepared.candidate.duration_seconds,
        full_timeline_review=resolved_vision_chunk_review_limit(settings) is None,
    )
    valid_chunk_ratio_payload = valid_chunk_ratio_raw
    if (
        valid_chunk_count == 1
        and best_score >= 0.80
        and not evidence_reasons
    ):
        # When our evidence-capping logic decides that a single strong chunk is
        # sufficient, we report ratio=1.0 to reflect that decision in the
        # selection payload.
        valid_chunk_ratio_payload = 1.0
    compact_payload = dict(best_payload)
    compact_payload["sourceRejectionReviewPolicyVersion"] = 1
    compact_payload["staticHoldReviewPolicyVersion"] = 1
    if prepared.exercise_motion_contract is not None:
        compact_payload["exerciseMotionContract"] = prepared.exercise_motion_contract
    best_chunk_start, best_chunk_end = (
        prepared.chunk_windows[best_chunk_index]
        if best_chunk_index < len(prepared.chunk_windows)
        else (None, None)
    )
    compact_payload["selectionRole"] = "source_video_suitability_only"
    compact_payload["sampledFrameCount"] = len(prepared.frame_paths)
    compact_payload["sampledChunkCount"] = prepared.chunk_count
    compact_payload["scoredChunkCount"] = len(chunk_scores)
    compact_payload["validChunkCount"] = valid_chunk_count
    compact_payload["validChunkRatio"] = valid_chunk_ratio_payload
    compact_payload["bestChunkIndex"] = best_chunk_index
    compact_payload["bestChunkStartSeconds"] = best_chunk_start
    compact_payload["bestChunkEndSeconds"] = best_chunk_end
    compact_payload["bestChunkScore"] = best_score
    compact_payload["bestChunkSource"] = "chunked_source_video_review"
    compact_payload["averageChunkScore"] = average_score
    compact_payload["chunkEvidenceCapApplied"] = final_score < clamp_score(
        (best_score * 0.88) + (average_score * 0.07) + (valid_chunk_ratio_raw * 0.05)
    )
    compact_payload["failedChunkCount"] = failed_count
    compact_payload["invalidJsonChunkCount"] = invalid_json_count
    compact_payload.update(
        build_vision_timing_payload(
            prepared=prepared,
            settings=settings,
            reviewed_chunks=reviewed_chunks,
            render_elapsed_total=render_elapsed_total,
            vlm_elapsed_total=vlm_elapsed_total,
            review_elapsed=time.monotonic() - review_started,
            early_stop_reason=early_stop_reason
            or (
                "full_timeline_review_complete"
                if resolved_vision_chunk_review_limit(settings) is None
                else "max_budget_reached"
            ),
        )
    )
    return final_score, dedupe_reasons(best_reasons + evidence_reasons + ["chunked_source_video_review"]), compact_payload


def source_review_images(frames: list[Path]) -> list[Path]:
    from exercise_motion_pkg.segment_detection import source_review_images as resolve_images
    return resolve_images(frames)


def source_review_temporal_frame_paths(frame_paths: list[Path]) -> list[Path]:
    """Resolve the unlabeled frames behind source-review contact sheets."""
    resolved: list[Path] = []
    seen: set[Path] = set()
    for path in frame_paths:
        candidates = (
            sorted(path.parent.glob("frame_*.jpg"))
            if path.stem.startswith("contact_sheet")
            else [path]
        )
        for candidate in candidates:
            normalized = candidate.resolve()
            if normalized in seen:
                continue
            seen.add(normalized)
            resolved.append(candidate)
    return resolved


def source_review_pose_motion_evidence(
    candidate: YouTubeCandidate,
    *,
    start_seconds: float,
    end_seconds: float,
) -> dict[str, Any] | None:
    """Return trusted person-track motion evidence for one review window."""
    payload = candidate.vision_payload if isinstance(candidate.vision_payload, dict) else {}
    pose_payload = payload.get("posePrefilter") if isinstance(payload, dict) else None
    if not isinstance(pose_payload, dict) or not bool(pose_payload.get("passed")):
        return None

    best_chunk: dict[str, Any] | None = None
    best_overlap = 0.0
    for item in pose_payload.get("validChunks") or []:
        if not isinstance(item, dict):
            continue
        item_start = coerce_float(item.get("startSeconds"))
        item_end = coerce_float(item.get("endSeconds"))
        if item_start is None or item_end is None or item_end <= item_start:
            continue
        overlap = max(0.0, min(end_seconds, item_end) - max(start_seconds, item_start))
        if overlap > best_overlap:
            best_chunk = item
            best_overlap = overlap
    if best_chunk is None or best_overlap <= 0.0:
        return None

    observability = best_chunk.get("targetMotionObservability")
    source_integrity = best_chunk.get("sourceWindowIntegrity")
    if not isinstance(observability, dict) or not isinstance(source_integrity, dict):
        return None
    motion_range = coerce_float(observability.get("targetMotionRangeRatio"))
    min_motion_range = coerce_float(observability.get("minTargetMotionRangeRatio"))
    strong_motion = (
        motion_range is not None
        and min_motion_range is not None
        and bool(observability.get("passed"))
        and bool(source_integrity.get("passed"))
        and motion_range >= max(0.02, min_motion_range * 2.0)
    )

    pose_samples = []
    for sample in pose_payload.get("dominantPoseSamples") or []:
        if not isinstance(sample, dict):
            continue
        timestamp = coerce_float(sample.get("timeSeconds"))
        bbox = sample.get("bbox")
        if timestamp is None or timestamp < start_seconds or timestamp > end_seconds:
            continue
        if not isinstance(bbox, list) or len(bbox) != 4:
            continue
        coordinates = [coerce_float(value) for value in bbox]
        if any(value is None for value in coordinates):
            continue
        pose_samples.append([float(value) for value in coordinates if value is not None])

    normalized_roi: list[float] | None = None
    if len(pose_samples) >= 3:
        x1 = min(bbox[0] for bbox in pose_samples)
        y1 = min(bbox[1] for bbox in pose_samples)
        x2 = max(bbox[2] for bbox in pose_samples)
        y2 = max(bbox[3] for bbox in pose_samples)
        padding_x = max(0.02, (x2 - x1) * 0.12)
        padding_y = max(0.02, (y2 - y1) * 0.12)
        normalized_roi = [
            max(0.0, x1 - padding_x),
            max(0.0, y1 - padding_y),
            min(1.0, x2 + padding_x),
            min(1.0, y2 + padding_y),
        ]

    return {
        "available": True,
        "strongMotion": strong_motion,
        "targetMotionRangeRatio": motion_range,
        "minTargetMotionRangeRatio": min_motion_range,
        "sourceWindowIntegrityPassed": bool(source_integrity.get("passed")),
        "sampleCount": len(pose_samples),
        "normalizedPersonRoi": normalized_roi,
    }


def source_review_temporal_change_metrics(
    frame_paths: list[Path],
    *,
    pose_motion_evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Conservatively reject only frozen or nearly frozen sampled sequences."""
    resolved_paths = source_review_temporal_frame_paths(frame_paths)
    try:
        import cv2
        import numpy as np
    except ImportError:
        return {
            "available": False,
            "nearIdenticalFrames": False,
            "reason": "temporal_change_dependencies_missing",
            "frameCount": 0,
        }

    frames: list[Any] = []
    roi_frames: list[Any] = []
    normalized_roi = (
        pose_motion_evidence.get("normalizedPersonRoi")
        if isinstance(pose_motion_evidence, dict)
        else None
    )
    for path in resolved_paths:
        frame = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
        if frame is None:
            continue
        resized = cv2.resize(
            frame,
            (SOURCE_REVIEW_TEMPORAL_ANALYSIS_WIDTH, SOURCE_REVIEW_TEMPORAL_ANALYSIS_HEIGHT),
            interpolation=cv2.INTER_AREA,
        )
        frames.append(resized.astype(np.float32))
        if isinstance(normalized_roi, list) and len(normalized_roi) == 4:
            height, width = frame.shape[:2]
            x1 = max(0, min(width - 1, round(float(normalized_roi[0]) * width)))
            y1 = max(0, min(height - 1, round(float(normalized_roi[1]) * height)))
            x2 = max(x1 + 1, min(width, round(float(normalized_roi[2]) * width)))
            y2 = max(y1 + 1, min(height, round(float(normalized_roi[3]) * height)))
            crop = frame[y1:y2, x1:x2]
            if crop.size:
                roi_frames.append(
                    cv2.resize(
                        crop,
                        (SOURCE_REVIEW_TEMPORAL_ANALYSIS_WIDTH, SOURCE_REVIEW_TEMPORAL_ANALYSIS_HEIGHT),
                        interpolation=cv2.INTER_AREA,
                    ).astype(np.float32)
                )
    if len(frames) < 3:
        return {
            "available": False,
            "nearIdenticalFrames": False,
            "reason": "insufficient_decodable_frames",
            "frameCount": len(frames),
        }

    def summarize_temporal_change(samples: list[Any]) -> dict[str, float]:
        adjacent_deltas = [
            float(np.mean(np.abs(current - previous)) / 255.0)
            for previous, current in zip(samples, samples[1:])
        ]
        first_frame_deltas = [
            float(np.mean(np.abs(frame - samples[0])) / 255.0)
            for frame in samples[1:]
        ]
        return {
            "meanAdjacentDelta": float(np.mean(adjacent_deltas)),
            "medianAdjacentDelta": float(np.median(adjacent_deltas)),
            "maxAdjacentDelta": max(adjacent_deltas, default=0.0),
            "nearDuplicatePairRatio": sum(
                delta <= SOURCE_REVIEW_NEAR_DUPLICATE_FRAME_DELTA for delta in adjacent_deltas
            )
            / len(adjacent_deltas),
            "maxTemporalRangeFromFirst": max(first_frame_deltas, default=0.0),
        }

    global_change = summarize_temporal_change(frames)
    roi_change = summarize_temporal_change(roi_frames) if len(roi_frames) == len(frames) else None

    def is_near_identical(change: dict[str, float]) -> bool:
        return (
            change["nearDuplicatePairRatio"] >= SOURCE_REVIEW_NEAR_DUPLICATE_PAIR_RATIO
            and change["maxTemporalRangeFromFirst"] <= SOURCE_REVIEW_MAX_STATIC_TEMPORAL_RANGE
        )

    global_near_identical = is_near_identical(global_change)
    roi_near_identical = is_near_identical(roi_change) if roi_change is not None else None
    strong_pose_motion = bool(
        isinstance(pose_motion_evidence, dict) and pose_motion_evidence.get("strongMotion")
    )
    # A whole-frame average can hide a small moving subject in a large background.
    # Without a person region, reject only pixel-level stability, not low average motion.
    pixel_stable = all(
        float(np.max(np.abs(frame - frames[0]))) <= SOURCE_REVIEW_COMPRESSION_NOISE_PIXEL_DELTA
        for frame in frames[1:]
    )
    near_identical = bool(
        global_near_identical
        and (roi_near_identical if roi_near_identical is not None else pixel_stable)
        and not strong_pose_motion
    )
    return {
        "available": True,
        "nearIdenticalFrames": near_identical,
        "reason": (
            "near_identical_sampled_frames" if near_identical else
            "insufficient_person_motion_evidence" if global_near_identical and roi_change is None and not strong_pose_motion else
            "meaningful_temporal_change_detected"
        ),
        "frameCount": len(frames),
        **global_change,
        "globalNearIdenticalFrames": global_near_identical,
        "personRoiTemporalChange": roi_change,
        "personRoiNearIdenticalFrames": roi_near_identical if roi_change is not None else None,
        "poseMotionEvidence": pose_motion_evidence,
        "nearDuplicateFrameDeltaThreshold": SOURCE_REVIEW_NEAR_DUPLICATE_FRAME_DELTA,
        "nearDuplicatePairRatioThreshold": SOURCE_REVIEW_NEAR_DUPLICATE_PAIR_RATIO,
        "maxStaticTemporalRangeThreshold": SOURCE_REVIEW_MAX_STATIC_TEMPORAL_RANGE,
    }


def static_source_chunk_vision_payload(temporal_change: dict[str, Any]) -> dict[str, Any]:
    return {
        "correct_exercise": False,
        "usable_for_motion_extraction": False,
        "complete_repetition_visible": False,
        "target_identity_match": False,
        "target_match": 0.0,
        "complete_movement": 0.0,
        "execution_quality": 0.0,
        "source_score": 0.0,
        "blocking_issues": ["static_or_near_duplicate_frames"],
        "confidence": 1.0,
        "reason": "The sampled frames are identical or nearly identical and cannot contain a visible movement.",
        "deterministicTemporalChange": temporal_change,
    }


def planned_adaptive_chunk_indexes(
    prepared: PreparedVisionReview,
    settings: YouTubeRankingSettings,
) -> list[int]:
    chunk_count = prepared.chunk_count or len(prepared.frame_path_chunks)
    if chunk_count <= 0:
        return []
    review_limit = resolved_vision_chunk_review_limit(settings)
    ordered = prioritized_review_chunk_indexes(prepared, chunk_count)
    if review_limit is None:
        return ordered
    if not settings.vision_adaptive_chunk_review:
        return ordered[: max(1, min(review_limit, chunk_count))]
    # The configured cap controls expensive initial VLM review. Keep fallback
    # windows available so deterministic rejects cannot hide a valid interval.
    hard_limit = min(
        chunk_count,
        max(1, review_limit) + max(0, settings.vision_expand_chunks_per_candidate),
    )
    initial_budget = max(1, min(settings.vision_initial_chunks_per_candidate, hard_limit))
    expansion_budget = max(0, settings.vision_expand_chunks_per_candidate)
    budget = min(hard_limit, initial_budget + expansion_budget)
    return ordered[:budget]


def prioritized_review_chunk_indexes(prepared: PreparedVisionReview, chunk_count: int) -> list[int]:
    pose_indexes = [
        index
        for index, window in enumerate(prepared.review_windows)
        if window.source == "pose_prefilter"
    ]
    motion_indexes = [
        index
        for index, window in enumerate(prepared.review_windows)
        if window.source == "motion_interval"
    ]
    coverage_indexes = [
        index
        for index, window in enumerate(prepared.review_windows)
        if window.source not in {"pose_prefilter", "motion_interval"}
    ]
    ordered: list[int] = []
    for index in [
        *pose_indexes,
        *motion_indexes[:1],
        *coverage_indexes[:1],
        *motion_indexes[1:],
        *coverage_indexes[1:],
    ]:
        if index not in ordered and index < chunk_count:
            ordered.append(index)
    for index in range(chunk_count):
        if index not in ordered:
            ordered.append(index)
    return ordered


def _discovery_frames(render, extract, *, claim=stage_claim):
    """Reuse only a complete, byte-verified set of exposures and its evidence."""
    from exercise_motion_pkg.ffmpeg_utils import resolve_ffmpeg_path
    from exercise_motion_pkg.stage_cache import cache_key, load_stage, save_stage

    binary = resolve_ffmpeg_path()
    if not binary or not Path(binary).is_file() or not render["video_path"].is_file():
        return extract(**render)
    import cv2
    from exercise_motion_pkg.source_pose_metrics import vlm_model_file_identity

    # Do not let a different plan overwrite files being scored by another turn.
    key = cache_key(
        {**render, "window": vars(render["window"]), "opencv": cv2.__version__,
         "ffmpeg": vlm_model_file_identity(Path(binary)), "policy": 1},
        [render["video_path"], Path(__file__).resolve().parents[1] / "segment_detection.py"],
    )
    directory = render["output_dir"] / key[:24]
    count = render["frames_per_window"]
    frames = [directory / f"frame_{i+1:02d}.jpg" for i in range(count)]
    per_sheet = max(1, render["contact_sheet_frames_per_sheet"])
    sheets = [directory / f"contact_sheet_{i+1:02d}.jpg"
              for i in range((count + per_sheet - 1) // per_sheet)]
    outputs = [*frames, *sheets, directory / "contact_sheet_evidence.json"]
    checkpoint = directory / "render.json"
    with claim(directory, "render"):
        cached = load_stage(checkpoint, key)
        if cached and cached.get("paths") == [str(path) for path in outputs]:
            return frames
        paths = extract(**{**render, "output_dir": directory})
        if paths == frames and all(path.is_file() for path in outputs):
            save_stage(checkpoint, key, {"paths": [str(path) for path in outputs]}, outputs)
        return paths


def get_prepared_chunk_paths(
    prepared: PreparedVisionReview,
    chunk_index: int,
    settings: YouTubeRankingSettings,
) -> tuple[list[Path], float]:
    if chunk_index in prepared.rendered_chunk_cache:
        return prepared.rendered_chunk_cache[chunk_index][0], 0.0
    if chunk_index < len(prepared.frame_path_chunks) and prepared.frame_path_chunks[chunk_index]:
        paths = prepared.frame_path_chunks[chunk_index]
        prepared.rendered_chunk_cache[chunk_index] = (paths, 0.0)
        return paths, 0.0
    if prepared.video_path is None or chunk_index >= len(prepared.review_windows):
        return [], 0.0
    from exercise_motion_pkg.segment_detection import DetectionWindow, extract_window_frames

    window = prepared.review_windows[chunk_index]
    started = time.monotonic()
    render = dict(
        video_path=prepared.video_path,
        window=DetectionWindow(
            index=window.index,
            start_seconds=window.start_seconds,
            end_seconds=window.end_seconds,
        ),
        frames_per_window=max(1, prepared.frames_per_chunk or settings.vision_frames_per_candidate or 1),
        max_frame_width=640,
        contact_sheet_enabled=True,
        contact_sheet_columns=settings.vision_contact_sheet_columns,
        contact_sheet_tile_width=settings.vision_contact_sheet_tile_width,
        contact_sheet_frames_per_sheet=settings.vision_contact_sheet_frames_per_sheet,
        contact_sheet_jpeg_quality=settings.vision_contact_sheet_jpeg_quality,
        contact_sheet_sequence_labels=True,
        output_dir=(prepared.artifact_dir or Path(prepared.temp_dir.name)) / "frames" / f"chunk_{chunk_index:04d}",
    )
    if prepared.artifact_dir is None:
        frame_samples = extract_window_frames(**render)
    else:
        frame_samples = _discovery_frames(render, extract_window_frames)
    elapsed = time.monotonic() - started
    paths = [sample.path if hasattr(sample, "path") else sample for sample in frame_samples]
    prepared.rendered_chunk_cache[chunk_index] = (paths, elapsed)
    if chunk_index >= len(prepared.frame_path_chunks):
        prepared.frame_path_chunks.extend([[] for _ in range(chunk_index - len(prepared.frame_path_chunks) + 1)])
    prepared.frame_path_chunks[chunk_index] = paths
    prepared.frame_paths.extend(paths)
    return paths, elapsed


def write_prepared_vision_chunk_debug(
    prepared: PreparedVisionReview,
    *,
    chunk_index: int,
    chunk_start: float,
    chunk_end: float,
    window_source: str,
    frame_paths: list[Path],
    prompt: str,
    raw_response: str | None = None,
    prior_raw_response: str | None = None,
    parsed_payload: dict[str, Any] | None = None,
    score: float | None = None,
    reasons: list[str] | None = None,
    error: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    if prepared.artifact_dir is None:
        return None
    chunk_dir = prepared.artifact_dir / "chunks" / f"chunk_{chunk_index:04d}"
    try:
        chunk_dir.mkdir(parents=True, exist_ok=True)
        prompt_path = chunk_dir / "prompt.txt"
        prompt_path.write_text(prompt, encoding="utf-8")
        raw_response_path: Path | None = None
        prior_raw_response_path: Path | None = None
        parsed_payload_path: Path | None = None
        if raw_response is not None:
            raw_response_path = chunk_dir / "raw_response.txt"
            raw_response_path.write_text(raw_response, encoding="utf-8")
        if prior_raw_response is not None:
            prior_raw_response_path = chunk_dir / "prior_raw_response.txt"
            prior_raw_response_path.write_text(prior_raw_response, encoding="utf-8")
        if parsed_payload is not None:
            parsed_payload_path = chunk_dir / "parsed_payload.json"
            parsed_payload_path.write_text(json.dumps(parsed_payload, indent=2), encoding="utf-8")
        debug_path = chunk_dir / "review_debug.json"
        debug_payload: dict[str, Any] = {
            "schemaVersion": 1,
            "videoId": prepared.candidate.video_id,
            "title": prepared.candidate.title,
            "url": prepared.candidate.url,
            "chunkIndex": chunk_index,
            "startSeconds": round(chunk_start, 3),
            "endSeconds": round(chunk_end, 3),
            "windowSource": window_source,
            "framePaths": [str(path) for path in frame_paths],
            "promptPath": str(prompt_path),
            "promptChars": len(prompt),
            "rawResponsePath": str(raw_response_path) if raw_response_path is not None else None,
            "rawResponseChars": len(raw_response) if raw_response is not None else 0,
            "priorRawResponsePath": (
                str(prior_raw_response_path) if prior_raw_response_path is not None else None
            ),
            "priorRawResponseChars": (
                len(prior_raw_response) if prior_raw_response is not None else 0
            ),
            "parsedPayloadPath": str(parsed_payload_path) if parsed_payload_path is not None else None,
            "score": score,
            "reasons": reasons or [],
            "error": error,
        }
        debug_path.write_text(json.dumps(debug_payload, indent=2), encoding="utf-8")
        return {
            "artifactDir": str(chunk_dir),
            "promptPath": str(prompt_path),
            "rawResponsePath": str(raw_response_path) if raw_response_path is not None else None,
            "priorRawResponsePath": (
                str(prior_raw_response_path)
                if prior_raw_response_path is not None
                else None
            ),
            "parsedPayloadPath": str(parsed_payload_path) if parsed_payload_path is not None else None,
            "debugPath": str(debug_path),
        }
    except Exception as exc:
        return {
            "artifactDir": str(chunk_dir),
            "debugWriteError": f"{type(exc).__name__}: {exc}",
        }


def adaptive_review_stop_reason(
    *,
    chunk_scores: list[float],
    chunk_results: list[tuple[float, list[str], dict[str, Any], int]],
    review_order: int,
    settings: YouTubeRankingSettings,
    is_final_planned_chunk: bool = False,
) -> str | None:
    if not settings.vision_adaptive_chunk_review:
        return None
    review_limit = resolved_vision_chunk_review_limit(settings)
    planned_budget = review_order + 1 if is_final_planned_chunk else None
    initial_budget = max(1, settings.vision_initial_chunks_per_candidate)
    if review_limit is not None:
        initial_budget = min(initial_budget, max(1, review_limit))
    if planned_budget is not None:
        initial_budget = min(initial_budget, planned_budget)
    if (
        review_limit is not None
        and is_final_planned_chunk
        and len(chunk_scores) >= initial_budget
        and max(chunk_scores, default=0.0) < 0.50
    ):
        return "all_diagnostic_chunks_bad"
    best_score, best_reasons, _, _ = max(chunk_results, key=lambda item: item[0])
    valid_chunk_ratio = sum(1 for score in chunk_scores if score >= 0.50) / max(1, len(chunk_scores))
    if (
        (review_limit is not None or not is_final_planned_chunk)
        and (review_limit is not None or len(chunk_scores) >= initial_budget)
        and valid_chunk_ratio >= 0.50
        and best_score >= settings.vision_early_stop_score
        and VISION_HARD_GATE_REASONS.issubset(set(best_reasons))
    ):
        return "strong_source_interval"
    return None


def build_reviewed_chunk_timing(
    *,
    chunk_index: int,
    chunk_start: float,
    chunk_end: float,
    window_source: str,
    render_elapsed: float,
    vlm_elapsed: float,
    score: float | None = None,
    valid: bool | None = None,
    failure: str | None = None,
    debug_artifacts: dict[str, Any] | None = None,
    temporal_change_metrics: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "chunkIndex": chunk_index,
        "startSeconds": round(chunk_start, 3),
        "endSeconds": round(chunk_end, 3),
        "windowSource": window_source,
        "renderElapsedSeconds": round_elapsed(render_elapsed),
        "vlmElapsedSeconds": round_elapsed(vlm_elapsed),
    }
    if score is not None:
        payload["score"] = round(score, 4)
    if valid is not None:
        payload["valid"] = valid
    if failure is not None:
        payload["failure"] = failure
    if debug_artifacts is not None:
        payload["debugArtifacts"] = debug_artifacts
    if temporal_change_metrics is not None:
        payload["temporalChangeMetrics"] = temporal_change_metrics
    return payload


def build_vision_timing_payload(
    *,
    prepared: PreparedVisionReview,
    settings: YouTubeRankingSettings,
    reviewed_chunks: list[dict[str, Any]],
    render_elapsed_total: float,
    vlm_elapsed_total: float,
    review_elapsed: float,
    early_stop_reason: str,
) -> dict[str, Any]:
    review_limit = resolved_vision_chunk_review_limit(settings)
    planned_chunk_budget = len(planned_adaptive_chunk_indexes(prepared, settings))
    payload: dict[str, Any] = {
        "previewPreparationElapsedSeconds": round_elapsed(prepared.preview_preparation_elapsed_seconds),
        "previewDownloadElapsedSeconds": round_elapsed(prepared.preview_download_elapsed_seconds),
        "motionScanElapsedSeconds": round_elapsed(prepared.motion_scan_elapsed_seconds),
        "windowPlanningElapsedSeconds": round_elapsed(prepared.window_planning_elapsed_seconds),
        "totalVisionReviewElapsedSeconds": round_elapsed(review_elapsed),
        "totalChunkRenderElapsedSeconds": round_elapsed(render_elapsed_total),
        "totalChunkVlmElapsedSeconds": round_elapsed(vlm_elapsed_total),
        "reviewedChunks": reviewed_chunks,
        "adaptiveReviewPolicy": {
            "enabled": settings.vision_adaptive_chunk_review and review_limit is not None,
            "configured": settings.vision_adaptive_chunk_review,
            "fullTimelineReview": review_limit is None,
            "initialChunkBudget": max(1, settings.vision_initial_chunks_per_candidate),
            "expansionChunkBudget": max(0, settings.vision_expand_chunks_per_candidate),
            "configuredChunkLimit": review_limit,
            "maxChunkBudget": planned_chunk_budget,
            "earlyStopReason": early_stop_reason,
            "reviewedChunkCount": len(reviewed_chunks),
            "plannedChunkCount": prepared.chunk_count,
        },
    }
    if prepared.artifact_dir is not None:
        payload["visionReviewArtifactDir"] = str(prepared.artifact_dir)
    return payload


def build_failed_vision_payload(
    *,
    prepared: PreparedVisionReview,
    settings: YouTubeRankingSettings,
    reviewed_chunks: list[dict[str, Any]],
    failed_count: int,
    invalid_json_count: int,
    render_elapsed_total: float,
    vlm_elapsed_total: float,
    review_elapsed: float,
    early_stop_reason: str,
) -> dict[str, Any]:
    payload = {
        "selectionRole": "source_video_suitability_only",
        "sampledFrameCount": len(prepared.frame_paths),
        "sampledChunkCount": prepared.chunk_count,
        "scoredChunkCount": 0,
        "validChunkCount": 0,
        "validChunkRatio": 0.0,
        "failedChunkCount": failed_count,
        "invalidJsonChunkCount": invalid_json_count,
    }
    if prepared.exercise_motion_contract is not None:
        payload["exerciseMotionContract"] = prepared.exercise_motion_contract
    payload.update(
        build_vision_timing_payload(
            prepared=prepared,
            settings=settings,
            reviewed_chunks=reviewed_chunks,
            render_elapsed_total=render_elapsed_total,
            vlm_elapsed_total=vlm_elapsed_total,
            review_elapsed=review_elapsed,
            early_stop_reason=early_stop_reason,
        )
    )
    return payload


def apply_chunk_evidence_caps(
    score: float,
    *,
    scored_chunk_count: int,
    valid_chunk_count: int,
    valid_chunk_ratio: float,
    best_chunk_score: float | None = None,
    candidate_duration_seconds: int | float | None = None,
    full_timeline_review: bool = False,
) -> tuple[float, list[str]]:
    if scored_chunk_count <= 0:
        return score, []
    if valid_chunk_count <= 0:
        return min(score, 0.34), ["no_valid_source_chunk_evidence"]
    if full_timeline_review and best_chunk_score is not None and best_chunk_score >= 0.70:
        return score, ["full_timeline_valid_source_chunk"]
    if valid_chunk_count < 2 or valid_chunk_ratio < 0.25:
        if single_strong_chunk_is_enough(
            best_chunk_score=best_chunk_score,
            candidate_duration_seconds=candidate_duration_seconds,
            valid_chunk_count=valid_chunk_count,
            valid_chunk_ratio=valid_chunk_ratio,
        ):
            return score, []
        return min(score, 0.34), ["low_source_evidence_coverage"]
    return score, []


def single_strong_chunk_is_enough(
    *,
    best_chunk_score: float | None,
    candidate_duration_seconds: int | float | None,
    valid_chunk_count: int,
    valid_chunk_ratio: float,
) -> bool:
    if valid_chunk_count != 1:
        return False
    if best_chunk_score is None or best_chunk_score < 0.80:
        return False
    # Source selection needs one complete extraction interval. Other sampled
    # windows being setup, instruction, or partial movement do not contradict
    # that interval; the downstream source-cut gate independently validates
    # its boundaries before RECONSTRUCTION.
    return True


def score_candidate_vision_payload(payload: dict[str, Any]) -> tuple[float, list[str]]:
    explicit_gate_values = {
        gate: parse_payload_bool(payload, gate)
        for gate in VISION_HARD_GATE_REASONS | VISION_DETERMINISTIC_SOURCE_GATES
    }
    start_posture_visible = explicit_gate_values.get("movement_start_posture_visible")
    primary_effort_phase_visible = explicit_gate_values.get("primary_effort_phase_visible")
    action_path_visible = explicit_gate_values.get("movement_action_path_visible")
    end_posture_visible = explicit_gate_values.get("movement_end_posture_visible")
    no_setup_or_talking_frames = explicit_gate_values.get("no_setup_or_talking_frames")
    target_identity_match = parse_payload_bool(payload, "target_identity_match")
    target_match = parse_score_value(
        payload.get("target_match"),
        default=1.0 if explicit_gate_values.get("correct_exercise") is True and target_identity_match is not False else 0.0,
    )
    complete_movement = parse_score_value(
        payload.get("complete_movement"),
        default=1.0 if explicit_gate_values.get("complete_repetition_visible") is True else 0.0,
    )
    capture_quality = parse_score_value(
        payload.get("capture_quality"),
        default=default_capture_quality_from_payload(payload, explicit_gate_values),
    )
    execution_quality = parse_score_value(
        payload.get("execution_quality"),
        default=default_execution_quality_from_payload(explicit_gate_values),
    )
    source_score = parse_score_value(
        payload.get("source_score"),
        default=1.0 if explicit_gate_values.get("usable_for_motion_extraction") is True else 0.0,
    )
    legacy_real_human_subject = parse_payload_bool(payload, "real_human_subject")
    subject_realism_score = parse_moving_subject_realism_score(payload)
    blocking_issues = parse_blocking_issues(payload.get("blocking_issues", payload.get("blocking_issue")))
    note_conflict_reasons = vision_payload_note_conflict_reasons(payload)
    semantic_blocking_issue_present = any(
        issue != "none" and issue in VISION_SEMANTIC_BLOCKING_ISSUES
        for issue in blocking_issues
    )
    confidence_score = parse_score_value(payload.get("confidence"), default=0.5)

    score = source_score
    reasons: list[str] = []
    for gate in VISION_HARD_GATE_REASONS:
        value = explicit_gate_values.get(gate)
        if value is True:
            reasons.append(gate)
        elif value is False:
            reasons.append(f"{gate}_failed")

    if legacy_real_human_subject is False:
        reasons.append("legacy_real_human_subject_false")
    if start_posture_visible is False:
        reasons.append("missing_movement_start_posture_penalty")
    if primary_effort_phase_visible is False:
        reasons.append("missing_primary_effort_phase_penalty")
    if action_path_visible is False:
        reasons.append("missing_movement_action_path_penalty")
    if end_posture_visible is False:
        reasons.append("missing_movement_end_posture_penalty")
    if no_setup_or_talking_frames is False:
        reasons.append("setup_or_talking_penalty")

    for issue in blocking_issues:
        if issue != "none" and issue in VISION_SEMANTIC_BLOCKING_ISSUES:
            reasons.append(f"{issue}_penalty")
        elif issue != "none":
            reasons.append(f"{issue}_ignored_by_vlm_score")
    reasons.extend(note_conflict_reasons)
    if target_identity_match is True:
        reasons.append("target_identity_match")
    elif target_identity_match is False:
        reasons.append("target_identity_mismatch_penalty")
        score = min(score, 0.20)
    if target_match >= 0.75:
        reasons.append("target_match")
        if explicit_gate_values.get("correct_exercise") is not False:
            reasons.append("correct_exercise")
    else:
        reasons.append("wrong_exercise_penalty")
    movement_phase_gates_pass = (
        start_posture_visible is True
        and primary_effort_phase_visible is True
        and action_path_visible is True
        and end_posture_visible is True
        and no_setup_or_talking_frames is True
        and explicit_gate_values.get("contract_start_state_match") is not False
        and explicit_gate_values.get("contract_end_state_match") is not False
        and explicit_gate_values.get("all_required_phases_visible") is not False
    )
    if complete_movement >= 0.75 and movement_phase_gates_pass:
        reasons.append("complete_movement")
        if explicit_gate_values.get("complete_repetition_visible") is not False:
            reasons.append("complete_repetition_visible")
    else:
        reasons.append("partial_movement_penalty")
    if capture_quality < 0.75:
        reasons.append("deterministic_capture_quality_ignored_by_vlm_score")
    if execution_quality >= 0.75:
        reasons.append("execution_quality")
        append_execution_gate_reasons(reasons, explicit_gate_values)
    else:
        reasons.append("bad_execution_quality_penalty")
    if subject_realism_score >= MIN_MOVING_SUBJECT_REALISM_SCORE:
        reasons.append("moving_subject_realism_score")
    else:
        reasons.append("low_subject_realism_penalty")
    if source_score >= 0.75:
        reasons.append("source_score")
        if explicit_gate_values.get("usable_for_motion_extraction") is not False:
            reasons.append("usable_for_motion_extraction")
    else:
        reasons.append("weak_source_score_penalty")

    minimum_gate_score = min(
        target_match,
        complete_movement,
        execution_quality,
        subject_realism_score,
    )
    valid_motion_scene = (
        minimum_gate_score >= 0.75
        and subject_realism_score >= MIN_MOVING_SUBJECT_REALISM_SCORE
        and start_posture_visible is True
        and primary_effort_phase_visible is True
        and action_path_visible is True
        and end_posture_visible is True
        and no_setup_or_talking_frames is True
        and explicit_gate_values.get("contract_start_state_match") is not False
        and explicit_gate_values.get("contract_end_state_match") is not False
        and explicit_gate_values.get("all_required_phases_visible") is not False
        and not semantic_blocking_issue_present
        and target_identity_match is not False
        and not note_conflict_reasons
    )
    if valid_motion_scene:
        reasons.append("valid_motion_scene")

    if minimum_gate_score < 0.65:
        score = min(score, 0.49)
    else:
        score = min(score, minimum_gate_score)
    score = apply_explicit_gate_caps(score, explicit_gate_values)
    score = apply_blocking_issue_caps(score, blocking_issues)
    if note_conflict_reasons:
        score = min(score, 0.49)
    score = min(score, subject_realism_score)
    if subject_realism_score < MIN_MOVING_SUBJECT_REALISM_SCORE:
        score = min(score, LOW_MOVING_SUBJECT_REALISM_SCORE_CAP)
        reasons.append("low_moving_subject_realism_source_cap")
    score *= confidence_score
    if not valid_motion_scene:
        score = min(score, 0.49)
    return clamp_score(score), dedupe_reasons(reasons)


def default_capture_quality_from_payload(
    payload: dict[str, Any],
    explicit_gate_values: dict[str, bool | None],
) -> float:
    relevant = [
        explicit_gate_values.get("athlete_fully_in_frame_throughout"),
        explicit_gate_values.get("static_camera_throughout"),
        explicit_gate_values.get("single_camera_angle"),
        explicit_gate_values.get("unobstructed_motion"),
        explicit_gate_values.get("key_joints_visible"),
        explicit_gate_values.get("large_body_visible"),
        explicit_gate_values.get("pose_friendly_camera_angle"),
        explicit_gate_values.get("body_joint_motion_visible"),
        explicit_gate_values.get("low_equipment_occlusion"),
        explicit_gate_values.get("critical_moving_joints_visible"),
        explicit_gate_values.get("low_critical_joint_occlusion"),
        explicit_gate_values.get("reconstruction_suitable"),
        explicit_gate_values.get("single_person_chunk"),
        parse_payload_bool(payload, "implement_path_visible"),
    ]
    known = [value for value in relevant if value is not None]
    if not known:
        return 1.0
    return sum(1 for value in known if value) / len(known)


def default_execution_quality_from_payload(explicit_gate_values: dict[str, bool | None]) -> float:
    relevant = [
        explicit_gate_values.get("normal_speed_execution"),
        explicit_gate_values.get("not_broken_into_steps"),
        explicit_gate_values.get("continuous_motion"),
        explicit_gate_values.get("no_step_breakdown"),
        explicit_gate_values.get("no_camera_cuts"),
        explicit_gate_values.get("exercise_only_chunk"),
        explicit_gate_values.get("movement_start_posture_visible"),
        explicit_gate_values.get("primary_effort_phase_visible"),
        explicit_gate_values.get("movement_action_path_visible"),
        explicit_gate_values.get("movement_end_posture_visible"),
        explicit_gate_values.get("no_setup_or_talking_frames"),
    ]
    known = [value for value in relevant if value is not None]
    if not known:
        return 0.0
    return sum(1 for value in known if value) / len(known)


def append_execution_gate_reasons(
    reasons: list[str],
    explicit_gate_values: dict[str, bool | None],
) -> None:
    for gate in (
        "exercise_only_chunk",
        "normal_speed_execution",
        "not_broken_into_steps",
        "continuous_motion",
        "movement_start_posture_visible",
        "primary_effort_phase_visible",
        "movement_action_path_visible",
        "movement_end_posture_visible",
        "no_setup_or_talking_frames",
        "no_step_breakdown",
    ):
        if explicit_gate_values.get(gate) is True:
            reasons.append(gate)


def apply_explicit_gate_caps(score: float, explicit_gate_values: dict[str, bool | None]) -> float:
    caps = {
        "correct_exercise": 0.20,
        "usable_for_motion_extraction": 0.49,
        "complete_repetition_visible": 0.49,
        "exercise_only_chunk": 0.49,
        "movement_start_posture_visible": 0.34,
        "primary_effort_phase_visible": 0.34,
        "movement_action_path_visible": 0.34,
        "movement_end_posture_visible": 0.34,
        "no_setup_or_talking_frames": 0.34,
        "contract_start_state_match": 0.34,
        "contract_end_state_match": 0.34,
        "all_required_phases_visible": 0.34,
        "normal_speed_execution": 0.49,
        "not_broken_into_steps": 0.49,
        "continuous_motion": 0.49,
        "no_step_breakdown": 0.49,
    }
    capped = score
    for gate, cap in caps.items():
        if explicit_gate_values.get(gate) is False:
            capped = min(capped, cap)
    return capped


def parse_payload_bool(payload: dict[str, Any], key: str) -> bool | None:
    if key in payload:
        return parse_optional_bool_value(payload.get(key))
    return None


def parse_score_value(value: Any, *, default: float) -> float:
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        score = float(value)
    elif isinstance(value, str):
        try:
            score = float(value.strip())
        except ValueError:
            return default
    else:
        return default
    if score > 1.0 and score <= 10.0:
        score /= 10.0
    return clamp_score(score)


def parse_moving_subject_realism_score(payload: dict[str, Any]) -> float:
    legacy_real_human_subject = parse_payload_bool(payload, "real_human_subject")
    return parse_score_value(
        payload.get(
            "moving_subject_realism_score",
            payload.get("subject_realism_score", payload.get("realism_score")),
        ),
        default=0.20 if legacy_real_human_subject is False else 1.0,
    )


def vision_payload_note_conflict_reasons(payload: dict[str, Any]) -> list[str]:
    note_parts = [
        str(payload.get(key) or "").strip().lower()
        for key in ("reason", "note", "summary")
        if str(payload.get(key) or "").strip()
    ]
    note = " ".join(note_parts)
    if not note:
        return []
    conflict_phrases = (
        "wrong exercise",
        "wrong variant",
        "different variant",
        "different variation",
        "not the target",
        "not a clean",
        "cannot verify",
        "can't verify",
        "not visible",
        "not clearly visible",
        "not clearly shown",
        "unclear",
        "ambiguous",
        "missing required",
        "lacks required",
        "lacks the required",
        "no external weight",
        "external weight is not visible",
        "load is not visible",
        "weight is not visible",
        "not visibly weighted",
        "bodyweight only",
    )
    if any(phrase in note for phrase in conflict_phrases):
        return ["vision_reason_contradicts_high_score"]
    return []


def parse_blocking_issues(value: Any) -> list[str]:
    allowed = {
        "none",
        "wrong_exercise",
        "wrong_variant",
        "partial_movement",
        "camera_motion",
        "cropped_body",
        "multiple_people",
        "obstruction",
        "small_body",
        "bad_pose_angle",
        "weak_body_joint_motion",
        "equipment_occlusion",
        "critical_joint_occlusion",
        "poor_reconstruction_suitability",
        "slow_instruction",
        "setup_or_talking",
        "unclear",
    }
    if isinstance(value, str):
        raw_items = [value]
    elif isinstance(value, list):
        raw_items = value
    else:
        return ["none"]
    issues: list[str] = []
    for item in raw_items:
        text = str(item).strip().lower()
        if text in allowed and text not in issues:
            issues.append(text)
    if not issues:
        return ["none"]
    if len(issues) > 1 and "none" in issues:
        issues.remove("none")
    return issues


def apply_blocking_issue_caps(score: float, blocking_issues: list[str]) -> float:
    caps = {
        "wrong_exercise": 0.20,
        "wrong_variant": 0.20,
        "partial_movement": 0.34,
        "slow_instruction": 0.49,
        "setup_or_talking": 0.34,
        "unclear": 0.49,
    }
    capped = score
    for issue in blocking_issues:
        if issue in caps:
            capped = min(capped, caps[issue])
    return capped
