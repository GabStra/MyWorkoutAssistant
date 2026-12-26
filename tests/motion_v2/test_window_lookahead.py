"""Windows prepared together must get the verdict that fitting them one at a time would give."""
import json
from types import SimpleNamespace

from exercise_motion_v2.orchestrate import generate
from exercise_motion_v2.orchestrate.policy import EXIT_OK, EXIT_REJECTED


def _state(tmp_path, keys, searched=True):
    rows = [{"id": key, "start": 0.0, **({"searched": True} if searched else {})} for key in keys]
    clips = {f"{key}@0.0": {"registration_path": key} for key in keys}
    path = tmp_path / generate.STATE
    path.write_text(json.dumps({"selected": rows, "clips": clips, "failures": {}}))
    return path, list(clips.values())


def test_first_window_in_search_order_wins_and_later_ones_are_forgotten(tmp_path, monkeypatch):
    path, clips = _state(tmp_path, ["a", "b", "c"])
    fitted = []
    monkeypatch.setattr(generate, "_run_stages", lambda a, given, *extra: fitted.append(len(given)))
    verdicts = {"a": (EXIT_REJECTED, "gates"), "b": (EXIT_OK, ""), "c": (EXIT_OK, "")}
    monkeypatch.setattr(generate, "_fit", lambda a, contract, given, unused=(): verdicts[given[0]["registration_path"]])

    trials = generate._trials(path, clips)
    assert generate._in_order(SimpleNamespace(out_dir=tmp_path, defer_review=False), {}, trials) == (EXIT_OK, "")

    state = json.loads(path.read_text())
    assert fitted == [3]
    assert state["fitRejected"] == {"a@0.0": "gates"}
    assert [row["id"] for row in state["selected"]] == ["a", "b"] and list(state["clips"]) == ["a@0.0", "b@0.0"]


def test_deferred_review_keeps_the_windows_it_may_still_need(tmp_path, monkeypatch):
    path, clips = _state(tmp_path, ["a", "b"])
    monkeypatch.setattr(generate, "_run_stages", lambda a, given, *extra: EXIT_OK)
    monkeypatch.setattr(generate, "_fit", lambda a, contract, given, unused=(): (EXIT_OK, ""))
    generate._in_order(SimpleNamespace(out_dir=tmp_path, defer_review=True), {}, generate._trials(path, clips))
    assert len(json.loads(path.read_text())["selected"]) == 2


def test_given_videos_are_still_fitted_and_scored_together(tmp_path):
    path, clips = _state(tmp_path, ["a", "b"], searched=False)
    assert generate._trials(path, clips) == []


def test_path_report_is_recorded_for_the_winner_and_cannot_fail_the_run(tmp_path, monkeypatch):
    from exercise_motion_v2 import path_check

    manifest = tmp_path / "output" / "v2_manifest.json"
    manifest.parent.mkdir()
    manifest.write_text(json.dumps({"winner": {"knownGaps": []}}))
    monkeypatch.setattr(generate, "_attempt", lambda a: (EXIT_OK, ""))
    args = SimpleNamespace(out_dir=tmp_path, prepared_only=True)

    def broken(folder):
        raise ZeroDivisionError("no torso")

    for check, expected in ((lambda folder: {"flagged": ["hips"]}, {"flagged": ["hips"]}),
                            (broken, {"error": "ZeroDivisionError: no torso"})):
        monkeypatch.setattr(path_check, "check_output", check)
        assert generate._generate(args) == EXIT_OK
        assert json.loads(manifest.read_text()) == {"winner": {"knownGaps": []}, "path_report": expected}
