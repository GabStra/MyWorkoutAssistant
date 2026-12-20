from __future__ import annotations

import hashlib
import inspect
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
from exercise_motion_pkg.chunking import estimate_chunking, frames_for_chunk_seconds
from exercise_motion_pkg.ffmpeg_utils import (
    ffmpeg_location_for_ytdlp,
    h264_codec_args,
    resolve_ffmpeg_path,
    retry_h264_codec_args,
)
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

# A supervised shared-server restart can be delayed by an overlapping wave's
# whole generation phase; attached clients keep extending their wait while a
# live foreign generation holder owns the GPU, bounded by this ceiling.
FOREIGN_GENERATION_MAX_WAIT_SECONDS = 20 * 60.0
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
EXERCISE_MOTION_CONTRACT_LLAMA_MAX_TOKENS = 1280
EXERCISE_MOTION_CONTRACT_TEXT_LIMIT = 1400
SEMANTIC_GATE_LLAMA_MAX_TOKENS = 128
SEMANTIC_GATE_DURATION_RANK_DEFAULT_WEIGHT = 0.15
SEMANTIC_GATE_SHORT_DURATION_SECONDS = 20.0
SEMANTIC_GATE_DURATION_HORIZON_SECONDS = 120.0
LLAMA_CPP_CHAT_READY_PROBE_TIMEOUT_SECONDS = 5.0
# Consecutive failed chat probes (while /v1/models still answers) before the
# recovery path force-restarts a wedged server instead of waiting it out.
DEFAULT_YOUTUBE_SEARCH_TIMEOUT_SECONDS = 60.0
DEFAULT_DISCOVERY_CANDIDATE_BUDGET = 48
DEFAULT_DISCOVERY_TIME_BUDGET_SECONDS = 180.0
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
YOUTUBE_REMOTE_COMPONENTS = ("ejs:github",)
YOUTUBE_PREVIEW_CLIENT_ATTEMPTS = ("android_vr", None, "web_embedded", "tv")
YOUTUBE_FULL_DOWNLOAD_CLIENT_ATTEMPTS: tuple[str | None, ...] = (
    "android_vr",
    "web_embedded",
    "tv",
    None,
)
SOURCE_REVIEW_NEAR_DUPLICATE_FRAME_DELTA = 0.005
SOURCE_REVIEW_NEAR_DUPLICATE_PAIR_RATIO = 0.80
SOURCE_REVIEW_MAX_STATIC_TEMPORAL_RANGE = 0.03
SOURCE_REVIEW_COMPRESSION_NOISE_PIXEL_DELTA = 4.0
SOURCE_REVIEW_TEMPORAL_ANALYSIS_WIDTH = 160
SOURCE_REVIEW_TEMPORAL_ANALYSIS_HEIGHT = 90

LOW_RES_VIDEO_ONLY_FORMAT = (
    "bestvideo[height<=360][ext=mp4][protocol^=http][vcodec!=none]/"
    "bestvideo[height<=360][ext=mp4][protocol^=https][vcodec!=none]/"
    "bestvideo[height<=360][ext=mp4][vcodec!=none]/"
    "bestvideo[height<=360][vcodec!=none]/"
    "bestvideo[height<=480][ext=mp4][vcodec!=none]/"
    "bestvideo[height<=480][vcodec!=none]/"
    "worst[height<=480][ext=mp4][vcodec!=none]/"
    "worst[height<=480][vcodec!=none]/"
    "worst[ext=mp4][vcodec!=none]/"
    "worst[vcodec!=none]/worst"
)

LOW_RES_PROGRESSIVE_VIDEO_FORMAT = (
    "best[height<=360][ext=mp4][vcodec!=none]/"
    "best[height<=480][ext=mp4][vcodec!=none]/"
    "worst[height<=480][ext=mp4][vcodec!=none]/"
    "worst[ext=mp4][vcodec!=none]/"
    "worst[vcodec!=none]/worst"
)

RECONSTRUCTION_VIDEO_FORMAT = (
    "bestvideo[height<=480][ext=mp4][vcodec!=none]/"
    "bestvideo[height<=480][vcodec!=none]/"
    "bestvideo[height<=720][ext=mp4][vcodec!=none]/"
    "bestvideo[height<=720][vcodec!=none]/"
    "bestvideo[ext=mp4][vcodec!=none]/bestvideo[vcodec!=none]/best"
)

RECONSTRUCTION_PROGRESSIVE_VIDEO_FORMAT = (
    "best[height<=480][ext=mp4][vcodec!=none]/"
    "best[height<=480][vcodec!=none]/"
    "best[height<=720][ext=mp4][vcodec!=none]/"
    "best[ext=mp4][vcodec!=none]/best[vcodec!=none]/best"
)

HIGH_RES_RECONSTRUCTION_VIDEO_FORMAT = (
    "bestvideo[height<=720][ext=mp4][vcodec!=none]/"
    "bestvideo[height<=720][vcodec!=none]/"
    "bestvideo[ext=mp4][vcodec!=none]/bestvideo[vcodec!=none]/best"
)

HIGH_RES_RECONSTRUCTION_PROGRESSIVE_VIDEO_FORMAT = (
    "best[height<=720][ext=mp4][vcodec!=none]/"
    "best[height<=720][vcodec!=none]/"
    "best[ext=mp4][vcodec!=none]/best[vcodec!=none]/best"
)

YOUTUBE_RATE_LIMIT_COOLDOWN_SECONDS = 60 * 60
YOUTUBE_RATE_LIMIT_MARKER_ENV = "MWA_YOUTUBE_RATE_LIMIT_MARKER_PATH"
_YOUTUBE_SEARCH_CACHE_INDEX_LOCK = threading.Lock()
_YOUTUBE_SEARCH_CACHE_INDEX: dict[str, dict[str, list[dict[str, Any]]]] = {}


def youtube_rate_limit_marker_path() -> Path:
    configured = os.environ.get(YOUTUBE_RATE_LIMIT_MARKER_ENV)
    if configured:
        return Path(configured).expanduser().resolve()
    return Path(tempfile.gettempdir()) / "myworkoutassistant-youtube-rate-limit.json"


def record_youtube_rate_limit(*, message: str) -> None:
    marker_path = youtube_rate_limit_marker_path()
    marker_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "detectedAtEpochSeconds": time.time(),
        "message": truncate_text(message, 400),
    }
    temporary_path = marker_path.with_name(
        f"{marker_path.name}.{os.getpid()}.{time.time_ns()}.tmp"
    )
    temporary_path.write_text(json.dumps(payload), encoding="utf-8")
    os.replace(temporary_path, marker_path)


def raise_if_youtube_rate_limit_cooldown_active() -> None:
    marker_path = youtube_rate_limit_marker_path()
    try:
        payload = json.loads(marker_path.read_text(encoding="utf-8"))
        detected_at = float(payload["detectedAtEpochSeconds"])
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
        return
    elapsed_seconds = max(0.0, time.time() - detected_at)
    if elapsed_seconds >= YOUTUBE_RATE_LIMIT_COOLDOWN_SECONDS:
        marker_path.unlink(missing_ok=True)
        return
    remaining_seconds = max(1, int(YOUTUBE_RATE_LIMIT_COOLDOWN_SECONDS - elapsed_seconds))
    raise RuntimeError(
        "YouTube requests are paused by the shared rate-limit circuit breaker "
        f"for approximately {remaining_seconds} more second(s)."
    )


def youtube_failure_is_rate_limited(message: str) -> bool:
    normalized = str(message).casefold()
    return any(
        marker in normalized
        for marker in (
            "rate-limited by youtube",
            "rate limited by youtube",
            "too many requests",
            "http error 429",
            "shared rate-limit circuit breaker",
        )
    )


def youtube_cookie_failure_allows_anonymous_retry(message: str) -> bool:
    normalized = str(message).casefold()
    return any(
        marker in normalized
        for marker in (
            "cookies are no longer valid",
            "cookies have expired",
            "invalid cookies",
            "cookie authentication failed",
            "account cookies are no longer valid",
            "http error 403",
        )
    ) or youtube_failure_is_rate_limited(message)


def youtube_failure_is_forbidden(message: str) -> bool:
    return "http error 403" in str(message).casefold()


@lru_cache(maxsize=1)
def _youtube_ipv4_fallback() -> bool:
    """Avoid exhausting the search deadline on unreachable AAAA records."""
    import socket
    try:
        addresses = socket.getaddrinfo("www.youtube.com", 443, type=socket.SOCK_STREAM)
        first = {}
        for family, _, _, _, address in addresses:
            first.setdefault(family, address)
        if socket.AF_INET6 not in first or socket.AF_INET not in first:
            return False
        for family in (socket.AF_INET6, socket.AF_INET):
            try:
                with socket.socket(family, socket.SOCK_STREAM) as probe:
                    probe.settimeout(1.0)
                    probe.connect(first[family])
                return family == socket.AF_INET
            except OSError:
                continue
    except OSError:
        pass
    return False


def download_youtube(
    url: str,
    output_dir: Path,
    cookies_path: Path | None = None,
    *,
    prefer_high_resolution: bool = False,
) -> Path:
    raise_if_youtube_rate_limit_cooldown_active()
    resolved_cookies_path: Path | None = None
    if cookies_path is not None:
        resolved_cookies_path = cookies_path.expanduser().resolve()
        if not resolved_cookies_path.exists():
            raise FileNotFoundError(f"YouTube cookies file not found: {resolved_cookies_path}")
    try:
        from yt_dlp import YoutubeDL  # type: ignore
        from yt_dlp.utils import DownloadError  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "yt-dlp is required for YouTube downloads. Install with: pip install .[motion]"
        ) from exc

    output_dir.mkdir(parents=True, exist_ok=True)
    failures: list[str] = []
    use_cookies = resolved_cookies_path is not None
    use_progressive_format = False
    for attempt_index, player_client in enumerate(YOUTUBE_FULL_DOWNLOAD_CLIENT_ATTEMPTS, start=1):
        while True:
            remove_incomplete_youtube_downloads(output_dir)
            attempt_cookies = isolated_youtube_cookie_copy(
                resolved_cookies_path if use_cookies else None,
                output_dir=output_dir,
                attempt_index=attempt_index,
            )
            options = build_youtube_download_options(
                outtmpl=str(output_dir / "source.%(ext)s"),
                quiet=False,
                noprogress=False,
                retries=1,
                preview=False,
                cookies_path=attempt_cookies,
                format_selector=(
                    (
                        HIGH_RES_RECONSTRUCTION_PROGRESSIVE_VIDEO_FORMAT
                        if prefer_high_resolution
                        else RECONSTRUCTION_PROGRESSIVE_VIDEO_FORMAT
                    )
                    if use_progressive_format
                    else (
                        HIGH_RES_RECONSTRUCTION_VIDEO_FORMAT
                        if prefer_high_resolution
                        else RECONSTRUCTION_VIDEO_FORMAT
                    )
                ),
            )
            if _youtube_ipv4_fallback():
                options["source_address"] = "0.0.0.0"
            extractor_args = youtube_player_client_extractor_args(player_client)
            if extractor_args is not None:
                options["extractor_args"] = extractor_args
            attempt_label = player_client or "automatic"
            auth_label = "cookies" if attempt_cookies is not None else "anonymous"
            print(
                f"[youtube] full download attempt {attempt_index}: "
                f"client={attempt_label}, auth={auth_label}",
                flush=True,
            )
            try:
                try:
                    with YoutubeDL(options) as ydl:
                        info = ydl.extract_info(url, download=True)
                        downloaded = Path(ydl.prepare_filename(info))
                    resolved_download = find_completed_youtube_download(downloaded)
                    if resolved_download is not None:
                        return sanitize_downloaded_video(resolved_download)
                    failures.append(
                        f"client={attempt_label}, auth={auth_label}: "
                        "download completed without an output file"
                    )
                except DownloadError as exc:
                    failure_message = str(exc)
                    failures.append(
                        f"client={attempt_label}, auth={auth_label}: "
                        f"{truncate_text(failure_message, 300)}"
                    )
                    if attempt_cookies is not None and youtube_cookie_failure_allows_anonymous_retry(
                        failure_message
                    ):
                        use_cookies = False
                        print(
                            "[youtube] cookie-authenticated download failed; retrying public access "
                            "without cookies",
                            flush=True,
                        )
                        continue
                    if (
                        attempt_cookies is None
                        and not use_progressive_format
                        and youtube_failure_is_forbidden(failure_message)
                    ):
                        use_progressive_format = True
                        print(
                            "[youtube] video-only download was forbidden; retrying a progressive "
                            "public stream",
                            flush=True,
                        )
                        continue
                    if youtube_failure_is_rate_limited(failure_message):
                        record_youtube_rate_limit(message=failure_message)
                        raise RuntimeError(
                            "YouTube download stopped because the current session is rate-limited; "
                            "retrying alternate player clients would only extend the cooldown."
                        ) from exc
                    print(
                        f"[youtube] full download attempt {attempt_index} failed; "
                        "re-extracting with another client",
                        flush=True,
                    )
            finally:
                if attempt_cookies is not None:
                    attempt_cookies.unlink(missing_ok=True)
            break
    raise RuntimeError(
        "YouTube full download failed after fresh client fallbacks: " + " | ".join(failures)
    )


def isolated_youtube_cookie_copy(
    cookies_path: Path | None,
    *,
    output_dir: Path,
    attempt_index: int,
) -> Path | None:
    if cookies_path is None:
        return None
    isolated_path = output_dir / f".youtube-cookies-attempt-{attempt_index}.txt"
    shutil.copy2(cookies_path, isolated_path)
    return isolated_path


def remove_incomplete_youtube_downloads(output_dir: Path) -> None:
    for candidate in output_dir.glob("source.*"):
        if candidate.is_file():
            candidate.unlink(missing_ok=True)


def find_completed_youtube_download(downloaded: Path) -> Path | None:
    if downloaded.exists() and downloaded.stat().st_size > 0:
        return downloaded
    for extension in (".mp4", ".mkv", ".webm", ".mov"):
        candidate = Path(os.path.splitext(str(downloaded))[0] + extension)
        if candidate.exists() and candidate.stat().st_size > 0:
            return candidate
    return None


def youtube_player_client_extractor_args(player_client: str | None) -> dict[str, Any] | None:
    if not player_client:
        return None
    return {"youtube": {"player_client": [player_client]}}


def youtube_player_client_cli_args(player_client: str | None) -> list[str]:
    if not player_client:
        return []
    return ["--extractor-args", f"youtube:player_client={player_client}"]


def youtube_node_runtime() -> str | None:
    # yt-dlp enables Deno by default, but needs explicit Node selection.
    return None if shutil.which("deno") else shutil.which("node")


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
def _preview_decodes(path: str, size: int, modified_ns: int) -> bool:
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
            str(path.resolve()), stat.st_size, stat.st_mtime_ns)
    except (OSError, ValueError):
        return False


def find_cached_youtube_preview(cache_dir: Path, cache_stem: str) -> Path | None:
    if not cache_dir.exists():
        return None
    for candidate in sorted(cache_dir.glob(f"{cache_stem}.*")):
        if youtube_preview_is_readable(candidate):
            return candidate
    return None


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


def sanitize_video_for_processing(video_path: Path) -> Path:
    """Re-encode/detox incoming video files to a clean local MP4 for downstream tooling."""
    return sanitize_downloaded_video(video_path)


def sanitize_downloaded_video(video_path: Path) -> Path:
    from .stage_cache import cache_key, load_stage, save_stage, stage_lock
    from .source_frame_clock import source_frame_clock_path_for_video

    checkpoint = video_path.with_name(video_path.stem + "_sanitized.checkpoint.json")
    source_clock_path = source_frame_clock_path_for_video(video_path)
    cache_inputs = [video_path]
    if source_clock_path.is_file():
        cache_inputs.append(source_clock_path)
    key = cache_key({"policyVersion": 3}, cache_inputs)
    with stage_lock(checkpoint):
        cached = load_stage(checkpoint, key)
        if cached is not None:
            result = Path(cached["videoPath"])
        else:
            result = _sanitize_downloaded_video_uncached(video_path)
        _propagate_sanitized_video_source_clock(video_path, result)
        if cached is None and result != video_path:
            save_stage(checkpoint, key, {"videoPath": str(result)}, [result])
        return result


def _propagate_sanitized_video_source_clock(
    source_video_path: Path,
    sanitized_video_path: Path,
) -> None:
    from .source_frame_clock import (
        rebind_existing_source_frame_clock_for_video_copy,
        rebind_source_frame_clock_for_exact_transcode,
        sha256_file,
        source_frame_clock_path_for_video,
    )

    source_video_path = source_video_path.expanduser().resolve()
    sanitized_video_path = sanitized_video_path.expanduser().resolve()
    if source_video_path == sanitized_video_path:
        return
    source_clock_path = source_frame_clock_path_for_video(source_video_path)
    output_clock_path = source_frame_clock_path_for_video(sanitized_video_path)
    if not source_clock_path.is_file():
        output_clock_path.unlink(missing_ok=True)
        return
    try:
        if sha256_file(source_video_path) == sha256_file(sanitized_video_path):
            clock_path = rebind_existing_source_frame_clock_for_video_copy(
                source_video_path=source_video_path,
                output_video_path=sanitized_video_path,
                transform="sanitize_downloaded_video_copy",
                source_clock_path=source_clock_path,
            )
        else:
            clock_path = rebind_source_frame_clock_for_exact_transcode(
                source_video_path=source_video_path,
                output_video_path=sanitized_video_path,
                source_clock_path=source_clock_path,
                transform="sanitize_downloaded_video_reencode_exact_decoded_pts",
            )
        if clock_path is None:
            output_clock_path.unlink(missing_ok=True)
    except (OSError, ValueError, TypeError):
        output_clock_path.unlink(missing_ok=True)


def _sanitize_downloaded_video_uncached(video_path: Path) -> Path:
    if not video_path.exists():
        raise FileNotFoundError(f"Input video not found: {video_path}")
    ffmpeg = resolve_ffmpeg_path()
    if ffmpeg is None:
        return video_path

    from exercise_motion_pkg.video_materialization_cache import (
        MaterializationNotProduced,
        default_video_materialization_cache_dir,
        materialize_cached,
    )

    sanitized_path = video_path.with_name(f"{video_path.stem}_sanitized.mp4")
    settings = {
        "policyVersion": 3,
        "operation": "sanitize_video_for_processing",
        "copyFlags": "+discardcorrupt+genpts",
        "codecArgs": list(h264_codec_args()),
        "pixFmt": "yuv420p",
        "movflags": "+faststart",
        "audio": "disabled",
        "errorDetect": "ignore_err",
    }
    try:
        return materialize_cached(
            source_path=video_path,
            output_path=sanitized_path,
            settings=settings,
            cache_dir=default_video_materialization_cache_dir(sanitized_path),
            producer=lambda destination: _encode_sanitized_video(
                video_path=video_path,
                destination=destination,
                ffmpeg=ffmpeg,
            ),
        )
    except MaterializationNotProduced:
        return video_path


def _encode_sanitized_video(
    *,
    video_path: Path,
    destination: Path,
    ffmpeg: str,
) -> None:
    from .video_materialization_cache import MaterializationNotProduced

    command_base = [
        ffmpeg,
        "-hide_banner",
        "-y",
        "-loglevel",
        "warning",
        "-i",
        str(video_path),
    ]
    copy_args = command_base + [
        "-fflags",
        "+discardcorrupt+genpts",
        "-an",
        "-c:v",
        "copy",
        "-movflags",
        "+faststart",
        str(destination),
    ]

    copy_exit_code, copy_stderr = _run_ffmpeg(copy_args)
    copy_has_decode_warning = any(
        token in copy_stderr.lower() for token in (
            "co located pocs unavailable",
            "missing reference picture",
            "decode_slice_header error",
            "possible mpeg-ts",
            "malformed aac timestamps",
        )
    )
    if copy_exit_code == 0 and not copy_has_decode_warning:
        return
    codec_args = h264_codec_args()
    reencode_args = command_base + [
        "-fflags", "+discardcorrupt+genpts", "-err_detect", "ignore_err",
    ] + codec_args + [
        "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart", str(destination),
    ]
    exit_code, _stderr = _run_ffmpeg(reencode_args)
    if exit_code != 0 and retry_h264_codec_args(reencode_args, codec_args) is not None:
        exit_code, _stderr = _run_ffmpeg(reencode_args)
    if exit_code != 0:
        raise MaterializationNotProduced(f"Sanitizer encoding failed for {video_path}")

def _run_ffmpeg(args: list[str]) -> tuple[int, str]:
    try:
        process = subprocess.run(
            args,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=120,
        )
    except subprocess.TimeoutExpired:
        return 124, "ffmpeg timed out after 120 seconds."
    return process.returncode, process.stderr


def build_youtube_download_options(
    *,
    outtmpl: str,
    quiet: bool,
    noprogress: bool,
    retries: int,
    cookies_path: Path | None = None,
    preview: bool = False,
    format_selector: str | None = None,
) -> dict[str, Any]:
    ffmpeg_location = ffmpeg_location_for_ytdlp()
    ffmpeg_available = ffmpeg_location is not None
    remote_components = list(YOUTUBE_REMOTE_COMPONENTS)
    if preview:
        if ffmpeg_available:
            options = {
                "format": format_selector or LOW_RES_VIDEO_ONLY_FORMAT,
                "outtmpl": outtmpl,
                "quiet": quiet,
                "noprogress": noprogress,
                "noplaylist": True,
                "retries": retries,
                "remote_components": remote_components,
            }
        else:
            options = {
                "format": LOW_RES_PROGRESSIVE_VIDEO_FORMAT,
                "outtmpl": outtmpl,
                "quiet": quiet,
                "noprogress": noprogress,
                "noplaylist": True,
                "retries": retries,
                "remote_components": remote_components,
            }
    elif ffmpeg_available:
        options = {
            "format": format_selector or RECONSTRUCTION_VIDEO_FORMAT,
            "outtmpl": outtmpl,
            "quiet": quiet,
            "noprogress": noprogress,
            "noplaylist": True,
            "retries": retries,
            "merge_output_format": "mp4",
            "remote_components": remote_components,
        }
    else:
        options = {
            "format": RECONSTRUCTION_PROGRESSIVE_VIDEO_FORMAT,
            "outtmpl": outtmpl,
            "quiet": quiet,
            "noprogress": noprogress,
            "noplaylist": True,
            "retries": retries,
            "remote_components": remote_components,
        }
    if cookies_path is not None:
        options["cookiefile"] = str(cookies_path)
    if ffmpeg_location is not None:
        options["ffmpeg_location"] = ffmpeg_location
    if node_path := youtube_node_runtime():
        options["js_runtimes"] = {"node": {"path": node_path}}
    return options


@dataclass(frozen=True)
class ExerciseEntry:
    exercise_id: str
    name: str
    slug: str
    source_name: str | None = None
    equipment_qualified_name: str | None = None
    name_rewrite_reason: str | None = None
    motion_context: dict[str, Any] = field(default_factory=dict)

    @property
    def name_was_rewritten(self) -> bool:
        return bool(self.name_rewrite_reason)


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


@dataclass(frozen=True)
class PreparedReviewWindow:
    index: int
    start_seconds: float
    end_seconds: float
    source: str = "fallback_even"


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
VisionRankResult = tuple[float, list[str]] | tuple[float, list[str], dict[str, Any] | None]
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
REST_COMPONENT_TYPES = {"rest", "recovery", "break"}
NON_MOTION_EXERCISE_TYPES = {"countdown"}
EQUIPMENT_COLLECTION_KEYS = {
    "equipment",
    "equipments",
    "availableequipment",
    "availableequipments",
    "equipmentlist",
    "accessoryequipment",
    "accessoryequipments",
    "accessories",
}
EQUIPMENT_PREFIX_BY_TYPE = {
    "barbell": "Barbell",
    "olympicbarbell": "Barbell",
    "ezbar": "EZ Bar",
    "ezcurlbar": "EZ Bar",
    "dumbbell": "Dumbbell",
    "dumbbells": "Dumbbell",
    "kettlebell": "Kettlebell",
    "kettlebells": "Kettlebell",
    "cable": "Cable",
    "cables": "Cable",
    "plateloadedcable": "Cable",
    "machine": "Machine",
    "smithmachine": "Smith Machine",
    "trapbar": "Trap Bar",
    "hexbar": "Trap Bar",
    "resistanceband": "Band",
    "resistancebands": "Band",
    "band": "Band",
    "bands": "Band",
    "weightvest": "Weighted",
    "weightedvest": "Weighted",
}
BODYWEIGHT_EQUIPMENT_NAMES = {
    "bodyweight",
    "body weight",
    "none",
    "no equipment",
    "unloaded",
}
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


def load_workout_plan_exercises(
    plan_path: Path,
    *,
    include_disabled: bool = False,
    equipment_path: Path | None = None,
) -> list[ExerciseEntry]:
    payload = json.loads(plan_path.read_text(encoding="utf-8-sig"))
    equipment_payload = (
        json.loads(equipment_path.read_text(encoding="utf-8-sig"))
        if equipment_path is not None
        else None
    )
    return extract_workout_plan_exercises(
        payload,
        include_disabled=include_disabled,
        equipment_payload=equipment_payload,
    )


def extract_workout_plan_exercises(
    payload: Any,
    *,
    include_disabled: bool = False,
    equipment_payload: Any | None = None,
) -> list[ExerciseEntry]:
    from workout_generator_pkg.exercise_variants import resolve_exercise_variants
    payload = resolve_exercise_variants(payload)
    store = payload.get("WorkoutStore", payload) if isinstance(payload, dict) else {}
    definitions_by_id: dict[str, dict[str, Any]] = {}
    for definition in store.get("exerciseDefinitions", []) if isinstance(store, dict) else []:
        if isinstance(definition, dict) and definition.get("id"):
            identifier = str(definition["id"])
            if identifier in definitions_by_id:
                raise ValueError(f"Duplicate exercise definition id: {identifier}")
            definitions_by_id[identifier] = definition
    equipment_by_id = extract_equipment_lookup(payload)
    if equipment_payload is not None:
        equipment_by_id.update(extract_equipment_lookup(equipment_payload, include_root_records=True))
    raw_entries: list[tuple[str | None, str, str, bool, dict[str, Any]]] = []

    def motion_context(node: dict[str, Any]) -> dict[str, Any]:
        existing_context = node.get("motionContext")
        context = dict(existing_context) if isinstance(existing_context, dict) else {}
        equipment_id = extract_exercise_equipment_id(node)
        primary = equipment_by_id.get(equipment_id) if equipment_id else None
        accessory_ids = [
            str(value).strip()
            for value in node.get("requiredAccessoryEquipmentIds") or []
            if str(value).strip()
        ]

        def equipment_summary(record: dict[str, Any] | None) -> dict[str, Any] | None:
            if not isinstance(record, dict):
                return None
            summary = {
                key: record.get(key)
                for key in ("id", "type", "name", "capabilities")
                if record.get(key) is not None
            }
            return summary or None

        derived_context = {
            "exerciseType": node.get("exerciseType"),
            "exerciseCategory": node.get("exerciseCategory"),
            "equipmentId": equipment_id,
            "requiredAccessoryEquipmentIds": accessory_ids,
            "bodyWeightPercentage": node.get("bodyWeightPercentage"),
            "muscleGroups": list(node.get("muscleGroups") or []),
            "secondaryMuscleGroups": list(node.get("secondaryMuscleGroups") or []),
            "primaryEquipment": equipment_summary(primary),
            "requiredAccessories": [
                summary
                for accessory_id in accessory_ids
                if (summary := equipment_summary(equipment_by_id.get(accessory_id))) is not None
            ],
        }
        for equipment_key in ("primaryEquipment", "requiredAccessories"):
            derived_value = derived_context[equipment_key]
            existing_value = context.get(equipment_key)
            if equipment_key == "primaryEquipment":
                if isinstance(derived_value, dict):
                    existing_record = existing_value if isinstance(existing_value, dict) else {}
                    context[equipment_key] = {**existing_record, **derived_value}
            elif isinstance(derived_value, list):
                existing_records = existing_value if isinstance(existing_value, list) else []
                merged_records: list[dict[str, Any]] = []
                used_existing: set[int] = set()
                for derived_record in derived_value:
                    derived_id = str(derived_record.get("id") or "").strip()
                    match_index = next((
                        index for index, existing_record in enumerate(existing_records)
                        if isinstance(existing_record, dict)
                        and index not in used_existing
                        and derived_id
                        and str(existing_record.get("id") or "").strip() == derived_id
                    ), None)
                    existing_record = (
                        existing_records[match_index]
                        if match_index is not None and isinstance(existing_records[match_index], dict)
                        else {}
                    )
                    if match_index is not None:
                        used_existing.add(match_index)
                    merged_records.append({**existing_record, **derived_record})
                merged_records.extend(
                    record for index, record in enumerate(existing_records)
                    if index not in used_existing and isinstance(record, dict)
                )
                context[equipment_key] = merged_records
        for key, value in derived_context.items():
            if key in {"primaryEquipment", "requiredAccessories"}:
                continue
            if value not in (None, [], {}) and key not in context:
                context[key] = value
        return {key: value for key, value in context.items() if value not in (None, [], {})}

    def is_disabled(node: dict[str, Any]) -> bool:
        if include_disabled:
            return False
        if node.get("disabled") is True:
            return True
        if node.get("isDisabled") is True:
            return True
        if node.get("enabled") is False:
            return True
        if node.get("isEnabled") is False:
            return True
        return False

    def is_rest(node: dict[str, Any], *, is_library_definition: bool = False) -> bool:
        component_type = str(
            node.get("type")
            or node.get("componentType")
            or node.get("kind")
            or node.get("exerciseType")
            or ""
        ).strip().lower()
        name = str(node.get("exerciseName") or node.get("name") or "").strip().lower()
        exercise_type = str(node.get("exerciseType") or "").strip().lower()
        return (
            component_type in REST_COMPONENT_TYPES
            or name in REST_COMPONENT_TYPES
            or (not is_library_definition and exercise_type in NON_MOTION_EXERCISE_TYPES)
        )

    def is_group_container(node: dict[str, Any]) -> bool:
        component_type = str(
            node.get("type")
            or node.get("componentType")
            or node.get("kind")
            or ""
        ).strip().lower()
        if component_type in {"superset", "circuit", "group", "round"}:
            return True
        return any(
            isinstance(node.get(key), list)
            for key in ("workoutComponents", "components", "children", "items", "supersetExercises")
        ) and "exerciseName" not in node and "exercise" not in node

    def visit(node: Any, *, is_library_definition: bool = False) -> None:
        if isinstance(node, list):
            for child in node:
                visit(child, is_library_definition=is_library_definition)
            return
        if not isinstance(node, dict):
            return
        if is_disabled(node) or is_rest(node, is_library_definition=is_library_definition):
            return

        if node.get("exerciseDefinitionId") is not None:
            identifier = str(node["exerciseDefinitionId"])
            definition = definitions_by_id.get(identifier)
            if definition is None:
                raise ValueError(f"Exercise references missing definition: {identifier}")
            # An occurrence can change its prescription, not silently redefine the movement.
            for key in ("exerciseType", "equipmentId", "bodyWeightPercentage", "requiredAccessoryEquipmentIds"):
                if key in node and node[key] != definition.get(key):
                    raise ValueError(f"Exercise {identifier} overrides {key}; use a distinct exercise definition")
            for key, value in (node.get("motionContext") or {}).items():
                base_context = definition.get("motionContext") or {}
                if key in base_context and base_context[key] != value:
                    raise ValueError(f"Conflicting motion context for exercise definition: {identifier}")
            node = {**node, **definition, "motionContext": {
                **(definition.get("motionContext") or {}), **(node.get("motionContext") or {}),
            }}
            if is_rest(node):
                return
            is_library_definition = True

        name = None if is_group_container(node) else extract_exercise_name(node)
        if name:
            source_name = extract_source_exercise_name(node) or name
            equipment_qualified_name = (
                extract_equipment_qualified_exercise_name(node)
                or equipment_qualified_exercise_name(
                    name,
                    extract_exercise_equipment_name(node, equipment_by_id),
                )
            )
            raw_entries.append(
                (
                    extract_exercise_id(node),
                    source_name,
                    equipment_qualified_name,
                    is_library_definition,
                    motion_context(node),
                )
            )

        for key in (
            "workoutComponents",
            "components",
            "children",
            "items",
            "supersetExercises",
            "exercises",
            "exerciseComponents",
        ):
            if key in node:
                visit(node[key])

    if isinstance(payload, dict) and isinstance(payload.get("WorkoutStore"), dict):
        visit(payload["WorkoutStore"].get("workouts", []))
    elif isinstance(payload, dict) and isinstance(payload.get("workouts"), list):
        visit(payload["workouts"])
    elif isinstance(payload, dict) and isinstance(payload.get("exercises"), list):
        visit(payload["exercises"])
    elif isinstance(payload, dict) and isinstance(payload.get("exerciseDefinitions"), list):
        visit(payload["exerciseDefinitions"], is_library_definition=True)
    else:
        visit(payload)

    entries: list[ExerciseEntry] = []
    seen: set[str] = set()
    definition_contexts: dict[str, tuple[str, dict[str, Any]]] = {}
    for source_id, source_name, equipment_qualified_name, is_library_definition, context in raw_entries:
        name = equipment_qualified_name
        normalized = normalize_exercise_name(name)
        dedupe_key = (
            f"id:{str(source_id).strip().lower()}"
            if is_library_definition and source_id
            else f"name:{normalized}"
        )
        if is_library_definition and source_id:
            identity = (name, context)
            if source_id in definition_contexts and definition_contexts[source_id] != identity:
                raise ValueError(f"Conflicting motion context for exercise definition: {source_id}")
            definition_contexts[source_id] = identity
        if not normalized or dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        entries.append(
            ExerciseEntry(
                exercise_id=source_id or f"EXERCISE_{len(entries)}",
                name=name.strip(),
                slug=slugify(name),
                source_name=source_name.strip(),
                equipment_qualified_name=equipment_qualified_name.strip(),
                name_rewrite_reason=None,
                motion_context=context,
            )
        )
    return entries


def extract_equipment_lookup(payload: Any, *, include_root_records: bool = False) -> dict[str, dict[str, Any]]:
    lookup: dict[str, dict[str, Any]] = {}

    def add_equipment_record(record: Any) -> None:
        if not isinstance(record, dict):
            return
        equipment_id = extract_equipment_record_id(record)
        if equipment_id is None:
            return
        lookup[equipment_id] = record

    def add_root_equipment_records(node: Any) -> None:
        if isinstance(node, list):
            for child in node:
                add_equipment_record(child)
            return
        if not isinstance(node, dict):
            return
        add_equipment_record(node)
        for key, child in node.items():
            if isinstance(child, dict):
                record = child
                if extract_equipment_record_id(record) is None:
                    record = {"id": str(key), **record}
                add_equipment_record(record)
            elif isinstance(child, list):
                for item in child:
                    add_equipment_record(item)

    def visit_container(node: Any) -> None:
        if isinstance(node, list):
            for child in node:
                visit_container(child)
            return
        if not isinstance(node, dict):
            return
        for key, value in node.items():
            normalized_key = re.sub(r"[^a-z0-9]+", "", str(key).lower())
            if normalized_key in EQUIPMENT_COLLECTION_KEYS:
                if isinstance(value, dict):
                    add_equipment_record(value)
                    for child_key, child in value.items():
                        if isinstance(child, dict) and extract_equipment_record_id(child) is None:
                            child = {"id": str(child_key), **child}
                        add_equipment_record(child)
                elif isinstance(value, list):
                    for child in value:
                        add_equipment_record(child)
        for key in ("WorkoutStore", "workoutStore", "store", "data", "plan", "metadata"):
            if key in node:
                visit_container(node[key])

    if include_root_records:
        add_root_equipment_records(payload)
    visit_container(payload)
    return lookup


def extract_equipment_record_id(record: dict[str, Any]) -> str | None:
    for key in ("id", "equipmentId", "equipment_id", "uuid"):
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def extract_exercise_equipment_name(
    node: dict[str, Any],
    equipment_by_id: dict[str, dict[str, Any]],
) -> str | None:
    for key in ("equipmentName", "equipment_name", "equipmentDisplayName", "primaryEquipmentName"):
        value = node.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    equipment = node.get("equipment")
    if isinstance(equipment, dict):
        equipment_label = extract_equipment_record_search_label(equipment)
        if equipment_label:
            return equipment_label
    equipment_id = extract_exercise_equipment_id(node)
    if equipment_id is not None:
        equipment_record = equipment_by_id.get(equipment_id)
        if equipment_record is not None:
            equipment_label = extract_equipment_record_search_label(equipment_record)
            if equipment_label:
                return equipment_label
    exercise = node.get("exercise")
    if isinstance(exercise, dict):
        return extract_exercise_equipment_name(exercise, equipment_by_id)
    return None


def extract_exercise_equipment_id(node: dict[str, Any]) -> str | None:
    for key in ("equipmentId", "equipment_id", "primaryEquipmentId"):
        value = node.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    exercise = node.get("exercise")
    if isinstance(exercise, dict):
        return extract_exercise_equipment_id(exercise)
    return None


def extract_equipment_record_search_label(record: dict[str, Any]) -> str | None:
    for key in ("type", "equipmentType", "kind"):
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            label = normalize_equipment_type_search_prefix(value)
            if label:
                return label
    for key in ("name", "label", "displayName"):
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            label = normalize_equipment_search_prefix(value)
            if label:
                return label
    return None


def normalize_equipment_type_search_prefix(equipment_type: str | None) -> str | None:
    if equipment_type is None:
        return None
    cleaned = re.sub(r"[_-]+", " ", str(equipment_type)).strip()
    if not cleaned:
        return None
    normalized = normalize_exercise_name(cleaned)
    compact = re.sub(r"[^a-z0-9]+", "", cleaned.lower())
    if normalized in BODYWEIGHT_EQUIPMENT_NAMES or compact in {"bodyweight", "none", "noequipment"}:
        return None
    return EQUIPMENT_PREFIX_BY_TYPE.get(compact) or EQUIPMENT_PREFIX_BY_TYPE.get(normalized.replace(" ", ""))


def equipment_qualified_exercise_name(name: str, equipment_name: str | None) -> str:
    exercise_name = name.strip()
    equipment_prefix = normalize_equipment_search_prefix(equipment_name)
    if not exercise_name or not equipment_prefix:
        return exercise_name
    exercise_normalized = normalize_exercise_name(exercise_name)
    exercise_terms = set(exercise_normalized.split())
    if any(
        exercise_normalized.startswith(f"{prefix} ")
        or exercise_normalized == prefix
        or prefix in exercise_terms
        for prefix in equipment_prefix_normalized_variants(equipment_prefix)
    ):
        return exercise_name
    return f"{equipment_prefix} {exercise_name}"


def normalize_equipment_search_prefix(equipment_name: str | None) -> str | None:
    if equipment_name is None:
        return None
    cleaned = re.sub(r"[_-]+", " ", str(equipment_name)).strip()
    if not cleaned:
        return None
    normalized = normalize_exercise_name(cleaned)
    compact = re.sub(r"[^a-z0-9]+", "", cleaned.lower())
    if normalized in BODYWEIGHT_EQUIPMENT_NAMES or compact in {"bodyweight", "none", "noequipment"}:
        return None
    mapped = EQUIPMENT_PREFIX_BY_TYPE.get(compact)
    if mapped:
        return mapped
    mapped = EQUIPMENT_PREFIX_BY_TYPE.get(normalized.replace(" ", ""))
    if mapped:
        return mapped
    return " ".join(part.capitalize() for part in normalized.split())


def equipment_prefix_normalized_variants(equipment_prefix: str) -> set[str]:
    normalized = normalize_exercise_name(equipment_prefix)
    variants = {normalized}
    if normalized.endswith("s"):
        variants.add(normalized[:-1])
    else:
        variants.add(f"{normalized}s")
    if normalized == "dumbbell":
        variants.add("db")
    if normalized == "barbell":
        variants.add("bb")
    if normalized == "weighted":
        variants.update({"weight vest", "weighted vest", "weightvest"})
    return {variant for variant in variants if variant}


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


def extract_exercise_name(node: dict[str, Any]) -> str | None:
    for key in ("exerciseName", "name", "title"):
        value = node.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    exercise = node.get("exercise")
    if isinstance(exercise, dict):
        return extract_exercise_name(exercise)
    return None


def extract_source_exercise_name(node: dict[str, Any]) -> str | None:
    for key in ("sourceExerciseName", "originalExerciseName", "planExerciseName"):
        value = node.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    exercise = node.get("exercise")
    if isinstance(exercise, dict):
        return extract_source_exercise_name(exercise)
    return None


def extract_equipment_qualified_exercise_name(node: dict[str, Any]) -> str | None:
    for key in ("equipmentQualifiedExerciseName", "qualifiedExerciseName"):
        value = node.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    exercise = node.get("exercise")
    if isinstance(exercise, dict):
        return extract_equipment_qualified_exercise_name(exercise)
    return None


def extract_exercise_id(node: dict[str, Any]) -> str | None:
    for key in ("exerciseId", "id", "uuid"):
        value = node.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    exercise = node.get("exercise")
    if isinstance(exercise, dict):
        return extract_exercise_id(exercise)
    return None


def normalize_exercise_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug or "exercise"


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


def resolved_vision_chunk_review_limit(settings: YouTubeRankingSettings) -> int | None:
    value = settings.vision_max_chunks_per_candidate
    if value is None or value <= 0:
        return None
    return max(1, value)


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


def truncate_text(value: str, limit: int) -> str | None:
    text = re.sub(r"\s+", " ", value).strip()
    if not text:
        return None
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "..."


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


def clamp_score(score: float) -> float:
    return max(0.0, min(1.0, score))


def round_elapsed(seconds: float) -> float:
    return round(max(0.0, seconds), 3)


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


def callable_accepts_keyword(callback: Callable[..., Any], keyword: str) -> bool:
    try:
        signature = inspect.signature(callback)
    except (TypeError, ValueError):
        return False
    for parameter in signature.parameters.values():
        if parameter.kind == inspect.Parameter.VAR_KEYWORD:
            return True
        if parameter.name == keyword:
            return True
    return False


def _single_dumbbell_policy(exercise: ExerciseEntry) -> int:
    from .contract_authority import shared_dumbbell_hold
    return 4 if shared_dumbbell_hold(exercise.motion_context) else 3


def single_dumbbell_naming_requirement(exercise_name: str, context=None) -> str:
    from .contract_authority import shared_dumbbell_hold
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


def normalize_bilateral_execution(value: Any) -> dict[str, str]:
    """Validate canonical technique intent, independent of observed source symmetry."""
    allowed = {"arms": {"mirrored", "unconstrained"}, "legs": {"mirrored", "unconstrained"},
               "torso": {"sagittal", "unconstrained"},
               "stance": {"stationary_bilateral", "unconstrained"}}
    if (not isinstance(value, dict) or any(
            group not in allowed or not isinstance(mode, str) or mode not in allowed[group]
            for group, mode in value.items())):
        raise ValueError(
            "bilateralExecution requires mirrored/unconstrained arms or legs, "
            "sagittal/unconstrained torso, or stationary_bilateral/unconstrained stance")
    return dict(value)


def normalize_demonstration_members(value: Any) -> dict[str, Any]:
    """Validate definition-owned member intent; this is intent, not evidence."""
    if not isinstance(value, dict) or set(value) != {"members", "semantics"}:
        raise ValueError("demonstrationMembers requires members and semantics")
    semantics = value.get("semantics")
    members = value.get("members")
    if semantics != "performer_relative":
        raise ValueError("demonstration member semantics must be performer_relative")
    if not isinstance(members, list) or not members:
        raise ValueError("demonstration members must be nonempty")
    normalized = []
    seen = set()
    for member in members:
        if not isinstance(member, dict) or set(member) - {"id", "role", "playback", "startingHip"}:
            raise ValueError("demonstration member fields are invalid")
        identifier, role, playback = (member.get(key) for key in ("id", "role", "playback"))
        if (not isinstance(identifier, str) or not identifier.strip() or identifier in seen
                or role not in {"primary", "left", "right", "alternating", "other"}
                or playback not in {"loop", "once", "hold"}):
            raise ValueError("demonstration member identity, role or playback is invalid")
        starting_hip = member.get("startingHip")
        if starting_hip is not None and starting_hip not in {"left", "right"}:
            raise ValueError("startingHip must be performer-relative left or right")
        seen.add(identifier)
        normalized.append({"id": identifier, "role": role, "playback": playback,
                           **({"startingHip": starting_hip} if starting_hip else {})})
    return {"semantics": semantics, "members": normalized}


_BODY_SUPPORT_CENTER_REGIONS = {"pelvis", "upper_back", "head"}
_BODY_SUPPORT_SIDES = {"left", "right", "both", "either", "center"}
_BODY_SUPPORT_CONTACT_MODES = {"stationary", "sliding", "rolling"}
_BODY_SUPPORT_REGION_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
_BODY_SUPPORT_SURFACES = {
    "any", "external_anchor", "fixed_bar", "floor", "bench", "seat", "wall",
    "other", "ground", "raised_surface", "moving_implement",
}
_BODY_SUPPORT_PROJECTION_AUTHORITY = "definition_projection"
_BODY_SUPPORT_DISCOVERY_HINTS_FIELD = "bodySupportDiscoveryHints"
_BODY_SUPPORT_PROJECTION_AUTHORITY_FIELD = "bodySupportDiscoveryHintsAuthority"
_BODY_SUPPORT_PROJECTION_DIGEST_FIELD = "bodySupportDiscoveryHintsDefinitionDigest"


def normalize_body_support_requirements(value: Any) -> dict[str, list[dict[str, str]]] | None:
    """Validate definition-owned support contacts without interpreting prose."""
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) - {"required", "prohibited"}:
        return None
    normalized: dict[str, list[dict[str, str]]] = {"required": [], "prohibited": []}
    for disposition in normalized:
        entries = value.get(disposition, [])
        if not isinstance(entries, list):
            return None
        for entry in entries:
            if not isinstance(entry, dict) or set(entry) - {"region", "side", "surface", "contactMode"}:
                return None
            raw_region_value = entry.get("region")
            if not isinstance(raw_region_value, str):
                return None
            raw_region = raw_region_value.strip().casefold().replace(" ", "_")
            region = {"feet": "foot", "hands": "hand", "ankles": "ankle", "knees": "knee"}.get(raw_region, raw_region)
            if not _BODY_SUPPORT_REGION_PATTERN.fullmatch(region):
                return None
            side = str(entry.get("side") or "").strip().casefold()
            if not side:
                side = "center" if region in {"pelvis", "upper_back", "head"} else (
                    "both" if raw_region in {"feet", "hands", "ankles", "knees"} else "either"
                )
            surface_value = entry.get("surface")
            surface = str(surface_value or "any").strip().casefold().replace(" ", "_")
            if (side not in _BODY_SUPPORT_SIDES or surface not in _BODY_SUPPORT_SURFACES):
                return None
            if (region in {"ankle", "foot", "knee", "hand", *_BODY_SUPPORT_CENTER_REGIONS}
                    and ((region in _BODY_SUPPORT_CENTER_REGIONS) != (side == "center"))):
                return None
            item = {"region": region, "side": side}
            if surface != "any":
                item["surface"] = surface
            if "contactMode" in entry:
                contact_mode = entry["contactMode"]
                if not isinstance(contact_mode, str):
                    return None
                contact_mode = contact_mode.strip().casefold()
                if contact_mode not in _BODY_SUPPORT_CONTACT_MODES:
                    return None
                item["contactMode"] = contact_mode
            normalized[disposition].append(item)
    return normalized


def exercise_motion_context_action_definition(context: Any) -> dict[str, Any] | None:
    """Read only an explicitly structured target definition supplied with the exercise."""
    if not isinstance(context, dict):
        return None
    definition = context.get("exerciseDefinition")
    if not isinstance(definition, dict):
        return None
    defining_action = explicit_contract_text_value(definition.get("definingAction"))
    completion_mode = normalize_exercise_completion_mode(definition.get("completionMode"))
    if not defining_action or completion_mode is None:
        return None
    result: dict[str, Any] = {
        "definingAction": complete_contract_description(defining_action, 512),
        "completionMode": completion_mode,
        "actionDefinitionStatus": "defined",
    }
    result["variantQualifiers"] = cleaned_contract_string_list(
        definition.get("variantQualifiers"), limit=6, item_limit=120,
    )
    if "demonstrationMembers" in definition:
        try:
            result["demonstrationMembers"] = normalize_demonstration_members(
                definition["demonstrationMembers"])
        except ValueError:
            return None
        result["demonstrationMembersAuthority"] = "structured_definition"
    if "bodySupportRequirements" in definition:
        requirements = normalize_body_support_requirements(definition["bodySupportRequirements"])
        if requirements is None:
            raise ValueError("exercise definition bodySupportRequirements is invalid")
        result["bodySupportRequirements"] = requirements
    if "bilateralExecution" in definition:
        try:
            result["bilateralExecution"] = normalize_bilateral_execution(definition["bilateralExecution"])
        except ValueError:
            return None
        result["bilateralExecutionAuthority"] = "structured_definition"
    required_phases = normalize_required_phase_labels(definition.get("requiredPhases"))
    if required_phases:
        result["requiredPhases"] = required_phases
        result["requiredPhasesAuthority"] = "structured_definition"
    return result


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


def _project_reviewed_action(contract):
    """Apply the same definition precedence to newly generated and cached proposals."""
    from .contract_authority import shared_dumbbell_hold
    context = contract.get("motionContext") or {}
    definition = context.get("exerciseDefinition") or {}
    if shared_dumbbell_hold(context):
        contract.update(handRelationship="rigid_pair", implementSupportMode="hands_only")
    if (definition.get("completionMode") == "alternating_pair"
            and not definition.get("requiredPhases")
            and contract.get("requiredPhasesAuthority") == "contract_proposal"):
        contract.pop("requiredPhases", None)
        contract.pop("movementTopology", None)
        contract["requiredPhasesAuthority"] = "unresolved"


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


def exercise_motion_action_definition_review_reason(contract: dict[str, Any] | None) -> str | None:
    """Return a review reason when a known discrete target lacks trusted action semantics."""
    if not isinstance(contract, dict):
        return None
    completion_mode = normalize_exercise_completion_mode(contract.get("completionMode"))
    if completion_mode not in {"return_to_start", "distinct_end_state", "alternating_pair"}:
        return None
    trusted = exercise_motion_action_definition_is_trusted(contract)
    action = explicit_contract_text_value(contract.get("definingAction"))
    phases = normalize_required_phase_labels(contract.get("requiredPhases"))
    status = str(contract.get("actionDefinitionStatus") or "").strip().casefold()
    complete = bool(action or phases) and status != "uncertain"
    if (
        normalize_exercise_movement_type(contract.get("movementType")) == "transition_sequence"
        and len(phases) < 2
    ):
        return "target_action_phase_graph_unresolved"
    return None if trusted and complete else "target_action_definition_unresolved"


def exercise_motion_action_definition_is_trusted(contract: dict[str, Any] | None) -> bool:
    if not isinstance(contract, dict):
        return False
    return bool(
        contract.get("actionDefinitionAuthority") in {"structured_definition", "trusted"}
        or str(contract.get("authority") or "").casefold() == "explicit"
        or str(contract.get("source") or "").casefold()
        in {"exercise_definition", "user", "manual", "library"}
    )


def exercise_motion_contract_uses_candidate_evidence(contract: dict[str, Any]) -> bool:
    """Recognize legacy video-derived contracts at every contract admission boundary."""
    return (
        contract.get("source") in {"support_mode_correction", "source_observed_completion_boundary"}
        or "supportModeCorrection" in contract
        or "completionBoundaryCorrection" in contract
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


def normalize_exercise_movement_type(value: Any) -> str | None:
    text = re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().casefold()).strip("_")
    aliases = {
        "rep": "repetition",
        "reps": "repetition",
        "single_rep": "repetition",
        "full_rep": "repetition",
        "cycle": "cyclic",
        "full_cycle": "cyclic",
        "static_hold": "hold",
        "isometric": "hold",
        "loaded_carry": "carry",
        "transition": "transition_sequence",
        "transition_sequence": "transition_sequence",
        "sequence": "transition_sequence",
    }
    text = aliases.get(text, text)
    return text if text in {"repetition", "cyclic", "hold", "carry", "transition_sequence", "unknown"} else None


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


def normalize_exercise_completion_mode(value: Any) -> str | None:
    text = re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().casefold()).strip("_")
    aliases = {
        "return": "return_to_start",
        "returns_to_start": "return_to_start",
        "full_return": "return_to_start",
        "loop": "return_to_start",
        "loopable": "return_to_start",
        "one_way": "distinct_end_state",
        "one_way_transition": "distinct_end_state",
        "distinct_finish": "distinct_end_state",
        "end_state": "distinct_end_state",
        "hold": "stable_hold",
        "static_hold": "stable_hold",
        "isometric": "stable_hold",
        "carry": "active_travel",
        "travel": "active_travel",
        "locomotion": "active_travel",
        "cycle": "representative_cycle",
        "cyclic": "representative_cycle",
        "representative_rep": "representative_cycle",
        "alternating": "alternating_pair",
        "left_right_pair": "alternating_pair",
    }
    text = aliases.get(text, text)
    allowed = {
        "return_to_start",
        "distinct_end_state",
        "stable_hold",
        "active_travel",
        "representative_cycle",
        "alternating_pair",
    }
    return text if text in allowed else None


EXERCISE_POSE_CONSTRAINT_VALUES = {
    "supportMode": {"standing", "seated", "lying", "kneeling", "hanging", "any"},
    "handHeight": {"above_head", "shoulder_chest", "hip", "below_hips", "any"},
    "torsoOrientation": {"upright", "hinged", "horizontal", "any"},
    "kneeState": {"extended", "flexed", "deep_flexion", "any"},
    "stance": {"narrow", "shoulder_width", "wide", "split", "any"},
}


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


def first_contract_value(payload: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key not in payload:
            continue
        value = payload.get(key)
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        if isinstance(value, (list, dict)) and not value:
            continue
        return value
    return None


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


def synthesize_exercise_motion_advisory_text(payload: dict[str, Any]) -> str:
    valid_start = cleaned_contract_string(
        first_contract_value(payload, "validStartState", "requiredStartPosture", "startState", "source"),
        220,
    )
    valid_end = cleaned_contract_string(
        first_contract_value(payload, "validEndState", "requiredEndPosture", "endState", "finishState"),
        220,
    )
    required_phases = cleaned_contract_string_list(
        first_contract_value(payload, "requiredPhases", "phases", "completePhases"),
        limit=6,
        item_limit=180,
    )
    boundary_rule = cleaned_contract_string(first_contract_value(payload, "boundaryRule", "boundary"), 260)
    excluded = cleaned_contract_string_list(
        first_contract_value(payload, "excludedSetupOrCleanup", "excludedSetupCleanup", "rejectSetupCleanup"),
        limit=8,
        item_limit=120,
    )
    wrong_variants = cleaned_contract_string_list(
        first_contract_value(payload, "commonWrongVariants", "wrongVariants", "rejectIf"),
        limit=8,
        item_limit=120,
    )
    notes = cleaned_contract_string_list(
        first_contract_value(payload, "reviewNotes", "notes"),
        limit=4,
        item_limit=160,
    )

    lines: list[str] = []
    if valid_start:
        lines.append(f"Source: {valid_start}")
    complete_parts = list(required_phases)
    if valid_end:
        complete_parts.append(f"finish/end state: {valid_end}")
    if complete_parts:
        lines.append(f"Complete: {'; '.join(complete_parts)}")
    if boundary_rule:
        lines.append(f"Boundary: {boundary_rule}")
    elif excluded:
        lines.append(f"Boundary: Exclude {'; '.join(excluded)} before or after the exercise action.")
    reject_parts = [*wrong_variants, *excluded]
    if reject_parts:
        lines.append(f"Reject: {'; '.join(reject_parts)}")
    if notes:
        lines.append(f"Notes: {'; '.join(notes)}")
    return cleaned_contract_advisory_text("\n".join(lines))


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
    from .equipment_constraints import HAND_RELATIONSHIPS, normalized_equipment_relationships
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


EXERCISE_MOTION_CONTRACT_POLICY_VERSION = 39
EXERCISE_MOTION_CONTRACT_CACHE_VERSION = 16


def canonicalize_exercise_motion_context(context: dict[str, Any] | None) -> dict[str, Any] | None:
    """Normalize approval timestamps for semantic identities without changing receipt hashes."""
    if not isinstance(context, dict):
        return context
    result = deepcopy(context)
    definition = result.get("exerciseDefinition")
    review = definition.get("review") if isinstance(definition, dict) else None
    approved_at = review.get("approvedAtUtc") if isinstance(review, dict) else None
    if isinstance(approved_at, str):
        try:
            parsed = datetime.fromisoformat(approved_at.replace("Z", "+00:00"))
            if parsed.utcoffset() is not None:
                review["approvedAtUtc"] = parsed.astimezone(timezone.utc).isoformat()
        except ValueError:
            pass
    return result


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


EXERCISE_MOTION_CONTRACT_PROMPT_FIELD_KEYS = (
    "contractPolicyVersion",
    "contractScope",
    "motionContext",
    "movementType",
    "groundContactMode",
    "completionMode",
    "requiresReturnToStart",
    "definingAction",
    "variantQualifiers",
    "bilateralExecution",
    "bilateralExecutionAuthority",
    "validStartState",
    "validEndState",
    "startPoseConstraints",
    "endPoseConstraints",
    "requiredPhases",
    "actionDefinitionStatus",
    "actionDefinitionAuthority",
    "primaryMovingRegions",
    "referenceRegions",
    "mustBeVisibleRegions",
    "handRelationship",
    "implementSupportMode",
    "bodySupportRequirements",
    "allowedExerciseTransitions",
    "excludedSetupOrCleanup",
    "boundaryRule",
    "commonWrongVariants",
    "reviewNotes",
    "observableMotionSpec",
    "movementTopology",
)


def cleaned_contract_string(value: Any, limit: int) -> str:
    text = readable_contract_value(value).strip()
    return truncate_text(text, limit) or ""


def explicit_contract_text_value(value: Any) -> str | None:
    """Read prose only from a string or an explicitly named label/description."""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in ("label", "description"):
            text = value.get(key)
            if isinstance(text, str) and text.strip():
                return text
    return None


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


def readable_contract_value(value: Any) -> str:
    if isinstance(value, dict):
        parts = []
        for key, nested_value in value.items():
            nested_text = readable_contract_value(nested_value).strip()
            if not nested_text:
                continue
            label = re.sub(r"(?<!^)(?=[A-Z])", " ", str(key)).replace("_", " ").strip()
            parts.append(f"{label}: {nested_text}")
        return ", ".join(parts)
    if isinstance(value, (list, tuple)):
        return "; ".join(
            text for item in value if (text := readable_contract_value(item).strip())
        )
    return str(value or "").replace("_", " ")


def cleaned_contract_advisory_text(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    fence_match = re.match(
        r"^```(?:text|markdown|md)?\s*(.*?)\s*```$",
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if fence_match:
        text = fence_match.group(1).strip()
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<\|/?(?:channel|message|constrain|end)\|?>", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"</?(?:channel|message|constrain|end)\|>", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\b(?:analysis|thought|final)\s*<channel\|>", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"^\s*(?:analysis|thought|final)\b[:\s-]*", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    lines = [line.strip() for line in text.splitlines()]
    text = "\n".join(line for line in lines if line).strip()
    if not text:
        return ""
    if len(text) <= EXERCISE_MOTION_CONTRACT_TEXT_LIMIT:
        return text
    return text[: EXERCISE_MOTION_CONTRACT_TEXT_LIMIT - 1].rstrip() + "..."


def cleaned_contract_string_list(value: Any, *, limit: int, item_limit: int) -> list[str]:
    if isinstance(value, str):
        raw_items: Iterable[Any] = [value]
    elif isinstance(value, list):
        raw_items = value
    else:
        raw_items = []
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        text = cleaned_contract_string(item, item_limit)
        key = text.casefold()
        if text and key not in seen:
            cleaned.append(text)
            seen.add(key)
        if len(cleaned) >= limit:
            break
    return cleaned


def complete_contract_description(value: Any, limit: int) -> str:
    """Reject excessive prose instead of silently deleting movement evidence."""
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if len(text) > limit:
        raise ValueError(f"Movement description is too long (maximum {limit} characters).")
    return text


def normalize_required_phase_labels(value: Any) -> list[str]:
    """Recover concise phase labels from common small-model schema leakage."""
    normalized: list[str] = []
    raw_phases = [value] if isinstance(value, str) else value if isinstance(value, list) else []
    for item in raw_phases[:8]:
        raw_phase = explicit_contract_text_value(item)
        if raw_phase is None:
            continue
        raw_phase = complete_contract_description(raw_phase, 512)
        phase = raw_phase.strip()
        description_match = re.search(
            r"(?:^|\b)description\s*:\s*(.+)$", phase, flags=re.IGNORECASE
        )
        if description_match:
            phase = description_match.group(1).strip()
        phase = re.sub(
            r"^(?:phase\s*)?(?:name|label)\s*:\s*", "", phase, flags=re.IGNORECASE
        ).strip()
        phase = phase.rstrip(".\u2026 ")
        if not phase or "..." in phase or "\u2026" in phase:
            continue
        if phase.casefold() not in {item.casefold() for item in normalized}:
            normalized.append(phase)
    return normalized


GENERIC_EXERCISE_MOTION_CONTRACT_PHRASES = (
    "a stable exercise posture immediately before one complete repetition",
    "move away from the start posture through the exercise action",
    "reach a clear turning point",
    "return through the exercise action to the start posture",
)
ANATOMICALLY_INVALID_CONTRACT_PHRASES = (
    "standing on hands",
    "standing on knees",
)


def exercise_motion_contract_identity_issues(
    contract: dict[str, Any], *, exercise: ExerciseEntry | None = None
) -> list[str]:
    """Reject explicit identity conflicts, without guessing missing movement requirements."""
    name = (exercise.name if exercise is not None else str(contract.get("exerciseName") or "")).casefold()
    start = str(contract.get("validStartState") or "").casefold()
    constraints = contract.get("startPoseConstraints")
    support = str(constraints.get("supportMode") or "") if isinstance(constraints, dict) else ""
    posture_terms = {"standing", "kneeling", "seated", "lying", "hanging"}
    named_postures = {term for term in posture_terms if re.search(rf"\b{term}\b", name)}
    issues = []
    # Names describing transitions (e.g. kneeling to standing) do not prescribe
    # one fixed support state. End postures can also legitimately differ.
    if len(named_postures) == 1:
        expected = next(iter(named_postures))
        explicit_start = {term for term in posture_terms if re.match(rf"^{term}\b", start)}
        if (support in posture_terms and support != expected) or explicit_start - {expected}:
            issues.append(f"exercise identity requires {expected} start support but contract describes {support or start}")
    equipment_terms = {"barbell", "dumbbell", "kettlebell"}
    named_equipment = {term for term in equipment_terms if re.search(rf"\b{term}s?\b", name)}
    context = exercise.motion_context if exercise is not None else contract.get("motionContext")
    primary_equipment = context.get("primaryEquipment") if isinstance(context, dict) else None
    if isinstance(primary_equipment, dict):
        equipment_text = " ".join(
            str(primary_equipment.get(key) or "") for key in ("name", "type")
        ).casefold()
        named_equipment.update(
            term for term in equipment_terms if re.search(rf"\b{term}s?\b", equipment_text)
        )
    # Only diagnose an explicitly different implement, never infer non-use from
    # an omitted word or treat accessories as interchangeable with the implement.
    state_text = " ".join([start, str(contract.get("validEndState") or ""), *map(str, contract.get("requiredPhases") or [])]).casefold()
    # A receiving stance distinguishes jerk variants regardless of implement.
    # Do not apply this to unspecified jerks or to exercises that name a split.
    if re.search(r"\b(?:push|power|squat) jerk\b", name) and not re.search(r"\bsplit\b", name):
        if re.search(r"\b(?:in(?:to)? a split|split stance|split catch)\b", state_text):
            issues.append("exercise variant requires a non-split receiving stance, but contract requires a split catch; preserve the named jerk variant")
    described_equipment = {term for term in equipment_terms if re.search(rf"\b{term}s?\b", state_text)}
    if len(named_equipment) == 1 and described_equipment and not named_equipment & described_equipment:
        issues.append(f"exercise identity requires {next(iter(named_equipment))} but contract describes {', '.join(sorted(described_equipment))}")
    return issues


def exercise_motion_contract_quality_issues(
    contract: dict[str, Any] | None, *, exercise: ExerciseEntry | None = None
) -> list[str]:
    if not isinstance(contract, dict):
        return []
    topology = contract.get("movementTopology")
    topology_text = json.dumps(topology, ensure_ascii=False) if isinstance(topology, dict) else ""
    contract_text = " ".join(
        (
            str(contract.get("advisoryText") or ""),
            str(contract.get("validStartState") or ""),
            str(contract.get("validEndState") or ""),
            topology_text,
        )
    ).casefold()
    topology_start_state = topology.get("startState") if isinstance(topology, dict) else None
    topology_end_state = topology.get("endState") if isinstance(topology, dict) else None
    posture_state_texts = [
        str(contract.get("validStartState") or "").casefold(),
        str(contract.get("validEndState") or "").casefold(),
        str(topology_start_state.get("label") or "").casefold()
        if isinstance(topology_start_state, dict)
        else "",
        str(topology_end_state.get("label") or "").casefold()
        if isinstance(topology_end_state, dict)
        else "",
    ]
    posture_text = " ".join(posture_state_texts)
    issues = exercise_motion_contract_identity_issues(contract, exercise=exercise)
    if (contract.get("contractScope") == "definition_only"
            or contract.get("actionDefinitionAuthority") == "structured_definition"):
        if (contract.get("bilateralExecutionAuthority") != "structured_definition"
                or not isinstance(contract.get("bilateralExecution"), dict)):
            issues.append("model execution intent needs an explicit reviewed bilateralExecution")
        else:
            try:
                normalize_bilateral_execution(contract["bilateralExecution"])
            except ValueError:
                issues.append("model execution intent contains invalid bilateralExecution modes")
    if contract.get("implementSupportMode") == "hands_only" and contract.get("handRelationship") in {
        "independent", "single", "none",
    }:
        issues.append("hands_only implement support requires rigid_pair hand relationship")
    target_name = exercise.name if exercise is not None else str(contract.get("exerciseName") or "")
    single_dumbbell_target = normalize_exercise_name(target_name).startswith("single dumbbell ")
    if single_dumbbell_target and re.search(
        r"\b(?:two|2)\s+dumbbells?\b|\bdumbbells?\s+in\s+(?:each|both)\s+hands\b|"
        r"\bone\s+dumbbell\s+in\s+each\s+hand\b|\b(?:each|both)\s+hands?\s+(?:holds?|holding)\s+(?:a|one)\s+dumbbell\b",
        contract_text,
    ):
        issues.append("Single Dumbbell contract describes more than one implement")
    from .contract_authority import shared_dumbbell_hold
    shared_hold = shared_dumbbell_hold(
        (exercise.motion_context if exercise is not None and exercise.motion_context else None)
        or (contract.get("motionContext") if isinstance(contract, dict) else None)
    )
    if shared_hold and contract.get("handRelationship") != "rigid_pair":
        issues.append("Reviewed two-handed dumbbell hold requires rigid_pair")
    if single_dumbbell_target and not shared_hold and (
        re.search(
            r"\b(?:two[ -]handed|both hands?|each hand)\b.{0,60}\b(?:grip|hold|use|move|press|row|curl|raise|extend|pull)\b.{0,40}\bdumbbell\b|"
            r"\b(?:grip|hold|use|move|press|row|curl|raise|extend|pull)\b.{0,40}\bdumbbell\b.{0,60}\b(?:with|in)\s+(?:both|two)\s+hands\b|"
            r"\bbilateral\b.{0,60}\bdumbbell\b|\bboth arms?\b.{0,60}\bdumbbell\b",
            contract_text,
        )
        or str(contract.get("handRelationship") or "").casefold() in {"rigid_pair", "independent"}
    ):
        issues.append("Single Dumbbell contract requires more than one working arm")
    if exercise_motion_contract_uses_candidate_evidence(contract):
        issues.append("candidate observations cannot define the requested exercise contract")
    issues += [
        f"anatomically invalid support phrase: {phrase}"
        for phrase in ANATOMICALLY_INVALID_CONTRACT_PHRASES
        if phrase in contract_text
    ]
    if all(
        re.search(pattern, posture_text)
        for pattern in (
            r"support\s*mode\s*:",
            r"hand\s*height\s*:",
            r"torso\s*orientation\s*:",
            r"knee\s*state\s*:",
        )
    ):
        issues.append("valid posture state repeats schema field labels instead of describing anatomy")
    if any(
        "supported by hands on floor" in state_text and "torso upright" in state_text
        for state_text in posture_state_texts
    ):
        issues.append("floor hand support contradicts an upright torso posture")
    if any(
        re.search(r"\bstanding\b", state_text)
        and re.search(r"\bkneel(?:ing|s|ed)?\b", state_text)
        for state_text in posture_state_texts
    ):
        issues.append("posture is described as both standing and kneeling")
    if "hinge at the hips" in contract_text and re.search(
        r"straight line.{0,80}(?:shoulders?.{0,40}(?:hips?.{0,40})?knees?|knees?.{0,40}(?:hips?.{0,40})?shoulders?)",
        contract_text,
    ):
        issues.append("hip hinge contradicts a straight shoulder-to-knee body line")
    completion_mode = normalize_exercise_completion_mode(contract.get("completionMode"))
    if completion_mode == "return_to_start":
        start_constraints = contract.get("startPoseConstraints")
        end_constraints = contract.get("endPoseConstraints")
        if (isinstance(start_constraints, dict) and isinstance(end_constraints, dict)
                and any(
                    start_constraints.get(key) != end_constraints.get(key)
                    for key in EXERCISE_POSE_CONSTRAINT_VALUES
                )):
            issues.append("return_to_start endpoint pose constraints disagree")
    phase_labels = cleaned_contract_string_list(
        contract.get("requiredPhases"),
        limit=8,
        item_limit=512,
    )
    phase_text = " ".join(phase_labels).casefold()
    if any(
        re.search(r"(?:^|\b)(?:phase\s*name|description)\s*:", phase.casefold())
        or "..." in phase
        or "…" in phase
        for phase in phase_labels
    ):
        issues.append("required phase contains schema labels or truncated text")
    if (
        normalize_exercise_movement_type(contract.get("movementType")) == "transition_sequence"
        and len(phase_labels) < 2
    ):
        issues.append("transition sequence requires an ordered phase graph")
    if completion_mode == "distinct_end_state":
        start_state = normalize_exercise_name(str(contract.get("validStartState") or ""))
        end_state = normalize_exercise_name(str(contract.get("validEndState") or ""))
        if start_state and start_state == end_state:
            issues.append("distinct_end_state contract has identical start and end states")
        if re.search(r"\b(return|returns|returned|back)\b.{0,60}\b(start|starting|initial)\b", phase_text):
            issues.append("distinct_end_state contract includes a return-to-start phase")
    return issues


def exercise_motion_contract_has_specific_topology(contract: dict[str, Any] | None) -> bool:
    if not isinstance(contract, dict):
        return False
    if contract.get("contractScope") == "definition_only":
        return False
    if int(contract.get("contractPolicyVersion") or 0) < EXERCISE_MOTION_CONTRACT_POLICY_VERSION:
        return False
    if contract.get("contractSimplification") == "generic_observable_return_cycle":
        return False
    if exercise_motion_contract_quality_issues(contract):
        return False
    for key in ("startPoseConstraints", "endPoseConstraints"):
        constraints = contract.get(key)
        if not isinstance(constraints, dict):
            return False
        if set(constraints) != set(EXERCISE_POSE_CONSTRAINT_VALUES):
            return False
        if any(
            str(constraints.get(field) or "") not in allowed
            for field, allowed in EXERCISE_POSE_CONSTRAINT_VALUES.items()
        ):
            return False
    topology = contract.get("movementTopology")
    if not isinstance(topology, dict):
        return False
    start_state = topology.get("startState")
    end_state = topology.get("endState")
    phases = topology.get("phases")
    if not isinstance(start_state, dict) or not isinstance(end_state, dict) or not isinstance(phases, list):
        return False
    labels = [
        str(start_state.get("label") or "").strip(),
        *[
            str(phase.get("label") or "").strip()
            for phase in phases
            if isinstance(phase, dict)
        ],
        str(end_state.get("label") or "").strip(),
    ]
    if len(labels) < 3 or any(not label for label in labels):
        return False
    normalized_labels = "\n".join(labels).casefold()
    if any(
        phrase in normalized_labels
        for phrase in GENERIC_EXERCISE_MOTION_CONTRACT_PHRASES
    ):
        return False
    movement_type = str(contract.get("movementType") or "").strip()
    if movement_type == "hold":
        return True
    observable_spec = normalize_observable_motion_spec(contract.get("observableMotionSpec"))
    if observable_spec is None or not observable_spec.get("primaryMovingRegions"):
        return False
    return not (
        observable_spec.get("primaryAxis") == "any"
        and observable_spec.get("motionPattern") == "other"
        and not observable_spec.get("referenceRegions")
    )


def exercise_motion_contract_is_usable(
    contract: dict[str, Any] | None, *, exercise: ExerciseEntry | None = None
) -> bool:
    return (
        isinstance(contract, dict)
        and contract.get("status") == "generated"
        and bool(cleaned_contract_advisory_text(contract.get("advisoryText")))
        and not exercise_motion_contract_quality_issues(contract, exercise=exercise)
        and (
            # Full exercise contracts include movement topology fields.
            exercise_motion_contract_has_specific_topology(contract)
            or (
                contract.get("contractScope") == "definition_only"
                and contract.get("contractPolicyVersion") == EXERCISE_MOTION_CONTRACT_POLICY_VERSION
                and normalize_exercise_movement_type(contract.get("movementType")) not in {None, "unknown"}
                and normalize_exercise_completion_mode(contract.get("completionMode")) is not None
                and isinstance(contract.get("observableMotionSpec"), dict)
                and bool(contract["observableMotionSpec"].get("primaryMovingRegions"))
            )
            # For some prefetch/caching flows (e.g. unit tests), we accept
            # minimal contracts that still carry query aliases.
            or (
                contract.get("contractScope") != "definition_only"
                and bool(contract.get("youtubeQueryAliases"))
            )
        )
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


def exercise_motion_contract_for_prompt(contract: dict[str, Any] | None) -> dict[str, Any] | None:
    if isinstance(contract, dict) and exercise_motion_contract_uses_candidate_evidence(contract):
        return None
    if not isinstance(contract, dict):
        return None
    projected = dict(contract)
    _project_reviewed_action(projected)
    if projected != contract:
        projected["advisoryText"] = synthesize_exercise_motion_advisory_text(projected)
    contract = projected
    advisory_text = cleaned_contract_advisory_text(contract.get("advisoryText"))
    if not advisory_text:
        return None
    prompt_contract: dict[str, Any] = {
        "exerciseName": contract.get("exerciseName"),
        "advisoryText": advisory_text,
    }
    for key in EXERCISE_MOTION_CONTRACT_PROMPT_FIELD_KEYS:
        value = contract.get(key)
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        if isinstance(value, (list, dict)) and not value:
            continue
        prompt_contract[key] = value
    support_requirements = normalize_body_support_requirements(
        contract.get("bodySupportRequirements")
    )
    support_regions = []
    if support_requirements is not None:
        support_visibility_regions = {
            "ankle": "feet",
            "foot": "feet",
            "hand": "hands",
            "head": "head",
            "knee": "knees",
            "pelvis": "hips",
            "upper_back": "torso",
        }
        support_regions = [
            support_visibility_regions[item["region"]]
            for disposition in ("required", "prohibited")
            for item in support_requirements[disposition]
        ]
    reference_regions = prompt_contract.get("referenceRegions")
    raw_visible_regions = prompt_contract.get("mustBeVisibleRegions")
    existing_visible_regions = (
        raw_visible_regions if isinstance(raw_visible_regions, list)
        else [raw_visible_regions] if isinstance(raw_visible_regions, str)
        else []
    )
    visible_regions = normalize_observable_motion_regions(
        [*support_regions, *(reference_regions if isinstance(reference_regions, list) else []),
         *existing_visible_regions], limit=8,
    )
    if visible_regions:
        prompt_contract["mustBeVisibleRegions"] = visible_regions
        observable_spec = prompt_contract.get("observableMotionSpec")
        if isinstance(observable_spec, dict):
            prompt_contract["observableMotionSpec"] = {
                **observable_spec,
                "mustBeVisibleRegions": visible_regions,
            }
    return prompt_contract


def exercise_motion_contract_prompt_sha256(contract: dict[str, Any] | None) -> str:
    """Hash the normalized contract identity used by source-selection clearance."""
    prompt_contract = exercise_motion_contract_for_prompt(contract)
    encoded = json.dumps(
        prompt_contract,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def exercise_motion_contract_prompt_identity_matches(
    left: dict[str, Any] | None,
    right: dict[str, Any] | None,
) -> bool:
    """Compare semantic prompt identities while ignoring generated source labels.

    The persisted prompt hash remains byte/structure-sensitive for receipt verification;
    this comparison omits approval receipt metadata and one-sided derived accessory
    enrichment, retaining approval state and every compiled motion requirement.
    """
    left_prompt = exercise_motion_contract_for_prompt(left)
    right_prompt = exercise_motion_contract_for_prompt(right)
    if left_prompt is None or right_prompt is None:
        return left_prompt == right_prompt

    provenance_sources = {
        "llm",
        "reused_candidate_contract",
        "bake_and_rank_llm",
        "migrated_definition_contract",
        "exercise_definition",
        "deterministic_fallback",
        "segment_detection_fallback",
        "baseline_fallback_after_deterministic_planning_failure",
    }

    def canonicalize(
        contract: dict[str, Any],
        prompt: dict[str, Any],
    ) -> dict[str, Any]:
        result = deepcopy(prompt)
        # Match the source prompt's projection; technique targets belong to fitting.
        result.pop("bilateralExecution", None)
        result.pop("bilateralExecutionAuthority", None)
        context = result.get("motionContext")
        if isinstance(context, dict) and isinstance(context.get("exerciseDefinition"), dict):
            context["exerciseDefinition"].pop("bilateralExecution", None)
            review = context["exerciseDefinition"].get("review")
            if isinstance(review, dict):
                # Approval state is admission authority; receipt metadata is not motion.
                for key in ("approvedAtUtc", "reviewArtifactSha256", "proposalContractSha256"):
                    review.pop(key, None)
        result["motionContext"] = canonicalize_exercise_motion_context(
            result.get("motionContext")
        )
        source = str(contract.get("source") or "").strip().casefold()
        advisory = result.get("advisoryText")
        if source in provenance_sources and isinstance(advisory, str):
            source_label = readable_contract_value(source).strip().casefold()
            first_line, separator, remainder = advisory.partition("\n")
            header = first_line.partition(":")
            if (
                separator
                and header[0].strip().casefold() == "source"
                and header[2].strip().casefold() == source_label
            ):
                result["advisoryText"] = remainder
        return result

    left_identity = canonicalize(left or {}, left_prompt)
    right_identity = canonicalize(right or {}, right_prompt)
    left_accessories = (left_identity.get("motionContext") or {}).get("requiredAccessories")
    right_accessories = (right_identity.get("motionContext") or {}).get("requiredAccessories")
    if isinstance(left_accessories, list) and isinstance(right_accessories, list):
        for left_item, right_item in zip(left_accessories, right_accessories):
            if (isinstance(left_item, dict) and isinstance(right_item, dict)
                    and left_item.get("id") and left_item.get("id") == right_item.get("id")
                    and left_item.get("type") == right_item.get("type")
                    and (("capabilities" in left_item) != ("capabilities" in right_item))):
                # Missing derived details may be enriched. Two explicit capability
                # sets remain authoritative, and all compiled requirements compare below.
                enriched = left_item if "capabilities" in left_item else right_item
                if isinstance(enriched.get("capabilities"), list):
                    enriched.pop("capabilities")
    return left_identity == right_identity


def exercise_motion_contract_prompt_body(prompt_contract: dict[str, Any]) -> str:
    from .contract_authority import contract_field_authority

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


def vision_payload_has_legacy_boundary_override(payload: Any) -> bool:
    """Boundary-only observations cannot establish exercise identity."""
    return isinstance(payload, dict) and bool(payload.get("sourceObservedBoundaryAuthoritative"))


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


EXERCISE_SUPPORT_MODE_TERMS = ("standing", "seated", "lying", "kneeling", "hanging")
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


def _discovery_answer(directory, identity, frames, prompt, max_tokens, ask):
    """Reuse a completed model answer only; scoring and contradiction checks run again."""
    from .review_questions import answer_question
    from .segment_detection import extract_json_object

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
        from .bake_and_rank import source_review_model_identity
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


class PreparedVisionReviewCancelled(RuntimeError):
    """An in-flight candidate stopped after another candidate satisfied the wave."""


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
    from .segment_detection import source_review_images as resolve_images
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


def _discovery_frames(render, extract):
    """Reuse only a complete, byte-verified set of exposures and its evidence."""
    from .ffmpeg_utils import resolve_ffmpeg_path
    from .stage_cache import cache_key, load_stage, save_stage
    from .source_work_receipts import stage_claim

    binary = resolve_ffmpeg_path()
    if not binary or not Path(binary).is_file() or not render["video_path"].is_file():
        return extract(**render)
    import cv2
    from .bake_and_rank import vlm_model_file_identity

    # Do not let a different plan overwrite files being scored by another turn.
    key = cache_key(
        {**render, "window": vars(render["window"]), "opencv": cv2.__version__,
         "ffmpeg": vlm_model_file_identity(Path(binary)), "policy": 1},
        [render["video_path"], Path(__file__).with_name("segment_detection.py")],
    )
    directory = render["output_dir"] / key[:24]
    count = render["frames_per_window"]
    frames = [directory / f"frame_{i+1:02d}.jpg" for i in range(count)]
    per_sheet = max(1, render["contact_sheet_frames_per_sheet"])
    sheets = [directory / f"contact_sheet_{i+1:02d}.jpg"
              for i in range((count + per_sheet - 1) // per_sheet)]
    outputs = [*frames, *sheets, directory / "contact_sheet_evidence.json"]
    checkpoint = directory / "render.json"
    with stage_claim(directory, "render"):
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




def parse_optional_bool_value(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        if value == 1:
            return True
        if value == 0:
            return False
    if isinstance(value, str):
        text = value.strip().lower()
        if text in {"true", "yes", "1"}:
            return True
        if text in {"false", "no", "0"}:
            return False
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
