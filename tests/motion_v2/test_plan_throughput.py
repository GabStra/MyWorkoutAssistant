import argparse
import sys
import threading

from exercise_motion_v2 import resources
from exercise_motion_v2.orchestrate import plan


def test_exercises_prepare_together_with_own_logs_and_stage_times(tmp_path, monkeypatch):
    together = threading.Barrier(2, timeout=10)  # breaks if preparation is one exercise at a time

    def prepare(ns, backends):
        together.wait()
        print(f"log of {ns.exercise_key}", file=sys.stderr)
        with resources.card(), resources.timed("reconstruct"):
            pass

    def arguments(definition, data, args, a):
        folder = a.out_dir / definition["id"]
        folder.mkdir(exist_ok=True)
        return ["generate", "--exercise-key", definition["id"], "--contract", "c.json", "--out-dir", str(folder)]

    monkeypatch.setattr(plan.generate, "prepare", prepare)
    monkeypatch.setattr(plan, "preflight", lambda *args: ("ready", "", ["--video", "v.mp4"]))
    monkeypatch.setattr(plan, "_arguments", arguments)
    monkeypatch.setattr(plan, "run_exercise", lambda *args: {"status": "completed", "reason": ""})
    definitions = [{"id": key, "name": key} for key in ("one", "two")]
    rows, stderr = {}, sys.stderr
    options = argparse.Namespace(out_dir=tmp_path, jobs=1, prepare_jobs=2, retry_failed=False,
                                 accept_no_visual_review=True)
    plan._run_all(definitions, {}, {}, rows, options)
    assert sys.stderr is stderr
    for key in ("one", "two"):
        assert (tmp_path / key / "generate.log").read_text() == f"log of {key}\n"
        assert {"prepare", "card_wait", "reconstruct", "fit_review_package"} <= rows[key]["timings"].keys()
