"""Cached video trimming and compatibility exports for uncached operations."""
from __future__ import annotations

from pathlib import Path

from exercise_motion_pkg.ffmpeg_utils import (
    h264_codec_args,
    resolve_ffmpeg_path,
    resolve_ffprobe_path,
    retry_h264_codec_args,
)
from exercise_motion_pkg.infrastructure.video_primitives import (
    BasicVideoMetadata,
    _convert_video_to_webm_with_ffmpeg,
    _rotate_video_quarter_turn_with_opencv,
    _trim_video_with_ffmpeg,
    _trim_video_with_opencv,
    convert_video_to_webm,
    parse_float,
    parse_frame_rate,
    parse_int,
    read_basic_video_metadata,
    read_basic_video_metadata_with_ffprobe,
    rotate_video_quarter_turn,
)


def trim_video(
    *,
    source_path: Path,
    output_path: Path,
    start_seconds: float,
    end_seconds: float,
    target_fps: float | None = None,
) -> Path:
    from exercise_motion_pkg.caching.video_materialization_cache import (
        default_video_materialization_cache_dir,
        materialize_cached,
    )

    ffmpeg_path = resolve_ffmpeg_path()
    safe_start = max(0.0, float(start_seconds))
    safe_end = max(safe_start, float(end_seconds))
    normalized_target_fps = (
        float(target_fps)
        if target_fps is not None and float(target_fps) > 0.0
        else None
    )
    settings = {
        "policyVersion": 1,
        "operation": "trim_video",
        "startSeconds": safe_start,
        "endSeconds": safe_end,
        "targetFps": normalized_target_fps,
        "encoder": list(h264_codec_args()) if ffmpeg_path is not None else ["opencv", "mp4v"],
        "pixFmt": "yuv420p",
        "movflags": "+faststart",
    }

    def produce(destination: Path) -> None:
        if ffmpeg_path is not None:
            _trim_video_with_ffmpeg(
                source_path=source_path,
                output_path=destination,
                start_seconds=safe_start,
                end_seconds=safe_end,
                target_fps=normalized_target_fps,
                ffmpeg=ffmpeg_path,
            )
        else:
            _trim_video_with_opencv(
                source_path=source_path,
                output_path=destination,
                start_seconds=safe_start,
                end_seconds=safe_end,
                target_fps=normalized_target_fps,
            )

    return materialize_cached(
        source_path=source_path,
        output_path=output_path,
        settings=settings,
        cache_dir=default_video_materialization_cache_dir(output_path),
        producer=produce,
    )
