"""The launcher's CPU workers give the in-process result, raise the same errors and have no GPU."""
import os
import signal

import pytest

from exercise_motion_v2.orchestrate import offload


def test_without_workers_the_call_runs_in_place():
    assert offload.call(os.getpid) == os.getpid()


def test_workers_return_results_and_errors_and_hide_the_gpu():
    with offload.workers(1):
        assert offload.call(os.getpid) != os.getpid()
        assert offload.call(os.getenv, "CUDA_VISIBLE_DEVICES") == ""
        assert offload.call(os.getenv, "OMP_NUM_THREADS") == "1"
        with pytest.raises(ValueError):
            offload.call(int, "not a number")
    assert offload.call(os.getpid) == os.getpid()


def _die(parent: int) -> str:
    if os.getpid() != parent:
        os.kill(os.getpid(), signal.SIGKILL)
    return "finished"


def test_a_killed_worker_falls_back_to_the_launcher():
    with offload.workers(1):
        assert offload.call(_die, os.getpid()) == "finished"
