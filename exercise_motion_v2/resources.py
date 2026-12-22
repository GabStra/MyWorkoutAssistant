"""Shared hardware and timing state of one batch process: the reconstruction card lock and stage wall times."""
from __future__ import annotations

import contextlib
import gc
import os
import subprocess
import sys
import threading
import time
from typing import Callable, TypeVar

# The reconstruction card (12 GB) holds one compute job at a time: a detection batch, FECO or GVHMR.
CARD = threading.Lock()
_LOCAL = threading.local()
_RELEASERS: dict[str, Callable[[], None]] = {}  # models we keep loaded on the card, by owner
# Free memory wanted before a job (MiB). Estimates: too little only costs an eviction or a wait, since the
# job is then attempted anyway and an out-of-memory failure is retried alone.
DETECT_MIB, FECO_MIB, GVHMR_LOAD_MIB, GVHMR_JOB_MIB = 2500, 4000, 7000, 2500
WAIT_S, POLL_S = 300.0, 5.0
Result = TypeVar("Result")


def on_release(owner: str, release: Callable[[], None]) -> None:
    """``release`` unloads ``owner``'s model; it is called only while no card job runs, or before a retry."""
    _RELEASERS[owner] = release


def release(keep: str | None = None) -> None:
    for owner, unload in list(_RELEASERS.items()):
        if owner != keep:
            try:
                unload()
            except Exception as exc:  # freeing memory is best effort; the job reports a real shortage
                print(f"could not release {owner}: {exc}", file=sys.stderr)
    gc.collect()
    torch = sys.modules.get("torch")
    if torch is not None and torch.cuda.is_available() and torch.cuda.is_initialized():
        torch.cuda.empty_cache()


def free_mib() -> int | None:
    """Free memory of the reconstruction card, whoever holds it; None when it cannot be read."""
    index = os.environ.get("MWA_CARD_INDEX") or os.environ.get("CUDA_VISIBLE_DEVICES", "").split(",")[0] or "0"
    try:
        out = subprocess.run(["nvidia-smi", "-i", index, "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=15, check=True).stdout
        return int(out.split()[0])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def _make_room(owner: str, need_mib: int) -> None:
    free = free_mib()
    if free is None or free >= need_mib:
        return
    release(keep=owner)
    deadline = time.monotonic() + WAIT_S
    with timed("memory_wait"):  # another process holds the card
        while (free := free_mib()) is not None and free < need_mib and time.monotonic() < deadline:
            time.sleep(POLL_S)


def is_out_of_memory(exc: BaseException) -> bool:
    text = f"{type(exc).__name__}: {exc}".lower()
    return "out of memory" in text or "outofmemory" in text or "out_of_memory" in text


def run_on_card(owner: str, job: Callable[[], Result], need_mib: int) -> Result:
    """``job`` alone on the card with room made for it; after out of memory, unload everything and retry once."""
    with card():
        _make_room(owner, need_mib)
        try:
            return job()
        except Exception as exc:
            if not is_out_of_memory(exc):
                raise
            print(f"{owner} ran out of GPU memory; retrying once alone", file=sys.stderr)
        # outside the handler: its traceback would keep the failed tensors alive
        release()
        _make_room(owner, need_mib)
        return job()


def collect_times() -> dict[str, float]:
    """Start a fresh stage-time record for this thread; ``timed`` adds wall seconds to it."""
    _LOCAL.times = {}
    return _LOCAL.times


@contextlib.contextmanager
def timed(stage: str):
    start = time.monotonic()
    try:
        yield
    finally:
        times = getattr(_LOCAL, "times", None)
        if times is not None:
            times[stage] = round(times.get(stage, 0.0) + time.monotonic() - start, 3)


@contextlib.contextmanager
def card():
    """Exclusive use of the reconstruction card; the time spent waiting is recorded as ``card_wait``."""
    with timed("card_wait"):
        CARD.acquire()
    try:
        yield
    finally:
        CARD.release()
