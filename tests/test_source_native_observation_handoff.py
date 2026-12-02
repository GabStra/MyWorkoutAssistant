"""Native observations keep their authority through full-source byte copies."""
import json

from test_source_frame_clock import _write_clock_test_video

from exercise_motion_pkg.bake_and_rank import (
    RankedCandidate, SourceChunkHint, materialize_source_video_interval,
    trim_ranked_source_chunk_hint,
)
from exercise_motion_pkg.pose_fidelity import _canonical_source_pose_timeline
from exercise_motion_pkg.source_frame_clock import (
    build_source_frame_clock, load_verified_source_frame_clock,
    sha256_file, source_frame_clock_path_for_video,
    verified_source_timeline_mapping, write_source_frame_clock,
)


def test_native_observation_copy_retains_clock_and_accepts_verified_source_alias(tmp_path):
    original = tmp_path / "original.mp4"
    _write_clock_test_video(original, fps=25., frame_count=10)
    original_clock = build_source_frame_clock(
        source_video_path=original, output_video_path=original,
        crop_start_seconds=0., crop_end_seconds=.4, output_fps=25.)
    write_source_frame_clock(
        original_clock, output_path=source_frame_clock_path_for_video(original))
    workspace = tmp_path / "review"
    source = workspace / "input/source.mp4"
    materialize_source_video_interval(
        source_path=original, output_path=source, start_seconds=0., end_seconds=.4)
    observation_clock_path = source_frame_clock_path_for_video(source)
    observation_clock_sha = sha256_file(observation_clock_path)
    selected = trim_ranked_source_chunk_hint(
        ranked_candidate=RankedCandidate(0, 0, "test", "test", "test", {}),
        candidate_workspace=workspace, source_video_path=source,
        source_chunk_hint=SourceChunkHint(0., .4))
    motion = tmp_path / "motion.mp4"
    materialize_source_video_interval(
        source_path=source, output_path=motion, start_seconds=.08, end_seconds=.32)
    # Reconstruction can have a verified clock against the immediate byte
    # copy, while the observation clock names the earlier original.
    clock = build_source_frame_clock(
        source_video_path=source, output_video_path=motion,
        crop_start_seconds=.08, crop_end_seconds=.32, output_fps=25.)
    write_source_frame_clock(clock, output_path=source_frame_clock_path_for_video(motion))
    pose = {"sourceTimeOriginSec": 0., "frames": [
        {"sourceTimeSec": .08, "joints": {}}, {"sourceTimeSec": .28, "joints": {}}]}
    reference = workspace / "segment_detection/exact_source_pose_reference.json"
    reference.write_text(json.dumps({"sourceVideoSha256": sha256_file(source), "pose": pose}))
    mapping = verified_source_timeline_mapping(
        workspace=workspace, source_pose=pose, clock_receipt=clock,
        expected_motion_video_path=motion)
    assert mapping is not None
    assert mapping["selectedFrameClockReceiptSha256"] == observation_clock_sha
    mapped, error = _canonical_source_pose_timeline(
        pose, {"sourcePoseCameraReference": {"sourceTimelineMapping": mapping}})
    assert error is None
    assert [row["sourceTimeSec"] for row in mapped["frames"]] == [.08, .28]
    assert sha256_file(selected) == sha256_file(source) == sha256_file(original)
    load_verified_source_frame_clock(
        source_frame_clock_path_for_video(selected), expected_video_path=selected)
    # A same-path replacement is not an alias and must never retain authority.
    original.write_bytes(b"changed source")
    assert verified_source_timeline_mapping(
        workspace=workspace, source_pose=pose, clock_receipt=clock,
        expected_motion_video_path=motion) is None
