"""Discovered videos are searched for repetition windows like a local one."""
import json
from types import SimpleNamespace

import numpy as np

from exercise_motion_v2.orchestrate import slow_motion, windows


def test_discovered_videos_take_turns_until_the_search_budget(tmp_path, monkeypatch):
    contract = tmp_path / "contract.json"
    contract.write_text(json.dumps({"completionMode": "return_to_start"}))
    spans = {"a.mp4": [(12.0, 16.0), (20.0, 24.0), (30.0, 34.0), (40.0, 44.0)], "b.mp4": [(8.0, 11.0)]}
    monkeypatch.setattr(windows, "sampled_pose", lambda video, *_: (video.name, 1.0))
    monkeypatch.setattr(windows, "repetition_spans", lambda frames, *_, **__: spans[frames])
    replay = {"a.mp4": [(11.0, 17.0)]}  # edited-in slow motion: never offered
    monkeypatch.setattr(windows.slow_motion, "slowed_spans", lambda video: replay.get(video.name, []))
    args = SimpleNamespace(video=None, prepared_only=False, contract=contract, out_dir=tmp_path, pose_model="m")
    state = {"selected": [{"id": name, "video": f"{name}.mp4", "start": 0.0, "end": 4.0} for name in "ab"]}

    rows = list(windows.alternatives(args, state, []))

    assert [(r["id"], r["start"]) for r in rows[2:]] == [("a", 20.0), ("b", 8.0), ("a", 30.0), ("a", 40.0)]
    assert all(r["measured"] for r in rows[2:]) and state["selected"] == rows


def test_a_runs_own_sampled_pose_is_redone_for_another_detector(tmp_path, monkeypatch):
    monkeypatch.setenv("MWA_MOTION_CACHE", str(tmp_path / "cache"))
    video, own = tmp_path / "v.mp4", tmp_path / "run" / "video_pose.json"
    video.write_bytes(b"video")
    checkpoint, decoded = ["a"], []
    monkeypatch.setattr(windows.observe.vitpose, "provenance", lambda: {"detectorCheckpointSha256": checkpoint[0]})
    monkeypatch.setattr(windows.observe, "_probe", lambda path: (64, 32, 10.0, [0.0]))
    monkeypatch.setattr(windows.observe, "_frames", lambda *_, **__: decoded.append(checkpoint[0]) or iter(()))
    monkeypatch.setattr(windows.observe, "detect_batches", lambda model, images: iter(()))
    for name in ("a", "a", "b", "b"):
        checkpoint[0] = name
        windows.sampled_pose(video, own, windows.observe.vitpose.MODEL)
    assert decoded == ["a", "b"]

    # an every-frame record counts only if this checkpoint and code made it
    record = tmp_path / "clip" / "detector_pose.json"
    record.parent.mkdir()
    (record.parent / "clip.source_frame_clock.json").write_text(json.dumps(
        {"sourceVideoSha256": "s", "frames": [{"sourceFrameIndex": 0}]}))
    made = {"detectorModel": windows.observe.vitpose.MODEL, "detectorCheckpointSha256": "b",
            "detectorCode": windows.observe._code()}
    for changed, kept in (({}, True), ({"detectorCheckpointSha256": "a"}, False), ({"detectorCode": "old"}, False)):
        record.write_text(json.dumps({**made, **changed, "pose": {"frames": [{"joints": {}}]}}))
        found = windows._from_detection(record, "s", windows.observe.vitpose.MODEL, 1, 10.0)
        assert (found is not None) == kept


def test_repeated_frames_are_a_slowed_replay_only_beside_real_time_footage():
    moving = np.full(90, 3.0)
    thirds = np.where(np.arange(90) % 3 == 2, 3.0, 0.1)  # each picture shown three times
    mixed = slow_motion.slowed_frames(np.r_[moving, thirds], 30.0)
    assert mixed[120:].all() and not mixed[:60].any()
    assert not slow_motion.slowed_frames(thirds, 30.0).any()  # repeats all through: a frame-rate conversion
    assert not slow_motion.slowed_frames(np.r_[moving, np.full(90, 0.1)], 30.0).any()  # a still picture
