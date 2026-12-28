import argparse
import contextlib
import io
import json
import threading

import pytest

from exercise_motion_v2 import resources
from exercise_motion_v2.discovery import llama_server
from exercise_motion_v2.orchestrate import generate, placement, plan, report, windows


@pytest.mark.parametrize("peer", [False, True])
def test_model_and_card_phases_never_overlap_and_a_failed_window_goes_round_again(tmp_path, monkeypatch, peer):
    events, serving = [], []
    monkeypatch.delenv(llama_server.PEER_ENV, raising=False)
    monkeypatch.setattr(placement, "healthy", lambda url: False)

    @contextlib.contextmanager
    def server(url, log=None, card=None):
        if card == 1:  # the peer, up for the whole batch
            events.append("peer")
            yield
            events.append("peer stopped")
            return
        serving.append(card)
        events.append("server")
        try:
            yield
        finally:
            serving.pop()
            events.append("stopped")

    def prepare(ns, backends):
        key, first = ns.exercise_key, f"compute {ns.exercise_key}" not in events
        events.append(f"{ns.phase} {key}")
        assert bool(serving) == (ns.phase == "ask")
        ns.pending = False
        assert (resources._PLACED.get("detector") == (1,)) == (ns.phase == "ask")
        ns.waiting = ns.phase == "ask"
        ns.pending = ns.phase == "compute" and key == "two" and first  # its accepted window did not reconstruct

    def arguments(definition, data, args, a):
        (a.out_dir / definition["id"]).mkdir(exist_ok=True)
        return ["generate", "--exercise-key", definition["id"], "--contract", "c.json",
                "--out-dir", str(a.out_dir / definition["id"])]

    def child(definition, line, a, *flags):
        assert flags == ("--defer-review",)
        events.append(f"fit {definition['id']}")
        return 0

    def review(definition, data, line, a):
        assert peer or serving == [0]
        events.append(f"review {definition['id']}")
        return {"status": "completed", "reason": ""}

    monkeypatch.setattr(placement, "serving", server)
    monkeypatch.setattr(resources, "make_room", lambda *args: None)
    monkeypatch.setattr(resources, "free_mib", lambda card: 500 if card == 0 else 20000 if peer else 12000)
    monkeypatch.setattr(plan.generate, "prepare", prepare)
    monkeypatch.setattr(plan, "preflight", lambda *args: ("ready", "", ["--video", "v.mp4"]))
    monkeypatch.setattr(plan, "_arguments", arguments)
    monkeypatch.setattr(plan, "_child", child)
    monkeypatch.setattr(plan, "run_exercise", review)
    definitions = [{"id": key, "name": key} for key in ("one", "two")]
    rows = {}
    options = argparse.Namespace(out_dir=tmp_path, jobs=1, prepare_jobs=1, retry_failed=False,
                                 accept_no_visual_review=False, llama_url="http://127.0.0.1:1", timeout_s=1.0)
    plan._run_all(definitions, {}, {}, rows, options, phased=True)
    order = [e for e in events if not e.startswith("fit")]
    reviews = sorted(e for e in order if e.startswith("review"))
    assert reviews == ["review one", "review two"]
    assert (order[0], order[-1]) == (("peer", "peer stopped") if peer else ("detect one", "stopped"))
    assert [e for e in order if not e.startswith(("review", "peer"))] == [
        "detect one", "detect two", "server", "ask one", "ask two", "stopped", "compute one", "compute two",
        "detect two", "server", "ask two", "stopped", "compute two",
        "server", "stopped"]
    assert {row["status"] for row in rows.values()} == {"completed"}


def test_slow_card_takes_a_job_only_when_it_finishes_it_first():
    taken = []

    def take():
        with resources.card((0, 1), stage="gvhmr") as index:
            taken.append(index)

    with resources.card((0, 1), stage="gvhmr"):
        waiter = threading.Thread(target=take)
        waiter.start()
        waiter.join(0.3)
        assert waiter.is_alive()  # waiting for the fast card beats running on the slow one
        resources.expect([f"item{n}" for n in range(6)], ("gvhmr",))  # now it stays busy long enough
        waiter.join(5)
        assert taken == [1]
    for n in range(6):
        with resources.working_on(f"item{n}"):
            pass
    assert not resources._EXPECTED and not resources._WAITING


def test_peer_only_covers_a_stopped_server(monkeypatch):
    up = {"http://127.0.0.1:7", "http://127.0.0.1:8"}
    monkeypatch.setattr(llama_server, "healthy", lambda url: url in up)
    monkeypatch.setenv(llama_server.PEER_ENV, "http://127.0.0.1:8")
    # a full server is waited for, not overflowed: the peer only covers a stopped one
    held = [llama_server.slot("http://127.0.0.1:7") for _ in range(llama_server.PARALLEL)]
    taken = [context.__enter__() for context in held]
    assert taken == ["http://127.0.0.1:7"] * llama_server.PARALLEL
    for context in held:
        context.__exit__(None, None, None)
    up.discard("http://127.0.0.1:7")
    with llama_server.drained("http://127.0.0.1:7"), llama_server.slot("http://127.0.0.1:7") as url:
        assert url == "http://127.0.0.1:8"


def test_an_exercise_whose_preparation_ran_out_of_memory_is_not_fitted_from_older_evidence(tmp_path, monkeypatch):
    def fail(*args):
        raise AssertionError("must not fit or review")

    monkeypatch.setattr(plan, "prepare_exercise",
                        lambda *args: "preparation failed: OutOfMemoryError: CUDA out of memory")
    monkeypatch.setattr(plan, "preflight", lambda *args: ("ready", "", []))
    monkeypatch.setattr(plan, "_arguments", lambda *args: ["generate"])
    monkeypatch.setattr(plan, "run_exercise", fail)
    rows = {}
    options = argparse.Namespace(out_dir=tmp_path, jobs=1, prepare_jobs=1, retry_failed=False,
                                 accept_no_visual_review=False, llama_url="http://127.0.0.1:1", timeout_s=1.0)
    plan._run_all([{"id": "one", "name": "one"}], {}, {}, rows, options)
    assert rows["one"]["status"] == "failed" and "out of memory" in rows["one"]["reason"]


@pytest.mark.parametrize("free, running, port, expected", [
    (11800, True, ":10", (True, "http://127.0.0.1:8")),  # fits beside a server elsewhere: own one, that one left
    (11800, False, ":8", (True, "")),
    (2500, True, ":8", (False, "")),  # does not fit (or the running server is on that card): use what runs
])
def test_the_model_takes_the_first_card_when_it_fits(monkeypatch, capsys, free, running, port, expected):
    monkeypatch.delenv("MWA_LLAMA_PHASED", raising=False)
    monkeypatch.setattr(placement, "healthy", lambda url: running)
    monkeypatch.setattr(placement, "movable", lambda url: True)
    monkeypatch.setattr(placement, "spare_url", lambda url: "http://127.0.0.1:10")
    monkeypatch.setattr(resources, "visible_cards", lambda: (0, 1))
    monkeypatch.setattr(resources, "free_mib", lambda card: free)
    a = argparse.Namespace(llama_url="http://127.0.0.1:8", accept_no_visual_review=False)
    assert placement.first_card_server(a) == expected
    assert a.llama_url.endswith(port) and "vision model:" in capsys.readouterr().out


def test_times_from_other_threads_count_for_the_exercise_and_reach_the_summary(tmp_path):
    times = resources.collect_times()
    thread = threading.Thread(target=resources.carried(lambda: resources.add_time("model_request", 2.0)))
    thread.start()
    thread.join()
    resources.add_time("model_request", 1.0)
    assert times == {"model_request": 3.0}
    row = {"status": "completed", "timings": times}
    assert report.entries([{"id": "one", "name": "one"}], {"one": row}, tmp_path)[0]["timings"] == times


def test_every_request_goes_through_both_servers_and_a_standalone_run_takes_turns(monkeypatch, tmp_path):
    peer, main, seen = "http://127.0.0.1:8", "http://127.0.0.1:7", []

    class Reply(io.BytesIO):
        pass

    monkeypatch.setenv(llama_server.PEER_ENV, peer)
    monkeypatch.setattr(llama_server, "healthy", lambda url: url == peer)
    monkeypatch.setattr(llama_server.urllib.request, "urlopen", lambda request, timeout: (
        seen.append(request.full_url), Reply(b'{"choices": [{"message": {"content": "{}"}}]}'))[1])
    with llama_server.drained(main):  # the first server's card is computing
        assert llama_server.chat(main, "question", [], 1.0) == "{}"
    assert seen == [peer + "/v1/chat/completions"]

    events = []

    @contextlib.contextmanager
    def server(a):
        events.append("server")
        yield
        events.append("stopped")

    def prepare(a, backends):
        events.append(a.phase)
        a.waiting, a.pending = a.phase == "ask", a.phase == "compute" and events.count("compute") == 1
        return {}, []

    monkeypatch.setattr(generate, "model_server", server)
    monkeypatch.setattr(generate, "beside_model", lambda: (1,))
    monkeypatch.setattr(generate, "prepare", prepare)
    a = argparse.Namespace(out_dir=tmp_path, video=None)
    generate._prepare_in_turns(a, {})
    assert events == ["detect", "server", "ask", "stopped", "compute"] * 2 and a.phase is None


def _rows_run(tmp_path, monkeypatch, review_passes):
    """``prepare`` as a phased batch calls it, with two local videos and the detector and review faked."""
    contract = tmp_path / "contract.json"
    contract.write_text(json.dumps({"completionMode": "return_to_start", "motionContext": {}}))
    parser = argparse.ArgumentParser()
    generate.register_parser(parser.add_subparsers())
    a = parser.parse_args(["generate", "--exercise-key", "k", "--contract", str(contract), "--out-dir",
                           str(tmp_path / "out"), "--video", "a.mp4", "b.mp4"])
    a.run = "r"
    events = []

    def select(a, contract, state, save):
        state["selected"] = [{"id": name, "video": name, "start": 0, "end": 0} for name in "ab"]
        save()

    def cut(a, row):
        events.append(f"{a.phase} cut {row['id']}")

    def one(a, row, base, backends):
        cut(a, row)
        events.append(f"review {row['id']}")
        if not review_passes(row["id"]):
            row["refused"] = "source review failed: exercise_matches"
            raise ValueError("rejected")
        row["asked"] = {"run": a.run}

    monkeypatch.setattr(generate, "_select", select)
    monkeypatch.setattr(generate, "_cut_and_detect", cut)
    monkeypatch.setattr(generate, "_prepare", one)
    for a.phase in ("detect", "ask", "detect", "ask"):
        generate.prepare(a, {})
        events.append(f"waiting={a.waiting} pending={a.pending}")
        if a.waiting:
            break
    return events


def test_a_window_reached_only_by_a_rejection_is_detected_before_the_model_is_back(tmp_path, monkeypatch):
    events = _rows_run(tmp_path, monkeypatch, lambda name: name == "b")
    assert events == ["detect cut a", "waiting=False pending=False", "ask cut a", "review a",
                      "waiting=False pending=True", "detect cut b", "waiting=False pending=False",
                      "ask cut b", "review b", "waiting=True pending=False"]


def test_a_video_refused_three_times_alike_is_not_searched_further(tmp_path, monkeypatch):
    spans = [(n * 10.0, n * 10.0 + 2) for n in range(1, 5)]
    contract = tmp_path / "contract.json"
    contract.write_text(json.dumps({"completionMode": "return_to_start"}))
    a = argparse.Namespace(prepared_only=False, contract=contract)

    def unseen(a, state, contract, mode, number, video):
        for start, end in spans:
            yield {"id": video, "video": video, "start": start, "end": end, "searched": True}

    monkeypatch.setattr(windows, "_unseen", unseen)
    state = {"selected": [{"id": v, "video": v, "start": 0, "end": 0} for v in ("bad", "other")]}
    tried = []
    for row in windows.alternatives(a, state, []):
        tried.append((row["video"], row["start"]))
        row["refused"] = "alike" if row["video"] == "bad" else f"reason {row['start']}"
    assert [t for t in tried if t[0] == "bad"] == [("bad", 0), ("bad", 10.0), ("bad", 20.0)]
    assert [t for t in tried if t[0] == "other"] == [("other", 0), ("other", 10.0), ("other", 20.0)]
