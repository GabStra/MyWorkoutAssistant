"""Shared hardware and timing state of one batch process: one lock per GPU, stage placement and wall times.

A card holds one compute job at a time: a detection batch, FECO or GVHMR. Cards are PCI indices (nvidia-smi
and docker order); ``CUDA_VISIBLE_DEVICES`` restricts which ones are used.
"""
from __future__ import annotations

import contextlib
import functools
import gc
import os
import subprocess
import sys
import threading
import time
from typing import Callable, TypeVar

os.environ.setdefault("CUDA_DEVICE_ORDER", "PCI_BUS_ID")  # torch indices must mean the same card as nvidia-smi
# Cards a stage may run on, preferred first; a later one is used while the earlier ones are busy. A card is
# listed only where measurement showed it adds throughput. Override: MWA_STAGE_CARDS="detector=0,1;gvhmr=0".
STAGE_CARDS = {"detector": (0,), "feco": (0,), "gvhmr": (0,)}
_FREE = threading.Condition()
_BUSY: set[int] = set()
_LOCAL = threading.local()
_RELEASERS: dict[str, Callable[[int], None]] = {}  # models we keep loaded, by owner
# Free memory wanted before a job (MiB). Estimates: too little only costs an eviction or a wait, since the
# job is then attempted anyway and an out-of-memory failure is retried alone.
DETECT_MIB, FECO_MIB, GVHMR_LOAD_MIB, GVHMR_JOB_MIB = 2500, 4000, 7000, 2500
WAIT_S, POLL_S = 300.0, 5.0
Result = TypeVar("Result")


def on_release(owner: str, release: Callable[[int], None]) -> None:
    """``release(card)`` unloads ``owner``'s model there; called only while this thread holds the card."""
    _RELEASERS[owner] = release


def release(card: int, keep: str | None = None) -> None:
    for owner, unload in list(_RELEASERS.items()):
        if owner != keep:
            try:
                unload(card)
            except Exception as exc:  # freeing memory is best effort; the job reports a real shortage
                print(f"could not release {owner}: {exc}", file=sys.stderr)
    gc.collect()
    torch = sys.modules.get("torch")
    if torch is not None and torch.cuda.is_available() and torch.cuda.is_initialized():
        device = torch_device(card)
        with torch.cuda.device(device) if device else contextlib.nullcontext():
            torch.cuda.empty_cache()


def _listed() -> list[int] | None:
    value = os.environ.get("CUDA_VISIBLE_DEVICES")
    return None if value is None else [int(x) for x in value.split(",") if x.strip().isdigit()]


@functools.lru_cache(maxsize=1)
def _installed() -> tuple[int, ...]:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=index", "--format=csv,noheader"],
                             capture_output=True, text=True, timeout=15, check=True).stdout
        return tuple(int(line) for line in out.split())
    except (OSError, subprocess.SubprocessError, ValueError):
        return ()


def stage_cards(stage: str) -> tuple[int, ...]:
    """The stage's configured cards that exist and are visible; never empty."""
    wanted = dict(STAGE_CARDS)
    for item in filter(None, os.environ.get("MWA_STAGE_CARDS", "").split(";")):
        name, _, cards = item.partition("=")
        wanted[name.strip()] = tuple(int(x) for x in cards.split(",") if x.strip())
    listed = _listed()
    visible = _installed() if listed is None else tuple(listed)
    chosen = tuple(card for card in wanted.get(stage, (0,)) if card in visible)
    return chosen or (visible[:1] or (0,))


def current_card() -> int:
    """The card this thread's job was placed on."""
    return getattr(_LOCAL, "card", 0)


def torch_device(card: int) -> str | None:
    """``card`` as this process's torch device; None leaves the library's default."""
    listed = _listed()
    if listed is None:
        return f"cuda:{card}" if card in _installed() else None
    return f"cuda:{listed.index(card)}" if card in listed else None


def busy(card: int) -> bool:
    return card in _BUSY


def free_mib(card: int) -> int | None:
    """Free memory of ``card``, whoever holds it; None when it cannot be read."""
    try:
        out = subprocess.run(["nvidia-smi", "-i", str(card), "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=15, check=True).stdout
        return int(out.split()[0])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def _make_room(owner: str, card: int, need_mib: int) -> None:
    free = free_mib(card)
    if free is None or free >= need_mib:
        return
    release(card, keep=owner)
    deadline = time.monotonic() + WAIT_S
    with timed("memory_wait"):  # another process holds the card
        while (free := free_mib(card)) is not None and free < need_mib and time.monotonic() < deadline:
            time.sleep(POLL_S)


def is_out_of_memory(exc: BaseException) -> bool:
    text = f"{type(exc).__name__}: {exc}".lower()
    return "out of memory" in text or "outofmemory" in text or "out_of_memory" in text


def run_on_card(owner: str, job: Callable[[], Result], need_mib: int | Callable[[int], int]) -> Result:
    """``job`` alone on one of ``owner``'s cards with room made for it; after out of memory, unload everything
    there and retry once. The job reads ``current_card()``. ``need_mib`` may depend on the card."""
    need = need_mib if callable(need_mib) else lambda _: need_mib
    with card(stage_cards(owner), need) as index:
        record(f"{owner}_card", index)
        _make_room(owner, index, need(index))
        try:
            return job()
        except Exception as exc:
            if not is_out_of_memory(exc):
                raise
            print(f"{owner} ran out of GPU memory; retrying once alone", file=sys.stderr)
        # outside the handler: its traceback would keep the failed tensors alive
        release(index)
        _make_room(owner, index, need(index))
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


def record(key: str, value) -> None:
    """Note a fact about this thread's stage record, such as which card a stage used."""
    times = getattr(_LOCAL, "times", None)
    if times is not None:
        times[key] = value


def _enough(card: int, need_mib: int) -> bool:
    free = free_mib(card)
    return free is None or free >= need_mib


@contextlib.contextmanager
def card(cards: tuple[int, ...] = (0,), need: Callable[[int], int] = lambda _: 0):
    """Exclusive use of one of ``cards``: the first idle one with room, else the first idle one. The wait is
    recorded as ``card_wait``."""
    with timed("card_wait"), _FREE:
        while not (idle := [c for c in cards if c not in _BUSY]):
            _FREE.wait()
        index = idle[0] if len(idle) == 1 else next((c for c in idle if _enough(c, need(c))), idle[0])
        _BUSY.add(index)
    previous, _LOCAL.card = current_card(), index
    try:
        yield index
    finally:
        _LOCAL.card = previous
        with _FREE:
            _BUSY.discard(index)
            _FREE.notify_all()
