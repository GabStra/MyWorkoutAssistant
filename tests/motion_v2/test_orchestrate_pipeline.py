import importlib
import json
import sys
import threading
from dataclasses import replace

import numpy as np
import pytest

from exercise_motion_v2.contracts import Candidate, Check, FitResult, PoseTrack, SourceClip, Verdict
from exercise_motion_v2.orchestrate import Pipeline, Policy, RetryableError, StageSet
from exercise_motion_v2.orchestrate import __main__ as cli
from exercise_motion_v2.orchestrate.policy import EXIT_OK, EXIT_REJECTED, EXIT_USAGE

CALLS: dict[str, int] = {}
BUDGETS: list[float] = []


def _count(name):
    CALLS[name] = CALLS.get(name, 0) + 1


def source(clip):
    _count("source")
    return PoseTrack(np.arange(3.0), np.zeros((3, 1, 3)), ("j",), np.ones((3, 1)))


def fit(pose, attempt=0, budget_s=0.0):
    _count("fit")
    BUDGETS.append(budget_s)
    return FitResult(pose.joints + attempt, np.zeros((3, 1)), (), float(attempt), 10, 10)


def physics(pose, f):
    _count("physics")
    return f


def validate(pose, f, report=None, clip=None, meta=None):
    _count("validate")
    ok = f.objective >= ACCEPT_ATTEMPT[0]
    return Verdict((Check("gate", ok, f.objective, ACCEPT_ATTEMPT[0], "validate"),), ("incline support gap",))


ACCEPT_ATTEMPT = [0]


def render(c):
    _count("render")
    return {"views": ["front", "side", "top"]}


def select(cands):
    _count("select")
    return cands[0]


def make(**kw):
    return StageSet(source, fit, physics, validate, render, select, **kw)


@pytest.fixture(autouse=True)
def _reset():
    CALLS.clear(); BUDGETS.clear(); ACCEPT_ATTEMPT[0] = 0


CLIP = SourceClip("sha", 0.0, 1.0, 30.0, "lateral")


def test_cold_then_warm_reuses_every_stage(tmp_path):
    cold = Pipeline(make(), tmp_path).run([CLIP])
    assert cold.winner and cold.winner.verdict.known_gaps == ("incline support gap",)
    n = dict(CALLS)
    warm = Pipeline(make(), tmp_path).run([CLIP])
    assert CALLS == n and warm.winner is not None
    assert all(r.hit for r in warm.records) and not any(r.hit for r in cold.records)
    assert all(r.peak_rss_kib > 0 and r.seconds >= 0 for r in cold.records)


def test_invalidation_on_version_and_settings(tmp_path):
    Pipeline(make(), tmp_path).run([CLIP])
    base = CALLS["fit"]
    Pipeline(make(versions={"fit": "2"}), tmp_path).run([CLIP])
    assert CALLS["fit"] == base + 1 and CALLS["source"] == 1  # only fit and downstream rerun
    Pipeline(make(versions={"fit": "2"}), tmp_path, Policy(fit_budget_s=200.0)).run([CLIP])
    assert CALLS["fit"] == base + 2 and CALLS["source"] == 1


def test_invalidation_on_code_change(tmp_path, monkeypatch):
    # Same-size edits within one second can reuse timestamp-based Python bytecode.
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    mod = tmp_path / "codemod.py"
    mod.write_text("def f(x):\n    return x + 1\n")
    sys.path.insert(0, str(tmp_path))
    try:
        from exercise_motion_v2.stages import Stage, StageRunner
        import codemod
        r = StageRunner(tmp_path / "c")
        assert r.run(Stage("s", codemod.f), 1) == 2
        mod.write_text("def f(x):\n    return x + 2\n")
        importlib.reload(codemod)
        assert codemod.f(1) == 3
        assert r.run(Stage("s", codemod.f), 1) == 3
    finally:
        sys.path.remove(str(tmp_path)); sys.modules.pop("codemod", None)


def test_retry_bounded_and_budget_never_lowered(tmp_path):
    ACCEPT_ATTEMPT[0] = 99  # never accepted
    res = Pipeline(make(), tmp_path, Policy(max_fit_attempts=2)).run([CLIP])
    assert CALLS["fit"] == 2 and res.winner is None and not res.failures
    assert BUDGETS == [360.0, 360.0] and "render" not in CALLS


def test_retry_succeeds_on_second_attempt(tmp_path):
    ACCEPT_ATTEMPT[0] = 1
    res = Pipeline(make(), tmp_path).run([CLIP])
    assert res.winner.meta["attempt"] == 1 and CALLS["fit"] == 2 and CALLS["render"] == 1
    first, second = [r for r in res.records if r.stage == "validate"]
    assert first.failed_checks and not second.failed_checks


def test_deadline_shrinks_only_for_reserve_and_skips_hopeless(tmp_path):
    p = Policy(candidate_deadline_s=500.0)
    Pipeline(make(), tmp_path, p).run([CLIP])
    assert BUDGETS[0] == pytest.approx(320.0, abs=1.0)  # 500 - 180 reserve
    CALLS.clear()
    res = Pipeline(make(), tmp_path / "x", Policy(candidate_deadline_s=200.0)).run([CLIP])
    assert "fit" not in CALLS and res.failures and res.failures[0].stage == "fit"


def test_transient_retry_is_bounded(tmp_path):
    state = {"n": 0}

    def flaky(pose, attempt=0, budget_s=0.0):
        state["n"] += 1
        if state["n"] < 3:
            raise RetryableError("gpu busy")
        return fit(pose, attempt, budget_s)

    ok = Pipeline(StageSet(source, flaky, physics, validate, render, select), tmp_path,
                  Policy(max_transient_retries=2)).run([CLIP])
    assert ok.winner and [r.status for r in ok.records].count("retry") == 2
    state["n"] = -10
    bad = Pipeline(StageSet(source, flaky, physics, validate, render, select), tmp_path / "b",
                   Policy(max_transient_retries=1)).run([CLIP])
    assert bad.winner is None and bad.failures[0].stage == "fit"


def test_failure_propagates_per_candidate_without_stopping_others(tmp_path):
    def picky(clip):
        if clip.exercise_key == "bad":
            raise ValueError("unreadable")
        return source(clip)

    sset = StageSet(picky, fit, physics, validate, render, select)
    res = Pipeline(sset, tmp_path).run([SourceClip("a", 0, 1, 30, "bad"), CLIP])
    assert len(res.failures) == 1 and res.failures[0].stage == "source"
    assert isinstance(res.failures[0].cause, ValueError)
    assert res.winner.clip.exercise_key == "lateral"
    assert any(r.status == "failed" for r in res.records)


def test_gpu_stages_are_serialized(tmp_path):
    from exercise_motion_v2.orchestrate.resources import ResourceGate
    gate, live, peak = ResourceGate(tmp_path, gpu_wait_s=20), [0], [0]

    def work(i):
        with gate.admit("gpu", f"k{i}"):
            live[0] += 1; peak[0] = max(peak[0], live[0])
            threading.Event().wait(0.05)
            live[0] -= 1

    ts = [threading.Thread(target=work, args=(i,)) for i in range(4)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert peak[0] == 1


def _stub_edges(monkeypatch, clips_path):
    """Replace file-reading/emitting edges: these tests cover the CLI contract only."""
    monkeypatch.setattr(cli, "load_stages", lambda spec, inputs, cache=None: make())
    monkeypatch.setattr(cli, "load_clips", lambda path, cycles, recon=None, cache=None: ([CLIP], {}))
    monkeypatch.setattr(cli, "emit_run", lambda *a: {})


def test_cli_run_manifest_and_exit_codes(tmp_path, monkeypatch):
    clips = tmp_path / "clips.json"
    clips.write_text(json.dumps([{"video_sha": "s", "start_s": 0, "end_s": 1, "fps": 30, "exercise_key": "lat"}]))
    _stub_edges(monkeypatch, clips)
    args = ["run", "--clips-json", str(clips), "--stages", "x:y", "--cache-dir", str(tmp_path / "c"),
            "--out-dir", str(tmp_path / "o")]
    assert cli.main(args) == EXIT_OK
    m = json.loads((tmp_path / "o" / "v2_manifest.json").read_text())
    assert m["winner"]["exerciseKey"] == "lateral" and m["receipts"] and m["fallback"] == "not-requested"
    ACCEPT_ATTEMPT[0] = 99
    assert cli.main(args[:-1] + [str(tmp_path / "o2")] + ["--cache-dir", str(tmp_path / "c2")]) == EXIT_REJECTED
    assert cli.main(["run"]) == EXIT_USAGE


def test_legacy_fallback_only_on_request(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(cli, "run_legacy", lambda a: calls.append(list(a)) or 0)
    ACCEPT_ATTEMPT[0] = 99
    clips = tmp_path / "c.json"
    clips.write_text("[]")
    _stub_edges(monkeypatch, clips)
    base = ["run", "--clips-json", str(clips), "--stages", "x:y", "--cache-dir", str(tmp_path / "c"),
            "--out-dir", str(tmp_path / "o")]
    assert cli.main(base) == EXIT_REJECTED and not calls
    assert cli.main(base + ["--legacy-fallback", "--", "bake-and-rank", "--candidates-json", "z"]) == EXIT_OK
    assert calls == [["bake-and-rank", "--candidates-json", "z"]]


def test_retained_evidence_is_passed_and_part_of_source_identity(tmp_path, monkeypatch):
    from exercise_motion_v2.orchestrate import stagefactory
    from exercise_motion_v2.orchestrate.clips import load_clips

    raw, camera, contact = (tmp_path / name for name in ("raw", "registration", "contacts"))
    for path in (raw, camera, contact):
        path.write_text(path.name)
    manifest = tmp_path / "clips.json"
    manifest.write_text(json.dumps([dict(video_sha="", start_s=0, end_s=0, fps=30, exercise_key="test",
                                         raw_motion_path=str(raw), registration_path=str(camera),
                                         contact_path=str(contact))]))
    (clip,), inputs = load_clips(manifest)
    calls = []

    def capture(*paths):
        calls.append(paths)
        raise ValueError("stop before refinement")

    monkeypatch.setattr(stagefactory, "build_source", capture)
    with pytest.raises(ValueError, match="stop before refinement"):
        stagefactory.build_stages(inputs).source(clip)
    assert calls == [(str(raw), str(camera), str(contact))]
    contact.write_text("changed")
    (updated,), _ = load_clips(manifest)
    assert updated.video_sha == clip.video_sha and updated.contact_sha != clip.contact_sha


def test_selected_score_is_also_on_the_emitted_candidate(tmp_path):
    from dataclasses import replace
    from exercise_motion_v2.orchestrate.emit import selection_doc
    from exercise_motion_v2.orchestrate.stagefactory import build_stages

    native = build_stages({})
    stages = replace(make(), select=native.select, score=native.score)
    result = Pipeline(stages, tmp_path).run([CLIP])
    selection = selection_doc(result.candidates, result.winner, {})
    assert selection["winner"]["score"] == selection["candidates"][0]["score"] == 0.95


def test_rejected_initialization_preserves_every_solver_attempt(tmp_path):
    ACCEPT_ATTEMPT[0] = 1

    def initialize(pose):
        return FitResult(pose.joints, np.zeros((3, 1)), (), -1., 0, 480)

    result = Pipeline(make(initialize=initialize), tmp_path).run([CLIP])
    assert result.winner.meta["attempt"] == 1
    assert [r.attempt for r in result.records if r.stage == "validate"] == [-1, 0, 1]
    assert BUDGETS == [360., 360.]
    assert CALLS["render"] == 1


def test_rejected_candidates_seed_the_generator_and_its_motion_is_judged(tmp_path):
    ACCEPT_ATTEMPT[0] = 99  # the kinematic gates reject every attempt
    seeds = []

    def generate(candidate):
        seeds.append(candidate)
        return replace(candidate, verdict=Verdict((Check("physics_stays_up", passed, 0.0, 0.0, "dynamics"),)))

    for passed in (True, False):
        result = Pipeline(make(generate=generate, score=lambda v: 1.0), tmp_path / str(passed)).run([CLIP])
        assert (result.winner is not None) is passed
        assert [f.stage for f in result.failures] == ([] if passed else ["generate"])
        assert seeds[-1].meta["render"] and not seeds[-1].verdict.accepted
    assert Pipeline(make(), tmp_path / "kinematic").run([CLIP]).winner is None


def test_candidates_are_tried_in_order_until_a_generated_motion_passes(tmp_path):
    def rejected(failed, score):
        checks = tuple(Check(str(i), False, 1.0, 0.0, "validate") for i in range(failed))
        return Candidate(CLIP, None, None, Verdict(checks, (str(score),)))

    def accepted(score):
        return Candidate(CLIP, None, None, Verdict((), (str(score),)), score)

    pipeline = type("P", (), {"stages": make(score=lambda v: float(v.known_gaps[0]))})()
    fewest, better, worse = rejected(1, .2), rejected(1, .9), rejected(3, 1.0)
    assert Pipeline._seeds(pipeline, None, [worse, fewest, better]) == [better, fewest, worse]
    winner, other = accepted(.5), accepted(.7)
    assert Pipeline._seeds(pipeline, winner, [other, worse, winner]) == [winner, other]
    assert Pipeline._seeds(pipeline, None, [winner]) == []

    tried = []

    def generate(candidate):
        tried.append(candidate.clip.exercise_key)
        passed = len(tried) == 2
        return replace(candidate, verdict=Verdict((Check("alternation", passed, 0.0, 0.0, "alternation"),)))

    clips = [CLIP, replace(CLIP, start_s=0.1)]
    result = Pipeline(make(generate=generate), tmp_path, workers=1).run(clips)
    assert len(tried) == 2 and result.winner.verdict.accepted
    assert [f.stage for f in result.failures] == ["generate"]


def test_near_tied_seeds_are_ranked_on_their_generated_motion(tmp_path):
    # start_s -> seed score; fault notes of the generated motion (None: generation fails)
    scores = {0.0: .9000, 0.1: .8999, 0.2: .8998, 0.3: .8997, 0.4: .8996, 0.5: .5}
    clips = [replace(CLIP, start_s=s) for s in scores]

    def run(faults, name):
        tried = []

        def generate(candidate):
            tried.append(candidate.clip.start_s)
            n = faults.get(candidate.clip.start_s, 0)
            gaps = ("physics_assumed:load", "kinematic_gate_on_physics_motion:settling")
            gaps += tuple(f"end_snag:{i}" for i in range(n or 0))
            return replace(candidate, verdict=Verdict((Check("stays_up", n is not None, 0.0, 0.0, "dynamics"),), gaps))

        stages = StageSet(source_at, fit, physics, validate, render, lambda c: c[0], generate=generate,
                          meta=lambda clip: {"start": clip.start_s}, score=lambda v: v.diagnostics["score"])
        result = Pipeline(replace(stages, validate=scored(scores)), tmp_path / name, workers=1).run(clips)
        return result.winner.clip.start_s, tried

    assert run({0.0: 2, 0.1: None, 0.2: 1}, "ranked") == (0.2, [0.0, 0.1, 0.2])  # bounded: two extra
    assert run({0.0: 1, 0.1: 1, 0.2: 1}, "tied") == (0.0, [0.0, 0.1, 0.2])
    assert run({0.0: 0}, "clean") == (0.0, [0.0])


def source_at(clip):
    return PoseTrack(np.arange(3.0), np.full((3, 1, 3), clip.start_s), ("j",), np.ones((3, 1)))


def scored(scores):
    def judge(pose, f, report=None, clip=None, meta=None):
        return Verdict((), (), {"score": scores[meta["start"]]})
    return judge
