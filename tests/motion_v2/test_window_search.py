"""Discovered videos are searched for repetition windows like a local one."""
import json
from types import SimpleNamespace

from exercise_motion_v2.orchestrate import windows


def test_discovered_videos_take_turns_until_the_search_budget(tmp_path, monkeypatch):
    contract = tmp_path / "contract.json"
    contract.write_text(json.dumps({"completionMode": "return_to_start"}))
    spans = {"a.mp4": [(20.0, 24.0), (30.0, 34.0), (40.0, 44.0)], "b.mp4": [(8.0, 11.0)]}
    monkeypatch.setattr(windows, "sampled_pose", lambda video, *_: (video.name, 1.0))
    monkeypatch.setattr(windows, "repetition_spans", lambda frames, *_, **__: spans[frames])
    args = SimpleNamespace(video=None, prepared_only=False, contract=contract, out_dir=tmp_path, pose_model="m")
    state = {"selected": [{"id": name, "video": f"{name}.mp4", "start": 0.0, "end": 4.0} for name in "ab"]}

    rows = list(windows.alternatives(args, state, []))

    assert [(r["id"], r["start"]) for r in rows[2:]] == [("a", 20.0), ("b", 8.0), ("a", 30.0), ("a", 40.0)]
    assert all(r["measured"] for r in rows[2:]) and state["selected"] == rows
