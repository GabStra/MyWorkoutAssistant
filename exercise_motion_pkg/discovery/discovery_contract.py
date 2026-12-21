"""Exercise definitions, motion contract fields and source video preparation."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
from exercise_motion_pkg.ffmpeg_utils import ffmpeg_location_for_ytdlp
from exercise_motion_pkg.target_motion import (
    normalize_observable_motion_regions, normalize_observable_motion_spec,
)
from exercise_motion_pkg.youtube_sanitization import sanitize_downloaded_video
from functools import lru_cache
from pathlib import Path
from typing import Any

from exercise_motion_pkg.contracts.exercise_definition import (
    ANATOMICALLY_INVALID_CONTRACT_PHRASES, BODYWEIGHT_EQUIPMENT_NAMES, EQUIPMENT_COLLECTION_KEYS,
    EQUIPMENT_PREFIX_BY_TYPE, EXERCISE_MOTION_CONTRACT_POLICY_VERSION,
    EXERCISE_MOTION_CONTRACT_PROMPT_FIELD_KEYS, EXERCISE_MOTION_CONTRACT_TEXT_LIMIT,
    EXERCISE_POSE_CONSTRAINT_VALUES, ExerciseEntry, GENERIC_EXERCISE_MOTION_CONTRACT_PHRASES,
    NON_MOTION_EXERCISE_TYPES, REST_COMPONENT_TYPES, _BODY_SUPPORT_CENTER_REGIONS,
    _BODY_SUPPORT_CONTACT_MODES, _BODY_SUPPORT_REGION_PATTERN, _BODY_SUPPORT_SIDES,
    _BODY_SUPPORT_SURFACES, _project_reviewed_action, canonicalize_exercise_motion_context,
    cleaned_contract_advisory_text, cleaned_contract_string, cleaned_contract_string_list,
    complete_contract_description, equipment_prefix_normalized_variants,
    equipment_qualified_exercise_name, exercise_motion_action_definition_is_trusted,
    exercise_motion_action_definition_review_reason, exercise_motion_context_action_definition,
    exercise_motion_contract_for_prompt, exercise_motion_contract_has_specific_topology,
    exercise_motion_contract_identity_issues, exercise_motion_contract_is_usable,
    exercise_motion_contract_prompt_identity_matches, exercise_motion_contract_prompt_sha256,
    exercise_motion_contract_quality_issues, exercise_motion_contract_uses_candidate_evidence,
    explicit_contract_text_value, extract_equipment_lookup,
    extract_equipment_qualified_exercise_name, extract_equipment_record_id,
    extract_equipment_record_search_label, extract_exercise_equipment_id,
    extract_exercise_equipment_name, extract_exercise_id, extract_exercise_name,
    extract_source_exercise_name, first_contract_value, normalize_bilateral_execution,
    normalize_body_support_requirements, normalize_demonstration_members,
    normalize_equipment_search_prefix, normalize_equipment_type_search_prefix,
    normalize_exercise_completion_mode, normalize_exercise_movement_type, normalize_exercise_name,
    normalize_required_phase_labels, readable_contract_value, slugify,
    synthesize_exercise_motion_advisory_text, truncate_text,
)
from exercise_motion_pkg.infrastructure.workout_plan_reader import (
    extract_workout_plan_exercises, load_workout_plan_exercises,
)


YOUTUBE_REMOTE_COMPONENTS = ("ejs:github",)
YOUTUBE_FULL_DOWNLOAD_CLIENT_ATTEMPTS: tuple[str | None, ...] = (
    "android_vr",
    "web_embedded",
    "tv",
    None,
)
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


def youtube_node_runtime() -> str | None:
    # yt-dlp enables Deno by default, but needs explicit Node selection.
    return None if shutil.which("deno") else shutil.which("node")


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
