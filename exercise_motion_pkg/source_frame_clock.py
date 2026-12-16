from __future__ import annotations

import hashlib
import json
import math
import os
from types import MappingProxyType
from pathlib import Path
import re
import subprocess
from contextlib import contextmanager
from contextvars import ContextVar
from fractions import Fraction
from dataclasses import dataclass
from functools import wraps
from typing import Any

from .ffmpeg_utils import resolve_ffmpeg_path, resolve_ffprobe_path
from .video_utils import read_basic_video_metadata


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
    from . import video_utils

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


@dataclass(frozen=True)
class SourceReviewSelection:
    """Verified, hash-bound allowlist for a source-review export."""

    schema_version: int
    parent_video_sha256: str
    output_video_sha256: str
    clock_file_sha256: str
    selection_input_sha256: str
    parent_interval_half_open: tuple[int, int]
    samples: tuple[Any, ...]
    exclusions: tuple[Any, ...]
    excluded_output_ordinals: tuple[int, ...]
    selection_sha256: str
    clock_receipt: Any
    clock_receipt_path: Path
    split_path: Path
    approved_split_sha256: str

    @property
    def allowed_output_ordinals(self) -> tuple[int, ...]:
        return tuple(sample["outputFrameOrdinal"] for sample in self.samples)


def source_frame_clock_path_for_video(video_path: Path) -> Path:
    return video_path.with_suffix(".source_frame_clock.json")


def load_source_review_selection(
    *, video_path: Path, split_path: Path, approved_split_sha256: str
) -> SourceReviewSelection:
    """Load an explicit source-frame allowlist against the verified materialization clock.

    The split JSON declares parent-frame identities. The clock sidecar is the
    authority for resolving them to child output ordinals; identity hashes in
    the split are checked against the actual parent, child, and clock bytes.
    """
    video_path = video_path.expanduser().resolve()
    split_path = split_path.expanduser().resolve()
    if not video_path.is_file() or not split_path.is_file():
        raise ValueError("selected review video and split declaration must exist")
    split_bytes = split_path.read_bytes()
    split_sha = hashlib.sha256(split_bytes).hexdigest()
    if not re.fullmatch(r"[0-9a-fA-F]{64}", approved_split_sha256):
        raise ValueError("trusted approved split digest must be a SHA-256 hex digest")
    if split_sha.casefold() != approved_split_sha256.casefold():
        raise ValueError("source review split bytes do not match the approved split digest")
    try:
        def reject_duplicate_keys(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError(f"duplicate JSON key {key!r}")
                result[key] = value
            return result
        split = json.loads(split_bytes, object_pairs_hook=reject_duplicate_keys)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("source review split declaration is not valid JSON") from exc
    if not isinstance(split, dict):
        raise ValueError("source review split declaration must be an object")

    clock_path = source_frame_clock_path_for_video(video_path)
    receipt, clock_bytes = _load_verified_source_frame_clock_snapshot(
        clock_path, expected_video_path=video_path
    )
    clock_bytes_sha = hashlib.sha256(clock_bytes).hexdigest()
    parent_path = Path(str(receipt["sourceVideoPath"])).expanduser().resolve()
    parent_sha = sha256_file(parent_path)
    output_sha = sha256_file(video_path)

    # The split is also the frozen identity declaration. These checks ensure a
    # stale split cannot silently select a different source or child.
    expected_hashes = (
        ("sourceSha256", parent_sha),
        ("childSha256", output_sha),
        ("clockSha256", clock_bytes_sha),
    )
    for key, actual in expected_hashes:
        expected = split.get(key)
        if not isinstance(expected, str) or expected.casefold() != actual.casefold():
            raise ValueError(f"source review split {key} does not match verified bytes")

    interval = split.get("sourceIntervalHalfOpen")
    if (not isinstance(interval, list) or len(interval) != 2
            or any(type(value) is not int for value in interval)
            or interval[0] < 0 or interval[1] <= interval[0]
            or interval[1] > int(receipt["sourceFrameCount"])):
        raise ValueError("source review parent interval is invalid")

    requested = split.get("reviewSourceFrames")
    if (not isinstance(requested, list) or not requested
            or any(type(value) is not int or value < 0 for value in requested)
            or len(set(requested)) != len(requested)):
        raise ValueError("source review samples must be unique nonnegative parent frame IDs")
    if any(right <= left for left, right in zip(requested, requested[1:])):
        raise ValueError("source review samples must be in parent presentation order")

    if "reservedSourceFrames" not in split or "previouslyInspectedReservedFrames" not in split:
        raise ValueError("source review exclusion arrays are required")
    reserved = split["reservedSourceFrames"]
    inspected = split["previouslyInspectedReservedFrames"]
    if (not isinstance(reserved, list) or not isinstance(inspected, list)
            or any(type(value) is not int or value < 0 for value in reserved + inspected)
            or len(set(reserved)) != len(reserved)
            or len(set(inspected)) != len(inspected)):
        raise ValueError("source review exclusions must be unique nonnegative parent frame IDs")
    exclusion_ids = set(reserved) | set(inspected)
    if any(index >= int(receipt["sourceFrameCount"]) for index in exclusion_ids):
        raise ValueError("source review exclusion is outside the verified parent video")
    if set(requested) & exclusion_ids:
        raise ValueError("source review sample conflicts with an explicit exclusion")
    if any(not interval[0] <= index < interval[1] for index in requested):
        raise ValueError("source review sample is outside the declared parent interval")

    frames = receipt.get("frames")
    if not isinstance(frames, list):
        raise ValueError("verified source clock has no frame mapping")
    ordinals_by_parent: dict[int, list[int]] = {}
    for ordinal, frame in enumerate(frames):
        if not isinstance(frame, dict) or frame.get("outputFrameIndex") != ordinal:
            raise ValueError("verified source clock frame rows are malformed")
        parent_index = frame.get("sourceFrameIndex")
        if type(parent_index) is not int:
            raise ValueError("verified source clock has an invalid parent exposure ID")
        ordinals_by_parent.setdefault(parent_index, []).append(ordinal)

    samples: list[dict[str, int]] = []
    for parent_index in requested:
        matches = ordinals_by_parent.get(parent_index, [])
        if len(matches) != 1:
            raise ValueError(
                f"parent sample {parent_index} resolves to {len(matches)} child frames; "
                "an explicit child ordinal is required"
            )
        samples.append({
            "outputFrameOrdinal": matches[0],
            "parentFrameIndex": parent_index,
        })

    excluded_ordinals = sorted(
        ordinal
        for parent_index in exclusion_ids
        for ordinal in ordinals_by_parent.get(parent_index, [])
    )
    exclusion_reasons = {
        index: "reserved" for index in reserved
    }
    exclusion_reasons.update({
        index: "previously_inspected"
        for index in inspected if index not in exclusion_reasons
    })
    exclusions = [
        MappingProxyType({"parentFrameIndex": index, "reason": exclusion_reasons[index]})
        for index in sorted(exclusion_reasons)
    ]
    samples = [MappingProxyType(sample) for sample in samples]
    normalized = {
        "schemaVersion": 1,
        "parentVideoSha256": parent_sha,
        "outputVideoSha256": output_sha,
        "clockFileSha256": clock_bytes_sha,
        "selectionInputSha256": split_sha,
        "parentIntervalHalfOpen": interval,
        "samples": [_thaw_json(sample) for sample in samples],
        "exclusions": [_thaw_json(exclusion) for exclusion in exclusions],
        "excludedOutputOrdinals": excluded_ordinals,
    }
    selection_sha = hashlib.sha256(
        json.dumps(_thaw_json(normalized), sort_keys=True, separators=(",", ":"), allow_nan=False)
        .encode("utf-8")
    ).hexdigest()
    return SourceReviewSelection(
        schema_version=1,
        parent_video_sha256=parent_sha,
        output_video_sha256=output_sha,
        clock_file_sha256=clock_bytes_sha,
        selection_input_sha256=normalized["selectionInputSha256"],
        parent_interval_half_open=(interval[0], interval[1]),
        samples=tuple(samples),
        exclusions=tuple(exclusions),
        excluded_output_ordinals=tuple(excluded_ordinals),
        selection_sha256=selection_sha,
        clock_receipt=_freeze_json(receipt),
        clock_receipt_path=clock_path,
        split_path=split_path,
        approved_split_sha256=approved_split_sha256.casefold(),
    )


def _freeze_json(value: Any) -> Any:
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze_json(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze_json(item) for item in value)
    return value


def _thaw_json(value: Any) -> Any:
    if isinstance(value, MappingProxyType):
        return {key: _thaw_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_thaw_json(item) for item in value]
    return value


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


def build_source_frame_clock(
    *,
    source_video_path: Path,
    output_video_path: Path,
    crop_start_seconds: float,
    output_fps: float,
    source_origin_seconds: float = 0.0,
    crop_end_seconds: float | None = None,
) -> dict[str, Any]:
    """Describe the source exposures selected by the pipeline's CFR fps filter."""
    source_video_path = source_video_path.expanduser().resolve()
    output_video_path = output_video_path.expanduser().resolve()
    start = float(crop_start_seconds)
    source_origin = float(source_origin_seconds)
    target_fps = float(output_fps)
    if not math.isfinite(start) or start < 0.0:
        raise ValueError("crop_start_seconds must be finite and nonnegative")
    if not math.isfinite(source_origin):
        raise ValueError("source_origin_seconds must be finite")
    if not math.isfinite(target_fps) or target_fps <= 0.0:
        raise ValueError("output_fps must be finite and positive")

    source_metadata = read_basic_video_metadata(source_video_path)
    output_metadata = read_basic_video_metadata(output_video_path)
    source_fps = float(source_metadata.fps)
    if source_fps <= 0.0 or source_metadata.frame_count <= 0:
        raise ValueError("source video must have a positive CFR frame rate and at least one frame")
    if output_metadata.frame_count <= 0 or abs(output_metadata.fps - target_fps) > 0.02:
        raise ValueError("output video frame rate/count does not match its requested CFR timeline")
    source_pts_verification = _verify_constant_frame_rate_timestamps(
        source_video_path, expected_fps=source_fps,
        expected_frame_count=source_metadata.frame_count, video_role="source",
    )
    output_pts_verification = (
        source_pts_verification
        if source_video_path == output_video_path
        else _verify_constant_frame_rate_timestamps(
            output_video_path, expected_fps=target_fps,
            expected_frame_count=output_metadata.frame_count, video_role="prepared output",
        )
    )

    end = (float(source_metadata.duration_seconds) if crop_end_seconds is None
           else float(crop_end_seconds))
    if not math.isfinite(end) or end <= start:
        raise ValueError("crop_end_seconds must be finite and greater than the crop start")
    # Input-side -ss/-to retain source exposures in [start, end). The fps
    # filter quantizes SOURCE timestamps to output ticks (round=near), then
    # emits the latest source frame at each output tick. Rounding output time
    # back to the source lattice is not its inverse, especially when upsampling.
    identical_copy = (start == 0.0 and source_metadata.frame_count == output_metadata.frame_count
                      and source_fps == target_fps
                      and sha256_file(source_video_path) == sha256_file(output_video_path))
    if identical_copy:
        source_indices = list(range(source_metadata.frame_count))
    else:
        source_indices = _ffmpeg_materialization_source_indices(
            source_video_path, start=start, end=end, target_fps=target_fps,
            source_fps=source_fps,
            source_time_base=float(source_pts_verification['timeBaseSec']),
            source_frame_count=source_metadata.frame_count,
            output_frame_count=output_metadata.frame_count,
        )
    frame_mappings = []
    for output_index, source_index in enumerate(source_indices):
        frame_mappings.append({
            "outputFrameIndex": output_index,
            "sourceFrameIndex": source_index,
            "sourceTimeSec": source_origin + source_index / source_fps,
        })

    return {
        "schemaVersion": SOURCE_FRAME_CLOCK_SCHEMA_VERSION,
        "sourceVideoPath": str(source_video_path),
        "sourceVideoSha256": sha256_file(source_video_path),
        "sourceFps": source_fps,
        "sourceFrameCount": source_metadata.frame_count,
        "sourceOriginTimeSec": source_origin,
        "outputVideoPath": str(output_video_path),
        "outputVideoSha256": sha256_file(output_video_path),
        "outputFps": float(output_metadata.fps),
        "outputFrameCount": output_metadata.frame_count,
        "cropStartSeconds": start,
        "cropEndSeconds": end,
        "sourcePtsVerification": source_pts_verification,
        "outputPtsVerification": output_pts_verification,
        "frames": frame_mappings,
    }


def build_exact_source_interval_clock(
    *,
    source_video_path: Path,
    output_video_path: Path,
    source_ordinals: list[int],
    crop_start_seconds: float,
    crop_end_seconds: float,
) -> dict[str, Any]:
    """Build a clock for an exact ordinal cut from an irregular source.

    Unlike the legacy CFR receipt, this records the parent's integer PTS
    ledger and never derives source exposure identity from nominal FPS.
    """
    source_video_path = source_video_path.expanduser().resolve()
    output_video_path = output_video_path.expanduser().resolve()
    ticks, time_base = _read_decoded_frame_pts_ticks(
        source_video_path, video_role="irregular source",
    )
    if (not source_ordinals or any(type(i) is not int for i in source_ordinals)
            or source_ordinals != list(range(source_ordinals[0], source_ordinals[-1] + 1))
            or source_ordinals[0] < 0 or source_ordinals[-1] >= len(ticks)):
        raise ValueError("exact source interval must identify contiguous decoded ordinals")
    output_pts, output_time_base = _read_decoded_frame_pts_ticks(
        output_video_path, video_role="exact interval output",
    )
    if len(output_pts) != len(source_ordinals):
        raise ValueError("exact interval output frame count differs from selected ordinals")
    output_meta = read_basic_video_metadata(output_video_path)
    source_meta = read_basic_video_metadata(source_video_path)
    source_times = [float(ticks[i] * time_base) for i in source_ordinals]
    expected_output_times = [
        float(Fraction(ticks[i] - ticks[source_ordinals[0]]) * time_base)
        for i in source_ordinals
    ]
    decoded_output_times = [float(tick * output_time_base) for tick in output_pts]
    if (len(decoded_output_times) != len(expected_output_times)
            or any(abs(actual - expected) > max(float(output_time_base) * 1.1, 1e-7)
                   for actual, expected in zip(decoded_output_times, expected_output_times))):
        raise ValueError("exact interval output PTS do not preserve selected parent exposure cadence")
    parent_pixel_hashes = _decoded_video_frame_md5s(source_video_path)
    output_pixel_hashes = _decoded_video_frame_md5s(output_video_path)
    selected_parent_hashes = [parent_pixel_hashes[i] for i in source_ordinals]
    if output_pixel_hashes != selected_parent_hashes:
        raise ValueError("exact ordinal interval failed ordered decoded-pixel correspondence")
    return {
        "schemaVersion": SOURCE_FRAME_CLOCK_SCHEMA_VERSION,
        "sourceVideoPath": str(source_video_path),
        "sourceVideoSha256": sha256_file(source_video_path),
        "sourceFps": float(source_meta.fps),
        "sourceFrameCount": len(ticks),
        "sourceOriginTimeSec": 0.0,
        "outputVideoPath": str(output_video_path),
        "outputVideoSha256": sha256_file(output_video_path),
        "outputFps": float(output_meta.fps),
        "outputFrameCount": len(source_ordinals),
        "cropStartSeconds": float(crop_start_seconds),
        "cropEndSeconds": float(crop_end_seconds),
        "sourcePtsVerification": {
            "frameCount": len(ticks), "timeBaseSec": float(time_base),
            "timestampsSec": [float(t * time_base) for t in ticks],
            "originPtsSec": float(ticks[0] * time_base),
        },
        "outputPtsVerification": {
            "frameCount": len(output_pts), "timeBaseSec": float(output_time_base),
            "timestampsSec": [float(t * output_time_base) for t in output_pts],
            "originPtsSec": float(output_pts[0] * output_time_base),
        },
        "exactOrdinalInterval": {
            "sourceOrdinals": source_ordinals,
            "sourcePtsTicks": [ticks[i] for i in source_ordinals],
            "sourcePtsLedger": ticks,
            "sourceTimeBase": f"{time_base.numerator}/{time_base.denominator}",
            "decodedFrameMd5s": output_pixel_hashes,
        },
        "frames": [
            {"outputFrameIndex": out_i, "sourceFrameIndex": source_i,
             "sourceTimeSec": source_times[out_i]}
            for out_i, source_i in enumerate(source_ordinals)
        ],
    }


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


def _ffmpeg_materialization_source_indices(
    video_path: Path, *, start: float, end: float, target_fps: float,
    source_fps: float, source_time_base: float,
    source_frame_count: int, output_frame_count: int,
) -> list[int]:
    """Replay the production crop/fps timestamp decisions without encoding video.

    Input seeking rounds to the stream time base, and decoder reordering can
    expose a final frame beyond -to. The filter's actual read/write PTS own both
    decisions; an inverse nearest-frame formula cannot reproduce them safely.
    """
    ffmpeg = resolve_ffmpeg_path()
    if ffmpeg is None:
        raise ValueError("FFmpeg is required to verify rate-changing source exposures")
    changes_rate = abs(source_fps - target_fps) > 1e-7
    video_filter = f'fps={target_fps:g}' if changes_rate else 'showinfo'
    try:
        result = subprocess.run(
            [ffmpeg, "-hide_banner", "-loglevel", "debug", "-debug_ts", "-ss", str(start),
             "-to", str(end), "-i", str(video_path), "-map", "0:v:0", "-an",
             "-vf", video_filter, "-f", "null", "-"],
            check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, timeout=120,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError("cannot replay source fps timestamp decisions") from error
    if result.returncode != 0:
        raise ValueError("source fps timestamp replay failed")
    source_ticks = []
    source_pts = []
    output_ticks = []
    packet_pts = None
    seek_offsets = set()
    for line in result.stderr.splitlines():
        if 'type:video' in line:
            packet = re.search(r'pkt_pts:(-?\d+)', line)
            if packet and 'demuxer ->' in line:
                packet_pts = int(packet.group(1))
            elif packet and 'demuxer+ffmpeg ->' in line and packet_pts is not None:
                seek_offsets.add(packet_pts - int(packet.group(1)))
                packet_pts = None
        if "Parsed_fps_" in line:
            read = re.search(r"Read frame with in pts (-?\d+), out pts (-?\d+)", line)
            write = re.search(r"Writing frame with pts (-?\d+) to pts (-?\d+)", line)
            if read:
                source_pts.append(int(read.group(1)))
                source_ticks.append(int(read.group(2)))
            if write:
                output_ticks.append(int(write.group(2)))
        elif 'Parsed_showinfo_' in line:
            read = re.search(r'n:\s*\d+\s+pts:\s*(-?\d+)', line)
            if read:
                source_pts.append(int(read.group(1)))
    if not source_pts or len(seek_offsets) != 1:
        raise ValueError('source materialization PTS seek offset is unresolved')
    seek_pts = int(round(start / source_time_base))
    # Decoder PTS are rebased by FFmpeg; restore the seek once, not the container start.
    source_indices = [int(math.floor(
        ((pts + seek_pts) * source_time_base) * source_fps + .5))
        for pts in source_pts]
    if (any(index < 0 or index >= source_frame_count for index in source_indices)
            or any(b != a + 1 for a, b in zip(source_indices, source_indices[1:]))):
        raise ValueError('materialized source PTS do not identify contiguous decoded exposures')
    if not changes_rate:
        if len(source_indices) != output_frame_count:
            raise ValueError('native-rate materialization does not match prepared output')
        return source_indices
    if (not source_ticks or len(output_ticks) != output_frame_count
            or any(b < a for a, b in zip(source_ticks, source_ticks[1:]))
            or any(b != a + 1 for a, b in zip(output_ticks, output_ticks[1:]))
            or len(source_ticks) != len(source_indices)):
        raise ValueError("source fps timestamp replay does not match prepared output")
    source_offset = 0
    indices = []
    for tick in output_ticks:
        while (source_offset + 1 < len(source_ticks)
               and source_ticks[source_offset + 1] <= tick):
            source_offset += 1
        indices.append(source_indices[source_offset])
    return indices


def write_source_frame_clock(receipt: dict[str, Any], *, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return output_path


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


def full_cut_interval_matches_clock(clock: dict[str, Any], start: float, end: float) -> bool:
    """Compare a legacy seconds interval to the verified full exposure duration."""
    if start != 0 or not math.isfinite(end) or end <= 0:
        return False
    count = clock["outputFrameCount"]
    nominal = Fraction(count) / Fraction(str(clock["outputFps"]))
    exact = clock.get("exactOrdinalInterval") or {}
    ticks = exact.get("sourcePtsTicks") or []
    duration = nominal
    if len(ticks) == count and count > 1:
        step = ticks[1] - ticks[0]
        if all(right - left == step for left, right in zip(ticks, ticks[1:])):
            duration = count * step * Fraction(exact["sourceTimeBase"])
    # Older review receipts subtract two rounded absolute crop endpoints.
    # Allow only their floating-point representation error, not a clock tick.
    roundoff = min(
        math.ulp(float(clock["cropStartSeconds"])) + math.ulp(float(clock["cropEndSeconds"]))
        + 2 * math.ulp(float(duration)),
        float(duration / count) / 4,
    )
    if exact:
        roundoff = min(roundoff, Fraction(exact["sourceTimeBase"]) / 4)
    return abs(Fraction(end) - duration) <= roundoff


def verify_byte_identical_cut_clock_mapping(
    original_clock: dict[str, Any], *, selected_video_path: Path,
) -> None:
    """Verify a selected copy against an already verified review-cut clock."""
    selected_clock = load_verified_source_frame_clock(
        source_frame_clock_path_for_video(selected_video_path),
        expected_video_path=selected_video_path,
    )
    relocation_fields = {
        "outputVideoPath", "parentOutputVideoPath", "parentOutputVideoSha256",
        "timelinePreservingTransform",
    }
    if ({key: value for key, value in selected_clock.items() if key not in relocation_fields}
            != {key: value for key, value in original_clock.items() if key not in relocation_fields}):
        raise ValueError("connected_selected_cut_clock_mapping_changed")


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


def require_adjacent_review_rows(rows: list[dict[str, Any]]) -> None:
    """Reject missing, reordered, duplicate-parent, or skipped parent steps."""
    identity_keys = (
        "outputVideoSha256",
        "clockSha256",
        "selectionSha256",
        "manifestSha256",
    )
    if len(rows) > 1:
        for key in identity_keys:
            values = [row.get(key) for row in rows]
            if any(not isinstance(value, str) or not value.strip() for value in values):
                raise ValueError(f"review rows lack a nonempty manifest identity ({key})")
            if len({value.casefold() for value in values}) != 1:
                raise ValueError(f"review rows do not share one verified manifest ({key})")
    for previous, current in zip(rows, rows[1:]):
        # A continuous-looking pair from independently verified cuts is not a
        # single review edge. Keep the selection identity as well as the byte
        # and clock identities in the adjacency boundary.
        if current["outputFrameOrdinal"] != previous["outputFrameOrdinal"] + 1:
            raise ValueError("review rows contain a missing or skipped output frame")
        if current["parentVideoSha256"].casefold() != previous["parentVideoSha256"].casefold():
            raise ValueError("review rows do not share one verified parent source")
        if current["parentFrameIndex"] != previous["parentFrameIndex"] + 1:
            raise ValueError("review rows contain a repeated or skipped parent exposure")


def source_exposure_crop_window(
    selected_receipt: dict[str, Any],
    inference_receipt: dict[str, Any],
) -> tuple[float, float]:
    """Return inference-local bounds for the selected cut's actual exposures.

    The selected interval's requested seek time can differ from the first
    decoded source exposure. Crop model output by the verified exposure clocks,
    not by subtracting requested trim timestamps.
    """
    source_sha256 = selected_receipt.get("sourceVideoSha256")
    inference_sha256 = inference_receipt.get("sourceVideoSha256")
    if (
        any(
            not isinstance(value, str)
            or re.fullmatch(r"[0-9a-fA-F]{64}", value) is None
            for value in (source_sha256, inference_sha256)
        )
        or source_sha256.casefold() != inference_sha256.casefold()
    ):
        raise ValueError("selected and inference clocks do not share one verified source timeline")
    for key in ("sourceFps", "sourceOriginTimeSec"):
        if selected_receipt.get(key) != inference_receipt.get(key):
            raise ValueError("selected and inference clocks do not share one verified source timeline")
    selected_frames = selected_receipt.get("frames")
    inference_frames = inference_receipt.get("frames")
    try:
        inference_fps = float(inference_receipt["outputFps"])
        source_fps = float(selected_receipt["sourceFps"])
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        raise ValueError("source frame clocks lack valid frame rates") from error
    if (
        not isinstance(selected_frames, list) or not selected_frames
        or not isinstance(inference_frames, list) or not inference_frames
        or not math.isfinite(inference_fps) or inference_fps <= 0.0
        or not math.isfinite(source_fps) or source_fps <= 0.0
    ):
        raise ValueError("source frame clocks lack usable exposure rows")
    try:
        selected_times = [float(row["sourceTimeSec"]) for row in selected_frames]
        inference_times = [float(row["sourceTimeSec"]) for row in inference_frames]
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        raise ValueError("source frame clocks contain an invalid exposure time") from error
    if (
        not all(math.isfinite(value) for value in (*selected_times, *inference_times))
        or any(right < left for left, right in zip(selected_times, selected_times[1:]))
        or any(right < left for left, right in zip(inference_times, inference_times[1:]))
    ):
        raise ValueError("source frame clocks are not ordered exposure timelines")

    selected_start, selected_end = selected_times[0], selected_times[-1]
    # The selected cut can retain native-rate exposures while RECONSTRUCTION
    # runs at 30 fps. At a downsampled boundary, the nearest retained context
    # exposure may be one source tick away; include half a context tick plus
    # half a source tick for the two verified frame lattices' quantization.
    tolerance = max(1e-6, 0.51 / inference_fps + 0.51 / source_fps)
    selected_indices = [
        index for index, source_time in enumerate(inference_times)
        if selected_start - 1e-6 <= source_time <= selected_end + 1e-6
    ]
    if (
        not selected_indices
        or abs(inference_times[selected_indices[0]] - selected_start) > tolerance
        or abs(inference_times[selected_indices[-1]] - selected_end) > tolerance
    ):
        raise ValueError("inference context does not cover the selected source exposures")
    first_index, last_index = selected_indices[0], selected_indices[-1]
    return first_index / inference_fps, (last_index + 1) / inference_fps


def recover_materialized_cut_clock(
    *,
    selection: dict[str, Any],
    selected_video_path: Path,
    expected_parent_sha256: str | None = None,
    verified_exact_clock: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Rebuild a cut clock only from a hash-bound, directly materialized cut.

    The retained selection must identify the exact cut bytes, their parent video,
    and the crop interval. For older selection receipts that lack the explicit
    parent fields, recovery is limited to a direct source cut whose source and
    original-source spans agree. Decoded-frame matching then verifies that every
    cut exposure corresponds to its claimed parent exposure.
    """
    selected_video_path = selected_video_path.expanduser().resolve()
    if not selected_video_path.is_file():
        raise ValueError("selected cut is unavailable for source-clock recovery")
    # The path in the selection receipt records where the cut was first
    # materialized. Current bytes are authorized below by their retained hash.
    selected_sha = sha256_file(selected_video_path)
    if str(selection.get("selectedSegmentSha256") or "").casefold() != selected_sha:
        raise ValueError("selection receipt is not bound to the selected cut bytes")
    materialization = str(selection.get("selectedSegmentMaterialization") or "")
    if materialization not in {"trimmed_source_window", "trimmed_ranked_window", "source_copy_full_range"}:
        raise ValueError("selected cut does not have a recoverable direct-materialization marker")

    parent_value = selection.get("selectedSegmentSourceVideoPath")
    crop_start_value = selection.get("selectedSegmentCropStartSeconds")
    crop_end_value = selection.get("selectedSegmentCropEndSeconds")
    parent_sha_value = selection.get("selectedSegmentSourceVideoSha256")
    if not parent_value:
        # Compatibility with retained receipts produced before the explicit
        # materialization lineage fields were added. Do not infer through a
        # detection proxy or an interval expressed in another video's clock.
        source_path_value = selection.get("sourceVideoPath")
        detection_path_value = selection.get("detectionSourceVideoPath")
        span = selection.get("selectedSpanInOriginalSource")
        if (
            not source_path_value
            or (detection_path_value and Path(str(detection_path_value)).expanduser().resolve()
                != Path(str(source_path_value)).expanduser().resolve())
            or not isinstance(span, dict)
        ):
            raise ValueError("selected cut parent source is not unambiguously recorded")
        parent_value = source_path_value
        crop_start_value = span.get("startSeconds")
        crop_end_value = span.get("endSeconds")
    parent_path = Path(str(parent_value)).expanduser().resolve()
    if not parent_path.is_file():
        raise ValueError("selected cut parent source is unavailable")
    recorded_parent_hash = (
        parent_sha_value
        or selection.get("sourceVideoSha256")
        or selection.get("originalSourceVideoSha256")
    )
    actual_parent_sha = sha256_file(parent_path)
    if recorded_parent_hash and actual_parent_sha != str(recorded_parent_hash).casefold():
        raise ValueError("selected cut parent source bytes changed since materialization")
    try:
        crop_start = float(crop_start_value)
        crop_end = float(crop_end_value)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError("selected cut materialization interval is unavailable") from error
    if not math.isfinite(crop_start) or not math.isfinite(crop_end) or crop_start < 0.0 or crop_end <= crop_start:
        raise ValueError("selected cut materialization interval is invalid")

    if materialization == "source_copy_full_range":
        if crop_start != 0.0 or sha256_file(parent_path) != selected_sha:
            raise ValueError("full-source cut copy identity could not be verified")
    elif materialization == "trimmed_ranked_window" and not selection.get("selectedSegmentSourceVideoPath"):
        # This marker can refer to a ranker proxy in historical manifests, so
        # only accept it when the exact parent is named explicitly.
        raise ValueError("ranked cut parent source is not explicitly recorded")

    if verified_exact_clock is not None:
        # A verified direct ordinal cut can have CFR-shaped PTS. Do not infer
        # its provenance from cadence: the retained integer ledger owns it.
        exact = verified_exact_clock["exactOrdinalInterval"]
        if (
            verified_exact_clock.get("frameClockComposition") is not None
            or verified_exact_clock.get("sourceVideoSha256") != actual_parent_sha
            or verified_exact_clock.get("outputVideoSha256") != selected_sha
            or verified_exact_clock.get("cropStartSeconds") != crop_start
            or verified_exact_clock.get("cropEndSeconds") != crop_end
        ):
            raise ValueError("verified exact cut clock conflicts with its materialization lineage")
        receipt = build_exact_source_interval_clock(
            source_video_path=parent_path,
            output_video_path=selected_video_path,
            source_ordinals=exact["sourceOrdinals"],
            crop_start_seconds=crop_start,
            crop_end_seconds=crop_end,
        )
        if any(
            verified_exact_clock.get(key) != value
            for key, value in receipt.items()
            if key not in {"sourceVideoPath", "outputVideoPath"}
        ):
            raise ValueError("verified exact cut clock differs from decoded exposure lineage")
        # Preserve the existing crop guard as well as the stronger clock
        # identity check above. The exact builder already proves pixel order.
        exposure_tolerance = max(1e-6, 0.51 / float(receipt["sourceFps"]))
        if (receipt["frames"][0]["sourceTimeSec"] < crop_start - exposure_tolerance
                or receipt["frames"][-1]["sourceTimeSec"] >= crop_end + exposure_tolerance):
            raise ValueError("selected cut clock exposures extend outside the approved materialization interval")
        if expected_parent_sha256 and actual_parent_sha != expected_parent_sha256.casefold():
            raise ValueError("selected cut parent source hash conflicts with inference context clock")
        return receipt

    selected_metadata = read_basic_video_metadata(selected_video_path)
    try:
        receipt = build_source_frame_clock(
            source_video_path=parent_path,
            output_video_path=selected_video_path,
            crop_start_seconds=crop_start,
            crop_end_seconds=crop_end,
            output_fps=float(selected_metadata.fps),
        )
    except ValueError:
        # A retained direct cut from an irregular parent cannot be reconstructed
        # on a nominal-FPS lattice. Reconcile decoded child PTS against the
        # parent's verified integer PTS ledger instead; no cadence is guessed.
        source_ticks, source_base = _read_decoded_frame_pts_ticks(
            parent_path, video_role="retained cut parent",
        )
        try:
            _verify_timestamp_rows(
                [float(tick * source_base) for tick in source_ticks],
                float(source_base), expected_fps=float(read_basic_video_metadata(parent_path).fps),
                expected_frame_count=len(source_ticks), video_role="retained cut parent",
            )
        except ValueError:
            output_ticks, output_base = _read_decoded_frame_pts_ticks(
                selected_video_path, video_role="retained exact cut",
            )
            parent_times = [float(tick * source_base) for tick in source_ticks]
            output_times = [float(tick * output_base) for tick in output_ticks]
            if not output_times:
                raise ValueError("retained exact cut has no decoded PTS")
            interval_ordinals = [
                index for index, timestamp in enumerate(parent_times)
                if crop_start <= timestamp < crop_end
            ]
            if not interval_ordinals:
                raise ValueError("retained exact cut interval contains no parent exposures")
            interval_origin = parent_times[interval_ordinals[0]]
            tolerance = max(float(source_base), float(output_base)) * 1.1
            ordinals = []
            for output_time in output_times:
                matches = [
                        index for index in interval_ordinals
                        if abs(parent_times[index] - (interval_origin + output_time)) <= tolerance
                ]
                if len(matches) != 1:
                    raise ValueError("retained cut PTS do not map uniquely to parent exposures")
                ordinals.append(matches[0])
            if ordinals != list(range(ordinals[0], ordinals[0] + len(ordinals))):
                raise ValueError("retained cut does not map to a contiguous parent exposure interval")
            if (parent_times[ordinals[0]] < crop_start - tolerance
                    or parent_times[ordinals[-1]] >= crop_end + tolerance):
                raise ValueError("retained cut exposures fall outside the approved interval")
            receipt = build_exact_source_interval_clock(
                source_video_path=parent_path, output_video_path=selected_video_path,
                source_ordinals=ordinals, crop_start_seconds=crop_start,
                crop_end_seconds=crop_end,
            )
    if recorded_parent_hash and receipt.get("sourceVideoSha256") != str(recorded_parent_hash).casefold():
        raise ValueError("selected cut recovered clock source hash does not match its receipt")
    first_exposure = float(receipt["frames"][0]["sourceTimeSec"])
    last_exposure = float(receipt["frames"][-1]["sourceTimeSec"])
    exposure_tolerance = max(1e-6, 0.51 / float(receipt["sourceFps"]))
    if first_exposure < crop_start - exposure_tolerance or last_exposure >= crop_end + exposure_tolerance:
        raise ValueError("selected cut clock exposures extend outside the approved materialization interval")
    if materialization != "source_copy_full_range":
        _verify_decoded_cut_exposures(
            parent_path,
            selected_video_path,
            receipt,
            require_unique=not bool(recorded_parent_hash or expected_parent_sha256),
        )
    upstream_clock_path = source_frame_clock_path_for_video(parent_path)
    if upstream_clock_path.is_file():
        upstream = load_verified_source_frame_clock(
            upstream_clock_path,
            expected_video_path=parent_path,
        )
        receipt = compose_source_frame_clocks(upstream, receipt)
    if expected_parent_sha256 and receipt["sourceVideoSha256"] != str(expected_parent_sha256).casefold():
        raise ValueError("selected cut parent source hash conflicts with inference context clock")
    return receipt


def _verify_decoded_cut_exposures(
    parent_video_path: Path,
    cut_video_path: Path,
    receipt: dict[str, Any],
    *,
    require_unique: bool,
) -> None:
    """Verify cut frames against their mapped parent exposures after transcoding."""
    try:
        import cv2
        import numpy as np
    except ImportError as error:
        raise ValueError("decoded-frame verification is unavailable") from error
    parent = cv2.VideoCapture(str(parent_video_path))
    cut = cv2.VideoCapture(str(cut_video_path))
    if not parent.isOpened() or not cut.isOpened():
        parent.release()
        cut.release()
        raise ValueError("could not decode selected cut and its parent source")
    rows = receipt.get("frames")
    if not isinstance(rows, list) or not rows:
        parent.release()
        cut.release()
        raise ValueError("selected cut clock has no exposure rows")
    try:
        source_count = int(receipt["sourceFrameCount"])
        expected_indices = [int(row["sourceFrameIndex"]) for row in rows]
        window_start = max(0, min(expected_indices) - 2)
        window_end = min(source_count, max(expected_indices) + 3)
        parent.set(cv2.CAP_PROP_POS_FRAMES, window_start)
        source_frames = {}
        for source_index in range(window_start, window_end):
            ok, frame = parent.read()
            if not ok:
                raise ValueError("parent source ended before its verified clock exposures")
            frame = cv2.resize(frame, (64, 64), interpolation=cv2.INTER_AREA)
            source_frames[source_index] = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).astype(np.float32)
        for row in rows:
            ok, frame = cut.read()
            if not ok:
                raise ValueError("selected cut ended before its verified clock")
            frame = cv2.resize(frame, (64, 64), interpolation=cv2.INTER_AREA)
            cut_gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).astype(np.float32)
            expected = int(row["sourceFrameIndex"])
            # Reject ambiguous/reordered matches. Exact encoding differs after
            # the cut transcode, so compare the claimed exposure with its nearby
            # competing frames. The retained interval/hash/producer receipt bound
            # the search to this part of the parent rather than scanning the clip.
            competitors = range(max(0, expected - 2), min(source_count, expected + 3))
            errors = {
                index: float(np.mean(np.abs(cut_gray - source_frames[index])))
                for index in competitors
            }
            if expected not in errors or min(errors, key=errors.get) != expected:
                raise ValueError("selected cut exposure does not match its claimed parent frame")
            runner_up = min(value for index, value in errors.items() if index != expected)
            if require_unique and not runner_up > errors[expected] + 1e-6:
                raise ValueError("selected cut exposure is ambiguous in the parent source")
        if cut.read()[0]:
            raise ValueError("selected cut has more frames than its verified clock")
    finally:
        parent.release()
        cut.release()


def _finite_seconds(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _recover_ranked_chunk_source_clock(
    chunk_video_path: Path,
    *,
    expected_source_sha256: str | None = None,
) -> dict[str, Any] | None:
    """Rebuild a ranked chunk's decode-verified clock against its original source.

    A ranked chunk is a crop of the original source recorded by its own
    candidate workspace selection (``sourceChunkHint``). Rebuild that crop clock
    and require every chunk frame to decode-match its claimed original-source
    exposure, so the chunk's absolute source exposures are proven from pixels
    rather than assumed from frame counts or a shared origin. Returns ``None``
    when the workspace receipt is missing/inconsistent or the decode does not
    confirm the mapping; it never fabricates lineage.
    """
    from .reconstruction_compat import loads_reconstruction_metadata

    chunk_video_path = chunk_video_path.expanduser().resolve()
    selection_path = (
        chunk_video_path.parent.parent / "segment_detection" / "segment_selection.json"
    )
    if not chunk_video_path.is_file() or not selection_path.is_file():
        return None
    try:
        selection = loads_reconstruction_metadata(selection_path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError, TypeError):
        return None
    if not isinstance(selection, dict):
        return None
    hint = selection.get("sourceChunkHint")
    source_value = selection.get("sourceVideoPath")
    detection_value = (
        selection.get("detectionSourceVideoPath")
        or selection.get("selectedSegmentSourceVideoPath")
    )
    if not isinstance(hint, dict) or not source_value or not detection_value:
        return None
    original_source = Path(str(source_value)).expanduser().resolve()
    detection_source = Path(str(detection_value)).expanduser().resolve()
    if detection_source != chunk_video_path or not original_source.is_file():
        return None
    crop_start = _finite_seconds(hint.get("startSeconds"))
    crop_end = _finite_seconds(hint.get("endSeconds"))
    if crop_start is None or crop_end is None or crop_start < 0.0 or crop_end <= crop_start:
        return None
    try:
        receipt = build_source_frame_clock(
            source_video_path=original_source,
            output_video_path=chunk_video_path,
            crop_start_seconds=crop_start,
            crop_end_seconds=crop_end,
            output_fps=float(read_basic_video_metadata(chunk_video_path).fps),
        )
        recorded_source_sha = str(selection.get("sourceVideoSha256") or "").casefold()
        if (recorded_source_sha
                and recorded_source_sha != str(receipt.get("sourceVideoSha256") or "").casefold()):
            return None
        if (expected_source_sha256
                and str(receipt.get("sourceVideoSha256") or "").casefold()
                != str(expected_source_sha256).casefold()):
            return None
        _verify_decoded_cut_exposures(
            original_source, chunk_video_path, receipt, require_unique=True)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None
    return receipt


def _resolve_shared_ranked_chunk_source(
    *,
    selected_parent_video_path: Path,
    selected_parent_video_sha: str,
    motion_clock_source_path: Path,
    motion_clock_source_sha: str,
) -> dict[str, Any] | None:
    """Prove a retained reconstruction and a new cut share one original source.

    The new cut's parent chunk and the retained motion clock's source chunk must
    each independently decode-verify against the same original source before the
    two clocks may be compared in that shared source domain.
    """
    selected_clock = _recover_ranked_chunk_source_clock(selected_parent_video_path)
    if (selected_clock is None or str(selected_clock.get("outputVideoSha256") or "").casefold()
            != selected_parent_video_sha.casefold()):
        return None
    motion_clock = _recover_ranked_chunk_source_clock(motion_clock_source_path)
    if (motion_clock is None or str(motion_clock.get("outputVideoSha256") or "").casefold()
            != motion_clock_source_sha.casefold()):
        return None
    selected_source_sha = str(selected_clock.get("sourceVideoSha256") or "").casefold()
    motion_source_sha = str(motion_clock.get("sourceVideoSha256") or "").casefold()
    # The original source may exist as independent byte-identical copies in each
    # workspace, so shared identity is bound by content hash, not path.
    selected_source_path = Path(str(selected_clock.get("sourceVideoPath"))).expanduser().resolve()
    if (not selected_source_sha or selected_source_sha != motion_source_sha
            or not selected_source_path.is_file()
            or sha256_file(selected_source_path) != selected_source_sha
            or selected_clock.get("sourceFps") != motion_clock.get("sourceFps")
            or selected_clock.get("sourceFrameCount") != motion_clock.get("sourceFrameCount")):
        return None
    return {
        "sourceVideoPath": str(selected_clock.get("sourceVideoPath")),
        "sourceVideoSha256": selected_source_sha,
        "selectedChunkClock": selected_clock,
        "motionChunkClock": motion_clock,
    }


def verified_source_timeline_mapping(
    *,
    workspace: Path,
    source_pose: dict[str, Any],
    clock_receipt: dict[str, Any],
    expected_motion_video_path: Path | None = None,
    source_pose_reference_path: Path | None = None,
) -> dict[str, Any] | None:
    """Prove exact selected-cut pose exposure lineage against a parent clock.

    The selected interval start is request metadata, not the first decoded
    exposure. This mapping binds the selected video, source-pose payload,
    selected-cut clock, and motion-input clock before exposing frame lineage.
    """
    from .reconstruction_compat import loads_reconstruction_metadata

    if not isinstance(source_pose, dict) or not isinstance(clock_receipt, dict):
        return None
    workspace = workspace.expanduser().resolve()
    selection_path = workspace / "segment_detection" / "segment_selection.json"
    selected_video_path = workspace / "input" / "selected_segment.mp4"
    reference_path = (
        source_pose_reference_path.expanduser().resolve()
        if source_pose_reference_path is not None
        else workspace / "segment_detection" / "exact_source_pose_reference.json"
    )

    def optional_float(value: Any) -> float | None:
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
        return number if math.isfinite(number) else None

    def optional_int(value: Any) -> int | None:
        if isinstance(value, bool):
            return None
        try:
            number = int(value)
        except (TypeError, ValueError, OverflowError):
            return None
        return number if number == value else None

    copy_clock_fields = (
        "schemaVersion", "sourceVideoSha256", "sourceFps", "sourceFrameCount",
        "sourceOriginTimeSec", "outputVideoSha256", "outputFps", "outputFrameCount",
        "cropStartSeconds", "cropEndSeconds", "sourcePtsVerification",
        "outputPtsVerification", "frames",
    )

    def original_clock_authority_for_copy(
        selected_clock: dict[str, Any],
    ) -> tuple[Path, str] | None:
        """Retain the original receipt identity only for a verified byte copy."""
        original_video_value = selected_clock.get("parentOutputVideoPath")
        original_video_sha = str(selected_clock.get("parentOutputVideoSha256") or "").casefold()
        if (not original_video_value or not original_video_sha
                or not selected_clock.get("timelinePreservingTransform")):
            return None
        original_video = Path(str(original_video_value)).expanduser().resolve()
        if (not original_video.is_file()
                or sha256_file(original_video) != selected_video_sha
                or original_video_sha != selected_video_sha):
            return None
        original_receipt_path = source_frame_clock_path_for_video(original_video)
        try:
            original_clock = load_verified_source_frame_clock(
                original_receipt_path, expected_video_path=original_video)
        except (OSError, ValueError, TypeError, AttributeError):
            return None
        if any(original_clock.get(key) != selected_clock.get(key) for key in copy_clock_fields):
            return None
        return original_receipt_path.resolve(), sha256_file(original_receipt_path)

    def verified_nested_materialization(
        selection: dict[str, Any], selected_clock: dict[str, Any],
        selected_sha: str, parent_video: Path, parent_sha: str,
    ) -> dict[str, Any] | None:
        """Verify a reviewed local cut whose clock maps into its raw parent.

        The selection span is local to the materialized cut.  The immutable
        attempt manifest and current review receipt bind that cut to the raw
        source and its crop clock; they must both agree before translating the
        local interval into parent time.
        """
        provenance = selection.get("sourceAttemptProvenance")
        if not isinstance(provenance, dict):
            return None

        def retained_json(path_key: str, sha_key: str) -> tuple[dict[str, Any], Path] | None:
            raw_path = provenance.get(path_key)
            expected_sha = str(provenance.get(sha_key) or "").casefold()
            if not raw_path or len(expected_sha) != 64:
                return None
            path = Path(str(raw_path)).expanduser().resolve()
            try:
                data = path.read_bytes()
                if hashlib.sha256(data).hexdigest() != expected_sha:
                    return None
                value = loads_reconstruction_metadata(data.decode("utf-8-sig"))
            except (OSError, UnicodeError, ValueError, TypeError):
                return None
            return (value, path) if isinstance(value, dict) else None

        manifest_item = retained_json("originalManifestPath", "originalManifestSha256")
        review_item = retained_json("currentReviewReceipt", "currentReviewReceiptSha256")
        if manifest_item is None or review_item is None:
            return None
        manifest, manifest_path = manifest_item
        review, review_path = review_item
        if manifest.get("sourceIdentityVerified") is not True:
            return None

        original_source = Path(str(manifest.get("sourcePath") or "")).expanduser().resolve()
        candidate_video = Path(str(manifest.get("candidateVideo") or "")).expanduser().resolve()
        original_clock_path = Path(str(manifest.get("clockPath") or "")).expanduser().resolve()
        original_source_sha = str(manifest.get("sourceSha256") or "").casefold()
        candidate_sha = str(manifest.get("candidateVideoSha256") or "").casefold()
        clock_sha = str(manifest.get("clockSha256") or "").casefold()
        span = selection.get("selectedSpanInOriginalSource")
        local_start = optional_float(span.get("startSeconds")) if isinstance(span, dict) else None
        local_end = optional_float(span.get("endSeconds")) if isinstance(span, dict) else None
        selected_fps = optional_float(selected_clock.get("outputFps"))
        selected_count = optional_int(selected_clock.get("outputFrameCount"))
        crop_start = optional_float(selected_clock.get("cropStartSeconds"))
        crop_end = optional_float(selected_clock.get("cropEndSeconds"))
        selected_origin = optional_float(selected_clock.get("sourceOriginTimeSec"))
        if (original_source != parent_video or original_source_sha != parent_sha
                or not original_source.is_file() or sha256_file(original_source) != parent_sha
                or candidate_sha != selected_sha or not candidate_video.is_file()
                or sha256_file(candidate_video) != selected_sha
                or not original_clock_path.is_file() or len(clock_sha) != 64
                or sha256_file(original_clock_path) != clock_sha
                or selected_fps is None or selected_fps <= 0 or selected_count is None
                or selected_count <= 0 or crop_start is None or crop_end is None
                or crop_end <= crop_start or selected_origin is None
                or local_start is None or local_end is None or local_end <= local_start):
            return None
        try:
            original_clock = load_verified_source_frame_clock(
                original_clock_path, expected_video_path=candidate_video)
        except (OSError, ValueError, TypeError, AttributeError):
            return None
        semantic_fields = (
            "schemaVersion", "sourceVideoSha256", "sourceFps", "sourceFrameCount",
            "sourceOriginTimeSec", "outputVideoSha256", "outputFps", "outputFrameCount",
            "cropStartSeconds", "cropEndSeconds", "sourcePtsVerification",
            "outputPtsVerification", "frames",
        )
        if (any(original_clock.get(key) != selected_clock.get(key) for key in semantic_fields)
                or str(original_clock.get("sourceVideoSha256") or "").casefold() != parent_sha
                or str(original_clock.get("outputVideoSha256") or "").casefold() != selected_sha):
            return None
        frames = original_clock.get("frames")
        if not isinstance(frames, list) or len(frames) != selected_count or not frames:
            return None
        frame_ids = [optional_int(row.get("sourceFrameIndex"))
                     for row in frames if isinstance(row, dict)]
        if len(frame_ids) != selected_count or any(index is None for index in frame_ids):
            return None
        if (manifest.get("sourceFramesHalfOpen") != [min(frame_ids), max(frame_ids) + 1]
                or manifest.get("outputFrameCount") != selected_count
                or str(manifest.get("clockSourceSha256") or "").casefold() != parent_sha
                or optional_float(manifest.get("sourceFps")) is None
                or abs(float(manifest["sourceFps"]) - float(original_clock["sourceFps"])) > 1e-7
                or manifest.get("clockFirst") != frames[0]
                or manifest.get("clockLast") != frames[-1]):
            return None
        manifest_times = manifest.get("sourceSeconds")
        if (not isinstance(manifest_times, list) or len(manifest_times) != 2
                or optional_float(manifest_times[0]) is None
                or optional_float(manifest_times[1]) is None
                or abs(float(manifest_times[0]) - crop_start) > 1e-6
                or abs(float(manifest_times[1]) - crop_end) > 1e-6):
            return None

        # The review is authoritative for the currently selected local cut;
        # the older manifest only establishes its immutable crop lineage.
        review_cut_path = Path(str(review.get("selectedCutPath") or "")).expanduser().resolve()
        if (str(review.get("selectedCutSha256") or "").casefold() != selected_sha
                or str(review.get("parentChunkSha256") or "").casefold() != selected_sha
                or str(review.get("rawSourceSha256") or "").casefold() != parent_sha
                or not review_cut_path.is_file() or sha256_file(review_cut_path) != selected_sha
                or Path(str(review.get("rawSourcePath") or "")).expanduser().resolve() != parent_video
                or not Path(str(review.get("parentChunkPath") or "")).expanduser().resolve().is_file()
                or sha256_file(Path(str(review["parentChunkPath"])).expanduser().resolve()) != selected_sha
                or review.get("phasePassed") is not True):
            return None
        review_clock_path = review.get("sourceFrameClockPath")
        review_clock_sha = str(review.get("sourceFrameClockSha256") or "").casefold()
        if review_clock_path:
            review_clock_path = Path(str(review_clock_path)).expanduser().resolve()
            if (not review_clock_path.is_file() or len(review_clock_sha) != 64
                    or sha256_file(review_clock_path) != review_clock_sha):
                return None
            try:
                review_clock = load_verified_source_frame_clock(
                    review_clock_path, expected_video_path=review_cut_path)
            except (OSError, ValueError, TypeError, AttributeError):
                return None
            if any(review_clock.get(key) != selected_clock.get(key) for key in semantic_fields):
                return None
        elif review_clock_sha:
            return None
        review_start = optional_float(review.get("selectedStart"))
        review_end = optional_float(review.get("selectedEnd"))
        local_duration = selected_count / selected_fps
        tolerance = 1.0 / selected_fps + 1e-6
        if (review_start is None or review_end is None
                or abs(review_start - local_start) > 1e-6
                or abs(review_end - local_end) > 1e-6
                or abs(local_start) > tolerance
                or abs(local_end - local_duration) > tolerance):
            return None
        return {
            "originSeconds": crop_start + selected_origin,
            "endSeconds": crop_end + selected_origin,
            "localStartSeconds": local_start,
            "localEndSeconds": local_end,
            "originalManifestPath": str(manifest_path),
            "originalManifestSha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
            "reviewReceiptPath": str(review_path),
            "reviewReceiptSha256": hashlib.sha256(review_path.read_bytes()).hexdigest(),
            "materializationClockPath": str(original_clock_path),
            "materializationClockSha256": clock_sha,
        }

    nested_materialization: dict[str, Any] | None = None
    shared_source: dict[str, Any] | None = None
    copied_parent_end: float | None = None
    try:
        selection_bytes = selection_path.read_bytes()
        selection = loads_reconstruction_metadata(selection_bytes.decode("utf-8-sig"))
        reference = loads_reconstruction_metadata(reference_path.read_text(encoding="utf-8"))
        selected_video_sha = sha256_file(selected_video_path)
        selected_sha_receipt = str(selection.get("selectedSegmentSha256") or "").casefold()
        span = selection.get("selectedSpanInOriginalSource")
        materialization_parent = selection.get("selectedSegmentSourceVideoPath")
        parent_video_path = Path(str(materialization_parent or selection.get("sourceVideoPath") or "")).expanduser().resolve()
        selection_source_video_path = parent_video_path
        origin = optional_float(span.get("startSeconds")) if isinstance(span, dict) else None
        source_pose_video_sha = str(reference.get("sourceVideoSha256") or "").casefold()
        source_pose_reference_sha = sha256_file(reference_path)

        parent_output_path = Path(str(clock_receipt.get("outputVideoPath") or "")).expanduser().resolve()
        if expected_motion_video_path is not None and parent_output_path != expected_motion_video_path.expanduser().resolve():
            return None
        parent_clock_path = source_frame_clock_path_for_video(parent_output_path)
        parent_clock = load_verified_source_frame_clock(
            parent_clock_path,
            expected_video_path=parent_output_path,
        )
        # The argument is a caller-provided handoff; the on-disk, hash-verified
        # receipt remains authoritative and must agree on its source identity.
        for key in ("sourceVideoPath", "sourceVideoSha256", "outputVideoPath", "outputVideoSha256"):
            if clock_receipt.get(key) != parent_clock.get(key):
                return None
        parent_clock_sha = str(parent_clock.get("sourceVideoSha256") or "").casefold()
        parent_video_sha = sha256_file(parent_video_path)
        selection_source_video_sha = parent_video_sha
        parent_clock_receipt_sha = sha256_file(parent_clock_path)
        selected_clock_path = source_frame_clock_path_for_video(selected_video_path)
        selected_clock = load_verified_source_frame_clock(
            selected_clock_path,
            expected_video_path=selected_video_path,
        )
        selected_clock_sha = sha256_file(selected_clock_path)
        selected_clock_receipt_path = selected_clock_path.resolve()
        # Map in the nearest source domain shared by the selected-cut and
        # motion-input clocks. A selection manifest may name an ancestor raw
        # file while both verified clocks correctly map through an intermediate
        # materialized parent; keep that ancestor as separate provenance.
        clock_source_path = Path(str(selected_clock.get("sourceVideoPath") or "")).expanduser().resolve()
        clock_source_sha = str(selected_clock.get("sourceVideoSha256") or "").casefold()
        motion_clock_source_path = Path(str(parent_clock.get("sourceVideoPath") or "")).expanduser().resolve()
        trimmed_materialization = bool(
            materialization_parent
            and selection.get("selectedSegmentMaterialization") == "trimmed_source_window"
        )
        if (trimmed_materialization
                and str(selection.get("selectedSegmentSourceVideoSha256") or "").casefold()
                != parent_video_sha):
            return None
        # A relocated byte-identical parent is the same exposure domain, not
        # an intermediate crop. Enter ancestor-clock reconciliation only for
        # different content; otherwise it incorrectly applies discovery-span
        # timing to an explicitly recorded immediate materialization parent.
        if clock_source_sha != parent_video_sha:
            selected_crop = optional_float(selected_clock.get("cropStartSeconds"))
            selected_clock_origin = optional_float(selected_clock.get("sourceOriginTimeSec"))
            local_start = optional_float(span.get("startSeconds")) if isinstance(span, dict) else None
            if trimmed_materialization:
                # The cut's verified clock is expressed in the original
                # ancestor domain, while its selection interval is local to
                # the immediate parent chunk. Re-open that parent's clock and
                # establish the exact exposure rows before composing domains.
                materialization_clock_path = source_frame_clock_path_for_video(parent_video_path)
                materialization_clock = load_verified_source_frame_clock(
                    materialization_clock_path, expected_video_path=parent_video_path)
                child_fps = optional_float(materialization_clock.get("outputFps"))
                child_count = optional_int(materialization_clock.get("outputFrameCount"))
                parent_origin = optional_float(materialization_clock.get("sourceOriginTimeSec"))
                parent_crop_start = optional_float(materialization_clock.get("cropStartSeconds"))
                local_start = optional_float(selection.get("selectedSegmentCropStartSeconds"))
                local_end = optional_float(selection.get("selectedSegmentCropEndSeconds"))
                original_end = optional_float(span.get("endSeconds")) if isinstance(span, dict) else None
                local_span = selection.get("selectedSpan")
                if (
                    str(materialization_clock.get("outputVideoSha256") or "").casefold()
                        != parent_video_sha
                    or str(materialization_clock.get("sourceVideoSha256") or "").casefold()
                        != clock_source_sha
                    or str(selection.get("sourceVideoSha256") or "").casefold() != clock_source_sha
                    or sha256_file(Path(str(selection.get("sourceVideoPath") or "")).expanduser().resolve())
                        != clock_source_sha
                    or not child_fps or not child_count
                    or parent_origin is None or parent_crop_start is None
                    or selected_crop is None or selected_clock_origin is None
                    or local_start is None or local_end is None
                    or local_start < 0.0 or local_end <= local_start
                    or local_end > child_count / child_fps + 1.0 / child_fps + 1e-6
                    or abs(parent_origin - selected_clock_origin) > 1e-6
                    or origin is None or original_end is None
                ):
                    return None
                parent_offset = parent_crop_start + parent_origin
                if (abs(parent_offset + local_start - origin) > 1e-6
                        or abs(parent_offset + local_end - original_end) > 1e-6
                        or abs(selected_crop + selected_clock_origin - origin) > 1e-6):
                    return None
                if local_span is not None and (
                    not isinstance(local_span, dict)
                    or optional_float(local_span.get("startSeconds")) != local_start
                    or optional_float(local_span.get("endSeconds")) != local_end
                ):
                    return None
                # Recover the local trim against decoded child pixels before
                # accepting the retained composed exposure table.
                recovered_clock = recover_materialized_cut_clock(
                    selection=selection, selected_video_path=selected_video_path,
                    expected_parent_sha256=clock_source_sha,
                )
                composition = selected_clock.get("frameClockComposition")
                if (not isinstance(composition, dict)
                        or composition.get("intermediateVideoSha256") != parent_video_sha
                        or any(recovered_clock.get(key) != selected_clock.get(key)
                               for key in copy_clock_fields)):
                    return None
                nested_materialization = {
                    "originSeconds": origin,
                    "endSeconds": original_end,
                    "localStartSeconds": local_start,
                    "localEndSeconds": local_end,
                    "materializationClockPath": str(materialization_clock_path.resolve()),
                    "materializationClockSha256": sha256_file(materialization_clock_path),
                }
                parent_video_path = clock_source_path
                parent_video_sha = clock_source_sha
            copied_materialization = (
                materialization_parent
                and selection.get("selectedSegmentMaterialization") == "source_copy_full_range"
                and selection.get("selectedSegmentSourceVideoSha256") == selected_video_sha == parent_video_sha
            )
            if copied_materialization:
                # Selection is local to the already-cut video, but byte copies
                # retain the cut's clock in the original exposure domain.
                materialization_clock_path = source_frame_clock_path_for_video(parent_video_path)
                materialization_clock = load_verified_source_frame_clock(
                    materialization_clock_path, expected_video_path=parent_video_path)
                fps = optional_float(selected_clock.get("outputFps"))
                frame_count = optional_int(selected_clock.get("outputFrameCount"))
                local_end = optional_float(selection.get("selectedSegmentCropEndSeconds"))
                ancestor_end = optional_float(selected_clock.get("cropEndSeconds"))
                if (
                    any(materialization_clock.get(key) != selected_clock.get(key) for key in copy_clock_fields)
                    or optional_float(selection.get("selectedSegmentCropStartSeconds")) != 0.0
                    or not fps or not frame_count or local_end is None
                    or local_end <= (frame_count - 1) / fps
                    or ancestor_end is None or selected_clock_origin is None
                    or selected_crop is None or origin != 0.0
                ):
                    return None
                origin = local_start = selected_crop + selected_clock_origin
                copied_parent_end = ancestor_end + selected_clock_origin
            if (not trimmed_materialization and (not clock_source_path.is_file()
                    or sha256_file(clock_source_path) != clock_source_sha
                    # Both clocks were reopened and verified above. Distinct
                    # retained paths may be byte-identical source copies; path
                    # equality is not an exposure identity requirement.
                    or clock_source_sha != parent_clock_sha
                    or selected_crop is None or selected_clock_origin is None
                    or local_start is None
                    or abs(selected_crop + selected_clock_origin - local_start) > 1e-6
                    or optional_float(selected_clock.get("sourceOriginTimeSec"))
                    != optional_float(parent_clock.get("sourceOriginTimeSec")))):
                return None
            if not trimmed_materialization:
                parent_video_path = clock_source_path
                parent_video_sha = clock_source_sha
        selected_crop_start = optional_float(selected_clock.get("cropStartSeconds"))
        selected_clock_origin = optional_float(selected_clock.get("sourceOriginTimeSec"))
        if (not materialization_parent and isinstance(span, dict)
                and selected_crop_start is not None and selected_clock_origin is not None
                and origin is not None
                and abs(selected_crop_start + selected_clock_origin - origin) > 1e-6):
            nested_materialization = verified_nested_materialization(
                selection, selected_clock, selected_video_sha,
                parent_video_path, parent_video_sha)
            if nested_materialization is not None:
                origin = nested_materialization["originSeconds"]
        original_clock_authority = original_clock_authority_for_copy(selected_clock)
        if (origin is None and not materialization_parent and original_clock_authority
                and selected_clock.get("exactOrdinalInterval")
                and selected_clock["exactOrdinalInterval"] == parent_clock.get("exactOrdinalInterval")
                and selected_clock["frames"] == parent_clock["frames"]
                and selected_crop_start is not None and selected_clock_origin is not None):
            # A full exact-cut copy can record only the local selected span.
            # Translate it using the verified exposure receipt, not the
            # source discovery window or the nominal reconstruction FPS.
            local_span = selection.get("selectedSpan")
            detection_path = Path(str(selection.get("detectionSourceVideoPath") or "")).resolve()
            duration = selected_clock["outputFrameCount"] / selected_clock["outputFps"]
            local_end = optional_float(local_span.get("endSeconds")) if isinstance(local_span, dict) else None
            ancestor_end = optional_float(selected_clock.get("cropEndSeconds"))
            if (isinstance(local_span, dict)
                    and optional_float(local_span.get("startSeconds")) == 0.0
                    and local_end is not None and abs(local_end - duration) <= 1e-6
                    and ancestor_end is not None
                    and (detection_path == selected_video_path
                         or source_frame_clock_path_for_video(detection_path).resolve()
                         == original_clock_authority[0])):
                origin = selected_crop_start + selected_clock_origin
                copied_parent_end = ancestor_end + selected_clock_origin
        if copied_parent_end is not None and materialization_parent:
            selected_clock_receipt_path = materialization_clock_path.resolve()
            selected_clock_sha = sha256_file(materialization_clock_path)
        elif original_clock_authority is not None:
            selected_clock_receipt_path, selected_clock_sha = original_clock_authority
        if (materialization_parent and copied_parent_end is None
                and selection.get("selectedSegmentMaterialization") != "trimmed_source_window"):
            crop_start = optional_float(selection.get("selectedSegmentCropStartSeconds"))
            clock_origin = optional_float(selected_clock.get("sourceOriginTimeSec"))
            if crop_start is None or clock_origin is None:
                return None
            origin = crop_start + clock_origin
            recorded_parent_sha = selection.get("selectedSegmentSourceVideoSha256")
            if recorded_parent_sha and str(recorded_parent_sha).casefold() != parent_video_sha:
                return None

        lineage_rows = selected_clock.get("frames")
        lineage_parent_path = parent_video_path
        lineage_parent_sha = parent_video_sha
        lineage_parent_frame_count = optional_int(parent_clock.get("sourceFrameCount"))
        if parent_clock_sha != parent_video_sha:
            # The retained motion clock and this cut's parent may be distinct
            # intermediate chunks of one original source. Prove that shared
            # source from decoded pixels, then compare both clocks in it.
            shared_source = _resolve_shared_ranked_chunk_source(
                selected_parent_video_path=parent_video_path,
                selected_parent_video_sha=parent_video_sha,
                motion_clock_source_path=motion_clock_source_path,
                motion_clock_source_sha=parent_clock_sha,
            )
        if shared_source is not None:
            composed_selected = compose_source_frame_clocks(
                shared_source["selectedChunkClock"], selected_clock)
            composed_motion = compose_source_frame_clocks(
                shared_source["motionChunkClock"], parent_clock)
            if (str(composed_selected.get("sourceVideoSha256") or "").casefold()
                    != shared_source["sourceVideoSha256"]):
                return None
            lineage_rows = composed_selected.get("frames")
            if not isinstance(lineage_rows, list) or not lineage_rows:
                return None
            motion_exposures: dict[int, float] = {}
            for motion_row in composed_motion.get("frames") or []:
                if not isinstance(motion_row, dict):
                    return None
                motion_exposures[int(motion_row["sourceFrameIndex"])] = float(
                    motion_row["sourceTimeSec"])
            for selected_row in lineage_rows:
                selected_index = int(selected_row["sourceFrameIndex"])
                if (selected_index not in motion_exposures
                        or abs(motion_exposures[selected_index]
                               - float(selected_row["sourceTimeSec"])) > 1e-6):
                    return None
            lineage_parent_path = Path(str(composed_selected["sourceVideoPath"])).expanduser().resolve()
            lineage_parent_sha = str(composed_selected["sourceVideoSha256"]).casefold()
            lineage_parent_frame_count = optional_int(composed_selected.get("sourceFrameCount"))
    except (OSError, ValueError, TypeError, AttributeError):
        return None

    if (
        # selectedSegmentPath is provenance; the current cut is authenticated
        # by the exact recorded content hash and the verified frame clocks.
        not selected_sha_receipt
        or selected_sha_receipt != selected_video_sha
        or not lineage_parent_path.is_file()
        or source_pose_video_sha != selected_video_sha
        or (source_pose.get("sourceVideoSha256") is not None
            and str(source_pose["sourceVideoSha256"]).casefold() != selected_video_sha)
        or origin is None
        or origin < 0.0
    ):
        return None
    if shared_source is None and (
        parent_clock_sha != parent_video_sha
        or str(selected_clock.get("sourceVideoSha256") or "").casefold() != parent_video_sha
    ):
        return None

    frames = source_pose.get("frames")
    if (
        optional_float(source_pose.get("sourceTimeOriginSec")) is None
        or not isinstance(frames, list)
        or not frames
        or any(optional_float(frame.get("sourceTimeSec")) is None for frame in frames if isinstance(frame, dict))
        or any(not isinstance(frame, dict) for frame in frames)
    ):
        return None
    selected_clock_frames = selected_clock.get("frames")
    parent_clock_origin = optional_float(parent_clock.get("sourceOriginTimeSec"))
    selected_clock_origin = optional_float(selected_clock.get("sourceOriginTimeSec"))
    selected_clock_crop_start = optional_float(selected_clock.get("cropStartSeconds"))
    if (
        not isinstance(selected_clock_frames, list)
        or len(selected_clock_frames) != optional_int(selected_clock.get("outputFrameCount"))
        or parent_clock_origin is None
        or selected_clock_origin is None
        or selected_clock_crop_start is None
        or abs(parent_clock_origin - selected_clock_origin) > 1e-6
        or abs(selected_clock_crop_start + selected_clock_origin - origin) > 1e-6
    ):
        return None

    try:
        from .pose_fidelity import _canonical_source_pose_sha256

        pose_sha = _canonical_source_pose_sha256(source_pose)
    except (TypeError, ValueError):
        return None
    selected_output_fps = optional_float(selected_clock.get("outputFps"))
    parent_source_fps = optional_float(selected_clock.get("sourceFps"))
    if selected_output_fps is None or selected_output_fps <= 0.0 or parent_source_fps is None or parent_source_fps <= 0.0:
        return None
    selected_frame_lineage = [{
        "selectedFrameIndex": int(frame["outputFrameIndex"]),
        "selectedFrameTimeSec": int(frame["outputFrameIndex"]) / selected_output_fps,
        "parentSourceFrameIndex": int(frame["sourceFrameIndex"]),
        "parentSourceTimeSec": float(frame["sourceTimeSec"]),
    } for frame in lineage_rows]
    return {
        "schemaVersion": 1,
        "verified": True,
        "mappingKind": "selected_segment_to_parent_source",
        "selectedStartSeconds": origin,
        "originSeconds": origin,
        "selectedPoseLocalOriginSeconds": optional_float(source_pose.get("sourceTimeOriginSec")),
        "selectedFrameClockReceiptPath": str(selected_clock_receipt_path),
        "selectedFrameClockReceiptSha256": selected_clock_sha,
        "parentSourceFps": parent_source_fps,
        "selectedOutputFps": selected_output_fps,
        "selectedFrameCount": len(selected_frame_lineage),
        "selectedFrameLineage": selected_frame_lineage,
        "selectedSegmentPath": str(selected_video_path.resolve()),
        "selectedSegmentSha256": selected_video_sha,
        "parentSourceVideoPath": str(lineage_parent_path),
        "parentSourceSha256": lineage_parent_sha,
        "sourceVideoPath": str(lineage_parent_path),
        "sourceVideoSha256": lineage_parent_sha,
        "selectionSourceVideoPath": str(selection_source_video_path),
        "selectionSourceVideoSha256": selection_source_video_sha,
        "selectionReceiptPath": str(selection_path.resolve()),
        "selectionReceiptSha256": hashlib.sha256(selection_bytes).hexdigest(),
        "sourcePoseReferencePath": str(reference_path.resolve()),
        "sourcePoseReferenceSha256": source_pose_reference_sha,
        "sourcePosePayloadSha256": pose_sha,
        "clockReceiptPath": str(parent_clock_path.resolve()),
        "clockReceiptSha256": parent_clock_receipt_sha,
        "parentClockOutputSha256": str(parent_clock.get("outputVideoSha256") or "").casefold(),
        "parentClockSourceVideoSha256": parent_clock_sha,
        "parentSourceFrameCount": lineage_parent_frame_count,
        "parentSourceTimeOriginSec": optional_float(parent_clock.get("sourceOriginTimeSec")) or 0.0,
        "selectedEndSeconds": (
            copied_parent_end if copied_parent_end is not None
            else nested_materialization["endSeconds"] if nested_materialization is not None
            else optional_float(span.get("endSeconds")) if isinstance(span, dict) else None
        ),
        "nestedMaterialization": nested_materialization,
        "sharedSourceComposition": (
            None if shared_source is None else {
                "selectedChunkVideoSha256": str(
                    shared_source["selectedChunkClock"].get("outputVideoSha256") or "").casefold(),
                "motionChunkVideoSha256": str(
                    shared_source["motionChunkClock"].get("outputVideoSha256") or "").casefold(),
                "sharedSourceVideoPath": shared_source["sourceVideoPath"],
                "sharedSourceVideoSha256": shared_source["sourceVideoSha256"],
            }
        ),
    }


def rebind_source_frame_clock(
    receipt: dict[str, Any],
    *,
    output_video_path: Path,
    transform: str,
) -> dict[str, Any]:
    """Carry a clock through a timeline-preserving image transform, fail closed otherwise."""
    if receipt.get("schemaVersion") != SOURCE_FRAME_CLOCK_SCHEMA_VERSION:
        raise ValueError("cannot rebind an unverified legacy source frame clock")
    source_path = Path(str(receipt.get("sourceVideoPath", ""))).expanduser().resolve()
    parent_output_path = Path(str(receipt.get("outputVideoPath", ""))).expanduser().resolve()
    if (not source_path.is_file()
            or sha256_file(source_path) != receipt.get("sourceVideoSha256")):
        raise ValueError("cannot rebind source frame clock with a changed source video")
    if (not parent_output_path.is_file()
            or sha256_file(parent_output_path) != receipt.get("outputVideoSha256")):
        raise ValueError("cannot rebind source frame clock with a changed prepared input")
    _verify_constant_frame_rate_timestamps(
        source_path, expected_fps=float(receipt.get("sourceFps", 0.0)),
        expected_frame_count=int(receipt.get("sourceFrameCount", -1)), video_role="source",
    )
    _verify_constant_frame_rate_timestamps(
        parent_output_path, expected_fps=float(receipt.get("outputFps", 0.0)),
        expected_frame_count=int(receipt.get("outputFrameCount", -1)), video_role="prepared input",
    )
    output_video_path = output_video_path.expanduser().resolve()
    output_metadata = read_basic_video_metadata(output_video_path)
    # Container-reported FPS is duration-derived and shifts with a timestamp
    # origin; the decoded-PTS grid check below is the rate authority.
    if output_metadata.frame_count != int(receipt.get("outputFrameCount", -1)):
        raise ValueError(f"{transform} changed the source-clock frame timeline")
    output_verification = _verify_constant_frame_rate_timestamps(
        output_video_path, expected_fps=float(receipt.get("outputFps", 0.0)),
        expected_frame_count=int(receipt.get("outputFrameCount", -1)),
        video_role=f"{transform} output",
    )
    # The transformed file owns its own decoded PTS. A constant origin shift is
    # accepted only when every frame keeps its relative exposure time; the
    # receipt then records the transformed output's PTS, never the parent's.
    parent_pts = (receipt.get("outputPtsVerification") or {}).get("timestampsSec")
    output_pts = output_verification["timestampsSec"]
    if not isinstance(parent_pts, list) or len(parent_pts) != len(output_pts):
        raise ValueError(f"{transform} output has no comparable parent PTS timeline")
    relative_tolerance = min(
        max(float(output_verification["timeBaseSec"]), 1e-7) * 1.1,
        0.01 / float(receipt.get("outputFps", 0.0)),
    )
    if any(
        abs((float(output_pts[i]) - float(output_pts[0])) - (float(parent_pts[i]) - float(parent_pts[0])))
        > relative_tolerance
        for i in range(len(output_pts))
    ):
        raise ValueError(f"{transform} changed the relative frame timing of the source clock")
    rebound = dict(receipt)
    rebound["outputPtsVerification"] = output_verification
    rebound["parentOutputVideoPath"] = receipt.get("outputVideoPath")
    rebound["parentOutputVideoSha256"] = receipt.get("outputVideoSha256")
    rebound["outputVideoPath"] = str(output_video_path)
    rebound["outputVideoSha256"] = sha256_file(output_video_path)
    rebound["timelinePreservingTransform"] = transform
    return rebound


def rebind_existing_source_frame_clock_for_video_copy(
    *,
    source_video_path: Path,
    output_video_path: Path,
    transform: str,
    source_clock_path: Path | None = None,
) -> Path | None:
    """Rebind a verified clock only when a prepared copy is byte-identical."""
    source_video_path = source_video_path.expanduser().resolve()
    output_video_path = output_video_path.expanduser().resolve()
    input_clock_path = (
        source_clock_path.expanduser().resolve()
        if source_clock_path is not None
        else source_frame_clock_path_for_video(source_video_path)
    )
    output_clock_path = source_frame_clock_path_for_video(output_video_path)
    if not input_clock_path.is_file():
        return None
    try:
        # Matching FPS and frame count do not prove exposure identity.
        if sha256_file(source_video_path) != sha256_file(output_video_path):
            return None
        receipt = load_verified_source_frame_clock(
            input_clock_path,
            expected_video_path=source_video_path,
        )
        if source_video_path == output_video_path and input_clock_path == output_clock_path:
            return output_clock_path
        rebound = rebind_source_frame_clock(
            receipt,
            output_video_path=output_video_path,
            transform=transform,
        )
    except (OSError, ValueError, TypeError):
        return None
    return write_source_frame_clock(rebound, output_path=output_clock_path)


def rebind_source_frame_clock_for_exact_transcode(
    *,
    source_video_path: Path,
    output_video_path: Path,
    source_clock_path: Path | None = None,
    transform: str,
) -> Path | None:
    """Compose a source clock through a transcode only when decoded PTS prove 1:1 frames."""
    source_video_path = source_video_path.expanduser().resolve()
    output_video_path = output_video_path.expanduser().resolve()
    input_clock_path = (
        source_clock_path.expanduser().resolve()
        if source_clock_path is not None
        else source_frame_clock_path_for_video(source_video_path)
    )
    output_clock_path = source_frame_clock_path_for_video(output_video_path)
    if not input_clock_path.is_file() or source_video_path == output_video_path:
        return None
    try:
        upstream = load_verified_source_frame_clock(
            input_clock_path,
            expected_video_path=source_video_path,
        )
        source_metadata = read_basic_video_metadata(source_video_path)
        output_metadata = read_basic_video_metadata(output_video_path)
        source_pts, source_time_base = _read_decoded_frame_timestamps(
            source_video_path, video_role="transcode input",
        )
        output_pts, output_time_base = _read_decoded_frame_timestamps(
            output_video_path, video_role="transcode output",
        )
        source_verification = _verify_timestamp_rows(
            source_pts,
            source_time_base,
            expected_fps=float(source_metadata.fps),
            expected_frame_count=int(source_metadata.frame_count),
            video_role="transcode input",
        )
        output_verification = _verify_timestamp_rows(
            output_pts,
            output_time_base,
            expected_fps=float(output_metadata.fps),
            expected_frame_count=int(output_metadata.frame_count),
            video_role="transcode output",
        )
        if (
            source_metadata.frame_count != output_metadata.frame_count
            or abs(float(source_metadata.fps) - float(output_metadata.fps)) > 0.02
            or len(source_pts) != len(output_pts)
            or not source_pts
        ):
            raise ValueError("sanitizer transcode changed its decoded frame sequence")
        period = 1.0 / float(source_metadata.fps)
        tolerance = min(
            max(source_time_base, output_time_base, 1e-7) * 1.1,
            period * 0.01,
        )
        max_relative_pts_error = max(
            abs((output_pts[index] - output_pts[0]) - (source_pts[index] - source_pts[0]))
            for index in range(len(source_pts))
        )
        if max_relative_pts_error > tolerance:
            raise ValueError(
                "sanitizer transcode PTS do not preserve one-to-one source exposures"
            )

        downstream_frames = [
            {
                "outputFrameIndex": index,
                "sourceFrameIndex": index,
                "sourceTimeSec": source_pts[index],
            }
            for index in range(len(source_pts))
        ]
        downstream = {
            "schemaVersion": SOURCE_FRAME_CLOCK_SCHEMA_VERSION,
            "sourceVideoPath": str(source_video_path),
            "sourceVideoSha256": sha256_file(source_video_path),
            "sourceFps": float(source_metadata.fps),
            "sourceFrameCount": int(source_metadata.frame_count),
            "sourceOriginTimeSec": float(source_pts[0]),
            "outputVideoPath": str(output_video_path),
            "outputVideoSha256": sha256_file(output_video_path),
            "outputFps": float(output_metadata.fps),
            "outputFrameCount": len(output_pts),
            "cropStartSeconds": 0.0,
            "sourcePtsVerification": source_verification,
            "outputPtsVerification": output_verification,
            "frames": downstream_frames,
            "timelinePreservingTransform": transform,
            "transcodePtsProof": {
                "method": "decoded_frame_pts_and_order",
                "frameCount": len(source_pts),
                "maximumRelativePtsErrorSec": max_relative_pts_error,
                "toleranceSec": tolerance,
                "inputTimeBaseSec": source_time_base,
                "outputTimeBaseSec": output_time_base,
            },
        }
        composed = compose_source_frame_clocks(upstream, downstream)
        composed["timelinePreservingTransform"] = transform
        composed["transcodePtsProof"] = downstream["transcodePtsProof"]
        write_source_frame_clock(composed, output_path=output_clock_path)
        load_verified_source_frame_clock(
            output_clock_path,
            expected_video_path=output_video_path,
        )
        return output_clock_path
    except (OSError, ValueError, TypeError, KeyError, IndexError):
        output_clock_path.unlink(missing_ok=True)
        return None


def compose_source_frame_clocks(
    upstream: dict[str, Any],
    downstream: dict[str, Any],
) -> dict[str, Any]:
    """Compose output→intermediate and intermediate→source clocks exactly.

    Both inputs must already be verified receipts. Frame indices from the
    downstream receipt select rows in the upstream receipt, preserving the
    decoded source exposure identity (including repeated exposures).
    """
    if upstream.get("schemaVersion") != SOURCE_FRAME_CLOCK_SCHEMA_VERSION or \
            downstream.get("schemaVersion") != SOURCE_FRAME_CLOCK_SCHEMA_VERSION:
        raise ValueError("cannot compose an unverified legacy source frame clock")
    intermediate_path = Path(str(upstream.get("outputVideoPath", ""))).expanduser().resolve()
    downstream_source_path = Path(str(downstream.get("sourceVideoPath", ""))).expanduser().resolve()
    if (intermediate_path != downstream_source_path
            or str(upstream.get("outputVideoSha256", "")).casefold()
            != str(downstream.get("sourceVideoSha256", "")).casefold()):
        raise ValueError("source frame clocks do not share an exact intermediate video")
    upstream_frames = upstream.get("frames")
    downstream_frames = downstream.get("frames")
    if (not isinstance(upstream_frames, list) or not isinstance(downstream_frames, list)
            or len(upstream_frames) != int(upstream.get("outputFrameCount", -1))
            or len(downstream_frames) != int(downstream.get("outputFrameCount", -1))):
        raise ValueError("source frame clock composition has an incomplete frame table")

    composed_frames = []
    for output_index, output_row in enumerate(downstream_frames):
        if not isinstance(output_row, dict) or output_row.get("outputFrameIndex") != output_index:
            raise ValueError("downstream source frame clock is not an ordered frame table")
        intermediate_index = output_row.get("sourceFrameIndex")
        if type(intermediate_index) is not int or not 0 <= intermediate_index < len(upstream_frames):
            raise ValueError("downstream source frame clock references an invalid intermediate frame")
        source_row = upstream_frames[intermediate_index]
        if (not isinstance(source_row, dict)
                or source_row.get("outputFrameIndex") != intermediate_index):
            raise ValueError("upstream source frame clock is not an ordered frame table")
        source_index = source_row.get("sourceFrameIndex")
        source_time = source_row.get("sourceTimeSec")
        if (type(source_index) is not int or not isinstance(source_time, (int, float))
                or not math.isfinite(float(source_time))):
            raise ValueError("upstream source frame clock has an invalid source exposure")
        composed_frames.append({
            "outputFrameIndex": output_index,
            "sourceFrameIndex": source_index,
            "sourceTimeSec": float(source_time),
        })

    upstream_digest = hashlib.sha256(
        json.dumps(upstream, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    downstream_digest = hashlib.sha256(
        json.dumps(downstream, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    result = {
        "schemaVersion": SOURCE_FRAME_CLOCK_SCHEMA_VERSION,
        "sourceVideoPath": upstream["sourceVideoPath"],
        "sourceVideoSha256": upstream["sourceVideoSha256"],
        "sourceFps": upstream["sourceFps"],
        "sourceFrameCount": upstream["sourceFrameCount"],
        "sourceOriginTimeSec": upstream.get("sourceOriginTimeSec", 0.0),
        "outputVideoPath": downstream["outputVideoPath"],
        "outputVideoSha256": downstream["outputVideoSha256"],
        "outputFps": downstream["outputFps"],
        "outputFrameCount": downstream["outputFrameCount"],
        "cropStartSeconds": (
            float(upstream.get("cropStartSeconds", 0.0))
            + float(downstream.get("cropStartSeconds", 0.0))
        ),
        "sourcePtsVerification": upstream.get("sourcePtsVerification"),
        "outputPtsVerification": downstream.get("outputPtsVerification"),
        "frames": composed_frames,
        "frameClockComposition": {
            "intermediateVideoSha256": upstream["outputVideoSha256"],
            "upstreamReceiptSha256": upstream_digest,
            "downstreamReceiptSha256": downstream_digest,
        },
    }
    upstream_exact = upstream.get("exactOrdinalInterval")
    if isinstance(upstream_exact, dict):
        result["exactOrdinalInterval"] = {
            **upstream_exact,
            "sourceOrdinals": [row["sourceFrameIndex"] for row in composed_frames],
            "sourcePtsTicks": [
                upstream_exact["sourcePtsLedger"][row["sourceFrameIndex"]]
                for row in composed_frames
            ],
        }
    return result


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
