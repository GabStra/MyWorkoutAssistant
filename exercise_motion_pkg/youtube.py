from __future__ import annotations

from .discovery_vision import (
    DEFAULT_DISCOVERY_CANDIDATE_BUDGET, DEFAULT_DISCOVERY_TIME_BUDGET_SECONDS,
    DEFAULT_YOUTUBE_SEARCH_TIMEOUT_SECONDS, EXERCISE_MOTION_CONTRACT_CACHE_VERSION,
    EXERCISE_MOTION_CONTRACT_LLAMA_MAX_TOKENS, EXERCISE_SUPPORT_MODE_TERMS,
    FOREIGN_GENERATION_MAX_WAIT_SECONDS, LLAMA_CPP_CHAT_READY_PROBE_TIMEOUT_SECONDS,
    LOW_MOVING_SUBJECT_REALISM_SCORE_CAP, LlamaCppVisionRanker, MIN_MOVING_SUBJECT_REALISM_SCORE,
    POSE_PREFILTER_HARD_REJECT_ISSUES, PreparedVisionReview, PreparedVisionReviewCancelled,
    SEMANTIC_GATE_DURATION_RANK_DEFAULT_WEIGHT, SOURCE_REVIEW_COMPRESSION_NOISE_PIXEL_DELTA,
    SOURCE_REVIEW_MAX_STATIC_TEMPORAL_RANGE, SOURCE_REVIEW_NEAR_DUPLICATE_FRAME_DELTA,
    SOURCE_REVIEW_NEAR_DUPLICATE_PAIR_RATIO, SOURCE_REVIEW_TEMPORAL_ANALYSIS_HEIGHT,
    SOURCE_REVIEW_TEMPORAL_ANALYSIS_WIDTH, VISION_DETERMINISTIC_SOURCE_GATES, VISION_HARD_GATE_REASONS,
    VISION_SEMANTIC_BLOCKING_ISSUES, VisionRankResult, YouTubeCandidate, YouTubeRankingSettings,
    _BODY_SUPPORT_DISCOVERY_HINTS_FIELD, _BODY_SUPPORT_PROJECTION_AUTHORITY,
    _BODY_SUPPORT_PROJECTION_AUTHORITY_FIELD, _BODY_SUPPORT_PROJECTION_DIGEST_FIELD,
    _compile_approved_legacy_body_support, _discovery_answer, _discovery_frames,
    _is_local_project_llama_process, _looks_like_basalt_server_command,
    _looks_like_llama_cpp_server_command, _netstat_listener_pids_for_port, _preview_decodes,
    _process_command_line_for_pid, _read_exercise_motion_contract_cache_payload,
    _terminate_process_for_gpu_exclusive_phase, _write_exercise_motion_contract_cache_payload,
    adaptive_review_stop_reason, append_execution_gate_reasons, apply_blocking_issue_caps,
    apply_chunk_evidence_caps, apply_explicit_gate_caps, as_optional_int,
    build_exercise_motion_contract_prompt, build_failed_vision_payload, build_reviewed_chunk_timing,
    build_vision_timing_payload, cache_exercise_motion_contract, clamp_score, coerce_float,
    contract_pose_support_mode, dedupe_reasons, default_capture_quality_from_payload,
    default_execution_quality_from_payload, default_llama_cpp_server_path,
    exercise_contract_llama_cpp_settings, exercise_motion_context_has_action_definition,
    exercise_motion_context_identity_matches, exercise_motion_contract_cache_key_payload,
    exercise_motion_contract_cache_path, exercise_motion_contract_cache_path_for_key_payload,
    exercise_motion_contract_legacy_cache_path, exercise_motion_contract_prompt_body,
    exercise_motion_contract_unusable_reason, exercise_motion_definition_support_projection_digest,
    exercise_motion_definition_support_projection_is_current, explicit_torso_orientation_from_state,
    extract_exercise_motion_contract_json_payload, extract_llama_cpp_server_model_ids,
    find_cached_youtube_preview, get_prepared_chunk_paths, infer_exercise_completion_mode,
    llama_cpp_model_basename, llama_cpp_server_command_lines_for_base_url,
    llama_cpp_server_models_match_expected, llama_cpp_server_mtp_conflict, llama_cpp_server_parallel,
    llama_cpp_server_reasoning_budget, llama_cpp_server_reasoning_budget_conflict,
    llama_cpp_server_reasoning_flag_conflict, load_cached_exercise_motion_contract,
    nested_exercise_motion_contract_payload, normalize_definition_exercise_motion_contract_response,
    normalize_exercise_motion_contract, normalize_exercise_motion_contract_response,
    normalize_exercise_motion_contract_text, normalize_exercise_pose_constraints,
    normalize_ground_contact_mode, normalize_implement_support_mode,
    normalize_single_execution_duration_hint, normalized_exercise_motion_contract_fields,
    parse_blocking_issues, parse_llama_cpp_base_url, parse_moving_subject_realism_score,
    parse_payload_bool, parse_score_value, planned_adaptive_chunk_indexes,
    pose_prefilter_blocking_issues, prioritized_review_chunk_indexes,
    reconcile_exercise_motion_contract_definition, reconcile_pose_constraints_with_endpoint_state,
    resolve_llama_cpp_server_command, resolved_vision_chunk_review_limit, round_elapsed,
    score_candidate_vision_payload, score_prepared_vision_review, single_dumbbell_naming_requirement,
    single_strong_chunk_is_enough, source_review_images, source_review_needs_contradiction_check,
    source_review_pose_motion_evidence, source_review_temporal_change_metrics,
    source_review_temporal_frame_paths, static_source_chunk_vision_payload,
    stop_llama_cpp_servers_for_base_url, text_llama_cpp_settings,
    unpack_nested_exercise_motion_contract_payload, validate_contract_text_shapes,
    vision_payload_has_legacy_boundary_override, vision_payload_note_conflict_reasons,
    write_prepared_vision_chunk_debug, write_prepared_vision_critical_vlm_error,
    youtube_preview_cache_stem, youtube_preview_is_readable,
)
from .discovery_contract import (
    ANATOMICALLY_INVALID_CONTRACT_PHRASES, BODYWEIGHT_EQUIPMENT_NAMES, EQUIPMENT_COLLECTION_KEYS,
    EQUIPMENT_PREFIX_BY_TYPE, EXERCISE_MOTION_CONTRACT_POLICY_VERSION,
    EXERCISE_MOTION_CONTRACT_PROMPT_FIELD_KEYS, EXERCISE_MOTION_CONTRACT_TEXT_LIMIT,
    EXERCISE_POSE_CONSTRAINT_VALUES, ExerciseEntry, GENERIC_EXERCISE_MOTION_CONTRACT_PHRASES,
    HIGH_RES_RECONSTRUCTION_PROGRESSIVE_VIDEO_FORMAT, HIGH_RES_RECONSTRUCTION_VIDEO_FORMAT,
    LOW_RES_PROGRESSIVE_VIDEO_FORMAT, LOW_RES_VIDEO_ONLY_FORMAT, NON_MOTION_EXERCISE_TYPES,
    RECONSTRUCTION_PROGRESSIVE_VIDEO_FORMAT, RECONSTRUCTION_VIDEO_FORMAT, REST_COMPONENT_TYPES,
    YOUTUBE_FULL_DOWNLOAD_CLIENT_ATTEMPTS, YOUTUBE_RATE_LIMIT_COOLDOWN_SECONDS,
    YOUTUBE_RATE_LIMIT_MARKER_ENV, YOUTUBE_REMOTE_COMPONENTS, _BODY_SUPPORT_CENTER_REGIONS,
    _BODY_SUPPORT_CONTACT_MODES, _BODY_SUPPORT_REGION_PATTERN, _BODY_SUPPORT_SIDES,
    _BODY_SUPPORT_SURFACES, _project_reviewed_action, _youtube_ipv4_fallback,
    build_youtube_download_options, canonicalize_exercise_motion_context,
    cleaned_contract_advisory_text, cleaned_contract_string, cleaned_contract_string_list,
    complete_contract_description, download_youtube, equipment_prefix_normalized_variants,
    equipment_qualified_exercise_name, exercise_motion_action_definition_is_trusted,
    exercise_motion_action_definition_review_reason, exercise_motion_context_action_definition,
    exercise_motion_contract_for_prompt, exercise_motion_contract_has_specific_topology,
    exercise_motion_contract_identity_issues, exercise_motion_contract_is_usable,
    exercise_motion_contract_prompt_identity_matches, exercise_motion_contract_prompt_sha256,
    exercise_motion_contract_quality_issues, exercise_motion_contract_uses_candidate_evidence,
    explicit_contract_text_value, extract_equipment_lookup, extract_equipment_qualified_exercise_name,
    extract_equipment_record_id, extract_equipment_record_search_label, extract_exercise_equipment_id,
    extract_exercise_equipment_name, extract_exercise_id, extract_exercise_name,
    extract_source_exercise_name, extract_workout_plan_exercises, find_completed_youtube_download,
    first_contract_value, isolated_youtube_cookie_copy, load_workout_plan_exercises,
    normalize_bilateral_execution, normalize_body_support_requirements, normalize_demonstration_members,
    normalize_equipment_search_prefix, normalize_equipment_type_search_prefix,
    normalize_exercise_completion_mode, normalize_exercise_movement_type, normalize_exercise_name,
    normalize_required_phase_labels, raise_if_youtube_rate_limit_cooldown_active,
    readable_contract_value, record_youtube_rate_limit, remove_incomplete_youtube_downloads, slugify,
    synthesize_exercise_motion_advisory_text, truncate_text,
    youtube_cookie_failure_allows_anonymous_retry, youtube_failure_is_forbidden,
    youtube_failure_is_rate_limited, youtube_node_runtime, youtube_player_client_extractor_args,
    youtube_rate_limit_marker_path,
)

import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from contextlib import contextmanager, nullcontext
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field, replace as dataclass_replace
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from typing import Any, Callable, Iterable

import httpx
from workout_generator_pkg.llm_config import (
    chat_completions_url,
    is_deepseek_base_url,
    require_api_key,
    resolve_llm_endpoint,
)
from exercise_motion_pkg.discovery_budget import DiscoveryBudget
from exercise_motion_pkg.model_response import callable_accepts_keyword, parse_optional_bool as parse_optional_bool_value
from exercise_motion_pkg.chunking import estimate_chunking, frames_for_chunk_seconds
from exercise_motion_pkg.ffmpeg_utils import ffmpeg_location_for_ytdlp
from exercise_motion_pkg.youtube_sanitization import sanitize_downloaded_video, sanitize_video_for_processing
from exercise_motion_pkg.gpu_lock import (
    GlobalGpuLock,
    exclusive_gpu_device,
    resolve_llama_server_cuda_visibility,
)
from exercise_motion_pkg.shared_llama_server import (
    detach_shared_llama_request_publisher,
    install_shared_llama_request_publisher,
    live_foreign_generation_holders,
    resolve_shared_llama_session_dir,
)

_SHARED_POSE_HANDOFF_LOCK = threading.Lock()
from exercise_motion_pkg.llama_defaults import (
    DEFAULT_LLAMA_CPP_BATCH_SIZE,
    DEFAULT_LLAMA_CPP_CACHE_TYPE_K,
    DEFAULT_LLAMA_CPP_CACHE_TYPE_V,
    DEFAULT_LLAMA_CPP_CTX_SIZE,
    DEFAULT_LLAMA_CPP_FIT,
    DEFAULT_LLAMA_CPP_FIT_CTX,
    DEFAULT_LLAMA_CPP_FIT_TARGET,
    DEFAULT_LLAMA_CPP_FLASH_ATTN,
    DEFAULT_LLAMA_CPP_IMAGE_MIN_TOKENS,
    DEFAULT_LLAMA_CPP_IMAGE_MAX_TOKENS,
    DEFAULT_LLAMA_CPP_MLOCK,
    DEFAULT_LLAMA_CPP_MMAP,
    DEFAULT_LLAMA_CPP_MMPROJ,
    DEFAULT_LLAMA_CPP_MODEL,
    DEFAULT_LLAMA_CPP_MTP_MODEL,
    DEFAULT_LLAMA_CPP_MTMD_BATCH_MAX_TOKENS,
    DEFAULT_LLAMA_CPP_N_CPU_MOE,
    DEFAULT_LLAMA_CPP_OVERRIDE_TENSOR,
    DEFAULT_LLAMA_CPP_PARALLEL,
    DEFAULT_LLAMA_CPP_REASONING_BUDGET,
    DEFAULT_LLAMA_CPP_REASONING_BUDGET_MESSAGE,
    DEFAULT_LLAMA_CPP_SERVER_COMMAND,
    DEFAULT_LLAMA_CPP_SPEC_DRAFT_N_MAX,
    DEFAULT_LLAMA_CPP_SPLIT_MODE,
    DEFAULT_LLAMA_CPP_NGRAM_MOD_ARGS,
    DEFAULT_LLAMA_CPP_SPEC_TYPE,
    DEFAULT_LLAMA_CPP_TEMPERATURE,
    DEFAULT_LLAMA_CPP_TENSOR_SPLIT,
    DEFAULT_LLAMA_CPP_TOP_K,
    DEFAULT_LLAMA_CPP_TOP_P,
    DEFAULT_LLAMA_CPP_UBATCH_SIZE,
    DEFAULT_TEXT_LLAMA_CPP_MMPROJ,
    DEFAULT_TEXT_LLAMA_CPP_MODEL,
    resolve_llama_cpp_mmproj_device,
    resolve_llama_cpp_model_device,
)
from exercise_motion_pkg.pose_prefilter import (
    POSE_PERSON_COUNT_POLICY_VERSION,
    PosePrefilterSettings,
    POSE_CAMERA_POLICY_VERSION,
    YoloDeviceUnavailableError,
    normalize_yolo_cuda_device,
    missing_window_person_evidence,
    pose_camera_review_is_stale,
    release_yolo_pose_cuda_memory,
    run_yolo_pose_prefilter,
)
from exercise_motion_pkg.process_lock import InterProcessFileLock
from exercise_motion_pkg.source_outcomes import (
    load_source_outcome_index,
    source_outcome_prior,
)
from exercise_motion_pkg.target_motion import (
    TARGET_MOTION_PREFILTER_BLOCKING_ISSUE,
    normalize_observable_motion_axis,
    normalize_observable_motion_pattern,
    normalize_observable_motion_regions,
    normalize_observable_motion_spec,
    parse_contract_bool,
)
from exercise_motion_pkg.vlm_errors import (
    CriticalVlmInteractionError,
    add_vlm_context,
    is_critical_vlm_interaction_error,
    vlm_error_payload,
    wrap_vlm_infrastructure_error,
)

TEXT_ONLY_LLAMA_MAX_TOKENS = 192
QUERY_PLANNER_LLAMA_MAX_TOKENS = 256
SEMANTIC_GATE_LLAMA_MAX_TOKENS = 128
SEMANTIC_GATE_SHORT_DURATION_SECONDS = 20.0
SEMANTIC_GATE_DURATION_HORIZON_SECONDS = 120.0
YOUTUBE_SEARCH_MAX_ATTEMPTS = 4
YOUTUBE_SEARCH_RETRY_BASE_DELAY_SECONDS = 2.0
YOUTUBE_SEARCH_RETRY_MAX_DELAY_SECONDS = 16.0
YOUTUBE_SEARCH_RETRY_JITTER_RATIO = 0.25
YOUTUBE_SEARCH_CACHE_SCHEMA_VERSION = 1
YOUTUBE_SEARCH_CACHE_FRESH_SECONDS = 6 * 60 * 60
YOUTUBE_SEARCH_CACHE_STALE_FALLBACK_SECONDS = 7 * 24 * 60 * 60
YOUTUBE_SEARCH_LOCK_TIMEOUT_SECONDS = 5 * 60.0
YOUTUBE_SEARCH_LOCK_STALE_SECONDS = 3 * 60.0
YOUTUBE_PREVIEW_FRAGMENT_WORKERS = 4
YOUTUBE_PREVIEW_CLIENT_ATTEMPTS = ("android_vr", None, "web_embedded", "tv")
_YOUTUBE_SEARCH_CACHE_INDEX_LOCK = threading.Lock()
_YOUTUBE_SEARCH_CACHE_INDEX: dict[str, dict[str, list[dict[str, Any]]]] = {}


def youtube_player_client_cli_args(player_client: str | None) -> list[str]:
    if not player_client:
        return []
    return ["--extractor-args", f"youtube:player_client={player_client}"]


def build_youtube_preview_ytdlp_command(
    *,
    url: str,
    output_dir: Path,
    cookies_path: Path | None = None,
    player_client: str | None = None,
    format_selector: str = LOW_RES_VIDEO_ONLY_FORMAT,
) -> list[str]:
    node = youtube_node_runtime()
    command = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--print", "before_dl:audio=%(acodec)s",
        "--no-simulate",
        *(["--js-runtimes", f"node:{node}"] if node else []),
        *[arg for component in YOUTUBE_REMOTE_COMPONENTS for arg in ("--remote-components", component)],
        *(["--force-ipv4"] if _youtube_ipv4_fallback() else []),
        "--format",
        format_selector,
        "--output",
        str(output_dir / "candidate.%(ext)s"),
        "--no-playlist",
        "--retries",
        "1",
        "--fragment-retries",
        "1",
        "--concurrent-fragments",
        str(YOUTUBE_PREVIEW_FRAGMENT_WORKERS),
        "--socket-timeout",
        "15",
        "--no-progress",
        "--no-warnings",
        "--force-overwrites",
        *youtube_player_client_cli_args(player_client),
    ]
    if cookies_path is not None:
        command += ["--cookies", str(cookies_path)]
    command.append(url)
    return command


def remove_incomplete_youtube_preview_downloads(output_dir: Path) -> None:
    for candidate in output_dir.glob("candidate.*"):
        if candidate.is_file():
            candidate.unlink(missing_ok=True)


def download_youtube_preview(
    url: str,
    output_dir: Path,
    cookies_path: Path | None = None,
    *,
    cache_dir: Path | None = None,
) -> Path:
    resolved_cookies_path: Path | None = None
    if cookies_path is not None:
        resolved_cookies_path = cookies_path.expanduser().resolve()
        if not resolved_cookies_path.exists():
            raise FileNotFoundError(f"YouTube cookies file not found: {resolved_cookies_path}")
    resolved_cache_dir = cache_dir.expanduser().resolve() if cache_dir is not None else None
    cache_stem = youtube_preview_cache_stem(url)
    if resolved_cache_dir is not None:
        cached = find_cached_youtube_preview(resolved_cache_dir, cache_stem)
        if cached is not None:
            return cached
    raise_if_youtube_rate_limit_cooldown_active()
    output_dir.mkdir(parents=True, exist_ok=True)
    failures: list[str] = []
    use_cookies = resolved_cookies_path is not None
    use_progressive_format = False
    for attempt_index, player_client in enumerate(YOUTUBE_PREVIEW_CLIENT_ATTEMPTS, start=1):
        while True:
            remove_incomplete_youtube_preview_downloads(output_dir)
            attempt_cookies = isolated_youtube_cookie_copy(
                resolved_cookies_path if use_cookies else None,
                output_dir=output_dir,
                attempt_index=attempt_index,
            )
            command = build_youtube_preview_ytdlp_command(
                url=url,
                output_dir=output_dir,
                cookies_path=attempt_cookies,
                player_client=player_client,
                format_selector=(
                    LOW_RES_PROGRESSIVE_VIDEO_FORMAT
                    if use_progressive_format
                    else LOW_RES_VIDEO_ONLY_FORMAT
                ),
            )
            attempt_label = player_client or "automatic"
            auth_label = "cookies" if attempt_cookies is not None else "anonymous"
            try:
                try:
                    completed = subprocess.run(
                        command,
                        check=False,
                        capture_output=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=90,
                    )
                except subprocess.TimeoutExpired:
                    failures.append(f"client={attempt_label}, auth={auth_label}: timed out")
                    break
                if completed.returncode != 0:
                    message = truncate_text(completed.stderr or completed.stdout or "yt-dlp failed", 400)
                    failures.append(f"client={attempt_label}, auth={auth_label}: {message}")
                    if attempt_cookies is not None and youtube_cookie_failure_allows_anonymous_retry(message):
                        use_cookies = False
                        print(
                            "[youtube] cookie-authenticated preview failed; retrying public access "
                            "without cookies",
                            flush=True,
                        )
                        continue
                    if (
                        attempt_cookies is None
                        and not use_progressive_format
                        and youtube_failure_is_forbidden(message)
                    ):
                        use_progressive_format = True
                        # The video-only selector can already fall back to a muxed stream.
                        if any(line.startswith("audio=") and line not in {"audio=none", "audio=NA"}
                               for line in completed.stdout.splitlines()):
                            break
                        print(
                            "[youtube] video-only preview was forbidden; retrying a progressive "
                            "public stream",
                            flush=True,
                        )
                        continue
                    if youtube_failure_is_rate_limited(message):
                        record_youtube_rate_limit(message=message)
                        raise RuntimeError(
                            "YouTube preview download stopped because the current session is rate-limited; "
                            "retrying alternate player clients would only extend the cooldown."
                        )
                    break
                for candidate in sorted(output_dir.glob("candidate.*")):
                    if candidate.is_file() and candidate.suffix.lower() != ".part":
                        sanitized = sanitize_downloaded_video(candidate)
                        if resolved_cache_dir is not None:
                            return cache_youtube_preview(sanitized, resolved_cache_dir, cache_stem)
                        return sanitized
                failures.append(
                    f"client={attempt_label}, auth={auth_label}: "
                    "download completed without an output file"
                )
                break
            finally:
                if attempt_cookies is not None:
                    attempt_cookies.unlink(missing_ok=True)
    if failures:
        raise RuntimeError(f"Preview download failed for {url}: " + " | ".join(failures))
    raise RuntimeError(f"Preview download finished but no video file was found in {output_dir}.")


def prefetch_youtube_previews_parallel(
    candidates: list[YouTubeCandidate],
    settings: YouTubeRankingSettings,
) -> None:
    if settings.youtube_preview_cache_dir is None or not candidates:
        return
    unique_candidates: list[YouTubeCandidate] = []
    seen_urls: set[str] = set()
    for candidate in candidates:
        if candidate.url in seen_urls:
            continue
        seen_urls.add(candidate.url)
        unique_candidates.append(candidate)
    workers = max(1, min(settings.vision_download_workers, len(unique_candidates)))

    def prefetch(candidate: YouTubeCandidate) -> None:
        with tempfile.TemporaryDirectory(prefix="exercise-motion-youtube-prefetch-") as temp_dir:
            download_youtube_preview(
                candidate.url,
                Path(temp_dir),
                settings.youtube_cookies,
                cache_dir=settings.youtube_preview_cache_dir,
            )

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [executor.submit(prefetch, candidate) for candidate in unique_candidates]
        for future in as_completed(futures):
            try:
                future.result()
            except Exception:
                # The normal review path will retry and record the candidate-level failure.
                continue


def cache_youtube_preview(video_path: Path, cache_dir: Path, cache_stem: str) -> Path:
    cache_dir.mkdir(parents=True, exist_ok=True)
    suffix = video_path.suffix if video_path.suffix else ".mp4"
    target = cache_dir / f"{cache_stem}{suffix}"
    if youtube_preview_is_readable(target):
        return target
    if not youtube_preview_is_readable(video_path):
        raise ValueError(f"Downloaded preview has no readable video frame: {video_path}")
    temp_target = target.with_suffix(target.suffix + ".part")
    shutil.copy2(video_path, temp_target)
    temp_target.replace(target)
    return target


def youtube_video_id_from_url(url: str | None) -> str | None:
    if url is None:
        return None
    parsed = urlparse(str(url).strip())
    query_ids = parse_qs(parsed.query).get("v")
    if query_ids and str(query_ids[0]).strip():
        return str(query_ids[0]).strip()
    if parsed.netloc.endswith("youtu.be"):
        candidate = parsed.path.strip("/").split("/")[0]
        if candidate:
            return candidate
    return None


def youtube_candidate_exclusion_keys_from_values(
    *,
    video_id: Any = None,
    url: Any = None,
) -> set[str]:
    keys: set[str] = set()
    video_id_text = str(video_id or "").strip()
    if video_id_text:
        keys.add(f"video:{video_id_text}")
    url_text = str(url or "").strip()
    if url_text:
        keys.add(f"url:{url_text}")
        url_video_id = youtube_video_id_from_url(url_text)
        if url_video_id:
            keys.add(f"video:{url_video_id}")
    return keys


def youtube_candidate_exclusion_keys(candidate: YouTubeCandidate) -> set[str]:
    return youtube_candidate_exclusion_keys_from_values(
        video_id=candidate.video_id,
        url=candidate.url,
    )


def youtube_candidate_is_excluded(candidate: YouTubeCandidate, excluded_keys: set[str]) -> bool:
    return bool(excluded_keys.intersection(youtube_candidate_exclusion_keys(candidate)))


def youtube_candidate_exclusion_debug_payload(
    candidate: YouTubeCandidate,
    excluded_keys: set[str],
) -> dict[str, Any]:
    matched_keys = sorted(excluded_keys.intersection(youtube_candidate_exclusion_keys(candidate)))
    return {
        "videoId": candidate.video_id,
        "url": candidate.url,
        "title": candidate.title,
        "channel": candidate.channel,
        "durationSeconds": candidate.duration_seconds,
        "matchedExclusionKeys": matched_keys,
        "skipReason": "previously_processed_candidate",
    }


RETRYABLE_CANDIDATE_FAILURE_TEXT_MARKERS = (
    "pose_prefilter_failed",
    "pose_prefilter_review_incomplete",
    "youtube_rate_limited",
    "preview download failed",
    "download failed",
    "sign in to confirm",
    "not a bot",
    "use --cookies",
    "use --cookies-from-browser",
    "yt-dlp timed out",
    "timed out",
    "timeout",
    "http error 429",
    "too many requests",
)


def youtube_candidate_payload_contains_text_marker(value: Any, markers: tuple[str, ...]) -> bool:
    if isinstance(value, str):
        text = value.casefold()
        return any(marker in text for marker in markers)
    if isinstance(value, dict):
        return any(
            youtube_candidate_payload_contains_text_marker(item, markers)
            for item in value.values()
        )
    if isinstance(value, list):
        return any(
            youtube_candidate_payload_contains_text_marker(item, markers)
            for item in value
        )
    return False


def youtube_candidate_payload_has_retryable_failure(node: dict[str, Any]) -> bool:
    return youtube_candidate_payload_contains_text_marker(
        node,
        RETRYABLE_CANDIDATE_FAILURE_TEXT_MARKERS,
    )


def youtube_candidate_payload_identity_keys(node: dict[str, Any]) -> set[str]:
    return youtube_candidate_exclusion_keys_from_values(
        video_id=node.get("videoId") or node.get("video_id"),
        url=node.get("url"),
    )


def youtube_candidate_payload_should_contribute_exclusion(node: dict[str, Any]) -> bool:
    if str(node.get("skipReason") or "").strip().casefold() == "previously_processed_candidate":
        return False
    if youtube_candidate_payload_has_retryable_failure(node):
        return False
    return bool(youtube_candidate_payload_identity_keys(node))


def collect_youtube_candidate_exclusion_keys_from_payload(payload: Any) -> set[str]:
    keys: set[str] = set()

    def visit(node: Any) -> None:
        if isinstance(node, dict):
            identity_keys = youtube_candidate_payload_identity_keys(node)
            if identity_keys and youtube_candidate_payload_should_contribute_exclusion(node):
                keys.update(identity_keys)
                return
            if identity_keys:
                return
            for key, value in node.items():
                if key == "debugCandidates":
                    continue
                visit(value)
            return
        if isinstance(node, list):
            for item in node:
                visit(item)

    visit(payload)
    return keys


def load_youtube_candidate_exclusion_keys(
    *,
    candidates_json_paths: Iterable[Path] = (),
    video_ids: Iterable[str] = (),
    urls: Iterable[str] = (),
) -> tuple[str, ...]:
    keys: set[str] = set()
    for video_id in video_ids:
        keys.update(youtube_candidate_exclusion_keys_from_values(video_id=video_id))
    for url in urls:
        keys.update(youtube_candidate_exclusion_keys_from_values(url=url))
    for path in candidates_json_paths:
        payload = json.loads(path.read_text(encoding="utf-8"))
        keys.update(collect_youtube_candidate_exclusion_keys_from_payload(payload))
    return tuple(sorted(keys))


@dataclass(frozen=True)
class PreparedReviewWindow:
    index: int
    start_seconds: float
    end_seconds: float
    source: str = "fallback_even"


def prepared_vision_review_artifact_dir(
    exercise: ExerciseEntry,
    candidate: YouTubeCandidate,
    settings: YouTubeRankingSettings,
) -> Path | None:
    if settings.youtube_preview_cache_dir is None:
        return None
    return (
        settings.youtube_preview_cache_dir.expanduser().resolve()
        / "vision-review"
        / slugify(exercise.name)
        / youtube_preview_cache_stem(candidate.url)
    )


SearchFn = Callable[[str, int], list[YouTubeCandidate]]
QueryPlannerFn = Callable[[ExerciseEntry, list[str], YouTubeRankingSettings], list[str]]
ExerciseNameRewriteFn = Callable[
    [ExerciseEntry, YouTubeRankingSettings, Any | None],
    tuple[ExerciseEntry, dict[str, Any]],
]
VisionRankerFn = Callable[[ExerciseEntry, YouTubeCandidate, YouTubeRankingSettings], VisionRankResult]
PoseRankResult = tuple[float, list[str], dict[str, Any] | None]
PoseRankerFn = Callable[[ExerciseEntry, YouTubeCandidate, YouTubeRankingSettings], PoseRankResult]
SemanticGateResult = tuple[float, list[str], dict[str, Any] | None]
SemanticGateFn = Callable[[ExerciseEntry, YouTubeCandidate, YouTubeRankingSettings], SemanticGateResult]
ExerciseMotionContractProviderFn = Callable[[ExerciseEntry, YouTubeRankingSettings], dict[str, Any] | str | None]


class YouTubeSearchError(RuntimeError):
    """A hard YouTube search failure that should not be treated as an empty result."""

    def __init__(self, query: str, message: str, *, transient: bool = False) -> None:
        self.query = query
        self.message = message
        self.transient = transient
        super().__init__(f"YouTube search failed for query {query!r}: {message}")


@dataclass(frozen=True)
class CandidateReviewPassResult:
    ranked: list[YouTubeCandidate]
    debug_candidates_by_key: dict[str, YouTubeCandidate]
    semantic_elapsed_seconds: float = 0.0
    pose_elapsed_seconds: float = 0.0
    vision_elapsed_seconds: float = 0.0
    review_batches: list[dict[str, Any]] = field(default_factory=list)
    recoverable_vlm_failures: list[CriticalVlmInteractionError] = field(default_factory=list)


@dataclass(frozen=True)
class YouTubeSearchPassResult:
    by_key: dict[str, YouTubeCandidate]
    search_errors: list[dict[str, Any]]
    search_attempts: list[dict[str, Any]]
    elapsed_seconds: float
    new_candidate_count: int
    excluded_candidate_count: int = 0


DEMO_KEYWORDS = (
    "demo",
    "demonstration",
    "form",
    "proper",
    "technique",
    "full body",
    "execution",
    "same angle",
    "single camera",
)
PENALTY_KEYWORDS = (
    "shorts",
    "#shorts",
    "music",
    "challenge",
    "vlog",
    "reaction",
    "compilation",
    "fail",
    "funny",
    "motivation",
    "title card",
    "tutorial",
    "how to",
    "explained",
    "mistakes",
    "guide",
    "workout",
    "elite",
    "record",
    "personal record",
    "new personal record",
    "pr",
    "amrap",
    "rep max",
    "1rm",
    "one rep max",
    "max attempt",
    "competition",
    "meet",
    "combine",
    "crowd",
    "watches",
    "camera angles",
    "bad camera",
    "shaky camera",
    "sorry for the camera",
)

YOUTUBE_QUERY_EQUIPMENT_PREFIXES = (
    "barbell",
    "dumbbell",
    "kettlebell",
    "cable",
    "machine",
    "smith machine",
)
YOUTUBE_QUERY_LOAD_PREFIXES = (
    "weighted",
    "loaded",
    "bodyweight",
    "body weight",
)
YOUTUBE_QUERY_EQUIPMENT_SYNONYM_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("spin bike", ("Indoor Cycling", "Stationary Bike", "Spinning Bike")),
)
SOURCE_ATTEMPT_REASON_CAPS = {
    "record_penalty": 0.67,
    "personal_record_penalty": 0.67,
    "new_personal_record_penalty": 0.67,
    "pr_penalty": 0.67,
    "amrap_penalty": 0.67,
    "rep_max_penalty": 0.67,
    "1rm_penalty": 0.67,
    "one_rep_max_penalty": 0.67,
    "max_attempt_penalty": 0.67,
    "competition_penalty": 0.67,
    "meet_penalty": 0.67,
    "combine_penalty": 0.67,
}
SOURCE_VARIANT_CAP = 0.34
POSE_QUALITY_REASON_CAPS = {
    "pose_cropped_body": (0.67, "borderline_full_body_frame_source_cap"),
}
YOUTUBE_FAILURE_SEARCH_EXPANSION_MIN_INCREMENT = 10
YOUTUBE_FAILURE_SEARCH_EXPANSION_MULTIPLIER = 2
YOUTUBE_FAILURE_SEARCH_EXPANSION_MAX_RESULTS_PER_QUERY = 100
EXERCISE_NAME_REWRITE_RULES: dict[str, tuple[str, str]] = {}
EXERCISE_NAME_REWRITE_EQUIPMENT_PREFIXES = (
    *YOUTUBE_QUERY_EQUIPMENT_PREFIXES,
    "ez bar",
    "trap bar",
    "weighted",
)
EXERCISE_NAME_REWRITE_EQUIPMENT_DISPLAY = {
    "barbell": "Barbell",
    "dumbbell": "Dumbbell",
    "kettlebell": "Kettlebell",
    "cable": "Cable",
    "machine": "Machine",
    "smith machine": "Smith Machine",
    "ez bar": "EZ Bar",
    "trap bar": "Trap Bar",
    "weighted": "Weighted",
}


def rewrite_equipment_qualified_exercise_name(name: str) -> tuple[str, str | None]:
    exercise_name = re.sub(r"\s+", " ", str(name)).strip()
    if not exercise_name:
        return exercise_name, None
    normalized = normalize_exercise_name(exercise_name)
    replacement = EXERCISE_NAME_REWRITE_RULES.get(normalized)
    if replacement is not None:
        rewritten_name, reason = replacement
        return rewritten_name, reason
    for prefix in EXERCISE_NAME_REWRITE_EQUIPMENT_PREFIXES:
        normalized_prefix = normalize_exercise_name(prefix)
        if not normalized.startswith(f"{normalized_prefix} "):
            continue
        base_exercise = normalized[len(normalized_prefix) + 1 :].strip()
        replacement = EXERCISE_NAME_REWRITE_RULES.get(base_exercise)
        if replacement is None:
            continue
        rewritten_base, reason = replacement
        display_prefix = EXERCISE_NAME_REWRITE_EQUIPMENT_DISPLAY.get(
            normalized_prefix,
            " ".join(part.capitalize() for part in normalized_prefix.split()),
        )
        return f"{display_prefix} {rewritten_base}", reason
    return exercise_name, None


def resolve_exercise_name_rewrite(
    exercise: ExerciseEntry,
    settings: YouTubeRankingSettings,
    ranker: Any | None,
) -> tuple[ExerciseEntry, dict[str, Any]]:
    text_settings = text_llama_cpp_settings(settings)
    input_name = (exercise.equipment_qualified_name or exercise.name).strip()
    payload: dict[str, Any] = {
        "enabled": settings.exercise_name_rewrite_enabled,
        "backend": None,
        "status": "skipped" if not settings.exercise_name_rewrite_enabled else "pending",
        "sourceExerciseName": exercise.source_name,
        "equipmentQualifiedExerciseName": exercise.equipment_qualified_name,
        "inputExerciseName": input_name,
        "applied": False,
        "rewrittenExerciseName": exercise.name,
        "reason": None,
        "confidence": None,
    }
    if not settings.exercise_name_rewrite_enabled:
        return exercise, payload

    fallback_name, fallback_reason = rewrite_equipment_qualified_exercise_name(input_name)
    if isinstance(ranker, LlamaCppVisionRanker):
        payload["backend"] = "llama-cpp"
        payload["model"] = text_settings.llama_cpp_model
        try:
            from exercise_motion_pkg.segment_detection import extract_json_object

            caption_kwargs: dict[str, Any] = {
                "frame_paths": [],
                "prompt": build_exercise_name_rewrite_prompt(exercise),
                "max_tokens": capped_llama_cpp_text_tokens(text_settings),
            }
            if callable_accepts_keyword(ranker.client.caption_images, "disable_reasoning"):
                caption_kwargs["disable_reasoning"] = True
            if callable_accepts_keyword(ranker.client.caption_images, "request_timeout_seconds"):
                caption_kwargs["request_timeout_seconds"] = max(
                    1.0,
                    float(text_settings.llama_cpp_request_timeout_seconds),
                )
            raw = ranker.client.caption_images(**caption_kwargs)
            model_payload = extract_json_object(raw)
            if not isinstance(model_payload, dict):
                raise RuntimeError("exercise-name rewrite returned no JSON object.")
            rewritten_name, confidence, reason, rewrite_needed = normalize_exercise_name_rewrite_payload(
                model_payload,
                exercise=exercise,
            )
            payload.update(
                {
                    "status": "completed",
                    "modelPayload": {
                        "canonicalExerciseName": rewritten_name,
                        "rewriteNeeded": rewrite_needed,
                        "confidence": confidence,
                        "reason": reason,
                    },
                    "confidence": confidence,
                    "reason": reason,
                }
            )
            if rewrite_needed and confidence >= 0.70 and normalize_exercise_name(rewritten_name) != normalize_exercise_name(input_name):
                rewritten_name = preserve_rewrite_equipment_prefix(input_name, rewritten_name)
                return apply_exercise_name_rewrite(
                    exercise,
                    rewritten_name,
                    reason or "llm_canonical_movement_name",
                    payload,
                    source="llm",
                )
            payload["status"] = "kept"
            payload["rewrittenExerciseName"] = exercise.name
            payload["applied"] = False
            return exercise, payload
        except Exception as exc:
            if is_critical_vlm_interaction_error(exc):
                add_vlm_context(
                    exc,
                    stage="exercise_name_rewrite",
                    exerciseName=exercise.name,
                    inputExerciseName=input_name,
                    model=text_settings.llama_cpp_model,
                )
                raise
            payload.update(
                {
                    "status": "failed",
                    "error": truncate_text(str(exc), 240),
                }
            )
    else:
        payload["backend"] = "deterministic-fallback"
        payload["status"] = "llm_unavailable"

    if fallback_reason and normalize_exercise_name(fallback_name) != normalize_exercise_name(input_name):
        return apply_exercise_name_rewrite(
            exercise,
            fallback_name,
            fallback_reason,
            payload,
            source="deterministic_fallback",
        )
    payload["status"] = "kept" if payload.get("status") not in {"failed", "llm_unavailable"} else payload["status"]
    payload["rewrittenExerciseName"] = exercise.name
    return exercise, payload


def build_exercise_name_rewrite_prompt(exercise: ExerciseEntry) -> str:
    source_name = exercise.source_name or exercise.name
    equipment_qualified_name = exercise.equipment_qualified_name or exercise.name
    return (
        "Rewrite a workout-plan exercise target into the common English movement name used for YouTube exercise demos.\n"
        "Only rewrite when the target is ambiguous, muscle-group-only, shorthand, or not the common movement name.\n"
        "If the target is already a concrete exercise movement, keep it unchanged.\n"
        "Preserve all defining qualifiers: equipment, loaded/unloaded, stance, support, side, incline/decline, grip, and unilateral terms.\n"
        "Do not add a variant such as seated, machine, smith-machine, assisted, banded, single-leg, or grip-specific unless it is already implied by the input.\n"
        "If unsure, set rewriteNeeded false and return the input name.\n"
        "Muscle-group-only targets should be rewritten to a common movement name only when the movement identity is unambiguous in gym context.\n"
        "When the equipment-qualified name is a more precise version of the source name, prefer that precise name without adding unrelated qualifiers.\n"
        "Return JSON only with this schema: "
        "{\"canonicalExerciseName\": string, \"rewriteNeeded\": boolean, \"confidence\": number, \"reason\": string}.\n"
        f"sourceExerciseName: {source_name}\n"
        f"equipmentQualifiedExerciseName: {equipment_qualified_name}\n"
    )


def normalize_exercise_name_rewrite_payload(
    payload: dict[str, Any],
    *,
    exercise: ExerciseEntry,
) -> tuple[str, float, str | None, bool]:
    input_name = exercise.equipment_qualified_name or exercise.name
    canonical = payload.get("canonicalExerciseName")
    if not isinstance(canonical, str) or not canonical.strip():
        canonical = payload.get("canonicalName")
    if not isinstance(canonical, str) or not canonical.strip():
        canonical = input_name
    canonical = sanitize_rewritten_exercise_name(canonical) or input_name
    confidence = coerce_float(payload.get("confidence"))
    if confidence is None:
        confidence = coerce_float(payload.get("score"))
    confidence = clamp_score(0.0 if confidence is None else confidence)
    rewrite_needed = bool(payload.get("rewriteNeeded"))
    reason = cleaned_contract_string(payload.get("reason"), 180)
    return canonical, confidence, reason, rewrite_needed


def sanitize_rewritten_exercise_name(value: str) -> str | None:
    text = re.sub(r"\s+", " ", str(value)).strip().strip("'\"")
    if not text or len(text) > 90:
        return None
    if "http://" in text.lower() or "https://" in text.lower():
        return None
    normalized = normalize_exercise_name(text)
    if not normalized or normalized in {"unknown", "not sure", "n a", "none"}:
        return None
    return " ".join(part for part in text.split())


def apply_exercise_name_rewrite(
    exercise: ExerciseEntry,
    rewritten_name: str,
    reason: str,
    payload: dict[str, Any],
    *,
    source: str,
) -> tuple[ExerciseEntry, dict[str, Any]]:
    cleaned_name = sanitize_rewritten_exercise_name(rewritten_name) or exercise.name
    rewritten = dataclass_replace(
        exercise,
        name=cleaned_name,
        slug=slugify(cleaned_name),
        name_rewrite_reason=reason,
    )
    payload.update(
        {
            "status": "rewritten",
            "source": source,
            "applied": True,
            "rewrittenExerciseName": cleaned_name,
            "reason": reason,
        }
    )
    return rewritten, payload


def preserve_rewrite_equipment_prefix(input_name: str, rewritten_name: str) -> str:
    normalized_input = normalize_exercise_name(input_name)
    normalized_rewrite = normalize_exercise_name(rewritten_name)
    for prefix in EXERCISE_NAME_REWRITE_EQUIPMENT_PREFIXES:
        normalized_prefix = normalize_exercise_name(prefix)
        if not normalized_input.startswith(f"{normalized_prefix} "):
            continue
        variants = equipment_prefix_normalized_variants(normalized_prefix)
        variants.add(normalized_prefix)
        if any(
            normalized_rewrite == variant or normalized_rewrite.startswith(f"{variant} ") or f" {variant} " in f" {normalized_rewrite} "
            for variant in variants
        ):
            return rewritten_name
        display_prefix = EXERCISE_NAME_REWRITE_EQUIPMENT_DISPLAY.get(
            normalized_prefix,
            " ".join(part.capitalize() for part in normalized_prefix.split()),
        )
        return f"{display_prefix} {rewritten_name}"
    return rewritten_name


def build_youtube_queries(exercise_name: str) -> list[str]:
    base = exercise_name.strip()
    base_term = quote_youtube_search_term(base)
    exclusions = build_youtube_query_exclusion_suffix(base)
    queries = [
        f"{base_term} shorts{exclusions}",
        f"{base_term} #shorts{exclusions}",
        f"{base_term} full rep shorts{exclusions}",
        f"{base_term} exercise demonstration{exclusions}",
        f"{base_term} exercise demo full rep{exclusions}",
        f"{base_term} proper form{exclusions}",
        f"{base_term} three quarter view exercise{exclusions}",
        f"{base_term} side view exercise{exclusions}",
        f"{base_term} single person exercise demo{exclusions}",
    ]
    for alias in generic_youtube_query_aliases(base):
        alias_term = quote_youtube_search_term(alias)
        queries.extend(
            [
                f"{alias_term} exercise demonstration{exclusions}",
                f"{alias_term} exercise demo full rep{exclusions}",
                f"{alias_term} side view exercise{exclusions}",
            ]
        )
    return merge_youtube_queries(queries)


def build_youtube_queries_with_contract_aliases(
    exercise_name: str,
    contract: dict[str, Any] | None,
) -> list[str]:
    aliases = youtube_query_aliases_from_contract(contract)
    queries = build_youtube_queries(exercise_name)
    strict_transition_review = exercise_motion_contract_requires_strict_source_review(contract)
    if strict_transition_review:
        queries = [query for query in queries if "shorts" not in query.casefold()]
    completion_mode = normalize_exercise_completion_mode(
        contract.get("completionMode") if isinstance(contract, dict) else None
    )
    mode_suffixes = youtube_query_suffixes_for_completion_mode(completion_mode)
    base_term = quote_youtube_search_term(exercise_name)
    contract_queries = [f"{base_term} {suffix}" for suffix in mode_suffixes]
    if strict_transition_review:
        strict_sequence_suffix = (
            "complete movement start to finish ending in the distinct end position"
            if completion_mode == "distinct_end_state"
            else "complete transition sequence start to finish and return to start"
        )
        contract_queries.insert(0, f"{base_term} {strict_sequence_suffix}")
        queries = [*contract_queries, *queries]
    else:
        queries.extend(contract_queries)
    for alias in aliases:
        alias_term = quote_youtube_search_term(alias)
        queries.extend(
            [
                f"{alias_term} exercise demonstration",
                f"{alias_term} exercise demo full rep",
                f"{alias_term} three quarter view exercise",
                f"{alias_term} side view exercise",
                *[f"{alias_term} {suffix}" for suffix in mode_suffixes],
            ]
        )
    return merge_youtube_queries(queries)


def build_youtube_search_expansion_queries(
    exercise_name: str,
    contract: dict[str, Any] | None,
    *,
    existing_queries: Iterable[str],
    limit: int = 12,
) -> list[str]:
    aliases = [exercise_name, *youtube_query_aliases_from_contract(contract), *generic_youtube_query_aliases(exercise_name)]
    completion_mode = normalize_exercise_completion_mode(
        contract.get("completionMode") if isinstance(contract, dict) else None
    )
    mode_suffixes = youtube_query_suffixes_for_completion_mode(completion_mode)
    queries: list[str] = []
    for alias in aliases:
        alias_term = quote_youtube_search_term(alias)
        queries.extend(
            [
                f"{alias_term} strict form full rep",
                f"{alias_term} full range of motion exercise",
                f"{alias_term} three quarter angle full rep",
                f"{alias_term} continuous reps side angle",
                f"{alias_term} full body exercise demo",
                *[f"{alias_term} {suffix}" for suffix in mode_suffixes],
            ]
        )
    existing_keys = {
        normalize_search_query(strip_youtube_negative_search_terms(query)).casefold()
        for query in existing_queries
    }
    return [
        query
        for query in merge_youtube_queries(queries, limit=limit + len(existing_keys))
        if query.casefold() not in existing_keys
    ][:limit]


def youtube_query_suffixes_for_completion_mode(completion_mode: str | None) -> list[str]:
    if completion_mode == "stable_hold":
        return ["full body static hold demonstration", "isometric hold side view"]
    if completion_mode == "active_travel":
        return ["full body continuous carry demonstration", "continuous travel side view"]
    if completion_mode == "distinct_end_state":
        return ["complete transition start to finish", "full body transition demonstration"]
    if completion_mode == "alternating_pair":
        return ["both sides continuous demonstration", "left right full sequence"]
    if completion_mode in {"return_to_start", "representative_cycle"}:
        return ["one complete repetition start to finish", "full cycle side view"]
    return ["full body continuous demonstration"]


def youtube_query_aliases_from_contract(contract: dict[str, Any] | None) -> list[str]:
    if not exercise_motion_contract_is_usable(contract):
        return []
    return cleaned_contract_string_list(
        contract.get("youtubeQueryAliases"),
        limit=5,
        item_limit=80,
    )


def quote_youtube_search_term(term: str) -> str:
    normalized = re.sub(r"\s+", " ", str(term)).strip()
    if not normalized:
        return ""
    escaped = normalized.replace('"', "")
    return f'"{escaped}"'


def generic_youtube_query_aliases(exercise_name: str) -> list[str]:
    normalized = normalize_exercise_name(exercise_name)
    aliases: list[str] = []
    for prefix in (*YOUTUBE_QUERY_EQUIPMENT_PREFIXES, *YOUTUBE_QUERY_LOAD_PREFIXES):
        normalized_prefix = normalize_exercise_name(prefix)
        if normalized == normalized_prefix:
            continue
        if normalized.startswith(f"{normalized_prefix} "):
            stripped = normalized[len(normalized_prefix) + 1 :].strip()
            if stripped:
                aliases.append(stripped.title())
    aliases.extend(common_youtube_movement_aliases(normalized))
    aliases.extend(equipment_preserving_youtube_query_aliases(exercise_name))
    return aliases


def equipment_preserving_youtube_query_aliases(exercise_name: str) -> list[str]:
    normalized = normalize_exercise_name(exercise_name)
    aliases: list[str] = []
    for equipment_prefix, equipment_aliases in YOUTUBE_QUERY_EQUIPMENT_SYNONYM_GROUPS:
        normalized_prefix = normalize_exercise_name(equipment_prefix)
        if not normalized.startswith(f"{normalized_prefix} "):
            continue
        action = normalized[len(normalized_prefix) + 1 :].strip()
        if not action:
            continue
        aliases.extend(f"{equipment_alias} {action.title()}" for equipment_alias in equipment_aliases)
    return aliases


def planned_query_preserves_target_action(exercise_name: str, query: str) -> bool:
    target_tokens = normalize_exercise_name(exercise_name).split()
    query_tokens = set(normalize_exercise_name(query).split())
    removable_prefix_tokens = {
        token
        for prefix in (*YOUTUBE_QUERY_EQUIPMENT_PREFIXES, *YOUTUBE_QUERY_LOAD_PREFIXES)
        for token in normalize_exercise_name(prefix).split()
    }
    for equipment_prefix, _aliases in YOUTUBE_QUERY_EQUIPMENT_SYNONYM_GROUPS:
        removable_prefix_tokens.update(normalize_exercise_name(equipment_prefix).split())
    action_tokens = [token for token in target_tokens if token not in removable_prefix_tokens]
    return not action_tokens or any(token in query_tokens for token in action_tokens)


def common_youtube_movement_aliases(normalized_exercise_name: str) -> list[str]:
    # Sanctioned name-based exception: these aliases only widen the YouTube
    # search-query vocabulary so common upload titles can be found. They never
    # influence motion logic, validation, or cut policy, which derive from the
    # exercise-motion contract.
    aliases: list[str] = []
    tokens = normalized_exercise_name.split()
    token_set = set(tokens)
    if "cable" in token_set and "crunch" in token_set and ("ab" in token_set or "abs" in token_set):
        aliases.extend(["Cable Crunch", "Kneeling Cable Crunch", "Cable Rope Crunch"])
    if "ab" in token_set and "wheel" in token_set:
        aliases.extend(["Ab Wheel", "Ab Wheel Rollout"])
    if "nordic" in token_set and "curl" in token_set:
        aliases.append("Nordic Curl")
    if "bent" in token_set and "over" in token_set and ("raise" in token_set or "raises" in token_set):
        aliases.extend(
            [
                "Bent Over Rear Delt Raise",
                "Bent Over Reverse Fly",
                "Dumbbell Reverse Fly",
                "Rear Delt Fly",
            ]
        )
    return aliases


def build_youtube_query_exclusion_suffix(exercise_name: str) -> str:
    return ""


def merge_youtube_queries(queries: Iterable[str], *, limit: int | None = None) -> list[str]:
    merged: list[str] = []
    seen: set[str] = set()
    for query in queries:
        normalized = normalize_search_query(strip_youtube_negative_search_terms(query))
        if not normalized:
            continue
        key = normalized.casefold()
        if key in seen:
            continue
        seen.add(key)
        merged.append(normalized)
        if limit is not None and len(merged) >= limit:
            break
    return merged


def normalize_search_query(query: str) -> str:
    normalized = re.sub(r"\s+", " ", str(query)).strip()
    if normalized.startswith(("http://", "https://")):
        return ""
    if len(normalized) <= 180:
        return normalized
    parts = normalized.split()
    trimmed: list[str] = []
    for part in parts:
        candidate = " ".join([*trimmed, part])
        if len(candidate) > 180:
            break
        trimmed.append(part)
    return " ".join(trimmed).strip()


def normalize_generated_youtube_query(query: str, *, exercise_name: str) -> str:
    return normalize_search_query(strip_youtube_negative_search_terms(query))


def strip_youtube_negative_search_terms(query: str) -> str:
    without_quoted_negatives = re.sub(r'(?:(?<=\s)|^)-"[^"]+"', " ", str(query))
    without_negatives = re.sub(r"(?:(?<=\s)|^)-\S+", " ", without_quoted_negatives)
    return re.sub(r"\s+", " ", without_negatives).strip()


def parse_youtube_query_planner_payload(
    raw: str,
    *,
    exercise_name: str,
    max_queries: int,
) -> list[str]:
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        from exercise_motion_pkg.segment_detection import extract_json_object

        extracted = extract_json_object(raw)
        payload = extracted if isinstance(extracted, dict) else {}
    if not isinstance(payload, dict):
        return []
    raw_title_aliases = payload.get("titleAliases")
    raw_queries = payload.get("queries")
    if not isinstance(raw_title_aliases, list):
        raw_title_aliases = []
    if not isinstance(raw_queries, list):
        raw_queries = []
    return merge_youtube_queries(
        [
            normalize_generated_youtube_query(query, exercise_name=exercise_name)
            for query in [*raw_title_aliases, *raw_queries]
            if isinstance(query, str)
        ],
        limit=max(0, max_queries),
    )


class LlamaCppYouTubeQueryPlanner:
    def __init__(
        self,
        settings: YouTubeRankingSettings,
        *,
        shared_ranker: Any | None = None,
    ) -> None:
        self.settings = text_llama_cpp_settings(settings)
        self._shared_ranker = shared_ranker if shared_ranker_matches_settings(shared_ranker, self.settings) else None
        self._owned_ranker: LlamaCppVisionRanker | None = None
        self._ranker_lock = threading.Lock()

    @property
    def _ranker(self) -> Any:
        ranker = self._shared_ranker or self._owned_ranker
        if ranker is None and self._shared_ranker is None:
            with self._ranker_lock:
                if self._owned_ranker is None:
                    self._owned_ranker = LlamaCppVisionRanker(self.settings)
            ranker = self._owned_ranker
        if ranker is None:
            raise RuntimeError("llama.cpp query planner is not initialized.")
        return ranker

    def __call__(
        self,
        exercise: ExerciseEntry,
        base_queries: list[str],
        settings: YouTubeRankingSettings,
        *,
        motion_contract: dict[str, Any] | None = None,
    ) -> list[str]:
        prompt = build_youtube_query_planner_prompt(
            exercise_name=exercise.name,
            base_queries=base_queries,
            max_queries=settings.deepseek_max_queries,
            motion_context=exercise.motion_context,
            motion_contract=motion_contract,
        )
        caption_kwargs: dict[str, Any] = {
            "frame_paths": [],
            "prompt": prompt,
            "max_tokens": capped_llama_cpp_text_tokens(self.settings, cap=QUERY_PLANNER_LLAMA_MAX_TOKENS),
        }
        if callable_accepts_keyword(self._ranker.client.caption_images, "disable_reasoning"):
            caption_kwargs["disable_reasoning"] = True
        if callable_accepts_keyword(self._ranker.client.caption_images, "request_timeout_seconds"):
            caption_kwargs["request_timeout_seconds"] = max(
                1.0,
                float(self.settings.llama_cpp_request_timeout_seconds),
            )
        raw = self._ranker.client.caption_images(**caption_kwargs)
        return parse_youtube_query_planner_payload(
            raw,
            exercise_name=exercise.name,
            max_queries=settings.deepseek_max_queries,
        )

    def close(self, *, force_stop_server: bool = False) -> None:
        if self._owned_ranker is not None:
            self._owned_ranker.close(force_stop_server=force_stop_server)
            self._owned_ranker = None


class DeepSeekYouTubeQueryPlanner:
    def __init__(
        self,
        settings: YouTubeRankingSettings,
        *,
        client: httpx.Client | None = None,
    ) -> None:
        self.settings = settings
        self.api_key = settings.deepseek_api_key or require_api_key(resolve_llm_endpoint())
        self.base_url = settings.deepseek_base_url.rstrip("/")
        self.client = client or httpx.Client(timeout=settings.deepseek_timeout_seconds)
        self._owns_client = client is None

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def __call__(
        self,
        exercise: ExerciseEntry,
        base_queries: list[str],
        settings: YouTubeRankingSettings,
        *,
        motion_contract: dict[str, Any] | None = None,
    ) -> list[str]:
        prompt = build_deepseek_query_planner_prompt(
            exercise_name=exercise.name,
            base_queries=base_queries,
            max_queries=settings.deepseek_max_queries,
            motion_context=exercise.motion_context,
            motion_contract=motion_contract,
        )
        payload = {
            "model": settings.deepseek_model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You generate YouTube search queries for finding clean exercise demo "
                        "source videos for motion extraction. You do not browse or return URLs."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
        }
        if is_deepseek_base_url(self.base_url):
            payload["thinking"] = {"type": "disabled"}
        response = self.client.post(
            chat_completions_url(self.base_url),
            headers={"Authorization": f"Bearer {self.api_key}"},
            json=payload,
        )
        response.raise_for_status()
        data = response.json()
        content = data["choices"][0]["message"]["content"]
        return parse_youtube_query_planner_payload(
            content,
            exercise_name=exercise.name,
            max_queries=settings.deepseek_max_queries,
        )


def build_youtube_query_planner_prompt(
    *,
    exercise_name: str,
    base_queries: list[str],
    max_queries: int,
    motion_context: dict[str, Any] | None = None,
    motion_contract: dict[str, Any] | None = None,
) -> str:
    planning_context = youtube_query_planning_context(
        motion_context=motion_context,
        motion_contract=motion_contract,
    )
    return (
        f"Target exercise: {exercise_name}\n"
        f"Exercise and movement context: {json.dumps(planning_context, ensure_ascii=False)}\n"
        f"Baseline queries already used: {json.dumps(base_queries)}\n"
        f"Return up to {max(1, max_queries)} additional YouTube searches total, split between concise title aliases "
        "and broader queries.\n"
        "Queries should favor videos that are good RECONSTRUCTION inputs: a single person, the whole relevant body "
        "or implement visible, static camera, continuous normal-speed repetitions, no camera cuts, and no "
        "nearby people or obstructions.\n"
        "Do not use '-' exclusion operators or any other negative YouTube search terms.\n"
        "Prefer exact quoted exercise names and exact common aliases. Avoid broad phrases that can match "
        "music, challenges, tutorials, commentary, or general workouts.\n"
        "Translate the requested movement into common coach, athlete, or gym terminology when the literal "
        "database name is unlikely to be used in video titles. Preserve the required equipment, body position, "
        "support mode, and meaningful variant qualifiers.\n"
        "Put the shortest natural title-style names in titleAliases, replacing "
        "database wording with common exercise and equipment synonyms where appropriate. Do not add source-quality "
        "suffixes to that first query. Use later queries for established coaching phrases or alternate common names. "
        "When both the equipment noun and action wording have common alternatives, cover both kinds of vocabulary "
        "across the returned queries instead of repeating one phrase.\n"
        "Before composing the response, identify the equipment phrase, the action phrase, and any distinctive variant "
        "term in the target. Replace a phrase only when you know an established domain synonym for it. Preserve an "
        "unfamiliar or specialized variant term across queries while varying known equipment or coaching-context terms. "
        "Never invent a title alias by converting a movement name into a literal anatomical description such as hip lift, "
        "arm movement, leg push, or standing pedal. It is valid to change only the equipment or domain wording when the "
        "action term is the distinctive searchable name.\n"
        "Every returned query must introduce at least one established movement alias or coaching phrase that "
        "does not appear in the target exercise name. Merely adding source-quality words such as demo, proper "
        "form, full rep, side view, single person, static camera, continuous motion, or no cuts is not an "
        "additional query. Return fewer queries or an empty list when no genuine terminology alternative exists.\n"
        "Examples of terminology translation: an indoor exercise bike may be called a spinning bike or stationary "
        "bike, while standing cycling may be called out-of-saddle cycling or a standing climb; rear-foot-elevated "
        "split squat is commonly called a Bulgarian split squat. "
        "Use examples only when their meaning and equipment match the target.\n"
        "If the target is a basic exercise name, generate queries for the basic/common version only. Do not add "
        "extra qualifier terms for grip, range, assistance, loading, machine/support style, angle, body position, "
        "side, limb count, tempo, or partial-only execution unless the target exercise already includes that qualifier.\n"
        "titleAliases must contain only compact names that could plausibly be a video title, without words such as "
        "demo, form, view, full rep, tutorial, or workout. Do not return URLs. Return JSON only: "
        "{\"titleAliases\": [\"...\"], \"queries\": [\"...\"]}."
    )


def build_deepseek_query_planner_prompt(
    *,
    exercise_name: str,
    base_queries: list[str],
    max_queries: int,
    motion_context: dict[str, Any] | None = None,
    motion_contract: dict[str, Any] | None = None,
) -> str:
    return build_youtube_query_planner_prompt(
        exercise_name=exercise_name,
        base_queries=base_queries,
        max_queries=max_queries,
        motion_context=motion_context,
        motion_contract=motion_contract,
    )


def youtube_query_planning_context(
    *,
    motion_context: dict[str, Any] | None,
    motion_contract: dict[str, Any] | None,
) -> dict[str, Any]:
    context = motion_context if isinstance(motion_context, dict) else {}
    contract = motion_contract if isinstance(motion_contract, dict) else {}
    contract = exercise_motion_contract_for_prompt(contract) or contract
    planning = {
        "primaryEquipment": context.get("primaryEquipment"),
        "requiredAccessories": context.get("requiredAccessories"),
        "exerciseType": context.get("exerciseType"),
        "movementType": contract.get("movementType"),
        "completionMode": contract.get("completionMode"),
        "validStartState": contract.get("validStartState"),
        "validEndState": contract.get("validEndState"),
        "requiredPhases": contract.get("requiredPhases"),
        "mustBeVisibleRegions": contract.get("mustBeVisibleRegions"),
        "bodySupportRequirements": contract.get("bodySupportRequirements"),
        "existingAliases": contract.get("youtubeQueryAliases"),
    }
    return {key: value for key, value in planning.items() if value is not None}


def parse_deepseek_query_payload(raw: str, *, max_queries: int) -> list[str]:
    return parse_youtube_query_planner_payload(
        raw,
        exercise_name="",
        max_queries=max_queries,
    )


def search_youtube(
    query: str,
    results_per_query: int,
    *,
    timeout_seconds: float = DEFAULT_YOUTUBE_SEARCH_TIMEOUT_SECONDS,
    cookies_path: Path | None = None,
    cache_dir: Path | None = None,
    speculative: bool = False,
) -> list[YouTubeCandidate]:
    query = normalize_search_query(strip_youtube_negative_search_terms(query))
    if not query:
        return []
    resolved_cookies_path: Path | None = None
    if cookies_path is not None:
        resolved_cookies_path = cookies_path.expanduser().resolve()
        if not resolved_cookies_path.exists():
            raise FileNotFoundError(f"YouTube cookies file not found: {resolved_cookies_path}")
    fresh_cached_info = load_cached_youtube_search_info(
        cache_dir,
        query=query,
        results_per_query=results_per_query,
        max_age_seconds=YOUTUBE_SEARCH_CACHE_FRESH_SECONDS,
    )
    cached_variant_candidates = merge_youtube_candidate_lists(
        *[
            parse_yt_dlp_search_results(info)
            for info in load_cached_youtube_search_variants(
                cache_dir,
                query=query,
                max_age_seconds=YOUTUBE_SEARCH_CACHE_STALE_FALLBACK_SECONDS,
            )
        ]
    )
    if fresh_cached_info is not None:
        return merge_youtube_candidate_lists(
            cached_variant_candidates,
            parse_yt_dlp_search_results(fresh_cached_info),
        )[: max(1, results_per_query)]
    stale_cached_info = load_cached_youtube_search_info(
        cache_dir,
        query=query,
        results_per_query=results_per_query,
        max_age_seconds=YOUTUBE_SEARCH_CACHE_STALE_FALLBACK_SECONDS,
    )

    with tempfile.TemporaryDirectory(prefix="exercise-motion-youtube-search-") as temporary_dir:
        command = [
            sys.executable,
            "-m",
            "yt_dlp",
            *(["--force-ipv4"] if _youtube_ipv4_fallback() else []),
            "--dump-single-json",
            "--flat-playlist",
            "--skip-download",
            "--ignore-errors",
            "--no-warnings",
            "--socket-timeout",
            "12",
            "--retries",
            "1",
            "--extractor-retries",
            "1",
        ]
        if resolved_cookies_path is not None:
            isolated_cookies_path = Path(temporary_dir) / "cookies.txt"
            shutil.copy2(resolved_cookies_path, isolated_cookies_path)
            command += ["--cookies", str(isolated_cookies_path)]
        command.append(f"ytsearch{max(1, results_per_query)}:{query}")
        for attempt in range(1, YOUTUBE_SEARCH_MAX_ATTEMPTS + 1):
            try:
                with InterProcessFileLock(
                    Path(tempfile.gettempdir()) / "myworkoutassistant-youtube-search.lock",
                    stage="youtube_search",
                    timeout_seconds=0 if speculative else YOUTUBE_SEARCH_LOCK_TIMEOUT_SECONDS,
                    stale_after_seconds=YOUTUBE_SEARCH_LOCK_STALE_SECONDS,
                ):
                    completed = subprocess.run(
                        command,
                        check=False,
                        capture_output=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=timeout_seconds,
                    )
            except subprocess.TimeoutExpired as exc:
                if stale_cached_info is not None:
                    return merge_youtube_candidate_lists(
                        cached_variant_candidates, parse_yt_dlp_search_results(stale_cached_info)
                    )[:max(1, results_per_query)]
                raise YouTubeSearchError(
                    query,
                    "yt-dlp timed out while searching YouTube.",
                    transient=True,
                ) from exc
            if completed.returncode == 0:
                break
            error = truncate_text(completed.stderr or completed.stdout or "yt-dlp failed", 400)
            transient = youtube_search_error_is_transient(error)
            if speculative or not transient or attempt >= YOUTUBE_SEARCH_MAX_ATTEMPTS:
                if transient and stale_cached_info is not None:
                    return merge_youtube_candidate_lists(
                        cached_variant_candidates,
                        parse_yt_dlp_search_results(stale_cached_info),
                    )[: max(1, results_per_query)]
                raise YouTubeSearchError(query, error, transient=transient)
            time.sleep(youtube_search_retry_delay_seconds(attempt))
    try:
        info = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise YouTubeSearchError(query, f"yt-dlp returned invalid JSON: {exc}") from exc
    write_youtube_search_cache(
        cache_dir,
        query=query,
        results_per_query=results_per_query,
        info=info,
    )
    return merge_youtube_candidate_lists(
        cached_variant_candidates,
        parse_yt_dlp_search_results(info),
    )[: max(1, results_per_query)]


def youtube_search_retry_delay_seconds(attempt: int) -> float:
    exponential_delay = min(
        YOUTUBE_SEARCH_RETRY_MAX_DELAY_SECONDS,
        YOUTUBE_SEARCH_RETRY_BASE_DELAY_SECONDS * (2 ** max(0, attempt - 1)),
    )
    jitter = random.uniform(0.0, exponential_delay * YOUTUBE_SEARCH_RETRY_JITTER_RATIO)
    return exponential_delay + jitter


def youtube_search_cache_path(
    cache_dir: Path | None,
    *,
    query: str,
    results_per_query: int,
) -> Path | None:
    if cache_dir is None:
        return None
    cache_key = json.dumps(
        {
            "query": normalize_search_query(query),
            "resultsPerQuery": max(1, int(results_per_query)),
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    digest = hashlib.sha256(cache_key.encode("utf-8")).hexdigest()[:24]
    return cache_dir.expanduser().resolve() / "search-results" / f"{digest}.json"


def load_cached_youtube_search_info(
    cache_dir: Path | None,
    *,
    query: str,
    results_per_query: int,
    max_age_seconds: float,
) -> dict[str, Any] | None:
    cache_path = youtube_search_cache_path(
        cache_dir,
        query=query,
        results_per_query=results_per_query,
    )
    if cache_path is None or not cache_path.exists():
        return None
    try:
        cached = json.loads(cache_path.read_text(encoding="utf-8"))
        cached_at = float(cached.get("cachedAtEpochSeconds") or 0.0)
        age_seconds = max(0.0, time.time() - cached_at)
        info = cached.get("info")
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return None
    if (
        cached.get("schemaVersion") != YOUTUBE_SEARCH_CACHE_SCHEMA_VERSION
        or age_seconds > max(0.0, max_age_seconds)
        or not isinstance(info, dict)
    ):
        return None
    return info


def load_cached_youtube_search_variants(
    cache_dir: Path | None,
    *,
    query: str,
    max_age_seconds: float,
) -> list[dict[str, Any]]:
    """Return every cached result depth for a query, shallow results first.

    YouTube search responses are not monotonic: requesting more results can
    omit highly relevant videos returned by a shallower request. Retaining all
    observed depths prevents a later broad search from forgetting a source.
    """
    if cache_dir is None:
        return []
    search_cache_dir = cache_dir.expanduser().resolve() / "search-results"
    if not search_cache_dir.is_dir():
        return []
    normalized_query = normalize_search_query(query)
    cache_key = str(search_cache_dir)
    with _YOUTUBE_SEARCH_CACHE_INDEX_LOCK:
        index = _YOUTUBE_SEARCH_CACHE_INDEX.get(cache_key)
        if index is None:
            index = {}
            for cache_path in search_cache_dir.glob("*.json"):
                try:
                    cached = json.loads(cache_path.read_text(encoding="utf-8"))
                    cached_query = normalize_search_query(str(cached.get("query") or ""))
                except (OSError, TypeError, ValueError, json.JSONDecodeError):
                    continue
                if cached_query:
                    index.setdefault(cached_query, []).append(cached)
            _YOUTUBE_SEARCH_CACHE_INDEX[cache_key] = index
        cached_variants = list(index.get(normalized_query, []))
    variants: list[tuple[int, dict[str, Any]]] = []
    for cached in cached_variants:
        try:
            cached_at = float(cached.get("cachedAtEpochSeconds") or 0.0)
            result_depth = max(1, int(cached.get("resultsPerQuery") or 1))
            info = cached.get("info")
        except (TypeError, ValueError):
            continue
        if (
            cached.get("schemaVersion") == YOUTUBE_SEARCH_CACHE_SCHEMA_VERSION
            and max(0.0, time.time() - cached_at) <= max(0.0, max_age_seconds)
            and isinstance(info, dict)
        ):
            variants.append((result_depth, info))
    return [info for _, info in sorted(variants, key=lambda item: item[0])]


def merge_youtube_candidate_lists(*candidate_lists: list[YouTubeCandidate]) -> list[YouTubeCandidate]:
    merged: list[YouTubeCandidate] = []
    seen: set[str] = set()
    for candidates in candidate_lists:
        for candidate in candidates:
            key = candidate.key()
            if key in seen:
                continue
            seen.add(key)
            merged.append(candidate)
    return merged


def write_youtube_search_cache(
    cache_dir: Path | None,
    *,
    query: str,
    results_per_query: int,
    info: dict[str, Any],
) -> None:
    cache_path = youtube_search_cache_path(
        cache_dir,
        query=query,
        results_per_query=results_per_query,
    )
    if cache_path is None:
        return
    payload = {
        "schemaVersion": YOUTUBE_SEARCH_CACHE_SCHEMA_VERSION,
        "cachedAtEpochSeconds": time.time(),
        "query": normalize_search_query(query),
        "resultsPerQuery": max(1, int(results_per_query)),
        "info": info,
    }
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = cache_path.with_name(
            f".{cache_path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
        )
        temporary_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary_path, cache_path)
        cache_key = str(cache_path.parent)
        with _YOUTUBE_SEARCH_CACHE_INDEX_LOCK:
            index = _YOUTUBE_SEARCH_CACHE_INDEX.get(cache_key)
            if index is not None:
                normalized_query = normalize_search_query(query)
                prior = [
                    item
                    for item in index.get(normalized_query, [])
                    if int(item.get("resultsPerQuery") or 1) != max(1, int(results_per_query))
                ]
                index[normalized_query] = [*prior, payload]
    except OSError:
        # Search caching is an optimization. A read-only or unavailable cache
        # directory must not turn a successful YouTube request into a failure.
        return


def youtube_search_error_is_transient(error: str) -> bool:
    normalized = error.casefold()
    return any(
        marker in normalized
        for marker in (
            "http error 403",
            "http error 429",
            "too many requests",
            "temporarily unavailable",
            "failed to establish a new connection",
            "connection refused",
            "connection reset",
            "network is unreachable",
            "winerror 10013",
        )
    )


def parse_yt_dlp_search_results(info: dict[str, Any]) -> list[YouTubeCandidate]:
    entries = info.get("entries") if isinstance(info, dict) else None
    if not isinstance(entries, list):
        return []
    candidates: list[YouTubeCandidate] = []
    for entry in entries:
        if isinstance(entry, dict):
            candidates.append(candidate_from_yt_dlp_entry(entry))
    return candidates


def select_evenly_spaced_review_windows(windows: list[Any], max_windows: int | None) -> list[Any]:
    if max_windows is None or max_windows <= 0 or len(windows) <= max_windows:
        return windows
    if max_windows == 1:
        return [windows[len(windows) // 2]]
    indexes = {
        round(index * (len(windows) - 1) / (max_windows - 1))
        for index in range(max_windows)
    }
    return [windows[index] for index in sorted(indexes)]


def select_review_windows_by_budget(
    windows: list[PreparedReviewWindow],
    max_windows: int | None,
) -> list[PreparedReviewWindow]:
    if max_windows is None or max_windows <= 0 or len(windows) <= max_windows:
        return reindex_review_windows(windows)
    pose_windows = [window for window in windows if window.source == "pose_prefilter"]
    motion_windows = [window for window in windows if window.source == "motion_interval"]
    coverage_windows = [
        window
        for window in windows
        if window.source not in {"pose_prefilter", "motion_interval"}
    ]
    selected = [*pose_windows[:max_windows]]
    remaining = max(0, max_windows - len(selected))
    selected.extend(motion_windows[:remaining])
    remaining = max(0, max_windows - len(selected))
    selected.extend(coverage_windows[:remaining])
    if len(selected) < max_windows:
        selected_keys = {(round(window.start_seconds, 3), round(window.end_seconds, 3)) for window in selected}
        selected.extend(
            window
            for window in windows
            if (round(window.start_seconds, 3), round(window.end_seconds, 3)) not in selected_keys
        )
    return reindex_review_windows(selected[:max_windows])


def review_window_source_for_motion_intervals(window: Any, motion_intervals: list[Any]) -> str:
    for interval in motion_intervals:
        overlap_start = max(float(window.start_seconds), float(interval.start_seconds))
        overlap_end = min(float(window.end_seconds), float(interval.end_seconds))
        if overlap_end > overlap_start:
            return "motion_interval"
    return "timeline_coverage"


def pose_prefilter_review_windows_for_candidate(
    candidate: YouTubeCandidate,
    *,
    duration_seconds: float,
    min_window_seconds: float | None = None,
) -> list[PreparedReviewWindow]:
    payload = candidate.vision_payload if isinstance(candidate.vision_payload, dict) else {}
    pose_payload = payload.get("posePrefilter") if isinstance(payload, dict) else None
    if not isinstance(pose_payload, dict):
        return []
    valid_chunks = pose_payload.get("validChunks")
    if not isinstance(valid_chunks, list):
        return []
    windows: list[PreparedReviewWindow] = []
    seen: set[tuple[float, float]] = set()
    for item in valid_chunks:
        if not isinstance(item, dict):
            continue
        start = coerce_float(item.get("startSeconds"))
        end = coerce_float(item.get("endSeconds"))
        if start is None or end is None:
            continue
        start = max(0.0, min(duration_seconds, start))
        end = max(0.0, min(duration_seconds, end))
        if end <= start:
            continue
        requested_duration = min(
            duration_seconds,
            max(end - start, float(min_window_seconds or 0.0)),
        )
        if requested_duration > end - start + 1e-6:
            center = (start + end) * 0.5
            start = max(0.0, min(duration_seconds - requested_duration, center - requested_duration * 0.5))
            end = start + requested_duration
        key = (round(start, 3), round(end, 3))
        if key in seen:
            continue
        seen.add(key)
        windows.append(
            PreparedReviewWindow(
                index=len(windows),
                start_seconds=start,
                end_seconds=end,
                source="pose_prefilter",
            )
        )
    return windows


def explicit_source_review_window(
    candidate: YouTubeCandidate,
    *,
    duration_seconds: float,
) -> list[PreparedReviewWindow]:
    """Prefer a retained, explicitly selected source interval without widening it."""
    hint = candidate.source_window_hint
    if not isinstance(hint, dict):
        return []
    start = coerce_float(hint.get("startSeconds"))
    end = coerce_float(hint.get("endSeconds"))
    if (
        start is None
        or end is None
        or start < 0.0
        or end <= start
        or end > duration_seconds + 1e-3
    ):
        return []
    return [
        PreparedReviewWindow(
            index=0,
            start_seconds=start,
            end_seconds=min(end, duration_seconds),
            source="explicit_source_window",
        )
    ]


def prepend_preferred_review_windows(
    preferred: list[PreparedReviewWindow],
    windows: list[PreparedReviewWindow],
) -> list[PreparedReviewWindow]:
    if not preferred:
        return reindex_review_windows(windows)
    merged = list(preferred)
    for window in windows:
        if any(review_windows_substantially_overlap(window, existing) for existing in merged):
            continue
        merged.append(window)
    return reindex_review_windows(merged)


def review_windows_substantially_overlap(
    left: PreparedReviewWindow,
    right: PreparedReviewWindow,
    *,
    min_ratio: float = 0.85,
) -> bool:
    overlap_start = max(left.start_seconds, right.start_seconds)
    overlap_end = min(left.end_seconds, right.end_seconds)
    overlap = max(0.0, overlap_end - overlap_start)
    if overlap <= 0.0:
        return False
    shorter = max(1e-6, min(left.end_seconds - left.start_seconds, right.end_seconds - right.start_seconds))
    return overlap / shorter >= min_ratio




def reindex_review_windows(windows: list[PreparedReviewWindow]) -> list[PreparedReviewWindow]:
    return [
        PreparedReviewWindow(
            index=index,
            start_seconds=window.start_seconds,
            end_seconds=window.end_seconds,
            source=window.source,
        )
        for index, window in enumerate(windows)
    ]


def candidate_from_yt_dlp_entry(entry: dict[str, Any]) -> YouTubeCandidate:
    video_id = as_optional_string(entry.get("id") or entry.get("display_id"))
    url = as_optional_string(entry.get("webpage_url") or entry.get("url"))
    if url and url.startswith("http"):
        resolved_url = url
    elif video_id:
        resolved_url = f"https://www.youtube.com/watch?v={video_id}"
    else:
        resolved_url = str(url or "")
    thumbnails = entry.get("thumbnails")
    thumbnail = None
    if isinstance(thumbnails, list) and thumbnails:
        last = thumbnails[-1]
        if isinstance(last, dict):
            thumbnail = as_optional_string(last.get("url"))
    return YouTubeCandidate(
        url=resolved_url,
        video_id=video_id,
        title=as_optional_string(entry.get("title")) or "",
        channel=as_optional_string(entry.get("channel") or entry.get("uploader")),
        duration_seconds=as_optional_int(entry.get("duration")),
        view_count=as_optional_int(entry.get("view_count")),
        upload_date=as_optional_string(entry.get("upload_date")),
        description_snippet=truncate_text(as_optional_string(entry.get("description")) or "", 260),
        thumbnail=thumbnail or as_optional_string(entry.get("thumbnail")),
    )


def as_optional_string(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def prepare_candidate_for_review(
    exercise: ExerciseEntry,
    candidate: YouTubeCandidate,
    *,
    min_duration_seconds: int,
    max_duration_seconds: int,
) -> YouTubeCandidate:
    del exercise
    duration_reason = candidate_duration_rejection_reason(
        candidate,
        min_duration_seconds=min_duration_seconds,
        max_duration_seconds=max_duration_seconds,
    )
    return replace_candidate(
        candidate,
        final_score=0.0,
        status="rejected",
        score_reasons=[] if duration_reason is None else [duration_reason],
    )


def candidate_duration_rejection_reason(
    candidate: YouTubeCandidate,
    *,
    min_duration_seconds: int,
    max_duration_seconds: int,
) -> str | None:
    duration = candidate.duration_seconds
    if duration is None:
        return None
    if min_duration_seconds > 0 and duration < min_duration_seconds:
        return "duration_too_short"
    # Long videos are more expensive to scan, but can still contain an ideal
    # short movement window. Duration remains a ranking signal below; it must
    # not prevent pose/vision window discovery entirely.
    return None


def candidate_is_duration_eligible_for_review(
    candidate: YouTubeCandidate,
    settings: YouTubeRankingSettings,
) -> bool:
    return (
        candidate_duration_rejection_reason(
            candidate,
            min_duration_seconds=settings.min_duration_seconds,
            max_duration_seconds=settings.max_duration_seconds,
        )
        is None
    )


def vision_review_priority_score(
    candidate: YouTubeCandidate,
    *,
    min_duration_seconds: int,
    max_duration_seconds: int,
) -> float:
    score = 0.5
    duration = candidate.duration_seconds
    if duration is None:
        score -= 0.04
    elif duration < min_duration_seconds:
        score -= 0.45
    elif duration <= 60:
        score += 0.22
    elif duration <= max_duration_seconds:
        score += 0.10
    elif duration <= max_duration_seconds * 2:
        score -= 0.02
    elif duration <= max_duration_seconds * 5:
        score -= 0.12
    else:
        score -= 0.30
    if has_source_quality_demoter(candidate.score_reasons):
        score -= 0.35
    return clamp_score(score)


MOTION_SOURCE_TITLE_CUES: tuple[tuple[str, float], ...] = (
    ("single person", 0.25),
    ("one person", 0.20),
    ("full body", 0.20),
    ("exercise demonstration", 0.15),
    ("exercise demo", 0.15),
    ("proper form", 0.10),
    ("full rep", 0.10),
)

# Explicit movement-changing qualifiers are deterministic identity evidence. The
# semantic model still handles context, but repeated stochastic reviews must not
# reverse an obvious qualifier that is absent from the requested exercise name.
MOVEMENT_VARIANT_TITLE_QUALIFIERS: tuple[str, ...] = (
    "assisted",
    "assistance",
    "band assisted",
    "partner assisted",
    "eccentric",
    "eccentric only",
    "negative",
    "negatives",
    "progression",
    "regression",
    "rotation",
    "rotational",
    "twist",
    "partial",
    "quarter",
    "half rep",
    "single arm",
    "single leg",
    "alternating",
    "incline",
    "decline",
    "seated",
    "standing",
    "supported",
    "unsupported",
    "kneeling",
    "on bench",
    "with belt",
    "swiss ball",
    "stability ball",
    "smith machine",
    "close grip",
    "wide grip",
)
SEMANTIC_PRESENTATION_CONTEXT_TERMS = {
    "beginner",
    "beginners",
    "class",
    "demo",
    "demonstration",
    "group class",
    "group cycle class",
    "guide",
    "instruction",
    "instructional",
    "exercises",
    "learn the moves",
    "proper form",
    "series",
    "technique",
    "tutorial",
    "workout",
}

# An unqualified exercise name denotes its conventional form. Text models
# sometimes repeat that conventional posture as though it were an added
# variant (for example, "standing" for a plain barbell curl). These terms are
# compatible only when the target itself does not request a different posture.
SEMANTIC_DEFAULT_POSTURE_TERMS = {"standing"}
SEMANTIC_EXPLICIT_POSTURE_TERMS = {
    "seated",
    "lying",
    "supine",
    "prone",
    "kneeling",
    "hanging",
}


def unrequested_title_variant_terms(exercise_name: str, candidate_title: str) -> list[str]:
    target = f" {normalize_exercise_name(exercise_name)} "
    title = f" {normalize_exercise_name(candidate_title)} "
    if not target.strip() or not title.strip():
        return []
    # Negated anti-rotation labels must not match the positive "rotation(al)" qualifier.
    masked_title = title.replace(" anti rotational ", " ").replace(" anti rotation ", " ")
    return [
        qualifier
        for qualifier in MOVEMENT_VARIANT_TITLE_QUALIFIERS
        if f" {qualifier} " in (masked_title if qualifier in {"rotation", "rotational"} else title)
        and f" {qualifier} " not in target
    ]


def candidate_motion_source_priority_score(candidate_title: str) -> float:
    """Prefer titles that already look like reconstruction-friendly demos."""
    title = normalize_exercise_name(candidate_title)
    if not title:
        return 0.0
    score = 0.0
    for cue, weight in MOTION_SOURCE_TITLE_CUES:
        if cue in title:
            score += weight
    return clamp_score(score)


def candidate_title_identity_priority_score(exercise_name: str, candidate_title: str) -> float:
    """Prefer literal target titles before spending model time on nearby variants."""
    target = normalize_exercise_name(exercise_name)
    title = normalize_exercise_name(candidate_title)
    if not target or not title:
        return 0.0
    target_tokens = target.split()
    title_tokens = title.split()
    unrequested_partial_tokens = {"partial", "quarter"}.intersection(title_tokens).difference(target_tokens)
    if "half" in title_tokens and "half" not in target_tokens and "full" not in title_tokens:
        unrequested_partial_tokens.add("half")
    partial_execution_cap = 0.35 if unrequested_partial_tokens else 1.0
    if title == target or title.startswith(f"{target} "):
        return partial_execution_cap
    phrase_match = re.search(rf"(?<![a-z0-9]){re.escape(target)}(?![a-z0-9])", title)
    if phrase_match is not None:
        leading_token_count = len(title[: phrase_match.start()].split())
        return min(
            max(0.80, 0.95 - min(0.15, leading_token_count * 0.03)),
            partial_execution_cap,
        )

    if not target_tokens or not title_tokens:
        return 0.0
    title_token_set = set(title_tokens)
    matched_count = sum(1 for token in target_tokens if token in title_token_set)
    coverage = matched_count / len(target_tokens)
    precision = matched_count / len(title_tokens)
    return min(
        clamp_score((coverage * 0.70) + (precision * 0.30)),
        partial_execution_cap,
    )
def rank_youtube_review_pool(
    exercise: ExerciseEntry,
    candidates: list[YouTubeCandidate],
    settings: YouTubeRankingSettings,
) -> list[YouTubeCandidate]:
    indexed_candidates = apply_source_outcome_priors(candidates, settings)
    return sorted(
        select_review_candidate_pool(indexed_candidates, settings),
        key=lambda candidate: (
            candidate_source_outcome_prior_score(candidate),
            candidate_title_identity_priority_score(exercise.name, candidate.title),
            candidate_motion_source_priority_score(candidate.title),
            vision_review_priority_score(
                candidate,
                min_duration_seconds=settings.min_duration_seconds,
                max_duration_seconds=settings.max_duration_seconds,
            ),
            candidate.view_count or 0,
        ),
        reverse=True,
    )


def candidate_source_outcome_prior_score(candidate: YouTubeCandidate) -> float:
    payload = candidate.vision_payload if isinstance(candidate.vision_payload, dict) else {}
    prior = payload.get("sourceOutcomePrior") if isinstance(payload, dict) else None
    score = coerce_float(prior.get("score")) if isinstance(prior, dict) else None
    return max(-1.0, min(1.0, score)) if score is not None else 0.0


def apply_source_outcome_priors(
    candidates: Iterable[YouTubeCandidate],
    settings: YouTubeRankingSettings,
) -> list[YouTubeCandidate]:
    candidates = list(candidates)
    if settings.source_outcome_index is None:
        return candidates
    index = load_source_outcome_index(settings.source_outcome_index)
    annotated: list[YouTubeCandidate] = []
    for candidate in candidates:
        prior = source_outcome_prior(
            index,
            video_id=candidate.video_id,
            url=candidate.url,
            channel=candidate.channel,
        )
        payload = dict(candidate.vision_payload) if isinstance(candidate.vision_payload, dict) else {}
        payload["sourceOutcomePrior"] = prior
        reasons = list(candidate.score_reasons)
        if int(prior["sourceAttempts"]) > 0:
            reasons.append("source_outcome_video_prior")
        elif int(prior["channelAttempts"]) >= 3:
            reasons.append("source_outcome_channel_prior")
        annotated.append(
            replace_candidate(
                candidate,
                score_reasons=dedupe_reasons(reasons),
                vision_payload=payload,
            )
        )
    return annotated




def replace_candidate(candidate: YouTubeCandidate, **changes: Any) -> YouTubeCandidate:
    payload = {
        "url": candidate.url,
        "video_id": candidate.video_id,
        "title": candidate.title,
        "channel": candidate.channel,
        "duration_seconds": candidate.duration_seconds,
        "view_count": candidate.view_count,
        "upload_date": candidate.upload_date,
        "description_snippet": candidate.description_snippet,
        "thumbnail": candidate.thumbnail,
        "vision_score": candidate.vision_score,
        "final_score": candidate.final_score,
        "status": candidate.status,
        "score_reasons": list(candidate.score_reasons),
        "vision_payload": candidate.vision_payload,
        "source_window_hint": candidate.source_window_hint,
        "source_video_path": candidate.source_video_path,
        "source_window_attempt_index": candidate.source_window_attempt_index,
    }
    payload.update(changes)
    return YouTubeCandidate(**payload)


def pose_prefilter_has_hard_reject_issue(pose_payload: dict[str, Any]) -> bool:
    return any(issue in POSE_PREFILTER_HARD_REJECT_ISSUES for issue in pose_prefilter_blocking_issues(pose_payload))


def pose_prefilter_hard_reject_reasons(pose_payload: dict[str, Any]) -> list[str]:
    issues = [
        issue
        for issue in pose_prefilter_blocking_issues(pose_payload)
        if issue in POSE_PREFILTER_HARD_REJECT_ISSUES
    ]
    if not issues:
        return []
    return dedupe_reasons(
        [
            "pose_prefilter_hard_reject",
            *[f"pose_prefilter_{issue}_hard_reject" for issue in issues],
        ]
    )


def candidate_has_pose_prefilter_hard_reject(candidate: YouTubeCandidate) -> bool:
    payload = candidate.vision_payload if isinstance(candidate.vision_payload, dict) else {}
    pose_payload = payload.get("posePrefilter") if isinstance(payload, dict) else None
    return isinstance(pose_payload, dict) and pose_prefilter_has_hard_reject_issue(pose_payload)


def candidate_pose_prefilter_hard_reject_reasons(candidate: YouTubeCandidate) -> list[str]:
    payload = candidate.vision_payload if isinstance(candidate.vision_payload, dict) else {}
    pose_payload = payload.get("posePrefilter") if isinstance(payload, dict) else None
    if not isinstance(pose_payload, dict):
        return []
    return pose_prefilter_hard_reject_reasons(pose_payload)


def capped_llama_cpp_text_tokens(settings: YouTubeRankingSettings, *, cap: int = TEXT_ONLY_LLAMA_MAX_TOKENS) -> int:
    return max(1, min(max(1, settings.llama_cpp_n_predict), max(1, cap)))


def append_youtube_discovery_progress(
    path: Path,
    *,
    event: str,
    started_at: float,
    exercise: ExerciseEntry | None = None,
    **payload: Any,
) -> None:
    row: dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "elapsedSeconds": round_elapsed(time.monotonic() - started_at),
        "event": event,
    }
    if exercise is not None:
        row.update(
            {
                "exerciseId": exercise.exercise_id,
                "exerciseName": exercise.name,
                "exerciseSlug": exercise.slug,
            }
        )
    row.update(payload)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def select_review_candidate_pool(
    candidates: list[YouTubeCandidate],
    settings: YouTubeRankingSettings,
) -> list[YouTubeCandidate]:
    return [
        candidate
        for candidate in candidates
        if candidate_duration_rejection_reason(
            candidate,
            min_duration_seconds=settings.min_duration_seconds,
            max_duration_seconds=settings.max_duration_seconds,
        )
        is None
    ]


def sum_candidate_vision_payload_number(exercise_payloads: list[dict[str, Any]], key: str) -> float:
    total = 0.0
    for exercise in exercise_payloads:
        candidates = exercise.get("candidates")
        if not isinstance(candidates, list):
            continue
        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            payload = candidate.get("visionPayload")
            if not isinstance(payload, dict):
                continue
            value = payload.get(key)
            if isinstance(value, (int, float)):
                total += float(value)
    return total


def status_for_score(score: float) -> str:
    if score >= 0.68:
        return "recommended"
    if score >= 0.35:
        return "candidate"
    return "rejected"


def compose_final_score(vision_score: float | None) -> float:
    if vision_score is None:
        return 0.0
    return clamp_score(vision_score)


def apply_source_quality_caps(score: float, reasons: list[str]) -> tuple[float, list[str]]:
    capped = clamp_score(score)
    cap_reasons: list[str] = []
    if any(is_unrequested_variant_reason(reason) for reason in reasons):
        capped = min(capped, SOURCE_VARIANT_CAP)
        cap_reasons.append("unrequested_variant_source_cap")
    for reason, cap in SOURCE_ATTEMPT_REASON_CAPS.items():
        if reason in reasons:
            capped = min(capped, cap)
            cap_reasons.append("max_or_competition_attempt_source_cap")
            break
    for reason, (cap, cap_reason) in POSE_QUALITY_REASON_CAPS.items():
        if reason in reasons:
            capped = min(capped, cap)
            cap_reasons.append(cap_reason)
            break
    return capped, cap_reasons


def is_unrequested_variant_reason(reason: str) -> bool:
    return reason.startswith("unrequested_") and reason.endswith("_variant_penalty")


def has_source_quality_demoter(reasons: list[str]) -> bool:
    return (
        any(is_unrequested_variant_reason(reason) for reason in reasons)
        or any(reason in SOURCE_ATTEMPT_REASON_CAPS for reason in reasons)
        or any(reason in POSE_QUALITY_REASON_CAPS for reason in reasons)
        or "unrequested_variant_source_cap" in reasons
        or "max_or_competition_attempt_source_cap" in reasons
        or "borderline_full_body_frame_source_cap" in reasons
    )


def youtube_candidate_source_gate_reasons(candidate: YouTubeCandidate) -> list[str]:
    payload = candidate.vision_payload if isinstance(candidate.vision_payload, dict) else None
    if not isinstance(payload, dict):
        return []
    from exercise_motion_pkg.bake_and_rank import RankedCandidate, evaluate_source_candidate_gate

    gate = evaluate_source_candidate_gate(
        RankedCandidate(
            exercise_index=0,
            candidate_rank=0,
            exercise_id=candidate.video_id or "discovery",
            exercise_name=candidate.title,
            exercise_slug="discovery",
            candidate=candidate.to_manifest_dict(),
        )
    )
    if bool(gate.get("passed")):
        return []
    return [str(reason) for reason in gate.get("reasons") or [] if str(reason).strip()]


def youtube_candidate_first_attempt_readiness(candidate: YouTubeCandidate) -> dict[str, Any]:
    from exercise_motion_pkg.bake_and_rank import (
        RankedCandidate,
        first_attempt_readiness_assessment,
    )

    return first_attempt_readiness_assessment(
        RankedCandidate(
            exercise_index=0,
            candidate_rank=0,
            exercise_id=candidate.video_id or "discovery",
            exercise_name=candidate.title,
            exercise_slug="discovery",
            candidate=candidate.to_manifest_dict(),
        )
    )


def demote_candidates_failing_source_gate(
    ranked: list[YouTubeCandidate],
) -> list[YouTubeCandidate]:
    demoted: list[YouTubeCandidate] = []
    for candidate in ranked:
        if candidate.status != "recommended":
            demoted.append(candidate)
            continue
        readiness = youtube_candidate_first_attempt_readiness(candidate)
        vision_payload = dict(candidate.vision_payload or {})
        vision_payload["firstAttemptReadiness"] = readiness
        candidate_with_readiness = replace_candidate(candidate, vision_payload=vision_payload)
        if bool(readiness.get("eligible")):
            demoted.append(candidate_with_readiness)
            continue
        demoted.append(
            replace_candidate(
                candidate_with_readiness,
                status="candidate",
                score_reasons=dedupe_reasons(
                    [
                        *candidate.score_reasons,
                        "first_attempt_readiness_rejected",
                        *[str(reason) for reason in readiness.get("reasons") or []],
                    ]
                ),
            )
        )
    return demoted


def candidate_passes_vision_hard_gates(
    candidate: YouTubeCandidate,
    settings: YouTubeRankingSettings,
) -> bool:
    if candidate_has_pose_prefilter_hard_reject(candidate):
        return False
    if candidate.vision_score is None or candidate.vision_score < settings.vision_early_stop_score:
        return False
    if has_source_quality_demoter(candidate.score_reasons):
        return False
    if youtube_candidate_source_gate_reasons(candidate):
        return False
    payload = candidate.vision_payload if isinstance(candidate.vision_payload, dict) else {}
    if parse_moving_subject_realism_score(payload) < MIN_MOVING_SUBJECT_REALISM_SCORE:
        return False
    if bool(payload.get("chunkEvidenceCapApplied")):
        return False
    valid_chunk_count = as_optional_int(payload.get("validChunkCount"))
    if valid_chunk_count is not None and valid_chunk_count <= 0:
        return False
    return VISION_HARD_GATE_REASONS.issubset(set(candidate.score_reasons))


def normalize_vision_result(result: VisionRankResult) -> tuple[float, list[str], dict[str, Any] | None]:
    if len(result) >= 3:
        score, reasons, payload = result
        return score, reasons, payload
    score, reasons = result
    return score, reasons, None


def normalize_pose_result(result: PoseRankResult) -> tuple[float, list[str], dict[str, Any] | None]:
    score, reasons, payload = result
    return score, reasons, payload


def normalize_semantic_gate_result(result: SemanticGateResult) -> tuple[float, list[str], dict[str, Any] | None]:
    score, reasons, payload = result
    return score, reasons, payload


def rank_candidates_with_semantic_gate(
    *,
    exercise: ExerciseEntry,
    ranked: list[YouTubeCandidate],
    settings: YouTubeRankingSettings,
    semantic_gate: SemanticGateFn | None = None,
    debug_scored_by_key: dict[str, YouTubeCandidate] | None = None,
) -> list[YouTubeCandidate]:
    if not ranked:
        return []
    review_eligible = prioritize_semantic_review_query_coverage([
        candidate
        for candidate in ranked
        if candidate_is_duration_eligible_for_review(candidate, settings)
    ])
    if not review_eligible:
        return []
    batch_size = settings.resolved_semantic_gate_candidates_per_exercise()
    max_review_limit = min(
        len(review_eligible),
        settings.resolved_semantic_gate_max_candidates_per_exercise(),
    )
    target_pass_count = min(
        max_review_limit,
        settings.resolved_semantic_gate_target_pass_count(),
    )
    stop_after_target_pass_count = not settings.pose_prefilter_enabled and not settings.rank_with_vision
    active_gate = semantic_gate or rank_candidate_with_llama_cpp_semantic_gate
    scored_by_key: dict[str, YouTubeCandidate] = {}
    critical_failures: list[CriticalVlmInteractionError] = []

    def score_candidates(candidates_to_review: list[YouTubeCandidate]) -> None:
        pending = [
            candidate
            for candidate in candidates_to_review
            if candidate.key() not in scored_by_key
        ]
        if not pending:
            return
        workers = max(1, min(settings.resolved_semantic_gate_llm_workers(), len(pending)))
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = {
                executor.submit(active_gate, exercise, candidate, settings): candidate
                for candidate in pending
            }
            for future in as_completed(futures):
                candidate = futures[future]
                try:
                    semantic_score, semantic_reasons, semantic_payload = normalize_semantic_gate_result(future.result())
                    scored = apply_semantic_gate_score(
                        candidate,
                        exercise=exercise,
                        semantic_score=semantic_score,
                        semantic_reasons=semantic_reasons,
                        semantic_payload=semantic_payload,
                        settings=settings,
                    )
                except Exception as exc:
                    if is_critical_vlm_interaction_error(exc):
                        critical = add_vlm_context(
                            exc,
                            stage="semantic_gate_parallel",
                            exerciseName=exercise.name,
                            videoId=candidate.video_id,
                            title=candidate.title,
                        )
                        if critical is None or not critical.recoverable:
                            raise
                        critical_failures.append(critical)
                        payload = dict(candidate.vision_payload) if isinstance(candidate.vision_payload, dict) else {}
                        payload["semanticGate"] = {
                            "enabled": True,
                            "unresolved": True,
                            "reviewStatus": "infrastructure_interrupted",
                            "failureOwner": "infrastructure",
                            "error": str(critical),
                        }
                        scored = replace_candidate(
                            candidate,
                            vision_payload=payload,
                            score_reasons=dedupe_reasons([
                                reason for reason in candidate.score_reasons
                                if reason not in {"semantic_gate_passed", "semantic_gate_rejected",
                                                  "semantic_gate_unresolved"}
                            ] + ["semantic_gate_unresolved"]),
                        )
                        scored_by_key[candidate.key()] = scored
                        if debug_scored_by_key is not None:
                            debug_scored_by_key[candidate.key()] = scored
                        continue
                    scored = apply_semantic_gate_score(
                        candidate,
                        exercise=exercise,
                        semantic_score=0.0,
                        semantic_reasons=["semantic_gate_failed"],
                        semantic_payload={
                            "enabled": True,
                            "passed": False,
                            "score": 0.0,
                            "unresolved": True,
                            "error": str(exc),
                        },
                        settings=settings,
                    )
                scored_by_key[candidate.key()] = scored
                if debug_scored_by_key is not None:
                    debug_scored_by_key[candidate.key()] = scored

    try:
        reviewed: list[YouTubeCandidate] = []
        narrowed: list[YouTubeCandidate] = []
        reviewed_limit = 0
        while reviewed_limit < max_review_limit:
            next_limit = min(max_review_limit, reviewed_limit + batch_size)
            score_candidates(review_eligible[reviewed_limit:next_limit])
            reviewed_limit = next_limit
            reviewed_keys = [candidate.key() for candidate in review_eligible[:reviewed_limit]]
            reviewed = [scored_by_key.get(key) for key in reviewed_keys if scored_by_key.get(key) is not None]
            if settings.pose_prefilter_enabled or settings.rank_with_vision:
                narrowed = [
                    candidate
                    for candidate in reviewed
                    if candidate_is_semantic_visual_review_candidate(candidate, settings=settings)
                ]
            else:
                narrowed = [
                    candidate
                    for candidate in reviewed
                    if candidate_semantic_gate_passed(candidate)
                ]
            if stop_after_target_pass_count and len(narrowed) >= target_pass_count:
                break
        narrowed.sort(key=lambda item: semantic_gate_sort_key(item, settings), reverse=True)
        if stop_after_target_pass_count and len(narrowed) < target_pass_count and critical_failures:
            raise critical_failures[0]
        return narrowed
    finally:
        if isinstance(active_gate, LlamaCppSemanticGate):
            active_gate.close()


def apply_semantic_gate_score(
    candidate: YouTubeCandidate,
    *,
    exercise: ExerciseEntry,
    semantic_score: float,
    semantic_reasons: list[str],
    semantic_payload: dict[str, Any] | None,
    settings: YouTubeRankingSettings,
) -> YouTubeCandidate:
    clamped_score = clamp_score(semantic_score)
    payload = dict(candidate.vision_payload) if isinstance(candidate.vision_payload, dict) else {}
    semantic_payload = dict(semantic_payload) if isinstance(semantic_payload, dict) else {}
    model_unrequested_variants = dedupe_reasons(
        [
            *semantic_payload_unrequested_variant_terms(semantic_payload),
            *unrequested_title_variant_terms(exercise.name, candidate.title),
        ]
    )
    target_name = normalize_exercise_name(exercise.name)
    model_unrequested_variants = [
        variant
        for variant in model_unrequested_variants
        if semantic_variant_term_is_movement_changing(variant)
        and normalize_exercise_name(variant) not in target_name
        and not semantic_default_posture_is_compatible(target_name, variant)
    ]
    model_variant_reasons = [
        f"semantic_unrequested_{slugify(variant).replace('-', '_')}_variant"
        for variant in model_unrequested_variants
        if slugify(variant)
    ]
    semantic_payload["unrequestedVariantTerms"] = model_unrequested_variants
    blocking_model_variants = [
        variant
        for variant in model_unrequested_variants
        if normalize_exercise_name(variant) not in SEMANTIC_PRESENTATION_CONTEXT_TERMS
    ]
    exact_identity_match = (
        normalize_exercise_name(str(semantic_payload.get("matchedExercise") or ""))
        == normalize_exercise_name(exercise.name)
    )
    exact_identity_visual_fallback = bool(
        model_unrequested_variants
        and not blocking_model_variants
        and semantic_payload.get("wrongEquipment") is not True
        and exact_identity_match
    )
    omitted_limb_count_visual_fallback = semantic_omitted_limb_count_visual_fallback_applies(
        exercise.name,
        candidate.title,
        semantic_payload,
        blocking_model_variants,
    )
    omitted_equipment_visual_fallback = semantic_omitted_equipment_visual_fallback_applies(
        exercise.name,
        candidate.title,
        semantic_payload,
        blocking_model_variants,
    )
    semantic_unresolved = semantic_gate_payload_is_unresolved(semantic_payload)
    if semantic_unresolved:
        semantic_payload["unresolved"] = True
        semantic_reasons = dedupe_reasons([*semantic_reasons, "semantic_gate_unresolved"])
        if not model_variant_reasons and (settings.pose_prefilter_enabled or settings.rank_with_vision):
            semantic_reasons = dedupe_reasons([*semantic_reasons, "semantic_gate_unresolved_visual_fallback"])
    if blocking_model_variants:
        clamped_score = min(clamped_score, 0.20)
        semantic_reasons = dedupe_reasons([*semantic_reasons, *model_variant_reasons])
    elif exact_identity_visual_fallback or omitted_limb_count_visual_fallback or omitted_equipment_visual_fallback:
        clamped_score = max(clamped_score, settings.semantic_gate_min_score)
        if semantic_payload.get("wrongExercise") is True:
            semantic_payload["wrongExercise"] = False
            semantic_payload["identityContradictionRepaired"] = True
        semantic_reasons = dedupe_reasons(
            [
                *semantic_reasons,
                (
                    "semantic_omitted_limb_count_visual_fallback"
                    if omitted_limb_count_visual_fallback
                    else (
                        "semantic_omitted_equipment_visual_fallback"
                        if omitted_equipment_visual_fallback
                        else "semantic_identity_match_visual_fallback"
                    )
                ),
            ]
        )
    wrong_exercise = bool(semantic_payload.get("wrongExercise"))
    passed = clamped_score >= settings.semantic_gate_min_score and not wrong_exercise
    duration_preference_score = semantic_gate_duration_preference_score(candidate, settings)
    ranking_score = compose_semantic_gate_ranking_score(
        clamped_score,
        duration_preference_score,
        settings,
    )
    semantic_payload.setdefault("enabled", True)
    semantic_payload["passed"] = passed
    semantic_payload["score"] = clamped_score
    semantic_payload["rankingScore"] = round(ranking_score, 4)
    semantic_payload["durationSeconds"] = candidate.duration_seconds
    semantic_payload["durationPreferenceScore"] = round(duration_preference_score, 4)
    semantic_payload["durationRankWeight"] = round(clamp_score(settings.semantic_gate_duration_rank_weight), 4)
    payload["semanticGate"] = semantic_payload
    score_reasons = dedupe_reasons(candidate.score_reasons + semantic_reasons)
    if passed:
        score_reasons = dedupe_reasons([*score_reasons, "semantic_gate_passed"])
    else:
        score_reasons = dedupe_reasons([*score_reasons, "semantic_gate_rejected"])
    final_score = 0.0 if blocking_model_variants else clamped_score
    final_score, cap_reasons = apply_source_quality_caps(final_score, score_reasons)
    return replace_candidate(
        candidate,
        final_score=final_score,
        status=status_for_score(final_score),
        score_reasons=dedupe_reasons(score_reasons + cap_reasons),
        vision_payload=payload,
    )


def semantic_payload_unrequested_variant_terms(semantic_payload: dict[str, Any]) -> list[str]:
    raw = semantic_payload.get("unrequestedVariantTerms")
    if raw is None:
        raw = semantic_payload.get("unrequested_variant_terms")
    if raw is None:
        raw = semantic_payload.get("addedQualifiers")
    if isinstance(raw, str):
        raw_items: list[Any] = [raw]
    elif isinstance(raw, list):
        raw_items = raw
    else:
        return []
    terms: list[str] = []
    for item in raw_items:
        text = normalize_exercise_name(str(item))
        if text and text not in terms:
            terms.append(text)
    return terms


def semantic_variant_term_is_movement_changing(term: str) -> bool:
    normalized = normalize_exercise_name(term)
    if not normalized or normalized in {"a", "an", "the"}:
        return False
    # A stated load does not define a different movement when equipment identity
    # is checked separately. Models commonly mislabel titles such as "25 lb
    # dumbbell" as exercise variants.
    without_load = re.sub(
        r"\b\d+(?:\.\d+)?\s*(?:kg|kgs|kilograms?|lb|lbs|pounds?|#)\b",
        "",
        normalized,
    ).strip()
    if without_load in {"", "dumbbell", "kettlebell", "barbell", "plate"}:
        return False
    return True


def semantic_default_posture_is_compatible(target_name: str, term: str) -> bool:
    normalized_term = normalize_exercise_name(term)
    if normalized_term not in SEMANTIC_DEFAULT_POSTURE_TERMS:
        return False
    target_tokens = set(normalize_exercise_name(target_name).split())
    return not target_tokens.intersection(SEMANTIC_EXPLICIT_POSTURE_TERMS)


def semantic_omitted_limb_count_visual_fallback_applies(
    exercise_name: str,
    candidate_title: str,
    semantic_payload: dict[str, Any],
    blocking_model_variants: list[str],
) -> bool:
    """Let vision resolve an omitted unilateral label when base identity is exact."""
    if blocking_model_variants or semantic_payload.get("wrongEquipment") is True:
        return False
    target = normalize_exercise_name(exercise_name)
    candidate = normalize_exercise_name(candidate_title)
    omitted_qualifiers = [
        qualifier
        for qualifier in ("single arm", "single leg")
        if qualifier in target and qualifier not in candidate
    ]
    if not omitted_qualifiers:
        return False
    target_tokens = set(target.split())
    for qualifier in omitted_qualifiers:
        target_tokens.difference_update(qualifier.split())
    candidate_tokens = set(candidate.split())
    # Ignore presentation words, but require every remaining target identity
    # token (including equipment) to be stated by the candidate.
    candidate_tokens.difference_update({"a", "an", "the"})
    return bool(target_tokens) and target_tokens.issubset(candidate_tokens)


def semantic_omitted_equipment_visual_fallback_applies(
    exercise_name: str,
    candidate_title: str,
    semantic_payload: dict[str, Any],
    blocking_model_variants: list[str],
) -> bool:
    """Defer an unstated equipment prefix to vision when the base movement matches."""
    if blocking_model_variants or semantic_payload.get("wrongEquipment") is True:
        return False
    target = normalize_exercise_name(exercise_name)
    candidate_tokens = set(normalize_exercise_name(candidate_title).split())
    for equipment_prefix in (*YOUTUBE_QUERY_EQUIPMENT_PREFIXES, *YOUTUBE_QUERY_LOAD_PREFIXES):
        normalized_prefix = normalize_exercise_name(equipment_prefix)
        if not target.startswith(f"{normalized_prefix} "):
            continue
        base_movement_tokens = set(target[len(normalized_prefix) + 1 :].split())
        if base_movement_tokens and base_movement_tokens.issubset(candidate_tokens):
            return True
    return False


def semantic_gate_score(candidate: YouTubeCandidate) -> float:
    payload = candidate.vision_payload if isinstance(candidate.vision_payload, dict) else {}
    semantic_payload = payload.get("semanticGate") if isinstance(payload, dict) else None
    if not isinstance(semantic_payload, dict):
        return 0.0
    value = semantic_payload.get("score")
    return clamp_score(float(value)) if isinstance(value, (int, float)) else 0.0


def semantic_gate_duration_preference_score(
    candidate: YouTubeCandidate,
    settings: YouTubeRankingSettings,
) -> float:
    duration = candidate.duration_seconds
    if duration is None or duration <= 0:
        return 0.45
    horizon = (
        float(settings.max_duration_seconds)
        if settings.max_duration_seconds > 0
        else SEMANTIC_GATE_DURATION_HORIZON_SECONDS
    )
    horizon = max(SEMANTIC_GATE_SHORT_DURATION_SECONDS + 1.0, horizon)
    if duration <= SEMANTIC_GATE_SHORT_DURATION_SECONDS:
        return 1.0
    progress = min(
        1.0,
        max(
            0.0,
            (float(duration) - SEMANTIC_GATE_SHORT_DURATION_SECONDS)
            / (horizon - SEMANTIC_GATE_SHORT_DURATION_SECONDS),
        ),
    )
    return clamp_score(1.0 - (0.60 * progress))


def compose_semantic_gate_ranking_score(
    semantic_score: float,
    duration_preference_score: float,
    settings: YouTubeRankingSettings,
) -> float:
    clamped_semantic_score = clamp_score(semantic_score)
    if clamped_semantic_score <= 0.0:
        return 0.0
    duration_weight = clamp_score(settings.semantic_gate_duration_rank_weight)
    semantic_weight = 1.0 - duration_weight
    return clamp_score(
        (clamped_semantic_score * semantic_weight)
        + (clamp_score(duration_preference_score) * duration_weight)
    )


def semantic_gate_ranking_score(
    candidate: YouTubeCandidate,
    settings: YouTubeRankingSettings,
) -> float:
    payload = candidate.vision_payload if isinstance(candidate.vision_payload, dict) else {}
    semantic_payload = payload.get("semanticGate") if isinstance(payload, dict) else None
    if isinstance(semantic_payload, dict):
        value = semantic_payload.get("rankingScore")
        if isinstance(value, (int, float)):
            return clamp_score(float(value))
    return compose_semantic_gate_ranking_score(
        semantic_gate_score(candidate),
        semantic_gate_duration_preference_score(candidate, settings),
        settings,
    )


def semantic_gate_duration_sort_value(candidate: YouTubeCandidate) -> float:
    duration = candidate.duration_seconds
    return -(float(duration) if duration is not None and duration > 0 else 1_000_000.0)


def semantic_gate_sort_key(candidate: YouTubeCandidate, settings: YouTubeRankingSettings) -> tuple[Any, ...]:
    return (
        candidate_semantic_gate_passed(candidate),
        semantic_gate_ranking_score(candidate, settings),
        semantic_gate_score(candidate),
        semantic_gate_duration_preference_score(candidate, settings),
        semantic_gate_duration_sort_value(candidate),
        candidate.final_score,
    )


def candidate_semantic_gate_payload(candidate: YouTubeCandidate) -> dict[str, Any] | None:
    payload = candidate.vision_payload if isinstance(candidate.vision_payload, dict) else {}
    semantic_payload = payload.get("semanticGate") if isinstance(payload, dict) else None
    return semantic_payload if isinstance(semantic_payload, dict) else None


def candidate_semantic_gate_passed(candidate: YouTubeCandidate) -> bool:
    payload = candidate_semantic_gate_payload(candidate)
    return bool(payload and payload.get("passed"))


def semantic_gate_payload_is_unresolved(payload: dict[str, Any]) -> bool:
    return bool(payload.get("unresolved")) or bool(payload.get("error"))


def candidate_is_semantic_visual_review_candidate(
    candidate: YouTubeCandidate,
    *,
    settings: YouTubeRankingSettings,
) -> bool:
    payload = candidate_semantic_gate_payload(candidate)
    if payload is None:
        return False
    if bool(payload.get("passed")):
        return True
    if bool(payload.get("wrongExercise")) or bool(payload.get("wrongEquipment")):
        return False
    return semantic_gate_payload_is_unresolved(payload)




def rank_candidate_with_llama_cpp_semantic_gate(
    exercise: ExerciseEntry,
    candidate: YouTubeCandidate,
    settings: YouTubeRankingSettings,
) -> SemanticGateResult:
    gate = LlamaCppSemanticGate(settings)
    try:
        return gate(exercise, candidate, settings)
    finally:
        gate.close()


def _single_dumbbell_policy(exercise: ExerciseEntry) -> int:
    from .contract_authority import shared_dumbbell_hold
    return 4 if shared_dumbbell_hold(exercise.motion_context) else 3


def _exercise_equipment_label(exercise: ExerciseEntry) -> str | None:
    primary = exercise.motion_context.get("primaryEquipment") if isinstance(exercise.motion_context, dict) else None
    if not isinstance(primary, dict):
        return None
    for key in ("name", "type"):
        text = str(primary.get(key) or "").strip()
        if text:
            return text
    return None


def _contract_critic_caption_kwargs(
    *,
    ranker: "LlamaCppVisionRanker",
    settings: YouTubeRankingSettings,
) -> dict[str, Any]:
    from .contract_critic import CONTRACT_CRITIC_MAX_TOKENS

    caption_kwargs: dict[str, Any] = {
        "frame_paths": [],
        "max_tokens": CONTRACT_CRITIC_MAX_TOKENS,
    }
    if callable_accepts_keyword(ranker.client.caption_images, "disable_reasoning"):
        caption_kwargs["disable_reasoning"] = True
    if callable_accepts_keyword(ranker.client.caption_images, "json_response"):
        caption_kwargs["json_response"] = True
    if callable_accepts_keyword(ranker.client.caption_images, "temperature"):
        caption_kwargs["temperature"] = 0.0
    if callable_accepts_keyword(ranker.client.caption_images, "top_p"):
        caption_kwargs["top_p"] = 1.0
    if callable_accepts_keyword(ranker.client.caption_images, "top_k"):
        caption_kwargs["top_k"] = 0
    if callable_accepts_keyword(ranker.client.caption_images, "request_timeout_seconds"):
        caption_kwargs["request_timeout_seconds"] = max(
            1.0,
            float(settings.llama_cpp_request_timeout_seconds),
        )
    return caption_kwargs


def _copy_contract_generation_metadata(
    target: dict[str, Any],
    source: dict[str, Any],
    *,
    started: float,
) -> dict[str, Any]:
    for key in (
        "motionContext",
        "model",
        "generationMode",
        "generationFallbackReasons",
    ):
        if key in source:
            target[key] = source[key]
    target["generationElapsedSeconds"] = round_elapsed(time.monotonic() - started)
    return target


def _record_contract_critic_advice(
    *,
    contract: dict[str, Any],
    exercise: ExerciseEntry,
    settings: YouTubeRankingSettings,
    ranker: "LlamaCppVisionRanker",
) -> dict[str, Any]:
    """Keep unverified semantic suggestions separate from contract requirements."""
    from .contract_critic import critique_exercise_motion_contract

    try:
        issues = critique_exercise_motion_contract(
            exercise_name=exercise.name,
            equipment=_exercise_equipment_label(exercise),
            contract=contract,
            caption_images=ranker.client.caption_images,
            caption_kwargs=_contract_critic_caption_kwargs(ranker=ranker, settings=settings),
        )
    except Exception as exc:
        from .vlm_errors import critical_vlm_interaction_error, vlm_error_payload
        critical = critical_vlm_interaction_error(exc)
        if critical is not None:
            try:
                error = json.loads(critical.details.get("body", "")).get("error", {})
            except (ValueError, TypeError, AttributeError):
                error = {}
            # An incomplete advisory response does not invalidate a usable draft.
            if isinstance(error, dict) and error.get("code") == "structured_output_failed":
                contract["criticError"] = vlm_error_payload(exc)
                return contract
        if is_critical_vlm_interaction_error(exc):
            add_vlm_context(
                exc,
                stage="exercise_motion_contract_critic",
                exerciseName=exercise.name,
                model=settings.llama_cpp_model,
            )
            raise
        contract["criticError"] = vlm_error_payload(exc)
        return contract

    if issues:
        contract["criticIssues"] = issues
    return contract


def generate_exercise_motion_contract_with_ranker(
    *,
    exercise: ExerciseEntry,
    settings: YouTubeRankingSettings,
    ranker: "LlamaCppVisionRanker",
) -> dict[str, Any]:
    started = time.monotonic()
    failed_attempts: list[str] = []
    rejected_drafts: list[dict[str, Any]] = []
    repair_draft: dict[str, Any] | None = None
    attempt_specs = (
        ("thinking", False, False),
        ("direct", True, False),
        ("direct_repair", True, True),
    )
    for attempt_mode, disable_reasoning, use_repair_draft in attempt_specs:
        prompt = build_exercise_motion_contract_prompt(exercise)
        if use_repair_draft and repair_draft is not None:
            repair_issues = _exercise_motion_contract_generation_validation_issues(
                repair_draft,
                exercise=exercise,
            )
            prompt += (
                "\nThe previous draft failed deterministic contract validation. Correct the entire contract, not "
                "only the quoted words. Re-evaluate the movement type, natural target-action boundary, "
                "completion mode, body action, and implement relationship. "
                "Do not add source-dependent posture or phases.\n"
                f"Validation issues: {json.dumps(repair_issues, ensure_ascii=False)}\n"
                "Previous draft: "
                f"{json.dumps(exercise_motion_contract_for_prompt(repair_draft), ensure_ascii=False)}\n"
                "Return one corrected minified JSON object using the original required keys."
            )
        caption_kwargs: dict[str, Any] = {
            "frame_paths": [],
            "prompt": prompt,
            # A complete structured contract needs more room than the generic
            # 512-token response default, especially when Qwen emits a bounded
            # thinking trace before the JSON answer.
            "max_tokens": EXERCISE_MOTION_CONTRACT_LLAMA_MAX_TOKENS,
        }
        if callable_accepts_keyword(ranker.client.caption_images, "disable_reasoning"):
            caption_kwargs["disable_reasoning"] = disable_reasoning
        if callable_accepts_keyword(ranker.client.caption_images, "json_response"):
            caption_kwargs["json_response"] = True
        if callable_accepts_keyword(ranker.client.caption_images, "temperature"):
            caption_kwargs["temperature"] = 0.0
        if callable_accepts_keyword(ranker.client.caption_images, "top_p"):
            caption_kwargs["top_p"] = 1.0
        if callable_accepts_keyword(ranker.client.caption_images, "top_k"):
            caption_kwargs["top_k"] = 0
        if callable_accepts_keyword(ranker.client.caption_images, "request_timeout_seconds"):
            caption_kwargs["request_timeout_seconds"] = max(
                1.0,
                float(settings.llama_cpp_request_timeout_seconds),
            )
        raw: Any = None
        try:
            raw = ranker.client.caption_images(**caption_kwargs)
            contract = normalize_definition_exercise_motion_contract_response(
                raw, exercise=exercise, source="llm",
            )
            contract["motionContext"] = exercise.motion_context
            contract["model"] = settings.llama_cpp_model
            contract["generationMode"] = attempt_mode
            contract["generationElapsedSeconds"] = round_elapsed(time.monotonic() - started)
            if exercise_motion_contract_is_usable(contract, exercise=exercise):
                if failed_attempts:
                    contract["generationFallbackReasons"] = failed_attempts
                if not settings.exercise_motion_contract_critic_enabled:
                    return contract
                return _record_contract_critic_advice(
                    contract=contract,
                    exercise=exercise,
                    settings=settings,
                    ranker=ranker,
                )
            failed_attempts.append(
                f"{attempt_mode}: {exercise_motion_contract_unusable_reason(contract, exercise=exercise)}"
            )
            rejected_drafts.append(
                {
                    "generationMode": attempt_mode,
                    "validationIssues": _exercise_motion_contract_generation_validation_issues(
                        contract,
                        exercise=exercise,
                    ),
                    "contract": exercise_motion_contract_for_prompt(contract),
                    "rawResponse": exercise_motion_contract_raw_response_for_diagnostics(raw),
                }
            )
            repair_draft = contract
        except Exception as exc:
            if is_critical_vlm_interaction_error(exc):
                add_vlm_context(
                    exc,
                    stage="exercise_motion_contract_generation",
                    exerciseName=exercise.name,
                    model=settings.llama_cpp_model,
                    generationMode=attempt_mode,
                )
                raise
            failed_attempts.append(f"{attempt_mode}: {truncate_text(str(exc), 240)}")
            rejected_drafts.append(
                {
                    "generationMode": attempt_mode,
                    "validationIssues": [truncate_text(str(exc), 240)],
                    "rawResponse": exercise_motion_contract_raw_response_for_diagnostics(raw),
                }
            )

    return {
        "schemaVersion": 1,
        "enabled": True,
        "status": "failed",
        "source": "llm",
        "exerciseName": exercise.name,
        "model": settings.llama_cpp_model,
        "error": " | ".join(failed_attempts),
        "rejectedDrafts": rejected_drafts,
        "generationElapsedSeconds": round_elapsed(time.monotonic() - started),
    }


def shared_ranker_matches_settings(ranker: Any | None, settings: YouTubeRankingSettings) -> bool:
    ranker_settings = getattr(ranker, "settings", None)
    if not isinstance(ranker_settings, YouTubeRankingSettings):
        return True
    if ranker_settings.llama_cpp_model != settings.llama_cpp_model:
        return False
    # A server with the vision projector loaded can also handle text-only
    # requests. Requiring an exact mmproj match made the text planner and
    # exercise-contract paths start a second server while the shared vision
    # server already owned the process-wide GPU lock.
    return (
        settings.llama_cpp_mmproj is None
        or ranker_settings.llama_cpp_mmproj == settings.llama_cpp_mmproj
    )


def load_seed_exercise_motion_contract_from_candidates_json(
    path: Path | None,
    exercise: ExerciseEntry,
) -> dict[str, Any] | None:
    if path is None or not path.exists() or not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, TypeError):
        return None
    exercises = payload.get("exercises")
    if not isinstance(exercises, list):
        return None
    for item in exercises:
        if not isinstance(item, dict) or not exercise_payload_matches_entry(item, exercise):
            continue
        item_context = item.get("motionContext")
        if isinstance(item_context, dict) and not exercise_motion_context_identity_matches(
            item_context, exercise.motion_context, exercise.name,
        ):
            continue
        contract = item.get("exerciseMotionContract")
        if isinstance(contract, dict):
            if not exercise_motion_contract_is_usable(contract, exercise=exercise):
                continue
            try:
                seeded = normalize_exercise_motion_contract(
                    contract,
                    exercise=exercise,
                    source="seeded_candidates_json",
                )
            except ValueError:
                continue
            if isinstance(contract.get("youtubeQueryAliases"), list):
                seeded["youtubeQueryAliases"] = contract["youtubeQueryAliases"]
            if exercise_motion_contract_is_usable(seeded, exercise=exercise):
                seeded["cacheStatus"] = "seeded_candidates_json"
                return seeded
        # Candidate payloads are observations, not an authoritative contract backup.
    return None


def exercise_payload_matches_entry(payload: dict[str, Any], exercise: ExerciseEntry) -> bool:
    payload_name = normalize_exercise_name(str(payload.get("exerciseName") or payload.get("name") or ""))
    if payload_name and payload_name == normalize_exercise_name(exercise.name):
        return True
    payload_id = str(payload.get("exerciseId") or payload.get("id") or "").strip()
    if payload_id and payload_id in {exercise.exercise_id, exercise.slug}:
        return True
    payload_slug = str(payload.get("slug") or "").strip()
    return bool(payload_slug) and payload_slug == exercise.slug


def prefetch_exercise_motion_contracts(
    *,
    workout_plan_json: Path,
    equipment_json: Path | None,
    out_json: Path,
    settings: YouTubeRankingSettings,
    exercise_ids: set[str] | None = None,
    workers: int | None = None,
    progress_callback: Callable[[int, int, dict[str, Any]], None] | None = None,
    ranker_factory: Callable[[YouTubeRankingSettings], Any] | None = None,
) -> dict[str, Any]:
    """Fill the reusable motion-contract cache with one persistent llama.cpp server."""
    started = time.monotonic()
    selected_ids = {value.strip() for value in (exercise_ids or set()) if value.strip()}
    exercises = [
        exercise
        for exercise in load_workout_plan_exercises(
            workout_plan_json,
            include_disabled=settings.include_disabled,
            equipment_path=equipment_json,
        )
        if not selected_ids or exercise.exercise_id in selected_ids
    ]
    results_by_id: dict[str, dict[str, Any]] = {}
    missing: list[ExerciseEntry] = []
    completed = 0
    total = len(exercises)
    for exercise in exercises:
        cached = load_cached_exercise_motion_contract(exercise, settings)
        if cached is None:
            missing.append(exercise)
            continue
        result = {
            "exerciseId": exercise.exercise_id,
            "exerciseName": exercise.name,
            "motionContext": exercise.motion_context,
            "exerciseMotionContract": cached,
            "status": "reused",
            "cachePath": cached.get("cachePath"),
            "generationElapsedSeconds": cached.get("generationElapsedSeconds"),
            "sourceSelectionContractSha256": exercise_motion_contract_prompt_sha256(cached),
        }
        results_by_id[exercise.exercise_id] = result
        completed += 1
        if progress_callback is not None:
            progress_callback(completed, total, result)

    if missing:
        contract_settings = dataclass_replace(
            exercise_contract_llama_cpp_settings(settings),
            keep_llama_cpp_server=False,
        )
        active_workers = max(
            1,
            min(
                int(workers or contract_settings.llama_cpp_parallel or 1),
                len(missing),
            ),
        )
        factory = ranker_factory or LlamaCppVisionRanker
        ranker: Any | None = None
        try:
            ranker = factory(contract_settings)

            def generate(exercise: ExerciseEntry) -> dict[str, Any]:
                contract = generate_exercise_motion_contract_with_ranker(
                    exercise=exercise,
                    settings=contract_settings,
                    ranker=ranker,
                )
                cache_path = cache_exercise_motion_contract(exercise, settings, contract)
                return {
                    "exerciseId": exercise.exercise_id,
                    "exerciseName": exercise.name,
                    "motionContext": exercise.motion_context,
                    "exerciseMotionContract": contract,
                    "status": "generated" if cache_path is not None else "failed",
                    "cachePath": str(cache_path) if cache_path is not None else None,
                    "generationElapsedSeconds": contract.get("generationElapsedSeconds"),
                    "sourceSelectionContractSha256": (
                        exercise_motion_contract_prompt_sha256(contract)
                        if cache_path is not None
                        else None
                    ),
                    "error": (
                        exercise_motion_contract_unusable_reason(contract)
                        if cache_path is None
                        else None
                    ),
                    "rejectedDrafts": contract.get("rejectedDrafts") if cache_path is None else None,
                }

            with ThreadPoolExecutor(max_workers=active_workers) as executor:
                futures = {
                    executor.submit(generate, exercise): exercise
                    for exercise in missing
                }
                for future in as_completed(futures):
                    exercise = futures[future]
                    try:
                        result = future.result()
                    except Exception as exc:
                        result = {
                            "exerciseId": exercise.exercise_id,
                            "exerciseName": exercise.name,
                            "status": "failed",
                            "cachePath": None,
                            "error": str(exc),
                            "vlmError": vlm_error_payload(exc),
                        }
                    results_by_id[exercise.exercise_id] = result
                    completed += 1
                    if progress_callback is not None:
                        progress_callback(completed, total, result)
        except Exception as exc:
            for exercise in missing:
                if exercise.exercise_id in results_by_id:
                    continue
                result = {
                    "exerciseId": exercise.exercise_id,
                    "exerciseName": exercise.name,
                    "status": "failed",
                    "cachePath": None,
                    "error": str(exc),
                    "vlmError": vlm_error_payload(exc),
                }
                results_by_id[exercise.exercise_id] = result
                completed += 1
                if progress_callback is not None:
                    progress_callback(completed, total, result)
        finally:
            if ranker is not None:
                ranker.close()

    ordered_results = [
        results_by_id[exercise.exercise_id]
        for exercise in exercises
    ]
    counts = {
        status: sum(1 for result in ordered_results if result.get("status") == status)
        for status in ("generated", "reused", "failed")
    }
    report = {
        "schemaVersion": 1,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "sourceWorkoutPlanPath": str(workout_plan_json),
        "equipmentJsonPath": str(equipment_json) if equipment_json is not None else None,
        "cacheDir": (
            str(settings.exercise_motion_contract_cache_dir)
            if settings.exercise_motion_contract_cache_dir is not None
            else None
        ),
        "workerCount": max(1, int(workers or settings.llama_cpp_parallel or 1)),
        "totalElapsedSeconds": round_elapsed(time.monotonic() - started),
        "counts": counts,
        "exercises": ordered_results,
    }
    out_json.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = out_json.with_name(f"{out_json.name}.{os.getpid()}.tmp")
    temporary_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    os.replace(temporary_path, out_json)
    return report


def exercise_motion_contract_raw_response_for_diagnostics(raw: Any) -> str | None:
    if raw is None:
        return None
    if isinstance(raw, str):
        text = raw
    else:
        try:
            text = json.dumps(raw, ensure_ascii=False, default=str)
        except Exception:
            text = str(raw)
    return truncate_text(text, 12000)


def _exercise_motion_contract_generation_validation_issues(
    contract: dict[str, Any] | None,
    *,
    exercise: ExerciseEntry,
) -> list[str]:
    issues = exercise_motion_contract_quality_issues(contract, exercise=exercise)
    if issues or exercise_motion_contract_is_usable(contract, exercise=exercise):
        return issues
    reason = exercise_motion_contract_unusable_reason(contract, exercise=exercise)
    return [reason] if reason else []


def build_exercise_motion_contract_prompt_section(contract: dict[str, Any] | None) -> str:
    prompt_contract = exercise_motion_contract_for_prompt(contract)
    if prompt_contract is None:
        return ""
    return (
        "Exercise-specific movement guidance. Use this to judge visible movement identity, completeness, and clean movement-only boundaries. "
        "Do not add camera, crop, person-count, or timestamp duties. "
        "Do not invent variant requirements that are not explicit in the target name or definition.\n"
        f"{exercise_motion_contract_prompt_body(prompt_contract)}\n"
    )


def build_candidate_semantic_gate_prompt(exercise: ExerciseEntry, candidate: YouTubeCandidate) -> str:
    description = truncate_text(candidate.description_snippet or "", 360) or ""
    duration_text = str(candidate.duration_seconds) if candidate.duration_seconds is not None else "unknown"
    return (
        "Text-only semantic gate. Classify whether the YouTube title/description is the exact target movement. "
        "The original exercise name and supplied equipment/accessories define the target. "
        "Generated movement descriptions do not add target requirements or override that definition. "
        "Instructional wording describes presentation; let visual review verify actual execution. "
        "Reject routines, compilations, briefly mentioned exercises, wrong base movements, and named variants not in the target. "
        "First identify every movement-changing qualifier expressed by the target and every qualifier expressed by the candidate. "
        "A qualifier changes how the movement is performed, including but not limited to range of motion, assistance, loading method, "
        "equipment, angle, grip, stance, limb count, body position, tempo, pause, support style, or a progression that combines variants. "
        "If the candidate contains any movement-changing qualifier that the target does not request, put each extra qualifier in "
        "unrequestedVariantTerms and set passed=false even when the title also contains the unqualified target words. "
        "Do not treat a conventional/default posture repeated by a candidate as an added variant: in particular, standing is compatible "
        "with an unqualified target whose normal form is standing. It conflicts only when the target requests another posture. "
        "Do not let one matching qualifier cancel a conflicting or additional qualifier; judge the complete candidate title as one movement identity. "
        "An omitted target qualifier is not the same as a conflicting qualifier. When a candidate uses only the established generic "
        "name of the base movement and does not explicitly name different equipment, loading, angle, grip, stance, limb count, body "
        "position, or support, keep wrongExercise=false and wrongEquipment=false so the visual gate can confirm the omitted detail. "
        "Set wrongEquipment=true only for explicitly conflicting equipment, never merely because the target equipment noun is absent. "
        "For generic weighted/loaded targets, vest/belt/plate/dumbbell/kettlebell are valid loading methods only when the base movement is unchanged. "
        "Duration is ranking context only: prefer short exact exercise clips over long tutorials when semantic confidence is similar, "
        "but do not mark wrongExercise only because a video is long or short. "
        "Return minified JSON only with keys: "
        "{\"passed\":bool,\"score\":number,\"wrongExercise\":bool,\"wrongEquipment\":bool,"
        "\"unrequestedVariantTerms\":[string],\"matchedExercise\":string,\"reason\":\"max 6 words\"}. "
        "Use score 0.0 to 1.0 for exact-target confidence; pass only when score >= 0.55 and wrongExercise is false.\n"
        f"Target exercise: {exercise.name}\n"
        f"{single_dumbbell_naming_requirement(exercise.name, exercise.motion_context)}"
        f"Motion context: {json.dumps(exercise.motion_context, ensure_ascii=True, sort_keys=True)}\n"
        f"Candidate title: {candidate.title}\n"
        f"Candidate channel: {candidate.channel or ''}\n"
        f"Candidate duration seconds: {duration_text}\n"
        f"Candidate description: {description}\n"
    )


def rank_candidates_with_pose_prefilter(
    *,
    exercise: ExerciseEntry,
    ranked: list[YouTubeCandidate],
    settings: YouTubeRankingSettings,
    pose_ranker: PoseRankerFn | None = None,
    exercise_motion_contract: dict[str, Any] | None = None,
) -> list[YouTubeCandidate]:
    if not ranked:
        return []
    review_eligible = [
        candidate
        for candidate in ranked
        if candidate_is_duration_eligible_for_review(candidate, settings)
    ]
    if not review_eligible:
        return []
    limit = min(len(review_eligible), settings.resolved_pose_prefilter_candidates_per_exercise())
    candidates_to_review = review_eligible[:limit]
    active_ranker = pose_ranker or rank_candidate_with_yolo_pose
    if pose_ranker is None:
        prefetch_youtube_previews_parallel(candidates_to_review, settings)
    workers = max(1, min(settings.pose_prefilter_workers, len(candidates_to_review)))
    scored_by_key: dict[str, YouTubeCandidate] = {}
    try:
        with ThreadPoolExecutor(max_workers=workers) as executor:
            if pose_ranker is None:
                futures = {
                    executor.submit(
                        rank_candidate_with_yolo_pose,
                        exercise,
                        candidate,
                        settings,
                        exercise_motion_contract,
                    ): candidate
                    for candidate in candidates_to_review
                }
            else:
                futures = {
                    executor.submit(active_ranker, exercise, candidate, settings): candidate
                    for candidate in candidates_to_review
                }
            for future in as_completed(futures):
                candidate = futures[future]
                try:
                    pose_score, pose_reasons, pose_payload = normalize_pose_result(future.result())
                    scored_by_key[candidate.key()] = apply_pose_prefilter_score(
                        candidate,
                        pose_score=pose_score,
                        pose_reasons=pose_reasons,
                        pose_payload=pose_payload,
                        settings=settings,
                    )
                except YoloDeviceUnavailableError:
                    raise
                except Exception as exc:
                    if is_critical_vlm_interaction_error(exc):
                        add_vlm_context(
                            exc,
                            stage="pose_prefilter_parallel",
                            exerciseName=exercise.name,
                            videoId=candidate.video_id,
                            title=candidate.title,
                        )
                        raise
                    failure_reason = (
                        "youtube_rate_limited"
                        if youtube_failure_is_rate_limited(str(exc))
                        else "pose_prefilter_failed"
                    )
                    scored_by_key[candidate.key()] = apply_pose_prefilter_score(
                        candidate,
                        pose_score=0.0,
                        pose_reasons=[failure_reason],
                        pose_payload={
                            "enabled": True,
                            "passed": False,
                            "score": 0.0,
                            "failureReason": failure_reason,
                            "error": str(exc),
                        },
                        settings=settings,
                    )
    finally:
        if pose_ranker is None:
            release_yolo_pose_cuda_memory()
    reviewed = [scored_by_key.get(candidate.key(), candidate) for candidate in candidates_to_review]
    passed = [
        candidate
        for candidate in reviewed
        if isinstance(candidate.vision_payload, dict)
        and isinstance(candidate.vision_payload.get("posePrefilter"), dict)
        and bool(candidate.vision_payload["posePrefilter"].get("passed"))
    ]
    narrowed = reviewed if settings.semantic_gate_enabled else (passed if passed else reviewed)
    narrowed.sort(key=lambda item: (pose_prefilter_score(item), item.final_score), reverse=True)
    return narrowed


def apply_pose_prefilter_score(
    candidate: YouTubeCandidate,
    *,
    pose_score: float,
    pose_reasons: list[str],
    pose_payload: dict[str, Any] | None,
    settings: YouTubeRankingSettings,
) -> YouTubeCandidate:
    clamped_pose_score = clamp_score(pose_score)
    payload = dict(candidate.vision_payload) if isinstance(candidate.vision_payload, dict) else {}
    pose_payload = dict(pose_payload) if isinstance(pose_payload, dict) else {}
    pose_payload.setdefault("enabled", True)
    pose_payload.setdefault("score", clamped_pose_score)
    if pose_prefilter_review_incomplete(pose_payload):
        pose_payload.update(passed=False, reviewStatus="incomplete")
        payload["posePrefilter"] = pose_payload
        return replace_candidate(
            candidate, final_score=0.0, status="candidate", vision_payload=payload,
            score_reasons=dedupe_reasons([
                *[reason for reason in candidate.score_reasons if reason not in {
                    "pose_prefilter_rejected", "pose_prefilter_below_threshold"}],
                *pose_reasons, "pose_prefilter_review_incomplete",
            ]))
    existing_quality_issues = pose_payload.get("qualityIssues")
    quality_issues = [str(item) for item in existing_quality_issues] if isinstance(existing_quality_issues, list) else []
    quality_issues = [issue for issue in quality_issues if issue != "frontal_or_back_view"]
    blocking_issues = set(pose_prefilter_blocking_issues(pose_payload))
    for reason in pose_reasons:
        if not reason.startswith("pose_"):
            continue
        if reason.startswith("pose_prefilter_"):
            continue
        issue = reason[len("pose_") :].strip().lower()
        if issue and issue not in blocking_issues and issue not in quality_issues:
            quality_issues.append(issue)
    if quality_issues:
        pose_payload["qualityIssues"] = quality_issues
    else:
        pose_payload.pop("qualityIssues", None)
    payload_passed = bool(pose_payload.get("passed", clamped_pose_score >= settings.pose_prefilter_min_score))
    hard_reject = pose_prefilter_has_hard_reject_issue(pose_payload)
    passed = payload_passed and clamped_pose_score >= settings.pose_prefilter_min_score and not hard_reject
    pose_payload["passed"] = passed
    payload["posePrefilter"] = pose_payload
    if passed:
        start_seconds = pose_payload.get("bestChunkStartSeconds")
        end_seconds = pose_payload.get("bestChunkEndSeconds")
        if "bestChunkStartSeconds" not in payload and isinstance(start_seconds, (int, float)):
            payload["bestChunkStartSeconds"] = float(start_seconds)
        if "bestChunkEndSeconds" not in payload and isinstance(end_seconds, (int, float)):
            payload["bestChunkEndSeconds"] = float(end_seconds)
        if "bestChunkScore" not in payload:
            payload["bestChunkScore"] = clamped_pose_score
        payload.setdefault("bestChunkSource", "pose_prefilter")
    pose_quality_reasons = [f"pose_{issue}" for issue in quality_issues]
    score_reasons = dedupe_reasons(candidate.score_reasons + pose_reasons + pose_quality_reasons)
    if hard_reject:
        score_reasons = dedupe_reasons([*score_reasons, *pose_prefilter_hard_reject_reasons(pose_payload)])
    if not passed:
        score_reasons = dedupe_reasons([*score_reasons, "pose_prefilter_rejected", "pose_prefilter_below_threshold"])
    final_score = 0.0 if not passed else clamped_pose_score
    final_score, cap_reasons = apply_source_quality_caps(final_score, score_reasons)
    score_reasons = dedupe_reasons(score_reasons + cap_reasons)
    return replace_candidate(
        candidate,
        final_score=final_score,
        status=status_for_score(final_score),
        score_reasons=score_reasons,
        vision_payload=payload,
    )


def pose_prefilter_score(candidate: YouTubeCandidate) -> float:
    payload = candidate.vision_payload if isinstance(candidate.vision_payload, dict) else {}
    pose_payload = payload.get("posePrefilter") if isinstance(payload, dict) else None
    if not isinstance(pose_payload, dict):
        return 0.0
    if not bool(pose_payload.get("passed")):
        return 0.0
    if pose_prefilter_has_hard_reject_issue(pose_payload):
        return 0.0
    value = pose_payload.get("score")
    return clamp_score(float(value)) if isinstance(value, (int, float)) else 0.0


def candidate_pose_prefilter_passed(candidate: YouTubeCandidate) -> bool:
    payload = candidate.vision_payload if isinstance(candidate.vision_payload, dict) else {}
    pose_payload = payload.get("posePrefilter") if isinstance(payload, dict) else None
    return isinstance(pose_payload, dict) and bool(pose_payload.get("passed"))


def reviewed_candidate_sort_key(candidate: YouTubeCandidate, settings: YouTubeRankingSettings) -> tuple[Any, ...]:
    from .source_observability import observability_ranking_adjustment
    semantic_rank = semantic_gate_ranking_score(candidate, settings)
    semantic_score = semantic_gate_score(candidate)
    duration_preference = semantic_gate_duration_preference_score(candidate, settings)
    duration_sort_value = semantic_gate_duration_sort_value(candidate)
    historical_prior = candidate_source_outcome_prior_score(candidate)
    prior_adjusted_final_score = candidate.final_score + historical_prior * 0.08
    pose = (candidate.vision_payload or {}).get("posePrefilter") or {}
    observability = pose.get("reconstructionObservability") or {}
    prior_adjusted_final_score += observability_ranking_adjustment(observability)
    if settings.rank_with_vision:
        return (
            candidate.vision_score is not None,
            prior_adjusted_final_score,
            candidate.final_score,
            pose_prefilter_score(candidate),
            semantic_rank,
            semantic_score,
            duration_preference,
            duration_sort_value,
        )
    if settings.pose_prefilter_enabled:
        return (
            prior_adjusted_final_score,
            candidate.final_score,
            pose_prefilter_score(candidate),
            semantic_rank,
            semantic_score,
            duration_preference,
            duration_sort_value,
        )
    if settings.semantic_gate_enabled:
        return (
            semantic_rank,
            semantic_score,
            historical_prior,
            duration_preference,
            duration_sort_value,
            candidate.final_score,
        )
    return (
        prior_adjusted_final_score,
        candidate.final_score,
        pose_prefilter_score(candidate),
        semantic_score,
        duration_preference,
        duration_sort_value,
    )


def sort_youtube_reviewed_candidates(
    candidates: Iterable[YouTubeCandidate],
    settings: YouTubeRankingSettings,
) -> list[YouTubeCandidate]:
    return sorted(
        candidates,
        key=lambda item: reviewed_candidate_sort_key(item, settings),
        reverse=True,
    )


def candidate_is_eligible_for_vision_review(candidate: YouTubeCandidate, settings: YouTubeRankingSettings) -> bool:
    if not candidate_is_duration_eligible_for_review(candidate, settings):
        return False
    payload = candidate.vision_payload if isinstance(candidate.vision_payload, dict) else {}
    if isinstance(payload.get("posePrefilter"), dict):
        return candidate.status != "rejected" and candidate_pose_prefilter_passed(candidate)
    if settings.pose_prefilter_enabled:
        return candidate_pose_prefilter_passed(candidate)
    if settings.semantic_gate_enabled:
        return candidate_semantic_gate_passed(candidate) and candidate.status != "rejected"
    return True


def run_youtube_candidate_review_pass(
    *,
    exercise: ExerciseEntry,
    ranked: list[YouTubeCandidate],
    settings: YouTubeRankingSettings,
    debug_candidates_by_key: dict[str, YouTubeCandidate],
    semantic_gate: SemanticGateFn | None,
    pose_ranker: PoseRankerFn | None,
    vision_ranker: VisionRankerFn | None,
    exercise_motion_contract: dict[str, Any] | None = None,
) -> CandidateReviewPassResult:
    reviewed = list(ranked)
    debug_by_key = dict(debug_candidates_by_key)
    semantic_elapsed = 0.0
    pose_elapsed = 0.0
    vision_elapsed = 0.0
    recoverable_vlm_failures: list[CriticalVlmInteractionError] = []

    if settings.semantic_gate_enabled:
        semantic_gate_started = time.monotonic()
        try:
            reviewed = rank_candidates_with_semantic_gate(
                exercise=exercise,
                ranked=reviewed,
                settings=settings,
                semantic_gate=semantic_gate,
                debug_scored_by_key=debug_by_key,
            )
        finally:
            if isinstance(semantic_gate, LlamaCppSemanticGate):
                semantic_gate.close(force_stop_server=True)
            semantic_elapsed = time.monotonic() - semantic_gate_started

    if settings.pose_prefilter_enabled:
        if isinstance(vision_ranker, LlamaCppVisionRanker):
            raise RuntimeError(
                "YOLO pose filtering cannot run while a shared llama.cpp ranker owns the GPU. "
                "Prepare pose-filtered candidates before passing a shared vision ranker."
            )
        pose_started = time.monotonic()
        reviewed = rank_candidates_with_pose_prefilter(
            exercise=exercise,
            ranked=reviewed,
            settings=settings,
            pose_ranker=pose_ranker,
            exercise_motion_contract=exercise_motion_contract,
        )
        debug_by_key.update({candidate.key(): candidate for candidate in reviewed})
        pose_elapsed = time.monotonic() - pose_started

    if settings.rank_with_vision:
        vision_started = time.monotonic()
        vision_candidates = [
            candidate
            for candidate in reviewed
            if candidate_is_eligible_for_vision_review(candidate, settings)
        ]
        if not vision_candidates:
            reviewed = demote_candidates_failing_source_gate(
                sort_youtube_reviewed_candidates(reviewed, settings)
            )
            return CandidateReviewPassResult(
                ranked=reviewed,
                debug_candidates_by_key=debug_by_key,
                semantic_elapsed_seconds=semantic_elapsed,
                pose_elapsed_seconds=pose_elapsed,
                vision_elapsed_seconds=time.monotonic() - vision_started,
                recoverable_vlm_failures=recoverable_vlm_failures,
            )
        active_vision_ranker = vision_ranker
        owned_vision_ranker: LlamaCppVisionRanker | None = None
        if active_vision_ranker is None:
            # llama.cpp divides the total context between parallel slots. A
            # one-video pass has no competing video and needs all its frames.
            if (len(vision_candidates) == 1 and settings.llama_cpp_auto_start_server
                    and not settings.llama_cpp_shared_server and not settings.keep_llama_cpp_server):
                settings = dataclass_replace(settings, llama_cpp_parallel=1, vision_llm_workers=1)
            owned_vision_ranker = LlamaCppVisionRanker(settings)
            active_vision_ranker = owned_vision_ranker
        try:
            if isinstance(active_vision_ranker, LlamaCppVisionRanker):
                reranked = rank_candidates_with_prepared_vision_reviews(
                    exercise=exercise,
                    ranked=vision_candidates,
                    settings=settings,
                    vision_ranker=active_vision_ranker,
                    exercise_motion_contract=exercise_motion_contract,
                    recoverable_failures=recoverable_vlm_failures,
                )
            else:
                reranked = rank_candidates_with_vision_ranker(
                    exercise=exercise,
                    ranked=vision_candidates,
                    settings=settings,
                    vision_ranker=active_vision_ranker,
                )
        finally:
            if owned_vision_ranker is not None:
                owned_vision_ranker.close(force_stop_server=True)
        reranked_by_key = {candidate.key(): candidate for candidate in reranked}
        reviewed = [reranked_by_key.get(candidate.key(), candidate) for candidate in reviewed]
        debug_by_key.update({candidate.key(): candidate for candidate in reviewed})
        vision_elapsed = time.monotonic() - vision_started
        reviewed = sort_youtube_reviewed_candidates(reviewed, settings)
    else:
        reviewed = sort_youtube_reviewed_candidates(reviewed, settings)
    reviewed = demote_candidates_failing_source_gate(reviewed)

    return CandidateReviewPassResult(
        ranked=reviewed,
        debug_candidates_by_key=debug_by_key,
        semantic_elapsed_seconds=semantic_elapsed,
        pose_elapsed_seconds=pose_elapsed,
        vision_elapsed_seconds=vision_elapsed,
        recoverable_vlm_failures=recoverable_vlm_failures,
    )


def youtube_candidate_is_suitable_after_review(
    candidate: YouTubeCandidate,
    settings: YouTubeRankingSettings,
) -> bool:
    if candidate.status != "recommended":
        return False
    if vision_payload_has_legacy_boundary_override(candidate.vision_payload):
        return False
    if not bool(youtube_candidate_first_attempt_readiness(candidate).get("eligible")):
        return False
    if youtube_candidate_source_gate_reasons(candidate):
        return False
    if settings.pose_prefilter_enabled and not candidate_pose_prefilter_passed(candidate):
        return False
    if (
        settings.semantic_gate_enabled
        and not settings.pose_prefilter_enabled
        and not candidate_semantic_gate_passed(candidate)
    ):
        return False
    if settings.rank_with_vision and candidate.vision_score is None:
        return False
    return True


def youtube_suitable_candidate_count(
    ranked: list[YouTubeCandidate],
    settings: YouTubeRankingSettings,
) -> int:
    return sum(1 for candidate in ranked if youtube_candidate_is_suitable_after_review(candidate, settings))


def youtube_first_attempt_portfolio_target(
    ranked: list[YouTubeCandidate],
    settings: YouTubeRankingSettings,
) -> tuple[int, str | None]:
    """Return the bounded source count justified by the best ready candidate."""
    suitable_readiness = [
        youtube_candidate_first_attempt_readiness(candidate)
        for candidate in ranked
        if youtube_candidate_is_suitable_after_review(candidate, settings)
    ]
    tiers = {
        str(readiness.get("tier") or "").strip().lower()
        for readiness in suitable_readiness
    }
    if "high" in tiers:
        return 1, "high"
    if "medium" in tiers:
        return 2, "medium"
    if "marginal" in tiers:
        return 3, "marginal"
    return 1, None


_SUPPORT_MODE_ALIASES = {
    "sitting": "seated",
    "sit": "seated",
    "supine": "lying",
    "prone": "lying",
    "kneel": "kneeling",
}
_SUPPORT_MODE_PATTERN = re.compile(
    r"\b(" + "|".join((*EXERCISE_SUPPORT_MODE_TERMS, *_SUPPORT_MODE_ALIASES)) + r")\b",
    flags=re.IGNORECASE,
)
_SUPPORT_MODE_CONTRAST_PATTERN = re.compile(
    r"\b(" + "|".join(EXERCISE_SUPPORT_MODE_TERMS) + r")\s+vs\.?\s+("
    + "|".join(EXERCISE_SUPPORT_MODE_TERMS)
    + r")\b",
    flags=re.IGNORECASE,
)
_SUPPORT_MODE_OBSERVED_PATTERN = re.compile(
    r"\b(?:subject is|visible (?:subject|movement) is|performed from(?: a)?|from a|clearly)\s+"
    r"(" + "|".join((*EXERCISE_SUPPORT_MODE_TERMS, *_SUPPORT_MODE_ALIASES)) + r")\b",
    flags=re.IGNORECASE,
)


def normalize_mentioned_support_mode(value: str) -> str | None:
    text = re.sub(r"[^a-z0-9]+", "_", value.strip().casefold()).strip("_")
    text = _SUPPORT_MODE_ALIASES.get(text, text)
    return text if text in EXERCISE_SUPPORT_MODE_TERMS else None


def contract_start_support_mode(contract: dict[str, Any] | None) -> str | None:
    return contract_pose_support_mode(contract, "startPoseConstraints")


def candidate_vision_evidence_text(candidate: YouTubeCandidate) -> str:
    parts: list[str] = [" ".join(candidate.score_reasons)]
    payload = candidate.vision_payload if isinstance(candidate.vision_payload, dict) else {}

    def visit(node: Any) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key in {"reason", "note", "blocking_issues", "blockingIssues"}:
                    if isinstance(value, str):
                        parts.append(value)
                    elif isinstance(value, list):
                        parts.extend(str(item) for item in value if str(item).strip())
                else:
                    visit(value)
        elif isinstance(node, list):
            for item in node:
                visit(item)

    visit(payload)
    return " ".join(part for part in parts if part)


def observed_support_mode_from_vision_text(text: str, *, contract_mode: str) -> str | None:
    if not text.strip():
        return None
    contrast = _SUPPORT_MODE_CONTRAST_PATTERN.search(text)
    if contrast is not None:
        left = normalize_mentioned_support_mode(contrast.group(1))
        right = normalize_mentioned_support_mode(contrast.group(2))
        if left and right and left != right:
            if left == contract_mode:
                return right
            if right == contract_mode:
                return left
            return left
    observed = _SUPPORT_MODE_OBSERVED_PATTERN.search(text)
    if observed is not None:
        mode = normalize_mentioned_support_mode(observed.group(1))
        if mode and mode != contract_mode:
            return mode
    mentioned = [
        mode
        for match in _SUPPORT_MODE_PATTERN.finditer(text)
        if (mode := normalize_mentioned_support_mode(match.group(1)))
    ]
    other = [mode for mode in dict.fromkeys(mentioned) if mode != contract_mode]
    if len(other) == 1 and "wrong" in text.casefold() and contract_mode in mentioned:
        return other[0]
    return None


def infer_observed_support_mode_correction(
    ranked: list[YouTubeCandidate],
    contract: dict[str, Any] | None,
    settings: YouTubeRankingSettings,
) -> str | None:
    contract_mode = contract_start_support_mode(contract)
    if contract_mode is None:
        return None
    votes: dict[str, int] = {}
    for candidate in ranked:
        if youtube_candidate_is_suitable_after_review(candidate, settings):
            continue
        if settings.pose_prefilter_enabled and not candidate_pose_prefilter_passed(candidate):
            continue
        if settings.rank_with_vision and candidate.vision_score is None:
            continue
        observed = observed_support_mode_from_vision_text(
            candidate_vision_evidence_text(candidate),
            contract_mode=contract_mode,
        )
        if observed is None:
            continue
        votes[observed] = votes.get(observed, 0) + 1
    if not votes:
        return None
    winner, winner_count = max(votes.items(), key=lambda item: item[1])
    if sum(1 for count in votes.values() if count == winner_count) > 1:
        return None
    return winner


def candidate_review_frame_paths(candidate: YouTubeCandidate) -> list[Path]:
    payload = candidate.vision_payload if isinstance(candidate.vision_payload, dict) else {}
    reviewed_chunks = payload.get("reviewedChunks")
    if not isinstance(reviewed_chunks, list):
        return []
    ordered_chunks = sorted(
        (chunk for chunk in reviewed_chunks if isinstance(chunk, dict)),
        key=lambda chunk: float(chunk.get("score") or 0.0),
        reverse=True,
    )
    for chunk in ordered_chunks:
        debug = chunk.get("debugArtifacts")
        debug_path = Path(str(debug.get("debugPath") or "")) if isinstance(debug, dict) else None
        if debug_path is None or not debug_path.is_file():
            continue
        try:
            debug_payload = json.loads(debug_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        paths = [
            Path(str(value))
            for value in debug_payload.get("framePaths", [])
            if str(value).strip() and Path(str(value)).is_file()
        ]
        if paths:
            return paths
    return []


def build_source_observed_boundary_prompt(exercise: ExerciseEntry, candidate: YouTubeCandidate) -> str:
    return (
        "Classify the natural visible boundary of the exact target exercise from these ordered source frames. "
        "Ignore any previous movement contract. Use exercise knowledge only to interpret the visible human motion; "
        "do not name equipment or describe anatomy. Distinguish the target action from assistance or reset after it.\n"
        f"Target exercise: {exercise.name}.\n"
        f"Video title: {candidate.title}.\n"
        "naturalBoundary must be exactly one_way_then_hand_assisted_reset, unassisted_return_to_start, or unclear. "
        "Return JSON only with exactly these keys: exactExerciseVisible (boolean), targetActionContinuous (boolean), "
        "normalSpeed (boolean), cleanTargetIntervalVisible (boolean), naturalBoundary (string), "
        "handAssistedResetVisible (boolean)."
    )


def source_observed_completion_boundary(
    *,
    exercise: ExerciseEntry,
    candidate: YouTubeCandidate,
    settings: YouTubeRankingSettings,
    vision_ranker: "LlamaCppVisionRanker",
) -> dict[str, Any] | None:
    from exercise_motion_pkg.segment_detection import extract_json_object

    frame_paths = candidate_review_frame_paths(candidate)
    if not frame_paths:
        return None
    raw = vision_ranker.client.caption_images(
        frame_paths=frame_paths,
        prompt=build_source_observed_boundary_prompt(exercise, candidate),
        max_tokens=512,
        request_timeout_seconds=settings.llama_cpp_request_timeout_seconds,
        disable_reasoning=True,
        json_response=True,
        temperature=0.0,
        top_p=1.0,
        top_k=0,
    )
    payload = extract_json_object(raw)
    if not isinstance(payload, dict) or any(
        payload.get(key) is not True
        for key in (
            "exactExerciseVisible",
            "targetActionContinuous",
            "normalSpeed",
            "cleanTargetIntervalVisible",
        )
    ):
        return None
    if (
        str(payload.get("naturalBoundary") or "").strip() != "one_way_then_hand_assisted_reset"
        or payload.get("handAssistedResetVisible") is not True
    ):
        return None
    return {
        "naturalBoundary": "one_way_then_hand_assisted_reset",
        "handAssistedResetVisible": True,
        "resetOrAssistanceAfterTarget": "post-target hand-assisted reset",
        "targetActionContinuous": True,
        "normalSpeed": True,
        "cleanTargetIntervalVisible": True,
    }


def demote_candidates_missing_required_review(
    ranked: list[YouTubeCandidate],
    settings: YouTubeRankingSettings,
) -> list[YouTubeCandidate]:
    """Do not advertise pose-only candidates as fully recommended sources."""
    if not settings.rank_with_vision:
        return ranked
    return [
        replace_candidate(
            candidate,
            status="candidate",
            score_reasons=dedupe_reasons([*candidate.score_reasons, "vision_review_not_completed"]),
        )
        if candidate.status == "recommended" and candidate.vision_score is None
        else candidate
        for candidate in ranked
    ]


def _semantic_window(gate: LlamaCppSemanticGate, candidates: list[YouTubeCandidate]) -> SemanticGateFn:
    """Share one text-model load across consecutive single-candidate reviews.

    Keep independent prompts and consume each result only at its normal turn.
    Never checkpoint speculative answers or hold the text model during pose work.
    """
    answers = {}
    downloads = {}

    def score(exercise, candidate, settings):
        if not answers:
            try:
                with ThreadPoolExecutor(max_workers=len(candidates)) as pool:
                    for item in candidates:
                        if candidate_is_duration_eligible_for_review(item, settings):
                            answers[item.key()] = pool.submit(gate, exercise, item, settings)
            finally:
                gate.close(force_stop_server=True)
            # Overlap one eligible next download with current pose/vision.
            # Answers remain private until their actual review turn.
            if settings.youtube_preview_cache_dir and settings.pose_prefilter_enabled and settings.vision_download_workers > 1:
                for item in candidates[1:]:
                    future = answers.get(item.key())
                    if future is None or future.exception() is not None:
                        continue
                    value, reasons, payload = normalize_semantic_gate_result(future.result())
                    peek = apply_semantic_gate_score(
                        item, exercise=exercise, semantic_score=value, semantic_reasons=reasons,
                        semantic_payload=payload, settings=settings)
                    if candidate_is_semantic_visual_review_candidate(peek, settings=settings):
                        pool = ThreadPoolExecutor(max_workers=1)
                        downloads[item.key()] = pool.submit(prefetch_youtube_previews_parallel, [item], settings)
                        pool.shutdown(wait=False)
                        break
        if candidate.key() in downloads:
            # Join before the ordinary cache lookup; a failed speculative
            # download is not a review and the normal path can still retry.
            downloads.pop(candidate.key()).exception()
        return answers[candidate.key()].result()

    return score


def run_youtube_candidate_review_batches(
    *,
    exercise: ExerciseEntry,
    ranked: list[YouTubeCandidate],
    settings: YouTubeRankingSettings,
    debug_candidates_by_key: dict[str, YouTubeCandidate],
    semantic_gate: SemanticGateFn | None,
    pose_ranker: PoseRankerFn | None,
    vision_ranker: VisionRankerFn | None,
    exercise_motion_contract: dict[str, Any] | None = None,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
    budget: DiscoveryBudget | None = None,
) -> CandidateReviewPassResult:
    if not ranked:
        return CandidateReviewPassResult(ranked=[], debug_candidates_by_key=dict(debug_candidates_by_key))

    batch_size = settings.resolved_candidate_review_batch_size()
    configured_target_suitable_count = settings.resolved_candidate_review_target_suitable_count()
    debug_by_key = dict(debug_candidates_by_key)
    reviewed_by_key: dict[str, YouTubeCandidate] = {
        key: candidate
        for key, candidate in debug_by_key.items()
        if candidate_review_is_complete_for_settings(candidate, settings, exercise=exercise)
    }
    if budget is not None:
        for key, payload in budget.reviewed.items():
            try:
                candidate = YouTubeCandidate(**payload)
            except (TypeError, ValueError):
                continue
            if not candidate_review_is_complete_for_settings(candidate, settings, exercise=exercise):
                continue
            if not youtube_candidate_is_excluded(candidate, set(settings.excluded_candidate_keys)):
                reviewed_by_key[key] = candidate
                debug_by_key[key] = candidate
    review_batches: list[dict[str, Any]] = []
    semantic_elapsed = 0.0
    pose_elapsed = 0.0
    vision_elapsed = 0.0
    recoverable_vlm_failures: list[CriticalVlmInteractionError] = []

    pending_ranked = [
        candidate for candidate in ranked if candidate.key() not in reviewed_by_key
    ]
    bounded_ranked = prioritize_semantic_review_query_coverage(pending_ranked)[
        : youtube_candidate_review_hard_cap(settings)
    ]
    if budget is not None and budget.reviewed:
        # A failed download is not a quality judgment. Keep the same bounded
        # pool, but try fresh sources before paying for the same failed URLs.
        def failed_preview(candidate: YouTubeCandidate) -> bool:
            previous = budget.reviewed.get(candidate.key()) or {}
            pose = (previous.get("vision_payload") or {}).get("posePrefilter") or {}
            return (pose_prefilter_review_incomplete(pose)
                    and str(pose.get("error")).startswith("Preview download failed for "))

        bounded_ranked.sort(key=failed_preview)
    semantic_width = 1
    if batch_size == 1 and settings.semantic_gate_enabled and isinstance(semantic_gate, LlamaCppSemanticGate):
        semantic_width = min(settings.resolved_semantic_gate_llm_workers(), settings.llama_cpp_parallel or 1,
                             settings.resolved_semantic_gate_candidates_per_exercise(), 3)
    window_end = 0
    batch_gate = semantic_gate
    for batch_index, start in enumerate(range(0, len(bounded_ranked), batch_size), start=1):
        if youtube_suitable_candidate_count(list(reviewed_by_key.values()), settings) >= configured_target_suitable_count:
            break
        allowed = budget.remaining(batch_size) if budget is not None else batch_size
        if allowed <= 0:
            break
        batch = bounded_ranked[start : start + allowed]
        if not batch:
            continue
        if semantic_width > 1 and start >= window_end:
            width = budget.remaining(semantic_width) if budget is not None else semantic_width
            if width <= 0:
                break
            window_end = start + width
            batch_gate = _semantic_window(semantic_gate, bounded_ranked[start:window_end])
        pass_result = run_youtube_candidate_review_pass(
            exercise=exercise,
            ranked=batch,
            settings=settings,
            debug_candidates_by_key=debug_by_key,
            semantic_gate=batch_gate,
            pose_ranker=pose_ranker,
            vision_ranker=vision_ranker,
            exercise_motion_contract=exercise_motion_contract,
        )
        semantic_elapsed += pass_result.semantic_elapsed_seconds
        pose_elapsed += pass_result.pose_elapsed_seconds
        vision_elapsed += pass_result.vision_elapsed_seconds
        debug_by_key = pass_result.debug_candidates_by_key
        # Stamp only this turn's reviewed inputs, never untouched historical reviews.
        if single_dumbbell_naming_requirement(exercise.name, exercise.motion_context):
            for candidate in [*pass_result.ranked, *(debug_by_key.get(item.key()) for item in batch)]:
                if candidate is not None and isinstance(candidate.vision_payload, dict):
                    candidate.vision_payload["singleDumbbellNamingPolicyVersion"] = _single_dumbbell_policy(exercise)
        for candidate in pass_result.ranked:
            reviewed_by_key[candidate.key()] = candidate
            debug_by_key[candidate.key()] = candidate
        if budget is not None:
            budget.record({candidate.key(): asdict(debug_by_key.get(candidate.key(), candidate)) for candidate in batch})
        recoverable_vlm_failures.extend(pass_result.recoverable_vlm_failures)
        accumulated_ranked = sort_youtube_reviewed_candidates(reviewed_by_key.values(), settings)
        suitable_count = youtube_suitable_candidate_count(accumulated_ranked, settings)
        adaptive_target_suitable_count, best_readiness_tier = youtube_first_attempt_portfolio_target(
            accumulated_ranked,
            settings,
        )
        # The configured value is a portfolio target, not merely a ceiling.
        # A high-readiness source can lead the portfolio, but it cannot stand
        # in for the distinct fallback source required when reconstruction or
        # final validation rejects that leader.
        target_suitable_count = configured_target_suitable_count
        batch_payload = {
            "batchIndex": batch_index,
            "startIndex": start,
            "endIndexExclusive": start + len(batch),
            "inputCandidateCount": len(batch),
            "reviewedCandidateCount": len(reviewed_by_key),
            "suitableCandidateCount": suitable_count,
            "targetSuitableCandidateCount": target_suitable_count,
            "configuredTargetSuitableCandidateCount": configured_target_suitable_count,
            "adaptiveTargetSuitableCandidateCount": adaptive_target_suitable_count,
            "bestFirstAttemptReadinessTier": best_readiness_tier,
            "semanticGateElapsedSeconds": round_elapsed(pass_result.semantic_elapsed_seconds),
            "posePrefilterElapsedSeconds": round_elapsed(pass_result.pose_elapsed_seconds),
            "visionScoringElapsedSeconds": round_elapsed(pass_result.vision_elapsed_seconds),
            "stoppedAfterBatch": False,
        }
        if suitable_count >= target_suitable_count:
            batch_payload["stoppedAfterBatch"] = True
            batch_payload["stopReason"] = "target_suitable_candidate_count_reached"
        if budget is not None:
            batch_payload["turnReviewedCandidateCount"] = budget.consumed
            batch_payload["turnCandidateBudget"] = budget.candidate_limit
            batch_payload["turnBudgetExhausted"] = budget.exhausted
        review_batches.append(batch_payload)
        if progress_callback is not None:
            progress_callback(dict(batch_payload))
        if suitable_count >= target_suitable_count:
            break

    if recoverable_vlm_failures:
        raise recoverable_vlm_failures[0]

    ranked_reviewed = demote_candidates_failing_source_gate(
        demote_candidates_missing_required_review(
            sort_youtube_reviewed_candidates(reviewed_by_key.values(), settings),
            settings,
        )
    )
    if not ranked_reviewed and (
        budget is None or (budget.candidate_limit <= 0 and budget.seconds_limit <= 0)
    ):
        ranked_reviewed = sort_youtube_reviewed_candidates(ranked, settings)
    return CandidateReviewPassResult(
        ranked=ranked_reviewed,
        debug_candidates_by_key=debug_by_key,
        semantic_elapsed_seconds=semantic_elapsed,
        pose_elapsed_seconds=pose_elapsed,
        vision_elapsed_seconds=vision_elapsed,
        review_batches=review_batches,
    )


def youtube_candidate_review_can_expand(settings: YouTubeRankingSettings, available_count: int) -> bool:
    if available_count <= 0:
        return False
    limits: list[int] = []
    if settings.semantic_gate_enabled:
        limits.append(settings.resolved_semantic_gate_max_candidates_per_exercise())
    if settings.pose_prefilter_enabled:
        limits.append(settings.resolved_pose_prefilter_candidates_per_exercise())
    if settings.rank_with_vision:
        limits.append(max(0, settings.vision_candidates_per_exercise))
    return any(limit < available_count for limit in limits)


def youtube_candidate_review_hard_cap(settings: YouTubeRankingSettings) -> int:
    limits = [max(1, settings.max_candidates)]
    if settings.semantic_gate_enabled:
        limits.append(settings.resolved_semantic_gate_max_candidates_per_exercise())
    if settings.pose_prefilter_enabled:
        limits.append(settings.resolved_pose_prefilter_candidates_per_exercise())
    if settings.rank_with_vision:
        limits.append(max(1, settings.vision_candidates_per_exercise))
    return max(limits)


def youtube_candidate_search_can_expand(settings: YouTubeRankingSettings) -> bool:
    return settings.semantic_gate_enabled or settings.pose_prefilter_enabled or settings.rank_with_vision


def youtube_candidate_search_should_expand(
    *,
    suitable_count: int,
    settings: YouTubeRankingSettings,
    expanded_results_per_query: int | None,
    search_expansion_queries: list[str],
) -> bool:
    """Widen search while the reviewed source portfolio is below its target."""
    return (
        suitable_count < settings.resolved_candidate_review_target_suitable_count()
        and youtube_candidate_search_can_expand(settings)
        and (expanded_results_per_query is not None or bool(search_expansion_queries))
    )


def expanded_youtube_candidate_review_settings(
    settings: YouTubeRankingSettings,
    available_count: int,
) -> YouTubeRankingSettings:
    changes: dict[str, Any] = {}
    if settings.semantic_gate_enabled:
        # The batch runner stops as soon as the suitable-source target is met,
        # so making the remaining ranked pool available is progressive rather
        # than an eager review of every search result.
        changes["semantic_gate_max_candidates_per_exercise"] = available_count
    if settings.pose_prefilter_enabled:
        changes["pose_prefilter_candidates_per_exercise"] = available_count
    if settings.rank_with_vision:
        changes["vision_candidates_per_exercise"] = available_count
    return dataclass_replace(settings, **changes)


def build_youtube_candidate_expansion_payload(
    *,
    settings: YouTubeRankingSettings,
    available_count: int,
    initial_suitable_count: int,
) -> dict[str, Any]:
    return {
        "triggered": False,
        "reason": None,
        "reviewExpansionTriggered": False,
        "searchExpansionTriggered": False,
        "availableReviewCandidates": available_count,
        "initialSuitableCandidateCount": initial_suitable_count,
        "reviewBatchSize": settings.resolved_candidate_review_batch_size(),
        "reviewTargetSuitableCandidateCount": settings.resolved_candidate_review_target_suitable_count(),
        "reviewBatchingEnabled": settings.resolved_candidate_review_batch_size() < available_count,
        "initialSemanticGateCandidatesPerExercise": (
            settings.resolved_semantic_gate_candidates_per_exercise()
            if settings.semantic_gate_enabled
            else None
        ),
        "initialSemanticGateMaxCandidatesPerExercise": (
            settings.resolved_semantic_gate_max_candidates_per_exercise()
            if settings.semantic_gate_enabled
            else None
        ),
        "initialSemanticGateTargetPassCount": (
            settings.resolved_semantic_gate_target_pass_count()
            if settings.semantic_gate_enabled
            else None
        ),
        "initialPosePrefilterCandidatesPerExercise": (
            settings.resolved_pose_prefilter_candidates_per_exercise()
            if settings.pose_prefilter_enabled
            else None
        ),
        "initialVisionCandidatesPerExercise": (
            settings.vision_candidates_per_exercise
            if settings.rank_with_vision
            else None
        ),
    }


def expanded_youtube_search_results_per_query(settings: YouTubeRankingSettings) -> int | None:
    current = max(1, settings.results_per_query)
    expanded = max(
        current + YOUTUBE_FAILURE_SEARCH_EXPANSION_MIN_INCREMENT,
        current * YOUTUBE_FAILURE_SEARCH_EXPANSION_MULTIPLIER,
    )
    expanded = min(expanded, YOUTUBE_FAILURE_SEARCH_EXPANSION_MAX_RESULTS_PER_QUERY)
    if expanded <= current:
        return None
    return expanded


def collect_youtube_search_candidates(
    *,
    queries: list[str],
    settings: YouTubeRankingSettings,
    search_fn: SearchFn,
    existing_by_key: dict[str, YouTubeCandidate] | None = None,
    phase: str = "initial",
    budget: DiscoveryBudget | None = None,
    allow_transient_search_errors: bool = False,
) -> YouTubeSearchPassResult:
    excluded_keys = set(settings.excluded_candidate_keys)
    by_key = {
        key: candidate
        for key, candidate in dict(existing_by_key or {}).items()
        if not youtube_candidate_is_excluded(candidate, excluded_keys)
    }
    initial_count = len(by_key)
    search_errors: list[dict[str, Any]] = []
    search_attempts: list[dict[str, Any]] = []
    elapsed_total = 0.0
    excluded_total = 0
    for query in queries:
        if budget is not None and budget.exhausted:
            break
        search_started = time.monotonic()
        try:
            search_results, attempts = search_youtube_with_empty_retries(
                query,
                settings=settings,
                search_fn=search_fn,
                budget=budget,
            )
            elapsed_total += time.monotonic() - search_started
            new_for_query = 0
            excluded_for_query = 0
            excluded_candidates_for_query: list[dict[str, Any]] = []
            for result_rank, candidate in enumerate(search_results, start=1):
                if not candidate.url:
                    continue
                if youtube_candidate_is_excluded(candidate, excluded_keys):
                    excluded_for_query += 1
                    excluded_candidates_for_query.append(
                        youtube_candidate_exclusion_debug_payload(candidate, excluded_keys)
                    )
                    continue
                key = candidate.key()
                existing_candidate = by_key.get(key)
                existing_payload = (
                    dict(existing_candidate.vision_payload or {})
                    if existing_candidate is not None
                    else dict(candidate.vision_payload or {})
                )
                discovery = dict(existing_payload.get("searchDiscovery") or {})
                matched_queries = dedupe_reasons(
                    [*list(discovery.get("queries") or []), query]
                )
                phases = dedupe_reasons(
                    [*list(discovery.get("phases") or []), phase]
                )
                previous_rank = as_optional_int(discovery.get("bestResultRank"))
                discovery.update(
                    {
                        "queries": matched_queries,
                        "phases": phases,
                        "bestResultRank": (
                            result_rank
                            if previous_rank is None
                            else min(previous_rank, result_rank)
                        ),
                    }
                )
                existing_payload["searchDiscovery"] = discovery
                if existing_candidate is None:
                    by_key[key] = replace_candidate(
                        candidate,
                        vision_payload=existing_payload,
                    )
                    new_for_query += 1
                else:
                    by_key[key] = replace_candidate(
                        existing_candidate,
                        vision_payload=existing_payload,
                    )
            excluded_total += excluded_for_query
            search_attempts.append(
                {
                    "query": query,
                    "phase": phase,
                    "resultsPerQuery": settings.results_per_query,
                    "attempts": attempts,
                    "resultCount": len(search_results),
                    "excludedCandidateCount": excluded_for_query,
                    "excludedCandidates": excluded_candidates_for_query,
                    "newCandidateCount": new_for_query,
                }
            )
        except YouTubeSearchError as exc:
            elapsed_total += time.monotonic() - search_started
            if not allow_transient_search_errors or not exc.transient:
                raise
            search_errors.append(
                {
                    "query": query,
                    "phase": phase,
                    "resultsPerQuery": settings.results_per_query,
                    "error": exc.message,
                    "transient": True,
                }
            )
            continue
        except Exception as exc:
            elapsed_total += time.monotonic() - search_started
            search_errors.append(
                {
                    "query": query,
                    "phase": phase,
                    "resultsPerQuery": settings.results_per_query,
                    "error": str(exc),
                }
            )
            continue
    return YouTubeSearchPassResult(
        by_key=by_key,
        search_errors=search_errors,
        search_attempts=search_attempts,
        elapsed_seconds=elapsed_total,
        new_candidate_count=len(by_key) - initial_count,
        excluded_candidate_count=excluded_total,
    )


def prioritize_semantic_review_query_coverage(
    ranked: list[YouTubeCandidate],
) -> list[YouTubeCandidate]:
    """Interleave global text rank with the best result from each search route."""
    if len(ranked) < 2:
        return list(ranked)
    global_index = {candidate.key(): index for index, candidate in enumerate(ranked)}
    best_by_query: dict[str, tuple[int, int, YouTubeCandidate]] = {}
    for candidate in ranked:
        payload = candidate.vision_payload if isinstance(candidate.vision_payload, dict) else {}
        discovery = payload.get("searchDiscovery")
        if not isinstance(discovery, dict):
            continue
        result_rank = as_optional_int(discovery.get("bestResultRank"))
        if result_rank is None:
            continue
        for query in discovery.get("queries") or []:
            query_key = normalize_search_query(str(query)).casefold()
            if not query_key:
                continue
            candidate_key = (result_rank, global_index[candidate.key()], candidate)
            current = best_by_query.get(query_key)
            if current is None or candidate_key[:2] < current[:2]:
                best_by_query[query_key] = candidate_key
    route_heads: list[YouTubeCandidate] = []
    route_head_keys: set[str] = set()
    for _rank, _global_index, candidate in best_by_query.values():
        if candidate.key() in route_head_keys:
            continue
        route_head_keys.add(candidate.key())
        route_heads.append(candidate)
    prioritized: list[YouTubeCandidate] = []
    seen: set[str] = set()
    for source in (route_heads, ranked):
        for candidate in source:
            if candidate.key() in seen:
                continue
            seen.add(candidate.key())
            prioritized.append(candidate)
    return prioritized


def raise_if_all_youtube_searches_failed(
    search_result: YouTubeSearchPassResult,
    *,
    previously_successful_queries: Iterable[str] = (),
) -> None:
    if (
        search_result.by_key
        or search_result.search_attempts
        or any(str(query).strip() for query in previously_successful_queries)
        or not search_result.search_errors
    ):
        return
    first_error = search_result.search_errors[0]
    raise YouTubeSearchError(
        str(first_error.get("query") or ""),
        str(first_error.get("error") or "All YouTube searches failed."),
        transient=bool(first_error.get("transient")),
    )


def prefetch_youtube_candidate_previews(
    *,
    workout_plan_json: Path,
    equipment_json: Path | None = None,
    out_json: Path,
    settings: YouTubeRankingSettings,
    search_fn: SearchFn | None = None,
    preview_prefetcher: Callable[[list[YouTubeCandidate], YouTubeRankingSettings], None] = prefetch_youtube_previews_parallel,
) -> dict[str, Any]:
    """Prepare network-bound YouTube inputs without starting any GPU model."""
    started_at = time.monotonic()
    effective_search_fn = search_fn or (
        lambda query, results_per_query: search_youtube(
            query,
            results_per_query,
            timeout_seconds=settings.youtube_search_timeout_seconds,
            cookies_path=settings.youtube_cookies,
            cache_dir=settings.youtube_preview_cache_dir,
        )
    )
    exercises = load_workout_plan_exercises(
        workout_plan_json,
        include_disabled=settings.include_disabled,
        equipment_path=equipment_json,
    )
    exercise_payloads: list[dict[str, Any]] = []
    for exercise in exercises:
        cached_motion_contract = load_cached_exercise_motion_contract(exercise, settings)
        queries = (
            merge_youtube_queries([quote_youtube_search_term(exercise.name)], limit=1)
            if settings.single_exercise_name_query and exercise.name.strip()
            else build_youtube_queries_with_contract_aliases(exercise.name, cached_motion_contract)
        )
        # Prefetch is speculative. Searching every generated query before any
        # candidate has been reviewed duplicates discovery work and can spend
        # minutes warming sources that are never considered. Warm the first
        # review batch; discovery still has the remaining queries when that
        # batch does not yield a suitable source.
        prefetch_query_limit = 4
        prefetch_queries = list(queries[:prefetch_query_limit])
        contract_aliases = youtube_query_aliases_from_contract(cached_motion_contract)
        alias_query = next((
            query for query in queries
            if any(quote_youtube_search_term(alias).casefold() in query.casefold()
                   for alias in contract_aliases)
        ), None)
        if alias_query and alias_query not in prefetch_queries:
            if len(prefetch_queries) >= prefetch_query_limit:
                prefetch_queries[-1] = alias_query
            else:
                prefetch_queries.append(alias_query)
        search_result = collect_youtube_search_candidates(
            queries=prefetch_queries,
            settings=settings,
            search_fn=effective_search_fn,
            allow_transient_search_errors=True,
        )
        attempted_query_keys = {
            str(item.get("query") or "").casefold()
            for item in [*search_result.search_attempts, *search_result.search_errors]
        }
        prepared = [
            prepare_candidate_for_review(
                exercise,
                candidate,
                min_duration_seconds=settings.min_duration_seconds,
                max_duration_seconds=settings.max_duration_seconds,
            )
            for candidate in search_result.by_key.values()
        ]
        ranked = rank_youtube_review_pool(exercise, prepared, settings)
        prefetch_limit = max(
            settings.max_candidates,
            settings.resolved_pose_prefilter_candidates_per_exercise()
            if settings.pose_prefilter_enabled
            else 0,
            settings.vision_candidates_per_exercise if settings.rank_with_vision else 0,
        )
        # Preview downloads are speculative: discovery initially reviews one
        # candidate batch and fetches later candidates on demand if needed.
        # Warming the full pose/vision pool can download 24 videos before the
        # first four are reviewed, even when one of those four is sufficient.
        prefetch_limit = min(prefetch_limit, settings.resolved_candidate_review_batch_size())
        prefetched_candidates = ranked[: max(1, prefetch_limit)]
        preview_prefetcher(prefetched_candidates, settings)
        exercise_payloads.append(
            {
                "exerciseId": exercise.exercise_id,
                "exerciseName": exercise.name,
                "sourceExerciseName": exercise.source_name,
                "equipmentQualifiedExerciseName": exercise.equipment_qualified_name,
                "motionContext": exercise.motion_context,
                "slug": exercise.slug,
                # Discovery skips only queries that prefetch actually completed.
                # Timed-out queries remain eligible for the normal discovery retry.
                "queries": [
                    str(attempt["query"])
                    for attempt in search_result.search_attempts
                    if str(attempt.get("query") or "").strip()
                ],
                "deferredQueries": [
                    query for query in queries if query.casefold() not in attempted_query_keys
                ],
                "searchErrors": search_result.search_errors,
                "searchAttempts": search_result.search_attempts,
                # Keep the complete searched inventory for discovery. Only the
                # bounded leading subset is downloaded here; marking a query as
                # prefetched must not discard its un-downloaded alternatives.
                "candidates": [candidate.to_manifest_dict() for candidate in ranked],
            }
        )
    manifest = {
        "schemaVersion": 1,
        "kind": "youtube_candidate_prefetch",
        "sourcePlanPath": str(workout_plan_json),
        "sourcePlanSha256": hashlib.sha256(workout_plan_json.read_bytes()).hexdigest(),
        "equipmentJsonPath": str(equipment_json) if equipment_json is not None else None,
        "equipmentSha256": (
            hashlib.sha256(equipment_json.read_bytes()).hexdigest()
            if equipment_json is not None
            else None
        ),
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "youtubePreviewCacheDir": (
            str(settings.youtube_preview_cache_dir)
            if settings.youtube_preview_cache_dir is not None
            else None
        ),
        "elapsedSeconds": round_elapsed(time.monotonic() - started_at),
        "exercises": exercise_payloads,
    }
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def load_youtube_candidate_prefetch(
    path: Path | None,
    *,
    source_plan_path: Path,
) -> dict[str, tuple[list[str], dict[str, YouTubeCandidate]]]:
    if path is None or not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    expected_hash = hashlib.sha256(source_plan_path.read_bytes()).hexdigest()
    if payload.get("kind") != "youtube_candidate_prefetch" or payload.get("sourcePlanSha256") != expected_hash:
        return {}
    result: dict[str, tuple[list[str], dict[str, YouTubeCandidate]]] = {}
    for exercise in payload.get("exercises") or []:
        if not isinstance(exercise, dict):
            continue
        exercise_id = str(exercise.get("exerciseId") or "").strip()
        if not exercise_id:
            continue
        candidates: dict[str, YouTubeCandidate] = {}
        for item in exercise.get("candidates") or []:
            if not isinstance(item, dict) or not str(item.get("url") or "").strip():
                continue
            candidate = YouTubeCandidate(
                url=str(item["url"]),
                video_id=item.get("videoId"),
                title=str(item.get("title") or ""),
                channel=item.get("channel"),
                duration_seconds=item.get("durationSeconds"),
                view_count=item.get("viewCount"),
                upload_date=item.get("uploadDate"),
                description_snippet=item.get("descriptionSnippet"),
                thumbnail=item.get("thumbnail"),
                vision_score=coerce_float(item.get("visionScore")),
                final_score=coerce_float(item.get("finalScore")) or 0.0,
                status=str(item.get("status") or "candidate"),
                score_reasons=[str(reason) for reason in item.get("scoreReasons") or []],
                vision_payload=(
                    dict(item["visionPayload"])
                    if isinstance(item.get("visionPayload"), dict)
                    else None
                ),
                source_window_hint=(
                    dict(item["sourceWindowHint"])
                    if isinstance(item.get("sourceWindowHint"), dict)
                    else None
                ),
                source_video_path=as_optional_string(item.get("videoPath")),
                source_window_attempt_index=as_optional_int(item.get("sourceWindowAttemptIndex")),
            )
            candidates[candidate.key()] = candidate
        result[exercise_id] = (
            [str(query) for query in exercise.get("queries") or [] if str(query).strip()],
            candidates,
        )
    return result


def rank_candidate_with_yolo_pose(
    exercise: ExerciseEntry,
    candidate: YouTubeCandidate,
    settings: YouTubeRankingSettings,
    exercise_motion_contract: dict[str, Any] | None = None,
) -> PoseRankResult:
    temp_dir = tempfile.TemporaryDirectory(prefix="exercise-motion-yolo-pose-")
    try:
        video_path = download_youtube_preview(
            candidate.url,
            Path(temp_dir.name),
            settings.youtube_cookies,
            cache_dir=settings.youtube_preview_cache_dir,
        )
        pose_settings = PosePrefilterSettings(
            model=settings.pose_prefilter_model,
            sample_fps=settings.pose_prefilter_sample_fps,
            max_seconds=settings.pose_prefilter_max_seconds,
            scan_strategy=settings.pose_prefilter_scan_strategy,
            window_seconds=settings.pose_prefilter_window_seconds,
            overlap_seconds=settings.pose_prefilter_overlap_seconds,
            min_score=settings.pose_prefilter_min_score,
            min_keypoint_confidence=settings.pose_prefilter_min_keypoint_confidence,
            min_body_scale=settings.pose_prefilter_min_body_scale,
            max_candidates=settings.resolved_pose_prefilter_candidates_per_exercise(),
            device=settings.pose_prefilter_device,
            batch_size=settings.pose_prefilter_batch_size,
            target_exercise_name=exercise.name,
            target_motion_contract=exercise_motion_contract,
        )

        def operation():
            try:
                return run_yolo_pose_prefilter(video_path=video_path, settings=pose_settings)
            finally:
                if settings.llama_cpp_shared_server:
                    release_yolo_pose_cuda_memory()

        if settings.llama_cpp_shared_server:
            from .bake_and_rank import BakeAndRankRequest, LazyLlamaCppVisionSession

            # Shared discovery uses the same drain/residency protocol as baking.
            with _SHARED_POSE_HANDOFF_LOCK:
                session = LazyLlamaCppVisionSession(BakeAndRankRequest(
                    candidates_json=Path(temp_dir.name) / 'candidates.json',
                    workspace=Path(temp_dir.name), body_model_root=None,
                    shared_llama_server=True,
                    llama_cpp_base_url=settings.llama_cpp_base_url,
                    llama_cpp_model=settings.llama_cpp_model,
                    llama_cpp_server_command=settings.llama_cpp_server_command,
                ))
                try:
                    result = session.run_without_llama_overlap(
                        operation, small_stage='yolo_pose_prefilter', small_min_free_mib=1024)
                finally:
                    session.close()
        else:
            result = operation()
        return result.score, result.reasons, result.payload
    finally:
        temp_dir.cleanup()


def vision_backend_name(settings: YouTubeRankingSettings) -> str:
    return "llama-cpp-server"




def _warm_next_search(workspace: Path, exercise_id: str, settings: YouTubeRankingSettings,
                      stop: threading.Event) -> None:
    """Warm only raw search responses, never a reduced or pre-ranked candidate pool."""
    try:
        schedule = json.loads((workspace / "search_lookahead.json").read_text(encoding="utf-8"))
        summary = json.loads((workspace / "workout_motion_generation_summary.json").read_text(encoding="utf-8-sig"))
        if schedule["runId"] != summary["runId"] or summary["outcome"] != "running":
            return
        ids = schedule["exerciseIds"]
        index = ids.index(exercise_id) + 1
        if index >= len(ids):
            return
        report = json.loads((workspace / "exercise_motion_contract_prefetch_report.json").read_text(
            encoding="utf-8-sig"))
        target = next(row for row in report["exercises"] if row["exerciseId"] == ids[index])
        contract = target["exerciseMotionContract"]
        if exercise_motion_action_definition_review_reason(contract) is not None:
            return
        queries = build_youtube_queries_with_contract_aliases(target["exerciseName"], contract)
        started = time.monotonic()
        count = 0
        for query in queries:
            if stop.is_set() or time.monotonic() - started >= 90:
                break
            raise_if_youtube_rate_limit_cooldown_active()
            search_youtube(query, settings.results_per_query, cache_dir=settings.youtube_preview_cache_dir,
                           timeout_seconds=min(10, settings.youtube_search_timeout_seconds), speculative=True)
            count += 1
        print(f"[search lookahead] {target['exerciseName']}: {count}/{len(queries)} queries "
              f"in {time.monotonic() - started:.2f}s", flush=True)
    except (OSError, RuntimeError, ValueError, TypeError, KeyError, StopIteration, AttributeError) as exc:
        # A busy global search lock, offline provider or incomplete cache is not a review failure.
        print(f"[search lookahead] deferred to foreground: {type(exc).__name__}", flush=True)


@contextmanager
def _search_lookahead(workspace: Path, exercise_id: str, settings: YouTubeRankingSettings):
    if (not settings.youtube_preview_cache_dir or settings.youtube_cookies
            or settings.single_exercise_name_query or not (workspace / "search_lookahead.json").is_file()):
        yield
        return
    stop = threading.Event()
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(_warm_next_search, workspace, exercise_id, settings, stop)
        try:
            yield
        finally:
            stop.set()
            future.result()


def discover_and_rank_youtube_candidates(
    *,
    workout_plan_json: Path,
    equipment_json: Path | None = None,
    out_json: Path,
    settings: YouTubeRankingSettings,
    prefetched_candidates_json: Path | None = None,
    search_fn: SearchFn | None = None,
    query_planner: QueryPlannerFn | None = None,
    semantic_gate: SemanticGateFn | None = None,
    pose_ranker: PoseRankerFn | None = None,
    vision_ranker: VisionRankerFn | None = None,
    exercise_name_rewriter: ExerciseNameRewriteFn | None = None,
    exercise_motion_contract_provider: ExerciseMotionContractProviderFn | None = None,
    exercise_ids: set[str] | None = None,
) -> dict[str, Any]:
    if settings.rank_with_vision and vision_ranker is None:
        from .runtime_preflight import scene_backend
        scene_backend()
    run_started = time.monotonic()
    review_budget: DiscoveryBudget | None = None
    def budgeted_search(query: str, results_per_query: int) -> list[YouTubeCandidate]:
        remaining = review_budget.remaining_seconds() if review_budget is not None else None
        if remaining is not None and remaining <= 0:
            return []
        return search_youtube(query, results_per_query,
            timeout_seconds=min(settings.youtube_search_timeout_seconds, remaining) if remaining is not None else settings.youtube_search_timeout_seconds,
            cookies_path=settings.youtube_cookies, cache_dir=settings.youtube_preview_cache_dir)
    effective_search_fn = search_fn or budgeted_search
    exercises = load_workout_plan_exercises(
        workout_plan_json,
        include_disabled=settings.include_disabled,
        equipment_path=equipment_json,
    )
    selected_ids = {str(value).strip() for value in (exercise_ids or set()) if str(value).strip()}
    if selected_ids:
        available_ids = {exercise.exercise_id for exercise in exercises}
        unknown_ids = selected_ids - available_ids
        if unknown_ids:
            raise ValueError(
                "Unknown exercise ID(s) selected for YouTube discovery: "
                + ", ".join(sorted(unknown_ids))
            )
        exercises = [exercise for exercise in exercises if exercise.exercise_id in selected_ids]
    progress_path = out_json.with_name("youtube_discovery_progress.jsonl")
    if progress_path.exists():
        progress_path.unlink()
    append_youtube_discovery_progress(
        progress_path,
        event="discovery_started",
        started_at=run_started,
        sourcePlanPath=str(workout_plan_json),
        maxCandidates=settings.max_candidates,
        candidateReviewBatchSize=settings.resolved_candidate_review_batch_size(),
        candidateReviewTargetSuitableCount=settings.resolved_candidate_review_target_suitable_count(),
        semanticGateEnabled=settings.semantic_gate_enabled,
        posePrefilterEnabled=settings.pose_prefilter_enabled,
        visionEnabled=settings.rank_with_vision,
    )
    search_elapsed_total = 0.0
    review_pool_elapsed_total = 0.0
    semantic_gate_elapsed_total = 0.0
    pose_elapsed_total = 0.0
    vision_elapsed_total = 0.0
    exercise_name_rewrite_elapsed_total = 0.0
    exercise_motion_contract_elapsed_total = 0.0
    excluded_candidate_total = 0
    prefetched_by_exercise_id = load_youtube_candidate_prefetch(
        prefetched_candidates_json,
        source_plan_path=workout_plan_json,
    )
    vision_enabled = settings.rank_with_vision
    owns_vision_ranker = False
    if (
        settings.pose_prefilter_enabled
        and vision_ranker is None
        and settings.llama_cpp_auto_start_server
        and not settings.llama_cpp_shared_server
        and settings.llama_cpp_base_url is not None
    ):
        # A previous discovery process may have kept its local server alive
        # after releasing the file lock. Clear that stale GPU owner once at
        # startup; every ranker created below is force-stopped at its phase
        # boundary before YOLO can run.
        stop_llama_cpp_servers_for_base_url(
            settings.llama_cpp_base_url,
            expected_command=settings.llama_cpp_server_command,
            expected_model=settings.llama_cpp_model,
        )
    owns_query_planner = False
    query_planner_backend: str | None = None
    if settings.use_llama_cpp_query_planner and query_planner is None:
        query_planner = LlamaCppYouTubeQueryPlanner(
            settings,
            shared_ranker=vision_ranker if isinstance(vision_ranker, LlamaCppVisionRanker) else None,
        )
        owns_query_planner = True
        query_planner_backend = "llama-cpp"
    elif settings.use_deepseek_query_planner and query_planner is None:
        query_planner = DeepSeekYouTubeQueryPlanner(settings)
        owns_query_planner = True
        query_planner_backend = "deepseek"
    elif query_planner is not None:
        query_planner_backend = "custom"
    exercise_motion_contract_backend: str | None = None
    if settings.exercise_motion_contract_enabled and vision_enabled:
        if exercise_motion_contract_provider is not None:
            exercise_motion_contract_backend = "custom"
        elif settings.exercise_motion_contract_cache_dir is not None:
            # Only report the backend if we actually have a configured source
            # for generating/caching the contract.
            exercise_motion_contract_backend = "llama-cpp"
    owns_semantic_gate = False
    semantic_gate_ranker: LlamaCppSemanticGate | None = None
    if settings.semantic_gate_enabled and semantic_gate is None:
        semantic_gate_ranker = LlamaCppSemanticGate(
            settings,
            shared_ranker=vision_ranker if isinstance(vision_ranker, LlamaCppVisionRanker) else None,
        )
        owns_semantic_gate = True
        semantic_gate = semantic_gate_ranker
    exercise_payloads: list[dict[str, Any]] = []
    try:
        for source_exercise in exercises:
            exercise_turn_started = time.monotonic()
            append_youtube_discovery_progress(
                progress_path,
                event="exercise_started",
                started_at=run_started,
                exercise=source_exercise,
                sourceExerciseName=source_exercise.source_name,
                equipmentQualifiedExerciseName=source_exercise.equipment_qualified_name,
            )
            rewrite_started = time.monotonic()
            exercise_name_rewrite_ranker: LlamaCppVisionRanker | None = None
            owns_exercise_name_rewrite_ranker = False
            if (
                exercise_name_rewriter is None
                and settings.exercise_name_rewrite_enabled
                and settings.llama_cpp_base_url is not None
            ):
                rewrite_settings = text_llama_cpp_settings(settings)
                if (
                    isinstance(vision_ranker, LlamaCppVisionRanker)
                    and shared_ranker_matches_settings(vision_ranker, rewrite_settings)
                ):
                    exercise_name_rewrite_ranker = vision_ranker
                else:
                    exercise_name_rewrite_ranker = LlamaCppVisionRanker(rewrite_settings)
                    owns_exercise_name_rewrite_ranker = True
            if exercise_name_rewriter is not None:
                try:
                    exercise, exercise_name_rewrite_payload = exercise_name_rewriter(
                        source_exercise,
                        settings,
                        exercise_name_rewrite_ranker,
                    )
                finally:
                    if owns_exercise_name_rewrite_ranker and exercise_name_rewrite_ranker is not None:
                        exercise_name_rewrite_ranker.close(force_stop_server=True)
            else:
                try:
                    exercise, exercise_name_rewrite_payload = resolve_exercise_name_rewrite(
                        source_exercise,
                        settings,
                        exercise_name_rewrite_ranker,
                    )
                finally:
                    if owns_exercise_name_rewrite_ranker and exercise_name_rewrite_ranker is not None:
                        exercise_name_rewrite_ranker.close(force_stop_server=True)
            exercise_name_rewrite_elapsed_total += time.monotonic() - rewrite_started
            append_youtube_discovery_progress(
                progress_path,
                event="exercise_name_rewrite_completed",
                started_at=run_started,
                exercise=exercise,
                stageElapsedSeconds=round_elapsed(time.monotonic() - rewrite_started),
                status=exercise_name_rewrite_payload.get("status"),
                applied=exercise_name_rewrite_payload.get("applied"),
                rewrittenExerciseName=exercise_name_rewrite_payload.get("rewrittenExerciseName"),
            )

            exercise_motion_contract: dict[str, Any] | None = None
            if settings.exercise_motion_contract_enabled and vision_enabled:
                contract_started = time.monotonic()
                contract_ranker: LlamaCppVisionRanker | None = None
                if exercise_motion_contract_provider is not None:
                    try:
                        provider_payload = exercise_motion_contract_provider(exercise, settings)
                        if provider_payload is None:
                            exercise_motion_contract = {
                                "schemaVersion": 1,
                                "enabled": True,
                                "status": "skipped",
                                "source": "custom",
                                "exerciseName": exercise.name,
                                "reason": "provider_returned_none",
                            }
                        elif isinstance(provider_payload, str):
                            exercise_motion_contract = normalize_exercise_motion_contract_response(
                                provider_payload,
                                exercise=exercise,
                                source="custom",
                            )
                        else:
                            exercise_motion_contract = normalize_exercise_motion_contract(
                                provider_payload,
                                exercise=exercise,
                                source="custom",
                            )
                    except Exception as exc:
                        exercise_motion_contract = {
                            "schemaVersion": 1,
                            "enabled": True,
                            "status": "failed",
                            "source": "custom",
                            "exerciseName": exercise.name,
                            "error": truncate_text(str(exc), 240),
                        }
                elif settings.llama_cpp_base_url is not None or settings.exercise_motion_contract_cache_dir is not None:
                    contract_settings = exercise_contract_llama_cpp_settings(settings)
                    exercise_motion_contract = load_cached_exercise_motion_contract(
                        exercise,
                        settings,
                    )
                    if exercise_motion_contract is None:
                        seeded_contract = load_seed_exercise_motion_contract_from_candidates_json(
                            out_json,
                            exercise,
                        )
                        if seeded_contract is not None:
                            exercise_motion_contract = seeded_contract
                            cache_path = cache_exercise_motion_contract(
                                exercise,
                                settings,
                                exercise_motion_contract,
                            )
                            if cache_path is not None:
                                exercise_motion_contract["cachePath"] = str(cache_path)
                    if exercise_motion_contract is None and settings.llama_cpp_base_url is not None:
                        owns_contract_ranker = False
                        if (
                            isinstance(vision_ranker, LlamaCppVisionRanker)
                            and shared_ranker_matches_settings(vision_ranker, contract_settings)
                        ):
                            contract_ranker = vision_ranker
                        else:
                            contract_ranker = LlamaCppVisionRanker(contract_settings)
                            owns_contract_ranker = True
                        try:
                            try:
                                exercise_motion_contract = generate_exercise_motion_contract_with_ranker(
                                    exercise=exercise,
                                    settings=contract_settings,
                                    ranker=contract_ranker,
                                )
                            except CriticalVlmInteractionError as exc:
                                # The movement contract improves discovery, but it is not
                                # required to search for and visually validate a source.
                                # A text-only contract timeout must not abort the whole
                                # exercise before any source candidate is considered.
                                exercise_motion_contract = {
                                    "schemaVersion": 1,
                                    "enabled": True,
                                    "status": "failed",
                                    "source": "llama_cpp",
                                    "exerciseName": exercise.name,
                                    "error": truncate_text(str(exc), 240),
                                    "recoverable": bool(exc.recoverable),
                                }
                        finally:
                            if owns_contract_ranker:
                                contract_ranker.close(force_stop_server=True)
                        cache_path = cache_exercise_motion_contract(
                            exercise,
                            settings,
                            exercise_motion_contract,
                        )
                        if cache_path is not None:
                            exercise_motion_contract["cacheStatus"] = "generated"
                            exercise_motion_contract["cachePath"] = str(cache_path)
                else:
                    exercise_motion_contract = {
                        "schemaVersion": 1,
                        "enabled": True,
                        "status": "skipped",
                        "source": "none",
                        "exerciseName": exercise.name,
                        "reason": "no_llama_cpp_vision_ranker",
                    }
                exercise_motion_contract_elapsed_total += time.monotonic() - contract_started
                append_youtube_discovery_progress(
                    progress_path,
                    event="exercise_motion_contract_completed",
                    started_at=run_started,
                    exercise=exercise,
                    stageElapsedSeconds=round_elapsed(time.monotonic() - contract_started),
                    status=exercise_motion_contract.get("status") if isinstance(exercise_motion_contract, dict) else None,
                    source=exercise_motion_contract.get("source") if isinstance(exercise_motion_contract, dict) else None,
                    targetMotionProfile=(
                        exercise_motion_contract.get("targetMotionProfile")
                        if isinstance(exercise_motion_contract, dict)
                        else None
                    ),
                    aliasCount=(
                        len(exercise_motion_contract.get("youtubeQueryAliases") or [])
                        if isinstance(exercise_motion_contract, dict)
                        else None
                    ),
                    error=(
                        exercise_motion_contract.get("error")
                        if isinstance(exercise_motion_contract, dict)
                        else None
                    ),
                    reason=(
                        exercise_motion_contract.get("reason")
                        if isinstance(exercise_motion_contract, dict)
                        else None
                    ),
                )
                if isinstance(exercise_motion_contract, dict):
                    exercise_motion_contract["motionContext"] = exercise.motion_context
            review_motion_contract = exercise_motion_contract

            definition_review_reason = exercise_motion_action_definition_review_reason(
                review_motion_contract
            )
            if definition_review_reason is not None:
                exercise_payloads.append({
                    "exerciseId": exercise.exercise_id,
                    "exerciseName": exercise.name,
                    "sourceExerciseName": exercise.source_name,
                    "equipmentQualifiedExerciseName": exercise.equipment_qualified_name,
                    "motionContext": exercise.motion_context,
                    "exerciseNameRewrite": exercise_name_rewrite_payload,
                    "slug": exercise.slug,
                    "status": "needs_definition_review",
                    "reason": definition_review_reason,
                    "failureStage": "exercise_definition",
                    "queries": [],
                    "exerciseMotionContract": exercise_motion_contract,
                    "searchErrors": [],
                    "searchAttempts": [],
                    "candidates": [],
                    "debugCandidates": [],
                })
                append_youtube_discovery_progress(
                    progress_path,
                    event="exercise_definition_review_required",
                    started_at=run_started,
                    exercise=exercise,
                    reason=definition_review_reason,
                )
                continue

            signature_settings = {
                key: value for key, value in asdict(settings).items()
                if key.startswith(("llama_cpp_", "pose_prefilter_", "semantic_gate_", "vision_"))
                and not (key == "llama_cpp_ngram_draft" and value is None)
                and not any(word in key for word in ("workers", "candidates", "timeout", "parallel", "batch", "ctx", "server", "base_url"))
            }
            signature = hashlib.sha256(json.dumps({
                "version": 4,
                "contractVersion": EXERCISE_MOTION_CONTRACT_CACHE_VERSION,
                "prompt": build_exercise_motion_contract_prompt(exercise),
                "contract": {key: value for key, value in (review_motion_contract or {}).items()
                             if key not in {"cacheStatus", "cachePath", "generationElapsedSeconds"}},
                "settings": signature_settings,
            }, sort_keys=True, default=str).encode()).hexdigest()
            exercise_key = hashlib.sha256(exercise.exercise_id.encode()).hexdigest()[:16]
            # Checkpoint completed candidate judgments even when no turn limit is configured.
            review_budget = DiscoveryBudget(
                settings.discovery_candidate_budget, settings.discovery_time_budget_seconds,
                out_json.with_name(f"discovery_review_{exercise_key}.json"), signature,
                started_at=exercise_turn_started,
                yield_path=out_json.with_name("discovery_yield.request"),
            )
            review_budget.load()


            queries = (
                merge_youtube_queries([quote_youtube_search_term(exercise.name)], limit=1)
                if settings.single_exercise_name_query and exercise.name.strip()
                else build_youtube_queries_with_contract_aliases(exercise.name, exercise_motion_contract)
            )
            query_planning_payload: dict[str, Any] = {
                "enabled": query_planner is not None and not settings.single_exercise_name_query,
                "backend": None if settings.single_exercise_name_query else query_planner_backend,
                "status": (
                    "skipped_single_exercise_name_query"
                    if settings.single_exercise_name_query
                    else "skipped" if query_planner is None else "pending"
                ),
                "addedQueries": [],
            }
            if query_planner is not None and not settings.single_exercise_name_query:
                try:
                    if callable_accepts_keyword(query_planner, "motion_contract"):
                        planned_queries = query_planner(
                            exercise,
                            queries,
                            settings,
                            motion_contract=exercise_motion_contract,
                        )
                    else:
                        planned_queries = query_planner(exercise, queries, settings)
                    added_queries = [
                        query
                        for query in merge_youtube_queries(planned_queries, limit=settings.deepseek_max_queries)
                        if query.casefold() not in {existing.casefold() for existing in queries}
                        and planned_query_preserves_target_action(exercise.name, query)
                    ]
                    queries = merge_youtube_queries([*queries, *added_queries])
                    query_planning_payload.update(
                        {
                            "status": "completed",
                            "addedQueries": added_queries,
                        }
                    )
                except Exception as exc:
                    query_planning_payload.update(
                        {
                            "status": "failed",
                            "error": str(exc),
                        }
                    )
                finally:
                    if owns_query_planner and isinstance(query_planner, LlamaCppYouTubeQueryPlanner):
                        query_planner.close(force_stop_server=True)
            append_youtube_discovery_progress(
                progress_path,
                event="query_planning_completed",
                started_at=run_started,
                exercise=exercise,
                status=query_planning_payload.get("status"),
                queryCount=len(queries),
                addedQueryCount=len(query_planning_payload.get("addedQueries") or []),
                addedQueries=query_planning_payload.get("addedQueries") or [],
            )
            prefetched_queries, prefetched_candidates = prefetched_by_exercise_id.get(
                source_exercise.exercise_id,
                ([], {}),
            )
            # A checkpoint receipt belongs to a particular interval, even
            # when its outer candidate identity is just the video ID.
            for key, current in prefetched_candidates.items():
                prior_payload = review_budget.reviewed.get(key)
                if prior_payload is None:
                    continue
                if prior_payload.get("source_window_hint") != current.source_window_hint:
                    review_budget.reviewed.pop(key, None)
                    historical_payload = dict(current.vision_payload or {})
                    prior_scope_reviews = list(historical_payload.get("priorScopeReviews") or [])
                    prior_scope_reviews.append(
                        {
                            "sourceWindowHint": prior_payload.get("source_window_hint"),
                            "visionScore": prior_payload.get("vision_score"),
                            "status": prior_payload.get("status"),
                            "scoreReasons": list(prior_payload.get("score_reasons") or []),
                            "visionPayload": prior_payload.get("vision_payload"),
                        }
                    )
                    historical_payload["priorScopeReviews"] = prior_scope_reviews
                    prefetched_candidates[key] = replace_candidate(
                        current,
                        vision_payload=historical_payload,
                    )
                    continue
                try:
                    restored = YouTubeCandidate(**prior_payload)
                except (TypeError, ValueError):
                    continue
                prefetched_candidates[key] = replace_candidate(
                    current,
                    vision_score=restored.vision_score,
                    final_score=restored.final_score,
                    status=restored.status,
                    score_reasons=restored.score_reasons,
                    vision_payload=restored.vision_payload,
                )
            prefetched_query_keys = {query.casefold() for query in prefetched_queries}
            # Review existing candidates before adding more network searches.
            unreviewed_prefetch_available = any(
                not youtube_candidate_is_excluded(candidate, set(settings.excluded_candidate_keys))
                and candidate_is_duration_eligible_for_review(candidate, settings)
                and (review_budget is None or key not in review_budget.reviewed)
                for key, candidate in prefetched_candidates.items()
            )

            search_result = collect_youtube_search_candidates(
                queries=[] if unreviewed_prefetch_available else [query for query in queries if query.casefold() not in prefetched_query_keys],
                budget=review_budget,
                settings=settings,
                search_fn=effective_search_fn,
                existing_by_key=prefetched_candidates,
                allow_transient_search_errors=True,
            )
            raise_if_all_youtube_searches_failed(
                search_result,
                previously_successful_queries=prefetched_queries,
            )
            by_key = search_result.by_key
            search_errors = search_result.search_errors
            search_attempts = search_result.search_attempts
            search_elapsed_total += search_result.elapsed_seconds
            excluded_candidate_total += search_result.excluded_candidate_count
            append_youtube_discovery_progress(
                progress_path,
                event="search_completed",
                started_at=run_started,
                exercise=exercise,
                stageElapsedSeconds=round_elapsed(search_result.elapsed_seconds),
                queryCount=len(queries),
                totalCandidateCount=len(by_key),
                newCandidateCount=search_result.new_candidate_count,
                excludedCandidateCount=search_result.excluded_candidate_count,
                searchErrorCount=len(search_errors),
            )

            review_pool_started = time.monotonic()
            prepared_ranked = [
                prepare_candidate_for_review(
                    exercise,
                    candidate,
                    min_duration_seconds=settings.min_duration_seconds,
                    max_duration_seconds=settings.max_duration_seconds,
                )
                for candidate in by_key.values()
            ]
            ranked = rank_youtube_review_pool(exercise, prepared_ranked, settings)
            review_pool_elapsed_total += time.monotonic() - review_pool_started
            review_pool_ranked = ranked
            debug_candidates_by_key: dict[str, YouTubeCandidate] = {
                candidate.key(): candidate
                for candidate in prepared_ranked
            }
            append_youtube_discovery_progress(
                progress_path,
                event="review_pool_selected",
                started_at=run_started,
                exercise=exercise,
                stageElapsedSeconds=round_elapsed(time.monotonic() - review_pool_started),
                totalSearchCandidateCount=len(prepared_ranked),
                reviewCandidateCount=len(review_pool_ranked),
                skippedReviewCandidateCount=max(0, len(prepared_ranked) - len(review_pool_ranked)),
                durationEligibleCandidateCount=sum(
                    1 for candidate in prepared_ranked if candidate_is_duration_eligible_for_review(candidate, settings)
                ),
            )

            def log_review_batch(phase: str) -> Callable[[dict[str, Any]], None]:
                def _log(batch_payload: dict[str, Any]) -> None:
                    append_youtube_discovery_progress(
                        progress_path,
                        event="candidate_review_batch_completed",
                        started_at=run_started,
                        exercise=exercise,
                        phase=phase,
                        **batch_payload,
                    )

                return _log

            # Search and GPU review use different resources. Stop lookahead before
            # any foreground expansion, and never speculate with injected providers.
            with (_search_lookahead(out_json.parent.parent, exercise.exercise_id, settings)
                  if search_fn is None and not review_budget.exhausted else nullcontext()):
                review_result = run_youtube_candidate_review_batches(
                    exercise=exercise,
                    ranked=review_pool_ranked,
                    settings=settings,
                    debug_candidates_by_key=debug_candidates_by_key,
                    semantic_gate=semantic_gate,
                    pose_ranker=pose_ranker,
                    vision_ranker=vision_ranker,
                    exercise_motion_contract=review_motion_contract,
                    progress_callback=log_review_batch("initial"),
                    budget=review_budget,
                )
            ranked = review_result.ranked
            debug_candidates_by_key = review_result.debug_candidates_by_key
            by_key.update(debug_candidates_by_key)
            semantic_gate_elapsed_total += review_result.semantic_elapsed_seconds
            pose_elapsed_total += review_result.pose_elapsed_seconds
            vision_elapsed_total += review_result.vision_elapsed_seconds
            # Candidate evidence evaluates this target; it never rewrites its requirements.
            initial_suitable_count = youtube_suitable_candidate_count(ranked, settings)
            initial_review_hard_cap = youtube_candidate_review_hard_cap(settings)
            initial_review_hard_cap_exhausted = bool(
                review_result.review_batches
                and int(review_result.review_batches[-1].get("endIndexExclusive") or 0)
                >= min(len(review_pool_ranked), initial_review_hard_cap)
            )
            candidate_expansion_payload = build_youtube_candidate_expansion_payload(
                settings=settings,
                available_count=len(review_pool_ranked),
                initial_suitable_count=initial_suitable_count,
            )
            candidate_expansion_payload.update(
                {
                    "reviewedBatchCount": len(review_result.review_batches),
                    "reviewBatches": review_result.review_batches,
                    "initialReviewedCandidateCount": (
                        review_result.review_batches[-1]["reviewedCandidateCount"]
                        if review_result.review_batches
                        else len(ranked)
                    ),
                    "initialReviewHardCap": initial_review_hard_cap,
                    "initialReviewHardCapExhausted": initial_review_hard_cap_exhausted,
                }
            )
            current_review_settings = settings
            if (
                initial_suitable_count
                < settings.resolved_candidate_review_target_suitable_count()
                and (review_budget is None or not review_budget.exhausted)
                and youtube_candidate_review_can_expand(settings, len(review_pool_ranked))
            ):
                append_youtube_discovery_progress(
                    progress_path,
                    event="review_expansion_started",
                    started_at=run_started,
                    exercise=exercise,
                    reason="insufficient_suitable_candidates_after_initial_review",
                    initialSuitableCandidateCount=initial_suitable_count,
                    reviewCandidateCount=len(review_pool_ranked),
                )
                expanded_settings = expanded_youtube_candidate_review_settings(settings, len(review_pool_ranked))
                current_review_settings = expanded_settings
                expanded_result = run_youtube_candidate_review_batches(
                    exercise=exercise,
                    ranked=review_pool_ranked,
                    settings=expanded_settings,
                    debug_candidates_by_key=debug_candidates_by_key,
                    semantic_gate=semantic_gate,
                    pose_ranker=pose_ranker,
                    vision_ranker=vision_ranker,
                    exercise_motion_contract=review_motion_contract,
                    progress_callback=log_review_batch("expanded_review"),
                    budget=review_budget,
                )
                ranked = expanded_result.ranked
                debug_candidates_by_key = expanded_result.debug_candidates_by_key
                by_key.update(debug_candidates_by_key)
                semantic_gate_elapsed_total += expanded_result.semantic_elapsed_seconds
                pose_elapsed_total += expanded_result.pose_elapsed_seconds
                vision_elapsed_total += expanded_result.vision_elapsed_seconds
                candidate_expansion_payload.update(
                    {
                        "triggered": True,
                        "reason": "insufficient_suitable_candidates_after_initial_review",
                        "reviewExpansionTriggered": True,
                        "expandedSuitableCandidateCount": youtube_suitable_candidate_count(
                            ranked,
                            expanded_settings,
                        ),
                        "expandedReviewedBatchCount": len(expanded_result.review_batches),
                        "expandedReviewBatches": expanded_result.review_batches,
                        "expandedSemanticGateCandidatesPerExercise": (
                            expanded_settings.resolved_semantic_gate_candidates_per_exercise()
                            if expanded_settings.semantic_gate_enabled
                            else None
                        ),
                        "expandedSemanticGateMaxCandidatesPerExercise": (
                            expanded_settings.resolved_semantic_gate_max_candidates_per_exercise()
                            if expanded_settings.semantic_gate_enabled
                            else None
                        ),
                        "expandedSemanticGateTargetPassCount": (
                            expanded_settings.resolved_semantic_gate_target_pass_count()
                            if expanded_settings.semantic_gate_enabled
                            else None
                        ),
                        "expandedPosePrefilterCandidatesPerExercise": (
                            expanded_settings.resolved_pose_prefilter_candidates_per_exercise()
                            if expanded_settings.pose_prefilter_enabled
                            else None
                        ),
                        "expandedVisionCandidatesPerExercise": (
                            expanded_settings.vision_candidates_per_exercise
                            if expanded_settings.rank_with_vision
                            else None
                        ),
                    }
                )
            else:
                candidate_expansion_payload["expandedSuitableCandidateCount"] = initial_suitable_count

            expanded_results_per_query = expanded_youtube_search_results_per_query(settings)
            search_expansion_queries = build_youtube_search_expansion_queries(
                exercise.name,
                review_motion_contract,
                existing_queries=queries,
            )
            if (review_budget is None or not review_budget.exhausted) and youtube_candidate_search_should_expand(
                suitable_count=youtube_suitable_candidate_count(ranked, current_review_settings),
                settings=settings,
                expanded_results_per_query=expanded_results_per_query,
                search_expansion_queries=search_expansion_queries,
            ):
                search_expansion_results_per_query = min(
                    YOUTUBE_FAILURE_SEARCH_EXPANSION_MAX_RESULTS_PER_QUERY,
                    settings.results_per_query + max(1, settings.max_candidates),
                )
                search_expansion_query_list = merge_youtube_queries(
                    [*queries[:1], *search_expansion_queries],
                    limit=1,
                )
                search_expanded_settings = dataclass_replace(
                    settings,
                    results_per_query=search_expansion_results_per_query,
                )
                pre_expansion_candidate_keys = set(by_key)
                expanded_search_result = collect_youtube_search_candidates(
                    queries=search_expansion_query_list,
                    settings=search_expanded_settings,
                    budget=review_budget,
                    search_fn=effective_search_fn,
                    existing_by_key=by_key,
                    phase="expanded_after_no_suitable_candidate",
                    allow_transient_search_errors=True,
                )
                by_key = expanded_search_result.by_key
                search_errors.extend(expanded_search_result.search_errors)
                search_attempts.extend(expanded_search_result.search_attempts)
                search_elapsed_total += expanded_search_result.elapsed_seconds
                excluded_candidate_total += expanded_search_result.excluded_candidate_count
                append_youtube_discovery_progress(
                    progress_path,
                    event="search_expansion_completed",
                    started_at=run_started,
                    exercise=exercise,
                    stageElapsedSeconds=round_elapsed(expanded_search_result.elapsed_seconds),
                    queryCount=len(search_expansion_query_list),
                    totalCandidateCount=len(by_key),
                    newCandidateCount=expanded_search_result.new_candidate_count,
                    excludedCandidateCount=expanded_search_result.excluded_candidate_count,
                )

                if expanded_search_result.new_candidate_count > 0:
                    review_pool_started = time.monotonic()
                    prepared_ranked = [
                        prepare_candidate_for_review(
                            exercise,
                            candidate,
                            min_duration_seconds=settings.min_duration_seconds,
                            max_duration_seconds=settings.max_duration_seconds,
                        )
                        for key, candidate in by_key.items()
                        if key not in pre_expansion_candidate_keys
                    ]
                    ranked = rank_youtube_review_pool(exercise, prepared_ranked, search_expanded_settings)
                    review_pool_elapsed_total += time.monotonic() - review_pool_started
                    review_pool_ranked = ranked
                    debug_candidates_by_key = {
                        candidate.key(): candidate
                        for candidate in prepared_ranked
                    }
                    append_youtube_discovery_progress(
                        progress_path,
                        event="review_pool_selected",
                        started_at=run_started,
                        exercise=exercise,
                        phase="expanded_search",
                        stageElapsedSeconds=round_elapsed(time.monotonic() - review_pool_started),
                        totalSearchCandidateCount=len(prepared_ranked),
                        reviewCandidateCount=len(review_pool_ranked),
                        skippedReviewCandidateCount=max(0, len(prepared_ranked) - len(review_pool_ranked)),
                        durationEligibleCandidateCount=sum(
                            1
                            for candidate in prepared_ranked
                            if candidate_is_duration_eligible_for_review(candidate, search_expanded_settings)
                        ),
                    )
                    search_review_settings = expanded_youtube_candidate_review_settings(
                        search_expanded_settings,
                        len(review_pool_ranked),
                    )
                    search_review_result = run_youtube_candidate_review_batches(
                        exercise=exercise,
                        ranked=review_pool_ranked,
                        settings=search_review_settings,
                        debug_candidates_by_key=debug_candidates_by_key,
                        semantic_gate=semantic_gate,
                        pose_ranker=pose_ranker,
                        vision_ranker=vision_ranker,
                        exercise_motion_contract=review_motion_contract,
                        progress_callback=log_review_batch("expanded_search"),
                        budget=review_budget,
                    )
                    ranked = search_review_result.ranked
                    debug_candidates_by_key = search_review_result.debug_candidates_by_key
                    semantic_gate_elapsed_total += search_review_result.semantic_elapsed_seconds
                    pose_elapsed_total += search_review_result.pose_elapsed_seconds
                    vision_elapsed_total += search_review_result.vision_elapsed_seconds
                    search_expanded_suitable_count = youtube_suitable_candidate_count(
                        ranked,
                        search_review_settings,
                    )
                    candidate_expansion_payload.update(
                        {
                            "triggered": True,
                            "reason": candidate_expansion_payload.get("reason")
                            or "insufficient_suitable_candidates_after_initial_review",
                            "searchExpansionTriggered": True,
                            "searchExpansionReason": "insufficient_suitable_candidates_after_expanded_review",
                            "searchExpansionInitialResultsPerQuery": settings.results_per_query,
                            "searchExpansionResultsPerQuery": search_expansion_results_per_query,
                            "searchExpansionQueryCount": len(search_expansion_query_list),
                            "searchExpansionAddedQueries": search_expansion_queries,
                            "searchExpansionNewCandidateCount": expanded_search_result.new_candidate_count,
                            "searchExpandedAvailableReviewCandidates": len(review_pool_ranked),
                            "searchExpandedSuitableCandidateCount": search_expanded_suitable_count,
                            "searchExpandedReviewedBatchCount": len(search_review_result.review_batches),
                            "searchExpandedReviewBatches": search_review_result.review_batches,
                            "searchExpandedSemanticGateCandidatesPerExercise": (
                                search_review_settings.resolved_semantic_gate_candidates_per_exercise()
                                if search_review_settings.semantic_gate_enabled
                                else None
                            ),
                            "searchExpandedSemanticGateMaxCandidatesPerExercise": (
                                search_review_settings.resolved_semantic_gate_max_candidates_per_exercise()
                                if search_review_settings.semantic_gate_enabled
                                else None
                            ),
                            "searchExpandedSemanticGateTargetPassCount": (
                                search_review_settings.resolved_semantic_gate_target_pass_count()
                                if search_review_settings.semantic_gate_enabled
                                else None
                            ),
                            "searchExpandedPosePrefilterCandidatesPerExercise": (
                                search_review_settings.resolved_pose_prefilter_candidates_per_exercise()
                                if search_review_settings.pose_prefilter_enabled
                                else None
                            ),
                            "searchExpandedVisionCandidatesPerExercise": (
                                search_review_settings.vision_candidates_per_exercise
                                if search_review_settings.rank_with_vision
                                else None
                            ),
                        }
                    )
                else:
                    candidate_expansion_payload.update(
                        {
                            "triggered": True,
                            "reason": candidate_expansion_payload.get("reason")
                            or "insufficient_suitable_candidates_after_initial_review",
                            "searchExpansionTriggered": True,
                            "searchExpansionReason": "insufficient_suitable_candidates_after_expanded_review",
                            "searchExpansionInitialResultsPerQuery": settings.results_per_query,
                            "searchExpansionResultsPerQuery": search_expansion_results_per_query,
                            "searchExpansionQueryCount": len(search_expansion_query_list),
                            "searchExpansionAddedQueries": search_expansion_queries,
                            "searchExpansionNewCandidateCount": 0,
                            "searchExpandedAvailableReviewCandidates": len(review_pool_ranked),
                            "searchExpandedSuitableCandidateCount": youtube_suitable_candidate_count(
                                ranked,
                                current_review_settings,
                            ),
                        }
                    )

            if review_budget is not None:
                candidate_expansion_payload["discoveryTurn"] = {
                    "reviewedThisTurn": review_budget.consumed,
                    "reviewedTotal": len(review_budget.reviewed),
                    "budgetExhausted": review_budget.exhausted,
                    "stopReason": review_budget.stop_reason,
                    "candidateBudget": review_budget.candidate_limit,
                    "timeBudgetSeconds": review_budget.seconds_limit,
                    "remainingTimeSeconds": review_budget.remaining_seconds(ignore_scheduler_yield=True),
                }
            final_suitable_count = youtube_suitable_candidate_count(
                ranked,
                current_review_settings,
            )
            candidate_expansion_payload["finalFirstAttemptReadyCandidateCount"] = final_suitable_count
            if final_suitable_count < settings.resolved_candidate_review_target_suitable_count():
                reviewed_candidates = list(debug_candidates_by_key.values())
                semantic_pass_count = sum(
                    1 for candidate in reviewed_candidates if candidate_semantic_gate_passed(candidate)
                )
                pose_reviewed_candidates = [
                    candidate
                    for candidate in reviewed_candidates
                    if isinstance(candidate.vision_payload, dict)
                    and isinstance(candidate.vision_payload.get("posePrefilter"), dict)
                ]
                pose_pass_count = sum(
                    1
                    for candidate in pose_reviewed_candidates
                    if bool(candidate.vision_payload["posePrefilter"].get("passed"))
                )
                if final_suitable_count > 0:
                    terminal_reason = "insufficient_reconstruction_ready_sources"
                elif review_budget is not None and review_budget.stop_reason is not None:
                    terminal_reason = "discovery_" + review_budget.stop_reason
                elif settings.semantic_gate_enabled and semantic_pass_count <= 0:
                    terminal_reason = "semantic_candidates_exhausted"
                elif settings.pose_prefilter_enabled and pose_reviewed_candidates and pose_pass_count <= 0:
                    terminal_reason = "source_pool_exhausted_after_pose_rejection"
                else:
                    terminal_reason = "source_pool_exhausted_after_source_review"
                candidate_expansion_payload["terminalReason"] = terminal_reason
                candidate_expansion_payload["noNewWork"] = bool(
                    candidate_expansion_payload.get("searchExpansionTriggered")
                    and int(candidate_expansion_payload.get("searchExpansionNewCandidateCount") or 0) <= 0
                )

            ranked = ranked[: settings.max_candidates]
            debug_ranked = sorted(
                debug_candidates_by_key.values(),
                key=lambda item: (
                    candidate_has_debug_review_payload(item),
                    item.status == "recommended",
                    item.status == "candidate",
                    item.vision_score is not None,
                    semantic_gate_ranking_score(item, settings),
                    item.final_score,
                    semantic_gate_score(item),
                    semantic_gate_duration_preference_score(item, settings),
                    semantic_gate_duration_sort_value(item),
                ),
                reverse=True,
            )
            debug_limit = len(debug_ranked)

            exercise_payloads.append(
                {
                    "exerciseId": exercise.exercise_id,
                    "exerciseName": exercise.name,
                    "sourceExerciseName": exercise.source_name,
                    "equipmentQualifiedExerciseName": exercise.equipment_qualified_name,
                    "motionContext": exercise.motion_context,
                    "exerciseNameRewrite": exercise_name_rewrite_payload,
                    "slug": exercise.slug,
                    "queries": queries,
                    "queryPlanning": query_planning_payload,
                    "exerciseMotionContract": exercise_motion_contract,
                    "searchErrors": search_errors,
                    "searchAttempts": search_attempts,
                    "candidateExpansion": candidate_expansion_payload,
                    "candidates": [candidate.to_manifest_dict() for candidate in ranked],
                    "debugCandidates": [
                        candidate.to_manifest_dict()
                        for candidate in debug_ranked[:debug_limit]
                    ],
                }
            )
            append_youtube_discovery_progress(
                progress_path,
                event="exercise_completed",
                started_at=run_started,
                exercise=exercise,
                selectedCandidateCount=len(ranked[: settings.max_candidates]),
                suitableCandidateCount=final_suitable_count,
                candidateExpansionTriggered=bool(candidate_expansion_payload.get("triggered")),
            )
    finally:
        if owns_query_planner and isinstance(query_planner, (DeepSeekYouTubeQueryPlanner, LlamaCppYouTubeQueryPlanner)):
            if isinstance(query_planner, LlamaCppYouTubeQueryPlanner):
                query_planner.close(force_stop_server=True)
            else:
                query_planner.close()
        if owns_semantic_gate and semantic_gate_ranker is not None:
            semantic_gate_ranker.close(force_stop_server=True)
        if owns_vision_ranker and isinstance(vision_ranker, LlamaCppVisionRanker):
            vision_ranker.close(force_stop_server=True)

    write_started = time.monotonic()
    timing_payload = {
        "searchElapsedSeconds": round_elapsed(search_elapsed_total),
        "reviewPoolPreparationElapsedSeconds": round_elapsed(review_pool_elapsed_total),
        "semanticGateElapsedSeconds": round_elapsed(semantic_gate_elapsed_total),
        "posePrefilterElapsedSeconds": round_elapsed(pose_elapsed_total),
        "visionScoringElapsedSeconds": round_elapsed(vision_elapsed_total),
        "exerciseNameRewriteElapsedSeconds": round_elapsed(exercise_name_rewrite_elapsed_total),
        "exerciseMotionContractElapsedSeconds": round_elapsed(exercise_motion_contract_elapsed_total),
    }
    timing_payload["visionPreparationElapsedSeconds"] = round_elapsed(
        sum_candidate_vision_payload_number(exercise_payloads, "previewPreparationElapsedSeconds")
    )
    manifest = {
        "sourcePlanPath": str(workout_plan_json),
        "generatedAt": datetime.now(timezone.utc).isoformat(),
            "ranking": {
            "maxCandidates": settings.max_candidates,
            "excludedCandidateCount": excluded_candidate_total,
            "excludedCandidateKeyCount": len(settings.excluded_candidate_keys),
            "candidateReviewBatchSize": settings.resolved_candidate_review_batch_size(),
            "candidateReviewTargetSuitableCount": settings.resolved_candidate_review_target_suitable_count(),
            "discoveryProgressJsonlPath": str(progress_path),
            "queryPlanningEnabled": settings.use_llama_cpp_query_planner or settings.use_deepseek_query_planner,
            "queryPlannerBackend": query_planner_backend,
            "youtubePreviewCacheDir": (
                str(settings.youtube_preview_cache_dir)
                if settings.youtube_preview_cache_dir is not None
                else None
            ),
            "visionEnabled": vision_enabled,
            "visionBackend": vision_backend_name(settings) if vision_enabled else None,
            "visionCandidatesPerExercise": settings.vision_candidates_per_exercise if vision_enabled else None,
            "exerciseMotionContractEnabled": settings.exercise_motion_contract_enabled and vision_enabled,
            "exerciseMotionContractBackend": exercise_motion_contract_backend,
            "semanticGateEnabled": settings.semantic_gate_enabled,
            "semanticGateBackend": "llama-cpp" if settings.semantic_gate_enabled else None,
            "semanticGateModel": (
                text_llama_cpp_settings(settings).llama_cpp_model
                if settings.semantic_gate_enabled
                else None
            ),
            "semanticGateCandidatesPerExercise": (
                settings.resolved_semantic_gate_candidates_per_exercise()
                if settings.semantic_gate_enabled
                else None
            ),
            "semanticGateMaxCandidatesPerExercise": (
                settings.resolved_semantic_gate_max_candidates_per_exercise()
                if settings.semantic_gate_enabled
                else None
            ),
            "semanticGateTargetPassCount": (
                settings.resolved_semantic_gate_target_pass_count()
                if settings.semantic_gate_enabled
                else None
            ),
            "semanticGateMinScore": settings.semantic_gate_min_score if settings.semantic_gate_enabled else None,
            "posePrefilterEnabled": settings.pose_prefilter_enabled,
            "posePrefilterBackend": "yolo-pose" if settings.pose_prefilter_enabled else None,
            "posePrefilterModel": settings.pose_prefilter_model if settings.pose_prefilter_enabled else None,
            "posePrefilterScanStrategy": (
                settings.pose_prefilter_scan_strategy
                if settings.pose_prefilter_enabled
                else None
            ),
            "posePrefilterSampleFps": (
                settings.pose_prefilter_sample_fps
                if settings.pose_prefilter_enabled
                else None
            ),
            "posePrefilterMaxSeconds": (
                settings.pose_prefilter_max_seconds
                if settings.pose_prefilter_enabled
                else None
            ),
            "posePrefilterDevice": (
                settings.pose_prefilter_device
                if settings.pose_prefilter_enabled
                else None
            ),
            "posePrefilterBatchSize": (
                settings.pose_prefilter_batch_size
                if settings.pose_prefilter_enabled
                else None
            ),
            "posePrefilterCandidatesPerExercise": (
                settings.resolved_pose_prefilter_candidates_per_exercise()
                if settings.pose_prefilter_enabled
                else None
            ),
            "equipmentJsonPath": str(equipment_json) if equipment_json is not None else None,
            "timing": timing_payload,
        },
        "exercises": exercise_payloads,
    }
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    manifest["ranking"]["timing"]["writeManifestElapsedSeconds"] = round_elapsed(time.monotonic() - write_started)
    manifest["ranking"]["timing"]["totalElapsedSeconds"] = round_elapsed(time.monotonic() - run_started)
    decisions_path = out_json.with_name("candidate_decisions.jsonl")
    write_candidate_decisions_jsonl(decisions_path, manifest)
    manifest["ranking"]["candidateDecisionsJsonlPath"] = str(decisions_path)
    manifest["ranking"]["sourceRejectionReviewPolicyVersion"] = 1
    manifest["ranking"]["staticHoldReviewPolicyVersion"] = 1
    manifest["ranking"]["singleDumbbellNamingPolicyVersion"] = 4
    manifest["ranking"]["poseCameraReviewPolicyVersion"] = POSE_CAMERA_POLICY_VERSION
    out_json.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    append_youtube_discovery_progress(
        progress_path,
        event="manifest_written",
        started_at=run_started,
        outJson=str(out_json),
        candidateDecisionsJsonlPath=str(decisions_path),
        totalElapsedSeconds=manifest["ranking"]["timing"]["totalElapsedSeconds"],
    )
    return manifest


def candidate_needs_contradiction_review(candidate: YouTubeCandidate) -> bool:
    payload = candidate.vision_payload
    if not isinstance(payload, dict) or payload.get("sourceRejectionReviewPolicyVersion") == 1:
        return False
    start = coerce_float(payload.get("bestChunkStartSeconds")) or 0.0
    end = coerce_float(payload.get("bestChunkEndSeconds")) or float(candidate.duration_seconds or 0)
    evidence = source_review_pose_motion_evidence(candidate, start_seconds=start, end_seconds=end)
    return source_review_needs_contradiction_check(payload, evidence)


def pose_prefilter_review_incomplete(payload: Any) -> bool:
    """Operational failures are not completed observations of source quality."""
    return isinstance(payload, dict) and bool(
        payload.get("error") or payload.get("reviewStatus") == "incomplete"
        or payload.get("failureReason") in {"pose_prefilter_failed", "youtube_rate_limited"})


def candidate_has_debug_review_payload(
    candidate: YouTubeCandidate, *, exercise: ExerciseEntry | None = None
) -> bool:
    payload = candidate.vision_payload if isinstance(candidate.vision_payload, dict) else {}
    if (exercise is not None and single_dumbbell_naming_requirement(exercise.name, exercise.motion_context)
            and payload.get("singleDumbbellNamingPolicyVersion") != _single_dumbbell_policy(exercise)):
        return False
    if pose_prefilter_review_incomplete(payload.get("posePrefilter")):
        return False
    pose_payload = payload.get("posePrefilter")
    if (
        candidate.status == "rejected"
        and isinstance(pose_payload, dict)
        and "multiple_people" in pose_prefilter_blocking_issues(pose_payload)
        and pose_payload.get("personCountPolicyVersion") != POSE_PERSON_COUNT_POLICY_VERSION
    ):
        return False
    if missing_window_person_evidence(pose_payload):
        return False
    if candidate.status != "recommended" and pose_camera_review_is_stale(payload.get("posePrefilter")):
        return False
    contract = payload.get("exerciseMotionContract") or {}
    if (
        isinstance(contract, dict)
        and contract.get("completionMode") == "stable_hold"
        and payload.get("staticHoldReviewPolicyVersion") != 1
        and candidate.status != "recommended"
    ):
        return False
    if vision_payload_has_legacy_boundary_override(payload) or candidate_needs_contradiction_review(candidate):
        return False
    return (
        "semanticGate" in payload
        or "posePrefilter" in payload
        or candidate.vision_score is not None
    )


def candidate_review_is_complete_for_settings(
    candidate: YouTubeCandidate,
    settings: YouTubeRankingSettings,
    *,
    exercise: ExerciseEntry | None = None,
) -> bool:
    if not candidate_has_debug_review_payload(candidate, exercise=exercise):
        return False
    if not settings.rank_with_vision:
        return True
    if "vision_review_failed" in candidate.score_reasons:
        return False
    return candidate.vision_score is not None or not candidate_is_eligible_for_vision_review(
        candidate,
        settings,
    )


def write_candidate_decisions_jsonl(path: Path, manifest: dict[str, Any]) -> None:
    rows: list[str] = []
    for exercise in manifest.get("exercises", []):
        if not isinstance(exercise, dict):
            continue
        final_candidates = exercise.get("candidates")
        final_candidate_keys = (
            {
                manifest_candidate_debug_key(candidate)
                for candidate in final_candidates
                if isinstance(candidate, dict)
            }
            if isinstance(final_candidates, list)
            else set()
        )
        candidates = exercise.get("debugCandidates")
        if not isinstance(candidates, list):
            candidates = exercise.get("candidates")
        if not isinstance(candidates, list):
            continue
        candidate_expansion = exercise.get("candidateExpansion")
        candidate_expansion_triggered = (
            bool(candidate_expansion.get("triggered"))
            if isinstance(candidate_expansion, dict)
            else False
        )
        search_expansion_triggered = (
            bool(candidate_expansion.get("searchExpansionTriggered"))
            if isinstance(candidate_expansion, dict)
            else False
        )
        for rank, candidate in enumerate(candidates, start=1):
            if not isinstance(candidate, dict):
                continue
            payload = candidate.get("visionPayload") if isinstance(candidate.get("visionPayload"), dict) else {}
            semantic_payload = payload.get("semanticGate") if isinstance(payload, dict) else None
            pose_payload = payload.get("posePrefilter") if isinstance(payload, dict) else None
            semantic_reviewed = isinstance(semantic_payload, dict)
            pose_reviewed = isinstance(pose_payload, dict)
            rows.append(
                json.dumps(
                    {
                        "exerciseId": exercise.get("exerciseId"),
                        "exerciseName": exercise.get("exerciseName"),
                        "sourceExerciseName": exercise.get("sourceExerciseName"),
                        "equipmentQualifiedExerciseName": exercise.get("equipmentQualifiedExerciseName"),
                        "exerciseNameRewrite": exercise.get("exerciseNameRewrite"),
                        "exerciseSlug": exercise.get("slug"),
                        "debugRank": rank,
                        "videoId": candidate.get("videoId"),
                        "url": candidate.get("url"),
                        "title": candidate.get("title"),
                        "channel": candidate.get("channel"),
                        "durationSeconds": candidate.get("durationSeconds"),
                        "candidateExpansionTriggered": candidate_expansion_triggered,
                        "searchExpansionTriggered": search_expansion_triggered,
                        "survivedCandidateList": (
                            manifest_candidate_debug_key(candidate) in final_candidate_keys
                        ),
                        "semanticReviewed": semantic_reviewed,
                        "semanticScore": (
                            semantic_payload.get("score")
                            if semantic_reviewed
                            else None
                        ),
                        "semanticRankingScore": (
                            semantic_payload.get("rankingScore")
                            if semantic_reviewed
                            else None
                        ),
                        "semanticDurationPreferenceScore": (
                            semantic_payload.get("durationPreferenceScore")
                            if semantic_reviewed
                            else None
                        ),
                        "semanticPassed": (
                            semantic_payload.get("passed")
                            if semantic_reviewed
                            else None
                        ),
                        "semanticUnresolved": (
                            semantic_payload.get("unresolved")
                            if semantic_reviewed
                            else None
                        ),
                        "semanticSoftFallbackForPose": (
                            semantic_payload.get("softFallbackForPose")
                            if semantic_reviewed
                            else None
                        ),
                        "semanticWrongExercise": (
                            semantic_payload.get("wrongExercise")
                            if semantic_reviewed
                            else None
                        ),
                        "semanticWrongEquipment": (
                            semantic_payload.get("wrongEquipment")
                            if semantic_reviewed
                            else None
                        ),
                        "poseReviewed": pose_reviewed,
                        "poseScore": (
                            pose_payload.get("score")
                            if pose_reviewed
                            else None
                        ),
                        "posePassed": (
                            pose_payload.get("passed")
                            if pose_reviewed
                            else None
                        ),
                        "poseBlockingIssues": (
                            pose_payload.get("blockingIssues")
                            if pose_reviewed
                            else None
                        ),
                        "poseQualityIssues": (
                            pose_payload.get("qualityIssues")
                            if pose_reviewed
                            else None
                        ),
                        "visionScore": candidate.get("visionScore"),
                        "finalScore": candidate.get("finalScore"),
                        "status": candidate.get("status"),
                        "scoreReasons": candidate.get("scoreReasons"),
                        "visionPayload": payload,
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                )
            )
    path.write_text("\n".join(rows) + ("\n" if rows else ""), encoding="utf-8")


def manifest_candidate_debug_key(candidate: dict[str, Any]) -> str:
    video_id = str(candidate.get("videoId") or "").strip()
    if video_id:
        return f"video:{video_id}"
    url = str(candidate.get("url") or "").strip()
    if url:
        return f"url:{url}"
    return ""


def search_youtube_with_empty_retries(
    query: str,
    *,
    settings: YouTubeRankingSettings,
    search_fn: SearchFn,
    budget: DiscoveryBudget | None = None,
) -> tuple[list[YouTubeCandidate], int]:
    max_attempts = max(1, settings.youtube_search_empty_retries + 1)
    last_results: list[YouTubeCandidate] = []
    for attempt in range(1, max_attempts + 1):
        if budget is not None and budget.exhausted:
            return last_results, attempt - 1
        last_results = search_fn(query, settings.results_per_query)
        if last_results or attempt >= max_attempts:
            return last_results, attempt
        time.sleep(min(0.25 * attempt, 1.0))
    return last_results, max_attempts


class LlamaCppSemanticGate:
    def __init__(
        self,
        settings: YouTubeRankingSettings,
        *,
        shared_ranker: LlamaCppVisionRanker | None = None,
    ) -> None:
        self.settings = text_llama_cpp_settings(settings)
        self._shared_ranker = shared_ranker if shared_ranker_matches_settings(shared_ranker, self.settings) else None
        self._owned_ranker: LlamaCppVisionRanker | None = None
        self._ranker_lock = threading.Lock()

    @property
    def _ranker(self) -> LlamaCppVisionRanker:
        ranker = self._shared_ranker or self._owned_ranker
        if ranker is None and self._shared_ranker is None:
            with self._ranker_lock:
                if self._owned_ranker is None:
                    self._owned_ranker = LlamaCppVisionRanker(self.settings)
            ranker = self._owned_ranker
        if ranker is None:
            raise RuntimeError("llama.cpp semantic gate is not initialized.")
        return ranker

    def __call__(
        self,
        exercise: ExerciseEntry,
        candidate: YouTubeCandidate,
        settings: YouTubeRankingSettings,
    ) -> SemanticGateResult:
        from exercise_motion_pkg.segment_detection import extract_json_object

        prompt = build_candidate_semantic_gate_prompt(exercise, candidate)
        raw = self._ranker.client.caption_images(
            frame_paths=[],
            prompt=prompt,
            max_tokens=capped_llama_cpp_text_tokens(self.settings, cap=SEMANTIC_GATE_LLAMA_MAX_TOKENS),
            request_timeout_seconds=self.settings.llama_cpp_request_timeout_seconds,
            disable_reasoning=True,
        )
        payload = extract_json_object(raw)
        if not isinstance(payload, dict):
            raise RuntimeError("llama.cpp semantic gate returned no JSON object.")
        score = coerce_float(payload.get("score"))
        if score is None:
            score = coerce_float(payload.get("targetExerciseMatch"))
        if score is None:
            score = 0.0
        wrong_exercise = bool(payload.get("wrongExercise"))
        passed = score >= settings.semantic_gate_min_score and not wrong_exercise
        reasons = ["semantic_text_match" if passed else "semantic_text_mismatch"]
        if wrong_exercise:
            reasons.append("semantic_wrong_exercise")
        if bool(payload.get("wrongEquipment")):
            reasons.append("semantic_wrong_equipment")
        return clamp_score(score), reasons, {
            "enabled": True,
            "backend": "llama-cpp",
            "model": self.settings.llama_cpp_model,
            "passed": passed,
            "score": clamp_score(score),
            "wrongExercise": wrong_exercise,
            "wrongEquipment": bool(payload.get("wrongEquipment")),
            "unrequestedVariantTerms": semantic_payload_unrequested_variant_terms(payload),
            "matchedExercise": truncate_text(str(payload.get("matchedExercise") or ""), 120),
            "reason": truncate_text(str(payload.get("reason") or ""), 240),
        }

    def close(self, *, force_stop_server: bool = False) -> None:
        if self._owned_ranker is not None:
            self._owned_ranker.close(force_stop_server=force_stop_server)
            self._owned_ranker = None


def rank_candidates_with_vision_ranker(
    *,
    exercise: ExerciseEntry,
    ranked: list[YouTubeCandidate],
    settings: YouTubeRankingSettings,
    vision_ranker: VisionRankerFn,
) -> list[YouTubeCandidate]:
    reranked: list[YouTubeCandidate] = []
    vision_limit = max(0, settings.vision_candidates_per_exercise)
    for index, candidate in enumerate(ranked):
        if index < vision_limit:
            vision_score, vision_reasons, vision_payload = normalize_vision_result(
                vision_ranker(exercise, candidate, settings)
            )
            reviewed = apply_vision_score(candidate, vision_score, vision_reasons, vision_payload, settings=settings)
            reranked.append(reviewed)
            if candidate_passes_vision_hard_gates(reviewed, settings):
                reranked.extend(ranked[index + 1 :])
                break
        else:
            reranked.append(candidate)
    return reranked


def rank_candidates_with_prepared_vision_reviews(
    *,
    exercise: ExerciseEntry,
    ranked: list[YouTubeCandidate],
    settings: YouTubeRankingSettings,
    vision_ranker: Any,
    exercise_motion_contract: dict[str, Any] | None = None,
    recoverable_failures: list[CriticalVlmInteractionError] | None = None,
) -> list[YouTubeCandidate]:
    vision_limit = max(0, settings.vision_candidates_per_exercise)
    reranked: list[YouTubeCandidate] = []
    critical_failures: list[CriticalVlmInteractionError] = []
    if settings.vision_llm_workers > 1:
        index = 0
        passing_candidate_count = 0
        # The suitable-result target controls when to stop scheduling new work;
        # it must not reduce candidate-level concurrency.  In the common
        # first-pass target=1 case that coupling left five of six llama.cpp
        # slots idle and serialized every rejected candidate.
        parallel_batch_size = max(1, settings.vision_llm_workers)
        while index < len(ranked):
            if index >= vision_limit:
                reranked.extend(ranked[index:])
                break
            batch_end = min(len(ranked), vision_limit, index + parallel_batch_size)
            prepared_by_key = prepare_vision_reviews_parallel(
                exercise=exercise,
                candidates=ranked[index:batch_end],
                settings=settings,
                exercise_motion_contract=exercise_motion_contract,
            )
            try:
                vision_results_by_key = score_prepared_vision_reviews_parallel(
                    prepared_reviews=list(prepared_by_key.values()),
                    settings=settings,
                    vision_ranker=vision_ranker,
                )
                critical_failures.extend(
                    error for _, error in getattr(vision_results_by_key, "critical_failures", [])
                )
                nonrecoverable = next((error for error in critical_failures if not error.recoverable), None)
                if nonrecoverable is not None:
                    raise nonrecoverable
            except CriticalVlmInteractionError as exc:
                if not exc.recoverable:
                    raise
                critical_failures.append(exc)
                vision_results_by_key = {}
            try:
                passing_candidates_in_wave = 0
                while index < batch_end:
                    candidate = ranked[index]
                    vision_result = vision_results_by_key.get(candidate.key())
                    if candidate.key() not in prepared_by_key:
                        reviewed = apply_vision_score(
                            candidate,
                            0.0,
                            ["vision_review_failed"],
                            settings=settings,
                            exercise_motion_contract=exercise_motion_contract,
                        )
                    elif vision_result is None:
                        # The wave already reached its suitable-source target and
                        # cooperatively stopped this candidate. Preserve it as
                        # unreviewed so a deeper retry may still use it.
                        reviewed = candidate
                    else:
                        vision_score, vision_reasons, vision_payload = normalize_vision_result(vision_result)
                        reviewed = apply_vision_score(
                            candidate,
                            vision_score,
                            vision_reasons,
                            vision_payload,
                            settings=settings,
                            exercise_motion_contract=exercise_motion_contract,
                        )
                    reranked.append(reviewed)
                    index += 1
                    if candidate_passes_vision_hard_gates(reviewed, settings):
                        passing_candidates_in_wave += 1
                passing_candidate_count += passing_candidates_in_wave
                if passing_candidate_count >= settings.resolved_candidate_review_target_suitable_count():
                    reranked.extend(ranked[index:])
                    return reranked
            finally:
                for prepared in prepared_by_key.values():
                    prepared.close()
        if critical_failures:
            if recoverable_failures is None:
                raise critical_failures[0]
            recoverable_failures.extend(critical_failures)
        return reranked

    index = 0
    batch_size = max(1, settings.vision_download_workers)
    while index < len(ranked):
        if index >= vision_limit:
            reranked.extend(ranked[index:])
            break
        batch_end = min(len(ranked), vision_limit, index + batch_size)
        prepared_by_key = prepare_vision_reviews_parallel(
            exercise=exercise,
            candidates=ranked[index:batch_end],
            settings=settings,
            exercise_motion_contract=exercise_motion_contract,
        )
        try:
            while index < batch_end:
                candidate = ranked[index]
                prepared = prepared_by_key.get(candidate.key())
                if prepared is None:
                    reviewed = apply_vision_score(
                        candidate,
                        0.0,
                        ["vision_review_failed"],
                        settings=settings,
                        exercise_motion_contract=exercise_motion_contract,
                    )
                else:
                    try:
                        vision_score, vision_reasons, vision_payload = normalize_vision_result(
                            vision_ranker.rank_prepared(prepared, settings)
                        )
                        reviewed = apply_vision_score(
                            candidate,
                            vision_score,
                            vision_reasons,
                            vision_payload,
                            settings=settings,
                            exercise_motion_contract=exercise_motion_contract,
                        )
                    except CriticalVlmInteractionError as exc:
                        if not exc.recoverable:
                            raise
                        critical_failures.append(exc)
                        reviewed = candidate
                reranked.append(reviewed)
                if candidate_passes_vision_hard_gates(reviewed, settings):
                    reranked.extend(ranked[index + 1 :])
                    return reranked
                index += 1
        finally:
            for prepared in prepared_by_key.values():
                prepared.close()
    if critical_failures:
        if recoverable_failures is None:
            raise critical_failures[0]
        recoverable_failures.extend(critical_failures)
    return reranked


class PreparedVisionReviewResults(dict[str, VisionRankResult]):
    def __init__(self) -> None:
        super().__init__()
        self.critical_failures: list[tuple[PreparedVisionReview, CriticalVlmInteractionError]] = []


def score_prepared_vision_reviews_parallel(
    *,
    prepared_reviews: list[PreparedVisionReview],
    settings: YouTubeRankingSettings,
    vision_ranker: Any,
) -> dict[str, VisionRankResult]:
    if not prepared_reviews:
        return {}
    workers = max(1, min(settings.vision_llm_workers, len(prepared_reviews)))
    results = PreparedVisionReviewResults()
    stop_event = threading.Event()
    target_suitable_count = settings.resolved_candidate_review_target_suitable_count()
    suitable_result_count = 0

    def rank_prepared(prepared: PreparedVisionReview) -> VisionRankResult:
        if callable_accepts_keyword(vision_ranker.rank_prepared, "stop_event"):
            return vision_ranker.rank_prepared(
                prepared,
                settings,
                stop_event=stop_event,
            )
        return vision_ranker.rank_prepared(prepared, settings)

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {
            executor.submit(rank_prepared, prepared): prepared
            for prepared in prepared_reviews
        }
        for future in as_completed(futures):
            prepared = futures[future]
            if future.cancelled():
                continue
            try:
                result = future.result()
                results[prepared.candidate.key()] = result
                vision_score, vision_reasons, vision_payload = normalize_vision_result(result)
                reviewed = apply_vision_score(
                    prepared.candidate,
                    vision_score,
                    vision_reasons,
                    vision_payload,
                    settings=settings,
                    exercise_motion_contract=prepared.exercise_motion_contract,
                )
                if candidate_passes_vision_hard_gates(reviewed, settings):
                    suitable_result_count += 1
                    if suitable_result_count >= target_suitable_count and not stop_event.is_set():
                        stop_event.set()
                        for pending_future in futures:
                            if pending_future is not future:
                                pending_future.cancel()
            except PreparedVisionReviewCancelled:
                continue
            except Exception as exc:
                if is_critical_vlm_interaction_error(exc):
                    critical = add_vlm_context(
                        exc,
                        stage="source_video_suitability_parallel_review",
                        videoId=prepared.candidate.video_id,
                        title=prepared.candidate.title,
                    )
                    write_prepared_vision_critical_vlm_error(
                        prepared,
                        exc,
                        context={
                            "stage": "source_video_suitability_parallel_review",
                            "videoId": prepared.candidate.video_id,
                            "title": prepared.candidate.title,
                        },
                    )
                    if critical is not None:
                        results.critical_failures.append((prepared, critical))
                    continue
                results[prepared.candidate.key()] = (0.0, ["vision_review_failed"])
    if not results and results.critical_failures:
        # Each request already performs one bounded server recovery and retries
        # itself. The caller can advance to later candidates before surfacing it.
        raise results.critical_failures[0][1]
    return results


def apply_vision_score(
    candidate: YouTubeCandidate,
    vision_score: float,
    vision_reasons: list[str],
    vision_payload: dict[str, Any] | None = None,
    *,
    settings: YouTubeRankingSettings | None = None,
    exercise_motion_contract: dict[str, Any] | None = None,
) -> YouTubeCandidate:
    hard_reject = candidate_has_pose_prefilter_hard_reject(candidate)
    effective_vision_score = clamp_score(vision_score)
    effective_vision_reasons = list(vision_reasons)
    effective_vision_payload = dict(vision_payload) if isinstance(vision_payload, dict) else {}
    score_reasons = dedupe_reasons(candidate.score_reasons + effective_vision_reasons)
    if hard_reject:
        score_reasons = dedupe_reasons([*score_reasons, *candidate_pose_prefilter_hard_reject_reasons(candidate)])
    final_score = 0.0 if hard_reject else compose_final_score(effective_vision_score)
    final_score, cap_reasons = apply_source_quality_caps(final_score, score_reasons)
    score_reasons = dedupe_reasons(score_reasons + cap_reasons)
    merged_payload = dict(candidate.vision_payload) if isinstance(candidate.vision_payload, dict) else {}
    if effective_vision_payload:
        merged_payload.update(effective_vision_payload)
    return replace_candidate(
        candidate,
        vision_score=effective_vision_score,
        final_score=final_score,
        status=status_for_score(final_score),
        score_reasons=score_reasons,
        vision_payload=merged_payload or None,
    )

def exercise_motion_contract_requires_strict_source_review(
    contract: dict[str, Any] | None,
) -> bool:
    """Prevent identity-only fallback for movements defined as ordered transitions."""
    if not isinstance(contract, dict):
        return False
    completion_mode = str(contract.get("completionMode") or "").strip().lower()
    if completion_mode == "distinct_end_state":
        return True
    movement_type = str(contract.get("movementType") or "").strip().lower()
    if movement_type == "transition_sequence":
        return True
    rejected_drafts = contract.get("rejectedDrafts")
    if not isinstance(rejected_drafts, list):
        return False
    return any(
        isinstance(draft, dict)
        and isinstance(draft.get("contract"), dict)
        and (
            str(draft["contract"].get("movementType") or "").strip().lower()
            == "transition_sequence"
            or str(draft["contract"].get("completionMode") or "").strip().lower()
            == "distinct_end_state"
        )
        for draft in rejected_drafts
    )


def prepare_vision_reviews_parallel(
    *,
    exercise: ExerciseEntry,
    candidates: list[YouTubeCandidate],
    settings: YouTubeRankingSettings,
    exercise_motion_contract: dict[str, Any] | None = None,
) -> dict[str, PreparedVisionReview]:
    if not candidates:
        return {}
    workers = max(1, min(settings.vision_download_workers, len(candidates)))
    prepared_by_key: dict[str, PreparedVisionReview] = {}
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {
            executor.submit(
                prepare_vision_review,
                exercise,
                candidate,
                settings,
                exercise_motion_contract=exercise_motion_contract,
            ): candidate
            for candidate in candidates
        }
        for future in as_completed(futures):
            candidate = futures[future]
            try:
                prepared_by_key[candidate.key()] = future.result()
            except Exception:
                continue
    return prepared_by_key


def prepare_vision_review(
    exercise: ExerciseEntry,
    candidate: YouTubeCandidate,
    settings: YouTubeRankingSettings,
    *,
    exercise_motion_contract: dict[str, Any] | None = None,
) -> PreparedVisionReview:
    from exercise_motion_pkg.segment_detection import (
        DetectionSettings,
        DetectionWindow,
        VideoMetadata,
        detect_motion_candidate_intervals,
        iter_detection_windows,
    )
    from exercise_motion_pkg.video_utils import read_basic_video_metadata

    preparation_started = time.monotonic()
    temp_dir = tempfile.TemporaryDirectory(prefix="exercise-motion-youtube-")
    temp_path = Path(temp_dir.name)
    try:
        artifact_dir = prepared_vision_review_artifact_dir(exercise, candidate, settings)
        download_started = time.monotonic()
        video_path = download_youtube_preview(
            candidate.url,
            temp_path,
            settings.youtube_cookies,
            cache_dir=settings.youtube_preview_cache_dir,
        )
        preview_download_elapsed = time.monotonic() - download_started
        metadata = read_basic_video_metadata(video_path)
        duration = max(0.5, metadata.duration_seconds)
        chunk_estimate = estimate_chunking(
            exercise_name=exercise.name,
            use_llm=False,
            exercise_motion_contract=exercise_motion_contract,
        )
        chunk_seconds = settings.vision_chunk_seconds or chunk_estimate.chunk_seconds
        chunk_overlap_seconds = (
            settings.vision_chunk_overlap_seconds
            if settings.vision_chunk_overlap_seconds is not None
            else chunk_estimate.chunk_overlap_seconds
        )
        window_seconds = min(max(1.0, chunk_seconds), duration)
        overlap_seconds = max(0.0, chunk_overlap_seconds)
        motion_started = time.monotonic()
        review_limit = resolved_vision_chunk_review_limit(settings)
        scan_duration = (
            duration
            if review_limit is None
            else min(duration, max(window_seconds, settings.vision_motion_scan_max_seconds))
        )
        scan_windows = iter_detection_windows(
            duration_seconds=scan_duration,
            window_seconds=window_seconds,
            overlap_seconds=overlap_seconds,
        )
        motion_intervals = detect_motion_candidate_intervals(
            video_path=video_path,
            metadata=VideoMetadata(
                duration_seconds=scan_duration,
                fps=metadata.fps,
                frame_count=metadata.frame_count,
                width=metadata.width,
                height=metadata.height,
            ),
            settings=DetectionSettings(
                window_seconds=window_seconds,
                overlap_seconds=overlap_seconds,
                frames_per_window=max(1, settings.vision_frames_per_candidate or frames_for_chunk_seconds(chunk_seconds)),
                max_frame_width=320,
                max_motion_candidates=review_limit or max(1, len(scan_windows)),
                motion_sample_fps=settings.vision_motion_scan_sample_fps,
            ),
        )
        motion_scan_elapsed = time.monotonic() - motion_started
        planning_started = time.monotonic()
        windows = iter_detection_windows(
            duration_seconds=duration,
            window_seconds=window_seconds,
            overlap_seconds=overlap_seconds,
        )
        review_windows = [
            PreparedReviewWindow(
                index=index,
                start_seconds=window.start_seconds,
                end_seconds=window.end_seconds,
                source=review_window_source_for_motion_intervals(window, motion_intervals),
            )
            for index, window in enumerate(windows)
        ]
        review_windows = prepend_preferred_review_windows(
            [
                *explicit_source_review_window(candidate, duration_seconds=duration),
                *pose_prefilter_review_windows_for_candidate(
                    candidate,
                    duration_seconds=duration,
                    min_window_seconds=chunk_estimate.rep_duration_max_sec,
                ),
            ],
            review_windows,
        )
        if len(windows) == 1:
            from .bake_and_rank import detect_source_scene_boundaries, cut_free_source_scene_windows

            timeline = DetectionWindow(index=0, start_seconds=0.0, end_seconds=duration)
            scenes = cut_free_source_scene_windows(
                detect_source_scene_boundaries(
                    video_path, timeline_window=timeline,
                    cache_path=(artifact_dir or temp_path) / "source_scene_analysis.json",
                ), timeline_window=timeline,
            )
            if len(scenes) > 1:
                # A clean demonstration must not be rejected with its outro.
                review_windows = prepend_preferred_review_windows([
                    PreparedReviewWindow(index=scene.index, start_seconds=scene.start_seconds,
                                         end_seconds=scene.end_seconds, source="source_scene")
                    for scene in scenes
                ], review_windows)
        # Adaptive review needs the fallback windows available even when its VLM
        # budget is small. Rendering remains lazy, so unused windows cost nothing.
        review_windows = select_review_windows_by_budget(
            review_windows,
            None if settings.vision_adaptive_chunk_review else review_limit,
        )
        window_planning_elapsed = time.monotonic() - planning_started
        frames_per_chunk = max(1, settings.vision_frames_per_candidate or frames_for_chunk_seconds(chunk_seconds))
        prompt_motion_contract = exercise_motion_contract_for_prompt(exercise_motion_contract)
        return PreparedVisionReview(
            candidate=candidate,
            temp_dir=temp_dir,
            frame_paths=[],
            frame_path_chunks=[],
            chunk_windows=[(window.start_seconds, window.end_seconds) for window in review_windows],
            chunk_count=len(review_windows),
            prompt=build_candidate_vision_prompt(exercise.name, candidate, prompt_motion_contract),
            # Prompt construction accepts only a usable contract, but scoring
            # still needs failed-contract diagnostics (for example a rejected
            # transition-sequence draft) to decide whether an identity-only
            # source fallback is safe.
            exercise_motion_contract=exercise_motion_contract,
            video_path=video_path,
            review_windows=review_windows,
            frames_per_chunk=frames_per_chunk,
            preview_preparation_elapsed_seconds=time.monotonic() - preparation_started,
            preview_download_elapsed_seconds=preview_download_elapsed,
            motion_scan_elapsed_seconds=motion_scan_elapsed,
            window_planning_elapsed_seconds=window_planning_elapsed,
            artifact_dir=artifact_dir,
        )
    except Exception:
        temp_dir.cleanup()
        raise






def build_candidate_vision_prompt(
    exercise_name: str,
    candidate: YouTubeCandidate,
    exercise_motion_contract: dict[str, Any] | None = None,
) -> str:
    from exercise_motion_pkg.contact_sheet_guidance import CONTACT_SHEET_READING_INSTRUCTIONS

    contract_section = build_exercise_motion_contract_prompt_section(exercise_motion_contract)
    completion_mode = normalize_exercise_completion_mode(
        exercise_motion_contract.get("completionMode")
        if isinstance(exercise_motion_contract, dict)
        else None
    )
    motion_context = (
        exercise_motion_contract.get("motionContext")
        if isinstance(exercise_motion_contract, dict)
        else None
    )
    required_accessories = (
        motion_context.get("requiredAccessories")
        if isinstance(motion_context, dict)
        else None
    )
    accessory_names = [
        str(accessory.get("name") or accessory.get("type") or "").strip()
        for accessory in required_accessories or []
        if isinstance(accessory, dict)
        and str(accessory.get("name") or accessory.get("type") or "").strip()
        and "RACKED_BAR_SUPPORT" not in {
            str(capability).strip().upper()
            for capability in (accessory.get("capabilities") or [])
        }
    ]
    rack_accessories = [
        str(accessory.get("name") or accessory.get("type") or "").strip()
        for accessory in required_accessories or []
        if isinstance(accessory, dict)
        and "RACKED_BAR_SUPPORT" in {
            str(capability).strip().upper()
            for capability in (accessory.get("capabilities") or [])
        }
        and str(accessory.get("name") or accessory.get("type") or "").strip()
    ]
    required_support_note = (
        "Required support/accessories: "
        + ", ".join(accessory_names)
        + ". Each must visibly perform its exercise-defining support role; background presence is insufficient. "
        "If any required support is absent, replaced, or used in a different role, set target_identity_match false "
        "and include wrong_variant.\n"
        if accessory_names
        else ""
    )
    if rack_accessories:
        required_support_note += (
            "Rack setup accessory: " + ", ".join(rack_accessories)
            + ". It supports setup outside the isolated repetition; do not require rack contact "
            "within the movement-only chunk.\n"
        )
    one_way_boundary_note = (
        "This contract ends at a distinct end state. Frames showing assistance or reset after that natural end are "
        "outside the target interval, not proof that the target action is partial. If one clean uninterrupted target "
        "action from its start through its distinct end is visible, judge that interval as complete and usable; the "
        "downstream segment detector will remove the post-end reset. Do not mark setup_or_talking solely because that "
        "post-end reset context is also sampled.\n"
        if completion_mode == "distinct_end_state"
        else ""
    )
    completeness_guidance = (
        'Good chunks show the prescribed hold sustained across time with the required posture, support and equipment visibly maintained. A single still image is insufficient.\n'
        if completion_mode == "stable_hold"
        else 'Good chunks show continuous uninterrupted repetitions or at least one complete uninterrupted movement from the start posture, through the main action path, to the end posture.\n'
    )
    idle_rejection_guidance = (
        'Reject setup, instruction, unrelated idle postures, talking, title cards and incomplete or incorrect holds. Do not classify the prescribed active hold as idle.\n'
        if completion_mode == "stable_hold"
        else 'Reject chunks that only show setup, instruction, hanging/holding/standing/lying idle, walking into position, talking to camera, a title card, or only a partial phase of the movement.\n'
    )
    boundary_guidance = (
        'Judge the beginning and end of the sustained hold interval; entering and leaving the posture are not required for stable_hold completeness.\n'
        if completion_mode == "stable_hold"
        else 'Do not treat a natural start or finish posture as setup/idle merely because the athlete is briefly hanging, standing, lying, holding, or paused there; if that posture is directly connected to the visible movement, it is part of the exercise boundary.\n'
    )
    start_posture_guidance = (
        'Set movement_start_posture_visible and movement_end_posture_visible true only when the prescribed hold posture is visibly maintained at the respective boundaries of the reviewed interval.\n'
        if completion_mode == "stable_hold"
        else 'Set movement_start_posture_visible true only if the chunk visibly includes the beginning posture of a full movement or repetition. Set it false for mid-rep starts, idle setup, or a person only preparing to move.\n'
    )
    effort_guidance = (
        'Set primary_effort_phase_visible true only when the prescribed isometric effort is visibly sustained, with the required posture and support.\n'
        if completion_mode == "stable_hold"
        else 'Set primary_effort_phase_visible true only if the chunk visibly includes the main intended action of the requested exercise, not just the return, lowering, eccentric, negative, reset, or recovery phase. If the target exercise name explicitly requests a negative/eccentric/return-only variation, judge that requested phase as the primary effort.\n'
    )
    action_path_guidance = (
        'For stable_hold, set movement_action_path_visible true when the required body configuration is maintained across time; joint travel is not required.\n'
        if completion_mode == "stable_hold"
        else 'Set movement_action_path_visible true only if the chunk visibly includes the main joint/body travel of the movement, not just the athlete holding the start/end position.\n'
    )
    end_posture_guidance = (
        'For stable_hold, complete_repetition_visible, loopable_repetition_cycle and continuous_motion mean a sustained usable hold interval, not a dynamic repetition or a visible release.\n'
        if completion_mode == "stable_hold"
        else 'Set movement_end_posture_visible true only if the chunk visibly reaches the natural end posture of that same movement or repetition. Set it false for clips that stop mid-rep or before the movement resolves.\n'
    )
    contract_gate_guidance = (
        "The original target name and supplied definition establish requirements; generated descriptions are advisory. "
        "For both holds and dynamic movements, do not reject solely for generated tempo, posture or contact details "
        "that the target does not require; still verify the defining action, actual support and complete execution.\n"
    ) + (
        'Verify the prescribed hold posture, support, equipment and all hold-defining requirements. Set contract_start_state_match, contract_end_state_match and all_required_phases_visible from the sustained hold interval; do not require entry or release transitions for stable_hold.\n'
        if completion_mode == "stable_hold"
        else 'Verify the defining action and complete execution of the requested exercise. Set contract_start_state_match and contract_end_state_match from its natural movement boundaries; set all_required_phases_visible from the defining action and explicitly requested phases in order. Generated pauses, tempo, setup and coaching cues are advisory and their absence alone must not make these fields false. Explicit pauses or holds requested by the target remain required. Generated posture details do not override the original target name, equipment or accessories. Do not infer an unseen defining action or approve an incomplete execution.\n'
    )
    setup_gate_guidance = (
        'Set no_setup_or_talking_frames false for actual setup, talking, instruction, title cards or unrelated idle content. The prescribed active hold itself is exercise content.\n'
        if completion_mode == "stable_hold"
        else 'Set no_setup_or_talking_frames false when any attached sheet is primarily setup, talking, instruction, title-card, walking into position, idle hanging/standing/lying, or reset content rather than the exercise movement. Keep it true when brief boundary postures are directly attached to the full movement.\n'
    )
    completeness_score_guidance = (
        '- complete_movement: how clearly this exact chunk contains the prescribed hold sustained across time, with correct posture and support.\n'
        if completion_mode == "stable_hold"
        else '- complete_movement: how clearly this exact chunk contains a full movement cycle with visible start posture, main action path, and end posture, not just exercise context or a partial transition.\n'
    )
    execution_score_guidance = (
        '- execution_quality: how naturally and continuously the prescribed hold is maintained, without setup, talking, interruptions or instructional breakdown.\n'
        if completion_mode == "stable_hold"
        else '- execution_quality: visible adherence to the target action and technique requirements, with controlled movement and stable intended support, as well as natural continuous execution. Penalize visible compensations or unintended assistance; do not invent technique restrictions absent from the target.\n'
    )
    return (
        "Score this sampled video chunk for exercise motion extraction source suitability as part of a full-video scan.\n"
        f"Target exercise: {exercise_name}.\n"
        f"Video title: {candidate.title}.\n"
        f"{contract_section}"
        f"{required_support_note}"
        f"{one_way_boundary_note}"
        "Judge only the attached frames/contact sheets from this chunk. Do not infer missing phases from other chunks.\n"
        f"{CONTACT_SHEET_READING_INSTRUCTIONS}"
        "The broader candidate video may contain unrelated intro, instruction, or other material; that is acceptable only if this exact chunk contains a clean usable target-exercise movement.\n"
        "The reviewed chunk itself must be usable as the source window for motion extraction. Do not pass a chunk merely because the broader video may contain a good segment elsewhere.\n"
        "Ignore written labels, captions, arrows, diagrams, and instruction text when deciding whether the target movement is visible; use the visible human motion only.\n"
        "If the target exercise name combines actions with words such as 'and' or '/' or otherwise names multiple phases, this exact chunk must visibly include all named actions/phases in one continuous movement. A chunk showing only one named phase is partial_movement.\n"
        f"{completeness_guidance}"
        f"{idle_rejection_guidance}"
        f"{boundary_guidance}"
        "Extra non-exercise frames before or after the movement are a blocking issue for source selection; include setup_or_talking and lower source_score even if a partial rep is visible.\n"
        "Treat the target exercise name as the exact movement identity, not just a loose keyword match. Adjacent variations that share words but visibly change the required stance, support, equipment path, body position, or movement pattern are wrong for this target.\n"
        "If the requested exercise name contains qualifiers such as single-leg, split, incline, decline, seated, bent-over, front, back, lateral, supported, unsupported, dumbbell, barbell, cable, machine, or similar variant terms, the visible movement must satisfy those qualifiers.\n"
        "If the target exercise name implies external loading or equipment, including words such as weighted, loaded, dumbbell, kettlebell, barbell, plate, vest, belt, cable, machine, smith-machine, band, medicine-ball, or sandbag, that load/equipment must be visibly used in the chunk. If the visible person performs the unloaded/bodyweight version or the required load is not visible, set target_identity_match false and include wrong_variant.\n"
        "If the source title or visible movement adds an exercise-changing qualifier that is not in the target name, mark target_identity_match false. Examples: incline, decline, seated, supported, machine, smith-machine, close-grip, wide-grip, single-arm, or triceps-focused variants are wrong unless requested by the target exercise name.\n"
        "Pose/camera suitability is handled by deterministic YOLO/pose filtering before and after this step. Do not return gates for camera cuts, camera stability, crop, body scale, joint visibility, obstruction, pose angle, or person count; those are not your responsibility.\n"
        "For source selection, prefer clean repeatable demo repetitions over records, personal records, max attempts, AMRAP tests, competitions, combines, meets, crowds, or event footage. Those event clips are lower-quality motion sources even when the exercise is technically correct.\n"
        "Reject step-by-step demonstrations, setup, talking, title cards, and slow instructional breakdowns.\n"
        f"{start_posture_guidance}"
        f"{effort_guidance}"
        f"{action_path_guidance}"
        f"{end_posture_guidance}"
        f"{contract_gate_guidance}"
        f"{setup_gate_guidance}"
        "Prefer real camera footage of real people. Score the moving exercise subject with moving_subject_realism_score: 1.0 means a clearly real person captured by camera, 0.85 means the lowest acceptable confidence for a real camera-captured human, 0.7 means probably real but visually ambiguous and not strong enough as a source, 0.4 means mannequin-like or heavily synthetic-looking, and 0.0 means animated, CGI, rendered, game footage, motion-capture preview, skeleton-only demo, avatar, anatomy illustration, or synthetic humanoid.\n"
        "Judge realism only for the moving athlete/body performing the exercise. Animated text, timers, captions, title graphics, logos, or other overlays on top of real footage are not a subject-realism failure.\n"
        "Report moving_subject_realism_score independently from the visual evidence. Do not compensate for a low realism score by raising source_score, and do not include animation_or_synthetic in blocking_issues; ranking code will handle realism as its own hard suitability signal.\n"
        "Return boolean values for gate fields and numeric scores from 0.0 to 1.0 for score fields.\n"
        "Use this scale: 1.0 excellent, 0.8 good, 0.6 flawed but maybe usable, 0.4 poor, 0.0 unusable.\n"
        "Score definitions:\n"
        "- target_match: how clearly this chunk shows the requested exercise.\n"
        f"{completeness_score_guidance}"
        "- moving_subject_realism_score: how clearly the moving exercise subject is a real human body captured by a camera, ignoring text/graphics overlays that are not the subject.\n"
        f"{execution_score_guidance}"
        "- source_score: overall semantic usefulness of this exact chunk as a target-exercise motion source, assuming deterministic pose/camera gates are handled elsewhere.\n"
        "Before scoring, list semantic blocking issues only. Use [] or [\"none\"] only if no semantic blocking issue is visible. Allowed semantic issues are wrong_exercise, wrong_variant, partial_movement, slow_instruction, setup_or_talking, and unclear.\n"
        "Return JSON only with these keys:\n"
        "{"
        '"correct_exercise": boolean, '
        '"usable_for_motion_extraction": boolean, '
        '"complete_repetition_visible": boolean, '
        '"loopable_repetition_cycle": boolean, '
        '"exercise_only_chunk": boolean, '
        '"normal_speed_execution": boolean, '
        '"not_broken_into_steps": boolean, '
        '"continuous_motion": boolean, '
        '"no_step_breakdown": boolean, '
        '"movement_start_posture_visible": boolean, '
        '"primary_effort_phase_visible": boolean, '
        '"movement_action_path_visible": boolean, '
        '"movement_end_posture_visible": boolean, '
        '"no_setup_or_talking_frames": boolean, '
        '"contract_start_state_match": boolean, '
        '"contract_end_state_match": boolean, '
        '"all_required_phases_visible": boolean, '
        '"target_identity_match": boolean, '
        '"target_match": number, '
        '"complete_movement": number, '
        '"moving_subject_realism_score": number, '
        '"execution_quality": number, '
        '"source_score": number, '
        '"blocking_issues": ["none|wrong_exercise|wrong_variant|partial_movement|slow_instruction|setup_or_talking|unclear"], '
        '"confidence": number, '
        '"reason": string'
        "}"
    )
