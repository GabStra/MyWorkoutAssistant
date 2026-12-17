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


def test_semantic_window_preserves_serial_evidence_and_turn_limit():
    from exercise_motion_pkg.discovery_budget import DiscoveryBudget

    exercise = youtube.ExerciseEntry("curl", "Curl", "curl")
    candidates = [youtube.YouTubeCandidate(f"https://youtu.be/{i}", str(i), f"Curl {i}",
                                          "Coach", 20, 10, None, None, None) for i in range(5)]

    class Gate(youtube.LlamaCppSemanticGate):
        def __init__(self):
            self.calls = []
            self.releases = 0

        def __call__(self, exercise, candidate, settings):
            self.calls.append(candidate.key())
            return 0.1, ["semantic_text_mismatch"], {"wrongExercise": True, "reason": candidate.title}

        def close(self, **kwargs):
            self.releases += 1

    def review(width):
        gate = Gate()
        budget = DiscoveryBudget(candidate_limit=4)
        settings = youtube.YouTubeRankingSettings(
            semantic_gate_enabled=True, rank_with_vision=False, candidate_review_batch_size=1,
            semantic_gate_llm_workers=3, llama_cpp_parallel=width)
        youtube.run_youtube_candidate_review_batches(
            exercise=exercise, ranked=candidates, debug_candidates_by_key={}, settings=settings,
            semantic_gate=gate, pose_ranker=None, vision_ranker=None, budget=budget)
        assert sorted(gate.calls) == sorted(c.key() for c in candidates[:4])
        assert budget.consumed == 4
        return budget.reviewed, gate.releases

    serial, serial_releases = review(1)
    parallel, parallel_releases = review(3)
    assert parallel == serial
    assert parallel_releases < serial_releases


def test_unavailable_preview_yields_to_fresh_source_without_losing_retry():
    from exercise_motion_pkg.discovery_budget import DiscoveryBudget
    exercise = youtube.ExerciseEntry("curl", "Curl", "curl")
    candidates = [youtube.YouTubeCandidate(f"https://youtu.be/{i}", str(i), f"Curl {i}",
                                          "Coach", 20, 10, None, None, None) for i in range(2)]
    prior = youtube.asdict(candidates[0])
    prior["vision_payload"] = {"posePrefilter": {"reviewStatus": "incomplete",
                                                 "error": "Preview download failed for test"}}
    budget = DiscoveryBudget(candidate_limit=2, reviewed={candidates[0].key(): prior})
    calls = []

    def reject(exercise, candidate, settings):
        calls.append(candidate.video_id)
        return 0.1, ["semantic_text_mismatch"], {"wrongExercise": True}

    youtube.run_youtube_candidate_review_batches(
        exercise=exercise, ranked=candidates, debug_candidates_by_key={},
        settings=youtube.YouTubeRankingSettings(semantic_gate_enabled=True, rank_with_vision=False,
                                                candidate_review_batch_size=1),
        semantic_gate=reject, pose_ranker=None, vision_ranker=None, budget=budget)
    assert calls == ["1", "0"]


def test_search_lookahead_only_warms_next_target_in_current_attempt(tmp_path, monkeypatch):
    import json
    import threading

    def save(name, value):
        (tmp_path / name).write_text(json.dumps(value), encoding="utf-8")

    save("search_lookahead.json", {"runId": "active", "exerciseIds": ["a", "b", "c"]})
    save("exercise_motion_contract_prefetch_report.json", {"exercises": [
        {"exerciseId": key, "exerciseName": key, "exerciseMotionContract": {}} for key in "cab"]})
    calls = []
    monkeypatch.setattr(youtube, "exercise_motion_action_definition_review_reason", lambda _: None)
    monkeypatch.setattr(youtube, "raise_if_youtube_rate_limit_cooldown_active", lambda: None)
    monkeypatch.setattr(youtube, "build_youtube_queries_with_contract_aliases", lambda name, _: [name])
    monkeypatch.setattr(youtube, "search_youtube", lambda q, n, **kwargs: calls.append((q, n)))
    settings = youtube.YouTubeRankingSettings(youtube_preview_cache_dir=tmp_path)
    for run_id in ("previous", "active"):
        save("workout_motion_generation_summary.json", {"runId": run_id, "outcome": "running"})
        youtube._warm_next_search(tmp_path, "a", settings, threading.Event())
        youtube._warm_next_search(tmp_path, "c", settings, threading.Event())
    assert calls == [("b", settings.results_per_query)]


def test_review_sheets_preserve_order_and_fall_back_on_incomplete_evidence(tmp_path):
    import hashlib
    import json

    frames = [tmp_path / f"frame_{i:02d}.jpg" for i in range(1, 5)]
    sheets = [tmp_path / f"contact_sheet_{i:02d}.jpg" for i in (1, 2)]
    manifest = {}
    for frame in frames:
        frame.write_bytes(b"frame")
    for i, path in enumerate(sheets):
        path.write_bytes(bytes([i]))
        manifest[path.name] = {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                               "frames": [{"number": 2 * i + n} for n in (1, 2)]}
    (tmp_path / "contact_sheet_evidence.json").write_text(json.dumps({"sheets": manifest}))
    assert youtube.source_review_images(frames) == sheets
    with_client = segment.LlamaCppVisionClient("http://localhost", "test")
    try:
        with_client._caption_images_via_server = lambda **kwargs: kwargs["frame_paths"]
        assert with_client.caption_images(frame_paths=frames, prompt="detect") == sheets
    finally:
        with_client.close()
    assert youtube.source_review_images(frames[:-1]) == frames[:-1]
    assert youtube.source_review_images(frames[::-1]) == frames[::-1]
    sheets[1].write_bytes(b"stale")
    assert youtube.source_review_images(frames) == frames
