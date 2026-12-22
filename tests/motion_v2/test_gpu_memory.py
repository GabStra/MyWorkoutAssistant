import pytest

from exercise_motion_v2 import resources


def test_card_jobs_evict_idle_models_and_retry_once_after_out_of_memory(monkeypatch):
    released, free = [], [1000]
    monkeypatch.setattr(resources, "_RELEASERS", {})
    monkeypatch.setattr(resources, "free_mib", lambda: free[0])
    for owner in ("mine", "idle"):
        def unload(owner=owner):
            released.append(owner)
            free[0] = 9000
        resources.on_release(owner, unload)

    attempts = []

    def job():
        attempts.append(resources.CARD.locked())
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
    assert len(attempts) == 2 and not resources.CARD.locked()
