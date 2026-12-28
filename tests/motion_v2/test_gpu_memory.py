import multiprocessing
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from exercise_motion_v2 import resources
from exercise_motion_v2.discovery import llama_server, run, screen


def test_card_jobs_evict_idle_models_and_retry_once_after_out_of_memory(monkeypatch):
    released, free = [], [1000]
    monkeypatch.setattr(resources, "_RELEASERS", {})
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "0")
    monkeypatch.setattr(resources, "free_mib", lambda card: free[0])
    monkeypatch.setattr(resources, "RETRY_WAITS_S", (0.0, 0.0))
    for owner in ("mine", "idle"):
        def unload(card, owner=owner):
            released.append(owner)
            free[0] = 9000
        resources.on_release(owner, unload)

    attempts = []

    def job():
        attempts.append(resources.busy(0))
        if len(attempts) == 1:
            raise RuntimeError("CUDA out of memory")
        return "done"

    assert resources.run_on_card("mine", job, 4000) == "done"
    assert attempts == [True, True]
    assert released == ["idle", "mine", "idle"]  # room first without my own model, then everything

    def always():
        attempts.append(True)
        raise RuntimeError("CUDA out of memory")

    attempts.clear()
    with pytest.raises(RuntimeError):
        resources.run_on_card("mine", always, 0)
    assert len(attempts) == 3 and not resources.busy(0)


def test_a_second_card_takes_a_job_only_while_the_first_is_busy(monkeypatch):
    monkeypatch.setattr(resources, "_installed", lambda: (0, 1))
    monkeypatch.setattr(resources, "free_mib", lambda card: 9000)
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
    monkeypatch.setenv("MWA_STAGE_CARDS", "mine=0,1")
    monkeypatch.setitem(resources.COST_S, "mine", (10.0, 15.0))  # the slower card finishes a second job first
    both, seen = threading.Barrier(2, timeout=10), []

    def job():
        seen.append(resources.current_card())
        both.wait()

    threads = [threading.Thread(target=resources.run_on_card, args=("mine", job, 0)) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(seen) == [0, 1]
    assert resources.run_on_card("mine", resources.current_card, 0) == 0
    assert (resources.torch_device(1), resources.stage_cards("other")) == ("cuda:1", (0,))


def test_making_room_unloads_no_model_of_the_jobs_own_owner(monkeypatch):
    released, free = [], [1000]
    monkeypatch.setattr(resources, "_RELEASERS", {})
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "0")
    monkeypatch.setattr(resources, "free_mib", lambda card: free[0])

    def unloading(name):
        def unload(card):
            released.append(name)
            free[0] = 9000
        return unload

    resources.on_release("mine", unloading("boxes"))
    resources.on_release("mine", unloading("keypoints"), "second")
    resources.on_release("idle", unloading("idle"))
    resources.run_on_card("mine", lambda: None, 4000)
    assert released == ["idle"]


def test_both_detector_passes_share_one_owner():
    from exercise_motion_v2.reconstruct import observe, vitpose

    assert resources._RELEASERS["detector", ""] is observe._release_detector
    assert resources._RELEASERS["detector", "vitpose"] is vitpose._release


def test_a_job_with_every_card_hidden_does_not_wait_for_their_memory(monkeypatch):
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "")

    def never(card):
        raise AssertionError("asked about a card this process cannot use")

    monkeypatch.setattr(resources, "free_mib", never)
    assert resources.run_on_card("mine", lambda: "done", 4000) == "done"


def test_a_card_locked_by_another_process_is_waited_for_and_our_idle_models_yield_to_it(monkeypatch):
    released = []
    monkeypatch.setattr(resources, "_RELEASERS", {})
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "0")
    monkeypatch.setattr(resources, "free_mib", lambda card: 9000)
    resources.on_release("mine", released.append)

    other = subprocess.Popen(  # holds the card lock, as a second run would
        [sys.executable, "-c", "import fcntl, sys\nh = open(sys.argv[1], 'a')\nfcntl.flock(h, fcntl.LOCK_EX)\n"
         "print('held', flush=True)\nsys.stdin.read()", str(resources.LOCK_DIR / "mwa-gpu-card-0.lock")],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert other.stdout.readline() == "held\n"
    ran = threading.Event()
    waiting = threading.Thread(target=resources.run_on_card, args=("mine", ran.set, 0))
    waiting.start()
    assert not ran.wait(0.5)
    other.communicate(timeout=10)
    waiting.join(timeout=10)
    assert ran.is_set()

    resources.unload_if_wanted(0)
    assert released == []
    with resources._wanted(0):
        resources.unload_if_wanted(0)
    assert released == [0] and not resources.busy(0)


@pytest.mark.parametrize("card_count, expected", [(2, ["CUDA1", "CUDA1"]), (1, [])])
def test_the_model_server_stays_off_the_reconstruction_card(monkeypatch, card_count, expected):
    monkeypatch.setattr(llama_server, "_gpus", lambda: card_count)
    line = llama_server.command(8090)
    assert [line[line.index(flag) + 1] for flag in ("--device", "--mmproj-device") if flag in line] == expected


def test_a_server_is_stopped_only_by_its_starter_and_after_the_other_users_left(monkeypatch, tmp_path):
    monkeypatch.setattr(llama_server.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.delenv(llama_server.PEER_ENV, raising=False)
    up, stopped, entered, leave = [False], [], threading.Event(), threading.Event()

    def start(*args):
        up[0] = True
        return "process"

    monkeypatch.setattr(llama_server, "_start", start)
    monkeypatch.setattr(llama_server, "_stop", stopped.append)
    monkeypatch.setattr(llama_server, "healthy", lambda url: up[0])

    def other_run():
        with llama_server.serving("http://127.0.0.1:8090"):
            entered.set()
            leave.wait(10)

    user = threading.Thread(target=other_run)

    def owner_run():
        with llama_server.serving("http://127.0.0.1:8090"):
            user.start()
            assert entered.wait(10)

    owner = threading.Thread(target=owner_run)
    owner.start()
    assert entered.wait(10)
    owner.join(timeout=1.0)
    assert owner.is_alive() and stopped == []
    leave.set()
    owner.join(timeout=10)
    user.join(timeout=10)
    assert stopped == ["process"]


def test_running_out_of_memory_while_screening_is_not_an_unscreened_video(monkeypatch, tmp_path):
    def starve(*args):
        raise RuntimeError("GVHMR job failed: RuntimeError: CUDA error: out of memory")

    monkeypatch.setattr(screen, "screen_video", starve)
    with pytest.raises(RuntimeError):
        run.screener({"motionView": "side"})(tmp_path / "video.mp4")


def test_a_stage_without_a_timing_waits_for_the_first_card(monkeypatch):
    monkeypatch.setattr(resources, "_installed", lambda: (0, 1))
    monkeypatch.setattr(resources, "free_mib", lambda card: 9000)
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
    seen = []
    with resources.card((0, 1), stage="unidepth"):
        waiter = threading.Thread(target=lambda: seen.append(resources.run_on_card("unidepth", resources.current_card, 0)))
        waiter.start()
        waiter.join(0.5)
        assert waiter.is_alive()
    waiter.join(5)
    assert seen == [0]


def test_a_first_card_held_by_another_process_is_waited_for_unless_the_other_card_is_faster(monkeypatch):
    monkeypatch.setattr(resources, "_installed", lambda: (0, 1))
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
    monkeypatch.setattr(resources, "free_mib", lambda card: 9000)
    monkeypatch.setattr(resources, "_WAITING", ["gvhmr"])  # ``card`` lists its caller here
    with resources._lock_file("card", 0) as other:  # another process's job
        assert resources._try_flock(other)
        assert resources._choose((0, 1), lambda card: 0, "gvhmr") is None
    monkeypatch.setattr(resources, "free_mib", lambda card: 500 if card == 0 else 9000)  # a model holds it
    card, held = resources._choose((0, 1), lambda card: 2000, "gvhmr")
    held.close()
    assert card == 1


def test_our_own_idle_models_give_way_before_a_job_moves_to_the_slower_card(monkeypatch):
    free, released = {0: 500, 1: 9000}, []
    monkeypatch.setattr(resources, "_installed", lambda: (0, 1))
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
    monkeypatch.setattr(resources, "free_mib", lambda card: free[card])
    monkeypatch.setattr(resources, "_RELEASERS",
                        {("other", ""): lambda card: (released.append(card), free.update({0: 9000}))})
    card, held = resources._choose((0, 1), lambda card: 2000, "gvhmr")
    held.close()
    assert (card, released) == (0, [0])


def _run_beside_the_other(folder: str, mine: int) -> None:
    """A run whose model holds card ``mine`` until its job on the other card is done."""
    folder, other = Path(folder), 1 - mine
    resources.LOCK_DIR, resources.WAIT_S, resources.POLL_S, resources.LOCK_POLL_S = folder, 2.0, 0.05, 0.02
    resources.RETRY_WAITS_S = (0.0,)
    resources._installed = lambda: (0, 1)
    resources.free_mib = lambda card: 500 if (folder / f"model-{card}").exists() else 9000
    os.environ.pop("CUDA_VISIBLE_DEVICES", None)
    os.environ["MWA_STAGE_CARDS"] = f"stage={other}"
    (folder / f"model-{mine}").touch()
    while not (folder / f"model-{other}").exists():
        time.sleep(0.01)
    started = time.monotonic()
    for _ in range(3):  # detection asks once per batch: only the first may wait out the limit
        resources.run_on_card("stage", lambda: None, 2000)
    (folder / f"done-{mine}").write_text(str(time.monotonic() - started))
    (folder / f"model-{mine}").unlink()


def test_two_processes_holding_each_others_memory_do_not_deadlock(tmp_path):
    context = multiprocessing.get_context("spawn")
    runs = [context.Process(target=_run_beside_the_other, args=(str(tmp_path), card)) for card in (0, 1)]
    for run in runs:
        run.start()
    try:
        while not all((tmp_path / f"model-{card}").exists() for card in (0, 1)):
            time.sleep(0.01)
        time.sleep(0.5)  # both are now short of memory
        free_at = []
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline and len(free_at) < 2:  # neither sits on a card while it waits
            for card in {0, 1} - set(free_at):
                with open(tmp_path / f"mwa-gpu-card-{card}.lock", "a") as handle:
                    if resources._try_flock(handle):
                        free_at.append(card)
            time.sleep(0.01)
        for run in runs:
            run.join(30)
        assert sorted(free_at) == [0, 1]
        assert [run.exitcode for run in runs] == [0, 0]
        assert all(float((tmp_path / f"done-{card}").read_text()) < 5.0 for card in (0, 1))
    finally:
        for run in runs:
            if run.is_alive():
                run.kill()
