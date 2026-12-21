from __future__ import annotations

import math
from copy import deepcopy
from pathlib import Path
import hashlib
import json
import shutil
import subprocess

import numpy as np
import pytest

from exercise_motion_pkg.ffmpeg_utils import h264_codec_args, resolve_ffmpeg_path
from exercise_motion_pkg.cleanup import trim_static_edges
from exercise_motion_pkg.bake_and_rank import (
    load_baked_source_camera_reference,
    materialize_source_video_interval,
    normalize_reconstruction_input_frame_rate,
    prepare_reconstruction_inference_video,
    rebind_existing_source_frame_clock_for_video_copy,
    source_frame_clock_path_for_video,
    verified_source_timeline_mapping,
)
from exercise_motion_pkg.models import MotionClip, MotionFrame
from exercise_motion_pkg.motion_io import load_motion_json, save_motion_json
from exercise_motion_pkg.preview import _build_wear_transformed_frames
from exercise_motion_pkg.pipeline import (
    GenerateRequest,
    _rebind_normalized_motion_source_frame_clock_paths,
    _source_pose_on_motion_clock,
    prepare_input_video,
)
from exercise_motion_pkg.paths import PipelinePaths
from exercise_motion_pkg.pose_fidelity import (
    _canonical_source_pose_sha256,
    materialized_camera_placement_transform,
    source_comparison_time,
    pose_frames_for_source_comparison,
    source_pose_reference_for_motion,
    source_timeline_mapping_identity,
)
from exercise_motion_pkg.structural_refinement import stabilize_distal_foot_heading
from exercise_motion_pkg.source_frame_clock import (
    SOURCE_FRAME_CLOCK_SCHEMA_VERSION,
    _read_decoded_frame_timestamps,
    _verify_constant_frame_rate_timestamps,
    build_source_frame_clock,
    compose_source_frame_clocks,
    load_verified_source_frame_clock,
    load_source_review_selection,
    rebind_source_frame_clock,
    rebind_source_frame_clock_for_exact_transcode,
    rebind_existing_source_frame_clock_for_video_copy as rebind_verified_clock_copy,
    recover_materialized_cut_clock,
    source_exposure_crop_window,
    source_times_for_frame_ids,
    write_source_frame_clock,
    require_adjacent_review_rows,
    _read_decoded_frame_pts_ticks,
)
from exercise_motion_pkg.segment_detection import extract_exact_review_frames


def test_frame_clock_verification_retries_one_incomplete_pts_scan(monkeypatch) -> None:
    scans = iter((
        ([0.0, 0.04, 0.08, 0.12], 1 / 12_800),
        ([0.0, 0.04, 0.08, 0.12, 0.16], 1 / 12_800),
    ))
    monkeypatch.setattr(
        "exercise_motion_pkg.infrastructure.verified_frame_clock._read_decoded_frame_timestamps",
        lambda *_args, **_kwargs: next(scans),
    )

    verified = _verify_constant_frame_rate_timestamps(
        Path("same-source.mp4"), expected_fps=25.0,
        expected_frame_count=5, video_role="source",
    )

    assert verified["frameCount"] == 5


@pytest.mark.parametrize("timestamps", [
    [0, 0, 1],
    [0, 2, 1],
    [0, None, 2],
])
def test_integer_pts_reader_rejects_non_unique_or_incomplete_ledger(
    monkeypatch, timestamps
) -> None:
    rows = [
        {"best_effort_timestamp": value} if value is not None
        else {"best_effort_timestamp": "N/A"}
        for value in timestamps
    ]

    class ProbeResult:
        returncode = 0
        stderr = ""
        stdout = json.dumps({
            "streams": [{"time_base": "1/60000"}],
            "frames": rows,
        })

    monkeypatch.setattr(
        "exercise_motion_pkg.infrastructure.verified_frame_clock.resolve_ffprobe_path",
        lambda: "ffprobe",
    )
    monkeypatch.setattr(
        "exercise_motion_pkg.infrastructure.verified_frame_clock.subprocess.run",
        lambda *args, **kwargs: ProbeResult(),
    )
    with pytest.raises(ValueError):
        _read_decoded_frame_pts_ticks(Path("source.mp4"), video_role="source")


def test_integer_pts_fallback_keeps_ticks_when_decoder_diagnostics_interleave(monkeypatch) -> None:
    from subprocess import CompletedProcess
    from fractions import Fraction

    def run(command, **_kwargs):
        assert command[-3:] == ["-f", "framecrc", "pipe:1"]
        return CompletedProcess(
            command, 0,
            stdout="#tb 0: 1/24000\n0, 1198197, 1198197, 1001, 440, 0x0\n"
                   "0, 1199198, 1199198, 1001, 440, 0x0\n"
                   "0, 1200199, 1200199, 1001, 440, 0x0\n",
            stderr="[h264 @ 0x1] Late SEIn:1198 pts:1199198 pts_time:49.966583\n",
        )

    monkeypatch.setattr("exercise_motion_pkg.infrastructure.verified_frame_clock.resolve_ffprobe_path", lambda: None)
    monkeypatch.setattr("exercise_motion_pkg.infrastructure.verified_frame_clock.resolve_ffmpeg_path", lambda: "ffmpeg")
    monkeypatch.setattr("exercise_motion_pkg.infrastructure.verified_frame_clock.subprocess.run", run)
    assert _read_decoded_frame_pts_ticks(Path("source.mp4"), video_role="source") == (
        [1198197, 1199198, 1200199], Fraction(1, 24000),
    )


def test_frame_clock_verification_keeps_rejecting_persistent_incomplete_pts(monkeypatch) -> None:
    monkeypatch.setattr(
        "exercise_motion_pkg.infrastructure.verified_frame_clock._read_decoded_frame_timestamps",
        lambda *_args, **_kwargs: ([0.0, 0.04, 0.08, 0.12], 1 / 12_800),
    )

    with pytest.raises(ValueError, match="expected frames=5, decoded frames=4"):
        _verify_constant_frame_rate_timestamps(
            Path("same-source.mp4"), expected_fps=25.0,
            expected_frame_count=5, video_role="source",
        )
from exercise_motion_pkg.video_utils import read_basic_video_metadata, trim_video
from exercise_motion_pkg.youtube import sanitize_downloaded_video


def _write_clock_test_video(path: Path, *, fps: float, frame_count: int = 120) -> None:
    cv2 = pytest.importorskip("cv2")
    writer = cv2.VideoWriter(
        str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (64, 64),
    )
    assert writer.isOpened()
    for frame_index in range(frame_count):
        frame = np.full((64, 64, 3), frame_index % 255, dtype=np.uint8)
        writer.write(frame)
    writer.release()


def test_exact_review_extraction_filters_exclusions_before_export_and_binds_lineage(tmp_path: Path) -> None:
    video = tmp_path / "synthetic.mp4"
    _write_clock_test_video(video, fps=25.0, frame_count=5)
    receipt = build_source_frame_clock(
        source_video_path=video, output_video_path=video,
        crop_start_seconds=0.0, crop_end_seconds=0.2, output_fps=25.0,
    )
    write_source_frame_clock(receipt, output_path=source_frame_clock_path_for_video(video))

    manifest = extract_exact_review_frames(
        video_path=video, clock_receipt=receipt,
        frame_ordinals=[0, 1, 2, 3, 4], excluded_ordinals={1, 3},
        output_dir=tmp_path / "review",
    )

    assert [row["outputFrameOrdinal"] for row in manifest] == [0, 2, 4]
    assert all(row["outputVideoSha256"] == receipt["outputVideoSha256"] for row in manifest)
    assert all(row["parentVideoSha256"] == receipt["sourceVideoSha256"] for row in manifest)
    assert all(row["clockSha256"] and row["imageSha256"] and row["outputPtsSec"] is not None
               for row in manifest)
    assert sorted(path.name for path in (tmp_path / "review").iterdir()) == [
        "frame_00000000.png", "frame_00000002.png", "frame_00000004.png",
    ]


def test_review_exclusions_never_reach_writer_and_partial_write_is_not_published(
    tmp_path: Path, monkeypatch,
) -> None:
    cv2 = pytest.importorskip("cv2")
    video = tmp_path / "write-failure.mp4"
    _write_clock_test_video(video, fps=25.0, frame_count=4)
    receipt = build_source_frame_clock(
        source_video_path=video, output_video_path=video,
        crop_start_seconds=0.0, crop_end_seconds=0.16, output_fps=25.0,
    )
    write_source_frame_clock(receipt, output_path=source_frame_clock_path_for_video(video))
    real_imwrite = cv2.imwrite
    written = []

    def fail_on_second_selected_frame(path, image):
        written.append(Path(path).name)
        if len(written) == 2:
            return False
        return real_imwrite(path, image)

    monkeypatch.setattr(cv2, "imwrite", fail_on_second_selected_frame)
    output = tmp_path / "partial-review"
    with pytest.raises(RuntimeError, match="could not write"):
        extract_exact_review_frames(
            video_path=video, clock_receipt=receipt, frame_ordinals=[0, 1, 2, 3],
            excluded_ordinals={1, 3}, output_dir=output,
        )
    assert written == ["frame_00000000.png", "frame_00000002.png"]
    assert not output.exists()
    assert not list(tmp_path.glob(".partial-review.review-*"))


def test_review_adjacency_rejects_output_gaps_and_parent_exposure_jumps() -> None:
    rows = [
        {"outputFrameOrdinal": 4, "parentVideoSha256": "a", "parentFrameIndex": 10,
         "outputVideoSha256": "video", "clockSha256": "clock",
         "selectionSha256": "selection", "manifestSha256": "manifest"},
        {"outputFrameOrdinal": 5, "parentVideoSha256": "a", "parentFrameIndex": 11,
         "outputVideoSha256": "video", "clockSha256": "clock",
         "selectionSha256": "selection", "manifestSha256": "manifest"},
    ]
    require_adjacent_review_rows(rows)
    with pytest.raises(ValueError, match="missing or skipped output"):
        require_adjacent_review_rows([rows[0], {**rows[1], "outputFrameOrdinal": 6}])
    with pytest.raises(ValueError, match="repeated or skipped parent"):
        require_adjacent_review_rows([rows[0], {**rows[1], "parentFrameIndex": 12}])
    with pytest.raises(ValueError, match="verified parent source"):
        require_adjacent_review_rows([rows[0], {**rows[1], "parentVideoSha256": "foreign"}])


def test_review_adjacency_rejects_mixed_manifests_even_for_consecutive_exposures() -> None:
    rows = [
        {"outputFrameOrdinal": 4, "parentVideoSha256": "a", "parentFrameIndex": 10,
         "outputVideoSha256": "video", "clockSha256": "clock-a"},
        {"outputFrameOrdinal": 5, "parentVideoSha256": "a", "parentFrameIndex": 11,
         "outputVideoSha256": "video", "clockSha256": "clock-b"},
    ]
    with pytest.raises(ValueError, match="one verified manifest"):
        require_adjacent_review_rows(rows)


def test_review_adjacency_rejects_missing_manifest_identity() -> None:
    rows = [
        {"outputFrameOrdinal": 0, "parentVideoSha256": "a", "parentFrameIndex": 0},
        {"outputFrameOrdinal": 1, "parentVideoSha256": "a", "parentFrameIndex": 1},
    ]
    with pytest.raises(ValueError, match="nonempty manifest identity"):
        require_adjacent_review_rows(rows)


def test_exact_review_extraction_rejects_foreign_video_clock(tmp_path: Path) -> None:
    video = tmp_path / "source.mp4"
    foreign = tmp_path / "foreign.mp4"
    _write_clock_test_video(video, fps=25.0, frame_count=3)
    _write_clock_test_video(foreign, fps=25.0, frame_count=3)
    receipt = build_source_frame_clock(
        source_video_path=video, output_video_path=video,
        crop_start_seconds=0.0, crop_end_seconds=0.12, output_fps=25.0,
    )
    write_source_frame_clock(receipt, output_path=source_frame_clock_path_for_video(video))
    with pytest.raises(ValueError, match="no verified source frame clock"):
        extract_exact_review_frames(
            video_path=foreign, clock_receipt=receipt, frame_ordinals=[0],
            excluded_ordinals=set(), output_dir=tmp_path / "foreign-review",
        )
    assert not (tmp_path / "foreign-review").exists()


def test_exact_review_extraction_rejects_tampered_existing_clock_sidecar(tmp_path: Path) -> None:
    video = tmp_path / "clocked.mp4"
    _write_clock_test_video(video, fps=25.0, frame_count=3)
    receipt = build_source_frame_clock(
        source_video_path=video, output_video_path=video,
        crop_start_seconds=0.0, crop_end_seconds=0.12, output_fps=25.0,
    )
    tampered = deepcopy(receipt)
    tampered["frames"][1]["sourceFrameIndex"] = 2
    write_source_frame_clock(
        tampered, output_path=source_frame_clock_path_for_video(video),
    )

    with pytest.raises(ValueError):
        extract_exact_review_frames(
            video_path=video, clock_receipt=receipt, frame_ordinals=[0, 1],
            excluded_ordinals=set(), output_dir=tmp_path / "tampered-review",
        )
    assert not (tmp_path / "tampered-review").exists()


def test_review_extraction_rejects_clock_pts_that_do_not_match_pixel_decoder(tmp_path: Path) -> None:
    video = tmp_path / "pts-mismatch.mp4"
    _write_clock_test_video(video, fps=25.0, frame_count=3)
    receipt = build_source_frame_clock(
        source_video_path=video, output_video_path=video,
        crop_start_seconds=0.0, crop_end_seconds=0.12, output_fps=25.0,
    )
    altered = deepcopy(receipt)
    altered["outputPtsVerification"]["timestampsSec"][1] += 0.01
    write_source_frame_clock(
        altered, output_path=source_frame_clock_path_for_video(video),
    )

    with pytest.raises(ValueError, match="decoder PTS differ"):
        extract_exact_review_frames(
            video_path=video, clock_receipt=altered, frame_ordinals=[0, 1],
            excluded_ordinals=set(), output_dir=tmp_path / "pts-mismatch-review",
        )
    assert not (tmp_path / "pts-mismatch-review").exists()


def test_review_extraction_accepts_legacy_clock_without_timestamps_sec(tmp_path: Path) -> None:
    video = tmp_path / "legacy-clock.mp4"
    _write_clock_test_video(video, fps=25.0, frame_count=4)
    receipt = build_source_frame_clock(
        source_video_path=video, output_video_path=video,
        crop_start_seconds=0.0, crop_end_seconds=0.16, output_fps=25.0,
    )
    receipt.pop("outputPtsVerification", None)
    write_source_frame_clock(receipt, output_path=source_frame_clock_path_for_video(video))
    rows = extract_exact_review_frames(
        video_path=video, clock_receipt=receipt, frame_ordinals=[0, 2],
        excluded_ordinals=set(), output_dir=tmp_path / "legacy-review",
    )
    assert [row["outputFrameOrdinal"] for row in rows] == [0, 2]


def test_exact_review_extraction_refuses_stale_output_directory(tmp_path: Path) -> None:
    video = tmp_path / "synthetic.mp4"
    _write_clock_test_video(video, fps=25.0, frame_count=3)
    receipt = build_source_frame_clock(
        source_video_path=video, output_video_path=video,
        crop_start_seconds=0.0, crop_end_seconds=0.12, output_fps=25.0,
    )
    write_source_frame_clock(receipt, output_path=source_frame_clock_path_for_video(video))
    output_dir = tmp_path / "review"
    output_dir.mkdir()
    (output_dir / "frame_00000001.png").write_bytes(b"stale excluded frame")
    with pytest.raises(ValueError, match="must not exist"):
        extract_exact_review_frames(
            video_path=video, clock_receipt=receipt, frame_ordinals=[0, 1, 2],
            excluded_ordinals={1}, output_dir=output_dir,
        )
    assert (output_dir / "frame_00000001.png").read_bytes() == b"stale excluded frame"


def test_review_decoder_binds_pixels_and_pts_for_b_frame_cut_with_parent_offset(tmp_path: Path) -> None:
    cv2 = pytest.importorskip("cv2")
    source = tmp_path / "distinguishable-parent.mp4"
    cut = tmp_path / "derived-bframe-cut.mp4"
    writer = cv2.VideoWriter(
        str(source), cv2.VideoWriter_fourcc(*"mp4v"), 25.0, (96, 64),
    )
    assert writer.isOpened()
    for index in range(24):
        frame = np.zeros((64, 96, 3), dtype=np.uint8)
        frame[:, :] = (index * 7, index * 9, index * 5)
        cv2.putText(frame, str(index), (8, 42), cv2.FONT_HERSHEY_SIMPLEX, 1.0,
                    (255, 255, 255), 2)
        writer.write(frame)
    writer.release()

    ffmpeg = resolve_ffmpeg_path()
    assert ffmpeg is not None
    result = subprocess.run(
        [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-ss", "0.2",
         "-i", str(source), "-frames:v", "12", "-map", "0:v:0",
         "-c:v", "libx264", "-bf", "3", "-g", "12", "-pix_fmt", "yuv420p",
         str(cut)],
        check=False, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    receipt = build_source_frame_clock(
        source_video_path=source, output_video_path=cut,
        crop_start_seconds=0.2, crop_end_seconds=0.2 + 12 / 25,
        output_fps=25.0,
    )
    write_source_frame_clock(receipt, output_path=source_frame_clock_path_for_video(cut))
    decoded_parent = []
    parent_capture = cv2.VideoCapture(str(source))
    while True:
        ok, frame = parent_capture.read()
        if not ok:
            break
        decoded_parent.append(frame)
    parent_capture.release()

    rows = extract_exact_review_frames(
        video_path=cut, clock_receipt=receipt, frame_ordinals=list(range(12)),
        excluded_ordinals=set(), output_dir=tmp_path / "review-cut",
    )

    parent_indices = [row["parentFrameIndex"] for row in rows]
    assert parent_indices[0] >= 4  # Includes the nonzero parent cut offset.
    assert [row["outputFrameOrdinal"] for row in rows] == list(range(12))
    assert all(row["outputPtsSec"] == pytest.approx(
        receipt["outputPtsVerification"]["timestampsSec"][i], abs=1e-5,
    ) for i, row in enumerate(rows))
    assert len({row["selectionSha256"] for row in rows}) == 1
    for row in rows:
        actual = cv2.imread(row["imagePath"])
        parent_capture_frame = parent_indices[row["outputFrameOrdinal"]]
        assert row["imageSha256"] == hashlib.sha256(Path(row["imagePath"]).read_bytes()).hexdigest()
        assert np.mean(np.abs(
            actual.astype(np.int16) - decoded_parent[parent_capture_frame].astype(np.int16)
        )) < 20.0


def test_source_clock_uses_container_start_for_nonzero_start_identity(tmp_path: Path) -> None:
    source = tmp_path / "source-zero-start.mp4"
    shifted_source = tmp_path / "source-nonzero-start.mp4"
    output = tmp_path / "prepared-30fps.mp4"
    _write_clock_test_video(source, fps=30000.0 / 1001.0, frame_count=67)
    ffmpeg = resolve_ffmpeg_path()
    assert ffmpeg is not None
    result = subprocess.run(
        [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(source),
            "-map", "0:v:0", "-c", "copy", "-output_ts_offset", str(1.0 / 30.0),
            "-avoid_negative_ts", "disabled", str(shifted_source),
        ],
        check=False, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    trim_video(
        source_path=shifted_source, output_path=output, start_seconds=0.0,
        end_seconds=3.0, target_fps=30.0,
    )

    receipt = build_source_frame_clock(
        source_video_path=shifted_source, output_video_path=output,
        crop_start_seconds=0.0, crop_end_seconds=3.0, output_fps=30.0,
    )

    source_timestamps, _ = _read_decoded_frame_timestamps(
        shifted_source, video_role="shifted source",
    )
    assert receipt["sourcePtsVerification"]["originPtsSec"] == pytest.approx(
        source_timestamps[0], abs=1e-9,
    )
    assert source_timestamps[0] > 0.0
    assert receipt["outputPtsVerification"]["originPtsSec"] == pytest.approx(0.0, abs=1e-9)
    source_indices = [row["sourceFrameIndex"] for row in receipt["frames"]]
    assert source_indices == list(range(len(source_indices)))


def test_source_review_selection_resolves_samples_and_all_excluded_occurrences(
    tmp_path: Path,
) -> None:
    video = tmp_path / "selection.mp4"
    _write_clock_test_video(video, fps=25.0, frame_count=6)
    receipt = build_source_frame_clock(
        source_video_path=video, output_video_path=video,
        crop_start_seconds=0.0, crop_end_seconds=0.24, output_fps=25.0,
    )
    clock_path = source_frame_clock_path_for_video(video)
    write_source_frame_clock(receipt, output_path=clock_path)
    declaration = {
        "sourceSha256": receipt["sourceVideoSha256"],
        "childSha256": receipt["outputVideoSha256"],
        "clockSha256": hashlib.sha256(clock_path.read_bytes()).hexdigest(),
        "sourceIntervalHalfOpen": [0, 6],
        "reviewSourceFrames": [0, 2, 5],
        "reservedSourceFrames": [1, 4],
        "previouslyInspectedReservedFrames": [3],
    }
    split = tmp_path / "split.json"
    split.write_text(json.dumps(declaration), encoding="utf-8")

    split_sha = hashlib.sha256(split.read_bytes()).hexdigest()
    selection = load_source_review_selection(
        video_path=video, split_path=split, approved_split_sha256=split_sha,
    )

    assert selection.allowed_output_ordinals == (0, 2, 5)
    assert selection.excluded_output_ordinals == (1, 3, 4)
    assert selection.parent_interval_half_open == (0, 6)
    assert len(selection.selection_sha256) == 64
    with pytest.raises(TypeError):
        selection.samples[0]["outputFrameOrdinal"] = 99

    declaration["childSha256"] = "0" * 64
    split.write_text(json.dumps(declaration), encoding="utf-8")
    with pytest.raises(ValueError, match="childSha256"):
        load_source_review_selection(video_path=video, split_path=split, approved_split_sha256=hashlib.sha256(split.read_bytes()).hexdigest())


def test_source_review_selection_requires_trusted_digest_exclusions_and_unique_json_keys(
    tmp_path: Path,
) -> None:
    video = tmp_path / "selection-guard.mp4"
    _write_clock_test_video(video, fps=25.0, frame_count=4)
    receipt = build_source_frame_clock(
        source_video_path=video, output_video_path=video,
        crop_start_seconds=0.0, crop_end_seconds=0.16, output_fps=25.0,
    )
    clock_path = source_frame_clock_path_for_video(video)
    write_source_frame_clock(receipt, output_path=clock_path)
    declaration = {
        "sourceSha256": receipt["sourceVideoSha256"],
        "childSha256": receipt["outputVideoSha256"],
        "clockSha256": hashlib.sha256(clock_path.read_bytes()).hexdigest(),
        "sourceIntervalHalfOpen": [0, 4], "reviewSourceFrames": [0],
        "reservedSourceFrames": [], "previouslyInspectedReservedFrames": [],
    }
    split = tmp_path / "split-guard.json"
    raw = json.dumps(declaration).encode()
    split.write_bytes(raw)
    approved = hashlib.sha256(raw).hexdigest()
    assert load_source_review_selection(
        video_path=video, split_path=split, approved_split_sha256=approved,
    ).allowed_output_ordinals == (0,)
    with pytest.raises(ValueError, match="approved split digest"):
        load_source_review_selection(
            video_path=video, split_path=split, approved_split_sha256="0" * 64,
        )
    del declaration["reservedSourceFrames"]
    split.write_text(json.dumps(declaration), encoding="utf-8")
    with pytest.raises(ValueError, match="exclusion arrays"):
        load_source_review_selection(video_path=video, split_path=split, approved_split_sha256=hashlib.sha256(split.read_bytes()).hexdigest())
    split.write_text('{"reservedSourceFrames":[],"reservedSourceFrames":[2]}', encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate JSON key"):
        load_source_review_selection(video_path=video, split_path=split, approved_split_sha256=hashlib.sha256(split.read_bytes()).hexdigest())


def test_source_review_selection_rejects_excluded_or_ambiguous_parent_sample(
    tmp_path: Path, monkeypatch,
) -> None:
    video = tmp_path / "selection.mp4"
    _write_clock_test_video(video, fps=25.0, frame_count=4)
    receipt = build_source_frame_clock(
        source_video_path=video, output_video_path=video,
        crop_start_seconds=0.0, crop_end_seconds=0.16, output_fps=25.0,
    )
    clock_path = source_frame_clock_path_for_video(video)
    write_source_frame_clock(receipt, output_path=clock_path)
    declaration = {
        "sourceSha256": receipt["sourceVideoSha256"],
        "childSha256": receipt["outputVideoSha256"],
        "clockSha256": hashlib.sha256(clock_path.read_bytes()).hexdigest(),
        "sourceIntervalHalfOpen": [0, 4],
        "reviewSourceFrames": [1],
        "reservedSourceFrames": [1],
        "previouslyInspectedReservedFrames": [],
    }
    split = tmp_path / "split.json"
    split.write_text(json.dumps(declaration), encoding="utf-8")
    with pytest.raises(ValueError, match="conflicts"):
        load_source_review_selection(video_path=video, split_path=split, approved_split_sha256=hashlib.sha256(split.read_bytes()).hexdigest())

    declaration["reviewSourceFrames"] = [1]
    declaration["reservedSourceFrames"] = []
    split.write_text(json.dumps(declaration), encoding="utf-8")
    duplicated = deepcopy(receipt)
    duplicated["frames"][2]["sourceFrameIndex"] = 1
    monkeypatch.setattr(
        "exercise_motion_pkg.source_frame_clock._load_verified_source_frame_clock_snapshot",
        lambda *_args, **_kwargs: (duplicated, clock_path.read_bytes()),
    )
    with pytest.raises(ValueError, match="resolves to 2 child frames"):
        load_source_review_selection(video_path=video, split_path=split, approved_split_sha256=hashlib.sha256(split.read_bytes()).hexdigest())


def test_normalized_motion_rebinds_container_clock_paths_only_for_identical_receipt(tmp_path: Path) -> None:
    source = tmp_path / "source.mp4"
    output = tmp_path / "selected.mp4"
    _write_clock_test_video(source, fps=25.0, frame_count=3)
    shutil.copy2(source, output)
    receipt = build_source_frame_clock(
        source_video_path=source,
        output_video_path=output,
        crop_start_seconds=0.0,
        crop_end_seconds=3 / 25.0,
        output_fps=25.0,
    )
    clock_path = source_frame_clock_path_for_video(output)
    write_source_frame_clock(receipt, output_path=clock_path)
    motion_path = tmp_path / "normalized.json"
    container_receipt = {
        key: receipt[key]
        for key in ("sourceVideoSha256", "outputVideoSha256")
    }
    container_receipt.update({
        "sourceVideoPath": "/workspace/source.mp4",
        "outputVideoPath": "/workspace/selected.mp4",
    })
    frames = [{
        "inferenceFrameIndex": row["outputFrameIndex"],
        "sourceFrameIndex": row["sourceFrameIndex"],
        "sourceTimeSec": row["sourceTimeSec"],
    } for row in receipt["frames"]]
    motion_path.write_text(json.dumps({
        "frames": frames,
        "metadata": {"reconstruction": {"sourceFrameClock": container_receipt}},
    }), encoding="utf-8")

    assert _rebind_normalized_motion_source_frame_clock_paths(
        motion_path,
        source_frame_clock_path=clock_path,
        input_video_path=output,
    )
    rebound = json.loads(motion_path.read_text(encoding="utf-8"))[
        "metadata"]["reconstruction"]["sourceFrameClock"]
    assert rebound == {
        **container_receipt,
        "sourceVideoPath": receipt["sourceVideoPath"],
        "outputVideoPath": receipt["outputVideoPath"],
    }

    payload = json.loads(motion_path.read_text(encoding="utf-8"))
    payload["frames"][0]["sourceTimeSec"] += 0.01
    motion_path.write_text(json.dumps({
        **payload,
    }), encoding="utf-8")
    unchanged = motion_path.read_bytes()
    assert not _rebind_normalized_motion_source_frame_clock_paths(
        motion_path,
        source_frame_clock_path=clock_path,
        input_video_path=output,
    )
    assert motion_path.read_bytes() == unchanged


def test_recover_materialized_cut_clock_requires_exact_selection_and_verifies_exposures(
    tmp_path: Path,
) -> None:
    source = tmp_path / "parent.mp4"
    selected = tmp_path / "selected_segment.mp4"
    cv2 = pytest.importorskip("cv2")
    writer = cv2.VideoWriter(
        str(source), cv2.VideoWriter_fourcc(*"mp4v"), 30.0, (128, 64),
    )
    assert writer.isOpened()
    for index in range(120):
        frame = np.zeros((64, 128, 3), dtype=np.uint8)
        cv2.putText(frame, str(index), (4, 48), cv2.FONT_HERSHEY_SIMPLEX, 1.2,
                    (255, 255, 255), 2)
        writer.write(frame)
    writer.release()
    materialize_source_video_interval(
        source_path=source,
        output_path=selected,
        start_seconds=1.0,
        end_seconds=2.5,
    )
    clock_path = source_frame_clock_path_for_video(selected)
    clock_path.unlink()
    selection = {
        "selectedSegmentPath": str(selected.resolve()),
        "selectedSegmentSha256": hashlib.sha256(selected.read_bytes()).hexdigest(),
        "selectedSegmentMaterialization": "trimmed_source_window",
        "selectedSegmentSourceVideoPath": str(source.resolve()),
        "selectedSegmentSourceVideoSha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "selectedSegmentCropStartSeconds": 1.0,
        "selectedSegmentCropEndSeconds": 2.5,
    }

    recovered = recover_materialized_cut_clock(
        selection=selection,
        selected_video_path=selected,
    )

    assert recovered["sourceVideoSha256"] == selection["selectedSegmentSourceVideoSha256"]
    assert recovered["frames"][0]["sourceFrameIndex"] == 30
    assert recovered["frames"][-1]["sourceFrameIndex"] == 74
    relocated = tmp_path / "relocated-selected-copy.mp4"
    relocated.write_bytes(selected.read_bytes())
    relocated_recovery = recover_materialized_cut_clock(
        selection=selection,
        selected_video_path=relocated,
    )
    assert relocated_recovery["frames"] == recovered["frames"]
    relocated.write_bytes(relocated.read_bytes() + b"different bytes")
    with pytest.raises(ValueError, match="selected cut bytes"):
        recover_materialized_cut_clock(selection=selection, selected_video_path=relocated)
    selection["selectedSegmentSha256"] = "0" * 64
    with pytest.raises(ValueError, match="selected cut bytes"):
        recover_materialized_cut_clock(selection=selection, selected_video_path=selected)


def test_trimmed_timeline_mapping_separates_original_and_materialization_clocks(tmp_path):
    cv2 = pytest.importorskip("cv2")
    source = tmp_path / "source.mp4"
    chunk = tmp_path / "chunk.mp4"
    selected = tmp_path / "input" / "selected_segment.mp4"
    selected.parent.mkdir()
    writer = cv2.VideoWriter(str(source), cv2.VideoWriter_fourcc(*"mp4v"), 25, (128, 64))
    assert writer.isOpened()
    for index in range(720):
        frame = np.zeros((64, 128, 3), dtype=np.uint8)
        cv2.putText(frame, str(index), (4, 48), cv2.FONT_HERSHEY_SIMPLEX, 1.2,
                    (255, 255, 255), 2)
        writer.write(frame)
    writer.release()
    materialize_source_video_interval(
        source_path=source, output_path=chunk, start_seconds=27.56, end_seconds=28.36,
    )
    assert materialize_source_video_interval(
        source_path=chunk, output_path=selected, start_seconds=0.0, end_seconds=0.48,
    ) == "trimmed_source_window"
    selected_clock_path = source_frame_clock_path_for_video(selected)
    selected_clock = load_verified_source_frame_clock(selected_clock_path)
    motion_clock = load_verified_source_frame_clock(source_frame_clock_path_for_video(chunk))
    pose = {"sourceTimeOriginSec": 0.0, "frames": [{"sourceTimeSec": 0.0}]}
    selection = {
        "sourceVideoPath": str(source),
        "sourceVideoSha256": motion_clock["sourceVideoSha256"],
        "selectedSegmentSha256": selected_clock["outputVideoSha256"],
        "selectedSegmentMaterialization": "trimmed_source_window",
        "selectedSegmentSourceVideoPath": str(chunk),
        "selectedSegmentSourceVideoSha256": motion_clock["outputVideoSha256"],
        "selectedSegmentCropStartSeconds": 0.0,
        "selectedSegmentCropEndSeconds": 0.48,
        "selectedSpan": {"startSeconds": 0.0, "endSeconds": 0.48},
        "selectedSpanInOriginalSource": {"startSeconds": 27.56, "endSeconds": 28.04},
    }
    detection = tmp_path / "segment_detection"
    detection.mkdir()
    (detection / "exact_source_pose_reference.json").write_text(json.dumps({
        "sourceVideoSha256": selected_clock["outputVideoSha256"], "pose": pose,
    }), encoding="utf-8")

    def mapping(**overrides):
        (detection / "segment_selection.json").write_text(
            json.dumps({**selection, **overrides}), encoding="utf-8",
        )
        return verified_source_timeline_mapping(
            workspace=tmp_path, source_pose=pose, clock_receipt=motion_clock,
        )

    result = mapping()
    assert result is not None
    assert (result["selectedStartSeconds"], result["selectedEndSeconds"]) == (27.56, 28.04)
    assert result["nestedMaterialization"]["localStartSeconds"] == 0.0
    assert [row["parentSourceFrameIndex"] for row in result["selectedFrameLineage"]] == list(range(689, 701))
    for field in ("sourceVideoSha256", "selectedSegmentSourceVideoSha256", "selectedSegmentSha256"):
        assert mapping(**{field: "0" * 64}) is None
    assert mapping(selectedSpanInOriginalSource=selection["selectedSpan"]) is None

    # A bad exposure can still be a valid ancestor frame with coherent PTS.
    selected_clock["frames"][0].update(sourceFrameIndex=690, sourceTimeSec=690 / 25)
    write_source_frame_clock(selected_clock, output_path=selected_clock_path)
    assert mapping() is None


def test_source_exposure_crop_window_uses_selected_actual_exposures() -> None:
    identity = {
        "sourceVideoPath": "parent.mp4",
        "sourceVideoSha256": "a" * 64,
        "sourceFps": 30.0,
        "sourceOriginTimeSec": 0.0,
    }
    selected = {
        **identity,
        "outputFps": 30.0,
        "frames": [
            {"sourceTimeSec": frame / 30.0}
            for frame in range(60, 153)
        ],
    }
    inference = {
        **identity,
        "outputFps": 30.0,
        "frames": [
            {"sourceTimeSec": frame / 30.0}
            for frame in range(24, 192)
        ],
    }

    assert source_exposure_crop_window(selected, inference) == pytest.approx((1.2, 4.3))


@pytest.mark.parametrize("source_fps", [60.0, 59.94])
@pytest.mark.parametrize("selected_start_frame", [60, 61])
def test_source_exposure_crop_window_accounts_for_30fps_resampling(
    source_fps: float, selected_start_frame: int,
) -> None:
    identity = {
        "sourceVideoPath": "parent.mp4",
        "sourceVideoSha256": "b" * 64,
        "sourceFps": source_fps,
        "sourceOriginTimeSec": 0.0,
    }
    selected = {
        **identity,
        "outputFps": source_fps,
        "frames": [
            {"sourceTimeSec": frame / source_fps}
            for frame in range(selected_start_frame, selected_start_frame + 93)
        ],
    }
    inference_rows = []
    for index in range(180):
        ideal_time = 0.8 + index / 30.0
        source_index = int(math.floor(ideal_time * source_fps + 0.5))
        inference_rows.append({"sourceTimeSec": source_index / source_fps})
    inference = {**identity, "outputFps": 30.0, "frames": inference_rows}

    crop_start, crop_end = source_exposure_crop_window(selected, inference)
    selected_start = selected["frames"][0]["sourceTimeSec"]
    selected_end = selected["frames"][-1]["sourceTimeSec"]
    first_context_exposure = inference_rows[round(crop_start * 30)]["sourceTimeSec"]
    last_context_exposure = inference_rows[round(crop_end * 30) - 1]["sourceTimeSec"]
    tolerance = 0.51 / 30.0 + 0.51 / source_fps
    assert abs(first_context_exposure - selected_start) <= tolerance
    assert abs(last_context_exposure - selected_end) <= tolerance


def test_source_exposure_crop_window_rejects_interval_without_a_context_exposure() -> None:
    identity = {
        "sourceVideoPath": "parent.mp4",
        "sourceVideoSha256": "c" * 64,
        "sourceFps": 60.0,
        "sourceOriginTimeSec": 0.0,
    }
    selected = {
        **identity,
        "outputFps": 60.0,
        "frames": [{"sourceTimeSec": 1.01}, {"sourceTimeSec": 1.025}],
    }
    inference = {
        **identity,
        "outputFps": 30.0,
        "frames": [{"sourceTimeSec": 0.0}, {"sourceTimeSec": 1.0}, {"sourceTimeSec": 1.0333333333}],
    }

    with pytest.raises(ValueError, match="does not cover the selected source exposures"):
        source_exposure_crop_window(selected, inference)


def test_no_padding_path_recovers_parent_clock_before_normalization(tmp_path: Path) -> None:
    cv2 = pytest.importorskip("cv2")
    workspace = tmp_path / "candidate"
    source = tmp_path / "parent.mp4"
    selected = workspace / "input/selected_segment.mp4"
    selection_path = workspace / "segment_detection/segment_selection.json"
    pose_reference = workspace / "segment_detection/exact_source_pose_reference.json"
    source.parent.mkdir(parents=True, exist_ok=True)
    selected.parent.mkdir(parents=True)
    selection_path.parent.mkdir(parents=True)
    writer = cv2.VideoWriter(
        str(source), cv2.VideoWriter_fourcc(*"mp4v"), 30.0, (128, 64),
    )
    assert writer.isOpened()
    for index in range(120):
        frame = np.zeros((64, 128, 3), dtype=np.uint8)
        cv2.putText(frame, str(index), (4, 48), cv2.FONT_HERSHEY_SIMPLEX, 1.2,
                    (255, 255, 255), 2)
        writer.write(frame)
    writer.release()
    materialize_source_video_interval(
        source_path=source,
        output_path=selected,
        start_seconds=1.0,
        end_seconds=2.5,
    )
    source_frame_clock_path_for_video(selected).unlink()
    selection = {
        "selectedSegmentPath": str(selected.resolve()),
        "selectedSegmentSha256": hashlib.sha256(selected.read_bytes()).hexdigest(),
        "selectedSegmentMaterialization": "trimmed_source_window",
        "selectedSegmentSourceVideoPath": str(source.resolve()),
        "selectedSegmentSourceVideoSha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "selectedSegmentCropStartSeconds": 1.0,
        "selectedSegmentCropEndSeconds": 2.5,
        "selectedSpan": {"startSeconds": 1.0, "endSeconds": 2.5},
        "detectionSourceVideoPath": str(source.resolve()),
    }
    selection_path.write_text(json.dumps(selection), encoding="utf-8")
    pose_reference.write_text("{}", encoding="utf-8")

    prepared, crop_start, crop_end = prepare_reconstruction_inference_video(
        candidate_workspace=workspace,
        selected_video_path=selected,
        padding_seconds=0.0,
    )

    recovered = load_verified_source_frame_clock(
        source_frame_clock_path_for_video(prepared), expected_video_path=prepared,
    )
    assert prepared == selected
    assert (crop_start, crop_end) == (None, None)
    assert recovered["sourceVideoPath"] == str(source.resolve())
    assert recovered["frames"][0]["sourceFrameIndex"] == 30


def test_composed_clock_keeps_requested_bounds_separate_from_exact_exposures(
    tmp_path: Path,
) -> None:
    intermediate = tmp_path / "selected.mp4"
    normalized = tmp_path / "inference.mp4"
    upstream = {
        "schemaVersion": SOURCE_FRAME_CLOCK_SCHEMA_VERSION,
        "sourceVideoPath": str(tmp_path / "parent.mp4"),
        "sourceVideoSha256": "a" * 64,
        "sourceFps": 30.0,
        "sourceFrameCount": 1000,
        "sourceOriginTimeSec": 0.0,
        "outputVideoPath": str(intermediate),
        "outputVideoSha256": "b" * 64,
        "outputFps": 30.0,
        "outputFrameCount": 2,
        "cropStartSeconds": 7.01,
        "frames": [
            {"outputFrameIndex": 0, "sourceFrameIndex": 211, "sourceTimeSec": 7.04},
            {"outputFrameIndex": 1, "sourceFrameIndex": 212, "sourceTimeSec": 7.07},
        ],
    }
    downstream = {
        "schemaVersion": SOURCE_FRAME_CLOCK_SCHEMA_VERSION,
        "sourceVideoPath": str(intermediate),
        "sourceVideoSha256": "b" * 64,
        "sourceFps": 30.0,
        "sourceFrameCount": 2,
        "sourceOriginTimeSec": 0.0,
        "outputVideoPath": str(normalized),
        "outputVideoSha256": "c" * 64,
        "outputFps": 30.0,
        "outputFrameCount": 1,
        "cropStartSeconds": 0.25,
        "frames": [
            {"outputFrameIndex": 0, "sourceFrameIndex": 1, "sourceTimeSec": 0.25},
        ],
    }

    composed = compose_source_frame_clocks(upstream, downstream)

    assert composed["cropStartSeconds"] == pytest.approx(7.26)
    assert composed["frames"] == [
        {"outputFrameIndex": 0, "sourceFrameIndex": 212, "sourceTimeSec": 7.07},
    ]


def test_normalize_reconstruction_input_preserves_existing_parent_clock_on_noop(
    tmp_path: Path,
) -> None:
    source = tmp_path / "parent-30fps.mp4"
    selected = tmp_path / "candidate" / "input" / "selected_segment.mp4"
    selected.parent.mkdir(parents=True)
    _write_clock_test_video(source, fps=30.0)
    materialize_source_video_interval(
        source_path=source, output_path=selected,
        start_seconds=1.0, end_seconds=3.5,
    )
    clock_path = source_frame_clock_path_for_video(selected)
    clock_before = clock_path.read_bytes()
    before = load_verified_source_frame_clock(clock_path, expected_video_path=selected)
    assert before["sourceVideoPath"] == str(source.resolve())

    normalized = normalize_reconstruction_input_frame_rate(
        candidate_workspace=tmp_path / "candidate",
        selected_video_path=selected,
    )

    assert normalized == selected
    assert clock_path.read_bytes() == clock_before
    after = load_verified_source_frame_clock(clock_path, expected_video_path=selected)
    assert after["sourceVideoPath"] == str(source.resolve())
    assert after["frames"] == before["frames"]


@pytest.mark.parametrize("source_fps", [24.0, 25.0, 30000.0 / 1001.0])
def test_normalize_reconstruction_input_composes_transcode_clock_to_parent(
    tmp_path: Path, source_fps: float,
) -> None:
    source = tmp_path / f"parent-{source_fps}.mp4"
    selected = tmp_path / "candidate" / "input" / "selected_segment.mp4"
    selected.parent.mkdir(parents=True)
    _write_clock_test_video(source, fps=source_fps)
    materialize_source_video_interval(
        source_path=source, output_path=selected,
        start_seconds=0.8, end_seconds=3.6,
    )
    upstream = load_verified_source_frame_clock(
        source_frame_clock_path_for_video(selected), expected_video_path=selected,
    )
    assert abs(float(upstream["outputFps"]) - 30.0) > 0.01

    normalized = normalize_reconstruction_input_frame_rate(
        candidate_workspace=tmp_path / "candidate",
        selected_video_path=selected,
    )
    assert normalized != selected
    composed = load_verified_source_frame_clock(
        source_frame_clock_path_for_video(normalized), expected_video_path=normalized,
    )
    assert composed["sourceVideoPath"] == upstream["sourceVideoPath"]
    assert composed["sourceVideoSha256"] == upstream["sourceVideoSha256"]
    assert composed["outputVideoSha256"] != upstream["outputVideoSha256"]
    assert len(composed["frames"]) == read_basic_video_metadata(normalized).frame_count
    assert all(
        row["sourceTimeSec"] == pytest.approx(
            float(composed["sourceOriginTimeSec"])
            + int(row["sourceFrameIndex"]) / float(composed["sourceFps"]),
            abs=1e-6,
        )
        for row in composed["frames"]
    )
    if source_fps in {24.0, 25.0}:
        parent_indices = [row["sourceFrameIndex"] for row in composed["frames"]]
        assert len(set(parent_indices)) < len(parent_indices)

    direct = build_source_frame_clock(
        source_video_path=selected,
        output_video_path=normalized,
        crop_start_seconds=0.0,
        output_fps=30.0,
    )
    expected = compose_source_frame_clocks(upstream, direct)
    assert composed["frames"] == expected["frames"]


def test_paired_materialization_retains_last_required_exposure_with_next_actual_pts(tmp_path):
    cv2 = pytest.importorskip('cv2')
    if resolve_ffmpeg_path() is None:
        pytest.skip('FFmpeg is required for actual source materialization')
    from exercise_motion_pkg import bake_and_rank as b
    from exercise_motion_pkg.source_frame_clock import load_verified_source_frame_clock, source_frame_clock_path_for_video
    source = tmp_path / 'source.mp4'
    writer = cv2.VideoWriter(str(source), cv2.VideoWriter_fourcc(*'mp4v'), 5., (128, 64))
    assert writer.isOpened()
    for index in range(10):
        writer.write(np.full((64, 128, 3), index * 20, dtype=np.uint8))
    writer.release()
    candidate = {'candidateId': 'PAIR', 'startSeconds': 0., 'endSeconds': .8,
                 'chunking': {'completeMemberIntervals': [
                     {'startSeconds': 0., 'peakSeconds': .2, 'endSeconds': .4},
                     {'startSeconds': .4, 'peakSeconds': .6, 'endSeconds': .8}]}}
    output, status = b.materialize_source_cut_candidate_for_exact_validation(
        source_video_path=source, candidate=candidate, output_dir=tmp_path / 'selected')
    clock = load_verified_source_frame_clock(source_frame_clock_path_for_video(output), expected_video_path=output)
    assert [row['sourceFrameIndex'] for row in clock['frames']] == [0, 1, 2, 3, 4]
    metadata = json.loads((output.parent / 'materialization.json').read_text())
    assert metadata['endSeconds'] == metadata['logicalEndSeconds'] == .8
    assert metadata['materializedEndSeconds'] == 1.0
    assert metadata['stopFrameExclusive'] == 5
    assert candidate['endSeconds'] == .8 and status == 'computed'
    _, status = b.materialize_source_cut_candidate_for_exact_validation(
        source_video_path=source, candidate=candidate, output_dir=tmp_path / 'selected')
    assert status == 'reused'


def test_exact_validation_reuse_rejects_replaced_candidate_and_reuses_intact_cut(tmp_path):
    cv2 = pytest.importorskip('cv2')
    if resolve_ffmpeg_path() is None:
        pytest.skip('FFmpeg is required for actual source materialization')
    from exercise_motion_pkg import bake_and_rank as b
    from exercise_motion_pkg.source_frame_clock import (
        load_verified_source_frame_clock,
        source_frame_clock_path_for_video,
    )

    source = tmp_path / 'parent.mp4'
    writer = cv2.VideoWriter(str(source), cv2.VideoWriter_fourcc(*'mp4v'), 10., (128, 64))
    assert writer.isOpened()
    for index in range(40):
        frame = np.full((64, 128, 3), index * 6, dtype=np.uint8)
        writer.write(frame)
    writer.release()
    candidate = {'candidateId': 'REUSE', 'startSeconds': .5, 'endSeconds': 2.5}
    output_dir = tmp_path / 'selected'
    selected, status = b.materialize_source_cut_candidate_for_exact_validation(
        source_video_path=source, candidate=candidate, output_dir=output_dir)
    assert status == 'computed'
    assert len(load_verified_source_frame_clock(
        source_frame_clock_path_for_video(selected), expected_video_path=selected)['frames']) < 40

    # Replacing the child with its full parent leaves the old materialization
    # receipt in place; the fast path must not hand the replaced bytes onward.
    selected.write_bytes(source.read_bytes())
    repaired, status = b.materialize_source_cut_candidate_for_exact_validation(
        source_video_path=source, candidate=candidate, output_dir=output_dir)
    assert repaired == selected
    assert status == 'computed'
    clock = load_verified_source_frame_clock(
        source_frame_clock_path_for_video(repaired), expected_video_path=repaired)
    assert len(clock['frames']) < 40
    _, status = b.materialize_source_cut_candidate_for_exact_validation(
        source_video_path=source, candidate=candidate, output_dir=output_dir)
    assert status == 'reused'


@pytest.mark.parametrize("source_fps,start_seconds,end_seconds,target_fps", [
    (24.0, 1.137, 3.977, 30.), (25.0, 1.137, 3.977, 30.),
    (29.97, 1.137, 3.977, 30.), (24000.0 / 1001.0, 0.0, 3.977, 30.),
    (59.94, 1.137, 3.977, 30.), (25., .34, 2.28, None),
])
def test_source_clock_tracks_actual_ffmpeg_fps_filter_frames_with_trim_origin(
    tmp_path: Path, source_fps: float, start_seconds: float, end_seconds: float,
    target_fps: float | None,
) -> None:
    cv2 = pytest.importorskip("cv2")
    ffmpeg = resolve_ffmpeg_path()
    if ffmpeg is None:
        pytest.skip("FFmpeg is required to verify the production fps filter")

    source = tmp_path / f"source-{source_fps}.mp4"
    output = tmp_path / f"output-{source_fps}.mp4"
    writer = cv2.VideoWriter(
        str(source), cv2.VideoWriter_fourcc(*"mp4v"), source_fps, (128, 64),
    )
    assert writer.isOpened()
    for index in range(240):
        frame = np.empty((64, 128, 3), dtype=np.uint8)
        frame[:] = ((index * 67) % 256, (index * 113) % 256, (index * 181) % 256)
        cv2.putText(frame, str(index), (10, 45), cv2.FONT_HERSHEY_SIMPLEX, 1, (255, 255, 255), 2)
        writer.write(frame)
    writer.release()

    output_fps = source_fps if target_fps is None else target_fps
    # Actual production recipe, including native trims WITHOUT an fps filter.
    trim_video(
        source_path=source,
        output_path=output,
        start_seconds=start_seconds,
        end_seconds=end_seconds,
        target_fps=target_fps,
    )
    receipt = build_source_frame_clock(
        source_video_path=source,
        output_video_path=output,
        crop_start_seconds=start_seconds,
        crop_end_seconds=end_seconds,
        output_fps=output_fps,
        source_origin_seconds=12.5,
    )

    def decoded_frames(path: Path) -> list[np.ndarray]:
        capture = cv2.VideoCapture(str(path))
        assert capture.isOpened()
        frames = []
        while True:
            ok, frame = capture.read()
            if not ok:
                break
            frames.append(frame)
        capture.release()
        return frames

    source_frames = decoded_frames(source)
    output_frames = decoded_frames(output)
    assert len(output_frames) == receipt["outputFrameCount"]
    observed_indices = []
    for frame in output_frames:
        marker = frame[5:20, 5:20].mean(axis=(0, 1))
        source_markers = [candidate[5:20, 5:20].mean(axis=(0, 1)) for candidate in source_frames]
        distances = [float(np.linalg.norm(marker - candidate)) for candidate in source_markers]
        observed_indices.append(int(np.argmin(distances)))

    selected_indices = [frame["sourceFrameIndex"] for frame in receipt["frames"]]
    assert selected_indices == observed_indices
    assert selected_indices[0] == math.ceil(start_seconds * source_fps - 1e-7)
    assert receipt["frames"][0]["sourceTimeSec"] == pytest.approx(
        12.5 + selected_indices[0] / source_fps,
    )
    assert selected_indices == sorted(selected_indices)
    if source_fps in {24.0, 25.0} and output_fps > source_fps:
        assert any(left == right for left, right in zip(selected_indices, selected_indices[1:]))

    receipt_path = write_source_frame_clock(receipt, output_path=output.with_suffix(".clock.json"))
    verified = load_verified_source_frame_clock(receipt_path, expected_video_path=output)
    assert source_times_for_frame_ids(verified, [0, 1, len(selected_indices) - 1]) == pytest.approx([
        12.5 + selected_indices[0] / source_fps,
        12.5 + selected_indices[1] / source_fps,
        12.5 + selected_indices[-1] / source_fps,
    ])

    workspace = tmp_path / "candidate"
    cleaned_path = workspace / "cleaned" / "motion.cleaned.json"
    cleaned_path.parent.mkdir(parents=True)
    (workspace / "input").mkdir(parents=True)
    (workspace / "segment_detection").mkdir(parents=True)
    selected_video = workspace / "input" / "selected_segment.mp4"
    selected_video.write_bytes(output.read_bytes())
    write_source_frame_clock(receipt, output_path=output.with_suffix(".source_frame_clock.json"))
    selected_clock = build_source_frame_clock(
        source_video_path=source,
        output_video_path=selected_video,
        crop_start_seconds=start_seconds,
        crop_end_seconds=end_seconds,
        output_fps=output_fps,
        source_origin_seconds=12.5,
    )
    write_source_frame_clock(
        selected_clock,
        output_path=source_frame_clock_path_for_video(selected_video),
    )
    chosen_ids = [0, 1, len(selected_indices) - 1]
    retained_frames = [{
        "timeSec": frame_id / output_fps,
        "sourceTimeSec": frame_id / output_fps,
        "inferenceFrameIndex": frame_id,
        "joints": {"pelvis": [float(frame_id), 1.0, 0.0]},
    } for frame_id in chosen_ids]
    cleaned_path.write_text(json.dumps({
        "frames": retained_frames,
        "metadata": {
            "reconstruction": {"sourceFrameClock": {
                key: receipt[key] for key in (
                    "sourceVideoPath", "sourceVideoSha256", "outputVideoPath", "outputVideoSha256",
                )
            }},
            "structuralRefinement": {"sourceGuidedArticulation": {"cameraRegistration": {
                "available": True,
                "cameraImageTransform": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
            }}},
        },
    }), encoding="utf-8")
    source_pose = {
        "coordinateSpace": "pixel_xy",
        "imageWidth": 640,
        "imageHeight": 480,
        "sourceTimeOriginSec": 0.0,
        "frames": [
            {"sourceTimeSec": time_sec, "joints": {"pelvis": [100.0, 200.0]}}
            for time_sec in (0.0, 1.0)
        ],
    }
    selected_sha = hashlib.sha256(selected_video.read_bytes()).hexdigest()
    source_video_sha = hashlib.sha256(source.read_bytes()).hexdigest()
    (workspace / "segment_detection" / "segment_selection.json").write_text(json.dumps({
        "selectedSegmentPath": str(selected_video.resolve()),
        "selectedSegmentSha256": selected_sha,
        "sourceVideoPath": str(source.resolve()),
        "selectedSpanInOriginalSource": {
            "startSeconds": 12.5 + start_seconds,
            "endSeconds": 12.5 + start_seconds + len(selected_indices) / output_fps,
        },
    }), encoding="utf-8")
    (workspace / "segment_detection" / "exact_source_pose_reference.json").write_text(json.dumps({
        "sourceVideoSha256": selected_sha,
        "pose": source_pose,
    }), encoding="utf-8")
    camera_mapping = verified_source_timeline_mapping(
        workspace=workspace,
        source_pose=source_pose,
        clock_receipt=receipt,
    )
    assert camera_mapping is not None
    # Rebind the verified selected clock to an exact byte copy. Its raw JSON
    # digest changes, but the original verified receipt remains the lineage
    # authority only while every exposure row and clock field stays identical.
    original_selected_clock_path = source_frame_clock_path_for_video(selected_video)
    original_selected_clock_sha = hashlib.sha256(
        original_selected_clock_path.read_bytes()).hexdigest()
    copied_workspace = tmp_path / "candidate-relocated-copy"
    shutil.copytree(workspace, copied_workspace)
    copied_selected_video = copied_workspace / "input" / "selected_segment.mp4"
    rebound_clock_path = rebind_verified_clock_copy(
        source_video_path=selected_video,
        output_video_path=copied_selected_video,
        transform="test_byte_identical_workspace_copy",
        source_clock_path=original_selected_clock_path,
    )
    assert rebound_clock_path is not None
    copied_mapping = verified_source_timeline_mapping(
        workspace=copied_workspace, source_pose=source_pose, clock_receipt=receipt)
    assert copied_mapping is not None
    assert copied_mapping["selectedFrameClockReceiptSha256"] == original_selected_clock_sha
    copied_selection_path = copied_workspace / "segment_detection" / "segment_selection.json"
    previous_selection = copied_selection_path.read_text(encoding="utf-8")
    local_selection = json.loads(previous_selection)
    local_duration = len(selected_indices) / output_fps
    local_selection.update(
        selectedSegmentPath=str(copied_selected_video.resolve()),
        selectedSegmentMaterialization="source_copy_full_range",
        selectedSegmentSourceVideoPath=str(selected_video.resolve()),
        selectedSegmentSourceVideoSha256=selected_sha,
        selectedSegmentCropStartSeconds=0.0,
        selectedSegmentCropEndSeconds=local_duration,
        selectedSpanInOriginalSource={"startSeconds": 0.0, "endSeconds": local_duration},
    )
    copied_selection_path.write_text(json.dumps(local_selection), encoding="utf-8")
    local_mapping = verified_source_timeline_mapping(
        workspace=copied_workspace, source_pose=source_pose, clock_receipt=receipt)
    assert local_mapping is not None
    assert local_mapping["originSeconds"] == camera_mapping["originSeconds"]
    assert local_mapping["selectedFrameLineage"] == camera_mapping["selectedFrameLineage"]
    assert local_mapping["selectedFrameClockReceiptSha256"] == original_selected_clock_sha
    local_selection["selectedSegmentCropEndSeconds"] = 1.0 / output_fps
    copied_selection_path.write_text(json.dumps(local_selection), encoding="utf-8")
    assert verified_source_timeline_mapping(
        workspace=copied_workspace, source_pose=source_pose, clock_receipt=receipt) is None
    copied_selection_path.write_text(previous_selection, encoding="utf-8")
    copied_cleaned_path = copied_workspace / "cleaned" / "motion.cleaned.json"
    copied_cleaned = json.loads(copied_cleaned_path.read_text(encoding="utf-8"))
    copied_camera = copied_cleaned["metadata"]["structuralRefinement"][
        "sourceGuidedArticulation"]["cameraRegistration"]
    copied_camera["sourceTimelineMappingIdentity"] = source_timeline_mapping_identity(
        copied_mapping)
    copied_cleaned_path.write_text(json.dumps(copied_cleaned), encoding="utf-8")
    assert load_baked_source_camera_reference(copied_workspace, source_pose) is not None
    changed_clock = json.loads(rebound_clock_path.read_text(encoding="utf-8"))
    changed_row = changed_clock["frames"][len(changed_clock["frames"]) // 2]
    changed_row["sourceFrameIndex"] += 1
    changed_row["sourceTimeSec"] = (
        changed_clock["sourceOriginTimeSec"]
        + changed_row["sourceFrameIndex"] / changed_clock["sourceFps"])
    rebound_clock_path.write_text(json.dumps(changed_clock), encoding="utf-8")
    changed_lineage_mapping = verified_source_timeline_mapping(
        workspace=copied_workspace, source_pose=source_pose, clock_receipt=receipt)
    assert changed_lineage_mapping is not None
    assert changed_lineage_mapping["selectedFrameClockReceiptSha256"] != original_selected_clock_sha
    assert load_baked_source_camera_reference(copied_workspace, source_pose) is None
    # Discovery's original-video span is not the immediate materialization clock.
    selection_path = workspace / "segment_detection" / "segment_selection.json"
    selection = json.loads(selection_path.read_text(encoding="utf-8"))
    selection.update({"sourceVideoPath": str(tmp_path / "original-discovery-video.mp4"),
        "selectedSpanInOriginalSource": {"startSeconds": 100., "endSeconds": 110.},
        "selectedSegmentSourceVideoPath": str(source.resolve()),
        "selectedSegmentSourceVideoSha256": source_video_sha,
        "selectedSegmentCropStartSeconds": start_seconds})
    selection_path.write_text(json.dumps(selection), encoding="utf-8")
    camera_mapping = verified_source_timeline_mapping(
        workspace=workspace, source_pose=source_pose, clock_receipt=receipt)
    assert camera_mapping is not None
    assert camera_mapping['originSeconds'] == pytest.approx(12.5 + start_seconds)
    # The retained location is provenance; the copied selected video in this
    # workspace is still admitted only by its exact recorded content hash.
    selection['selectedSegmentPath'] = str(tmp_path / 'former-location' / 'selected_segment.mp4')
    selection_path.write_text(json.dumps(selection), encoding="utf-8")
    relocated_mapping = verified_source_timeline_mapping(
        workspace=workspace, source_pose=source_pose, clock_receipt=receipt)
    assert relocated_mapping is not None
    assert relocated_mapping['selectedSegmentSha256'] == selected_sha
    selection['selectedSegmentSha256'] = "0" * 64
    selection_path.write_text(json.dumps(selection), encoding="utf-8")
    assert verified_source_timeline_mapping(
        workspace=workspace, source_pose=source_pose, clock_receipt=receipt) is None
    selection['selectedSegmentSha256'] = selected_sha
    # Relocating identical parent bytes must preserve independently verified clocks.
    relocated_parent = tmp_path / "relocated-parent.mp4"
    relocated_parent.write_bytes(source.read_bytes())
    selection['selectedSegmentSourceVideoPath'] = str(relocated_parent.resolve())
    selection_path.write_text(json.dumps(selection), encoding="utf-8")
    camera_mapping = verified_source_timeline_mapping(
        workspace=workspace, source_pose=source_pose, clock_receipt=receipt)
    assert camera_mapping is not None
    assert camera_mapping["selectedFrameLineage"] == relocated_mapping["selectedFrameLineage"]
    assert camera_mapping["originSeconds"] == relocated_mapping["originSeconds"]
    assert camera_mapping["parentSourceSha256"] == source_video_sha
    relocated_parent.write_bytes(b"different source bytes")
    assert verified_source_timeline_mapping(
        workspace=workspace, source_pose=source_pose, clock_receipt=receipt) is None
    relocated_parent.write_bytes(source.read_bytes())
    mapped_pose, pipeline_mapping, timeline_error = _source_pose_on_motion_clock(
        source_pose,
        source_pose_reference_path=workspace / "segment_detection" / "exact_source_pose_reference.json",
        source_frame_clock_path=source_frame_clock_path_for_video(output),
        input_video_path=output,
    )
    assert timeline_error is None
    assert pipeline_mapping is not None
    assert [frame["sourceTimeSec"] for frame in mapped_pose["frames"]] == pytest.approx([
        camera_mapping["selectedFrameLineage"][0]["parentSourceTimeSec"],
        camera_mapping["selectedFrameLineage"][int(output_fps)]["parentSourceTimeSec"],
    ])
    cleaned_payload = json.loads(cleaned_path.read_text(encoding="utf-8"))
    camera_payload = cleaned_payload["metadata"]["structuralRefinement"][
        "sourceGuidedArticulation"]["cameraRegistration"]
    camera_payload["sourceTimelineMappingIdentity"] = source_timeline_mapping_identity(camera_mapping)
    cleaned_path.write_text(json.dumps(cleaned_payload), encoding="utf-8")
    camera_reference = load_baked_source_camera_reference(workspace, source_pose)
    assert camera_reference is not None
    annotated_pose = {**source_pose, "sourceVideoSha256": selected_sha}
    annotated_mapping = verified_source_timeline_mapping(
        workspace=workspace, source_pose=annotated_pose, clock_receipt=receipt)
    assert annotated_mapping["sourcePosePayloadSha256"] == camera_mapping["sourcePosePayloadSha256"]
    assert load_baked_source_camera_reference(workspace, annotated_pose) is not None
    assert verified_source_timeline_mapping(workspace=workspace,
        source_pose={**source_pose, "sourceVideoSha256": "0" * 64}, clock_receipt=receipt) is None
    for field in ("joints", "sourceTimeSec"):
        changed = deepcopy(annotated_pose)
        changed["frames"][0][field] = {"pelvis": [999., 200.]} if field == "joints" else .1
        assert load_baked_source_camera_reference(workspace, changed) is None
    assert camera_reference["sourceTimelineMapping"]["parentSourceSha256"] == source_video_sha
    assert camera_reference["sourceTimelineMapping"]["selectedStartSeconds"] == pytest.approx(
        12.5 + start_seconds,
    )
    first_selected_lineage = camera_reference["sourceTimelineMapping"]["selectedFrameLineage"][0]
    assert first_selected_lineage["selectedFrameIndex"] == 0
    assert first_selected_lineage["parentSourceFrameIndex"] == selected_indices[0]
    assert first_selected_lineage["parentSourceTimeSec"] == pytest.approx(
        12.5 + selected_indices[0] / source_fps,
    )
    if start_seconds:
        assert first_selected_lineage["parentSourceTimeSec"] != pytest.approx(
            camera_reference["sourceTimelineMapping"]["selectedStartSeconds"],
        )
    coordinate_frames = camera_reference["coordinateReference"]["frames"]
    assert [frame["sourceTimeSec"] for frame in coordinate_frames] == pytest.approx([
        receipt["frames"][frame_id]["sourceTimeSec"] for frame_id in chosen_ids
    ])
    assert [frame["timeSec"] for frame in coordinate_frames] == pytest.approx([
        frame_id / output_fps for frame_id in chosen_ids
    ])
    assert [frame["joints"] for frame in coordinate_frames] == [frame["joints"] for frame in retained_frames]
    camera_payload["sourceTimelineMappingIdentity"]["sourcePosePayloadSha256"] = "0" * 64
    cleaned_path.write_text(json.dumps(cleaned_payload), encoding="utf-8")
    assert load_baked_source_camera_reference(workspace, source_pose) is None


def test_materialized_non_aligned_cut_clock_uses_first_decoded_exposure(tmp_path: Path) -> None:
    cv2 = pytest.importorskip("cv2")
    if resolve_ffmpeg_path() is None:
        pytest.skip("FFmpeg is required to verify the production cut materializer")

    source = tmp_path / "source-ntsc.mp4"
    selected = tmp_path / "selected-segment.mp4"
    source_fps = 30000.0 / 1001.0
    writer = cv2.VideoWriter(
        str(source), cv2.VideoWriter_fourcc(*"mp4v"), source_fps, (64, 64),
    )
    assert writer.isOpened()
    for frame_index in range(400):
        frame = np.full((64, 64, 3), frame_index % 255, dtype=np.uint8)
        writer.write(frame)
    writer.release()

    requested_start, requested_end = 7.01, 10.11
    materialization = materialize_source_video_interval(
        source_path=source,
        output_path=selected,
        start_seconds=requested_start,
        end_seconds=requested_end,
    )
    assert materialization == "trimmed_source_window"
    receipt = load_verified_source_frame_clock(
        source_frame_clock_path_for_video(selected), expected_video_path=selected,
    )

    first = receipt["frames"][0]
    assert first["outputFrameIndex"] == 0
    assert first["sourceFrameIndex"] == 211
    assert first["sourceTimeSec"] == pytest.approx(
        211 / receipt["sourceFps"], abs=1e-7,
    )
    assert first["sourceTimeSec"] > requested_start
    assert len(receipt["frames"]) == read_basic_video_metadata(selected).frame_count
    assert receipt["frames"][-1]["sourceTimeSec"] > requested_end
    assert [row["sourceFrameIndex"] for row in receipt["frames"]] == list(
        range(211, 211 + len(receipt["frames"])),
    )

    copied_selected = tmp_path / "copied-selected-segment.mp4"
    shutil.copy2(selected, copied_selected)
    rebound_path = rebind_existing_source_frame_clock_for_video_copy(
        source_video_path=selected,
        output_video_path=copied_selected,
        transform="test_exact_video_copy",
    )
    assert rebound_path == source_frame_clock_path_for_video(copied_selected)
    rebound = load_verified_source_frame_clock(
        rebound_path,
        expected_video_path=copied_selected,
    )
    assert rebound["frames"] == receipt["frames"]

    changed_copy = tmp_path / "changed-selected-segment.mp4"
    shutil.copy2(selected, changed_copy)
    with changed_copy.open("ab") as stream:
        stream.write(b"changed")
    assert rebind_existing_source_frame_clock_for_video_copy(
        source_video_path=selected,
        output_video_path=changed_copy,
        transform="test_reject_nonidentical_video",
    ) is None
    assert not source_frame_clock_path_for_video(changed_copy).exists()


def test_full_source_copy_uses_verified_exposure_boundaries(tmp_path: Path) -> None:
    if resolve_ffmpeg_path() is None:
        pytest.skip("FFmpeg is required to verify source exposure boundaries")
    source = tmp_path / "source.mp4"
    _write_clock_test_video(source, fps=30.0, frame_count=10)
    source_sha = hashlib.sha256(source.read_bytes()).hexdigest()

    covered = tmp_path / "covered.mp4"
    # The decoded exposures are at 0.0 through 0.3. The logical end at 0.32
    # retains every exposure even though it precedes container duration 1/3.
    assert materialize_source_video_interval(
        source_path=source, output_path=covered,
        start_seconds=0.0, end_seconds=0.32,
    ) == "source_copy_full_range"
    assert hashlib.sha256(covered.read_bytes()).hexdigest() == source_sha

    last_exposure_boundary = tmp_path / "excludes_last.mp4"
    # The logical interval is half-open; an end equal to the last frame time
    # excludes that sample, so retaining the whole source file is unsafe.
    assert materialize_source_video_interval(
        source_path=source, output_path=last_exposure_boundary,
        start_seconds=0.0, end_seconds=0.3,
    ) == "trimmed_source_window"

    nonzero_start = tmp_path / "excludes_first.mp4"
    assert materialize_source_video_interval(
        source_path=source, output_path=nonzero_start,
        start_seconds=1.0 / 30.0, end_seconds=0.34,
    ) == "trimmed_source_window"

def test_scoped_clock_decode_reuse_checks_bytes_tools_and_returns_copies(tmp_path, monkeypatch):
    import exercise_motion_pkg.infrastructure.verified_frame_clock as clock

    video = tmp_path / 'video.bin'; video.write_bytes(b'original')
    tool = tmp_path / 'decoder.bin'; tool.write_bytes(b'decoder')
    monkeypatch.setattr(clock, 'resolve_ffprobe_path', lambda: str(tool))
    monkeypatch.setattr(clock, 'resolve_ffmpeg_path', lambda: None)
    calls = []

    @clock._reuse_decoded_clock_result
    def decode(path, *, video_role):
        calls.append((Path(path).read_bytes(), video_role))
        return [1, 2], .5

    with clock._verified_clock_decode_scope():
        rows, _ = decode(video, video_role='source')
        rows.append(3)
        assert decode(video, video_role='source')[0] == [1, 2]
        assert len(calls) == 1
        decode(video, video_role='output')
        assert len(calls) == 2
        video.write_bytes(b'changed')
        decode(video, video_role='source')
        assert len(calls) == 3
        tool.write_bytes(b'new-decoder')
        decode(video, video_role='source')
        assert len(calls) == 4
    decode(video, video_role='source')
    assert len(calls) == 5


def test_scoped_clock_reuse_still_rejects_changed_video_and_receipt(tmp_path):
    import exercise_motion_pkg.source_frame_clock as clock

    if resolve_ffmpeg_path() is None:
        pytest.skip('FFmpeg is required for clock verification')
    video = tmp_path / 'source.mp4'
    _write_clock_test_video(video, fps=25., frame_count=5)
    receipt = build_source_frame_clock(
        source_video_path=video, output_video_path=video,
        crop_start_seconds=0., crop_end_seconds=.2, output_fps=25.)
    path = write_source_frame_clock(receipt, output_path=source_frame_clock_path_for_video(video))
    original = video.read_bytes()
    with clock._verified_clock_decode_scope():
        first = load_verified_source_frame_clock(path, expected_video_path=video)
        first['frames'][0]['sourceTimeSec'] = 999.
        assert load_verified_source_frame_clock(path, expected_video_path=video)['frames'][0]['sourceTimeSec'] != 999.
        video.write_bytes(original + b'changed')
        with pytest.raises(ValueError, match='source identity'):
            load_verified_source_frame_clock(path, expected_video_path=video)
        video.write_bytes(original)
        altered = deepcopy(receipt)
        altered['frames'][0]['sourceTimeSec'] += .01
        write_source_frame_clock(altered, output_path=path)
        with pytest.raises(ValueError, match='exposure time'):
            load_verified_source_frame_clock(path, expected_video_path=video)


def test_scoped_clock_metadata_reuse_is_bound_to_video_and_decoder(tmp_path, monkeypatch):
    import exercise_motion_pkg.infrastructure.verified_frame_clock as clock
    import exercise_motion_pkg.infrastructure.video_primitives as video_utils

    video = tmp_path / 'video.bin'; video.write_bytes(b'original')
    decoder = tmp_path / 'ffprobe.bin'; decoder.write_bytes(b'decoder')
    monkeypatch.setattr(video_utils, 'resolve_ffprobe_path', lambda: str(decoder))
    calls = []

    def probe(path):
        calls.append(Path(path).read_bytes())
        return video_utils.BasicVideoMetadata(fps=30., frame_count=5, width=8, height=8)

    monkeypatch.setattr(video_utils, 'read_basic_video_metadata_with_ffprobe', probe)
    with clock._verified_clock_decode_scope():
        first = clock._read_verified_clock_metadata(video)
        assert clock._read_verified_clock_metadata(video) == first
        assert len(calls) == 1
        video.write_bytes(b'changed')
        clock._read_verified_clock_metadata(video)
        assert len(calls) == 2
        decoder.write_bytes(b'changed-decoder')
        clock._read_verified_clock_metadata(video)
        assert len(calls) == 3

    fallback_calls = []
    fallback = lambda path: fallback_calls.append(path) or video_utils.BasicVideoMetadata(30., 5, 8, 8)
    monkeypatch.setattr(clock, 'read_basic_video_metadata', fallback)
    monkeypatch.setattr(clock, '_ORIGINAL_BASIC_VIDEO_METADATA', fallback)
    monkeypatch.setattr(video_utils, 'read_basic_video_metadata_with_ffprobe', lambda path: None)
    with clock._verified_clock_decode_scope():
        clock._read_verified_clock_metadata(video)
        clock._read_verified_clock_metadata(video)
    assert len(fallback_calls) == 2


def test_source_clock_rejects_receipt_when_prepared_video_changes(tmp_path: Path) -> None:
    source = tmp_path / "source.mp4"
    output = tmp_path / "output.mp4"
    source.write_bytes(b"source")
    output.write_bytes(b"output")
    receipt_path = tmp_path / "clock.json"
    receipt_path.write_text(json.dumps({
        "schemaVersion": SOURCE_FRAME_CLOCK_SCHEMA_VERSION,
        "sourceVideoPath": str(source),
        "sourceVideoSha256": "bad",
        "outputVideoPath": str(output),
        "outputVideoSha256": "bad",
        "outputFrameCount": 0,
        "frames": [],
    }), encoding="utf-8")
    with pytest.raises(ValueError, match="source identity"):
        load_verified_source_frame_clock(receipt_path)


def test_source_clock_rejects_variable_frame_rate_source(tmp_path: Path) -> None:
    ffmpeg = resolve_ffmpeg_path()
    if ffmpeg is None:
        pytest.skip("FFmpeg is required to construct the variable-frame-rate fixture")
    video = tmp_path / "variable-rate.mp4"
    result = subprocess.run(
        [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
            "testsrc=size=64x64:rate=30:duration=1", "-vf",
            "setpts='N/(30*TB)+if(mod(N,2),0.01/TB,0)'", "-fps_mode", "vfr",
            "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast",
            "-g", "1", "-y", str(video),
        ],
        check=False, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr
    with pytest.raises(ValueError, match="variable-frame-rate|nominal FPS"):
        build_source_frame_clock(
            source_video_path=video,
            output_video_path=video,
            crop_start_seconds=0.0,
            output_fps=read_basic_video_metadata(video).fps,
        )


def test_source_clock_rejects_legacy_receipt_schema(tmp_path: Path) -> None:
    source = tmp_path / "source.mp4"
    output = tmp_path / "output.mp4"
    source.write_bytes(b"source")
    output.write_bytes(b"output")
    receipt_path = tmp_path / "legacy-clock.json"
    receipt_path.write_text(json.dumps({
        "schemaVersion": 1,
        "sourceVideoPath": str(source),
        "sourceVideoSha256": "unused",
        "outputVideoPath": str(output),
        "outputVideoSha256": "unused",
        "outputFrameCount": 0,
        "frames": [],
    }), encoding="utf-8")
    with pytest.raises(ValueError, match="unsupported source frame clock"):
        load_verified_source_frame_clock(receipt_path)
    with pytest.raises(ValueError, match="unverified legacy"):
        rebind_source_frame_clock(
            {"schemaVersion": 1}, output_video_path=output, transform="test",
        )


def test_source_clock_survives_motion_io_cleanup_structural_repair_and_preview(tmp_path: Path) -> None:
    names = ["pelvis", "left_ankle", "left_foot", "right_ankle", "right_foot"]
    frames = []
    for index in range(5):
        frames.append(MotionFrame(
            time_sec=index / 30.0,
            source_time_sec=10.0 + index / 29.97,
            source_frame_index=300 + index,
            inference_frame_index=index,
            joints={
                "pelvis": (index * 0.1, 1.0, 0.0),
                "left_ankle": (0.0, 0.1, 0.0),
                "left_foot": (0.2, 0.1, 0.0),
                "right_ankle": (0.2, 0.1, 0.0),
                "right_foot": (0.4, 0.1, 0.0),
            },
        ))
    original = MotionClip(fps=30.0, joint_names=names, frames=frames)
    path = tmp_path / "motion.json"
    save_motion_json(path, original)
    loaded = load_motion_json(path)
    cleaned, start_trim, end_trim = trim_static_edges(loaded, motion_threshold=0.01, padding_frames=0)
    assert start_trim == 1 and end_trim == 0
    refined, _ = stabilize_distal_foot_heading(cleaned)
    assert [frame.inference_frame_index for frame in refined.frames] == [1, 2, 3, 4]

    baked = _build_wear_transformed_frames(
        active_frames=refined.frames,
        root_joint="pelvis",
        active_root_anchor=None,
        auto_alignment=[],
        lock_y_drift=False,
        lock_root_translation=False,
    )
    assert [frame["sourceFrameIndex"] for frame in baked] == [301, 302, 303, 304]
    assert [frame["sourceTimeSec"] for frame in baked] == pytest.approx([
        10.0 + index / 29.97 for index in range(1, 5)
    ])
    assert [frame["timeSec"] for frame in baked] == pytest.approx([0.0, 1 / 30, 2 / 30, 3 / 30])


def test_camera_placement_pairs_coordinate_reference_on_native_source_clock() -> None:
    joint_names = (
        "left_shoulder", "right_shoulder", "left_elbow", "right_elbow",
        "left_wrist", "right_wrist", "left_hip", "right_hip",
        "left_knee", "right_knee", "left_ankle", "right_ankle", "pelvis",
    )
    base = {
        "pelvis": (0.0, 0.0, 0.0),
        "left_shoulder": (-0.3, 0.6, 0.0), "right_shoulder": (0.3, 0.6, 0.0),
        "left_elbow": (-0.5, 0.4, 0.0), "right_elbow": (0.5, 0.4, 0.0),
        "left_wrist": (-0.6, 0.2, 0.0), "right_wrist": (0.6, 0.2, 0.0),
        "left_hip": (-0.2, -0.1, 0.0), "right_hip": (0.2, -0.1, 0.0),
        "left_knee": (-0.2, -0.5, 0.0), "right_knee": (0.2, -0.5, 0.0),
        "left_ankle": (-0.2, -0.9, 0.0), "right_ankle": (0.2, -0.9, 0.0),
    }
    source_frames = []
    coordinate_frames = []
    motion_frames = []
    native_indices = (0, 1, 1, 2)
    for index in range(4):
        source_time = 6.0 + native_indices[index] / 29.97
        joints = dict(base)
        joints["left_wrist"] = (-0.6, 0.2, index * 0.12)
        source_frames.append({
            "sourceTimeSec": source_time,
            "joints": {name: [point[0], point[1]] for name, point in joints.items()},
        })
        coordinate_frames.append({
            "timeSec": index / 30.0,
            "sourceTimeSec": source_time,
            "inferenceFrameIndex": index,
            "joints": {name: list(point) for name, point in joints.items()},
        })
        translation = (index * 0.03, 0.0, 0.0)
        placed = {name: [point[0] + translation[0], point[1], point[2]]
                  for name, point in joints.items()}
        motion_frames.append({
            "timeSec": index / 30.0,
            "sourceTimeSec": source_time,
            "inferenceFrameIndex": index,
            "cameraPlacementReferenceJoints": placed,
        })
    source = {
        "coordinateSpace": "pixel_xy", "imageWidth": 640, "imageHeight": 480,
        "frames": source_frames,
    }
    motion = {"frames": motion_frames, "sourcePoseCameraReference": {
        "sourcePose": source,
        "coordinateReference": {"frames": coordinate_frames},
    }}

    placement = materialized_camera_placement_transform(source, motion)
    assert placement["available"], placement
    assert placement["scale"] == pytest.approx(1.0)
    assert placement["maximumError"] < 1e-9

    source["sourceTimeOriginSec"] = 0.0
    for frame in source["frames"]:
        frame["sourceTimeSec"] -= 6.0
    parent_times = [frame["sourceTimeSec"] for frame in coordinate_frames]
    for index, frame in enumerate(source["frames"]):
        frame["sourceTimeSec"] = index / 30.0
    motion["sourcePoseCameraReference"]["sourceTimelineMapping"] = {
        "schemaVersion": 1,
        "verified": True,
        "mappingKind": "selected_segment_to_parent_source",
        "selectedSegmentSha256": "a" * 64,
        "parentSourceSha256": "b" * 64,
        "selectedStartSeconds": 6.0,
        "selectedFrameClockReceiptSha256": "c" * 64,
        "selectedOutputFps": 30.0,
        "selectedFrameCount": len(parent_times),
        "selectedFrameLineage": [{
            "selectedFrameIndex": index,
            "selectedFrameTimeSec": index / 30.0,
            "parentSourceFrameIndex": native_indices[index],
            "parentSourceTimeSec": parent_times[index],
        } for index in range(len(parent_times))],
        "sourcePosePayloadSha256": _canonical_source_pose_sha256(source),
    }
    cropped_motion = {**motion, "frames": motion_frames[1:]}
    selected = source_pose_reference_for_motion(source, cropped_motion)
    assert len(selected["frames"]) < len(source["frames"])
    assert materialized_camera_placement_transform(selected, cropped_motion)["available"]

    changed = deepcopy(selected)
    changed["frames"][0]["joints"]["left_wrist"][0] += 0.1
    rejected = materialized_camera_placement_transform(changed, cropped_motion)
    assert rejected["available"] is False
    assert rejected["reason"] == "source_camera_evidence_mismatch"


def test_camera_placement_reports_invalid_source_pose_identity_without_crashing() -> None:
    motion = {
        "frames": [{"timeSec": 0.0, "joints": {}}],
        "sourcePoseCameraReference": {
            "sourcePose": {"frames": []},
            "sourceTimelineMapping": {"schemaVersion": 1, "verified": True},
        },
    }

    placement = materialized_camera_placement_transform(None, motion)

    assert placement["available"] is False
    assert placement["reason"] == "source_timeline_mapping_or_pose_identity_mismatch"
    assert placement["sourceFrameCount"] == 0
    assert placement["motionFrameCount"] == 1


def test_selected_cut_pose_clock_rebases_only_with_hash_bound_parent_mapping() -> None:
    source = {
        "coordinateSpace": "pixel_xy",
        "imageWidth": 640,
        "imageHeight": 480,
        "sourceTimeOriginSec": 0.0,
        "frames": [
            {"sourceTimeSec": time, "joints": {"pelvis": [100.0 + time, 200.0]}}
            for time in (0.0, 0.5, 1.0)
        ],
    }
    mapping = {
        "schemaVersion": 1,
        "verified": True,
        "mappingKind": "selected_segment_to_parent_source",
        "selectedSegmentSha256": "a" * 64,
        "parentSourceSha256": "b" * 64,
        "selectedStartSeconds": 2.0,
        "selectedFrameClockReceiptSha256": "c" * 64,
        "selectedOutputFps": 2.0,
        "selectedFrameCount": 3,
        "selectedFrameLineage": [
            {"selectedFrameIndex": 0, "selectedFrameTimeSec": 0.0,
             "parentSourceFrameIndex": 50, "parentSourceTimeSec": 2.5},
            {"selectedFrameIndex": 1, "selectedFrameTimeSec": 0.5,
             "parentSourceFrameIndex": 60, "parentSourceTimeSec": 3.0},
            {"selectedFrameIndex": 2, "selectedFrameTimeSec": 1.0,
             "parentSourceFrameIndex": 70, "parentSourceTimeSec": 3.5},
        ],
        "sourcePosePayloadSha256": _canonical_source_pose_sha256(source),
    }
    motion = {
        "frames": [
            {"timeSec": 0.0, "sourceTimeSec": 2.5, "joints": {}},
            {"timeSec": 0.5, "sourceTimeSec": 3.0, "joints": {}},
        ],
        "sourcePoseCameraReference": {
            "sourceTimelineMapping": mapping,
            "sourcePose": source,
        },
    }

    selected = source_pose_reference_for_motion(source, motion)
    assert _canonical_source_pose_sha256({**source, "sourceVideoSha256": "a" * 64}) == _canonical_source_pose_sha256(source)
    annotated = source_pose_reference_for_motion({**source, "sourceVideoSha256": "a" * 64}, motion)
    assert annotated['frames'] == selected['frames']
    wrong_video = source_pose_reference_for_motion({**source, "sourceVideoSha256": "0" * 64}, motion)
    assert wrong_video['frames'] == []
    assert wrong_video['sourcePoseTimelineError'] == 'source_timeline_mapping_identity_invalid'

    assert [frame["sourceTimeSec"] for frame in selected["frames"]] == [2.5, 3.0]
    assert selected["sourceTimeOriginSec"] == pytest.approx(2.5)
    assert source_comparison_time(selected, motion["frames"][0]) == pytest.approx(0.0)

    wrong_pose = {**source, "frames": [dict(source["frames"][0]), *source["frames"][1:]]}
    wrong_pose["frames"][0]["joints"] = {"pelvis": [999.0, 200.0]}
    rejected = source_pose_reference_for_motion(wrong_pose, motion)
    assert rejected["frames"] == []
    assert rejected["sourcePoseTimelineError"] == "source_timeline_pose_identity_mismatch"

    unverified_motion = {
        **motion,
        "sourcePoseCameraReference": {
            **motion["sourcePoseCameraReference"],
            "sourceTimelineMapping": {**mapping, "verified": False},
        },
    }
    unresolved = source_pose_reference_for_motion(source, unverified_motion)
    assert unresolved["frames"] == []
    assert unresolved["sourcePoseTimelineError"] == "source_timeline_mapping_unverified"


def test_browser_bake_preserves_native_clock_and_identity_for_cropped_duplicate_exposures(
    tmp_path: Path,
) -> None:
    playwright_module = pytest.importorskip("playwright.sync_api")
    from exercise_motion_pkg import bake_and_rank as bake_and_rank_module
    from exercise_motion_pkg import preview as preview_module

    native_indices = [62, 63, 63, 63, 64, 65]
    inference_indices = [38, 39, 40, 41, 42, 43]
    source_origin = 4.25
    joint_names = ["pelvis", "left_wrist"]
    frames = []
    wear_frames = []
    for index, (native_index, inference_index) in enumerate(zip(native_indices, inference_indices)):
        time_sec = index / 30.0
        source_time_sec = source_origin + native_index / 24.0
        wrist = [index * 0.1, 0.5, 0.0]
        joints = {"pelvis": [0.0, 1.0, 0.0], "left_wrist": wrist}
        frames.append(MotionFrame(
            time_sec=time_sec,
            source_time_sec=source_time_sec,
            source_frame_index=native_index,
            inference_frame_index=inference_index,
            joints={name: tuple(point) for name, point in joints.items()},
        ))
        wear_frame = {
            "frameIndex": index,
            "timeSec": time_sec,
            "sourceTimeSec": source_time_sec,
            "sourceFrameIndex": native_index,
            "inferenceFrameIndex": inference_index,
            "joints": joints,
            "sourceJoints": joints,
        }
        if index == 3:
            wear_frame["syntheticLoopBridge"] = True
        wear_frames.append(wear_frame)

    clip = MotionClip(
        fps=30.0,
        joint_names=joint_names,
        frames=frames,
        metadata={"bakedWearPayload": {
            "fps": 30.0,
            "frameCount": len(wear_frames),
            "jointNames": joint_names,
            "frames": wear_frames,
            "selectedPreviewSettings": {},
            "wearDisplay": {},
        }},
    )
    selected_start = source_origin + native_indices[0] / 24.0
    selected_video_sha = "a" * 64
    support_evidence = {
        "source": "exact_selected_source_video_yolo_pose",
        "sourceVideoSha256": selected_video_sha,
        "contacts": [
            {"jointName": "left_foot", "contactState": "full_sole", "startRatio": 0.2,
             "endRatio": 1.0, "supportKind": "observed_foot_patch"},
            {"jointName": "right_foot", "contactState": "full_sole", "startRatio": 0.0,
             "endRatio": 1.0, "supportKind": "observed_foot_patch"},
        ],
        "footPatchEvidence": {
            "sourceVideoSha256": selected_video_sha,
            "sourceTimeBasis": "absolute_source_video",
            "sourceTimeOriginSec": 0.0,
            "sourceStartTimeSec": 0.0,
                "sourceEndTimeSec": 5.0 / 30.0,
                "sourceTimesSec": [index / 30.0 for index in range(6)],
                "sourceFps": 30.0,
            "sourceFrameCount": 6,
            "contacts": [],
            "feet": {
                "left": {"states": ["unknown", "full_sole", "full_sole", "full_sole", "full_sole", "full_sole"]},
                "right": {"states": ["full_sole"] * 6},
            },
        },
    }
    timeline_mapping = {
        "schemaVersion": 1,
        "verified": True,
        "mappingKind": "selected_segment_to_parent_source",
        "selectedSegmentSha256": selected_video_sha,
        "parentSourceSha256": "b" * 64,
        "selectedFrameClockReceiptSha256": "d" * 64,
        "selectedStartSeconds": selected_start,
        "parentSourceFps": 24.0,
        "selectedOutputFps": 30.0,
        "selectedFrameCount": len(native_indices),
        "selectedFrameLineage": [{
            "selectedFrameIndex": index,
            "selectedFrameTimeSec": index / 30.0,
            "parentSourceFrameIndex": native_index,
            "parentSourceTimeSec": source_origin + native_index / 24.0,
        } for index, native_index in enumerate(native_indices)],
        "sourcePosePayloadSha256": "c" * 64,
    }
    clip.metadata["bakedWearPayload"]["sourcePoseCameraReference"] = {
        "sourceTimelineMapping": timeline_mapping,
    }
    html_path = tmp_path / "native-clock-preview.html"
    preview_module.write_preview_html(
        html_path,
        clip,
        title="native-clock-preview",
        three_module_path=preview_module.ensure_three_module_asset(),
    )

    with playwright_module.sync_playwright() as playwright:
        browser = bake_and_rank_module.launch_chromium_browser(playwright)
        page = browser.new_page(viewport={"width": 960, "height": 540})
        page.goto(html_path.resolve().as_uri())
        page.wait_for_function("() => window.exerciseMotionAutomation != null")
        baked = page.evaluate("""({ supportEvidence }) => window.exerciseMotionAutomation.bakeFrameRange(1, 5, {
            fixedRoot: false,
            autoWorldAlignment: false,
            lockYDrift: false,
            lockPlantedFeet: false,
            lockPlantedHands: false,
            playbackSpeed: 1,
            sourceFootSupportEvidence: supportEvidence,
        })""", {"supportEvidence": support_evidence})
        browser.close()

    expected_indices = [63, 63, None, 64, 65]
    expected_inference = [39, 40, None, 42, 43]
    expected_times = [source_origin + 63 / 24.0, source_origin + 63 / 24.0,
                      None, source_origin + 64 / 24.0, source_origin + 65 / 24.0]
    assert [frame.get("sourceFrameIndex") for frame in baked["frames"]] == expected_indices
    assert [frame.get("inferenceFrameIndex") for frame in baked["frames"]] == expected_inference
    for frame, expected_time in zip(baked["frames"], expected_times):
        if expected_time is None:
            assert "sourceTimeSec" not in frame
        else:
            assert frame["sourceTimeSec"] == pytest.approx(expected_time)
    assert [frame["timeSec"] for frame in baked["frames"]] == pytest.approx([0.0, 1 / 30, 2 / 30, 3 / 30, 4 / 30])
    assert baked["frames"][2]["syntheticLoopBridge"] is True
    assert baked["frames"][2]["sourceJoints"] is None
    assert baked["loop"]["sourceStartFrame"] == 63
    assert baked["loop"]["sourceEndFrame"] == 65
    assert baked["loop"]["sourceStartTimeSec"] == pytest.approx(expected_times[0])
    assert baked["loop"]["sourceEndTimeSec"] == pytest.approx(expected_times[-1])
    assert baked["frames"][0]["sourceJoints"]["left_wrist"] != baked["frames"][1]["sourceJoints"]["left_wrist"]
    support = baked["selectedPreviewSettings"]["sourceFootSupportEvidence"]
    assert support["previewCrop"]["sourceTimelineMapping"] == "verified_selected_cut_to_parent"
    assert [contact["startFrame"] for contact in support["contacts"]] == [0, 0]
    assert support["footPatchEvidence"]["sourceTimesSec"] == [index / 30.0 for index in range(6)]
    assert support["footPatchEvidence"]["feet"]["left"]["states"] == [
        "unknown", "full_sole", "full_sole", "full_sole", "full_sole", "full_sole",
    ]
    assert support["footPatchEvidence"]["feet"]["right"]["states"] == ["full_sole"] * 6


def test_source_comparison_uses_motion_frame_native_clock_not_playback_time():
    source_pose = {"sourceTimeOriginSec": 2.0}
    frame = MotionFrame(
        time_sec=0.5,
        joints={"pelvis": (0.0, 0.0, 0.0)},
        source_time_sec=2.7,
        source_frame_index=81,
    )
    assert source_comparison_time(source_pose, frame) == pytest.approx(0.7)
    mapped = {
        **source_pose,
        "_sourceTimelineMappingApplied": {
            "selectedSegmentSha256": "a" * 64,
            "parentSourceSha256": "b" * 64,
            "selectedFrameClockReceiptSha256": "c" * 64,
            "sourcePosePayloadSha256": "d" * 64,
        },
    }
    missing_native_time = MotionFrame(
        time_sec=0.5,
        joints={"pelvis": (0.0, 0.0, 0.0)},
    )
    assert math.isinf(source_comparison_time(mapped, missing_native_time))
    assert source_comparison_time(source_pose, missing_native_time) == pytest.approx(0.5)
    assert pose_frames_for_source_comparison(mapped, {
        "frames": [{"timeSec": 0.5, "joints": {"pelvis": [0.0, 0.0, 0.0]}}],
        "sourcePoseCameraReference": {"sourceTimelineMapping": {"verified": True}},
    }) == []
    assert len(pose_frames_for_source_comparison(source_pose, {
        "frames": [{"timeSec": 0.5, "joints": {"pelvis": [0.0, 0.0, 0.0]}}],
    })) == 1


def test_prepare_input_video_rebinds_clock_through_byte_identical_sanitizer_copy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if resolve_ffmpeg_path() is None:
        pytest.skip("FFmpeg is required to verify the prepared-video copy path")

    parent_video = tmp_path / "parent.mp4"
    _write_clock_test_video(parent_video, fps=30.0, frame_count=120)
    candidate = tmp_path / "candidate"
    selected_video = candidate / "input" / "selected_segment.mp4"
    selected_video.parent.mkdir(parents=True)
    materialize_source_video_interval(
        source_path=parent_video,
        output_path=selected_video,
        start_seconds=0.713,
        end_seconds=2.8,
    )
    source_clock_path = source_frame_clock_path_for_video(selected_video)
    selected_clock = load_verified_source_frame_clock(
        source_clock_path,
        expected_video_path=selected_video,
    )
    pose = {
        "coordinateSpace": "normalized_image_xy",
        "imageWidth": 64,
        "imageHeight": 64,
        "sourceTimeOriginSec": 0.0,
        "frames": [
            {"sourceTimeSec": time_sec, "joints": {"pelvis": [0.5, 0.5]}}
            for time_sec in (0.0, 0.5, 1.0, 1.5)
        ],
    }
    segment_dir = candidate / "segment_detection"
    segment_dir.mkdir(parents=True)
    (segment_dir / "segment_selection.json").write_text(json.dumps({
        "selectedSegmentPath": str(selected_video.resolve()),
        "selectedSegmentSha256": hashlib.sha256(selected_video.read_bytes()).hexdigest(),
        "sourceVideoPath": str(parent_video.resolve()),
        "selectedSpanInOriginalSource": {"startSeconds": 0.713, "endSeconds": 2.8},
    }), encoding="utf-8")
    source_pose_reference_path = segment_dir / "exact_source_pose_reference.json"
    source_pose_reference_path.write_text(json.dumps({
        "sourceVideoSha256": hashlib.sha256(selected_video.read_bytes()).hexdigest(),
        "pose": pose,
    }), encoding="utf-8")

    def byte_identical_sanitize(path: Path) -> Path:
        from exercise_motion_pkg.youtube_sanitization import _propagate_sanitized_video_source_clock

        sanitized = path.with_name(f"{path.stem}_sanitized{path.suffix}")
        shutil.copy2(path, sanitized)
        _propagate_sanitized_video_source_clock(path, sanitized)
        return sanitized

    monkeypatch.setattr(
        "exercise_motion_pkg.pipeline.sanitize_video_for_processing",
        byte_identical_sanitize,
    )
    generation_workspace = tmp_path / "generation"
    paths = PipelinePaths.create(generation_workspace, "squat")
    prepared_video = prepare_input_video(
        GenerateRequest(
            exercise_slug="squat",
            workspace=generation_workspace,
            video_path=selected_video,
            source_frame_clock_path=source_clock_path,
        ),
        paths,
    )
    prepared_clock_path = source_frame_clock_path_for_video(prepared_video)
    prepared_clock = load_verified_source_frame_clock(
        prepared_clock_path,
        expected_video_path=prepared_video,
    )
    assert prepared_video != selected_video
    assert prepared_clock["frames"] == selected_clock["frames"]
    assert prepared_clock["sourceVideoSha256"] == selected_clock["sourceVideoSha256"]
    assert prepared_clock["outputVideoSha256"] == selected_clock["outputVideoSha256"]
    assert prepared_clock["timelinePreservingTransform"] == "sanitize_downloaded_video_copy"

    mapped_pose, mapping, error = _source_pose_on_motion_clock(
        pose,
        source_pose_reference_path=source_pose_reference_path,
        source_frame_clock_path=prepared_clock_path,
        input_video_path=prepared_video,
    )
    assert error is None
    assert mapping is not None
    assert [frame["sourceTimeSec"] for frame in mapped_pose["frames"]] == pytest.approx([
        frame["parentSourceTimeSec"]
        for frame in mapping["selectedFrameLineage"]
        if frame["selectedFrameTimeSec"] in {0.0, 0.5, 1.0, 1.5}
    ])


def test_sanitizer_reencode_preserves_verified_source_clock_by_decoded_pts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if resolve_ffmpeg_path() is None:
        pytest.skip("FFmpeg is required to verify sanitizer transcode clock propagation")

    parent_video = tmp_path / "parent-2997.mp4"
    selected_video = tmp_path / "input" / "selected_segment.mp4"
    selected_video.parent.mkdir(parents=True)
    _write_clock_test_video(parent_video, fps=30000.0 / 1001.0, frame_count=120)
    materialize_source_video_interval(
        source_path=parent_video,
        output_path=selected_video,
        start_seconds=0.713,
        end_seconds=2.8,
    )
    selected_clock = load_verified_source_frame_clock(
        source_frame_clock_path_for_video(selected_video),
        expected_video_path=selected_video,
    )
    from exercise_motion_pkg.youtube_sanitization import _run_ffmpeg as original_run_ffmpeg

    def require_reencode(args: list[str]) -> tuple[int, str]:
        if "copy" in args:
            return 1, "test forces the sanitizer re-encode path"
        return original_run_ffmpeg(args)

    monkeypatch.setattr("exercise_motion_pkg.youtube_sanitization._run_ffmpeg", require_reencode)
    sanitized_video = sanitize_downloaded_video(selected_video)
    assert sanitized_video != selected_video
    assert sanitized_video.is_file()
    assert hashlib.sha256(sanitized_video.read_bytes()).hexdigest() != selected_clock["outputVideoSha256"]

    sanitized_clock = load_verified_source_frame_clock(
        source_frame_clock_path_for_video(sanitized_video),
        expected_video_path=sanitized_video,
    )
    assert sanitized_clock["sourceVideoPath"] == selected_clock["sourceVideoPath"]
    assert sanitized_clock["sourceVideoSha256"] == selected_clock["sourceVideoSha256"]
    assert sanitized_clock["frames"] == selected_clock["frames"]
    assert sanitized_clock["timelinePreservingTransform"] == (
        "sanitize_downloaded_video_reencode_exact_decoded_pts"
    )
    assert sanitized_clock["transcodePtsProof"]["method"] == "decoded_frame_pts_and_order"
    assert sanitized_clock["transcodePtsProof"]["maximumRelativePtsErrorSec"] <= (
        sanitized_clock["transcodePtsProof"]["toleranceSec"]
    )


def test_exact_transcode_clock_rejects_same_count_retimed_output(tmp_path: Path) -> None:
    ffmpeg = resolve_ffmpeg_path()
    if ffmpeg is None:
        pytest.skip("FFmpeg is required to verify transcode retiming rejection")

    parent_video = tmp_path / "parent.mp4"
    selected_video = tmp_path / "selected.mp4"
    retimed_video = tmp_path / "retimed.mp4"
    _write_clock_test_video(parent_video, fps=30.0, frame_count=120)
    materialize_source_video_interval(
        source_path=parent_video,
        output_path=selected_video,
        start_seconds=0.5,
        end_seconds=1.5,
    )
    frame_count = read_basic_video_metadata(selected_video).frame_count
    assert frame_count >= 13
    result = subprocess.run(
        [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i",
            str(selected_video), "-vf",
            rf"setpts=PTS+if(between(N\,10\,{frame_count}-2)\,0.5*({frame_count}-2-N)/({frame_count}-12)/TB\,0)",
            "-fps_mode", "passthrough", "-an", "-c:v", "mpeg4", "-q:v", "3",
            str(retimed_video),
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert read_basic_video_metadata(retimed_video).frame_count == (
        read_basic_video_metadata(selected_video).frame_count
    )

    assert rebind_source_frame_clock_for_exact_transcode(
        source_video_path=selected_video,
        output_video_path=retimed_video,
        transform="test_same_count_retime",
    ) is None
    assert not source_frame_clock_path_for_video(retimed_video).exists()


def test_nested_materialized_cut_and_recovery_keep_original_source_clock(tmp_path: Path) -> None:
    original = tmp_path / "original.mp4"
    parent = tmp_path / "parent.mp4"
    selected = tmp_path / "selected.mp4"
    _write_clock_test_video(original, fps=30.0)
    materialize_source_video_interval(source_path=original, output_path=parent,
                                     start_seconds=1.0, end_seconds=3.0)
    materialize_source_video_interval(source_path=parent, output_path=selected,
                                     start_seconds=0.0, end_seconds=2.0)
    original_sha = hashlib.sha256(original.read_bytes()).hexdigest()
    clock = load_verified_source_frame_clock(source_frame_clock_path_for_video(selected),
                                             expected_video_path=selected)
    assert clock["sourceVideoSha256"] == original_sha
    selection = {
        "selectedSegmentPath": str(selected.resolve()),
        "selectedSegmentSha256": hashlib.sha256(selected.read_bytes()).hexdigest(),
        "selectedSegmentMaterialization": "source_copy_full_range",
        "selectedSegmentSourceVideoPath": str(parent.resolve()),
        "selectedSegmentSourceVideoSha256": hashlib.sha256(parent.read_bytes()).hexdigest(),
        "selectedSegmentCropStartSeconds": 0.0,
        "selectedSegmentCropEndSeconds": 2.0,
    }
    recovered = recover_materialized_cut_clock(selection=selection, selected_video_path=selected,
                                               expected_parent_sha256=original_sha)
    assert recovered["frames"] == clock["frames"]
    with pytest.raises(ValueError, match="conflicts with inference context clock"):
        recover_materialized_cut_clock(selection=selection, selected_video_path=selected,
                                       expected_parent_sha256="0" * 64)


def test_recover_verified_exact_cut_from_cfr_shaped_parent(tmp_path: Path) -> None:
    ffmpeg = resolve_ffmpeg_path()
    if ffmpeg is None:
        pytest.skip("FFmpeg is required for exact cut recovery")
    parent = tmp_path / "parent.mp4"
    selected = tmp_path / "selected.mp4"
    subprocess.run(
        [ffmpeg, "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=64x64:r=24000/1001",
         "-frames:v", "30", "-c:v", "libx264", "-qp", "0", str(parent)],
        check=True, timeout=30,
    )
    subprocess.run(
        [ffmpeg, "-loglevel", "error", "-i", str(parent), "-vf",
         r"select=between(n\,10\,19),setpts=PTS-STARTPTS",
         "-r", "24000/1001", "-fps_mode", "cfr", "-c:v", "libx264", "-qp", "0", str(selected)],
        check=True, timeout=30,
    )
    from exercise_motion_pkg.source_frame_clock import build_exact_source_interval_clock

    receipt = build_exact_source_interval_clock(
        source_video_path=parent, output_video_path=selected, source_ordinals=list(range(10, 20)),
        crop_start_seconds=0.417, crop_end_seconds=0.834,
    )
    clock_path = source_frame_clock_path_for_video(selected)
    write_source_frame_clock(receipt, output_path=clock_path)
    verified = load_verified_source_frame_clock(clock_path, expected_video_path=selected)
    selection = {
        "selectedSegmentSha256": verified["outputVideoSha256"],
        "selectedSegmentMaterialization": "trimmed_ranked_window",
        "selectedSegmentSourceVideoPath": str(parent),
        "selectedSegmentSourceVideoSha256": verified["sourceVideoSha256"],
        "selectedSegmentCropStartSeconds": 0.417,
        "selectedSegmentCropEndSeconds": 0.834,
    }

    def recover(clock, selected_lineage=selection):
        return recover_materialized_cut_clock(
            selection=selected_lineage, selected_video_path=selected,
            expected_parent_sha256=verified["sourceVideoSha256"], verified_exact_clock=clock,
        )

    assert recover_materialized_cut_clock(
        selection=selection, selected_video_path=selected,
    ).get("exactOrdinalInterval") is None
    recovered = recover(verified)
    assert recovered["exactOrdinalInterval"] == verified["exactOrdinalInterval"]
    assert recovered["frames"] == verified["frames"]
    with pytest.raises(ValueError, match="materialization lineage"):
        recover(verified, {**selection, "selectedSegmentCropEndSeconds": 0.835})
    altered = deepcopy(verified)
    altered["frames"][0]["sourceTimeSec"] += 1e-14
    with pytest.raises(ValueError, match="differs from decoded exposure lineage"):
        recover(altered)
    wrong_ordinal = deepcopy(verified)
    wrong_ordinal["exactOrdinalInterval"]["sourceOrdinals"] = list(range(11, 21))
    with pytest.raises(ValueError, match="ordered decoded-pixel correspondence"):
        recover(wrong_ordinal)


def test_real_irregular_parent_interval_uses_exact_half_open_ordinals_and_reload() -> None:
    source = Path(".scratch/hip-fitbe-screen/source.mp4").resolve()
    if not source.is_file():
        pytest.skip("retained Fitbe irregular-source reproduction is unavailable")
    selected = source.with_name("source-exact-interval-regression.mp4")
    selected.unlink(missing_ok=True)
    source_frame_clock_path_for_video(selected).unlink(missing_ok=True)
    try:
        materialize_source_video_interval(
            source_path=source, output_path=selected,
            start_seconds=4.780, end_seconds=9.600,
        )
        receipt = load_verified_source_frame_clock(
            source_frame_clock_path_for_video(selected), expected_video_path=selected,
        )
        assert receipt["outputFrameCount"] == 283
        assert receipt["exactOrdinalInterval"]["sourceOrdinals"] == list(range(270, 553))
        assert receipt["frames"][0]["sourceTimeSec"] == pytest.approx(4.790)
        assert receipt["frames"][-1]["sourceTimeSec"] == pytest.approx(9.584)
        assert all(row["sourceFrameIndex"] < 553 for row in receipt["frames"])
        # A receipt whose ordinal mapping is changed but whose media hash is
        # intact must still fail the independently checked pixel ledger.
        clock_path = source_frame_clock_path_for_video(selected)
        altered = deepcopy(receipt)
        altered["frames"][0]["sourceFrameIndex"] = 271
        altered["frames"][0]["sourceTimeSec"] = 4.807
        altered["exactOrdinalInterval"]["sourceOrdinals"][0] = 271
        altered["exactOrdinalInterval"]["sourcePtsTicks"][0] = (
            altered["exactOrdinalInterval"]["sourcePtsLedger"][271]
        )
        clock_path.write_text(json.dumps(altered), encoding="utf-8")
        with pytest.raises(ValueError, match="altered or reordered"):
            load_verified_source_frame_clock(clock_path, expected_video_path=selected)
        write_source_frame_clock(receipt, output_path=clock_path)
        # A subsequent CFR inference cut composes back to the irregular
        # original parent rather than relabelling the steady child as source.
        inference_child = source.with_name("source-exact-inference-regression.mp4")
        inference_child.unlink(missing_ok=True)
        source_frame_clock_path_for_video(inference_child).unlink(missing_ok=True)
        try:
            materialize_source_video_interval(
                source_path=selected, output_path=inference_child,
                start_seconds=1.0, end_seconds=2.0,
            )
            composed = load_verified_source_frame_clock(
                source_frame_clock_path_for_video(inference_child),
                expected_video_path=inference_child,
            )
            assert composed["sourceVideoSha256"] == receipt["sourceVideoSha256"]
            assert composed["frameClockComposition"]["intermediateVideoSha256"] == (
                receipt["outputVideoSha256"]
            )
            assert composed["frames"][0]["sourceFrameIndex"] == 329
        finally:
            inference_child.unlink(missing_ok=True)
            source_frame_clock_path_for_video(inference_child).unlink(missing_ok=True)
    finally:
        selected.unlink(missing_ok=True)
        source_frame_clock_path_for_video(selected).unlink(missing_ok=True)


@pytest.mark.parametrize("mutation", ["row", "selected_ticks", "composition"])
def test_exact_interval_reload_rejects_receipt_lineage_tampering(
    tmp_path: Path, mutation: str,
) -> None:
    source = Path(".scratch/hip-fitbe-screen/source.mp4").resolve()
    if not source.is_file():
        pytest.skip("retained Fitbe irregular-source reproduction is unavailable")
    selected = source.with_name(f"source-lineage-{mutation}-regression.mp4")
    selected.unlink(missing_ok=True)
    clock_path = source_frame_clock_path_for_video(selected)
    clock_path.unlink(missing_ok=True)
    try:
        materialize_source_video_interval(
            source_path=source, output_path=selected,
            start_seconds=4.780, end_seconds=9.600,
        )
        receipt = load_verified_source_frame_clock(clock_path, expected_video_path=selected)
        altered = deepcopy(receipt)
        if mutation == "row":
            altered["frames"][0]["sourceFrameIndex"] += 1
            altered["frames"][0]["sourceTimeSec"] += 0.017
        elif mutation == "selected_ticks":
            altered["exactOrdinalInterval"]["sourcePtsTicks"][0] += 1
        else:
            altered["frameClockComposition"] = {}
        clock_path.write_text(json.dumps(altered), encoding="utf-8")
        with pytest.raises(ValueError):
            load_verified_source_frame_clock(clock_path, expected_video_path=selected)
    finally:
        selected.unlink(missing_ok=True)
        clock_path.unlink(missing_ok=True)


def test_full_range_materialization_preserves_exact_ordinal_selected_cut(tmp_path: Path) -> None:
    workspace = Path(
        ".scratch/v2844-dvids-source-only/workspace/dumbbell-lateral-lunge-dumbbell-pair-001-549290"
    )
    source = (workspace / "input/selected_segment.mp4").resolve()
    if not source.is_file():
        pytest.skip("retained DVIDS exact-ordinal reproduction is unavailable")
    clock = load_verified_source_frame_clock(
        source_frame_clock_path_for_video(source), expected_video_path=source,
    )
    destination = tmp_path / "selected_segment.mp4"
    assert materialize_source_video_interval(
        source_path=source,
        output_path=destination,
        start_seconds=0.0,
        end_seconds=clock["cropEndSeconds"] - clock["cropStartSeconds"],
    ) == "source_copy_full_range"
    rebound = load_verified_source_frame_clock(
        source_frame_clock_path_for_video(destination), expected_video_path=destination,
    )
    assert rebound["outputVideoSha256"] == clock["outputVideoSha256"]
    assert rebound["frames"] == clock["frames"]
    assert rebound["exactOrdinalInterval"] == clock["exactOrdinalInterval"]


def test_scene_aware_scorecard_shortlist_keeps_exact_full_window_at_duration_floor() -> None:
    from exercise_motion_pkg import bake_and_rank as bake

    parent = bake.DetectionWindow(index=0, start_seconds=0.0, end_seconds=3.5035)
    specs = bake.build_scene_aware_source_video_candidate_windows(
        timeline_window=parent,
        scene_detection={"status": "ok", "boundarySeconds": []},
        chunk_estimate=None,
        min_duration_floor_seconds=parent.end_seconds,
        use_estimated_duration_floor=False,
    )
    shortlist = bake.source_cut_candidate_specs_meeting_min_duration_floor(
        specs, min_duration_floor_seconds=parent.end_seconds,
    )
    assert [spec.window for spec in shortlist] == [parent]


def test_exact_interval_reload_rejects_recorded_output_pts_tampering(tmp_path: Path) -> None:
    source = Path(".scratch/hip-fitbe-screen/source.mp4").resolve()
    if not source.is_file():
        pytest.skip("retained Fitbe irregular-source reproduction is unavailable")
    selected = source.with_name("source-output-pts-regression.mp4")
    selected.unlink(missing_ok=True)
    clock_path = source_frame_clock_path_for_video(selected)
    clock_path.unlink(missing_ok=True)
    try:
        materialize_source_video_interval(
            source_path=source, output_path=selected,
            start_seconds=4.780, end_seconds=9.600,
        )
        receipt = load_verified_source_frame_clock(clock_path, expected_video_path=selected)
        altered = deepcopy(receipt)
        altered["outputPtsVerification"]["timestampsSec"][1] = 123.0
        clock_path.write_text(json.dumps(altered), encoding="utf-8")
        with pytest.raises(ValueError, match="recorded prepared output PTS"):
            load_verified_source_frame_clock(clock_path, expected_video_path=selected)
    finally:
        selected.unlink(missing_ok=True)
        clock_path.unlink(missing_ok=True)


def test_exact_interval_builder_rejects_retimed_identical_fitbe_child() -> None:
    source = Path(".scratch/hip-fitbe-screen/source.mp4").resolve()
    if not source.is_file():
        pytest.skip("retained Fitbe irregular-source reproduction is unavailable")
    selected = source.with_name("source-retimed-30fps-regression.mp4")
    retimed = source.with_name("source-retimed-30fps-child-regression.mp4")
    for path in (selected, retimed, source_frame_clock_path_for_video(selected)):
        path.unlink(missing_ok=True)
    ffmpeg = resolve_ffmpeg_path()
    if ffmpeg is None:
        pytest.skip("FFmpeg is unavailable")
    try:
        materialize_source_video_interval(
            source_path=source, output_path=selected,
            start_seconds=4.780, end_seconds=9.600,
        )
        command = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(selected),
            "-map", "0:v:0", "-an", "-vf", "setpts=N/(30*TB)",
            "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv420p",
            "-r", "30", "-fps_mode", "cfr", str(retimed),
        ]
        completed = subprocess.run(command, capture_output=True, text=True, timeout=300)
        assert completed.returncode == 0, completed.stderr
        from exercise_motion_pkg.bake_and_rank import _decoded_frame_md5s
        assert _decoded_frame_md5s(selected) == _decoded_frame_md5s(retimed)
        from exercise_motion_pkg.source_frame_clock import build_exact_source_interval_clock
        with pytest.raises(ValueError, match="PTS do not preserve"):
            build_exact_source_interval_clock(
                source_video_path=source, output_video_path=retimed,
                source_ordinals=list(range(270, 553)),
                crop_start_seconds=4.780, crop_end_seconds=9.600,
            )
        valid = build_exact_source_interval_clock(
            source_video_path=source, output_video_path=selected,
            source_ordinals=list(range(270, 553)),
            crop_start_seconds=4.780, crop_end_seconds=9.600,
        )
        valid["outputVideoPath"] = str(retimed.resolve())
        valid["outputVideoSha256"] = hashlib.sha256(retimed.read_bytes()).hexdigest()
        from exercise_motion_pkg.source_frame_clock import _read_decoded_frame_pts_ticks
        retimed_pts, retimed_base = _read_decoded_frame_pts_ticks(
            retimed, video_role="retimed regression",
        )
        valid["outputFps"] = 30.0
        valid["outputPtsVerification"] = {
            "frameCount": len(retimed_pts),
            "timeBaseSec": float(retimed_base),
            "timestampsSec": [float(tick * retimed_base) for tick in retimed_pts],
            "originPtsSec": float(retimed_pts[0] * retimed_base),
        }
        write_source_frame_clock(
            valid, output_path=source_frame_clock_path_for_video(retimed),
        )
        with pytest.raises(ValueError, match="PTS do not preserve"):
            load_verified_source_frame_clock(
                source_frame_clock_path_for_video(retimed), expected_video_path=retimed,
            )
    finally:
        selected.unlink(missing_ok=True)
        retimed.unlink(missing_ok=True)
        source_frame_clock_path_for_video(selected).unlink(missing_ok=True)
        source_frame_clock_path_for_video(retimed).unlink(missing_ok=True)

def _source_timeline_clock(
    source_path: str,
    *,
    source_sha: str | None = "a" * 64,
    source_fps: float = 30.0,
    source_origin: float = 0.0,
    exposure_times: tuple[float, ...] = (0.0, 0.5, 1.0),
) -> dict:
    return {
        "sourceVideoPath": source_path,
        "sourceVideoSha256": source_sha,
        "sourceFps": source_fps,
        "sourceOriginTimeSec": source_origin,
        "outputFps": 30.0,
        "frames": [
            {"sourceTimeSec": value, "sourceFrameIndex": index}
            for index, value in enumerate(exposure_times)
        ],
    }


def test_source_exposure_crop_accepts_same_hash_at_relocated_paths() -> None:
    selected = _source_timeline_clock("C:/retained/source.mp4")
    inference = _source_timeline_clock("C:/workspace-copy/source.mp4")

    assert selected["sourceVideoPath"] != inference["sourceVideoPath"]
    assert source_exposure_crop_window(selected, inference) == pytest.approx((0.0, 0.1))


@pytest.mark.parametrize(
    ("selected_sha", "inference_sha"),
    [(None, None), ("", ""), ("a" * 64, None), (None, "a" * 64), ("not-a-sha256", "not-a-sha256")],
)
def test_source_exposure_crop_rejects_missing_or_invalid_hash(selected_sha, inference_sha) -> None:
    selected = _source_timeline_clock("C:/a.mp4", source_sha=selected_sha)
    inference = _source_timeline_clock("C:/b.mp4", source_sha=inference_sha)

    with pytest.raises(ValueError, match="verified source timeline"):
        source_exposure_crop_window(selected, inference)


def test_source_exposure_crop_rejects_different_hash() -> None:
    selected = _source_timeline_clock("C:/a.mp4")
    inference = _source_timeline_clock("C:/b.mp4", source_sha="b" * 64)

    with pytest.raises(ValueError, match="verified source timeline"):
        source_exposure_crop_window(selected, inference)


@pytest.mark.parametrize(
    "inference",
    [
        _source_timeline_clock("C:/b.mp4", source_fps=29.97),
        _source_timeline_clock("C:/b.mp4", source_origin=1.0),
        _source_timeline_clock("C:/b.mp4", exposure_times=(10.0, 10.5, 11.0)),
    ],
)
def test_source_exposure_crop_rejects_clock_drift_or_uncovered_interval(inference) -> None:
    selected = _source_timeline_clock("C:/a.mp4")

    with pytest.raises(ValueError):
        source_exposure_crop_window(selected, inference)


def _ffmpeg_reencode(source: Path, output: Path, video_filter: str | None = None) -> None:
    command = [resolve_ffmpeg_path(), "-y", "-loglevel", "error", "-i", str(source)]
    if video_filter:
        command += ["-vf", video_filter]
    command += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-an", str(output)]
    subprocess.run(command, check=True)


def _stabilization_clock_fixture(tmp_path: Path) -> tuple[Path, dict]:
    """A parent clip whose decoded PTS start one frame late, like a cut source segment."""
    base = tmp_path / "base.mp4"
    plain = tmp_path / "plain.mp4"
    parent = tmp_path / "segment.mp4"
    _write_clock_test_video(plain, fps=30.0, frame_count=60)
    _ffmpeg_reencode(plain, base)
    subprocess.run([
        resolve_ffmpeg_path(), "-y", "-loglevel", "error", "-itsoffset", "0.0333333",
        "-i", str(base), "-c", "copy", str(parent)], check=True)
    receipt = build_source_frame_clock(
        source_video_path=parent, output_video_path=parent,
        crop_start_seconds=0.0, output_fps=30.0,
    )
    write_source_frame_clock(receipt, output_path=source_frame_clock_path_for_video(parent))
    return parent, load_verified_source_frame_clock(
        source_frame_clock_path_for_video(parent), expected_video_path=parent)


def test_timeline_rebind_records_transformed_output_pts_for_constant_origin_shift(tmp_path: Path) -> None:
    parent, receipt = _stabilization_clock_fixture(tmp_path)
    shifted = tmp_path / "plain.mp4"  # same 60 frames written by the stabilizer, PTS origin 0
    assert receipt["outputPtsVerification"]["originPtsSec"] > 0.03
    assert _read_decoded_frame_timestamps(shifted, video_role="test")[0][0] == pytest.approx(0.0, abs=1e-6)

    rebound = rebind_source_frame_clock(receipt, output_video_path=shifted, transform="stabilize")
    write_source_frame_clock(rebound, output_path=source_frame_clock_path_for_video(shifted))
    verified = load_verified_source_frame_clock(
        source_frame_clock_path_for_video(shifted), expected_video_path=shifted)

    assert verified["outputPtsVerification"]["originPtsSec"] == pytest.approx(0.0, abs=1e-6)
    assert [row["sourceFrameIndex"] for row in verified["frames"]] == [
        row["sourceFrameIndex"] for row in receipt["frames"]]
    assert verified["parentOutputVideoSha256"] == receipt["outputVideoSha256"]


def test_timeline_rebind_keeps_unchanged_timeline(tmp_path: Path) -> None:
    parent, receipt = _stabilization_clock_fixture(tmp_path)
    same = tmp_path / "same.mp4"
    subprocess.run([resolve_ffmpeg_path(), "-y", "-loglevel", "error", "-i", str(parent),
                    "-c", "copy", str(same)], check=True)
    rebound = rebind_source_frame_clock(receipt, output_video_path=same, transform="stabilize")
    write_source_frame_clock(rebound, output_path=source_frame_clock_path_for_video(same))
    verified = load_verified_source_frame_clock(
        source_frame_clock_path_for_video(same), expected_video_path=same)
    assert verified["outputPtsVerification"]["timestampsSec"][0] == pytest.approx(
        _read_decoded_frame_timestamps(same, video_role="test")[0][0], abs=1e-6)


@pytest.mark.parametrize("video_filter", ["select='lt(n,50)',setpts=N/(30*TB)", "setpts=PTS*1.5"])
def test_timeline_rebind_rejects_frame_count_or_timing_changes(tmp_path: Path, video_filter: str) -> None:
    parent, receipt = _stabilization_clock_fixture(tmp_path)
    changed = tmp_path / "changed.mp4"
    _ffmpeg_reencode(parent, changed, video_filter)
    with pytest.raises(ValueError):
        rebind_source_frame_clock(receipt, output_video_path=changed, transform="stabilize")
