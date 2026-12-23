"""CPU-bound pure functions in worker processes, so exercises prepared side by side do not share one GIL.

The launcher owns the pool (``workers``); everywhere else ``call`` runs in place. Workers start from a clean
fork server with no CUDA and one BLAS thread. Threads, card locks, model servers and logs stay in the launcher.
"""
from __future__ import annotations

import collections
import concurrent.futures
import contextlib
import hashlib
import multiprocessing
import os
import pickle
import signal
import sys
import threading
from concurrent.futures.process import BrokenProcessPool
from multiprocessing import forkserver

from .. import resources

WORKER_GIB = 1.0  # a preparation worker holds a 2D track or one clip's source analysis
_ENVIRONMENT = {"CUDA_VISIBLE_DEVICES": "", "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1",
                "MKL_NUM_THREADS": "1"}
_KEPT = 512
_pool: concurrent.futures.ProcessPoolExecutor | None = None
_results: collections.OrderedDict = collections.OrderedDict()  # a search repeated by a later phase is not redone
_lock = threading.Lock()


def size() -> int:
    return max(1, min(os.cpu_count() or 1, int(resources.available_gib() // WORKER_GIB)))


@contextlib.contextmanager
def _environment():
    before = {name: os.environ.get(name) for name in _ENVIRONMENT}
    os.environ.update(_ENVIRONMENT)
    try:
        yield
    finally:
        for name, value in before.items():
            if value is None:
                del os.environ[name]
            else:
                os.environ[name] = value


def _quiet() -> None:
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # the launcher handles the interrupt and closes the pool


@contextlib.contextmanager
def workers(count: int | None = None):
    """``call`` uses ``count`` worker processes for the duration."""
    global _pool
    if "forkserver" not in multiprocessing.get_all_start_methods():
        yield
        return
    context = multiprocessing.get_context("forkserver")
    # Imported once by the server, then shared by every worker.
    context.set_forkserver_preload(["exercise_motion_v2.source", "exercise_motion_v2.orchestrate.clips"])
    with _environment():
        forkserver.ensure_running()  # keeps this environment for all its workers
    _pool = concurrent.futures.ProcessPoolExecutor(count or size(), mp_context=context, initializer=_quiet)
    try:
        yield
    finally:
        pool, _pool = _pool, None
        _results.clear()
        pool.shutdown(cancel_futures=True)


def call(function, *args, **kwargs):
    """``function(*args, **kwargs)``, a pure module-level function; its exceptions are raised here."""
    pool = _pool
    if pool is None:
        return function(*args, **kwargs)
    payload = pickle.dumps((function, args, kwargs))
    key = hashlib.sha256(payload).digest()
    with _lock:
        if key in _results:
            return pickle.loads(_results[key])
    try:
        result = pool.submit(function, *args, **kwargs).result()
    except BrokenProcessPool:  # a worker was killed, usually for memory: finish here instead
        print(f"worker process died; running {function.__name__} in the launcher", file=sys.stderr)
        return function(*args, **kwargs)
    with _lock:
        _results[key] = pickle.dumps(result)
        while len(_results) > _KEPT:
            _results.popitem(last=False)
    return result
