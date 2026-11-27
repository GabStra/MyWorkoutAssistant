from types import SimpleNamespace
import hashlib
import json

from exercise_motion_pkg import youtube


def test_short_source_review_separates_demo_from_outro_and_pose_anchor(tmp_path, monkeypatch):
    video = tmp_path / "source.mp4"
    video.write_bytes(b"retained source")
    monkeypatch.setattr(youtube, "download_youtube_preview", lambda *args, **kwargs: video)
    monkeypatch.setattr("exercise_motion_pkg.video_utils.read_basic_video_metadata", lambda path:
                        SimpleNamespace(duration_seconds=9., fps=30., frame_count=270, width=640, height=360))
    monkeypatch.setattr("exercise_motion_pkg.segment_detection.detect_motion_candidate_intervals",
                        lambda **kwargs: [])
    monkeypatch.setattr("exercise_motion_pkg.bake_and_rank.detect_source_scene_boundaries",
                        lambda *args, **kwargs: {"status": "ok", "boundarySeconds": [5.]})
    candidate = youtube.YouTubeCandidate(
        url="https://www.youtube.com/watch?v=retained", video_id="retained", title="Movement demo",
        channel=None, duration_seconds=9, view_count=None, upload_date=None,
        description_snippet=None, thumbnail=None,
        vision_payload={"posePrefilter": {"validChunks": [{"startSeconds": 0., "endSeconds": 9.}]}},
    )
    prepared = youtube.prepare_vision_review(
        youtube.ExerciseEntry(exercise_id="exercise", name="Movement", slug="movement"),
        candidate, youtube.YouTubeRankingSettings(vision_chunk_seconds=12.),
    )
    try:
        assert prepared.chunk_windows == [(0., 5.), (5., 9.)]
        assert all(window.source == "source_scene" for window in prepared.review_windows)
    finally:
        prepared.close()


def test_explicit_source_interval_is_preserved_and_reviewed_before_full_timeline(tmp_path, monkeypatch):
    video = tmp_path / "source.mp4"
    video.write_bytes(b"retained source")
    monkeypatch.setattr(youtube, "download_youtube_preview", lambda *args, **kwargs: video)
    monkeypatch.setattr("exercise_motion_pkg.video_utils.read_basic_video_metadata", lambda path:
                        SimpleNamespace(duration_seconds=12., fps=30., frame_count=360, width=640, height=360))
    monkeypatch.setattr("exercise_motion_pkg.segment_detection.detect_motion_candidate_intervals",
                        lambda **kwargs: [])
    candidate = youtube.YouTubeCandidate(
        url="https://www.youtube.com/watch?v=retained", video_id="retained", title="Movement demo",
        channel=None, duration_seconds=12, view_count=None, upload_date=None,
        description_snippet=None, thumbnail=None,
        source_window_hint={"startSeconds": 3.2666667, "endSeconds": 5.1},
        source_video_path="retained-source.mp4",
        source_window_attempt_index=0,
    )
    prepared = youtube.prepare_vision_review(
        youtube.ExerciseEntry(exercise_id="exercise", name="Movement", slug="movement"),
        candidate, youtube.YouTubeRankingSettings(vision_chunk_seconds=12.),
    )
    try:
        assert prepared.chunk_windows[0] == (3.2666667, 5.1)
        assert prepared.review_windows[0].source == "explicit_source_window"
        assert prepared.candidate.to_manifest_dict()["sourceWindowHint"] == {
            "startSeconds": 3.2666667, "endSeconds": 5.1,
        }
        # Keep the recorded whole-video outcome distinct; this interval is a
        # scoped review input, not a mutation or implicit full-video approval.
        assert candidate.status == "candidate"
    finally:
        prepared.close()


def test_explicit_source_interval_rejects_partial_internal_window():
    candidate = youtube.YouTubeCandidate(
        url="https://www.youtube.com/watch?v=retained", video_id="retained", title="Movement demo",
        channel=None, duration_seconds=12, view_count=None, upload_date=None,
        description_snippet=None, thumbnail=None,
        source_window_hint={"startSeconds": 3.0, "endSeconds": 13.0},
    )
    assert youtube.explicit_source_review_window(candidate, duration_seconds=12.0) == []


def test_candidate_prefetch_round_trips_explicit_source_scope(tmp_path):
    plan = tmp_path / "plan.json"
    plan.write_text("{}", encoding="utf-8")
    manifest = tmp_path / "prefetch.json"
    manifest.write_text(json.dumps({
        "kind": "youtube_candidate_prefetch",
        "sourcePlanSha256": hashlib.sha256(plan.read_bytes()).hexdigest(),
        "exercises": [{
            "exerciseId": "exercise",
            "candidates": [{
                "url": "https://www.youtube.com/watch?v=retained",
                "videoId": "retained",
                "sourceWindowHint": {"startSeconds": 3.2666667, "endSeconds": 5.1},
                "videoPath": "retained-source.mp4",
                "sourceWindowAttemptIndex": 0,
            }],
        }],
    }), encoding="utf-8")
    _queries, candidates = youtube.load_youtube_candidate_prefetch(
        manifest, source_plan_path=plan,
    )["exercise"]
    candidate = candidates["retained"]
    assert candidate.source_window_hint == {"startSeconds": 3.2666667, "endSeconds": 5.1}
    assert candidate.source_video_path == "retained-source.mp4"
    assert candidate.source_window_attempt_index == 0
