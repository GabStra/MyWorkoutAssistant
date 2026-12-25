import threading

import pytest

from exercise_motion_v2 import resources


def test_card_jobs_evict_idle_models_and_retry_once_after_out_of_memory(monkeypatch):
    released, free = [], [1000]
    monkeypatch.setattr(resources, "_RELEASERS", {})
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "0")
    monkeypatch.setattr(resources, "free_mib", lambda card: free[0])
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
    assert len(attempts) == 2 and not resources.busy(0)


def test_a_second_card_takes_a_job_only_while_the_first_is_busy(monkeypatch):
    monkeypatch.setattr(resources, "_installed", lambda: (0, 1))
    monkeypatch.setattr(resources, "free_mib", lambda card: 9000)
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
    monkeypatch.setenv("MWA_STAGE_CARDS", "mine=0,1")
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
