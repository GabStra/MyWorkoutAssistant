"""Detector jumps do not hide repetitions, and a rejected fit moves on to another window."""
import argparse
import json

import numpy as np

from exercise_motion_v2.orchestrate import generate, plan
from exercise_motion_v2.source import repetition
from exercise_motion_v2.track2d import clean


def test_isolated_keypoint_jumps_are_removed_from_the_search_track():
    frames = []
    for i in range(60):
        height = 0.4 + 0.1 * np.sin(i / 10)
        joints = {"left_shoulder": [0.4, 0.3], "right_shoulder": [0.6, 0.3], "left_hip": [0.45, 0.6],
                  "right_hip": [0.55, 0.6], "left_wrist": [0.3, height]}
        if i in (20, 21, 40):
            joints["left_wrist"] = [0.9, 0.9]
        frames.append({"sourceTimeSec": i / 30, "joints": joints})

    points, seen, names = repetition._track(clean(frames, 1.0), 1.0)

    wrist = names.index("left_wrist")
    assert np.ptp(points[:, wrist, 0]) < 1e-9 and np.ptp(points[:, wrist, 1]) < 0.21
    assert list(np.flatnonzero(~seen[:, wrist])) == [20, 21, 40]


def test_rejected_windows_send_the_exercise_round_again(tmp_path, monkeypatch):
    folder = tmp_path / "one"
    windows = ["a@0.0", "a@5.0"]
    tried = []

    def prepare(ns, backends):
        state = folder / generate.STATE
        rejected = json.loads(state.read_text())["fitRejected"] if state.exists() else {}
        key = next(w for w in windows if w not in rejected)
        tried.append(key)
        state.write_text(json.dumps({"selected": [{"id": "a", "start": float(key[2:])}], "clips": {key: {}},
                                     "fitRejected": rejected}))

    def run_exercise(*_):
        if len(tried) == 1:
            generate._reject_windows(argparse.Namespace(out_dir=folder), "gates")
            return {"status": "failed", "reason": "generate exited 1"}
        return {"status": "completed", "reason": ""}

    def arguments(definition, data, args, a):
        folder.mkdir(exist_ok=True)
        return ["generate", "--exercise-key", "one", "--contract", "c.json", "--out-dir", str(folder)]

    monkeypatch.setattr(plan.generate, "prepare", prepare)
    monkeypatch.setattr(plan, "preflight", lambda *args: ("ready", "", ["--video", "v.mp4"]))
    monkeypatch.setattr(plan, "_arguments", arguments)
    monkeypatch.setattr(plan, "run_exercise", run_exercise)
    rows = {}
    options = argparse.Namespace(out_dir=tmp_path, jobs=1, prepare_jobs=1, retry_failed=False,
                                 accept_no_visual_review=True)
    plan._run_all([{"id": "one", "name": "one"}], {}, {}, rows, options)

    assert tried == windows and rows["one"]["status"] == "completed"


def test_an_output_review_rejects_only_the_window_it_saw(tmp_path):
    output = tmp_path / "output"
    (output / "one/wear").mkdir(parents=True)
    (output / "v2_manifest.json").write_text(json.dumps(
        {"winner": {"exerciseKey": "one", "meta": {"sourceVideoSha256": "bbb"}}}))
    (output / "one/wear/skeleton.preview.json").write_text(json.dumps(
        {"frames": [{"sourceFrameIndex": 12}, {"sourceFrameIndex": 18}]}))
    clips = {}
    for key, sha, first in (("a@0.0", "aaa", 10), ("b@0.0", "bbb", 10), ("b@5.0", "bbb", 100)):
        clock = tmp_path / f"{key}.json"
        clock.write_text(json.dumps({"sourceVideoSha256": sha, "frames": [
            {"sourceFrameIndex": first}, {"sourceFrameIndex": first + 20}]}))
        clips[key] = {"selected_clock_path": str(clock)}
    state = tmp_path / generate.STATE
    selected = [{"id": key.split("@")[0], "start": float(key.split("@")[1])} for key in clips]

    def rejected(reason):
        state.write_text(json.dumps({"selected": selected, "clips": clips}))
        generate._reject_windows(argparse.Namespace(out_dir=tmp_path), reason)
        return sorted(json.loads(state.read_text())["fitRejected"])

    assert rejected("output review reviewed: limbsMatchVideo") == ["b@0.0"]
    assert rejected("the fit or its gates: loopMotion") == sorted(clips)
    (output / "v2_manifest.json").unlink()
    assert rejected("output review reviewed: limbsMatchVideo") == sorted(clips)
