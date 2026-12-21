"""Sanitize downloaded and local video inputs while preserving verified frame clocks."""

from __future__ import annotations

import subprocess
from pathlib import Path

from exercise_motion_pkg.ffmpeg_utils import h264_codec_args, resolve_ffmpeg_path, retry_h264_codec_args


def sanitize_video_for_processing(video_path: Path) -> Path:
    """Re-encode/detox incoming video files to a clean local MP4 for downstream tooling."""
    return sanitize_downloaded_video(video_path)


def sanitize_downloaded_video(video_path: Path) -> Path:
    from exercise_motion_pkg.stage_cache import cache_key, load_stage, save_stage, stage_lock
    from exercise_motion_pkg.source_frame_clock import source_frame_clock_path_for_video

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
    from exercise_motion_pkg.source_frame_clock import (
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
    from exercise_motion_pkg.video_materialization_cache import MaterializationNotProduced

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
