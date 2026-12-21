"""Verify video bytes and decoder timestamps against a source-frame receipt."""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
from contextlib import contextmanager
from contextvars import ContextVar
from fractions import Fraction
from functools import wraps
from typing import Any

from ..ffmpeg_utils import resolve_ffmpeg_path, resolve_ffprobe_path
from .video_primitives import read_basic_video_metadata


SOURCE_FRAME_CLOCK_SCHEMA_VERSION = 2
_SOURCE_CLOCK_DECODE_CACHE = ContextVar('source_clock_decode_cache', default=None)
_ORIGINAL_BASIC_VIDEO_METADATA = read_basic_video_metadata


@contextmanager
def _verified_clock_decode_scope():
    """Reuse decoded evidence only inside one owning fit invocation."""
    if _SOURCE_CLOCK_DECODE_CACHE.get() is not None:
        yield
        return
    token = _SOURCE_CLOCK_DECODE_CACHE.set({})
    try:
        yield
    finally:
        _SOURCE_CLOCK_DECODE_CACHE.reset(token)


def reuse_verified_clock_decodes(function):
    """Scope immutable video-decoder evidence without caching validation."""
    @wraps(function)
    def wrapped(*args, **kwargs):
        with _verified_clock_decode_scope():
            return function(*args, **kwargs)
    return wrapped


def _reuse_decoded_clock_result(function):
    """Cache successful decoder output only for the same freshly hashed bytes."""
    @wraps(function)
    def wrapped(video_path, *, video_role):
        cache = _SOURCE_CLOCK_DECODE_CACHE.get()
        if cache is None:
            return function(video_path, video_role=video_role)
        path = Path(video_path).expanduser().resolve()
        try:
            digest = sha256_file(path)
            tools = []
            for value in (resolve_ffprobe_path(), resolve_ffmpeg_path()):
                if value is None:
                    tools.append(None)
                else:
                    resolved = Path(value).expanduser().resolve()
                    stat = resolved.stat()
                    tools.append((str(resolved), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
        except (OSError, ValueError):
            return function(video_path, video_role=video_role)
        key = (function.__name__, str(path), digest, video_role, tuple(tools))
        if key not in cache:
            rows, time_base = function(video_path, video_role=video_role)
            cache[key] = (tuple(rows), time_base)
        rows, time_base = cache[key]
        return list(rows), time_base
    return wrapped


def _read_verified_clock_metadata(video_path):
    """Reuse successful ffprobe output for identical bytes inside one fit.

    This never caches a receipt verdict or an OpenCV fallback. Callers still
    recheck the current file hashes, receipt fields and decoder identity.
    """
    cache = _SOURCE_CLOCK_DECODE_CACHE.get()
    if cache is None or read_basic_video_metadata is not _ORIGINAL_BASIC_VIDEO_METADATA:
        return read_basic_video_metadata(video_path)
    from . import video_primitives as video_utils

    try:
        path = Path(video_path).expanduser().resolve()
        binary = video_utils.resolve_ffprobe_path()
        if binary is None:
            return read_basic_video_metadata(video_path)
        resolved = Path(binary).expanduser().resolve()
        stat = resolved.stat()
        key = ('ffprobe_metadata', str(path), sha256_file(path), str(resolved),
               stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
    except (OSError, ValueError):
        return read_basic_video_metadata(video_path)
    if key not in cache:
        metadata = video_utils.read_basic_video_metadata_with_ffprobe(path)
        if metadata is None:
            return read_basic_video_metadata(video_path)
        try:
            after = resolved.stat()
            if (sha256_file(path) != key[2]
                    or video_utils.resolve_ffprobe_path() != binary
                    or (after.st_size, after.st_mtime_ns, after.st_ctime_ns) != key[4:]):
                return read_basic_video_metadata(video_path)
        except OSError:
            return read_basic_video_metadata(video_path)
        cache[key] = metadata
    return cache[key]


def source_frame_clock_path_for_video(video_path: Path) -> Path:
    return video_path.with_suffix(".source_frame_clock.json")


def _load_verified_source_frame_clock_snapshot(
    receipt_path: Path, *, expected_video_path: Path | None = None
) -> tuple[dict[str, Any], bytes]:
    """Verify a clock parsed from exactly the byte snapshot whose digest is retained."""
    data = receipt_path.expanduser().resolve().read_bytes()
    receipt = json.loads(data.decode("utf-8"))
    _validate_verified_clock_receipt(
        receipt, receipt_path=receipt_path, expected_video_path=expected_video_path
    )
    return receipt, data


def _decoded_video_frame_md5s(video_path: Path) -> list[str]:
    ffmpeg = resolve_ffmpeg_path()
    if ffmpeg is None:
        raise ValueError("FFmpeg is required for decoded-pixel correspondence verification")
    try:
        result = subprocess.run(
            [ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(video_path),
             "-map", "0:v:0", "-an", "-f", "framemd5", "-"],
            check=False, capture_output=True, text=True, timeout=300,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("cannot verify decoded-pixel correspondence") from exc
    if result.returncode:
        raise ValueError("cannot verify decoded-pixel correspondence")
    hashes = [
        line.rsplit(",", 1)[-1].strip()
        for line in result.stdout.splitlines()
        if line and not line.startswith("#")
    ]
    if not hashes:
        raise ValueError("decoded-pixel correspondence has no frames")
    return hashes


def load_verified_source_frame_clock(
    receipt_path: Path,
    *,
    expected_video_path: Path | None = None,
) -> dict[str, Any]:
    receipt_path = receipt_path.expanduser().resolve()
    receipt, _ = _load_verified_source_frame_clock_snapshot(
        receipt_path, expected_video_path=expected_video_path
    )
    return receipt


def _validate_verified_clock_receipt(
    receipt: Any,
    *,
    receipt_path: Path,
    expected_video_path: Path | None = None,
) -> None:
    if not isinstance(receipt, dict) or receipt.get("schemaVersion") != SOURCE_FRAME_CLOCK_SCHEMA_VERSION:
        raise ValueError("unsupported source frame clock receipt")
    source_path = Path(str(receipt.get("sourceVideoPath", ""))).expanduser().resolve()
    output_path = Path(str(receipt.get("outputVideoPath", ""))).expanduser().resolve()
    if not source_path.is_file() or sha256_file(source_path) != receipt.get("sourceVideoSha256"):
        raise ValueError("source frame clock source identity does not match the retained video")
    if not output_path.is_file() or sha256_file(output_path) != receipt.get("outputVideoSha256"):
        raise ValueError("source frame clock output identity does not match the prepared video")
    if expected_video_path is not None and output_path != expected_video_path.expanduser().resolve():
        raise ValueError("source frame clock is bound to a different prepared video")
    frames = receipt.get("frames")
    if not isinstance(frames, list) or len(frames) != int(receipt.get("outputFrameCount", -1)):
        raise ValueError("source frame clock mapping count is invalid")
    source_fps = float(receipt.get("sourceFps", 0.0))
    source_count = int(receipt.get("sourceFrameCount", -1))
    source_origin = float(receipt.get("sourceOriginTimeSec", 0.0))
    if not math.isfinite(source_fps) or source_fps <= 0.0 or source_count <= 0 or not math.isfinite(source_origin):
        raise ValueError("source frame clock source timeline is invalid")
    source_metadata = _read_verified_clock_metadata(source_path)
    output_metadata = _read_verified_clock_metadata(output_path)
    if (source_metadata.frame_count != source_count
            or abs(source_metadata.fps - source_fps) > 0.02):
        raise ValueError("source frame clock source metadata no longer matches the retained video")
    if (output_metadata.frame_count != len(frames)
            or abs(output_metadata.fps - float(receipt.get("outputFps", 0.0))) > 0.02):
        raise ValueError("source frame clock output metadata no longer matches the prepared video")
    exact_interval = receipt.get("exactOrdinalInterval")
    if isinstance(exact_interval, dict):
        source_ticks, source_time_base = _read_decoded_frame_pts_ticks(
            source_path, video_role="irregular source",
        )
        try:
            ordinals = exact_interval["sourceOrdinals"]
            selected_ticks = exact_interval["sourcePtsTicks"]
            full_ledger = exact_interval.get("sourcePtsLedger")
            declared_time_base = Fraction(exact_interval["sourceTimeBase"])
        except (KeyError, TypeError, ValueError, ZeroDivisionError) as exc:
            raise ValueError("exact ordinal interval PTS provenance is malformed") from exc
        mapped_indices = [row.get("sourceFrameIndex") if isinstance(row, dict) else None
                          for row in frames]
        if (declared_time_base != source_time_base
                or not isinstance(ordinals, list) or not ordinals
                or not isinstance(full_ledger, list) or full_ledger != source_ticks
                or len(source_ticks) != source_count
                or any(type(i) is not int or not 0 <= i < len(source_ticks)
                       for i in mapped_indices)):
            raise ValueError("exact ordinal interval no longer matches source PTS provenance")
        composition = receipt.get("frameClockComposition")
        if composition is None:
            if ordinals != mapped_indices:
                raise ValueError("exact ordinal interval rows disagree with selected source ordinals")
            if selected_ticks != [source_ticks[i] for i in ordinals]:
                raise ValueError("exact ordinal interval selected PTS disagree with source ledger")
            expected_period = 1.0 / float(receipt.get("outputFps", 0.0))
            selected_times = [float(Fraction(tick) * source_time_base) for tick in selected_ticks]
            if not math.isfinite(expected_period) or expected_period <= 0.0:
                raise ValueError("exact interval has invalid output cadence")
            if any(right <= left for left, right in zip(selected_times, selected_times[1:])):
                raise ValueError("exact ordinal interval decoded pixels are altered or reordered")
            expected_output_times = [
                float(Fraction(tick - selected_ticks[0]) * source_time_base)
                for tick in selected_ticks
            ]
            decoded_output_ticks, decoded_output_base = _read_decoded_frame_pts_ticks(
                output_path, video_role="exact interval output",
            )
            decoded_output_times = [
                float(Fraction(tick) * decoded_output_base) for tick in decoded_output_ticks
            ]
            if (len(decoded_output_times) != len(expected_output_times)
                    or any(abs(actual - expected) > max(float(decoded_output_base) * 1.1, 1e-7)
                           for actual, expected in zip(decoded_output_times, expected_output_times))):
                raise ValueError("exact interval output PTS do not preserve selected parent exposure cadence")
            stored_hashes = exact_interval.get("decodedFrameMd5s")
            source_hashes = _decoded_video_frame_md5s(source_path)
            output_hashes = _decoded_video_frame_md5s(output_path)
            expected_hashes = [source_hashes[i] for i in ordinals]
            if (not isinstance(stored_hashes, list) or output_hashes != stored_hashes
                    or output_hashes != expected_hashes):
                raise ValueError("exact ordinal interval decoded pixels are altered or reordered")
        else:
            if not isinstance(composition, dict) or set(composition) != {
                "intermediateVideoSha256", "upstreamReceiptSha256", "downstreamReceiptSha256"
            } or any(not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value)
                     for value in composition.values()):
                raise ValueError("frame clock composition evidence is malformed")
            if (not isinstance(selected_ticks, list)
                    or selected_ticks != [source_ticks[i] for i in mapped_indices]):
                raise ValueError("composed frame rows disagree with selected source PTS ledger")
    else:
        # Preserve the original schema-v2 CFR receipt contract.
        _verify_constant_frame_rate_timestamps(
            source_path, expected_fps=source_fps, expected_frame_count=source_count,
            video_role="source",
        )
    output_pts_receipt = receipt.get("outputPtsVerification")
    if isinstance(composition if isinstance(exact_interval, dict) else None, dict) and (
        not isinstance(output_pts_receipt, dict)
        or not isinstance(output_pts_receipt.get("timestampsSec"), list)
    ):
        raise ValueError("composed clock lacks decoded output PTS evidence")
    output_pts, output_time_base = _read_decoded_frame_pts_ticks(
        output_path, video_role="prepared output",
    )
    if len(output_pts) != len(frames):
        raise ValueError("prepared output decoded PTS count differs from its receipt")
    if isinstance(output_pts_receipt, dict) and "timestampsSec" in output_pts_receipt:
        recorded_pts = output_pts_receipt.get("timestampsSec")
        decoded_pts = [float(Fraction(tick) * output_time_base) for tick in output_pts]
        if (not isinstance(recorded_pts, list) or len(recorded_pts) != len(decoded_pts)
                or any(not isinstance(value, (int, float)) or not math.isfinite(float(value))
                       or abs(float(value) - actual) > max(float(output_time_base) * 1.1, 1e-7)
                       for value, actual in zip(recorded_pts, decoded_pts))):
            raise ValueError("decoder PTS differ from recorded prepared output PTS")
    _verify_timestamp_rows(
        [float(Fraction(tick) * output_time_base) for tick in output_pts],
        float(output_time_base), expected_fps=float(receipt["outputFps"]),
        expected_frame_count=len(frames), video_role="prepared output",
    )
    for index, item in enumerate(frames):
        if not isinstance(item, dict) or item.get("outputFrameIndex") != index:
            raise ValueError("source frame clock mapping is not a complete ordered timeline")
        source_index = item.get("sourceFrameIndex")
        source_time = item.get("sourceTimeSec")
        if type(source_index) is not int or not 0 <= source_index < source_count:
            raise ValueError("source frame clock mapping has an invalid source frame index")
        if not isinstance(source_time, (int, float)) or not math.isfinite(float(source_time)):
            raise ValueError("source frame clock mapping lacks a numeric exposure time")
        if isinstance(exact_interval, dict):
            expected_time = float(
                Fraction(exact_interval["sourcePtsLedger"][source_index])
                * Fraction(exact_interval["sourceTimeBase"])
            )
        else:
            expected_time = source_origin + source_index / source_fps
        if abs(float(source_time) - expected_time) > 1e-6:
            raise ValueError("source frame clock exposure time does not match its source frame index")
        if index and float(source_time) < float(frames[index - 1]["sourceTimeSec"]):
            raise ValueError("source frame clock exposure times must be nondecreasing")


def source_times_for_frame_ids(receipt: dict[str, Any], frame_ids: list[int]) -> list[float]:
    return [reference["sourceTimeSec"] for reference in source_references_for_frame_ids(receipt, frame_ids)]


def source_references_for_frame_ids(
    receipt: dict[str, Any], frame_ids: list[int],
) -> list[dict[str, int | float]]:
    frames = receipt.get("frames")
    if not isinstance(frames, list):
        raise ValueError("source frame clock has no frame mapping")
    references: list[dict[str, int | float]] = []
    for frame_id in frame_ids:
        if frame_id < 0 or frame_id >= len(frames):
            raise ValueError(f"reconstruction frame id {frame_id} is outside the verified source clock")
        item = frames[frame_id]
        references.append({
            "sourceFrameIndex": int(item["sourceFrameIndex"]),
            "sourceTimeSec": float(item["sourceTimeSec"]),
        })
    return references


def verified_review_frame_rows(
    receipt: dict[str, Any],
    *,
    expected_video_path: Path,
    frame_ordinals: list[int],
    excluded_ordinals: set[int] | frozenset[int] = frozenset(),
) -> list[dict[str, Any]]:
    """Join explicitly selected output ordinals to a verified source clock.

    Exclusions are applied before any caller exports frames. The returned rows
    retain both output and parent identity; this helper does not imply that
    non-adjacent rows form a continuous motion sequence.
    """
    video_path = expected_video_path.expanduser().resolve()
    clock_path = source_frame_clock_path_for_video(video_path)
    if not clock_path.is_file():
        raise ValueError("selected video has no verified source frame clock")
    verified_receipt = load_verified_source_frame_clock(
        clock_path, expected_video_path=video_path,
    )
    supplied_digest = hashlib.sha256(
        json.dumps(receipt, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    verified_digest = hashlib.sha256(
        json.dumps(verified_receipt, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    if supplied_digest != verified_digest:
        raise ValueError("provided source frame clock differs from the verified sidecar")
    receipt = verified_receipt
    output_pts = receipt.get("outputPtsVerification", {}).get("timestampsSec")
    output_count = int(receipt.get("outputFrameCount", -1))
    if not isinstance(output_pts, list) or len(output_pts) != output_count:
        # Schema-v2 receipts written before timestampsSec was persisted still
        # contain an independently verifiable output video identity. Recover
        # the missing derived times from decoded integer PTS and its time base;
        # never reconstruct them from nominal FPS or alter parent-frame mapping.
        ticks, time_base = _read_decoded_frame_pts_ticks(
            video_path, video_role="review output",
        )
        if len(ticks) != output_count:
            raise ValueError("review clock has no complete PTS table")
        output_pts = [float(Fraction(tick) * time_base) for tick in ticks]
        _verify_timestamp_rows(
            output_pts, float(time_base),
            expected_fps=float(receipt.get("outputFps", 0.0)),
            expected_frame_count=output_count,
            video_role="review output",
        )
    if Path(str(receipt.get("outputVideoPath", ""))).expanduser().resolve() != video_path:
        raise ValueError("review clock belongs to a different selected video")
    video_sha = sha256_file(video_path)
    if video_sha.casefold() != str(receipt.get("outputVideoSha256", "")).casefold():
        raise ValueError("review video hash does not match the verified clock")
    clock_sha = hashlib.sha256(
        json.dumps(receipt, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    if any(type(value) is not int or value < 0 for value in frame_ordinals):
        raise ValueError("review frame ordinals must be nonnegative integers")
    if len(set(frame_ordinals)) != len(frame_ordinals):
        raise ValueError("review frame ordinals must not be duplicated")
    if any(right <= left for left, right in zip(frame_ordinals, frame_ordinals[1:])):
        raise ValueError("review frame ordinals must be in presentation order")
    if any(type(value) is not int or value < 0 for value in excluded_ordinals):
        raise ValueError("excluded frame ordinals must be nonnegative integers")
    rows = []
    frames = receipt.get("frames")
    if not isinstance(frames, list):
        raise ValueError("verified review clock has no frame table")
    for ordinal in frame_ordinals:
        if ordinal in excluded_ordinals:
            continue
        if ordinal >= len(frames):
            raise ValueError(f"review frame ordinal {ordinal} is outside the verified clock")
        row = frames[ordinal]
        if not isinstance(row, dict) or row.get("outputFrameIndex") != ordinal:
            raise ValueError("review clock has a missing or misordered output frame")
        parent_index = row.get("sourceFrameIndex")
        parent_time = row.get("sourceTimeSec")
        if (type(parent_index) is not int or not isinstance(parent_time, (int, float))
                or not math.isfinite(float(parent_time))):
            raise ValueError("review clock row lacks verified parent exposure identity")
        rows.append({
            "outputFrameOrdinal": ordinal,
            "outputVideoSha256": video_sha,
            "clockSha256": clock_sha,
            # Candidate value only: the producer replaces this from the same
            # selected-stream decoder that yields the published pixels.
            "outputPtsSec": float(output_pts[ordinal]),
            "parentVideoSha256": receipt["sourceVideoSha256"],
            "parentFrameIndex": parent_index,
            "parentTimeSec": float(parent_time),
        })
    manifest_digest = hashlib.sha256(
        json.dumps(rows, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    rows = [{**row, "manifestSha256": manifest_digest} for row in rows]
    return rows


def _verify_constant_frame_rate_timestamps(
    video_path: Path,
    *,
    expected_fps: float,
    expected_frame_count: int,
    video_role: str,
) -> dict[str, float | int]:
    """Reject a nominal-FPS clock unless real decoded frame PTS form a CFR grid."""
    timestamps, time_base = _read_decoded_frame_timestamps(video_path, video_role=video_role)
    if len(timestamps) != expected_frame_count:
        # A transient incomplete probe must not invalidate an otherwise verified
        # immutable receipt; a second complete scan still has to pass every PTS check.
        timestamps, time_base = _read_decoded_frame_timestamps(video_path, video_role=video_role)
    return _verify_timestamp_rows(
        timestamps,
        time_base,
        expected_fps=expected_fps,
        expected_frame_count=expected_frame_count,
        video_role=video_role,
    )


def _verify_timestamp_rows(
    timestamps: list[float],
    time_base: float,
    *,
    expected_fps: float,
    expected_frame_count: int,
    video_role: str,
) -> dict[str, float | int]:
    if (not math.isfinite(expected_fps) or expected_fps <= 0.0
            or expected_frame_count <= 0 or len(timestamps) != expected_frame_count
            or not math.isfinite(time_base) or time_base <= 0.0
            or not all(math.isfinite(value) for value in timestamps)):
        raise ValueError(
            f"{video_role} frame PTS/count are incomplete; refusing an exact source clock "
            f"(expected frames={expected_frame_count}, decoded frames={len(timestamps)}, "
            f"fps={expected_fps}, time base={time_base})"
        )
    # Account for container timestamp quantization, but never let a coarse time
    # base hide a meaningful fraction of a missing/duplicated source frame.
    frame_period = 1.0 / expected_fps
    tolerance = min(max(time_base * 1.1, 1e-7), frame_period * 0.01)
    maximum_grid_error = 0.0
    origin = timestamps[0]
    for index, timestamp in enumerate(timestamps):
        grid_error = abs((timestamp - origin) - index / expected_fps)
        maximum_grid_error = max(maximum_grid_error, grid_error)
        if grid_error > tolerance:
            raise ValueError(
                f"{video_role} is variable-frame-rate or does not match its nominal FPS "
                f"(frame {index} PTS grid error {grid_error:.9g}s, tolerance {tolerance:.9g}s); "
                "exact source clock unavailable"
            )
    return {
        "frameCount": len(timestamps),
        "fps": float(expected_fps),
        "timeBaseSec": float(time_base),
        "timestampsSec": [float(value) for value in timestamps],
        "maximumGridErrorSec": float(maximum_grid_error),
        "originPtsSec": float(origin),
    }


@_reuse_decoded_clock_result
def _read_decoded_frame_timestamps(
    video_path: Path,
    *,
    video_role: str,
) -> tuple[list[float], float]:
    """Read actual decoded video-frame timestamps using ffprobe or ffmpeg showinfo."""
    ffprobe = resolve_ffprobe_path()
    if ffprobe is not None:
        try:
            result = subprocess.run(
                [
                    ffprobe, "-v", "error", "-select_streams", "v:0",
                    "-show_entries", "stream=time_base:frame=best_effort_timestamp_time",
                    "-of", "json", str(video_path),
                ],
                check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, timeout=120,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError(
                f"cannot verify {video_role} frame PTS; refusing an exact source clock"
            ) from exc
        if result.returncode != 0:
            raise ValueError(
                f"cannot inspect {video_role} frame PTS; refusing an exact source clock: "
                f"{result.stderr.strip()}"
            )
        try:
            payload = json.loads(result.stdout)
            streams = payload.get("streams") or []
            rows = payload.get("frames") or []
            time_base = float(Fraction(str(streams[0]["time_base"])))
            timestamps = [float(row["best_effort_timestamp_time"]) for row in rows]
        except (IndexError, KeyError, TypeError, ValueError, ZeroDivisionError, json.JSONDecodeError) as exc:
            raise ValueError(
                f"cannot read {video_role} frame PTS; refusing an exact source clock"
            ) from exc
    else:
        ffmpeg = resolve_ffmpeg_path()
        if ffmpeg is None:
            raise ValueError(
                f"cannot verify {video_role} frame PTS without ffprobe or ffmpeg; "
                "refusing an exact source clock"
            )
        try:
            result = subprocess.run(
                [ffmpeg, "-hide_banner", "-loglevel", "info", "-copyts", "-i", str(video_path),
                 "-map", "0:v:0", "-vf", "showinfo", "-an", "-sn", "-dn",
                 "-f", "null", os.devnull],
                check=False, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                text=True, timeout=120,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError(
                f"cannot verify {video_role} frame PTS; refusing an exact source clock"
            ) from exc
        if result.returncode != 0:
            raise ValueError(
                f"cannot inspect {video_role} frame PTS; refusing an exact source clock: "
                f"{result.stderr.strip()}"
            )
        time_base_match = re.search(
            r"config in time_base:\s*(\d+/\d+)", result.stderr,
        )
        frame_rows = re.findall(
            r"\bn:\s*\d+\s+pts:\s*-?\d+\s+pts_time:([+-]?[\d.]+)",
            result.stderr,
        )
        try:
            time_base = float(Fraction(time_base_match.group(1))) if time_base_match else 0.0
            timestamps = [float(value) for value in frame_rows]
        except (AttributeError, TypeError, ValueError, ZeroDivisionError) as exc:
            raise ValueError(
                f"cannot read {video_role} frame PTS; refusing an exact source clock"
            ) from exc
    if (not math.isfinite(time_base) or time_base <= 0.0
            or not timestamps or not all(math.isfinite(value) for value in timestamps)):
        raise ValueError(
            f"{video_role} frame PTS are incomplete; refusing an exact source clock"
        )
    return timestamps, time_base


@_reuse_decoded_clock_result
def _read_decoded_frame_pts_ticks(
    video_path: Path,
    *,
    video_role: str,
) -> tuple[list[int], Fraction]:
    """Return decoded best-effort PTS as integer stream ticks and exact time base."""
    ffprobe = resolve_ffprobe_path()
    if ffprobe is not None:
        try:
            result = subprocess.run(
                [
                    ffprobe, "-v", "error", "-select_streams", "v:0",
                    "-show_entries", "stream=time_base:frame=best_effort_timestamp",
                    "-of", "json", str(video_path),
                ],
                check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, timeout=120,
            )
            if result.returncode != 0:
                raise ValueError("ffprobe failed")
            payload = json.loads(result.stdout)
            time_base = Fraction(str(payload["streams"][0]["time_base"]))
            rows = payload["frames"]
            # A decoded ordinal is meaningful only when every decoded frame
            # has an actual timestamp.  In particular, do not let int()
            # coercion or a filtered ffmpeg log turn a missing PTS into a
            # shorter, apparently ordered ledger.
            if not rows or any(
                not isinstance(frame, dict)
                or "best_effort_timestamp" not in frame
                or frame["best_effort_timestamp"] in (None, "N/A", "")
                for frame in rows
            ):
                raise ValueError("incomplete PTS ledger")
            ticks = [int(frame["best_effort_timestamp"]) for frame in rows]
            if time_base <= 0:
                raise ValueError("invalid PTS time base")
            if any(right <= left for left, right in zip(ticks, ticks[1:])):
                raise ValueError("decoded PTS must be strictly increasing")
            return ticks, time_base
        except (OSError, subprocess.SubprocessError, KeyError, IndexError, TypeError,
                ValueError, ZeroDivisionError, json.JSONDecodeError):
            # The FFmpeg decoder below is also able to provide exact integer
            # ticks; missing ffprobe must not make verified review impossible.
            pass
    ffmpeg = resolve_ffmpeg_path()
    if ffmpeg is None:
        raise ValueError(f"cannot verify {video_role} integer PTS without ffprobe or ffmpeg")
    try:
        # Decoder diagnostics can interleave with showinfo on stderr and
        # erase its frame prefix. Read muxed records on stdout instead.
        result = subprocess.run(
            [ffmpeg, "-hide_banner", "-loglevel", "error", "-copyts", "-i", str(video_path),
             "-map", "0:v:0", "-an", "-sn", "-dn", "-c:v", "wrapped_avframe",
             "-enc_time_base", "demux", "-fps_mode", "passthrough",
             "-avoid_negative_ts", "disabled", "-f", "framecrc", "pipe:1"],
            check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, timeout=120,
        )
        if result.returncode != 0:
            raise ValueError("ffmpeg timestamp scan failed")
        time_bases = re.findall(r"^#tb 0:\s*(\d+/\d+)$", result.stdout, re.MULTILINE)
        ticks = []
        for line in result.stdout.splitlines():
            if not line or line.startswith("#"):
                continue
            fields = line.split(",")
            if len(fields) < 6 or fields[0].strip() != "0":
                raise ValueError("ffmpeg returned a malformed decoded frame record")
            ticks.append(int(fields[2]))
        if len(time_bases) != 1 or not ticks:
            raise ValueError("ffmpeg returned an incomplete integer PTS ledger")
        time_base = Fraction(time_bases[0])
        if time_base <= 0:
            raise ValueError("invalid PTS time base")
        if any(right <= left for left, right in zip(ticks, ticks[1:])):
            raise ValueError("decoded PTS must be strictly increasing")
        return ticks, time_base
    except (OSError, subprocess.SubprocessError, TypeError, ValueError, ZeroDivisionError) as exc:
        raise ValueError(
            f"cannot read {video_role} integer PTS; refusing an exact source clock"
        ) from exc


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()
