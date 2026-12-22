"""CLI batches use independent selectors and keep failures alongside successful exports."""
import json
from types import SimpleNamespace

import numpy as np
import pytest

from exercise_motion_v2.contracts import Check, FitResult, PoseTrack, SourceClip, Verdict
from exercise_motion_v2.orchestrate import StageSet, __main__ as cli


def source(clip):
    if clip.exercise_key == "broken":
        raise ValueError("unreadable input")
    return PoseTrack(np.arange(2.0), np.zeros((2, 1, 3)), ("pelvis",), np.ones((2, 1)))


def validate(pose, fit, report, *, clip, meta):
    return Verdict((Check("movement", clip.exercise_key != "rejected", 0, 1, "validate"),))


def select(candidates):
    assert len({c.clip.exercise_key for c in candidates}) == 1
    return max(candidates, key=lambda c: c.clip.start_s)


def batch(tmp_path, monkeypatch, *keys):
    clips = [SourceClip(str(i), i, i + 1, 30, key) for i, key in enumerate(keys)]
    stages = StageSet(source,
                      lambda pose, **kw: FitResult(pose.joints, np.zeros((2, 1)), (), 0, 1, 480),
                      lambda pose, fit: SimpleNamespace(floor_y=0.0), validate,
                      lambda c: {"video": c.clip.video_sha}, select, gpu=frozenset())
    monkeypatch.setattr(cli, "load_stages", lambda spec, inputs, cache=None: stages)
    monkeypatch.setattr(cli, "load_clips", lambda *args: (clips, {c.video_sha: "raw" for c in clips}))
    return ["run", "--clips-json", "clips.json", "--cache-dir", str(tmp_path / "cache"),
            "--out-dir", str(tmp_path)]


def test_independent_selection_and_resume(tmp_path, monkeypatch):
    args = batch(tmp_path, monkeypatch, "first", "second", "first")
    assert cli.main(args) == 0
    run = json.loads((tmp_path / cli.MANIFEST).read_text())
    selection = json.loads((tmp_path / "selection_manifest.json").read_text())
    assert run["winner"] is selection["winner"] is None
    assert [r["exerciseKey"] for r in run["receipts"] if r["stage"] == "select"] == ["first", "second"]
    for key, video in (("first", "2"), ("second", "1")):
        assert run["winners"][key]["videoSha"] == video
        assert selection["winners"][key]["directory"] == str(tmp_path / key)
        assert json.loads((tmp_path / key / "wear/skeleton.preview.json").read_text()) == {"video": video}
    assert cli.main(args) == 0
    resumed = json.loads((tmp_path / cli.MANIFEST).read_text())["emitted"]["resumed"]
    assert resumed == dict.fromkeys(["first#0", "first#1", "second#0", "winner:first", "winner:second"], True)


def test_failed_and_rejected_groups_do_not_hide_or_block_success(tmp_path, monkeypatch):
    args = batch(tmp_path, monkeypatch, "broken", "rejected", "accepted")
    assert cli.main(args) == 1
    run = json.loads((tmp_path / cli.MANIFEST).read_text())
    assert run["failures"] == ["source[broken#0] failed: ValueError: unreadable input"]
    selection = json.loads((tmp_path / "selection_manifest.json").read_text())
    for doc in (run, selection):
        assert doc["winners"]["accepted"]["exerciseKey"] == "accepted"
        assert doc["winners"]["rejected"] is doc["winners"]["broken"] is None
    assert selection["candidates"][0]["failedChecks"] == ["movement"]
    assert (tmp_path / "accepted/manifest.json").exists()
    assert not (tmp_path / "rejected").exists()


@pytest.mark.parametrize("keys,extra", [(("A B", "a-b"), []), (("a", "b"), ["--package", "one.json"])])
def test_ambiguous_destinations_are_rejected_before_generation(tmp_path, monkeypatch, keys, extra):
    assert cli.main(batch(tmp_path, monkeypatch, *keys) + extra) == 2
    assert not (tmp_path / "cache").exists()


def test_empty_checkpoint_cannot_authorize_resume(tmp_path, monkeypatch):
    args = batch(tmp_path, monkeypatch, "first")
    assert cli.main(args) == 0
    cp = tmp_path / "first/generation_checkpoint.json"
    cp.write_text(json.dumps({**json.loads(cp.read_text()), "outputs": []}))
    assert cli.main(args) == 0
    assert len(json.loads(cp.read_text())["outputs"]) == 5
    assert not json.loads((tmp_path / cli.MANIFEST).read_text())["emitted"]["resumed"]["winner"]


def test_explicit_fallback_preserves_legacy_failure_code(tmp_path, monkeypatch):
    args = batch(tmp_path, monkeypatch, "rejected")
    monkeypatch.setattr(cli, "run_legacy", lambda args: 75)
    assert cli.main(args + ["--legacy-fallback", "--", "bake-and-rank"]) == 75
    receipt = json.loads((tmp_path / "v2_manifest.json").read_text())
    assert receipt["fallback"] == "legacy exit 75" and receipt["winner"] is None
