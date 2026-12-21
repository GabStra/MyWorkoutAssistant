"""Public and private video operations keep their historical import paths."""
import pickle


from exercise_motion_pkg import video_utils
from exercise_motion_pkg.infrastructure import video_primitives


def test_historical_video_exports():
    for name in (
        "BasicVideoMetadata", "read_basic_video_metadata", "read_basic_video_metadata_with_ffprobe",
        "parse_frame_rate", "parse_float", "parse_int", "rotate_video_quarter_turn",
        "_rotate_video_quarter_turn_with_opencv", "_trim_video_with_opencv",
        "_trim_video_with_ffmpeg", "convert_video_to_webm", "_convert_video_to_webm_with_ffmpeg",
    ):
        assert getattr(video_utils, name) is getattr(video_primitives, name)
    assert pickle.loads(b"cexercise_motion_pkg.video_utils\nBasicVideoMetadata\n.") is video_primitives.BasicVideoMetadata


def test_cached_trim_uses_opencv_when_ffmpeg_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("EXERCISE_MOTION_RECONSTRUCTION_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(video_utils, "resolve_ffmpeg_path", lambda: None)
    calls = []

    def encode(*, source_path, output_path, start_seconds, end_seconds, target_fps):
        calls.append((source_path, start_seconds, end_seconds, target_fps))
        output_path.write_bytes(b"trimmed")

    monkeypatch.setattr(video_utils, "_trim_video_with_opencv", encode)
    source = tmp_path / "source.mp4"
    source.write_bytes(b"input")
    for name in ("first.mp4", "second.mp4"):
        result = video_utils.trim_video(
            source_path=source, output_path=tmp_path / name,
            start_seconds=-1, end_seconds=2, target_fps=0,
        )
        assert result.read_bytes() == b"trimmed"
    assert calls == [(source, 0.0, 2.0, None)]
