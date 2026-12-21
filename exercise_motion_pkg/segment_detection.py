from __future__ import annotations

import base64
import hashlib
import json
import logging
import math
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import re
from fractions import Fraction
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections.abc import Callable
import dataclasses
import os
import uuid
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path

import httpx
import numpy as np

from exercise_motion_pkg.ffmpeg_utils import resolve_ffmpeg_path
from exercise_motion_pkg.gpu_lock import wait_for_gpu_cooling

from exercise_motion_pkg.contact_sheet_guidance import CONTACT_SHEET_READING_INSTRUCTIONS
from exercise_motion_pkg.contact_sheet_crop import CONTACT_SHEET_CROP_POLICY_VERSION, persistent_border_crop
from exercise_motion_pkg.shared_llama_server import shared_llama_request_scope
from exercise_motion_pkg.review_questions import with_schema_choice_vocabulary
from exercise_motion_pkg.llama_defaults import (
    DEFAULT_LLAMA_CPP_IMAGE_MAX_TOKENS,
    DEFAULT_LLAMA_CPP_TEMPERATURE,
    DEFAULT_LLAMA_CPP_TOP_K,
    DEFAULT_LLAMA_CPP_TOP_P,
)
from exercise_motion_pkg.vlm_errors import (
    CriticalVlmInteractionError,
    critical_vlm_http_status_error,
    is_critical_vlm_interaction_error,
    wrap_vlm_infrastructure_error,
)
from exercise_motion_pkg.youtube_sanitization import sanitize_video_for_processing
from exercise_motion_pkg.video_utils import read_basic_video_metadata
from exercise_motion_pkg.source_frame_clock import (
    _read_decoded_frame_pts_ticks,
    _verify_timestamp_rows,
    load_verified_source_frame_clock,
    source_frame_clock_path_for_video,
    sha256_file,
    verified_review_frame_rows,
)


LOGGER = logging.getLogger(__name__)


def extract_exact_review_frames(
    *,
    video_path: Path,
    clock_receipt: dict,
    frame_ordinals: list[int],
    excluded_ordinals: set[int] | frozenset[int],
    output_dir: Path,
    selection_sha256: str | None = None,
) -> list[dict]:
    """Export exact decoded output ordinals with verified source-clock lineage.

    Decoding is sequential from frame zero; no timestamp seeking, resampling, or
    post-decode compaction is performed. Excluded ordinals are removed from the
    verified selection before opening or writing any image.
    """
    try:
        import cv2
    except ImportError as exc:
        raise RuntimeError("opencv-python is required for exact review frame extraction") from exc

    rows = verified_review_frame_rows(
        clock_receipt,
        expected_video_path=video_path,
        frame_ordinals=frame_ordinals,
        excluded_ordinals=excluded_ordinals,
    )
    if not rows:
        return []
    selection_sha = selection_sha256 or hashlib.sha256(json.dumps({
        "videoSha256": rows[0]["outputVideoSha256"],
        "clockSha256": rows[0]["clockSha256"],
        "requestedOrdinals": frame_ordinals,
        "excludedOrdinals": sorted(excluded_ordinals),
    }, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()
    rows = [{**row, "selectionSha256": selection_sha} for row in rows]
    if output_dir.exists():
        raise ValueError("exact review output directory must not exist; refusing stale frame reuse")
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    staging_dir = Path(tempfile.mkdtemp(
        prefix=f".{output_dir.name}.review-", dir=output_dir.parent,
    ))
    selected = {row["outputFrameOrdinal"]: row for row in rows}
    try:
        metadata = read_basic_video_metadata(video_path)
    except Exception:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise
    width, height = metadata.width, metadata.height
    if width <= 0 or height <= 0:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise ValueError("review video has invalid dimensions")
    ffmpeg = resolve_ffmpeg_path()
    if ffmpeg is None:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise RuntimeError("ffmpeg is required for presentation-order pixels with matching PTS")
    manifest = []
    ordinal = 0
    log_path = staging_dir / "decoder.stderr"
    command = [
        ffmpeg, "-hide_banner", "-loglevel", "info", "-copyts", "-i", str(video_path),
        "-map", "0:v:0", "-vf", "showinfo", "-an", "-sn", "-dn",
        "-fps_mode", "passthrough", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1",
    ]
    try:
        with log_path.open("wb") as error_log:
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=error_log)
            assert process.stdout is not None
            frame_bytes = width * height * 3
            try:
                while True:
                    buffer = bytearray()
                    while len(buffer) < frame_bytes:
                        chunk = process.stdout.read(frame_bytes - len(buffer))
                        if not chunk:
                            break
                        buffer.extend(chunk)
                    if not buffer:
                        break
                    if len(buffer) != frame_bytes:
                        raise ValueError("decoder ended with a partial raw frame")
                    row = selected.pop(ordinal, None)
                    if row is not None:
                        rgb = np.frombuffer(buffer, dtype=np.uint8).reshape((height, width, 3))
                        image_path = staging_dir / f"frame_{ordinal:08d}.png"
                        if not cv2.imwrite(str(image_path), cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)):
                            raise RuntimeError(f"could not write exact review frame ordinal {ordinal}")
                        manifest.append({
                            **row,
                            "imagePath": str(image_path.resolve()),
                            "imageSha256": sha256_file(image_path),
                        })
                    ordinal += 1
            finally:
                process.stdout.close()
                return_code = process.wait()
        if return_code != 0:
            raise RuntimeError("presentation-order ffmpeg decoder failed")
        if selected:
            raise ValueError(f"decoded video ended before requested output ordinal {min(selected)}")
        logs = log_path.read_text(encoding="utf-8", errors="replace")
        time_base_match = re.search(r"config in time_base:\s*(\d+/\d+)", logs)
        pts_rows = re.findall(
            r"\bn:\s*(\d+)\s+pts:\s*(-?\d+)\s+pts_time:([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)",
            logs,
        )
        if [int(row[0]) for row in pts_rows] != list(range(ordinal)):
            raise ValueError("decoder did not provide a complete ordered PTS ledger")
        decoded_ticks = [int(row[1]) for row in pts_rows]
        probed_ticks, probed_time_base = _read_decoded_frame_pts_ticks(
            video_path, video_role="review decoder",
        )
        decoded_time_base = Fraction(time_base_match.group(1)) if time_base_match else probed_time_base
        decoded_pts_exact = [Fraction(tick) * decoded_time_base for tick in decoded_ticks]
        probed_pts_exact = [Fraction(tick) * probed_time_base for tick in probed_ticks]
        if (len(probed_ticks) != ordinal or len(decoded_ticks) != ordinal
                or decoded_pts_exact != probed_pts_exact):
            raise ValueError("review decoder integer PTS differ from the verified source clock")
        decoded_pts = [float(value) for value in decoded_pts_exact]
        receipt = load_verified_source_frame_clock(
            source_frame_clock_path_for_video(video_path), expected_video_path=video_path,
        )
        expected_pts = receipt.get("outputPtsVerification", {}).get("timestampsSec")
        # Older schema-v2 receipts did not persist this optional derived array.
        # The verified loader has independently decoded and checked the current video.
        if not isinstance(expected_pts, list):
            expected_pts = [float(Fraction(tick) * probed_time_base) for tick in probed_ticks]
        if len(expected_pts) != ordinal:
            raise ValueError("verified source clock has an incomplete output PTS table")
        _verify_timestamp_rows(
            decoded_pts, float(Fraction(time_base_match.group(1))),
            expected_fps=float(receipt["outputFps"]), expected_frame_count=ordinal,
            video_role="review decoder",
        )
        if any(abs(actual - float(expected)) > max(float(decoded_time_base), float(probed_time_base)) * 1.1
               for actual, expected in zip(decoded_pts, expected_pts)):
            raise ValueError("review decoder PTS differ from the verified source clock")
        for item in manifest:
            item["outputPtsSec"] = decoded_pts[item["outputFrameOrdinal"]]
        log_path.unlink()
    except Exception:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise
    try:
        # A same-volume directory rename is the publication boundary: failed
        # decoding/writes never expose a partial manifest, and an existing
        # concurrent winner is never overwritten.
        staging_dir.rename(output_dir)
    except Exception:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise
    for row in manifest:
        row["imagePath"] = str((output_dir / Path(row["imagePath"]).name).resolve())
    return manifest


def build_strict_decoded_exposure_plan(
    *, video_path: Path, start_seconds: float, end_seconds: float, frame_count: int,
) -> dict:
    """Plan a half-open review sample set from actual presentation-order PTS."""
    from .source_frame_clock import _read_decoded_frame_pts_ticks, sha256_file

    start, end = float(start_seconds), float(end_seconds)
    if not math.isfinite(start) or not math.isfinite(end) or end <= start or frame_count < 2:
        raise ValueError("strict decoded exposure plan has invalid window or sample count")
    ticks, time_base = _read_decoded_frame_pts_ticks(
        video_path, video_role="strict child-review source",
    )
    time_base = Fraction(str(time_base))
    if not ticks or time_base <= 0 or any(
        index and value <= ticks[index - 1] for index, value in enumerate(ticks)
    ):
        raise ValueError("strict child-review PTS are unavailable or unordered")
    origin = ticks[0]
    local_ticks = [value - origin for value in ticks]
    local_start_tick = math.ceil(Fraction(str(start)) / time_base)
    local_end_tick = math.ceil(Fraction(str(end)) / time_base)
    first = next((i for i, value in enumerate(local_ticks) if value >= local_start_tick), len(ticks))
    after_last = next((i for i, value in enumerate(local_ticks) if value >= local_end_tick), len(ticks))
    if first >= after_last:
        raise ValueError("strict child-review window has no included exposure")
    included = list(range(first, after_last))
    targets = [Fraction(str(start)) + (Fraction(str(end)) - Fraction(str(start))) * i / (frame_count - 1)
               for i in range(frame_count)]
    ordinals = [first]
    for target in targets[1:-1]:
        target_ticks = target / time_base
        ordinal = min(included, key=lambda i: (abs(local_ticks[i] - target_ticks), i))
        if ordinal > ordinals[-1]:
            ordinals.append(ordinal)
    ordinals.append(after_last - 1)
    ordinals = sorted(set(ordinals))
    if len(ordinals) < 2:
        raise ValueError("strict child-review window has fewer than two distinct exposures")
    payload = {
        "schemaVersion": 1,
        "videoPath": str(video_path.resolve()),
        "sourceVideoSha256": sha256_file(video_path),
        "startSeconds": float(start),
        "endSeconds": float(end),
        "timeBaseSeconds": float(time_base),
        "ptsOriginTicks": origin,
        "ptsTimeBaseNumerator": time_base.numerator,
        "ptsTimeBaseDenominator": time_base.denominator,
        "windowStartTicks": local_start_tick,
        "windowEndTicks": local_end_tick,
        "selected": [
            {"ordinal": ordinal, "ptsTicks": ticks[ordinal], "localTicks": local_ticks[ordinal],
             "ptsSeconds": float(Fraction(ticks[ordinal]) * time_base),
             "localSeconds": float(Fraction(local_ticks[ordinal]) * time_base)}
            for ordinal in ordinals
        ],
    }
    payload["planSha256"] = hashlib.sha256(json.dumps(
        payload, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode()).hexdigest()
    return payload


def extract_strict_decoded_exposure_frames(
    *, video_path: Path, plan: dict, output_dir: Path,
) -> list[dict]:
    """Sequentially decode exact planned pixels and verify the full PTS ledger."""
    import cv2
    from .source_frame_clock import _read_decoded_frame_pts_ticks, sha256_file

    expected_plan = dict(plan)
    digest = expected_plan.pop("planSha256", None)
    actual = hashlib.sha256(json.dumps(
        expected_plan, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode()).hexdigest()
    if digest != actual or plan.get("videoPath") != str(video_path.resolve()) or plan.get(
        "sourceVideoSha256"
    ) != sha256_file(video_path):
        raise ValueError("strict decoded exposure plan provenance mismatch")
    selected_rows = plan.get("selected")
    if not isinstance(selected_rows, list) or len(selected_rows) < 2:
        raise ValueError("strict decoded exposure plan is empty or malformed")
    ordinals = [row.get("ordinal") for row in selected_rows if isinstance(row, dict)]
    if len(ordinals) != len(selected_rows) or any(type(i) is not int for i in ordinals):
        raise ValueError("strict decoded exposure ordinals are malformed")
    if sorted(set(ordinals)) != ordinals:
        raise ValueError("strict decoded exposure ordinals are unordered")
    metadata = read_basic_video_metadata(video_path)
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    staging_dir = Path(tempfile.mkdtemp(prefix=f".{output_dir.name}.strict-", dir=output_dir.parent))
    result = []
    log = staging_dir / "decoder.stderr"
    try:
        ffmpeg = resolve_ffmpeg_path()
        if ffmpeg is None:
            raise RuntimeError("ffmpeg required for strict exposure pixels")
        chosen = set(ordinals)
        command = [ffmpeg, "-hide_banner", "-loglevel", "info", "-copyts", "-i", str(video_path),
               "-map", "0:v:0", "-vf", "showinfo", "-an", "-sn", "-dn", "-fps_mode", "passthrough",
               "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]
        with log.open("wb") as error_log:
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=error_log)
            assert process.stdout is not None
            frame_size = metadata.width * metadata.height * 3
            ordinal = 0
            try:
                while True:
                    data = bytearray()
                    while len(data) < frame_size:
                        chunk = process.stdout.read(frame_size - len(data))
                        if not chunk:
                            break
                        data.extend(chunk)
                    if not data:
                        break
                    if len(data) != frame_size:
                        raise ValueError("partial frame in strict decoded extraction")
                    if ordinal in chosen:
                        image = np.frombuffer(data, np.uint8).reshape(
                            metadata.height, metadata.width, 3,
                        )
                        path = staging_dir / f"frame_{ordinal:08d}.png"
                        if not cv2.imwrite(str(path), cv2.cvtColor(image, cv2.COLOR_RGB2BGR)):
                            raise ValueError("failed to write strict review pixels")
                        result.append((ordinal, path, sha256_file(path)))
                    ordinal += 1
            finally:
                process.stdout.close()
                code = process.wait()
        if code:
            raise ValueError("strict decoded exposure ffmpeg failed")
        log_text = log.read_text(encoding="utf-8", errors="replace")
        pts_rows = re.findall(
            r"\bn:\s*(\d+)\s+pts:\s*(-?\d+)\s+pts_time:([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)",
            log_text,
        )
        ticks, time_base = _read_decoded_frame_pts_ticks(video_path, video_role="strict review decoder")
        time_base = Fraction(str(time_base))
        match = re.search(r"config in time_base:\s*(\d+/\d+)", log_text)
        decoded_base = Fraction(match.group(1)) if match else time_base
        if len(pts_rows) != ordinal or [int(row[0]) for row in pts_rows] != list(range(ordinal)):
            raise ValueError("strict decoder PTS ledger is incomplete")
        if len(ticks) != ordinal or [Fraction(int(row[1])) * decoded_base for row in pts_rows] != [
            Fraction(tick) * time_base for tick in ticks
        ]:
            raise ValueError("strict decoder PTS differ from independent decoded PTS")
        if time_base != Fraction(plan["ptsTimeBaseNumerator"], plan["ptsTimeBaseDenominator"]):
            raise ValueError("strict plan time base differs from decoded PTS")
        origin = ticks[0]
        local_ticks = [tick - origin for tick in ticks]
        start_tick, end_tick = plan["windowStartTicks"], plan["windowEndTicks"]
        first = next((i for i, value in enumerate(local_ticks) if value >= start_tick), len(ticks))
        after_last = next((i for i, value in enumerate(local_ticks) if value >= end_tick), len(ticks))
        planned_ordinals = list(range(first, after_last))
        expected_rows = plan["selected"]
        if (
            plan["ptsOriginTicks"] != origin
            or [row["ordinal"] for row in expected_rows] != ordinals
            or ordinals[0] != first or ordinals[-1] != after_last - 1
            or any(not first <= i < after_last for i in ordinals)
            or any(
                row.get("ptsTicks") != ticks[row["ordinal"]]
                or row.get("localTicks") != local_ticks[row["ordinal"]]
                for row in expected_rows
            )
        ):
            raise ValueError("strict selected exposures do not match exact half-open plan bounds")
        if not planned_ordinals:
            raise ValueError("strict plan has no included exposures")
        if [row[0] for row in result] != ordinals:
            raise ValueError("strict extraction omitted selected exposures")
        log.unlink(missing_ok=True)
        if output_dir.exists():
            shutil.rmtree(output_dir)
        staging_dir.rename(output_dir)
        return [
            {"ordinal": ordinal, "ptsTicks": ticks[ordinal], "localTicks": local_ticks[ordinal],
             "ptsSeconds": float(Fraction(ticks[ordinal]) * time_base),
             "localSeconds": float(Fraction(local_ticks[ordinal]) * time_base),
             "imagePath": str((output_dir / path.name).resolve()), "imageSha256": image_sha,
             "sourceVideoSha256": plan["sourceVideoSha256"], "planSha256": digest}
            for ordinal, path, image_sha in result
        ]
    except Exception:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise
    finally:
        if log.exists():
            log.unlink()


@dataclass(frozen=True)
class DetectionSettings:
    base_url: str = "http://127.0.0.1:8090"
    model: str = "local-vision"
    visual_decision_backend: str = "qwen-chat"
    clef_systemone_base_url: str = "http://127.0.0.1:8091"
    clef_systemone_model: str = "ggml-org/Clef-Flash-GGUF:Q4_K_M"
    clef_gpu_exclusive_runner: Callable[[Callable[[], object]], object] | None = field(
        default=None,
        repr=False,
        compare=False,
    )
    llama_cpp_backend: str = "gpu"
    llama_cpp_n_predict: int = 512
    llama_cpp_temperature: float = DEFAULT_LLAMA_CPP_TEMPERATURE
    llama_cpp_top_p: float | None = DEFAULT_LLAMA_CPP_TOP_P
    llama_cpp_top_k: int | None = DEFAULT_LLAMA_CPP_TOP_K
    llama_cpp_disable_reasoning: bool = False
    llama_cpp_image_min_tokens: int | None = None
    llama_cpp_image_max_tokens: int | None = DEFAULT_LLAMA_CPP_IMAGE_MAX_TOKENS
    window_seconds: float = 4.0
    overlap_seconds: float = 2.0
    frames_per_window: int = 6
    max_frame_width: int = 640
    contact_sheet_enabled: bool = True
    contact_sheet_columns: int = 4
    contact_sheet_tile_width: int = 320
    refinement_contact_sheet_tile_width: int = 480
    contact_sheet_frames_per_sheet: int = 8
    contact_sheet_jpeg_quality: int = 90
    contact_sheet_sequence_labels: bool = True
    incomplete_movement_penalty: float = 0.20
    duration_penalty_per_second: float = 0.02
    max_candidate_camera_variation: float = 0.15
    comparative_selection_enabled: bool = False
    comparative_selection_score_tolerance: float = 0.02
    comparative_selection_max_candidates: int = 8
    merge_gap_seconds: float = 2.0
    confidence_threshold: float = 0.45
    min_segment_seconds: float | None = None
    max_segment_seconds: float = 20.0
    target_segment_seconds: float | None = None
    chunk_retry_multipliers: tuple[float, ...] = (1.0, 1.5, 2.0)
    retry_overlap_ratio: float = 0.5
    use_motion_prefilter: bool = False
    refinement_window_seconds: float = 2.0
    refinement_overlap_seconds: float = 1.0
    refinement_frames_per_window: int = 16
    refinement_padding_seconds: float = 1.0
    enable_final_refinement: bool = False
    enable_boundary_refinement: bool = True
    boundary_refinement_frames_per_window: int = 24
    min_boundary_refinement_duration_ratio: float = 0.45
    classification_workers: int = 3
    motion_sample_fps: float = 2.0
    motion_threshold_ratio: float = 0.35
    motion_padding_seconds: float = 2.0
    motion_min_interval_seconds: float = 1.0
    motion_merge_gap_seconds: float = 2.0
    max_motion_candidates: int = 3
    active_refinement_tolerance_seconds: float = 5.0
    active_refinement_max_rounds: int = 0
    active_refinement_overlap_ratio: float = 0.5
    min_refined_score_ratio: float = 0.85
    min_refinement_duration_ratio: float = 0.65
    static_challenge_focus_regions: tuple[str, ...] = ()
    static_challenge_crop_provider: (
        Callable[["StaticChallengeFocusQuery"], "StaticChallengeFocus | None"] | None
    ) = field(default=None, repr=False, compare=False)
    health_timeout_seconds: float = 180.0
    request_timeout_seconds: float = 240.0

    def __post_init__(self) -> None:
        if self.visual_decision_backend != "qwen-chat":
            raise ValueError("Production motion review is Qwen-only.")


@dataclass(frozen=True)
class VideoMetadata:
    duration_seconds: float
    fps: float
    frame_count: int
    width: int
    height: int


@dataclass(frozen=True)
class DetectionWindow:
    index: int
    start_seconds: float
    end_seconds: float


@dataclass(frozen=True)
class MotionInterval:
    start_seconds: float
    end_seconds: float
    score: float


@dataclass(frozen=True)
class WindowDetection:
    window: DetectionWindow
    movement_present: bool
    contains_movement_start: bool
    contains_movement_end: bool
    movement_start_seconds: float | None
    movement_end_seconds: float | None
    confidence: float
    summary: str
    reason: str
    camera_variation: float
    frame_paths: list[str]
    executions: tuple["CandidateExecution", ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class CandidateExecution:
    start_seconds: float
    end_seconds: float
    complete: bool
    single_execution: bool
    normal_speed: bool
    not_broken_into_steps: bool
    fixed_camera: bool
    single_person: bool
    fully_in_frame: bool
    unobstructed: bool
    extra_motion_before: bool
    extra_motion_after: bool
    partial_movement: bool
    full_movement_coverage: float
    start_posture_visible: bool
    full_action_path_visible: bool
    end_posture_visible: bool
    target_exercise_match: float
    wrong_exercise_or_unrelated_movement: bool
    loop_quality: float
    suggested_loop_start_seconds: float | None
    suggested_loop_end_seconds: float | None
    actual_demonstration: bool
    title_or_instruction_screen: bool
    screen_with_embedded_video: bool
    contains_multiple_executions: bool
    contains_idle_or_reset: bool
    confidence: float
    quality: float = 0.0
    reason: str = ""
    source_window_index: int | None = None
    is_model_candidate: bool = True


@dataclass(frozen=True)
class SupportDominanceResult:
    support_dominance: str
    confidence: float
    reason: str
    exercise_name: str | None = None
    uncertain: bool = False
    model_output: dict[str, object] | None = None


@dataclass(frozen=True)
class DetectedSpan:
    start_seconds: float
    end_seconds: float
    confidence: float
    average_camera_variation: float
    contributing_windows: list[int]


@dataclass(frozen=True)
class DetectionResult:
    video_path: str
    exercise_name: str | None
    source_duration_seconds: float
    window_seconds: float
    overlap_seconds: float
    detected_span: DetectedSpan | None
    windows: list[WindowDetection]
    source_fps: float = 0.0
    source_total_frames: int = 0
    source_width: int = 0
    source_height: int = 0
    cache: dict | None = None


DETECTION_CACHE_POLICY_VERSION = 1
# Transport and scheduling settings do not change what a window judgment says.
_DETECTION_CACHE_EXCLUDED_SETTINGS = frozenset({
    "base_url", "clef_systemone_base_url", "request_timeout_seconds", "classification_workers",
    "clef_gpu_exclusive_runner", "static_challenge_crop_provider",
})


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def detection_cache_key(
    *, video_path: Path, settings: "DetectionSettings", exercise_name: str | None, client_identity: str | None,
    cache_identity: dict | None,
) -> tuple[str | None, str]:
    """Identity of a detection request by the content that determines its result.

    Returns (key, reason). The key is None when a result could differ between
    identical requests (sampling temperature above zero).
    """
    if float(settings.llama_cpp_temperature or 0.0) != 0.0:
        return None, "non_deterministic_temperature"
    # The caller identifies what actually executes the windows (model and
    # projector bytes, sampling policy, the code that prepares and sends the
    # frames). Without a verified identity a cached judgment could belong to a
    # different model, so reuse is bypassed rather than assumed.
    if not cache_identity:
        return None, "model_identity_unavailable"
    fields = {
        item.name: getattr(settings, item.name) for item in dataclasses.fields(settings)
        if item.name not in _DETECTION_CACHE_EXCLUDED_SETTINGS
    }
    code = [Path(__file__)]
    payload = {
        "policy": DETECTION_CACHE_POLICY_VERSION,
        "video": _file_sha256(video_path),
        "exercise": exercise_name,
        "settings": fields,
        "client": client_identity,
        "executor": cache_identity,
        "code": [_file_sha256(path) for path in code],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest(), "keyed"


def load_detection_result(path: Path) -> DetectionResult:
    """Inverse of save_detection_result."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    span = payload.get("detectedSpan")
    resolution = payload.get("sourceResolution") or {}
    return DetectionResult(
        video_path=payload["videoPath"],
        exercise_name=payload.get("exerciseName"),
        source_duration_seconds=payload["sourceDurationSeconds"],
        window_seconds=payload["windowSeconds"],
        overlap_seconds=payload["overlapSeconds"],
        detected_span=None if span is None else DetectedSpan(**span),
        windows=[
            WindowDetection(
                window=DetectionWindow(
                    index=item["index"], start_seconds=item["startSeconds"], end_seconds=item["endSeconds"]),
                movement_present=item["movementPresent"],
                contains_movement_start=item["containsMovementStart"],
                contains_movement_end=item["containsMovementEnd"],
                movement_start_seconds=item["movementStartSeconds"],
                movement_end_seconds=item["movementEndSeconds"],
                confidence=item["confidence"], summary=item["summary"], reason=item["reason"],
                camera_variation=item["cameraVariation"], frame_paths=list(item["framePaths"]),
                executions=tuple(CandidateExecution(**row) for row in item.get("executions", [])),
            )
            for item in payload["windows"]
        ],
        source_fps=payload.get("sourceFps", 0.0), source_total_frames=payload.get("sourceTotalFrames", 0),
        source_width=resolution.get("width", 0), source_height=resolution.get("height", 0),
    )


def _rebase_frame_paths(result: DetectionResult, old_root: str, new_root: Path) -> DetectionResult:
    source = Path(old_root).resolve()
    destination = new_root.resolve()

    def rebase(value: str) -> str:
        relative = Path(value).resolve().relative_to(source)
        target = (destination / relative).resolve(strict=True)
        target.relative_to(destination)
        if not target.is_file():
            raise ValueError("Cached detection frame is not a file")
        return str(target)

    return replace(result, windows=[
        replace(window, frame_paths=[rebase(path) for path in window.frame_paths])
        for window in result.windows
    ])


def probe_detection_cache(
    *, video_path: Path, settings: "DetectionSettings", exercise_name: str | None,
    client_identity: str | None, cache_dir: Path | None, cache_identity: dict | None,
) -> dict:
    """Report whether detect_exercise_segment would be served from the cache."""
    if cache_dir is None:
        return {"status": "miss", "reason": "no_cache_dir", "key": None}
    key, reason = detection_cache_key(
        video_path=sanitize_video_for_processing(video_path), settings=settings,
        exercise_name=exercise_name, client_identity=client_identity, cache_identity=cache_identity)
    if key is None:
        return {"status": "miss", "reason": reason, "key": None}
    hit = (cache_dir / key / "result.json").is_file() and (cache_dir / key / "meta.json").is_file()
    return {"status": "hit" if hit else "miss", "reason": "found" if hit else "not_found", "key": key}


def _store_detection_result(cache_dir: Path, key: str, result: DetectionResult, output_dir: Path) -> None:
    entry = cache_dir / key
    if entry.exists():
        return
    # Only complete classifications are deterministic evidence. Zero confidence
    # marks a parser or transport failure, which must be re-attempted.
    if any(window.confidence <= 0.0 for window in result.windows):
        return
    staging = cache_dir / f".tmp-{uuid.uuid4().hex}"
    try:
        staging.mkdir(parents=True)
        save_detection_result(staging / "result.json", result)
        shutil.copytree(output_dir, staging / "frames")
        (staging / "meta.json").write_text(json.dumps({
            "policy": DETECTION_CACHE_POLICY_VERSION, "key": key, "framesRoot": str(output_dir),
        }), encoding="utf-8")
        os.replace(staging, entry)
    except OSError:
        shutil.rmtree(staging, ignore_errors=True)


def _load_cached_detection(cache_dir: Path, key: str, output_dir: Path) -> DetectionResult | None:
    entry = cache_dir / key
    try:
        meta = json.loads((entry / "meta.json").read_text(encoding="utf-8"))
        if meta.get("policy") != DETECTION_CACHE_POLICY_VERSION or meta.get("key") != key:
            return None
        result = load_detection_result(entry / "result.json")
        output_dir.mkdir(parents=True, exist_ok=True)
        shutil.copytree(entry / "frames", output_dir, dirs_exist_ok=True)
        return _rebase_frame_paths(result, str(meta["framesRoot"]), output_dir)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def detect_exercise_segment(
    *,
    video_path: Path,
    output_dir: Path,
    settings: DetectionSettings,
    exercise_name: str | None = None,
    client: object | None = None,
    cache_dir: Path | None = None,
    cache_client_identity: str | None = None,
    cache_identity: dict | None = None,
) -> DetectionResult:
    output_dir = output_dir.resolve()
    sanitized_video_path = sanitize_video_for_processing(video_path)
    cache_key, cache_reason = (None, "no_cache_dir")
    if cache_dir is not None:
        cache_key, cache_reason = detection_cache_key(
            video_path=sanitized_video_path, settings=settings, exercise_name=exercise_name,
            client_identity=cache_client_identity or (type(client).__name__ if client is not None else None),
            cache_identity=cache_identity)
        if cache_key is not None:
            cached = _load_cached_detection(cache_dir, cache_key, output_dir)
            if cached is not None:
                return replace(cached, cache={
                    "status": "hit", "key": cache_key,
                    "avoidedWindowClassifications": len(cached.windows)})
            cache_reason = "not_found"
    result = _detect_exercise_segment_uncached(
        sanitized_video_path=sanitized_video_path, output_dir=output_dir, settings=settings,
        exercise_name=exercise_name, client=client)
    if cache_dir is not None and cache_key is not None:
        _store_detection_result(cache_dir, cache_key, result, output_dir)
    return replace(result, cache={"status": "miss", "reason": cache_reason, "key": cache_key})


def _detect_exercise_segment_uncached(
    *,
    sanitized_video_path: Path,
    output_dir: Path,
    settings: DetectionSettings,
    exercise_name: str | None,
    client: object | None,
) -> DetectionResult:
    metadata = read_video_metadata(sanitized_video_path)
    if client is not None:
        active_client = client
    else:
        active_client = LlamaCppVisionClient(
            settings.base_url,
            settings.model,
            n_predict=settings.llama_cpp_n_predict,
            temperature=settings.llama_cpp_temperature,
            top_p=settings.llama_cpp_top_p,
            top_k=settings.llama_cpp_top_k,
            disable_reasoning=settings.llama_cpp_disable_reasoning,
            image_min_tokens=settings.llama_cpp_image_min_tokens,
            image_max_tokens=settings.llama_cpp_image_max_tokens,
            request_timeout_seconds=settings.request_timeout_seconds,
        )
    output_dir.mkdir(parents=True, exist_ok=True)

    def classify_window(window: DetectionWindow, *, tier_dir: Path) -> WindowDetection:
        frame_paths = extract_window_frames(
            video_path=sanitized_video_path,
            window=window,
            frames_per_window=settings.frames_per_window,
            max_frame_width=settings.max_frame_width,
            contact_sheet_enabled=settings.contact_sheet_enabled,
            contact_sheet_columns=settings.contact_sheet_columns,
            contact_sheet_tile_width=settings.contact_sheet_tile_width,
            contact_sheet_frames_per_sheet=settings.contact_sheet_frames_per_sheet,
            contact_sheet_jpeg_quality=settings.contact_sheet_jpeg_quality,
            contact_sheet_sequence_labels=settings.contact_sheet_sequence_labels,
            output_dir=tier_dir / f"window_{window.index:04d}",
        )
        return active_client.detect_window(
            frame_paths=frame_paths,
            window=window,
            exercise_name=exercise_name,
            require_complete_execution=True,
        )

    motion_intervals = (
        detect_motion_candidate_intervals(
            video_path=sanitized_video_path,
            metadata=metadata,
            settings=settings,
        )
        if settings.use_motion_prefilter
        else [MotionInterval(0.0, metadata.duration_seconds, 1.0)]
    )
    detections: list[WindowDetection] = []
    completed_intervals: dict[tuple[float, float], WindowDetection] = {}
    detected_span: DetectedSpan | None = None
    for tier_index, multiplier in enumerate(_normalized_chunk_retry_multipliers(settings.chunk_retry_multipliers)):
        tier_window_seconds = min(metadata.duration_seconds, max(0.5, settings.window_seconds * multiplier))
        tier_overlap_seconds = max(
            0.0,
            min(
                tier_window_seconds - 0.25,
                max(settings.overlap_seconds, tier_window_seconds * settings.retry_overlap_ratio),
            ),
        )
        windows = iter_detection_windows_for_intervals(
            intervals=motion_intervals,
            duration_seconds=metadata.duration_seconds,
            window_seconds=tier_window_seconds,
            overlap_seconds=tier_overlap_seconds,
        )
        window_index_offset = tier_index * 1_000
        windows = [
            DetectionWindow(
                index=window_index_offset + window.index,
                start_seconds=window.start_seconds,
                end_seconds=window.end_seconds,
            )
            for window in windows
        ]
        tier_dir = output_dir / f"tier_{tier_index:02d}_{tier_window_seconds:.1f}s"
        pending_intervals = {
            (window.start_seconds, window.end_seconds): window
            for window in windows
            if (window.start_seconds, window.end_seconds) not in completed_intervals
        }
        new_detections = _classify_detection_windows_parallel(
            windows=list(pending_intervals.values()),
            classify_window=lambda window, current_tier_dir=tier_dir: classify_window(window, tier_dir=current_tier_dir),
            classification_workers=settings.classification_workers,
        )
        detections.extend(new_detections)
        tier_intervals = dict(completed_intervals)
        for detection in new_detections:
            key = (detection.window.start_seconds, detection.window.end_seconds)
            tier_intervals[key] = detection
            # Parser/transport failures have zero confidence and may use the
            # existing bounded retries. Completed judgments on identical
            # frames need neither another render nor another model call.
            if detection.confidence > 0.0:
                completed_intervals[key] = detection
        tier_detections = [
            tier_intervals[(window.start_seconds, window.end_seconds)]
            for window in windows
        ]
        detected_span = choose_detected_span(
            detections=tier_detections,
            confidence_threshold=settings.confidence_threshold,
            merge_gap_seconds=settings.merge_gap_seconds,
            min_segment_seconds=settings.min_segment_seconds,
            max_segment_seconds=settings.max_segment_seconds,
            settings=settings,
        )
        if detected_span is not None:
            detected_span = refine_span_with_comparative_selection(
                client=active_client,
                detections=tier_detections,
                selected_span=detected_span,
                confidence_threshold=settings.confidence_threshold,
                min_segment_seconds=settings.min_segment_seconds,
                max_segment_seconds=settings.max_segment_seconds,
                settings=settings,
                exercise_name=exercise_name,
            )
            break
    if detected_span is None and _is_negative_whole_body_verdict(detections):
        challenge_dir = output_dir / "static_challenge"
        challenge_dir.mkdir(parents=True, exist_ok=True)
        challenge_witness_settings = replace(
            settings,
            motion_padding_seconds=0.0,
            motion_min_interval_seconds=0.0,
        )
        challenge_motion_intervals = (
            detect_motion_candidate_intervals(
                video_path=sanitized_video_path,
                metadata=metadata,
                settings=challenge_witness_settings,
            )
            if settings.refinement_frames_per_window > 0
            and settings.refinement_window_seconds > 0.0
            else []
        )

        def refine_static_challenge_whole_body(
            coarse_span: DetectedSpan,
        ) -> tuple[DetectedSpan, list[WindowDetection]]:
            return refine_detected_span_with_smaller_windows(
                video_path=sanitized_video_path,
                output_dir=challenge_dir / "refinement",
                client=active_client,
                metadata=metadata,
                coarse_span=coarse_span,
                settings=settings,
                exercise_name=exercise_name,
            )

        def refine_static_challenge_window(
            coarse_span: DetectedSpan,
            focus: StaticChallengeFocus | None,
        ) -> tuple[DetectedSpan, list[WindowDetection]]:
            if focus is not None:
                focused_result = _refine_static_challenge_with_focus(
                    video_path=sanitized_video_path,
                    output_dir=challenge_dir / "region_focus",
                    client=active_client,
                    coarse_span=coarse_span,
                    focus=focus,
                    settings=settings,
                    exercise_name=exercise_name,
                )
                if focused_result is not None:
                    return focused_result
            return refine_static_challenge_whole_body(coarse_span)

        def static_challenge_focus_provider(
            coarse_span: DetectedSpan,
        ) -> StaticChallengeFocus | None:
            provider = settings.static_challenge_crop_provider
            if provider is None:
                return None
            query = _static_challenge_focus_query(
                video_path=sanitized_video_path,
                coarse_span=coarse_span,
                metadata=metadata,
                focus_regions=settings.static_challenge_focus_regions,
            )
            return provider(query)

        (
            detected_span,
            challenge_detections,
            static_challenge_info,
        ) = _challenge_negative_coarse_verdict(
            detections=detections,
            motion_intervals=challenge_motion_intervals,
            duration_seconds=metadata.duration_seconds,
            min_segment_seconds=_effective_min_segment_seconds(settings.min_segment_seconds),
            max_segment_seconds=settings.max_segment_seconds,
            confidence_threshold=settings.confidence_threshold,
            refine_window=refine_static_challenge_window,
            focus_provider=static_challenge_focus_provider,
        )
        detections.extend(challenge_detections)
        (challenge_dir / "static_challenge.json").write_text(
            json.dumps(static_challenge_info, indent=2),
            encoding="utf-8",
        )
    if detected_span is not None and settings.active_refinement_max_rounds > 0:
        active_span, active_detections = refine_detected_span_with_active_search(
            video_path=sanitized_video_path,
            output_dir=output_dir / "active_refinement",
            client=active_client,
            metadata=metadata,
            coarse_span=detected_span,
            settings=settings,
            exercise_name=exercise_name,
        )
        detected_span = active_span
        detections.extend(active_detections)
    if detected_span is not None and settings.enable_final_refinement:
        refined_span, refinement_detections = refine_detected_span_with_smaller_windows(
            video_path=sanitized_video_path,
            output_dir=output_dir / "refinement",
            client=active_client,
            metadata=metadata,
            coarse_span=detected_span,
            settings=settings,
            exercise_name=exercise_name,
        )
        detected_span = refined_span
        detections.extend(refinement_detections)
    if detected_span is not None and settings.enable_boundary_refinement:
        detected_span = refine_selected_chunk_boundaries(
            video_path=sanitized_video_path,
            output_dir=output_dir / "boundary_refinement",
            client=active_client,
            selected_span=detected_span,
            settings=settings,
            exercise_name=exercise_name,
        )
    return DetectionResult(
        video_path=str(sanitized_video_path),
        exercise_name=exercise_name,
        source_duration_seconds=metadata.duration_seconds,
        window_seconds=settings.window_seconds,
        overlap_seconds=settings.overlap_seconds,
        detected_span=detected_span,
        windows=detections,
        source_fps=metadata.fps,
        source_total_frames=metadata.frame_count,
        source_width=metadata.width,
        source_height=metadata.height,
    )


class CaptionImagesDetectionClient:
    def __init__(
        self,
        caption_images: Callable[..., str],
        *,
        max_tokens: int,
        temperature: float,
        top_p: float | None,
        top_k: int | None,
        disable_reasoning: bool,
        request_timeout_seconds: float,
    ) -> None:
        self._caption_images = caption_images
        self.max_tokens = max(1, int(max_tokens))
        self.temperature = max(0.0, float(temperature))
        self.top_p = None if top_p is None else max(0.0, min(1.0, float(top_p)))
        self.top_k = None if top_k is None else max(0, int(top_k))
        self.disable_reasoning = bool(disable_reasoning)
        self.request_timeout_seconds = max(0.0, float(request_timeout_seconds))

    def detect_window(
        self,
        *,
        frame_paths: list[Path],
        window: DetectionWindow,
        exercise_name: str | None,
        require_complete_execution: bool = True,
    ) -> WindowDetection:
        prompt = build_window_prompt(
            exercise_name=exercise_name,
            start_seconds=window.start_seconds,
            end_seconds=window.end_seconds,
            require_complete_execution=require_complete_execution,
        )
        try:
            raw = self.caption_images(frame_paths=frame_paths, prompt=prompt)
        except Exception as exc:
            if is_critical_vlm_interaction_error(exc):
                raise
            return build_unusable_window_detection(
                window=window,
                frame_paths=frame_paths,
                reason=f"vlm_exception:{type(exc).__name__}:{exc}",
            )
        try:
            payload = parse_detection_payload(raw, window=window)
        except RuntimeError:
            return build_unusable_window_detection(window=window, frame_paths=frame_paths, reason=raw)
        return WindowDetection(
            window=window,
            movement_present=payload["movement_present"],
            contains_movement_start=payload["contains_movement_start"],
            contains_movement_end=payload["contains_movement_end"],
            movement_start_seconds=payload["movement_start_seconds"],
            movement_end_seconds=payload["movement_end_seconds"],
            confidence=payload["confidence"],
            summary=payload["summary"],
            reason=payload["reason"],
            camera_variation=compute_camera_variation(frame_paths),
            executions=payload["executions"],
            frame_paths=[str(path) for path in frame_paths],
        )

    def caption_images(
        self,
        *,
        frame_paths: list[Path],
        prompt: str,
        max_tokens: int | None = None,
        request_timeout_seconds: float | None = None,
        disable_reasoning: bool | None = None,
        json_response: bool = True,
        temperature: float | None = None,
        top_p: float | None = None,
        top_k: int | None = None,
    ) -> str:
        return self._caption_images(
            frame_paths=source_review_images(frame_paths),
            prompt=prompt,
            max_tokens=self.max_tokens if max_tokens is None else max(1, int(max_tokens)),
            request_timeout_seconds=(
                self.request_timeout_seconds
                if request_timeout_seconds is None
                else max(0.0, float(request_timeout_seconds))
            ),
            disable_reasoning=self.disable_reasoning if disable_reasoning is None else bool(disable_reasoning),
            json_response=bool(json_response),
            temperature=self.temperature if temperature is None else max(0.0, float(temperature)),
            top_p=self.top_p if top_p is None else max(0.0, min(1.0, float(top_p))),
            top_k=self.top_k if top_k is None else max(0, int(top_k)),
        )


SUPPORT_DOMINANCE_LABELS = ("foot_dominant", "hand_dominant", "mixed_support", "uncertain")


def build_support_dominance_prompt(*, exercise_name: str | None) -> str:
    exercise_clause = (
        f"Target exercise: {exercise_name}.\n" if exercise_name and exercise_name.strip() else ""
    )
    exercise_value = exercise_name.strip() if exercise_name and exercise_name.strip() else "unknown"
    return (
        "You are classifying support usage in a rendered exercise preview.\n"
        f"{exercise_clause}"
        "Goal: choose the dominant support mode.\n"
        "Use only the visible frames.\n"
        f"{CONTACT_SHEET_READING_INSTRUCTIONS}"
        "Rules:\n"
        '- "foot_dominant": primary support and propulsion come from feet/legs.\n'
        '- "hand_dominant": primary support and propulsion come from hands/arms.\n'
        '- "mixed_support": both hands and feet are meaningfully used as supports.\n'
        "If the evidence is split or unclear, return mixed_support and set uncertain=true.\n"
        "Read frames in attachment order.\n"
        "Output valid JSON only.\n"
        "Return this JSON schema exactly:\n"
        "{"
        f'"exercise": "{exercise_value}", '
        '"supportDominance": "foot_dominant|hand_dominant|mixed_support|uncertain", '
        '"confidence": 0.0, '
        '"uncertain": false, '
        '"reason": "short visual reason", '
        '"supportDominanceEvidence": "short visible cue summary"'
        "}\n"
    )


def classify_support_dominance_from_frames(
    *,
    frame_paths: list[Path],
    exercise_name: str | None,
    caption_images: Callable[[list[Path], str], str] | None,
    visual_decision_backend: str = "qwen-chat",
    clef_systemone_base_url: str = "http://127.0.0.1:8091",
    clef_systemone_model: str = "ggml-org/Clef-Flash-GGUF:Q4_K_M",
    clef_conflicting_base_urls: tuple[str | None, ...] = (),
    timeout_seconds: float = 90.0,
) -> SupportDominanceResult:
    if visual_decision_backend == "clef-systemone":
        from .clef_systemone import request_support_dominance_decision, run_clef_visual_decision_exclusively

        result = run_clef_visual_decision_exclusively(
            base_url=clef_systemone_base_url,
            caption_source=caption_images,
            conflicting_base_urls=clef_conflicting_base_urls,
            operation=lambda: request_support_dominance_decision(
                base_url=clef_systemone_base_url,
                model=clef_systemone_model,
                frame_paths=frame_paths,
                exercise_name=exercise_name,
                timeout_seconds=timeout_seconds,
            ),
        )
        uncertain = bool(result["uncertain"])
        label = str(result["supportDominance"] or "uncertain")
        return SupportDominanceResult(
            support_dominance="mixed_support" if label == "uncertain" else label,
            confidence=float(result["confidence"]),
            reason=(
                "Clef typed visual decision is uncertain."
                if uncertain
                else "Clef typed visual decision from the supplied movement frames."
            ),
            exercise_name=exercise_name,
            uncertain=uncertain,
            model_output={
                "backend": "clef_flash_systemone",
                "supportDominance": label,
                "confidence": result["confidence"],
                "rawSystemOneResponse": result["rawSystemOneResponse"],
            },
        )
    if visual_decision_backend != "qwen-chat":
        raise ValueError(f"Unsupported visual-decision backend: {visual_decision_backend!r}")
    if caption_images is None:
        raise ValueError("Qwen support classification requires a caption_images callback.")
    payload = parse_support_dominance_payload(
        caption_images(
            frame_paths=frame_paths,
            prompt=build_support_dominance_prompt(exercise_name=exercise_name),
        ),
        exercise_name=exercise_name,
    )
    model_output = dict(payload.model_output or {})
    model_output["backend"] = "qwen_chat"
    return replace(payload, model_output=model_output)




def parse_support_dominance_payload(
    raw: str,
    *,
    exercise_name: str | None = None,
) -> SupportDominanceResult:
    payload = extract_json_object(raw)
    if payload is None:
        payload = extract_support_dominance_payload_loose(raw)
    if payload is None:
        return SupportDominanceResult(
            support_dominance="mixed_support",
            confidence=0.0,
            reason="Could not parse model output.",
            exercise_name=exercise_name,
            uncertain=True,
            model_output={"raw": raw},
        )
    payload = canonicalize_support_dominance_payload(payload)
    label = normalize_support_dominance_label(
        str(payload.get("supportDominance") or payload.get("supportDominanceLabel") or ""),
    )
    confidence = normalize_confidence(payload.get("confidence", 0.0))
    uncertain = bool(payload.get("uncertain", label == "uncertain"))
    reason = str(payload.get("reason", payload.get("supportDominanceEvidence", ""))).strip()
    if not reason:
        reason = "Model provided no clear rationale."
    return SupportDominanceResult(
        support_dominance=label,
        confidence=confidence,
        reason=reason,
        exercise_name=exercise_name,
        uncertain=uncertain,
        model_output=payload,
    )


def canonicalize_support_dominance_payload(payload: dict[str, object]) -> dict[str, object]:
    aliases = {
        "supportdominance": "supportDominance",
        "supportdominancelabel": "supportDominance",
        "dominance": "supportDominance",
        "dominancelabel": "supportDominance",
        "support": "supportDominance",
        "dominanceconfidence": "confidence",
        "supportDominanceevidence": "supportDominanceEvidence",
    }
    canonical = dict(payload)
    for key, value in list(payload.items()):
        normalized_key = re.sub(r"[^a-z0-9]+", "", str(key).lower())
        target_key = aliases.get(normalized_key)
        if target_key:
            canonical[target_key] = value
    return canonical


def extract_support_dominance_payload_loose(raw: str) -> dict[str, object] | None:
    text = raw.strip()
    if not text:
        return None

    label_match = re.search(r'"supportDominance"\s*:\s*"([^"]+)"', text, flags=re.IGNORECASE)
    if label_match is None:
        label_match = re.search(r'"support_dominance"\s*:\s*"([^"]+)"', text, flags=re.IGNORECASE)
    label = label_match.group(1).strip() if label_match is not None else "uncertain"

    confidence = 0.0
    confidence_match = re.search(
        r'"confidence"\s*:\s*(null|-?\d+(?:\.\d+)?)',
        text,
        flags=re.IGNORECASE,
    )
    if confidence_match is not None:
        value = confidence_match.group(1).lower()
        try:
            confidence = float(value if value != "null" else "0.0")
        except ValueError:
            confidence = 0.0

    reason_match = re.search(
        r'"reason"\s*:\s*"([^"]*)"',
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    reason = reason_match.group(1).strip() if reason_match is not None else ""

    uncertain = bool(re.search(r'"uncertain"\s*:\s*true', text, flags=re.IGNORECASE))
    return {
        "supportDominance": label,
        "confidence": confidence,
        "uncertain": uncertain,
        "reason": reason,
    }


def normalize_support_dominance_label(value: str) -> str:
    normalized = re.sub(r"[^a-z]+", "", value.lower())
    if normalized in {"foot", "feet", "footsupport", "foot_dominant", "footdominant", "doublefoot", "doublesupport", "bothfeet"}:
        return "foot_dominant"
    if normalized in {"hand", "hands", "handsupport", "hand_dominant", "handdominant", "doublehands", "doublehandsupport", "bothhands"}:
        return "hand_dominant"
    if normalized in {"mixed", "mixedsupport", "uncertain", "both"}:
        return "mixed_support"
    return "mixed_support"


def refine_detected_span_with_smaller_windows(
    *,
    video_path: Path,
    output_dir: Path,
    client: object,
    metadata: VideoMetadata,
    coarse_span: DetectedSpan,
    settings: DetectionSettings,
    exercise_name: str | None,
) -> tuple[DetectedSpan, list[WindowDetection]]:
    if settings.refinement_window_seconds <= 0.0 or settings.refinement_frames_per_window <= 0:
        return coarse_span, []

    refinement_start = max(0.0, coarse_span.start_seconds - max(0.0, settings.refinement_padding_seconds))
    refinement_end = min(
        metadata.duration_seconds,
        coarse_span.end_seconds + max(0.0, settings.refinement_padding_seconds),
    )
    if refinement_end <= refinement_start:
        return coarse_span, []

    refinement_detections: list[WindowDetection] = []
    window = DetectionWindow(
        index=10_000,
        start_seconds=refinement_start,
        end_seconds=refinement_end,
    )
    frame_paths = extract_window_frames(
        video_path=video_path,
        window=window,
        frames_per_window=settings.refinement_frames_per_window,
        max_frame_width=settings.max_frame_width,
        contact_sheet_enabled=settings.contact_sheet_enabled,
        contact_sheet_columns=settings.contact_sheet_columns,
        contact_sheet_tile_width=settings.refinement_contact_sheet_tile_width,
        contact_sheet_frames_per_sheet=settings.contact_sheet_frames_per_sheet,
        contact_sheet_jpeg_quality=settings.contact_sheet_jpeg_quality,
        contact_sheet_sequence_labels=settings.contact_sheet_sequence_labels,
        output_dir=output_dir / "window_0000",
    )
    refinement_detections.append(
        client.detect_window(
            frame_paths=frame_paths,
            window=window,
            exercise_name=exercise_name,
            require_complete_execution=True,
        )
    )

    refined_span = choose_detected_span(
        detections=refinement_detections,
        confidence_threshold=settings.confidence_threshold,
        merge_gap_seconds=min(settings.merge_gap_seconds, settings.refinement_window_seconds),
        min_segment_seconds=settings.min_segment_seconds,
        max_segment_seconds=settings.max_segment_seconds,
        settings=settings,
    )
    if refined_span is None:
        return coarse_span, refinement_detections
    if not refined_span_overlaps_coarse_span(refined_span=refined_span, coarse_span=coarse_span):
        return coarse_span, refinement_detections
    constrained_span = constrain_refined_span_to_coarse_span(
        refined_span=refined_span,
        coarse_span=coarse_span,
        settings=settings,
    )
    if constrained_span is None:
        return coarse_span, refinement_detections
    if not should_accept_refined_span(
        parent_span=coarse_span,
        refined_span=constrained_span,
        settings=settings,
    ):
        return coarse_span, refinement_detections
    return constrained_span, refinement_detections


STATIC_CHALLENGE_MAX_MODEL_CALLS = 1
STATIC_CHALLENGE_FOCUS_FRAME_COUNT = 8


@dataclass(frozen=True)
class StaticChallengeFocusQuery:
    """Code-owned request for a fixed region-focus crop in the challenge window.

    The frame indices and timestamps are selected here so the crop can only
    describe the bounded coarse-negative window, never an unbounded video.
    """

    video_path: Path
    start_seconds: float
    end_seconds: float
    frame_indices: tuple[int, ...]
    timestamps: tuple[float, ...]
    image_width: int
    image_height: int
    source_fps: float
    focus_regions: tuple[str, ...]


@dataclass(frozen=True)
class StaticChallengeFocus:
    """A fixed crop derived from observed target regions, with provenance."""

    crop_box: tuple[int, int, int, int]
    frame_indices: tuple[int, ...]
    timestamps: tuple[float, ...]
    provenance: dict[str, object]


def _static_challenge_focus_query(
    *,
    video_path: Path,
    coarse_span: DetectedSpan,
    metadata: VideoMetadata,
    focus_regions: tuple[str, ...],
) -> StaticChallengeFocusQuery:
    timestamps = linspace_times(
        coarse_span.start_seconds,
        coarse_span.end_seconds,
        STATIC_CHALLENGE_FOCUS_FRAME_COUNT,
    )
    last_frame_index = max(0, int(metadata.frame_count) - 1)
    fps = max(0.0, float(metadata.fps))
    frame_indices = tuple(
        max(0, min(last_frame_index, int(round(timestamp * fps))))
        for timestamp in timestamps
    )
    return StaticChallengeFocusQuery(
        video_path=video_path,
        start_seconds=float(coarse_span.start_seconds),
        end_seconds=float(coarse_span.end_seconds),
        frame_indices=frame_indices,
        timestamps=tuple(float(value) for value in timestamps),
        image_width=int(metadata.width),
        image_height=int(metadata.height),
        source_fps=fps,
        focus_regions=tuple(str(region) for region in focus_regions),
    )


def _static_challenge_focus_digest(
    focus: StaticChallengeFocus,
) -> str:
    payload = {
        "frameIndices": list(focus.frame_indices),
        "timestamps": list(focus.timestamps),
        "cropBox": list(focus.crop_box),
        "focusRegions": focus.provenance.get("focusRegions"),
        "imageWidth": focus.provenance.get("imageWidth"),
        "imageHeight": focus.provenance.get("imageHeight"),
        "provenance": focus.provenance,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def static_challenge_focus_from_pose_payload(
    payload: object,
    *,
    query: StaticChallengeFocusQuery | None = None,
    focus_regions: tuple[str, ...] = (),
    frame_indices: tuple[int, ...] = (),
    timestamps: tuple[float, ...] = (),
    image_width: int = 0,
    image_height: int = 0,
    min_keypoint_confidence: float = 0.8,
    padding_ratio: float = 0.10,
    max_person_count: int = 1,
    min_keypoint_coverage: float = 0.65,
) -> StaticChallengeFocus | None:
    """Derive a fixed union crop from observed target-region pose joints.

    Person count and keypoint coverage must be valid, and every requested
    frame index must have a temporally matching pose sample. Nothing is
    invented when the region is hidden or the payload does not cover the
    bounded challenge window.
    """
    if query is not None:
        focus_regions = query.focus_regions
        frame_indices = query.frame_indices
        timestamps = query.timestamps
        image_width = query.image_width
        image_height = query.image_height
    if not isinstance(payload, dict):
        return None
    samples = payload.get("dominantPoseSamples")
    if not isinstance(samples, list) or len(samples) < 3:
        return None
    person_count = payload.get("maxSignificantPersonCount", payload.get("personCount"))
    try:
        if int(person_count) != 1 or int(person_count) > max_person_count:
            return None
    except (TypeError, ValueError):
        return None
    coverage = payload.get("keypointCoverage")
    try:
        if not math.isfinite(float(coverage)) or float(coverage) < min_keypoint_coverage:
            return None
    except (TypeError, ValueError):
        return None
    from exercise_motion_pkg.target_motion import pose_joint_groups_for_observable_regions

    joint_names = {
        name
        for group in pose_joint_groups_for_observable_regions(focus_regions)
        for name in group
    }
    if not joint_names:
        return None
    usable = [
        sample
        for sample in samples
        if isinstance(sample, dict)
        and isinstance(sample.get("timeSeconds"), (int, float))
        and isinstance(sample.get("keypoints"), dict)
    ]
    if len(usable) < 3:
        return None
    sample_times = sorted(float(sample["timeSeconds"]) for sample in usable)
    gaps = [right - left for left, right in zip(sample_times, sample_times[1:]) if right > left]
    max_time_distance = max(0.5, 1.5 * (gaps[len(gaps) // 2] if gaps else 0.5))
    selected: list[dict[str, object]] = []
    for timestamp in timestamps:
        sample = min(usable, key=lambda item: abs(float(item["timeSeconds"]) - timestamp))
        if abs(float(sample["timeSeconds"]) - timestamp) > max_time_distance:
            return None
        selected.append(sample)
    if not selected:
        return None
    points: list[tuple[float, float]] = []
    body_heights: list[float] = []
    observed_counts = dict.fromkeys(joint_names, 0)
    for sample in selected:
        bbox = sample.get("bbox")
        if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
            try:
                height = float(bbox[3]) - float(bbox[1])
                if math.isfinite(height) and height > 0.:
                    body_heights.append(height)
            except (TypeError, ValueError):
                pass
        keypoints = sample["keypoints"]
        for name in joint_names:
            point = keypoints.get(name)
            if not isinstance(point, (list, tuple)) or len(point) < 3:
                continue
            try:
                x, y, confidence = float(point[0]), float(point[1]), float(point[2])
            except (TypeError, ValueError):
                continue
            if confidence >= min_keypoint_confidence and 0.0 <= x <= 1.0 and 0.0 <= y <= 1.0:
                points.append((x, y))
                observed_counts[name] += 1
    if (not points or not body_heights or image_width <= 0 or image_height <= 0
            or any(count < min_keypoint_coverage * len(selected) for count in observed_counts.values())):
        return None
    padding = sorted(body_heights)[len(body_heights) // 2] * padding_ratio
    padding_x = padding * (float(image_height) / float(image_width))
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    left = max(0.0, min(xs) - padding_x)
    right = min(1.0, max(xs) + padding_x)
    top = max(0.0, min(ys) - padding)
    bottom = min(1.0, max(ys) + padding)
    crop_box = (
        max(0, min(image_width, math.floor(left * image_width))),
        max(0, min(image_height, math.floor(top * image_height))),
        max(0, min(image_width, math.ceil(right * image_width))),
        max(0, min(image_height, math.ceil(bottom * image_height))),
    )
    if crop_box[2] - crop_box[0] < 2 or crop_box[3] - crop_box[1] < 2:
        return None
    return StaticChallengeFocus(
        crop_box=crop_box,
        frame_indices=tuple(int(index) for index in frame_indices),
        timestamps=tuple(float(value) for value in timestamps),
        provenance={
            "sampleCount": len(selected),
            "poseSampleCount": len(usable),
            "jointCount": len(points),
            "minKeypointConfidence": float(min_keypoint_confidence),
            "paddingRatio": float(padding_ratio),
            "focusRegions": list(focus_regions),
            "imageWidth": int(image_width),
            "imageHeight": int(image_height),
        },
    )


def _refine_static_challenge_with_focus(
    *,
    video_path: Path,
    output_dir: Path,
    client: object,
    coarse_span: DetectedSpan,
    focus: StaticChallengeFocus,
    settings: DetectionSettings,
    exercise_name: str | None,
) -> tuple[DetectedSpan, list[WindowDetection]] | None:
    """Run the single bounded challenge with a full-frame and focused view.

    Both sheets are built from one frame extraction, so tiles share identical
    timestamps and frame IDs, and the focus crop is fixed across the window.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    window = DetectionWindow(
        index=10_000,
        start_seconds=float(coarse_span.start_seconds),
        end_seconds=float(coarse_span.end_seconds),
    )
    frame_paths = extract_window_frames(
        video_path=video_path,
        window=window,
        frames_per_window=STATIC_CHALLENGE_FOCUS_FRAME_COUNT,
        max_frame_width=settings.max_frame_width,
        contact_sheet_enabled=False,
        output_dir=output_dir / "frames",
    )
    if not frame_paths:
        return None
    timestamps = linspace_times(window.start_seconds, window.end_seconds, len(frame_paths))
    context_sheet = build_frame_contact_sheet(
        frame_paths=frame_paths,
        timestamps=timestamps,
        output_path=output_dir / "context_sheet.jpg",
        columns=settings.contact_sheet_columns,
        tile_width=settings.contact_sheet_tile_width,
        jpeg_quality=settings.contact_sheet_jpeg_quality,
        sequence_labels=True,
    )
    try:
        focused_sheet = build_frame_contact_sheet(
            frame_paths=frame_paths,
            timestamps=timestamps,
            output_path=output_dir / "focused_sheet.jpg",
            columns=settings.contact_sheet_columns,
            tile_width=settings.refinement_contact_sheet_tile_width,
            jpeg_quality=settings.contact_sheet_jpeg_quality,
            sequence_labels=True,
            crop_box=focus.crop_box,
        )
    except ValueError:
        focused_sheet = None
    if context_sheet is None or focused_sheet is None:
        return None
    detection = client.detect_window(
        frame_paths=[context_sheet, focused_sheet],
        window=window,
        exercise_name=exercise_name,
        require_complete_execution=True,
    )
    return (
        DetectedSpan(
            start_seconds=window.start_seconds,
            end_seconds=window.end_seconds,
            confidence=float(detection.confidence),
            average_camera_variation=float(detection.camera_variation),
            contributing_windows=[window.index],
        ),
        [detection],
    )


def _is_negative_whole_body_verdict(detections: list[WindowDetection]) -> bool:
    """Return True only when every completed coarse verdict is negative.

    A zero-confidence parser or transport failure is unknown, not negative, so
    it must not open the bounded static challenge.
    """
    if not detections:
        return False
    if any(float(item.confidence) <= 0.0 for item in detections):
        return False
    return not any(bool(item.movement_present) for item in detections)


def _select_motion_witness(
    intervals: list[MotionInterval],
    *,
    duration_seconds: float,
) -> MotionInterval | None:
    """Pick the strongest localized pixel-motion interval.

    ``detect_motion_candidate_intervals`` returns one full-duration fallback
    interval when it cannot separate movement from clip background. That
    fallback is not independent evidence and must not trigger the challenge.
    """
    if duration_seconds <= 0.0:
        return None
    localized = [
        interval
        for interval in intervals
        if interval.end_seconds - interval.start_seconds < duration_seconds - 0.05
    ]
    return max(localized, key=lambda interval: float(interval.score), default=None)


def _finer_detection_proves_complete_execution(
    detections: list[WindowDetection],
    *,
    confidence_threshold: float,
) -> bool:
    """Require the finer pass to prove a complete, single, normal-speed rep."""
    for detection in detections:
        if not detection.movement_present or detection.confidence < confidence_threshold:
            continue
        executions = tuple(detection.executions or ())
        if not executions:
            if detection.contains_movement_start and detection.contains_movement_end:
                return True
            continue
        if any(
            execution.complete
            and execution.single_execution
            and execution.normal_speed
            and execution.fixed_camera
            and execution.single_person
            and execution.fully_in_frame
            and not execution.partial_movement
            and not execution.wrong_exercise_or_unrelated_movement
            and execution.start_posture_visible
            and execution.full_action_path_visible
            and execution.end_posture_visible
            and execution.target_exercise_match >= confidence_threshold
            for execution in executions
        ):
            return True
    return False


def _build_static_challenge_span(
    witness: MotionInterval,
    *,
    duration_seconds: float,
    min_segment_seconds: float,
    max_segment_seconds: float,
    confidence_threshold: float,
) -> DetectedSpan:
    """Expand a short witness to the minimum accepted segment duration.

    The witness localizes where motion is; it is not itself a candidate span.
    Symmetric expansion gives the finer pass context around the movement while
    remaining bounded by the clip and the normal segment limits.
    """
    start = max(0.0, float(witness.start_seconds))
    end = min(float(duration_seconds), float(witness.end_seconds))
    minimum = max(0.0, float(min_segment_seconds))
    maximum = max(minimum, float(max_segment_seconds))
    if end - start < minimum:
        padding = (minimum - (end - start)) / 2.0
        start = max(0.0, start - padding)
        end = min(float(duration_seconds), end + padding)
        if end - start < minimum:
            start = max(0.0, min(start, float(duration_seconds) - minimum))
            end = min(float(duration_seconds), start + minimum)
    if end - start > maximum:
        end = start + maximum
    return DetectedSpan(
        start_seconds=start,
        end_seconds=end,
        confidence=float(confidence_threshold),
        average_camera_variation=0.0,
        contributing_windows=[],
    )


def _challenge_negative_coarse_verdict(
    *,
    detections: list[WindowDetection],
    motion_intervals: list[MotionInterval],
    duration_seconds: float,
    min_segment_seconds: float,
    max_segment_seconds: float,
    confidence_threshold: float,
    refine_window: Callable[
        [DetectedSpan, StaticChallengeFocus | None],
        tuple[DetectedSpan, list[WindowDetection]],
    ],
    focus_provider: Callable[[DetectedSpan], StaticChallengeFocus | None] | None = None,
) -> tuple[DetectedSpan | None, list[WindowDetection], dict[str, object]]:
    """Run at most one finer challenge for an all-negative coarse verdict.

    This owns only the generic decision. It names no exercise, crops no
    anatomical region, and never relaxes the normal complete-execution gates.
    """
    info: dict[str, object] = {"applied": False, "modelCalls": 0}
    if not _is_negative_whole_body_verdict(detections):
        info["reason"] = "coarse_verdict_not_negative_or_unknown"
        return None, [], info

    witness = _select_motion_witness(motion_intervals, duration_seconds=duration_seconds)
    if witness is None:
        info["reason"] = "no_independent_motion_witness"
        return None, [], info

    coarse_span = _build_static_challenge_span(
        witness,
        duration_seconds=duration_seconds,
        min_segment_seconds=min_segment_seconds,
        max_segment_seconds=max_segment_seconds,
        confidence_threshold=confidence_threshold,
    )
    info.update(
        applied=True,
        motionWitness={
            "startSeconds": float(witness.start_seconds),
            "endSeconds": float(witness.end_seconds),
            "score": float(witness.score),
        },
        challengeWindow={
            "startSeconds": coarse_span.start_seconds,
            "endSeconds": coarse_span.end_seconds,
        },
        maxModelCalls=STATIC_CHALLENGE_MAX_MODEL_CALLS,
    )

    focus: StaticChallengeFocus | None = None
    if focus_provider is not None:
        try:
            focus = focus_provider(coarse_span)
        except Exception as exc:  # noqa: BLE001 - whole-body fallback stays safe
            LOGGER.warning("Static challenge region-focus provider failed: %s", exc)
    info["regionFocus"] = (
        {
            "applied": True,
            "cropBox": list(focus.crop_box),
            "frameIndices": list(focus.frame_indices),
            "timestamps": list(focus.timestamps),
            "provenance": dict(focus.provenance),
            "provenanceSha256": _static_challenge_focus_digest(focus),
        }
        if focus is not None
        else {"applied": False}
    )

    refined_span, challenge_detections = refine_window(coarse_span, focus)
    info["modelCalls"] = STATIC_CHALLENGE_MAX_MODEL_CALLS
    if refined_span is None or refined_span is coarse_span:
        info["reason"] = "finer_evidence_negative"
        return None, challenge_detections, info
    if not _finer_detection_proves_complete_execution(
        challenge_detections,
        confidence_threshold=confidence_threshold,
    ):
        info["reason"] = "finer_evidence_incomplete_or_unknown"
        return None, challenge_detections, info

    info["reason"] = "finer_evidence_complete_positive"
    info["resultSpan"] = {
        "startSeconds": refined_span.start_seconds,
        "endSeconds": refined_span.end_seconds,
        "confidence": refined_span.confidence,
    }
    return refined_span, challenge_detections, info


def refine_detected_span_with_active_search(
    *,
    video_path: Path,
    output_dir: Path,
    client: LlamaCppVisionClient,
    metadata: VideoMetadata,
    coarse_span: DetectedSpan,
    settings: DetectionSettings,
    exercise_name: str | None,
) -> tuple[DetectedSpan, list[WindowDetection]]:
    current_span = coarse_span
    detections: list[WindowDetection] = []
    for round_index in range(max(0, settings.active_refinement_max_rounds)):
        current_duration = current_span.end_seconds - current_span.start_seconds
        if current_duration <= settings.active_refinement_tolerance_seconds:
            break
        subwindows = build_active_refinement_windows(
            span=current_span,
            metadata=metadata,
            round_index=round_index,
            settings=settings,
        )
        if not subwindows:
            break

        def classify_subwindow(window: DetectionWindow) -> WindowDetection:
            frame_paths = extract_window_frames(
                video_path=video_path,
                window=window,
                frames_per_window=settings.refinement_frames_per_window,
                max_frame_width=settings.max_frame_width,
                contact_sheet_enabled=settings.contact_sheet_enabled,
                contact_sheet_columns=settings.contact_sheet_columns,
                contact_sheet_tile_width=settings.refinement_contact_sheet_tile_width,
                contact_sheet_frames_per_sheet=settings.contact_sheet_frames_per_sheet,
                contact_sheet_jpeg_quality=settings.contact_sheet_jpeg_quality,
                contact_sheet_sequence_labels=settings.contact_sheet_sequence_labels,
                output_dir=output_dir / f"round_{round_index:02d}" / f"window_{window.index:04d}",
            )
            return client.detect_window(
                frame_paths=frame_paths,
                window=window,
                exercise_name=exercise_name,
                require_complete_execution=True,
            )

        accepted_span: DetectedSpan | None = None
        for subwindow in order_active_refinement_windows(subwindows=subwindows, parent_span=current_span):
            round_detection = classify_subwindow(subwindow)
            detections.append(round_detection)
            refined_span = choose_detected_span(
                detections=[round_detection],
                confidence_threshold=settings.confidence_threshold,
                merge_gap_seconds=min(settings.merge_gap_seconds, current_duration),
                min_segment_seconds=settings.min_segment_seconds,
                max_segment_seconds=min(settings.max_segment_seconds, current_duration),
                settings=settings,
            )
            if refined_span is None:
                continue
            constrained_span = constrain_refined_span_to_coarse_span(
                refined_span=refined_span,
                coarse_span=current_span,
                settings=settings,
            )
            if constrained_span is None:
                continue
            if not should_accept_refined_span(
                parent_span=current_span,
                refined_span=constrained_span,
                settings=settings,
            ):
                continue
            accepted_span = constrained_span
            break
        if accepted_span is None:
            break
        if (accepted_span.end_seconds - accepted_span.start_seconds) >= current_duration - 0.05:
            break
        current_span = accepted_span
    return current_span, detections


def build_active_refinement_windows(
    *,
    span: DetectedSpan,
    metadata: VideoMetadata,
    round_index: int,
    settings: DetectionSettings,
) -> list[DetectionWindow]:
    span_duration = span.end_seconds - span.start_seconds
    if span_duration <= 0:
        return []
    subwindow_seconds = max(
        _effective_min_segment_seconds(settings.min_segment_seconds), span_duration * 0.65,
    )
    overlap_seconds = max(
        0.0,
        min(subwindow_seconds - 0.25, subwindow_seconds * settings.active_refinement_overlap_ratio),
    )
    relative_windows = iter_detection_windows(
        duration_seconds=span_duration,
        window_seconds=subwindow_seconds,
        overlap_seconds=overlap_seconds,
    )
    windows: list[DetectionWindow] = []
    for relative_window in relative_windows:
        start_seconds = max(0.0, span.start_seconds + relative_window.start_seconds)
        end_seconds = min(metadata.duration_seconds, span.start_seconds + relative_window.end_seconds)
        if end_seconds <= start_seconds:
            continue
        windows.append(
            DetectionWindow(
                index=20_000 + round_index * 1_000 + len(windows),
                start_seconds=start_seconds,
                end_seconds=end_seconds,
            )
        )
    return windows


def order_active_refinement_windows(
    *,
    subwindows: list[DetectionWindow],
    parent_span: DetectedSpan,
) -> list[DetectionWindow]:
    parent_midpoint = (parent_span.start_seconds + parent_span.end_seconds) / 2.0
    return sorted(
        subwindows,
        key=lambda window: (
            abs(((window.start_seconds + window.end_seconds) / 2.0) - parent_midpoint),
            window.end_seconds - window.start_seconds,
        ),
    )


def refined_span_overlaps_coarse_span(*, refined_span: DetectedSpan, coarse_span: DetectedSpan) -> bool:
    overlap_start = max(refined_span.start_seconds, coarse_span.start_seconds)
    overlap_end = min(refined_span.end_seconds, coarse_span.end_seconds)
    if overlap_end <= overlap_start:
        return False
    refined_duration = max(0.001, refined_span.end_seconds - refined_span.start_seconds)
    coarse_duration = max(0.001, coarse_span.end_seconds - coarse_span.start_seconds)
    return (overlap_end - overlap_start) >= min(refined_duration, coarse_duration) * 0.25


def constrain_refined_span_to_coarse_span(
    *,
    refined_span: DetectedSpan,
    coarse_span: DetectedSpan,
    settings: DetectionSettings,
) -> DetectedSpan | None:
    start_seconds = max(refined_span.start_seconds, coarse_span.start_seconds)
    end_seconds = min(refined_span.end_seconds, coarse_span.end_seconds)
    if end_seconds <= start_seconds:
        return None
    constrained = DetectedSpan(
        start_seconds=start_seconds,
        end_seconds=end_seconds,
        confidence=refined_span.confidence,
        average_camera_variation=refined_span.average_camera_variation,
        contributing_windows=list(refined_span.contributing_windows),
    )
    if not _span_has_reasonable_length(
        constrained,
        min_segment_seconds=(
            0.0 if settings.min_segment_seconds is None
            else _effective_min_segment_seconds(settings.min_segment_seconds)
        ),
        max_segment_seconds=settings.max_segment_seconds,
    ):
        return None
    return constrained


def should_accept_refined_span(
    *,
    parent_span: DetectedSpan,
    refined_span: DetectedSpan,
    settings: DetectionSettings,
) -> bool:
    parent_duration = max(0.001, parent_span.end_seconds - parent_span.start_seconds)
    refined_duration = max(0.001, refined_span.end_seconds - refined_span.start_seconds)
    if refined_duration < parent_duration * max(0.0, settings.min_refinement_duration_ratio):
        return False
    parent_score = max(0.001, parent_span.confidence)
    if refined_span.confidence < parent_score * max(0.0, settings.min_refined_score_ratio):
        return False
    return True


def save_detection_result(path: Path, result: DetectionResult) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "videoPath": result.video_path,
        "exerciseName": result.exercise_name,
        "sourceDurationSeconds": result.source_duration_seconds,
        "sourceFps": result.source_fps,
        "sourceTotalFrames": result.source_total_frames,
        "sourceResolution": {
            "width": result.source_width,
            "height": result.source_height,
        },
        "windowSeconds": result.window_seconds,
        "overlapSeconds": result.overlap_seconds,
        "detectionCache": result.cache,
        "detectedSpan": None if result.detected_span is None else asdict(result.detected_span),
        "windows": [
            {
                "index": item.window.index,
                "startSeconds": item.window.start_seconds,
                "endSeconds": item.window.end_seconds,
                "movementPresent": item.movement_present,
                "containsMovementStart": item.contains_movement_start,
                "containsMovementEnd": item.contains_movement_end,
                "movementStartSeconds": item.movement_start_seconds,
                "movementEndSeconds": item.movement_end_seconds,
                "confidence": item.confidence,
                "summary": item.summary,
                "reason": item.reason,
                "cameraVariation": item.camera_variation,
                "framePaths": item.frame_paths,
                "executions": [asdict(execution) for execution in item.executions],
            }
            for item in result.windows
        ],
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def read_video_metadata(video_path: Path) -> VideoMetadata:
    basic = read_basic_video_metadata(video_path)
    return VideoMetadata(
        duration_seconds=basic.duration_seconds,
        fps=basic.fps,
        frame_count=basic.frame_count,
        width=basic.width,
        height=basic.height,
    )


def detect_motion_candidate_intervals(
    *,
    video_path: Path,
    metadata: VideoMetadata,
    settings: DetectionSettings,
) -> list[MotionInterval]:
    try:
        import cv2
    except ImportError:
        return [MotionInterval(0.0, metadata.duration_seconds, 1.0)]

    if metadata.duration_seconds <= 0:
        return []
    sample_fps = max(0.25, settings.motion_sample_fps)
    sample_step_seconds = 1.0 / sample_fps
    capture = cv2.VideoCapture(str(video_path))
    if not capture.isOpened():
        return [MotionInterval(0.0, metadata.duration_seconds, 1.0)]
    samples: list[tuple[float, float]] = []
    previous_gray = None
    timestamp_seconds = 0.0
    try:
        while timestamp_seconds <= metadata.duration_seconds:
            capture.set(cv2.CAP_PROP_POS_MSEC, timestamp_seconds * 1000.0)
            ok, frame = capture.read()
            if not ok:
                timestamp_seconds += sample_step_seconds
                continue
            if settings.max_frame_width > 0 and frame.shape[1] > settings.max_frame_width:
                scale = settings.max_frame_width / float(frame.shape[1])
                target_size = (settings.max_frame_width, max(1, int(round(frame.shape[0] * scale))))
                frame = cv2.resize(frame, target_size, interpolation=cv2.INTER_AREA)
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            gray = cv2.GaussianBlur(gray, (5, 5), 0)
            if previous_gray is not None:
                score = float(cv2.absdiff(gray, previous_gray).mean())
                samples.append((timestamp_seconds, score))
            previous_gray = gray
            timestamp_seconds += sample_step_seconds
    finally:
        capture.release()
    if not samples:
        return [MotionInterval(0.0, metadata.duration_seconds, 1.0)]

    scores = sorted(score for _, score in samples)
    high_score = scores[int((len(scores) - 1) * 0.9)]
    median_score = scores[len(scores) // 2]
    threshold = median_score + (high_score - median_score) * max(0.0, min(1.0, settings.motion_threshold_ratio))
    active_samples = [(timestamp, score) for timestamp, score in samples if score >= threshold]
    if not active_samples:
        return [MotionInterval(0.0, metadata.duration_seconds, 1.0)]

    intervals: list[MotionInterval] = []
    current_start = active_samples[0][0]
    current_end = active_samples[0][0]
    current_scores = [active_samples[0][1]]
    max_gap = max(sample_step_seconds * 2.0, settings.motion_merge_gap_seconds)
    for timestamp, score in active_samples[1:]:
        if timestamp - current_end <= max_gap:
            current_end = timestamp
            current_scores.append(score)
            continue
        intervals.append(
            _build_motion_interval(
                start_seconds=current_start,
                end_seconds=current_end,
                scores=current_scores,
                duration_seconds=metadata.duration_seconds,
                settings=settings,
            )
        )
        current_start = timestamp
        current_end = timestamp
        current_scores = [score]
    intervals.append(
        _build_motion_interval(
            start_seconds=current_start,
            end_seconds=current_end,
            scores=current_scores,
            duration_seconds=metadata.duration_seconds,
            settings=settings,
        )
    )
    intervals = [
        interval
        for interval in merge_motion_intervals(intervals, merge_gap_seconds=settings.motion_merge_gap_seconds)
        if interval.end_seconds - interval.start_seconds >= settings.motion_min_interval_seconds
    ]
    if not intervals:
        return [MotionInterval(0.0, metadata.duration_seconds, 1.0)]
    return sorted(intervals, key=lambda item: item.score, reverse=True)[: max(1, settings.max_motion_candidates)]


def _build_motion_interval(
    *,
    start_seconds: float,
    end_seconds: float,
    scores: list[float],
    duration_seconds: float,
    settings: DetectionSettings,
) -> MotionInterval:
    padding = max(0.0, settings.motion_padding_seconds)
    return MotionInterval(
        start_seconds=max(0.0, start_seconds - padding),
        end_seconds=min(duration_seconds, end_seconds + padding),
        score=sum(scores) / max(1, len(scores)),
    )


def merge_motion_intervals(intervals: list[MotionInterval], *, merge_gap_seconds: float) -> list[MotionInterval]:
    if not intervals:
        return []
    ordered = sorted(intervals, key=lambda item: item.start_seconds)
    merged: list[MotionInterval] = [ordered[0]]
    for interval in ordered[1:]:
        previous = merged[-1]
        if interval.start_seconds - previous.end_seconds > merge_gap_seconds:
            merged.append(interval)
            continue
        merged[-1] = MotionInterval(
            start_seconds=previous.start_seconds,
            end_seconds=max(previous.end_seconds, interval.end_seconds),
            score=max(previous.score, interval.score),
        )
    return merged


def _normalized_chunk_retry_multipliers(multipliers: tuple[float, ...]) -> tuple[float, ...]:
    cleaned = sorted({float(value) for value in multipliers if float(value) > 0.0})
    if not cleaned:
        return (1.0,)
    if 1.0 not in cleaned:
        cleaned.insert(0, 1.0)
    return tuple(cleaned)


def _classify_detection_windows_parallel(
    *,
    windows: list[DetectionWindow],
    classify_window: Callable[[DetectionWindow], WindowDetection],
    classification_workers: int,
) -> list[WindowDetection]:
    if not windows:
        return []
    worker_count = max(1, min(classification_workers, len(windows)))
    if worker_count == 1:
        return [classify_window(window) for window in windows]
    detections_by_index: dict[int, WindowDetection] = {}
    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        futures = {executor.submit(classify_window, window): window for window in windows}
        for future in as_completed(futures):
            window = futures[future]
            detections_by_index[window.index] = future.result()
    return [detections_by_index[window.index] for window in windows]


def iter_detection_windows_for_intervals(
    *,
    intervals: list[MotionInterval],
    duration_seconds: float,
    window_seconds: float,
    overlap_seconds: float,
) -> list[DetectionWindow]:
    if not intervals:
        return iter_detection_windows(
            duration_seconds=duration_seconds,
            window_seconds=window_seconds,
            overlap_seconds=overlap_seconds,
        )
    windows: list[DetectionWindow] = []
    seen: set[tuple[float, float]] = set()
    for interval in sorted(intervals, key=lambda item: item.start_seconds):
        interval_duration = max(0.0, interval.end_seconds - interval.start_seconds)
        if interval_duration <= window_seconds:
            start = max(0.0, min(interval.start_seconds, duration_seconds))
            end = min(duration_seconds, max(interval.end_seconds, start + min(window_seconds, duration_seconds - start)))
            start = max(0.0, min(start, max(0.0, end - window_seconds)))
            key = (round(start, 3), round(end, 3))
            if key not in seen and end > start:
                seen.add(key)
                windows.append(DetectionWindow(index=len(windows), start_seconds=start, end_seconds=end))
            continue
        for window in iter_detection_windows(
            duration_seconds=interval_duration,
            window_seconds=window_seconds,
            overlap_seconds=overlap_seconds,
        ):
            start = interval.start_seconds + window.start_seconds
            end = min(duration_seconds, interval.start_seconds + window.end_seconds)
            key = (round(start, 3), round(end, 3))
            if key in seen or end <= start:
                continue
            seen.add(key)
            windows.append(DetectionWindow(index=len(windows), start_seconds=start, end_seconds=end))
    return windows


def iter_detection_windows(
    *,
    duration_seconds: float,
    window_seconds: float,
    overlap_seconds: float,
) -> list[DetectionWindow]:
    if duration_seconds <= 0:
        return []
    window_seconds = max(0.5, window_seconds)
    step_seconds = max(0.25, window_seconds - overlap_seconds)
    windows: list[DetectionWindow] = []
    start = 0.0
    index = 0
    while start < duration_seconds:
        end = min(duration_seconds, start + window_seconds)
        windows.append(DetectionWindow(index=index, start_seconds=start, end_seconds=end))
        index += 1
        if end >= duration_seconds:
            break
        start += step_seconds
    return windows


def extract_window_frames(
    *,
    video_path: Path,
    window: DetectionWindow,
    frames_per_window: int,
    max_frame_width: int,
    contact_sheet_enabled: bool = True,
    contact_sheet_columns: int = 4,
    contact_sheet_tile_width: int = 480,
    contact_sheet_frames_per_sheet: int = 8,
    contact_sheet_jpeg_quality: int = 90,
    contact_sheet_sequence_labels: bool = False,
    contact_sheet_crop_empty_borders: bool = False,
    native_frame_lookup: dict[str, Path] | None = None,
    output_dir: Path,
    strict_exposure_plan: dict | None = None,
) -> list[Path]:
    try:
        import cv2
    except ImportError as exc:
        raise RuntimeError(
            "opencv-python is required for exercise segment detection. Install with: pip install -e .[motion]"
        ) from exc

    if strict_exposure_plan is not None:
        output_dir = output_dir.parent.resolve() / output_dir.name
        output_dir.mkdir(parents=True, exist_ok=True)
        stage_dir = Path(tempfile.mkdtemp(prefix=f".{output_dir.name}.strict-render-",
                                          dir=output_dir.parent)).resolve(strict=True)
        try:
            staged_sheets = _extract_strict_contact_sheets(
                video_path=video_path, plan=strict_exposure_plan, output_dir=stage_dir,
                strict_output=stage_dir / "strict_extracted", window=window,
                columns=contact_sheet_columns, tile_width=contact_sheet_tile_width,
                frames_per_sheet=contact_sheet_frames_per_sheet, jpeg_quality=contact_sheet_jpeg_quality,
                sequence_labels=contact_sheet_sequence_labels,
                crop_empty_borders=contact_sheet_crop_empty_borders,
            )
            entry = stage_dir / "contact_sheet_evidence.json"
            data = json.loads(entry.read_text(encoding="utf-8"))
            for row in data.get("selected", []):
                for key in ("imagePath", "samplePath"):
                    value = row.get(key)
                    if value:
                        # The extractor records physical paths. Compare like
                        # roots and never follow a previous publication's links.
                        relative = Path(value).resolve(strict=True).relative_to(stage_dir)
                        row[key] = str(output_dir / relative)
            entry.write_text(json.dumps(data, indent=2), encoding="utf-8")
            previous = output_dir.with_name(output_dir.name + ".strict-old")
            if previous.exists():
                shutil.rmtree(previous)
            if output_dir.exists():
                output_dir.rename(previous)
            try:
                stage_dir.rename(output_dir)
            except Exception:
                if previous.exists() and not output_dir.exists():
                    previous.rename(output_dir)
                raise
            shutil.rmtree(previous, ignore_errors=True)
            return [output_dir / path.name for path in staged_sheets]
        except Exception:
            shutil.rmtree(stage_dir, ignore_errors=True)
            raise

    output_dir.mkdir(parents=True, exist_ok=True)
    times = linspace_times(window.start_seconds, window.end_seconds, max(1, frames_per_window))
    ffmpeg_available = resolve_ffmpeg_path() is not None
    cached_native_paths = (
        [native_frame_lookup.get(f"{timestamp_seconds:.3f}") for timestamp_seconds in times]
        if native_frame_lookup is not None
        else []
    )
    frame_paths: list[Path] = []
    if cached_native_paths and all(path is not None and path.is_file() for path in cached_native_paths):
        for frame_index, cached_path in enumerate(cached_native_paths, start=1):
            frame_path = output_dir / f"frame_{frame_index:02d}.jpg"
            shutil.copyfile(cached_path, frame_path)
            frame_paths.append(frame_path)
    else:
        frame_paths = extract_window_frames_with_ffmpeg(
            video_path=video_path, times=times, max_frame_width=max_frame_width,
            output_dir=output_dir,
        )
    if strict_exposure_plan is None and contact_sheet_enabled and frame_paths:
        timestamps = times[:len(frame_paths)]
        build_frame_contact_sheets(
            frame_paths=frame_paths, timestamps=timestamps, output_dir=output_dir,
            columns=contact_sheet_columns, tile_width=contact_sheet_tile_width,
            frames_per_sheet=contact_sheet_frames_per_sheet,
            jpeg_quality=contact_sheet_jpeg_quality,
            sequence_labels=contact_sheet_sequence_labels,
            crop_empty_borders=contact_sheet_crop_empty_borders,
        )
    return frame_paths


def _extract_strict_contact_sheets(
    *, video_path: Path, plan: dict, output_dir: Path, strict_output: Path,
    window: DetectionWindow, columns: int, tile_width: int, frames_per_sheet: int,
    jpeg_quality: int, sequence_labels: bool, crop_empty_borders: bool,
) -> list[Path]:
    import cv2
    manifest = extract_strict_decoded_exposure_frames(video_path=video_path, plan=plan,
                                                       output_dir=strict_output)
    frame_paths = [Path(row["imagePath"]) for row in manifest]
    timestamps = [float(row["localSeconds"]) for row in manifest]
    frames_per_sheet = max(1, int(frames_per_sheet))
    sheets = build_frame_contact_sheets(
        frame_paths=frame_paths, timestamps=timestamps, output_dir=output_dir,
        columns=columns, tile_width=tile_width, frames_per_sheet=frames_per_sheet,
        jpeg_quality=jpeg_quality, sequence_labels=sequence_labels,
        crop_empty_borders=crop_empty_borders,
    )
    if not sheets:
        raise ValueError("strict decoded contact sheet generation failed")
    evidence = {
        "schemaVersion": 2, "strictExposurePlan": plan, "selected": manifest,
        "sheets": {
            path.name: {
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "frames": [
                    {"number": index + 1, "timestampSeconds": timestamps[index],
                     "ordinal": manifest[index]["ordinal"], "ptsSeconds": manifest[index]["ptsSeconds"],
                     "imageSha256": manifest[index]["imageSha256"]}
                    for index in range(start, min(start + frames_per_sheet, len(manifest)))
                ],
            }
            for path, start in ((sheets[i], i * frames_per_sheet) for i in range(len(sheets)))
        },
    }
    for index, row in enumerate(manifest, start=1):
        image_path = Path(row["imagePath"])
        sample_path = output_dir / f"frame_{index:02d}.jpg"
        if not cv2.imwrite(str(sample_path), cv2.imread(str(image_path))):
            raise ValueError("strict decoded sample image conversion failed")
        row["samplePath"] = str(sample_path.resolve())
        row["sampleSha256"] = hashlib.sha256(sample_path.read_bytes()).hexdigest()
    evidence["selected"] = manifest
    (output_dir / "contact_sheet_evidence.json").write_text(json.dumps(evidence, indent=2),
                                                            encoding="utf-8")
    return sheets


def _single_video_stream(video_path: Path) -> bool:
    """Only batch unambiguous streams small enough for four simultaneous decoders."""
    # The bundled imageio FFmpeg ships without ffprobe. Ask the decoder
    # itself for a header for *all* video streams, without decoding frames.
    ffmpeg = resolve_ffmpeg_path()
    if not ffmpeg:
        return False
    try:
        result = subprocess.run(
            [ffmpeg, "-v", "error", "-i", str(video_path), "-map", "0:v",
             "-c", "copy", "-frames:v", "0", "-f", "framehash", "-"],
            capture_output=True, timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    if result.returncode or result.stdout.count(b"#media_type ") != 1:
        return False
    dimensions = re.search(rb"^#dimensions 0: (\d+)x(\d+)", result.stdout, re.MULTILINE)
    return bool(dimensions and int(dimensions[1]) * int(dimensions[2]) <= 1920 * 1080)


def extract_window_frames_with_ffmpeg(
    *,
    video_path: Path,
    times: list[float],
    max_frame_width: int,
    output_dir: Path,
) -> list[Path]:
    ffmpeg = resolve_ffmpeg_path()
    if ffmpeg is None:
        return []
    frame_paths: list[Path] = []
    scale_filter = ["-vf", f"scale='min({max_frame_width},iw)':-2"] if max_frame_width > 0 else []
    output_dir.mkdir(parents=True, exist_ok=True)

    def decode(batch: list[tuple[float, Path]]) -> bool:
        # Keep independent input seeks and independent one-frame JPEG encodes.
        # A continuous fps filter can pick a different exposure, especially on VFR.
        command = [ffmpeg, "-hide_banner", "-y", "-loglevel", "error"]
        for timestamp, _ in batch:
            seek = math.floor(timestamp * 1_000_000) / 1_000_000
            command.extend(["-ss", f"{seek:.6f}", "-i", str(video_path)])
        for index, (_, path) in enumerate(batch):
            if len(batch) > 1:
                command.extend(["-map", f"{index}:v:0"])
            command.extend(["-frames:v", "1", *scale_filter, "-q:v", "5", str(path)])
        try:
            result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    text=True, timeout=20)
        except subprocess.TimeoutExpired:
            return False
        return result.returncode == 0 and all(
            path.is_file() and path.stat().st_size > 0 for _, path in batch)

    # Bound simultaneous decoders. Ambiguous streams keep the original command.
    width = 4 if len(times) >= 4 and _single_video_stream(video_path) else 1
    with tempfile.TemporaryDirectory(dir=output_dir) as temporary_directory:
        temp = Path(temporary_directory)
        for start in range(0, len(times), width):
            batch = [(times[i], temp / f"frame_{i+1:02d}.jpg")
                     for i in range(start, min(start + width, len(times)))]
            complete = decode(batch)
            for timestamp, temporary_frame in batch:
                if not complete:
                    if len(batch) == 1:
                        continue
                    # A partial output from a failed batch is not evidence.
                    temporary_frame.unlink(missing_ok=True)
                    if not decode([(timestamp, temporary_frame)]):
                        continue
                frame_path = output_dir / temporary_frame.name
                temporary_frame.replace(frame_path)
                frame_paths.append(frame_path)
    return frame_paths


def source_review_images(frames: list[Path]) -> list[Path]:
    """Use the numbered sheets only when they cover this exact frame sequence."""
    if not frames:
        return frames
    directory = frames[0].parent
    if any(path != directory / f"frame_{i:02d}.jpg" for i, path in enumerate(frames, 1)):
        return frames
    try:
        sheets = json.loads((directory / "contact_sheet_evidence.json").read_text(encoding="utf-8"))["sheets"]
        paths = []
        numbers = []
        for i in range(1, len(sheets) + 1):
            path = directory / f"contact_sheet_{i:02d}.jpg"
            evidence = sheets[path.name]
            if hashlib.sha256(path.read_bytes()).hexdigest() != evidence["sha256"]:
                return frames
            for row in evidence["frames"]:
                numbers.append(row["number"])
                if len(numbers) > len(frames):
                    return frames
                frame = frames[len(numbers) - 1]
                digest = row.get("sourceSha256")
                if digest:
                    if hashlib.sha256(frame.read_bytes()).hexdigest() != digest:
                        return frames
                elif frame.stat().st_mtime_ns > path.stat().st_mtime_ns:
                    return frames
            paths.append(path)
        if numbers == list(range(1, len(frames) + 1)):
            return paths
    except (OSError, KeyError, TypeError, ValueError):
        pass
    return frames


def build_frame_contact_sheets(
    *,
    frame_paths: list[Path],
    timestamps: list[float],
    output_dir: Path,
    columns: int,
    tile_width: int,
    frames_per_sheet: int,
    jpeg_quality: int,
    sequence_labels: bool = False,
    crop_empty_borders: bool = False,
) -> list[Path]:
    frames_per_sheet = max(1, frames_per_sheet)
    if len(timestamps) != len(frame_paths):
        return []
    crop_box = persistent_border_crop(frame_paths) if crop_empty_borders else None
    if crop_empty_borders:
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "contact_sheet_crop.json").write_text(
            json.dumps({"policyVersion": CONTACT_SHEET_CROP_POLICY_VERSION,
                        "cropBox": crop_box, "applied": crop_box is not None,
                        "framePaths": [str(path) for path in frame_paths]}, indent=2),
            encoding="utf-8",
        )
    contact_sheets: list[Path] = []
    for sheet_index, start_index in enumerate(range(0, len(frame_paths), frames_per_sheet), start=1):
        sheet_frame_paths = frame_paths[start_index : start_index + frames_per_sheet]
        sheet_timestamps = timestamps[start_index : start_index + frames_per_sheet]
        sheet_path = build_frame_contact_sheet(
            frame_paths=sheet_frame_paths,
            timestamps=sheet_timestamps,
            output_path=output_dir / f"contact_sheet_{sheet_index:02d}.jpg",
            columns=columns,
            tile_width=tile_width,
            jpeg_quality=jpeg_quality,
            sequence_labels=sequence_labels,
            sequence_label_offset=start_index,
            sequence_label_total=len(frame_paths),
            crop_box=crop_box,
        )
        if sheet_path is None:
            return []
        if sheet_path is not None:
            contact_sheets.append(sheet_path)
    return contact_sheets


def build_frame_contact_sheet(
    *,
    frame_paths: list[Path],
    timestamps: list[float],
    output_path: Path,
    columns: int,
    tile_width: int,
    jpeg_quality: int,
    sequence_labels: bool = False,
    sequence_label_offset: int = 0,
    sequence_label_total: int | None = None,
    crop_box: tuple[int, int, int, int] | None = None,
) -> Path | None:
    try:
        import cv2
        import numpy as np
    except ImportError:
        return None
    if not frame_paths:
        return None
    columns = max(1, columns)
    tile_width = max(160, tile_width)
    jpeg_quality = max(1, min(100, jpeg_quality))
    tiles = []
    tile_height = None
    for index, frame_path in enumerate(frame_paths):
        frame = cv2.imread(str(frame_path))
        if frame is None:
            return None
        if crop_box is not None:
            left, top, right, bottom = crop_box
            if not (0 <= left < right <= frame.shape[1] and 0 <= top < bottom <= frame.shape[0]):
                raise ValueError("Contact-sheet crop does not fit every frame")
            frame = frame[top:bottom, left:right]
        scale = tile_width / float(frame.shape[1])
        target_height = max(1, int(round(frame.shape[0] * scale)))
        resized = cv2.resize(frame, (tile_width, target_height), interpolation=cv2.INTER_AREA)
        if tile_height is None:
            tile_height = target_height
        elif target_height != tile_height:
            resized = cv2.resize(resized, (tile_width, tile_height), interpolation=cv2.INTER_AREA)
        timestamp = timestamps[index] if index < len(timestamps) else 0.0
        draw_contact_sheet_tile_label(
            cv2,
            resized,
            frame_number=sequence_label_offset + index + 1,
            total_frames=sequence_label_total or len(frame_paths),
            timestamp_seconds=timestamp,
            sequence_labels=sequence_labels,
        )
        tiles.append(resized)
    if not tiles or tile_height is None:
        return None
    rows = (len(tiles) + columns - 1) // columns
    sheet = np.full((rows * tile_height, columns * tile_width, 3), 24, dtype=np.uint8)
    for index, tile in enumerate(tiles):
        row = index // columns
        column = index % columns
        y = row * tile_height
        x = column * tile_width
        sheet[y : y + tile_height, x : x + tile_width] = tile
    output_path.parent.mkdir(parents=True, exist_ok=True)
    ok = cv2.imwrite(str(output_path), sheet, [int(cv2.IMWRITE_JPEG_QUALITY), jpeg_quality])
    if not ok or not output_path.exists() or output_path.stat().st_size <= 0:
        return None
    # Single-sheet overviews need the same provenance as paginated sheets.
    if len(timestamps) == len(frame_paths) and all(math.isfinite(value) for value in timestamps):
        from .stage_cache import stage_lock
        manifest_path = output_path.parent / 'contact_sheet_evidence.json'
        with stage_lock(output_path.parent / 'contact_sheet_evidence.lock'):
            try:
                manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
                if not isinstance(manifest.get('sheets'), dict):
                    manifest = {'schemaVersion': 1, 'sheets': {}}
            except (OSError, ValueError, AttributeError):
                manifest = {'schemaVersion': 1, 'sheets': {}}
            manifest['sheets'][output_path.name] = {
                'sha256': hashlib.sha256(output_path.read_bytes()).hexdigest(),
                'frames': [{'number': sequence_label_offset + index + 1, 'timestampSeconds': timestamp,
                            'sourceSha256': hashlib.sha256(frame_paths[index].read_bytes()).hexdigest()}
                           for index, timestamp in enumerate(timestamps)],
            }
            temporary = manifest_path.with_suffix('.tmp')
            temporary.write_text(json.dumps(manifest, indent=2), encoding='utf-8')
            temporary.replace(manifest_path)
    return output_path


def draw_contact_sheet_tile_label(
    cv2: object,
    image: object,
    *,
    frame_number: int,
    total_frames: int,
    timestamp_seconds: float,
    sequence_labels: bool,
) -> None:
    font = cv2.FONT_HERSHEY_SIMPLEX
    if not sequence_labels:
        label = f"t={timestamp_seconds:.2f}s"
        cv2.rectangle(image, (0, 0), (150, 34), (0, 0, 0), thickness=-1)
        cv2.putText(
            image,
            label,
            (8, 24),
            font,
            0.65,
            (255, 255, 255),
            2,
            cv2.LINE_AA,
        )
        return

    marker = ""
    if total_frames <= 1 and frame_number == 1:
        marker = " START END"
    elif frame_number == 1:
        marker = " START"
    elif frame_number == total_frames:
        marker = " END"
    sequence_label = f"{frame_number}{marker}"
    timestamp_label = f"t={timestamp_seconds:.2f}s"
    (sequence_width, sequence_height), sequence_baseline = cv2.getTextSize(sequence_label, font, 0.78, 2)
    (time_width, time_height), time_baseline = cv2.getTextSize(timestamp_label, font, 0.48, 1)
    padding = 6
    badge_width = max(sequence_width, time_width) + padding * 2
    badge_height = sequence_height + sequence_baseline + time_height + time_baseline + padding * 3
    image_height, image_width = image.shape[:2]
    badge_width = min(image_width, badge_width)
    badge_height = min(image_height, badge_height)
    cv2.rectangle(image, (0, 0), (badge_width, badge_height), (0, 0, 0), thickness=-1)
    cv2.putText(
        image,
        sequence_label,
        (padding, padding + sequence_height),
        font,
        0.78,
        (255, 255, 255),
        2,
        cv2.LINE_AA,
    )
    cv2.putText(
        image,
        timestamp_label,
        (padding, badge_height - padding - time_baseline),
        font,
        0.48,
        (220, 220, 220),
        1,
        cv2.LINE_AA,
    )


def linspace_times(start_seconds: float, end_seconds: float, count: int) -> list[float]:
    if count <= 1:
        return [start_seconds]
    duration = max(0.0, end_seconds - start_seconds)
    if duration <= 0:
        return [start_seconds] * count
    usable_end = max(start_seconds, end_seconds - min(0.05, duration / 2.0))
    step = (usable_end - start_seconds) / float(count - 1)
    return [start_seconds + step * index for index in range(count)]


class LlamaCppVisionClient:
    def __init__(
        self,
        base_url: str | None,
        model: str,
        *,
        backend: str = "gpu",
        n_predict: int = 512,
        temperature: float = 0.2,
        top_p: float | None = None,
        top_k: int | None = None,
        disable_reasoning: bool = True,
        image_min_tokens: int | None = None,
        image_max_tokens: int | None = None,
        request_timeout_seconds: float = 240.0,
        recovery_callback: Callable[[], None] | None = None,
        max_recovery_retries: int = 1,
    ) -> None:
        self.base_url = base_url.rstrip("/") if base_url is not None else None
        self.model = model
        self.backend = backend
        self.n_predict = max(1, n_predict)
        self.temperature = max(0.0, float(temperature))
        self.top_p = None if top_p is None else max(0.0, min(1.0, float(top_p)))
        self.top_k = None if top_k is None else max(0, int(top_k))
        self.disable_reasoning = disable_reasoning
        self.image_min_tokens = image_min_tokens
        self.image_max_tokens = image_max_tokens
        self.request_timeout_seconds = max(0.0, float(request_timeout_seconds))
        self.recovery_callback = recovery_callback
        self.max_recovery_retries = max(0, int(max_recovery_retries))
        self.client = httpx.Client(timeout=self.request_timeout_seconds or None)
        self._client_generation = 0
        self._recovery_lock = threading.Lock()
        self._request_condition = threading.Condition()
        self._compatibility_events: list[dict[str, object]] = []
        self._active_http_requests = 0
        self._recovery_in_progress = False
        self._closed = False
        self._retired_clients: list[httpx.Client] = []

    def close(self) -> None:
        with self._request_condition:
            self._closed = True
            self._request_condition.notify_all()
        clients = [self.client, *self._retired_clients]
        self._retired_clients = []
        closed_client_ids: set[int] = set()
        for client in clients:
            if id(client) in closed_client_ids:
                continue
            closed_client_ids.add(id(client))
            try:
                client.close()
            except Exception:
                pass

    def compatibility_events_snapshot(self) -> list[dict[str, object]]:
        with self._request_condition:
            return [dict(event) for event in self._compatibility_events]

    def _record_compatibility_event(self, event: dict[str, object]) -> None:
        with self._request_condition:
            self._compatibility_events.append({
                "timestampUtc": datetime.now(timezone.utc).isoformat(),
                **event,
            })
            if len(self._compatibility_events) > 128:
                del self._compatibility_events[:-128]

    def detect_window(
        self,
        *,
        frame_paths: list[Path],
        window: DetectionWindow,
        exercise_name: str | None,
        require_complete_execution: bool = True,
    ) -> WindowDetection:
        prompt = build_window_prompt(
            exercise_name=exercise_name,
            start_seconds=window.start_seconds,
            end_seconds=window.end_seconds,
            require_complete_execution=require_complete_execution,
        )
        try:
            raw = self.caption_images(frame_paths=frame_paths, prompt=prompt)
        except Exception as exc:
            if is_critical_vlm_interaction_error(exc):
                raise
            return build_unusable_window_detection(
                window=window,
                frame_paths=frame_paths,
                reason=f"vlm_exception:{type(exc).__name__}:{exc}",
            )
        try:
            payload = parse_detection_payload(raw, window=window)
        except RuntimeError:
            return build_unusable_window_detection(window=window, frame_paths=frame_paths, reason=raw)
        return WindowDetection(
            window=window,
            movement_present=payload["movement_present"],
            contains_movement_start=payload["contains_movement_start"],
            contains_movement_end=payload["contains_movement_end"],
            movement_start_seconds=payload["movement_start_seconds"],
            movement_end_seconds=payload["movement_end_seconds"],
            confidence=payload["confidence"],
            summary=payload["summary"],
            reason=payload["reason"],
            camera_variation=compute_camera_variation(frame_paths),
            executions=payload["executions"],
            frame_paths=[str(path) for path in frame_paths],
        )

    def caption_images(
        self,
        *,
        frame_paths: list[Path],
        prompt: str,
        max_tokens: int | None = None,
        request_timeout_seconds: float | None = None,
        disable_reasoning: bool | None = None,
        json_response: bool = True,
        response_schema: dict | None = None,
        temperature: float | None = None,
        top_p: float | None = None,
        top_k: int | None = None,
    ) -> str:
        if self.base_url is None:
            raise RuntimeError("llama-cpp vision mode requires a base URL.")
        prompt = with_schema_choice_vocabulary(prompt, response_schema)
        request_timeout = self._resolved_request_timeout(request_timeout_seconds)
        request_deadline = (None if request_timeout is None
                            else time.monotonic() + request_timeout)
        # Single choke point for every shared-server vision request (wave
        # sessions, discovery, contract prefetch): publish this process's
        # in-flight count so any quiescing client drains us before stopping
        # the server. No-op unless this process attached to a shared session
        # dir, and for threads already counted by LazyLlamaCppVisionSession.
        with shared_llama_request_scope(
            timeout_seconds=request_timeout
        ):
            return self._caption_images_via_server(
                frame_paths=source_review_images(frame_paths),
                prompt=prompt,
                max_tokens=max_tokens,
                request_timeout_seconds=request_timeout_seconds,
                disable_reasoning=disable_reasoning,
                json_response=json_response,
                response_schema=response_schema,
                temperature=temperature,
                top_p=top_p,
                top_k=top_k,
                request_deadline=request_deadline,
            )

    def _resolved_request_timeout(self, request_timeout_seconds: float | None) -> float | None:
        if request_timeout_seconds is None:
            return self.request_timeout_seconds or None
        requested_timeout = float(request_timeout_seconds)
        return None if requested_timeout <= 0.0 else max(1.0, requested_timeout)

    def _caption_images_via_server(
        self,
        *,
        frame_paths: list[Path],
        prompt: str,
        max_tokens: int | None = None,
        request_timeout_seconds: float | None = None,
        disable_reasoning: bool | None = None,
        json_response: bool = True,
        response_schema: dict | None = None,
        temperature: float | None = None,
        top_p: float | None = None,
        top_k: int | None = None,
        request_deadline: float | None = None,
    ) -> str:
        content: list[dict[str, object]] = [{"type": "text", "text": prompt}]
        for frame_path in frame_paths:
            encoded = base64.b64encode(frame_path.read_bytes()).decode("ascii")
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{encoded}"},
                }
            )
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": content}],
            "temperature": self.temperature if temperature is None else max(0.0, float(temperature)),
            "max_tokens": self.n_predict if max_tokens is None else max(1, int(max_tokens)),
        }
        if response_schema is not None:
            payload["response_format"] = {"type": "json_schema", "json_schema": {
                "name": "source_evidence", "strict": True, "schema": response_schema}}
        elif json_response:
            payload["response_format"] = {"type": "json_object"}
        effective_top_p = self.top_p if top_p is None else max(0.0, min(1.0, float(top_p)))
        effective_top_k = self.top_k if top_k is None else max(0, int(top_k))
        if effective_top_p is not None:
            payload["top_p"] = effective_top_p
        if effective_top_k is not None:
            payload["top_k"] = effective_top_k
        use_disable_reasoning = self.disable_reasoning if disable_reasoning is None else disable_reasoning
        if use_disable_reasoning:
            # Qwen's no-thinking template still emits an empty <think> prefix.
            # llama.cpp's `none` parser leaves that token in the generated stream,
            # where it conflicts with JSON grammar. `deepseek` extracts the empty
            # reasoning channel while enable_thinking=False keeps reasoning off.
            structured_output = response_schema is not None or json_response
            payload["reasoning_format"] = "deepseek" if structured_output else "none"
            payload["chat_template_kwargs"] = {"enable_thinking": False}
        else:
            payload["reasoning_format"] = "deepseek"
            payload["chat_template_kwargs"] = {"enable_thinking": True}
        if self.base_url is None:
            raise RuntimeError("llama-cpp server mode requires base URL.")
        image_count = len(frame_paths)
        image_bytes = sum(frame_path.stat().st_size for frame_path in frame_paths if frame_path.exists())
        request_timeout = self._resolved_request_timeout(request_timeout_seconds)
        if request_deadline is None and request_timeout is not None:
            request_deadline = time.monotonic() + request_timeout
        request_kwargs: dict[str, object] = {"json": payload, "timeout": request_timeout}
        interaction = "llama-cpp vision chat completion"
        last_error: CriticalVlmInteractionError | None = None
        recovery_events: list[dict[str, object]] = []
        reasoning_parser_retry_used = False
        for attempt_index in range(self.max_recovery_retries + 1):
            attempt_started = time.monotonic()
            attempt_client_generation = self._client_generation
            try:
                if request_deadline is not None:
                    remaining = request_deadline - time.monotonic()
                    if remaining <= 0:
                        raise httpx.TimeoutException("VLM request budget exhausted before retry")
                    request_kwargs["timeout"] = remaining
                response = self._post_chat_completion(**request_kwargs)
                error_body = response.text.casefold() if response.status_code in {400, 422} else ""
                unsupported_format_fields = [
                    field for field in ("response_format", "reasoning_format")
                    if field in payload and field in error_body
                    and any(marker in error_body for marker in (
                        "unsupported", "not supported", "unknown", "unrecognized", "unexpected"))
                ]
                compatibility_fallback_fields = unsupported_format_fields
                if "unexpected empty grammar stack after accepting piece: <think>" in error_body:
                    # Some llama.cpp chat templates force an empty <think> prefix
                    # into the generated stream. With reasoning parsing disabled,
                    # that token is outside the JSON grammar before structured
                    # output begins. Keep thinking disabled and preserve the exact
                    # response format, changing only the parser that extracts the
                    # (empty) reasoning channel.
                    can_retry_reasoning_parser = (
                        not reasoning_parser_retry_used
                        and payload.get("reasoning_format") == "none"
                        and payload.get("chat_template_kwargs") == {"enable_thinking": False}
                    )
                    if can_retry_reasoning_parser:
                        reasoning_parser_retry_used = True
                        fallback_payload = dict(payload)
                        fallback_payload["reasoning_format"] = "deepseek"
                        compatibility_event = {
                            "event": "reasoning_parser_compatibility_retry",
                            "fromReasoningFormat": "none",
                            "toReasoningFormat": "deepseek",
                            "thinkingEnabled": False,
                            "responseFormatPreserved": fallback_payload.get("response_format") == payload.get("response_format"),
                            "explicitResponseSchema": response_schema is not None,
                            "responseStatusCode": response.status_code,
                        }
                        self._record_compatibility_event(compatibility_event)
                        recovery_events.append(dict(compatibility_event))
                        remaining = (None if request_deadline is None
                                     else request_deadline - time.monotonic())
                        if remaining is not None and remaining <= 0:
                            raise httpx.TimeoutException(
                                "VLM request budget exhausted before reasoning-parser compatibility retry"
                            )
                        response = self._post_chat_completion(
                            json=fallback_payload,
                            timeout=remaining,
                        )
                        error_body = response.text.casefold() if response.status_code in {400, 422} else ""
                        # This retry is intentionally one-shot. Do not fall through
                        # to the older format-removal path for the same failure.
                        compatibility_fallback_fields = []
                if compatibility_fallback_fields and response_schema is not None:
                    # Explicit source-evidence schemas carry exact, code-owned
                    # choices. If a server rejects that schema, fail closed; a
                    # free-form response cannot be treated as an equivalent.
                    compatibility_fallback_fields = []
                if compatibility_fallback_fields:
                    # Compatibility fallback must not turn thinking back on or
                    # repeat context-limit/server failures with altered semantics.
                    fallback_payload = dict(payload)
                    for field in compatibility_fallback_fields:
                        fallback_payload.pop(field)
                    remaining = (None if request_deadline is None
                                 else request_deadline - time.monotonic())
                    if remaining is not None and remaining <= 0:
                        raise httpx.TimeoutException("VLM request budget exhausted before compatibility fallback")
                    fallback_request_kwargs: dict[str, object] = {"json": fallback_payload, "timeout": remaining}
                    response = self._post_chat_completion(**fallback_request_kwargs)
                    compatibility_event = {
                        "event": "legacy_format_compatibility_retry",
                        "removedFields": list(compatibility_fallback_fields),
                        "explicitResponseSchema": False,
                        "responseStatusCode": response.status_code,
                    }
                    self._record_compatibility_event(compatibility_event)
                    recovery_events.append(dict(compatibility_event))
                if response.status_code >= 400:
                    body = response.text.strip()
                    if len(body) > 1200:
                        body = body[:1200] + "...[truncated]"
                    raise critical_vlm_http_status_error(
                        interaction=interaction,
                        status_code=response.status_code,
                        body=body,
                        image_count=image_count,
                        image_bytes=image_bytes,
                        prompt_chars=len(prompt),
                    )
                data = response.json()
                return strip_empty_llama_cpp_thought_prefix(data["choices"][0]["message"]["content"])
            except Exception as exc:
                if self._closed:
                    raise RuntimeError("VLM client was closed; request cancelled.") from exc
                critical = wrap_vlm_infrastructure_error(
                    exc,
                    interaction=interaction,
                    timeout_seconds=request_timeout,
                )
                if critical is None:
                    raise
                critical.add_details(
                    baseUrl=self.base_url,
                    model=self.model,
                    backend=self.backend,
                    attemptIndex=attempt_index,
                    maxRecoveryRetries=self.max_recovery_retries,
                    requestTimeoutSeconds=request_timeout,
                    elapsedSeconds=round(time.monotonic() - attempt_started, 3),
                    imageCount=image_count,
                    imageBytes=image_bytes,
                    promptChars=len(prompt),
                    maxTokens=payload.get("max_tokens"),
                    jsonResponse=json_response,
                    disableReasoning=use_disable_reasoning,
                    topP=effective_top_p,
                    topK=effective_top_k,
                    temperature=payload.get("temperature"),
                    endpoint=f"{self.base_url}/v1/chat/completions",
                    requestStartedAt=datetime.now(timezone.utc).isoformat(),
                    imageStats=self._image_debug_stats(frame_paths),
                    serverSnapshotAtFailure=self._server_debug_snapshot(),
                    recoveryEvents=list(recovery_events),
                )
                last_error = critical
                budget_exhausted = (request_deadline is not None
                                    and time.monotonic() >= request_deadline)
                critical.add_details(requestBudgetExhausted=budget_exhausted)
                if budget_exhausted or not critical.recoverable or attempt_index >= self.max_recovery_retries:
                    if critical is exc:
                        raise
                    raise critical from exc
                if critical.cause_type == "HTTP503" and "loading model" in str(critical.details.get("body", "")).lower():
                    self._wait_for_chat_ready_after_recovery(critical, request_deadline=request_deadline)
                    recovery_events.append({"completed": True, "waitedForModelLoad": True})
                    continue
                recovery_events.append(
                    self._recover_after_vlm_failure(
                        critical,
                        failed_client_generation=attempt_client_generation,
                    )
                )
        if last_error is not None:
            raise last_error
        raise RuntimeError("llama-cpp vision request failed without a response.")

    def _post_chat_completion(self, **kwargs):
        if self.backend != "cpu":
            timeout = kwargs.get("timeout")
            if timeout is None:
                timeout = self.request_timeout_seconds or 120.0
                kwargs["timeout"] = timeout
            deadline = None if timeout is None else time.perf_counter() + float(timeout)
            try:
                waited = wait_for_gpu_cooling(
                    "llama_cpp_request", deadline=deadline, cancelled=lambda: self._closed,
                )
            except (TimeoutError, RuntimeError) as exc:
                # Restarting the model cannot fix a cooling failure.
                raise CriticalVlmInteractionError(
                    str(exc), interaction="GPU cooling admission", cause_type="GpuCooling",
                ) from exc
            if timeout is not None:
                kwargs["timeout"] = max(0.001, float(timeout) - waited)
        with self._request_condition:
            while self._recovery_in_progress and not self._closed:
                self._request_condition.wait()
            if self._closed:
                raise RuntimeError("VLM client was closed; request cancelled.")
            self._active_http_requests += 1
            client = self.client
        try:
            return client.post(f"{self.base_url}/v1/chat/completions", **kwargs)
        finally:
            with self._request_condition:
                self._active_http_requests -= 1
                self._request_condition.notify_all()

    def _recover_after_vlm_failure(self, error: CriticalVlmInteractionError, *, failed_client_generation: int) -> dict[str, object]:
        # Do not restart an owned server underneath peer requests. Deferring
        # recovery still leaves the caller's existing retry budget bounded.
        with self._request_condition:
            while self._recovery_in_progress and not self._closed:
                self._request_condition.wait()
            if self._closed:
                return {"completed": False, "cancelled": True}
            if self._active_http_requests:
                return {"completed": False, "deferredForActiveRequests": self._active_http_requests}
            self._recovery_in_progress = True
        try:
            return self._recover_after_vlm_failure_when_idle(error, failed_client_generation=failed_client_generation)
        finally:
            with self._request_condition:
                self._recovery_in_progress = False
                self._request_condition.notify_all()

    def _recover_after_vlm_failure_when_idle(
        self,
        error: CriticalVlmInteractionError,
        *,
        failed_client_generation: int,
    ) -> dict[str, object]:
        started = time.monotonic()
        event: dict[str, object] = {
            "startedAt": datetime.now(timezone.utc).isoformat(),
            "trigger": error.cause_type or type(error).__name__,
            "failedClientGeneration": failed_client_generation,
            "serverSnapshotBeforeRecovery": self._server_debug_snapshot(),
        }
        with self._recovery_lock:
            if failed_client_generation != self._client_generation:
                event.update(
                    {
                        "completed": True,
                        "reusedConcurrentRecovery": True,
                        "activeClientGeneration": self._client_generation,
                        "elapsedSeconds": round(time.monotonic() - started, 3),
                    }
                )
            else:
                previous_client = self.client
                replacement_client = httpx.Client(timeout=self.request_timeout_seconds or None)
                try:
                    if self.recovery_callback is not None:
                        self.recovery_callback()
                    self.client = replacement_client
                    self._wait_for_chat_ready_after_recovery(error)
                except Exception as exc:
                    replacement_client.close()
                    self.client = previous_client
                    if isinstance(exc, CriticalVlmInteractionError):
                        raise
                    raise CriticalVlmInteractionError(
                        f"VLM self-recovery callback failed after {error.interaction}: {type(exc).__name__}: {exc}",
                        interaction=error.interaction,
                        recoverable=False,
                        timeout_seconds=error.timeout_seconds,
                        cause_type=type(exc).__name__,
                        details={
                            **error.details,
                            **event,
                            "recoveryCallbackError": str(exc),
                            "recoveryElapsedSeconds": round(time.monotonic() - started, 3),
                        },
                    ) from exc
                self._retired_clients.append(previous_client)
                self._client_generation += 1
                event.update(
                    {
                        "completed": True,
                        "reusedConcurrentRecovery": False,
                        "activeClientGeneration": self._client_generation,
                        "elapsedSeconds": round(time.monotonic() - started, 3),
                        "serverSnapshotAfterRecovery": self._server_debug_snapshot(),
                    }
                )
        existing_events = error.details.get("recoveryEvents")
        recovery_events = existing_events if isinstance(existing_events, list) else []
        error.add_details(recoveryEvents=[*recovery_events, event])
        return event

    def _wait_for_chat_ready_after_recovery(self, error: CriticalVlmInteractionError, *, request_deadline: float | None = None) -> None:
        if self.base_url is None:
            return
        deadline = time.monotonic() + min(60.0, max(10.0, self.request_timeout_seconds / 2.0))
        if request_deadline is not None:
            deadline = min(deadline, request_deadline)
        last_error: str | None = None
        while time.monotonic() < deadline:
            try:
                models = self.client.get(f"{self.base_url}/health", timeout=min(5.0, max(0.001, deadline - time.monotonic())))
                if models.status_code == 200:
                    # Inference probes queue behind real work and can timeout
                    # on a healthy busy server. Readiness needs no generation.
                    return
                else:
                    last_error = f"health_status={models.status_code}"
            except Exception as exc:
                last_error = f"{type(exc).__name__}: {exc}"
            time.sleep(1.0)
        raise CriticalVlmInteractionError(
            f"VLM self-recovery failed after {error.interaction}: {last_error or error}",
            interaction=error.interaction,
            recoverable=False,
            timeout_seconds=error.timeout_seconds,
            cause_type=error.cause_type,
            details={
                **error.details,
                "recoveryReadinessError": last_error,
                "serverSnapshotAfterFailedRecovery": self._server_debug_snapshot(),
            },
        ) from error

    def _server_debug_snapshot(self) -> dict[str, object]:
        if self.base_url is None:
            return {"baseUrl": None}
        snapshot: dict[str, object] = {
            "baseUrl": self.base_url,
            "capturedAt": datetime.now(timezone.utc).isoformat(),
        }
        for name, path in (
            ("models", "/v1/models"),
            ("props", "/props"),
            ("slots", "/slots"),
        ):
            url = f"{self.base_url}{path}"
            started = time.monotonic()
            try:
                response = httpx.get(url, timeout=3.0)
                text = response.text.strip()
                if len(text) > 2000:
                    text = text[:2000] + "...[truncated]"
                endpoint_payload: dict[str, object] = {
                    "statusCode": response.status_code,
                    "elapsedSeconds": round(time.monotonic() - started, 3),
                }
                try:
                    endpoint_payload["json"] = response.json()
                except Exception:
                    endpoint_payload["text"] = text
                snapshot[name] = endpoint_payload
            except Exception as exc:
                snapshot[name] = {
                    "errorType": type(exc).__name__,
                    "error": str(exc),
                    "elapsedSeconds": round(time.monotonic() - started, 3),
                }
        return snapshot

    def _image_debug_stats(self, frame_paths: list[Path]) -> list[dict[str, object]]:
        stats: list[dict[str, object]] = []
        for frame_path in frame_paths:
            entry: dict[str, object] = {"path": str(frame_path)}
            try:
                stat = frame_path.stat()
                entry.update({"exists": True, "bytes": stat.st_size})
            except FileNotFoundError:
                entry["exists"] = False
            except Exception as exc:
                entry.update({"exists": None, "errorType": type(exc).__name__, "error": str(exc)})
            stats.append(entry)
        return stats


class VisionClient:
    def detect_window(
        self,
        *,
        frame_paths: list[Path],
        window: DetectionWindow,
        exercise_name: str | None,
        require_complete_execution: bool = True,
    ) -> WindowDetection:
        raise NotImplementedError


def build_window_prompt(
    *,
    exercise_name: str | None,
    start_seconds: float,
    end_seconds: float,
    require_complete_execution: bool = True,
) -> str:
    exercise_clause = (
        f"Optional movement label: {exercise_name}.\n"
        if exercise_name and exercise_name.strip()
        else ""
    )
    exercise_value = exercise_name.strip() if exercise_name and exercise_name.strip() else "unknown"
    movement_presence_rule = (
        "- movement_present is true only when the full execution is visibly complete in this window.\n"
        "- If there are only setup, recovery, or fragmentary frames, movement_present is false.\n"
        if require_complete_execution
        else "- movement_present is true when this shorter refinement window contains active target-exercise movement, even if it is only part of the execution.\n"
        "- If there is only setup, idle, recovery, or a static hold with no active target movement, movement_present is false.\n"
    )
    timing_hint_rule = (
        "- movement_start_seconds and movement_end_seconds are coarse timing hints only (window-local seconds).\n"
        if require_complete_execution
        else "- movement_start_seconds and movement_end_seconds should bracket the active movement visible inside this shorter window, in window-local seconds.\n"
    )
    return (
        "You are classifying a short chunk from an exercise video.\n"
        f"Goal: decide whether this window contains {'at least one complete target movement execution' if require_complete_execution else 'active target movement'}.\n"
        f"Window time range in source video: {start_seconds:.2f}s to {end_seconds:.2f}s.\n"
        f"{exercise_clause}"
        "Primary task:\n"
        f"- Prefer classification. Decide if this is {'a full execution' if require_complete_execution else 'active target movement'}, not an exact frame boundary task.\n"
        "- The system will use the entire source chunk as the selected segment if this candidate wins. Score whether the whole chunk is a good clean source segment; do not reward a chunk only because a small sub-part is good.\n"
        f"{movement_presence_rule}"
        "- movement_present is also false when the camera moves, pans, zooms, reframes, or cuts during the movement.\n"
        "- movement_present is false when the athlete or implement leaves the frame during the movement.\n"
        "- movement_present is false when more than one person is close enough to confuse tracking.\n"
        "- movement_present is false when obstacles, spotters, equipment, text overlays, or other bodies obstruct key joints or the implement path.\n"
        "- movement_present is false when the movement is intentionally slowed down for teaching, broken into steps, paused between phases, or demonstrated as separate positions instead of normal-speed continuous execution.\n"
        "- movement_present is false when the visible action is a different movement, stretch, hold, setup transition, or unrelated exercise instead of the requested target exercise.\n"
        "- movement_present is false for title cards, disclaimers, intro/outro graphics, instruction-only screens, thumbnails, preview panels, or a person shown inside a TV/computer/phone screen rather than as the actual full-frame demonstration.\n"
        "Definitions:\n"
        "- setup: getting ready, walking, positioning, bracing, or idle before the movement.\n"
        "- movement: actively performing the target exercise movement at normal demonstration or training speed.\n"
        "- finish: the execution reaches a stable end position.\n"
        "- recovery: after the execution, lowering, walking away, resetting, or idle.\n"
        "- idle: no meaningful exercise action.\n"
        "- unclear: not enough visual evidence.\n"
        "Rules:\n"
        "- Use only the visible frames.\n"
        f"{CONTACT_SHEET_READING_INSTRUCTIONS}"
        "- Ignore instructional text, logos, title cards, and still demonstration poses unless movement is visible.\n"
        "- Accept only a fixed-camera, single-subject, unobstructed, fully-in-frame movement as usable.\n"
        "- The usable athlete must be the actual person in the video scene, not an embedded picture/video on a monitor, phone, TV, poster, or thumbnail.\n"
        "- Accept only complete executions done at normal speed. Reject deliberate slow-motion, teaching-speed breakdowns, position-by-position demos, pauses inserted to explain form, or clips where the movement is split into isolated steps.\n"
        f"- The target exercise is {exercise_value}. Score target_exercise_match as 1.0 only when the visible movement clearly matches this exact exercise. Use 0.0 for a different exercise, static hold, reaching variation, stretch, transition, or unrelated movement.\n"
        "- A candidate is complete only if it shows one whole exercise repetition/cycle: the start posture, the full action path, and the end posture or return/control phase.\n"
        "- For cyclical or mobility exercises, complete means the visible segment includes both meaningful endpoint postures plus the transition between them, not just the transition or one endpoint.\n"
        "- For strength exercises, complete means the visible segment includes the setup/start position, the main effort path, and the finish or controlled return.\n"
        "- Do not infer missing start/end postures from context outside this window. If the first or last required posture is outside the window, this is partial.\n"
        "- Mark partial_movement true when the candidate is too short and only shows part of the full movement, even if that part is clear and high quality.\n"
        "- full_movement_coverage estimates how much of one full target exercise cycle is visible inside the candidate: 1.0 means the complete cycle, 0.5 means roughly half.\n"
        "- quality is the overall usefulness of this candidate for trimming one clean exercise segment. Give high quality only when the candidate contains the whole target movement at normal speed with little extra before/after. Give low quality to a short partial movement, even if the visible phase is clear.\n"
        "- loop_quality estimates how well this candidate can be looped: high when there is a complete movement and the suggested loop start/end poses are visually similar enough for a usable loop. It does not need to be perfect.\n"
        "- suggested_loop_start_seconds and suggested_loop_end_seconds are source-video timestamp hints for the best usable loop inside this candidate. They may be approximate.\n"
        "- Prefer a slightly longer complete movement over a shorter partial movement. Do not mark a partial transition as a complete execution.\n"
        "- Output valid JSON only. No prose outside JSON.\n"
        f"{timing_hint_rule}"
        "- Use hints only to mark likely movement boundaries; do not be precise.\n"
        "- execution candidates, if provided, are optional and are hints, not hard boundaries.\n"
        "- quality and confidence must be between 0 and 1.\n"
        "Return this JSON schema exactly:\n"
        "{"
        f'"exercise": "{exercise_value}", '
        '"phase": "setup|movement|finish|recovery|idle|unclear", '
        '"movement_present": true, '
        '"contains_movement_start": true, '
        '"contains_movement_end": true, '
        '"movement_start_seconds": number|null, '
        '"movement_end_seconds": number|null, '
        '"confidence": 0.0, '
        '"reason": "short visual reason", '
        '"summary": "short summary", '
        '"executions": ['
        "{"
        '"start_seconds": 0.0, '
        '"end_seconds": 0.0, '
        '"complete": true, '
        '"single_execution": true, '
        '"normal_speed": true, '
        '"not_broken_into_steps": true, '
        '"fixed_camera": true, '
        '"single_person": true, '
        '"fully_in_frame": true, '
        '"unobstructed": true, '
        '"extra_motion_before": false, '
        '"extra_motion_after": false, '
        '"partial_movement": false, '
        '"full_movement_coverage": 1.0, '
        '"start_posture_visible": true, '
        '"full_action_path_visible": true, '
        '"end_posture_visible": true, '
        '"target_exercise_match": 1.0, '
        '"wrong_exercise_or_unrelated_movement": false, '
        '"loop_quality": 0.0, '
        '"suggested_loop_start_seconds": number|null, '
        '"suggested_loop_end_seconds": number|null, '
        '"actual_demonstration": true, '
        '"title_or_instruction_screen": false, '
        '"screen_with_embedded_video": false, '
        '"contains_multiple_executions": false, '
        '"contains_idle_or_reset": false, '
        '"quality": 0.0, '
        '"confidence": 0.0, '
        '"start_reason": "short visual reason", '
        '"end_reason": "short visual reason"'
        "}]"
        "}\n"
    )


def parse_detection_payload(raw: str, *, window: DetectionWindow) -> dict[str, object]:
    payload = extract_json_object(raw)
    # A broken structured answer cannot supply the legacy fallback's safety evidence.
    if payload is None and re.search(r'"executions"\s*:', raw, flags=re.IGNORECASE):
        raise RuntimeError("Segment detector returned truncated execution JSON.")
    if payload is None:
        payload = extract_detection_payload_loose(raw)
    if payload is None:
        raise RuntimeError(f"Segment detector returned invalid JSON: {raw[:300]!r}")
    payload = canonicalize_detection_payload(payload)
    has_executions_field = "executions" in payload
    movement_present = bool(payload.get("movement_present", False))
    movement_start_seconds = normalize_window_relative_seconds(payload.get("movement_start_seconds"), window=window)
    movement_end_seconds = normalize_window_relative_seconds(payload.get("movement_end_seconds"), window=window)
    confidence = normalize_confidence(payload.get("confidence", 0.0))
    summary = str(payload.get("summary", "")).strip()
    reason = str(payload.get("reason", "")).strip()
    raw_executions = payload.get("executions")
    model_executions = parse_execution_payloads(raw_executions, window=window)
    if not model_executions and movement_present and not has_executions_field:
        model_executions = (
            CandidateExecution(
                start_seconds=(
                    window.start_seconds
                    if movement_start_seconds is None
                    else window.start_seconds + movement_start_seconds
                ),
                end_seconds=(
                    window.end_seconds
                    if movement_end_seconds is None
                    else window.start_seconds + movement_end_seconds
                ),
                complete=movement_start_seconds is not None and movement_end_seconds is not None,
                single_execution=movement_start_seconds is not None and movement_end_seconds is not None,
                normal_speed=True,
                not_broken_into_steps=True,
                fixed_camera=True,
                single_person=True,
                fully_in_frame=True,
                unobstructed=True,
                extra_motion_before=False,
                extra_motion_after=False,
                partial_movement=False,
                full_movement_coverage=1.0,
                start_posture_visible=True,
                full_action_path_visible=True,
                end_posture_visible=True,
                target_exercise_match=1.0,
                wrong_exercise_or_unrelated_movement=False,
                loop_quality=0.0,
                suggested_loop_start_seconds=None,
                suggested_loop_end_seconds=None,
                actual_demonstration=True,
                title_or_instruction_screen=False,
                screen_with_embedded_video=False,
                contains_multiple_executions=False,
                contains_idle_or_reset=False,
                confidence=confidence,
                quality=0.0,
                reason=reason,
                source_window_index=window.index,
                is_model_candidate=False,
            ),
        )
    return {
        "movement_present": movement_present,
        "contains_movement_start": bool(payload.get("contains_movement_start", movement_start_seconds is not None)),
        "contains_movement_end": bool(payload.get("contains_movement_end", movement_end_seconds is not None)),
        "movement_start_seconds": movement_start_seconds if movement_present else None,
        "movement_end_seconds": movement_end_seconds if movement_present else None,
        "confidence": confidence,
        "summary": summary,
        "reason": reason,
        "executions": model_executions,
    }


def build_unusable_window_detection(
    *,
    window: DetectionWindow,
    frame_paths: list[Path],
    reason: str,
) -> WindowDetection:
    return WindowDetection(
        window=window,
        movement_present=False,
        contains_movement_start=False,
        contains_movement_end=False,
        movement_start_seconds=None,
        movement_end_seconds=None,
        confidence=0.0,
        summary="Model response could not be parsed.",
        reason=reason[:300],
        camera_variation=compute_camera_variation(frame_paths),
        executions=(),
        frame_paths=[str(path) for path in frame_paths],
    )


def canonicalize_detection_payload(payload: dict[str, object]) -> dict[str, object]:
    aliases = {
        "movementstartseconds": "movement_start_seconds",
        "movementendseconds": "movement_end_seconds",
        "containsmovementstart": "contains_movement_start",
        "containsmovementend": "contains_movement_end",
    }
    canonical = dict(payload)
    for key, value in list(payload.items()):
        normalized_key = re.sub(r"[^a-z0-9]+", "", key.lower())
        target_key = aliases.get(normalized_key)
        if target_key:
            canonical[target_key] = value
    return canonical


def canonicalize_execution_payload(payload: dict[str, object]) -> dict[str, object]:
    aliases = {
        "startseconds": "start_seconds",
        "endseconds": "end_seconds",
        "containsmultipleexecutions": "contains_multiple_executions",
        "containsidleorreset": "contains_idle_or_reset",
        "singleexecution": "single_execution",
        "normalspeed": "normal_speed",
        "notbrokenintosteps": "not_broken_into_steps",
        "fixedcamera": "fixed_camera",
        "singleperson": "single_person",
        "fullyinframe": "fully_in_frame",
        "unobstructed": "unobstructed",
        "extramotionbefore": "extra_motion_before",
        "extramotionafter": "extra_motion_after",
        "partialmovement": "partial_movement",
        "fullmovementcoverage": "full_movement_coverage",
        "startposturevisible": "start_posture_visible",
        "fullactionpathvisible": "full_action_path_visible",
        "endposturevisible": "end_posture_visible",
        "targetexercisematch": "target_exercise_match",
        "wrongexerciseorunrelatedmovement": "wrong_exercise_or_unrelated_movement",
        "loopquality": "loop_quality",
        "suggestedloopstartseconds": "suggested_loop_start_seconds",
        "suggestedloopendseconds": "suggested_loop_end_seconds",
        "suggestedloopstarttimesec": "suggested_loop_start_seconds",
        "suggestedloopendtimesec": "suggested_loop_end_seconds",
        "actualdemonstration": "actual_demonstration",
        "titleorinstructionscreen": "title_or_instruction_screen",
        "screenwithembeddedvideo": "screen_with_embedded_video",
    }
    canonical = dict(payload)
    for key, value in list(payload.items()):
        normalized_key = re.sub(r"[^a-z0-9]+", "", str(key).lower())
        target_key = aliases.get(normalized_key)
        if target_key:
            canonical[target_key] = value
    return canonical


def normalize_execution_timestamp(value: object, *, window: DetectionWindow) -> float | None:
    try:
        raw_seconds = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(raw_seconds) or raw_seconds < 0.0:
        return None
    seconds = normalize_optional_seconds(value)
    if seconds is None:
        return None
    window_duration = max(0.0, window.end_seconds - window.start_seconds)
    if window.start_seconds - 1e-6 <= seconds <= window.end_seconds + 1e-6:
        if seconds <= window_duration + 1e-6:
            return min(window.end_seconds, window.start_seconds + seconds)
        return min(window.end_seconds, max(window.start_seconds, seconds))
    if 0.0 <= seconds <= window_duration:
        return window.start_seconds + seconds

    # Window and image labels use two decimal places; code retains exact bounds.
    # Snap only an out-of-range hint equal to a displayed boundary.
    for displayed, exact in (
        (round(window.start_seconds, 2), window.start_seconds),
        (round(window.end_seconds, 2), window.end_seconds),
        (round(window_duration, 2), window.end_seconds),
    ):
        if seconds == displayed:
            return exact
    return None


def parse_execution_payloads(
    payload: object,
    *,
    window: DetectionWindow,
) -> tuple[CandidateExecution, ...]:
    if not isinstance(payload, list):
        return ()
    parsed: list[CandidateExecution] = []
    for raw_item in payload:
        if not isinstance(raw_item, dict):
            continue
        item = canonicalize_execution_payload(raw_item)
        start_seconds = normalize_execution_timestamp(item.get("start_seconds"), window=window)
        end_seconds = normalize_execution_timestamp(item.get("end_seconds"), window=window)
        if start_seconds is None or end_seconds is None:
            continue
        if end_seconds <= start_seconds:
            continue
        parsed.append(
            CandidateExecution(
                start_seconds=start_seconds,
                end_seconds=end_seconds,
                complete=bool(item.get("complete", False)),
                single_execution=bool(item.get("single_execution", False)),
                normal_speed=bool(item.get("normal_speed", False)),
                not_broken_into_steps=bool(item.get("not_broken_into_steps", False)),
                fixed_camera=bool(item.get("fixed_camera", False)),
                single_person=bool(item.get("single_person", False)),
                fully_in_frame=bool(item.get("fully_in_frame", False)),
                unobstructed=bool(item.get("unobstructed", False)),
                extra_motion_before=bool(item.get("extra_motion_before", False)),
                extra_motion_after=bool(item.get("extra_motion_after", False)),
                partial_movement=bool(item.get("partial_movement", False)),
                full_movement_coverage=normalize_confidence(item.get("full_movement_coverage", 0.0)),
                start_posture_visible=bool(item.get("start_posture_visible", False)),
                full_action_path_visible=bool(item.get("full_action_path_visible", False)),
                end_posture_visible=bool(item.get("end_posture_visible", False)),
                target_exercise_match=normalize_confidence(item.get("target_exercise_match", 0.0)),
                wrong_exercise_or_unrelated_movement=bool(
                    item.get("wrong_exercise_or_unrelated_movement", False)
                ),
                loop_quality=normalize_confidence(item.get("loop_quality", 0.0)),
                suggested_loop_start_seconds=normalize_execution_timestamp(
                    item.get("suggested_loop_start_seconds"),
                    window=window,
                ),
                suggested_loop_end_seconds=normalize_execution_timestamp(
                    item.get("suggested_loop_end_seconds"),
                    window=window,
                ),
                actual_demonstration=bool(item.get("actual_demonstration", False)),
                title_or_instruction_screen=bool(item.get("title_or_instruction_screen", False)),
                screen_with_embedded_video=bool(item.get("screen_with_embedded_video", False)),
                contains_multiple_executions=bool(item.get("contains_multiple_executions", False)),
                contains_idle_or_reset=bool(item.get("contains_idle_or_reset", False)),
                confidence=normalize_confidence(item.get("confidence", None)),
                quality=normalize_confidence(item.get("quality", 0.0)),
                reason=str(item.get("reason", "")).strip(),
                source_window_index=int(item.get("source_window_index", window.index)),
                is_model_candidate=True,
            )
        )
    return tuple(parsed)


def extract_json_object(raw: str) -> dict | None:
    text = normalize_json_like_model_output(raw)
    if not text:
        return None
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        try:
            parsed = json.loads(normalize_json_like_model_output(text[start : end + 1]))
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            return None
    return None


def normalize_json_like_model_output(raw: str) -> str:
    text = raw.strip()
    text = strip_empty_llama_cpp_thought_prefix(text)
    fence_match = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, flags=re.IGNORECASE | re.DOTALL)
    if fence_match:
        text = fence_match.group(1).strip()
    return re.sub(r",(\s*[}\]])", r"\1", text)


def strip_empty_llama_cpp_thought_prefix(raw: str) -> str:
    text = raw.strip()
    return re.sub(r"^(?:<\|channel>thought\s*<channel\|>\s*)+", "", text)


def extract_detection_payload_loose(raw: str) -> dict[str, object] | None:
    text = raw.strip()
    if not text:
        return None

    def extract_bool(keys: tuple[str, ...]) -> bool | None:
        for key in keys:
            match = re.search(rf'"{key}"\s*:\s*(true|false)', text, flags=re.IGNORECASE)
            if match:
                return match.group(1).lower() == "true"
        return None

    def extract_number_or_null(keys: tuple[str, ...]) -> float | None | object:
        for key in keys:
            match = re.search(rf'"{key}"\s*:\s*(null|-?\d+(?:\.\d+)*)', text, flags=re.IGNORECASE)
            if not match:
                continue
            value = match.group(1).lower()
            if value == "null":
                return None
            if value.count(".") > 1:
                head, *tail = value.split(".")
                value = f"{head}.{''.join(tail)}"
            return float(value)
        return ...

    def extract_string(key: str) -> str | None:
        match = re.search(rf'"{key}"\s*:\s*"([^"]*)"', text, flags=re.IGNORECASE | re.DOTALL)
        if match:
            return match.group(1).strip()
        return None

    movement_present = extract_bool(("movement_present",))
    contains_start = extract_bool(("contains_movement_start", "contains_movementstart"))
    contains_end = extract_bool(("contains_movement_end", "contains_movementend"))
    confidence = extract_number_or_null(("confidence",))
    if (
        movement_present is None
        or confidence is ...
    ):
        return None

    summary = extract_string("summary") or ""
    reason = extract_string("reason") or summary

    start_seconds = extract_number_or_null(("movement_start_seconds", "movement_startseconds"))
    end_seconds = extract_number_or_null(("movement_end_seconds", "movement_endseconds"))

    return {
        "movement_present": movement_present,
        "contains_movement_start": contains_start if contains_start is not None else False,
        "contains_movement_end": contains_end if contains_end is not None else False,
        "movement_start_seconds": start_seconds if movement_present and start_seconds is not ... else None,
        "movement_end_seconds": end_seconds if movement_present and end_seconds is not ... else None,
        "confidence": confidence,
        "summary": summary,
        "reason": reason,
    }


def normalize_optional_seconds(value: object) -> float | None:
    if value is None:
        return None
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None
    if seconds < 0:
        return 0.0
    return seconds


def normalize_window_relative_seconds(value: object, *, window: DetectionWindow) -> float | None:
    seconds = normalize_optional_seconds(value)
    if seconds is None:
        return None
    window_duration = max(0.0, window.end_seconds - window.start_seconds)
    if seconds <= window_duration + 1e-6:
        return min(seconds, window_duration)

    # Some model outputs use global source-video timestamps instead of window-relative ones.
    # If the value sits inside the global window bounds, convert it back to a relative offset.
    if window.start_seconds - 1e-6 <= seconds <= window.end_seconds + 1e-6:
        return min(max(0.0, seconds - window.start_seconds), window_duration)

    return window_duration


def normalize_confidence(value: object) -> float:
    try:
        score = float(value)
    except (TypeError, ValueError):
        score = 0.0
    return max(0.0, min(1.0, score))


def _effective_min_segment_seconds(value: float | None) -> float:
    return 2.0 if value is None else max(0.0, float(value))


def choose_detected_span(
    *,
    detections: list[WindowDetection],
    confidence_threshold: float,
    merge_gap_seconds: float,
    min_segment_seconds: float | None = None,
    max_segment_seconds: float = 20.0,
    settings: DetectionSettings | None = None,
) -> DetectedSpan | None:
    explicit_minimum = min_segment_seconds is not None
    search_minimum = _effective_min_segment_seconds(min_segment_seconds)
    model_minimum = search_minimum if explicit_minimum else 0.0
    min_segment_seconds = search_minimum
    max_segment_seconds = max(model_minimum, max_segment_seconds)
    positive_indices = [
        index
        for index, item in enumerate(detections)
        if item.movement_present and item.confidence >= confidence_threshold
    ]
    if not positive_indices:
        return None

    model_candidates = _collect_model_execution_candidates(
        detections=detections,
        confidence_threshold=confidence_threshold,
        min_segment_seconds=model_minimum,
        max_segment_seconds=max_segment_seconds,
        settings=settings,
    )
    if model_candidates:
        return _select_best_model_execution_span(model_candidates)

    interval_candidates = []
    for index in positive_indices:
        detection_window_interval = detection_to_interval(
            detections[index],
            confidence_threshold=confidence_threshold,
        )
        if detection_window_interval is not None:
            interval_candidates.append(
                _apply_boundary_hints_to_interval(
                    interval=detection_window_interval,
                    detection=detections[index],
                )
            )
    interval_candidates = [
        interval
        for interval in interval_candidates
        if _span_has_reasonable_length(
            interval,
            min_segment_seconds=min_segment_seconds,
            max_segment_seconds=max_segment_seconds,
        )
    ]
    if interval_candidates:
        merged_intervals = merge_detection_intervals(
            interval_candidates,
            merge_gap_seconds=merge_gap_seconds,
        )
        merged_intervals = [
            interval
            for interval in merged_intervals
            if _span_has_reasonable_length(
                interval,
                min_segment_seconds=min_segment_seconds,
                max_segment_seconds=max_segment_seconds,
            )
        ]
        if merged_intervals:
            return _select_best_single_execution_span(merged_intervals)

    interval_candidates = [
        interval
        for interval in _collect_cluster_boundaries_as_intervals(
            detections=detections,
            positive_indices=positive_indices,
            min_segment_seconds=min_segment_seconds,
            max_segment_seconds=max_segment_seconds,
        )
        if interval is not None
    ]
    if interval_candidates:
        return _select_best_single_execution_span(interval_candidates)

    clusters = cluster_positive_detections(detections, positive_indices=positive_indices)
    if not clusters:
        return None
    merged = [
        _collect_best_cluster_span(detections, cluster=cluster)
        for cluster in clusters
    ]
    merged = [
        item
        for item in merged
        if _span_has_reasonable_length(
            item,
            min_segment_seconds=min_segment_seconds,
            max_segment_seconds=max_segment_seconds,
        )
    ]
    if not merged:
        return None
    best = min(
        merged,
        key=lambda item: (
            -len(item.contributing_windows),
            -(item.end_seconds - item.start_seconds),
            -item.confidence,
            item.average_camera_variation,
        ),
    )
    return best


def refine_span_with_comparative_selection(
    *,
    client: LlamaCppVisionClient,
    detections: list[WindowDetection],
    selected_span: DetectedSpan,
    confidence_threshold: float,
    min_segment_seconds: float | None,
    max_segment_seconds: float,
    settings: DetectionSettings,
    exercise_name: str | None,
) -> DetectedSpan:
    if not settings.comparative_selection_enabled:
        return selected_span
    model_minimum = (
        0.0 if min_segment_seconds is None and settings.min_segment_seconds is None
        else _effective_min_segment_seconds(
            settings.min_segment_seconds if min_segment_seconds is None else min_segment_seconds
        )
    )
    candidates = _collect_model_execution_candidates(
        detections=detections,
        confidence_threshold=confidence_threshold,
        min_segment_seconds=model_minimum,
        max_segment_seconds=max_segment_seconds,
        settings=settings,
    )
    if len(candidates) <= 1:
        return selected_span
    best_score = max(candidate.confidence for candidate in candidates)
    tied_candidates = [
        candidate
        for candidate in candidates
        if candidate.confidence >= best_score - settings.comparative_selection_score_tolerance
    ]
    tied_candidates = sorted(
        tied_candidates,
        key=lambda item: (
            item.start_seconds,
            item.end_seconds,
        ),
    )[: max(1, settings.comparative_selection_max_candidates)]
    if len(tied_candidates) <= 1:
        return selected_span
    detections_by_window_index = {detection.window.index: detection for detection in detections}
    candidate_detections = [
        detections_by_window_index.get(candidate.contributing_windows[0])
        for candidate in tied_candidates
        if candidate.contributing_windows
    ]
    candidate_detections = [item for item in candidate_detections if item is not None]
    if len(candidate_detections) <= 1:
        return selected_span
    selected_window_index = select_best_candidate_window_with_vlm(
        client=client,
        detections=candidate_detections,
        exercise_name=exercise_name,
        settings=settings,
    )
    if selected_window_index is None:
        return selected_span
    for candidate in tied_candidates:
        if candidate.contributing_windows and candidate.contributing_windows[0] == selected_window_index:
            return candidate
    return selected_span


def select_best_candidate_window_with_vlm(
    *,
    client: LlamaCppVisionClient,
    detections: list[WindowDetection],
    exercise_name: str | None,
    settings: DetectionSettings,
) -> int | None:
    if settings.visual_decision_backend == "clef-systemone":
        from .clef_systemone import request_window_selection, run_clef_visual_decision_exclusively

        try:
            result = run_clef_visual_decision_exclusively(
                base_url=settings.clef_systemone_base_url,
                caption_source=client,
                exclusive_runner=settings.clef_gpu_exclusive_runner,
                conflicting_base_urls=(settings.base_url,),
                operation=lambda: request_window_selection(
                    base_url=settings.clef_systemone_base_url,
                    model=settings.clef_systemone_model,
                    exercise_name=exercise_name,
                    candidates=[
                        {
                            "window_index": detection.window.index,
                            "start_seconds": detection.window.start_seconds,
                            "end_seconds": detection.window.end_seconds,
                            "frame_paths": [Path(path) for path in detection.frame_paths],
                        }
                        for detection in detections
                    ],
                    timeout_seconds=settings.request_timeout_seconds,
                ),
            )
        except Exception:
            LOGGER.warning("Clef comparative window choice failed; retaining the deterministic span.", exc_info=True)
            return None
        if not result["confidenceAccepted"]:
            return None
        selected_index = result["windowIndex"]
        return int(selected_index) if selected_index is not None else None
    if settings.visual_decision_backend != "qwen-chat":
        raise ValueError(f"Unsupported visual-decision backend: {settings.visual_decision_backend!r}")
    frame_paths: list[Path] = []
    prompt_lines = [
        "You are comparing candidate chunks from the same exercise video.",
        f"Target exercise: {exercise_name.strip() if exercise_name and exercise_name.strip() else 'unknown'}.",
        "Choose the one candidate that best contains one complete, real execution of the target exercise.",
        "A complete execution must show the exercise-specific start posture, the full action path, and the exercise-specific end posture or return/control phase.",
        "Reject a candidate if it is only a similar body position, a different exercise, a hold, a setup transition, a stretch, or only part of the movement.",
        "Reject a candidate if the first part is a title, instruction, embedded-preview, monitor, TV, phone, or thumbnail screen even if later frames contain a real demonstration.",
        "Use only the visible frames in the attached contact sheets. Do not infer missing phases from other chunks.",
        CONTACT_SHEET_READING_INSTRUCTIONS.strip(),
        "Attachments are grouped by candidate in the order listed below.",
    ]
    attachment_index = 1
    for detection in detections:
        candidate_paths = [Path(path) for path in detection.frame_paths]
        start_attachment = attachment_index
        frame_paths.extend(candidate_paths)
        attachment_index += len(candidate_paths)
        end_attachment = attachment_index - 1
        prompt_lines.append(
            f"- window_index={detection.window.index}, time={detection.window.start_seconds:.2f}s-{detection.window.end_seconds:.2f}s, attachments={start_attachment}-{end_attachment}"
        )
    prompt_lines.extend(
        [
            "Return valid JSON only:",
            '{"selected_window_index": number|null, "confidence": 0.0, "reason": "short reason"}',
        ]
    )
    raw = client.caption_images(frame_paths=frame_paths, prompt="\n".join(prompt_lines))
    payload = extract_json_object(raw)
    if payload is None:
        return None
    selected = payload.get("selected_window_index")
    if selected is None:
        return None
    try:
        selected_index = int(selected)
    except (TypeError, ValueError):
        return None
    valid_indices = {detection.window.index for detection in detections}
    if selected_index not in valid_indices:
        return None
    if normalize_confidence(payload.get("confidence", 0.0)) < 0.5:
        return None
    return selected_index


def refine_selected_chunk_boundaries(
    *,
    video_path: Path,
    output_dir: Path,
    client: LlamaCppVisionClient,
    selected_span: DetectedSpan,
    settings: DetectionSettings,
    exercise_name: str | None,
) -> DetectedSpan:
    # Boundary choices must be grounded in decoded exposures, not seek labels.
    # Without a verified clock, retain the original coarse span fail-closed.
    try:
        clock = load_verified_source_frame_clock(
            source_frame_clock_path_for_video(video_path), expected_video_path=video_path,
        )
        exposure_rows = clock.get("frames")
        if not isinstance(exposure_rows, list) or not exposure_rows:
            return selected_span
        exposures = [
            float(row["outputPtsSec"])
            for row in exposure_rows
            if isinstance(row, dict) and isinstance(row.get("outputPtsSec"), (int, float))
        ]
        if len(exposures) != len(exposure_rows) or any(
            right <= left for left, right in zip(exposures, exposures[1:])
        ):
            return selected_span
    except (OSError, ValueError, KeyError, TypeError):
        return selected_span
    window = DetectionWindow(
        index=20_000,
        start_seconds=selected_span.start_seconds,
        end_seconds=selected_span.end_seconds,
    )
    frame_paths = extract_window_frames(
        video_path=video_path,
        window=window,
        frames_per_window=max(2, settings.boundary_refinement_frames_per_window),
        max_frame_width=settings.max_frame_width,
        contact_sheet_enabled=settings.contact_sheet_enabled,
        contact_sheet_columns=settings.contact_sheet_columns,
        contact_sheet_tile_width=settings.refinement_contact_sheet_tile_width,
        contact_sheet_frames_per_sheet=settings.contact_sheet_frames_per_sheet,
        contact_sheet_jpeg_quality=settings.contact_sheet_jpeg_quality,
        contact_sheet_sequence_labels=settings.contact_sheet_sequence_labels,
        output_dir=output_dir / "window_0000",
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    raw = client.caption_images(
        frame_paths=frame_paths,
        prompt=build_boundary_refinement_prompt(
            exercise_name=exercise_name,
            start_seconds=selected_span.start_seconds,
            end_seconds=selected_span.end_seconds,
        ),
    )
    (output_dir / "boundary_refinement_raw.txt").write_text(raw, encoding="utf-8")
    payload = extract_json_object(raw)
    if payload is None:
        (output_dir / "boundary_refinement_decision.json").write_text(
            json.dumps(
                {
                    "accepted": False,
                    "reason": "invalid_json",
                    "selected_span": asdict(selected_span),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        return selected_span
    refined = parse_boundary_refinement_payload(
        payload=payload, selected_span=selected_span, verified_exposure_times=exposures,
    )
    if refined is None:
        (output_dir / "boundary_refinement_decision.json").write_text(
            json.dumps(
                {
                    "accepted": False,
                    "reason": "invalid_or_low_confidence_refinement",
                    "refinement_verified": False,
                    "fallback": "unchanged_selected_span",
                    "payload": payload,
                    "selected_span": asdict(selected_span),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        return selected_span
    parent_duration = selected_span.end_seconds - selected_span.start_seconds
    refined_duration = refined.end_seconds - refined.start_seconds
    if parent_duration <= 0.0:
        (output_dir / "boundary_refinement_decision.json").write_text(
            json.dumps(
                {
                    "accepted": False,
                    "reason": "invalid_parent_duration",
                    "payload": payload,
                    "selected_span": asdict(selected_span),
                    "refined_span": asdict(refined),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        return selected_span
    minimum_refined_duration = boundary_refinement_min_duration_seconds(
        parent_duration=parent_duration,
        settings=settings,
    )
    if refined_duration < minimum_refined_duration:
        (output_dir / "boundary_refinement_decision.json").write_text(
            json.dumps(
                {
                    "accepted": False,
                    "reason": "refined_span_too_short",
                    "payload": payload,
                    "selected_span": asdict(selected_span),
                    "refined_span": asdict(refined),
                    "min_duration_ratio": settings.min_boundary_refinement_duration_ratio,
                    "min_segment_seconds": settings.min_segment_seconds,
                    "minimum_refined_duration_seconds": minimum_refined_duration,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        return selected_span
    unchanged_span = (
        refined.start_seconds == selected_span.start_seconds
        and refined.end_seconds == selected_span.end_seconds
    )
    (output_dir / "boundary_refinement_decision.json").write_text(
        json.dumps(
            {
                "accepted": not unchanged_span,
                "refinement_verified": True,
                "reason": "verified_refinement" if not unchanged_span else "verified_no_boundary_change",
                "payload": payload,
                "selected_span": asdict(selected_span),
                "refined_span": asdict(refined),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return refined


def boundary_refinement_min_duration_seconds(
    *,
    parent_duration: float,
    settings: DetectionSettings,
) -> float:
    return max(
        _effective_min_segment_seconds(settings.min_segment_seconds),
        max(0.0, parent_duration) * settings.min_boundary_refinement_duration_ratio,
    )


def build_boundary_refinement_prompt(
    *,
    exercise_name: str | None,
    start_seconds: float,
    end_seconds: float,
) -> str:
    exercise_value = exercise_name.strip() if exercise_name and exercise_name.strip() else "unknown"
    return (
        "You are selecting loop timings inside one already-selected exercise chunk.\n"
        f"Target exercise: {exercise_value}.\n"
        f"Chunk source time range: {start_seconds:.2f}s to {end_seconds:.2f}s.\n"
        "Task: choose source-video start and end timestamps for a clean looping clip.\n"
        "The selected interval must contain one complete target-exercise cycle and should loop smoothly when end is followed by start.\n"
        "Completeness is more important than perfect endpoint similarity: never remove the effort/return phase just to make endpoints match.\n"
        "For lifting movements, include both directions of the rep, such as lowering plus pressing/pulling/standing back up.\n"
        "Pick start and end frames at visually compatible movement phases, preferably the same or very similar posture.\n"
        "For cyclical or mobility exercises, a good loop is usually endpoint A -> endpoint B -> endpoint A, or endpoint B -> endpoint A -> endpoint B.\n"
        "For strength exercises, a good loop is usually start/setup posture -> effort path -> return to the same start/setup posture.\n"
        "Do not choose first visible motion and last visible motion if those poses do not match for looping.\n"
        "Do not choose the full chunk unless its first and last frames already form a clean loop.\n"
        "The interval may start after the chunk begins and end before the chunk ends if that creates a better loop.\n"
        "Do not return a partial transition, static hold, mid-rep to mid-rep shortcut, different exercise, setup-only segment, or recovery-only segment.\n"
        "If there is no clean loop inside the chunk, choose the best approximate loop that includes the complete movement and explain why.\n"
        "Use only the visible contact-sheet frames and their displayed source timestamps.\n"
        f"{CONTACT_SHEET_READING_INSTRUCTIONS}"
        "Return valid JSON only:\n"
        '{"start_time_sec": number, "end_time_sec": number, "reason": "short reason"}'
    )


def parse_boundary_refinement_payload(
    *,
    payload: dict[str, object],
    selected_span: DetectedSpan,
    verified_exposure_times: list[float] | None = None,
) -> DetectedSpan | None:
    canonical = dict(payload)
    aliases = {
        "starttimesec": "start_time_sec",
        "startseconds": "start_time_sec",
        "start": "start_time_sec",
        "endtimesec": "end_time_sec",
        "endseconds": "end_time_sec",
        "end": "end_time_sec",
    }
    for key, value in list(payload.items()):
        normalized_key = re.sub(r"[^a-z0-9]+", "", str(key).lower())
        target_key = aliases.get(normalized_key)
        if target_key:
            canonical[target_key] = value
    start_seconds = normalize_optional_seconds(canonical.get("start_time_sec"))
    end_seconds = normalize_optional_seconds(canonical.get("end_time_sec"))
    if start_seconds is None or end_seconds is None:
        return None
    selected_duration = selected_span.end_seconds - selected_span.start_seconds
    if start_seconds < selected_span.start_seconds and 0.0 <= start_seconds <= selected_duration:
        start_seconds = selected_span.start_seconds + start_seconds
    if end_seconds < selected_span.start_seconds and 0.0 <= end_seconds <= selected_duration:
        end_seconds = selected_span.start_seconds + end_seconds
    if verified_exposure_times is not None and (
        start_seconds < selected_span.start_seconds or end_seconds > selected_span.end_seconds
    ):
        return None
    if verified_exposure_times is not None:
        exposures = verified_exposure_times
        # A displayed time is a seek label, not necessarily the decoded frame
        # PTS (e.g. label 7.99 may display the 8.00 exposure). Require a unique
        # nearest verified exposure; ambiguity or absent identity fails closed.
        def bind_exposure(timestamp: float) -> int | None:
            eligible = [
                index for index, pts in enumerate(exposures)
                if selected_span.start_seconds <= pts < selected_span.end_seconds
            ]
            if not eligible:
                return None
            # Include an exposure exactly at the exclusive selected-span end
            # as a boundary identity only; it is valid as the end of the last
            # included frame, never as a selected frame itself.
            identity_candidates = list(eligible)
            if timestamp == selected_span.end_seconds:
                identity_candidates.extend(
                    index for index, pts in enumerate(exposures)
                    if pts == selected_span.end_seconds
                )
            nearest_distance = min(abs(exposures[index] - timestamp) for index in identity_candidates)
            nearest = [
                index for index in identity_candidates
                if abs(exposures[index] - timestamp) == nearest_distance
            ]
            if len(nearest) != 1:
                return None
            index = nearest[0]
            adjacent_gaps = []
            if index:
                adjacent_gaps.append(exposures[index] - exposures[index - 1])
            if index + 1 < len(exposures):
                adjacent_gaps.append(exposures[index + 1] - exposures[index])
            if not adjacent_gaps or nearest_distance >= min(adjacent_gaps) / 2:
                return None
            return index

        start_index = bind_exposure(start_seconds)
        end_index = bind_exposure(end_seconds)
        if start_index is None or end_index is None or end_index < start_index:
            return None
        if not (
            selected_span.start_seconds <= exposures[start_index] < selected_span.end_seconds
            and selected_span.start_seconds <= exposures[end_index] <= selected_span.end_seconds
        ):
            return None
        start_seconds = exposures[start_index]
        if exposures[end_index] == selected_span.end_seconds:
            end_seconds = selected_span.end_seconds
        else:
            end_seconds = exposures[end_index + 1] if end_index + 1 < len(exposures) else None
        if end_seconds is None:
            return None
        end_seconds = min(end_seconds, selected_span.end_seconds)
    else:
        start_seconds = max(selected_span.start_seconds, min(start_seconds, selected_span.end_seconds))
        end_seconds = max(selected_span.start_seconds, min(end_seconds, selected_span.end_seconds))
    if end_seconds <= start_seconds:
        return None
    return DetectedSpan(
        start_seconds=start_seconds,
        end_seconds=end_seconds,
        confidence=selected_span.confidence,
        average_camera_variation=selected_span.average_camera_variation,
        contributing_windows=list(selected_span.contributing_windows),
    )


def _apply_boundary_hints_to_interval(
    *,
    interval: DetectedSpan,
    detection: WindowDetection,
) -> DetectedSpan:
    if detection.movement_start_seconds is None and detection.movement_end_seconds is None:
        return interval
    hint_start = (
        detection.window.start_seconds + detection.movement_start_seconds
        if detection.movement_start_seconds is not None
        else interval.start_seconds
    )
    hint_end = (
        detection.window.start_seconds + detection.movement_end_seconds
        if detection.movement_end_seconds is not None and detection.movement_end_seconds >= 0.0
        else interval.end_seconds
    )
    hint_start = max(interval.start_seconds, min(hint_start, interval.end_seconds))
    hint_end = max(hint_start, min(hint_end, interval.end_seconds))
    return DetectedSpan(
        start_seconds=hint_start,
        end_seconds=hint_end,
        confidence=interval.confidence,
        average_camera_variation=interval.average_camera_variation,
        contributing_windows=list(interval.contributing_windows),
    )


def _collect_cluster_boundaries_as_intervals(
    *,
    detections: list[WindowDetection],
    positive_indices: list[int],
    min_segment_seconds: float,
    max_segment_seconds: float,
) -> list[DetectedSpan]:
    clusters = cluster_positive_detections(detections, positive_indices=positive_indices)
    if not clusters:
        return []
    interval_candidates: list[DetectedSpan] = []
    for cluster in clusters:
        cluster_intervals = _collect_cluster_boundary_candidates(
            detections=detections,
            cluster=cluster,
            min_segment_seconds=min_segment_seconds,
            max_segment_seconds=max_segment_seconds,
        )
        interval_candidates.extend(cluster_intervals)
    return interval_candidates


def _collect_cluster_boundary_candidates(
    *,
    detections: list[WindowDetection],
    cluster: list[int],
    min_segment_seconds: float,
    max_segment_seconds: float,
) -> list[DetectedSpan]:
    effective_cluster = trim_cluster_to_rep_boundaries(detections, cluster=cluster)
    if not effective_cluster:
        return []
    start_candidates = [
        index
        for index in effective_cluster
        if detections[index].contains_movement_start
        or detections[index].movement_start_seconds is not None
    ]
    end_candidates = [
        index
        for index in effective_cluster
        if detections[index].contains_movement_end
        or detections[index].movement_end_seconds is not None
    ]
    intervals: list[DetectedSpan] = []
    if start_candidates and end_candidates:
        for start_index in start_candidates:
            for end_index in end_candidates:
                if end_index < start_index:
                    continue
                span_indices = [index for index in effective_cluster if start_index <= index <= end_index]
                if not span_indices:
                    continue
                interval = _build_cluster_span_with_optional_hints(
                    detections=detections,
                    cluster=span_indices,
                )
                if interval is None or not _span_has_reasonable_length(
                    interval,
                    min_segment_seconds=min_segment_seconds,
                    max_segment_seconds=max_segment_seconds,
                ):
                    continue
                intervals.append(interval)
    return intervals


def _build_cluster_span_with_optional_hints(
    *,
    detections: list[WindowDetection],
    cluster: list[int],
) -> DetectedSpan | None:
    cluster_detections = [detections[index] for index in cluster]
    first = cluster_detections[0]
    last = cluster_detections[-1]
    start_seconds = first.window.start_seconds
    end_seconds = last.window.end_seconds
    if end_seconds <= start_seconds:
        return None
    return DetectedSpan(
        start_seconds=start_seconds,
        end_seconds=end_seconds,
        confidence=max(item.confidence for item in cluster_detections),
        average_camera_variation=(
            sum(item.camera_variation for item in cluster_detections) / len(cluster_detections)
        ),
        contributing_windows=[item.window.index for item in cluster_detections],
    )


def _collect_best_cluster_span(
    detections: list[WindowDetection],
    *,
    cluster: list[int],
) -> DetectedSpan:
    interval = _build_cluster_span_with_optional_hints(detections=detections, cluster=cluster)
    if interval is not None:
        return interval
    return build_cluster_span(detections=detections, cluster=cluster)




def _collect_model_execution_candidates(
    *,
    detections: list[WindowDetection],
    confidence_threshold: float,
    min_segment_seconds: float,
    max_segment_seconds: float,
    settings: DetectionSettings | None,
) -> list[DetectedSpan]:
    candidates: list[DetectedSpan] = []
    for detection in detections:
        for execution in detection.executions:
            if not execution.is_model_candidate:
                continue
            if not execution.single_execution or not execution.complete:
                continue
            if not execution.normal_speed or not execution.not_broken_into_steps:
                continue
            if not execution.fixed_camera or not execution.single_person:
                continue
            if settings is not None and detection.camera_variation > settings.max_candidate_camera_variation:
                continue
            if not execution.fully_in_frame or not execution.unobstructed:
                continue
            if execution.wrong_exercise_or_unrelated_movement or execution.target_exercise_match < 0.65:
                continue
            if not execution.actual_demonstration:
                continue
            if execution.title_or_instruction_screen or execution.screen_with_embedded_video:
                continue
            if execution.contains_multiple_executions or execution.contains_idle_or_reset:
                continue
            if execution.confidence < confidence_threshold:
                continue
            start_seconds = execution.start_seconds
            end_seconds = execution.end_seconds
            if end_seconds <= start_seconds:
                continue
            duration = end_seconds - start_seconds
            if not (min_segment_seconds <= duration <= max_segment_seconds):
                continue
            candidates.append(
                DetectedSpan(
                    start_seconds=start_seconds,
                    end_seconds=end_seconds,
                    confidence=_score_execution_candidate(
                        execution=execution,
                        detection=detection,
                        settings=settings,
                    ),
                    average_camera_variation=detection.camera_variation,
                    contributing_windows=[detection.window.index],
                )
            )
    return candidates


def _span_has_reasonable_length(
    span: DetectedSpan,
    *,
    min_segment_seconds: float,
    max_segment_seconds: float,
) -> bool:
    duration = span.end_seconds - span.start_seconds
    return min_segment_seconds <= duration <= max_segment_seconds


def _score_execution_candidate(
    *,
    execution: CandidateExecution,
    detection: WindowDetection,
    settings: DetectionSettings | None,
) -> float:
    vlm_score = max(execution.confidence, detection.confidence) * max(0.0, execution.quality)
    coverage = max(0.0, min(1.0, execution.full_movement_coverage))
    if execution.partial_movement:
        coverage *= settings.incomplete_movement_penalty if settings is not None else 0.20
    required_component_count = sum(
        1
        for present in (
            execution.start_posture_visible,
            execution.full_action_path_visible,
            execution.end_posture_visible,
        )
        if present
    )
    coverage *= required_component_count / 3.0
    vlm_score *= coverage
    vlm_score *= max(0.0, min(1.0, execution.target_exercise_match)) ** 2
    vlm_score += max(0.0, min(1.0, execution.loop_quality)) * 0.05
    extra_motion_penalty = 0.85
    if execution.extra_motion_before:
        vlm_score *= extra_motion_penalty
    if execution.extra_motion_after:
        vlm_score *= extra_motion_penalty
    if settings is not None and settings.target_segment_seconds is not None:
        duration_seconds = max(0.0, execution.end_seconds - execution.start_seconds)
        duration_error = abs(duration_seconds - settings.target_segment_seconds)
        vlm_score -= duration_error * settings.duration_penalty_per_second
    return max(0.0, min(1.0, vlm_score))


def _select_best_single_execution_span(candidates: list[DetectedSpan]) -> DetectedSpan:
    return max(
        candidates,
        key=lambda item: (
            item.confidence,
            -item.average_camera_variation,
            -item.start_seconds,
        ),
    )


def _select_best_model_execution_span(
    candidates: list[DetectedSpan],
) -> DetectedSpan:
    return max(
        candidates,
        key=lambda item: (
            round(item.confidence, 3),
            _detected_span_duration(item),
            -item.average_camera_variation,
            -item.start_seconds,
        ),
    )


def _detected_span_duration(span: DetectedSpan) -> float:
    return max(0.0, span.end_seconds - span.start_seconds)




def cluster_positive_detections(
    detections: list[WindowDetection],
    *,
    positive_indices: list[int],
) -> list[list[int]]:
    if not detections or not positive_indices:
        return []
    clusters: list[list[int]] = [[positive_indices[0]]]
    for current_index in positive_indices[1:]:
        previous_index = clusters[-1][-1]
        previous_detection = detections[previous_index]
        current_detection = detections[current_index]
        if (
            current_index == previous_index + 1
            and current_detection.window.start_seconds <= previous_detection.window.end_seconds + 1e-6
        ):
            clusters[-1].append(current_index)
        else:
            clusters.append([current_index])
    return clusters


def build_cluster_span(detections: list[WindowDetection], *, cluster: list[int]) -> DetectedSpan:
    effective_cluster = trim_cluster_to_rep_boundaries(detections, cluster=cluster)
    cluster_detections = [detections[index] for index in effective_cluster]
    first = cluster_detections[0]
    last = cluster_detections[-1]
    start_seconds = first.window.start_seconds
    end_seconds = last.window.end_seconds

    return DetectedSpan(
        start_seconds=start_seconds,
        end_seconds=end_seconds,
        confidence=max(item.confidence for item in cluster_detections),
        average_camera_variation=(
            sum(item.camera_variation for item in cluster_detections) / len(cluster_detections)
        ),
        contributing_windows=[item.window.index for item in cluster_detections],
    )


def trim_cluster_to_rep_boundaries(detections: list[WindowDetection], *, cluster: list[int]) -> list[int]:
    start_position = 0
    for position, index in enumerate(cluster):
        if detection_looks_like_preparation(detections[index]):
            start_position = position + 1
            continue
        break
    end_position = len(cluster) - 1
    for reverse_position, index in enumerate(reversed(cluster)):
        if detection_looks_like_recovery(detections[index]):
            end_position = len(cluster) - reverse_position - 2
            continue
        break
    if end_position < start_position:
        return cluster
    return cluster[start_position : end_position + 1]


def detection_looks_like_preparation(detection: WindowDetection) -> bool:
    combined = f"{detection.summary} {detection.reason}".lower()
    return any(
        token in combined
        for token in (
            "setup",
            "preparation",
            "gets into position",
            "get into position",
            "static",
            "still pose",
            "instructional",
            "holding",
            "idle",
            "not started",
        )
    )


def detection_looks_like_recovery(detection: WindowDetection) -> bool:
    combined = f"{detection.summary} {detection.reason}".lower()
    return any(
        token in combined
        for token in (
            "recovery",
            "rest",
            "between reps",
            "between-rep",
            "idle",
            "standing still",
            "finished",
            "after the rep",
        )
    )


def detection_to_interval(
    detection: WindowDetection,
    *,
    confidence_threshold: float,
) -> DetectedSpan | None:
    if not detection.movement_present or detection.confidence < confidence_threshold:
        return None
    if detection.movement_start_seconds is None or detection.movement_end_seconds is None:
        return None
    start_seconds = detection.window.start_seconds + detection.movement_start_seconds
    relative_end = detection.movement_end_seconds
    if relative_end < detection.movement_start_seconds:
        return None
    end_seconds = detection.window.start_seconds + relative_end
    return DetectedSpan(
        start_seconds=start_seconds,
        end_seconds=end_seconds,
        confidence=detection.confidence,
        average_camera_variation=detection.camera_variation,
        contributing_windows=[detection.window.index],
    )


def merge_detection_intervals(
    intervals: list[DetectedSpan],
    *,
    merge_gap_seconds: float,
) -> list[DetectedSpan]:
    if not intervals:
        return []
    ordered = sorted(intervals, key=lambda item: (item.start_seconds, item.end_seconds))
    merged: list[DetectedSpan] = [ordered[0]]
    for current in ordered[1:]:
        previous = merged[-1]
        if current.start_seconds <= previous.end_seconds + merge_gap_seconds:
            merged[-1] = DetectedSpan(
                start_seconds=min(previous.start_seconds, current.start_seconds),
                end_seconds=max(previous.end_seconds, current.end_seconds),
                confidence=max(previous.confidence, current.confidence),
                average_camera_variation=(
                    (
                        previous.average_camera_variation * len(previous.contributing_windows)
                        + current.average_camera_variation * len(current.contributing_windows)
                    )
                    / (len(previous.contributing_windows) + len(current.contributing_windows))
                ),
                contributing_windows=previous.contributing_windows + current.contributing_windows,
            )
        else:
            merged.append(current)
    return merged


def compute_camera_variation(frame_paths: list[Path]) -> float:
    if len(frame_paths) <= 1:
        return 0.0
    try:
        import cv2
    except ImportError as exc:
        raise RuntimeError(
            "opencv-python is required for exercise segment detection. Install with: pip install -e .[motion]"
        ) from exc

    grayscale_frames = []
    for frame_path in frame_paths:
        frame = cv2.imread(str(frame_path), cv2.IMREAD_GRAYSCALE)
        if frame is None:
            continue
        frame = cv2.resize(frame, (160, 160), interpolation=cv2.INTER_AREA)
        grayscale_frames.append(frame)
    if len(grayscale_frames) <= 1:
        return 0.0

    deltas = []
    for previous, current in zip(grayscale_frames, grayscale_frames[1:]):
        difference = cv2.absdiff(previous, current)
        deltas.append(float(difference.mean()) / 255.0)
    return sum(deltas) / len(deltas)

