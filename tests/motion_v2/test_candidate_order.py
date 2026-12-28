import argparse
import json
import sys
import types
from types import SimpleNamespace

from exercise_motion_v2.discovery import run
from exercise_motion_v2.orchestrate import generate


def _arguments(tmp_path, videos):
    contract = tmp_path / "contract.json"
    contract.write_text(json.dumps({"completionMode": "return_to_start", "motionContext": {}}))
    parser = argparse.ArgumentParser()
    generate.register_parser(parser.add_subparsers())
    return parser.parse_args(["generate", "--exercise-key", "k", "--contract", str(contract),
                              "--accept-no-visual-review", "--no-package", "--out-dir", str(tmp_path / "out")])


def _fake(monkeypatch, verdicts, prepared):
    """Three selected sources; ``verdicts`` maps the fitted source to the fit's exit code."""
    def select(a, contract, state, save):
        state["selected"] = [{"id": name, "video": name, "start": 0, "end": 0} for name in "abc"]
        save()

    def one(a, row, base, backends):
        prepared.append(row["id"])
        return {**base, "registration_path": row["id"]}

    fitted = []

    def fit(a, contract, clips, unused=()):
        fitted.append([clip["registration_path"] for clip in clips])
        code = verdicts[fitted[-1][0]]
        return code, "the fit or its gates: limb_stalls" if code else ""

    monkeypatch.setattr(generate, "_select", select)
    monkeypatch.setattr(generate, "_prepare", one)
    monkeypatch.setattr(generate, "_prepare_key", lambda a, row: [])
    monkeypatch.setattr(generate, "_fit", fit)
    monkeypatch.setattr(generate, "alternatives", lambda a, state, clips, want=1, search=True: iter(list(state["selected"])))
    return fitted


def test_sources_are_tried_in_order_until_one_passes(tmp_path, monkeypatch):
    prepared = []
    fitted = _fake(monkeypatch, {"a": generate.EXIT_REJECTED, "b": generate.EXIT_OK, "c": generate.EXIT_OK}, prepared)
    a = _arguments(tmp_path, [])
    assert generate._generate(a) == generate.EXIT_OK
    # once "a" is turned down the rest are prepared together, then judged in order until one passes
    assert prepared == ["a", "b", "c"] and fitted == [["a"], ["b"]]
    assert generate.no_good_video(a.out_dir) == ""


def test_no_passing_source_is_reported_as_no_good_video(tmp_path, monkeypatch, capsys):
    prepared = []
    fitted = _fake(monkeypatch, dict.fromkeys("abc", generate.EXIT_REJECTED), prepared)
    a = _arguments(tmp_path, [])
    assert generate._generate(a) == generate.EXIT_REJECTED
    assert fitted == [["a"], ["b"], ["c"]]
    assert generate.no_good_video(a.out_dir).startswith("no good video: none of 3")
    assert "limb_stalls" in capsys.readouterr().err


def test_a_processing_error_is_not_a_verdict_on_the_videos(tmp_path):
    path = tmp_path / generate.STATE
    path.write_text(json.dumps({"failures": {"a@0": "RuntimeError: out of memory"}, "selected": []}))
    generate._no_source(path)
    assert generate.no_good_video(tmp_path) == ""


def test_screen_takes_the_motion_view_memoizes_and_orders(tmp_path, monkeypatch):
    calls = []

    def screen_video(video, view):
        calls.append((video, view))
        return SimpleNamespace(ok=video != "bad", score={"bad": 0.9, "low": 0.2, "high": 0.8}[video], reasons=[])

    monkeypatch.setitem(sys.modules, "exercise_motion_v2.discovery.screen",
                        types.SimpleNamespace(screen_video=screen_video))
    screen = run.screener({"motionContext": {"exerciseDefinition": {"motionView": "side"}}})
    videos = ["bad", "low", "high"]
    assert sorted(videos, key=lambda v: run.screen_order(screen(v))) == ["high", "low", "bad"]
    assert calls == [(v, "side") for v in videos]
    assert run.screener({"motionContext": {}})("low") is None


def test_videos_prepared_ahead_are_judged_in_the_order_tried(tmp_path, monkeypatch):
    prepared = []
    fitted = _fake(monkeypatch, {"a": generate.EXIT_REJECTED, "b": generate.EXIT_OK, "c": generate.EXIT_OK}, prepared)

    def one(a, row, base, backends):
        prepared.append(row["id"])
        row["preparedFor"] = []
        return {**base, "registration_path": row["id"], "raw_motion_path": row["id"]}

    together = []
    monkeypatch.setattr(generate, "_prepare", one)
    monkeypatch.setattr(generate, "_run_stages", lambda a, clips, *extra: together.append(len(clips)))
    assert generate._generate(_arguments(tmp_path, [])) == generate.EXIT_OK
    assert prepared == ["a", "b", "c"] and together == [2] and fitted == [["a"], ["b"]]
