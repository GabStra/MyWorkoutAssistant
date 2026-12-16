"""Regression checks for discovery evidence reuse."""
from pathlib import Path
from types import SimpleNamespace

from exercise_motion_pkg import segment_detection as segment, youtube


def test_partial_ffmpeg_batch_cannot_supply_a_stale_exposure(tmp_path, monkeypatch):
    monkeypatch.setattr(segment, "resolve_ffmpeg_path", lambda: "ffmpeg")
    monkeypatch.setattr(segment, "_single_video_stream", lambda _: True)
    calls = []

    def run(command, **_):
        calls.append(command.count("-ss"))
        if calls[-1] > 1:
            for path in command:
                if path.endswith(".jpg"):
                    Path(path).write_bytes(b"partial")
            return SimpleNamespace(returncode=1)
        if not command[-1].endswith("02.jpg"):
            Path(command[-1]).write_bytes(b"individual")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(segment.subprocess, "run", run)
    paths = segment.extract_window_frames_with_ffmpeg(
        video_path=tmp_path / "source.mp4", times=[0., .1, .2, .3],
        max_frame_width=640, output_dir=tmp_path)
    assert calls == [4, 1, 1, 1, 1]
    assert [p.name for p in paths] == ["frame_01.jpg", "frame_03.jpg", "frame_04.jpg"]
    assert all(p.read_bytes() == b"individual" for p in paths)


def test_discovery_answer_binds_order_prompt_and_reviewer_and_excludes_errors(tmp_path):
    a, b = tmp_path / "a.jpg", tmp_path / "b.jpg"
    a.write_bytes(b"a")
    b.write_bytes(b"b")
    calls = []

    def ask():
        calls.append(True)
        if len(calls) == 1:
            return '{"error":"timeout"}'
        return '{"correct_exercise":true,"usable_for_motion_extraction":true,"complete_repetition_visible":true}'

    def review(images, prompt="p", reviewer="v1"):
        return youtube._discovery_answer(tmp_path, {"model": reviewer}, images, prompt, 512, ask)

    assert "timeout" in review([a, b])
    assert "timeout" not in review([a, b])
    review([a, b])
    assert len(calls) == 2
    review([b, a])
    review([a, b], prompt="other")
    review([a, b], reviewer="v2")
    b.write_bytes(b"new")
    review([a, b])
    assert len(calls) == 6


def test_discovery_frames_verify_every_output_and_video(tmp_path, monkeypatch):
    from exercise_motion_pkg import ffmpeg_utils

    binary = tmp_path / "ffmpeg"
    binary.write_bytes(b"decoder")
    monkeypatch.setattr(ffmpeg_utils, "resolve_ffmpeg_path", lambda: binary)
    video = tmp_path / "cut.mp4"
    video.write_bytes(b"cut")
    render = dict(video_path=video, window=segment.DetectionWindow(0, 0., 1.),
                  frames_per_window=1, contact_sheet_frames_per_sheet=1, output_dir=tmp_path / "out")
    calls = []

    def extract(output_dir, **_):
        calls.append(output_dir)
        for name in ("frame_01.jpg", "contact_sheet_01.jpg", "contact_sheet_evidence.json"):
            (output_dir / name).write_bytes(b"original")
        return [output_dir / "frame_01.jpg"]

    paths = youtube._discovery_frames(render, extract)
    assert youtube._discovery_frames(render, extract) == paths and len(calls) == 1
    paths[0].write_bytes(b"damaged")
    youtube._discovery_frames(render, extract)
    assert len(calls) == 2
    video.write_bytes(b"other")
    assert youtube._discovery_frames(render, extract) != paths and len(calls) == 3


def test_source_draft_is_scoped_and_changes_review_identity(monkeypatch):
    from dataclasses import replace
    from exercise_motion_pkg.bake_and_rank import source_review_model_identity

    monkeypatch.setattr(youtube, "DEFAULT_LLAMA_CPP_SPEC_TYPE", None)
    settings = youtube.YouTubeRankingSettings(
        llama_cpp_parallel=1, llama_cpp_temperature=0, llama_cpp_model="model.gguf",
        llama_cpp_server_command="server", llama_cpp_mmproj="projection.gguf",
        llama_cpp_mtp_model=None, pose_prefilter_enabled=False,
    )
    monkeypatch.delenv("EXERCISE_MOTION_SOURCE_NGRAM", raising=False)
    assert settings.for_source_review() == settings
    original = source_review_model_identity(settings)
    monkeypatch.setenv("EXERCISE_MOTION_SOURCE_NGRAM", "1")
    assert source_review_model_identity(settings.for_source_review()) != original
    assert source_review_model_identity(settings) == original
    for changes in (dict(llama_cpp_shared_server=True), dict(keep_llama_cpp_server=True),
                    dict(llama_cpp_parallel=3), dict(llama_cpp_mtp_model="draft.gguf"),
                    dict(llama_cpp_temperature=0.3), dict(llama_cpp_auto_start_server=False)):
        other = replace(settings, **changes)
        assert other.for_source_review() == other
