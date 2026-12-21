import hashlib
import json
import os
from pathlib import Path
import shutil

import pytest

from exercise_motion_pkg import bake_and_rank as bake, youtube_sanitization
from exercise_motion_pkg.yolo_track_stabilize import load_workspace_yolo_pose_track
from exercise_motion_pkg.stage_cache import file_identity


def test_legacy_terminal_decision_without_content_identity_is_a_cache_miss(tmp_path):
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    manifest = workspace / 'selection_manifest.json'
    manifest.write_text(json.dumps({'candidateResults': [{
        'exerciseIndex': 0, 'candidateRank': 0,
        'candidate': {'videoId': 'retained-source'},
        'status': 'ready_for_selection',
        'finalSelectionStatus': 'rejected_after_materialized_review',
    }]}))
    os.utime(manifest, (2000., 2000.))
    assert not bake.load_previous_terminal_candidate_results(workspace)


def test_source_render_cache_requires_individual_quality_evidence(tmp_path, monkeypatch):
    from exercise_motion_pkg.segment_detection import DetectionWindow

    video = tmp_path / 'source.mp4'
    video.write_bytes(b'video')
    sheet = tmp_path / 'contact_sheet_01.jpg'
    frames = [tmp_path / 'frame_01.jpg', tmp_path / 'frame_02.jpg']
    calls = []

    def render(**kwargs):
        calls.append(kwargs)
        sheet.write_bytes(b'sheet')
        for frame in frames:
            frame.write_bytes(b'source frame')
        (tmp_path / 'contact_sheet_evidence.json').write_text(json.dumps({
            'selected': [{'imagePath': str(frame)} for frame in frames]}))
        return [sheet]

    monkeypatch.setattr(bake, '_render_video_window_contact_sheet_uncached', render)

    def prepare():
        return bake.render_video_window_contact_sheet(
            video_path=video, window=DetectionWindow(0, 0., 2.),
            output_dir=tmp_path, frame_count=2)

    assert prepare() == [sheet]
    assert prepare() == [sheet]
    assert len(calls) == 1
    frames[0].unlink()
    assert prepare() == [sheet]
    assert len(calls) == 2
    assert frames[0].read_bytes() == b'source frame'
    frames[1].write_bytes(b'wrong interval')
    assert prepare() == [sheet]
    assert len(calls) == 3


def test_legacy_sparse_pose_refresh_uses_local_video_and_reuses_evidence(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from exercise_motion_pkg import pose_prefilter as pose

    video = tmp_path / 'source.mp4'
    video.write_bytes(b'local video')
    legacy = {'scanStrategy': 'spread', 'sampleFps': 8., 'maxSeconds': 32.}
    fresh = {**legacy, 'samplingPolicyVersion': 2, 'dominantPoseSamples': []}
    calls = []

    def infer(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(payload=fresh)

    monkeypatch.setattr(pose, 'run_yolo_pose_prefilter', infer)

    def refresh(payload=legacy):
        return pose.refresh_legacy_spread_pose_evidence(
            payload, video_path=video, output_dir=tmp_path / 'evidence',
            exercise_name='Exercise', contract=None)

    assert refresh() == fresh
    assert refresh() == fresh
    assert len(calls) == 1
    assert calls[0]['video_path'] == video
    assert calls[0]['settings'].sample_fps == 8.
    assert calls[0]['settings'].max_seconds == 32.
    assert refresh(fresh) is fresh
    current = {**fresh, 'samplingPolicyVersion': 3}
    assert refresh(current) is current
    assert refresh({**legacy, 'sampleFps': 1.})['sampleFps'] == 1.
    assert len(calls) == 1
    video.write_bytes(b'different local video')
    assert refresh() == fresh
    assert len(calls) == 2


def test_context_cache_tracks_content_and_interval_not_filename(tmp_path, monkeypatch):
    source, output = tmp_path / "source.mp4", tmp_path / "context.mp4"
    from exercise_motion_pkg import source_frame_clock
    # The trim double emits opaque bytes, not a decodable video.
    monkeypatch.setattr(source_frame_clock, "build_source_frame_clock", lambda **kwargs: kwargs)
    monkeypatch.setattr(source_frame_clock, "write_source_frame_clock", lambda *args, **kwargs: None)
    source.write_bytes(b"one")
    output.write_bytes(b"legacy interval")
    calls = []
    def trim(**kwargs):
        calls.append(kwargs)
        output.write_bytes(source.read_bytes() + str(kwargs['start_seconds']).encode())
    monkeypatch.setattr(bake, "trim_video", trim)
    def prepare(start=0):
        bake.prepare_cached_reconstruction_video(source_path=source, output_path=output, start_seconds=start, end_seconds=4)
    prepare()
    prepare()
    assert len(calls) == 1
    prepare(1)
    assert len(calls) == 2
    stamp = source.stat().st_mtime_ns
    source.write_bytes(b"two")
    os.utime(source, ns=(stamp, stamp))
    prepare(1)
    assert len(calls) == 3
    output.write_bytes(b"corrupt")
    prepare(1)
    assert len(calls) == 4


def test_stabilization_does_not_reuse_another_interval(tmp_path, monkeypatch):
    source = tmp_path / "input.mp4"
    source.write_bytes(b"135 frames")
    output = tmp_path / "input" / "reconstruction_inference_yolo_stabilized.mp4"
    output.parent.mkdir()
    output.write_bytes(b"169 legacy frames")
    metadata = output.parent / "reconstruction_yolo_track_stabilization.json"
    metadata.write_text(json.dumps({"policyVersion": bake.YOLO_TRACK_STABILIZATION_POLICY_VERSION, "applied": True}))
    calls = []
    monkeypatch.setattr(bake, "load_workspace_yolo_pose_track", lambda _: {"frames": []})
    def stabilize(**kwargs):
        calls.append(kwargs)
        output.write_bytes(source.read_bytes())
        metadata.write_text(json.dumps({"applied": True, "reason": "tracked"}))
        return output
    monkeypatch.setattr(bake, "_stabilize_reconstruction_inference_video_to_yolo_track_uncached", stabilize)
    def prepare(start=0):
        return bake.stabilize_reconstruction_inference_video_to_yolo_track(candidate_workspace=tmp_path,
                    inference_video_path=source, selected_start_seconds=start)
    prepare()
    assert output.read_bytes() == b"135 frames"
    prepare()
    assert len(calls) == 1
    source.write_bytes(b"different same-length interval")
    prepare()
    prepare(1)
    assert len(calls) == 3


def test_sanitizer_does_not_trust_preserved_modification_time(tmp_path, monkeypatch):
    source = tmp_path / "video.mp4"
    output = tmp_path / "video_sanitized.mp4"
    source.write_bytes(b"first")
    calls = []
    def sanitize(path):
        calls.append(path)
        output.write_bytes(path.read_bytes())
        return output
    monkeypatch.setattr(youtube_sanitization, "_sanitize_downloaded_video_uncached", sanitize)
    youtube_sanitization.sanitize_downloaded_video(source)
    youtube_sanitization.sanitize_downloaded_video(source)
    assert len(calls) == 1
    stamp = source.stat().st_mtime_ns
    source.write_bytes(b"other")
    os.utime(source, ns=(stamp, stamp))
    youtube_sanitization.sanitize_downloaded_video(source)
    assert output.read_bytes() == b"other" and len(calls) == 2


def test_stabilization_track_must_belong_to_selected_video(tmp_path):
    video = tmp_path / "input" / "selected_segment.mp4"
    video.parent.mkdir()
    video.write_bytes(b"current interval")
    root = tmp_path / "segment_detection"
    root.mkdir()
    stale = root / "pre_reconstruction_source_candidates" / "deterministic_confirmation" / "source_candidate_A" / "exact_source_pose_reference.json"
    stale.parent.mkdir(parents=True)
    stale.write_text(json.dumps({"sourceVideoSha256": "old", "pose": {"frames": ["wrong"]}}))
    assert load_workspace_yolo_pose_track(tmp_path) is None
    canonical = root / "exact_source_pose_reference.json"
    canonical.write_text(json.dumps({"sourceVideoSha256": file_identity(video)["sha256"],
                                    "pose": {"frames": ["current"]}}))
    assert load_workspace_yolo_pose_track(tmp_path) == {"frames": ["current"]}


def test_foot_landmark_cache_follows_identical_video_and_current_model(tmp_path, monkeypatch):
    from exercise_motion_pkg.caching import foot_landmarks as foot

    source = tmp_path / "source_candidate_A" / "selected_segment.mp4"
    target = tmp_path / "input" / "selected_segment.mp4"
    source.parent.mkdir()
    target.parent.mkdir()
    source.write_bytes(b"same selected clip")
    target.write_bytes(source.read_bytes())
    model = tmp_path / "pose_landmarker.task"
    model.write_bytes(b"model v1")
    monkeypatch.delenv("EXERCISE_MOTION_FOOT_LANDMARK_MODEL", raising=False)
    monkeypatch.setattr(foot, "_model_asset_path", lambda: model)

    video_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    model_hash = hashlib.sha256(model.read_bytes()).hexdigest()
    cache = source.parent / "foot_landmarks" / (
        f"{video_hash}.{model_hash[:16]}.v{foot.OBSERVATION_CACHE_VERSION}.json"
    )
    payload = {
        "available": True,
        "policyVersion": foot.POLICY_VERSION,
        "observationCacheVersion": foot.OBSERVATION_CACHE_VERSION,
        "sourceVideoSha256": video_hash,
        "modelSha256": model_hash,
        "source": "mediapipe_full_heel_forefoot",
        "fps": 30.0,
        "frames": [],
    }
    cache.parent.mkdir()
    cache.write_text(json.dumps(payload), encoding="utf-8")

    assert foot.copy_foot_landmark_cache(source, target)
    monkeypatch.setattr(foot, "_model_path", lambda: pytest.fail("cache hit must not load a model"))
    assert foot.observe_foot_landmarks(target) == payload

    target.write_bytes(b"different clip")
    assert not foot.copy_foot_landmark_cache(source, target)
    shutil.copy2(source, target)
    cache.write_bytes(b"\xff")
    assert not foot.copy_foot_landmark_cache(source, target)
    cache.write_text(json.dumps(payload), encoding="utf-8")
    model.write_bytes(b"model v2")
    assert not foot.copy_foot_landmark_cache(source, target)


def test_host_memos_recheck_in_place_rewrites_with_restored_mtime(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace
    from exercise_motion_pkg.discovery import discovery_vision

    path = tmp_path / "source.mp4"
    reads = []

    class Capture:
        def __init__(self, filename):
            reads.append(filename)

        def isOpened(self):
            return True

        def read(self):
            return path.read_bytes() == b"good", SimpleNamespace(size=4)

        def release(self):
            pass

    monkeypatch.setitem(sys.modules, "cv2", SimpleNamespace(VideoCapture=Capture))
    for content in (b"good", b"bad!", b"good"):
        path.write_bytes(content)
        os.utime(path, ns=(1700000000000000000,) * 2)
        digest = hashlib.sha256(content).hexdigest()
        assert bake.source_video_bytes_sha256(path) == digest
        assert bake.vlm_model_file_identity(path)["sha256"] == digest
        assert bake._skeleton_content_identity(path) == ("sha256", digest)
        assert discovery_vision.youtube_preview_is_readable(path) == (content == b"good")
        if content == b"good":
            assert discovery_vision.youtube_preview_is_readable(path)
    assert reads == [str(path)] * 3
