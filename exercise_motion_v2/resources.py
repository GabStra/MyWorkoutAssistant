"""Hardware and timing state: one lock per GPU shared by every process, stage placement and wall times.

A card holds one compute job at a time: a detection batch, FECO or GVHMR. Cards are PCI indices (nvidia-smi
and docker order); ``CUDA_VISIBLE_DEVICES`` restricts which ones are used. A process short of memory on a card
says so, and the others then unload the models they keep idle there.
"""
from __future__ import annotations

import contextlib
import fcntl
import functools
import gc
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable, TypeVar

os.environ.setdefault("CUDA_DEVICE_ORDER", "PCI_BUS_ID")  # torch indices must mean the same card as nvidia-smi
# Cards a stage may run on, fastest first; a later one takes a job only while the first has enough work queued
# that this one finishes it sooner, or lacks the memory for it even with our idle models unloaded.
# Override: MWA_STAGE_CARDS="detector=0,1;gvhmr=0".
STAGE_CARDS = {"detector": (0, 1), "feco": (0, 1), "gvhmr": (0, 1), "unidepth": (0, 1)}
# Seconds per job on the first and on the slower card, measured on one warm 160-frame clip. A stage without a
# timing waits for the first card. ViTPose detection measured 8 s and 32-45 s per 156 frames.
COST_S = {"detector": (9.0, 40.0), "feco": (5.1, 24.4), "gvhmr": (12.1, 65.1)}
_FREE = threading.Condition()
_BUSY: set[int] = set()
_STARTED: dict[int, tuple[str | None, float]] = {}  # card -> (stage, start) of its running job
_WAITING: list[str | None] = []  # stage of every thread waiting for a card
_EXPECTED: set[tuple[str, str]] = set()  # (work item, stage) announced but not yet at a card
_LOCAL = threading.local()
_PLACED: dict[str, tuple[int, ...]] = {}  # phase overrides of the stage cards
_RELEASERS: dict[tuple[str, str], Callable[[int], None]] = {}  # models we keep loaded, by (owner, model)
# Free memory wanted before a job (MiB). Estimates: too little only costs an eviction or a wait, since the
# job is then attempted anyway and an out-of-memory failure is retried alone.
DETECT_MIB, FECO_MIB, GVHMR_LOAD_MIB, GVHMR_JOB_MIB = 2500, 4000, 7000, 2500
LLAMA_MIB = 10800  # the whole vision model, encoder included, on one card
WAIT_S, POLL_S = 300.0, 5.0
RETRY_WAITS_S = (0.0, 60.0)  # before each further attempt of a job that ran out of memory
LOCK_DIR = Path(tempfile.gettempdir())  # the same for every run on this machine
LOCK_POLL_S = 0.2  # how soon another process's finished job is noticed
_PROVEN: dict[tuple[str, int], int] = {}  # (owner, card) -> free MiB a job succeeded with despite its estimate
_USED: set[int] = set()  # cards this process has run on, watched for others short of memory
Result = TypeVar("Result")


def on_release(owner: str, release: Callable[[int], None], model: str = "") -> None:
    """``release(card)`` unloads ``owner``'s model there; called only while this thread holds the card.

    ``model`` tells apart several models one owner keeps; making room for the owner's job unloads none of them.
    """
    _RELEASERS[owner, model] = release


def release(card: int, keep: str | None = None) -> None:
    for (owner, _), unload in list(_RELEASERS.items()):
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


def visible_cards() -> tuple[int, ...]:
    """The cards this process may use."""
    listed = _listed()
    return _installed() if listed is None else tuple(listed)


def stage_cards(stage: str) -> tuple[int, ...]:
    """The stage's configured cards that exist and are visible; never empty."""
    wanted = dict(STAGE_CARDS)
    for item in filter(None, os.environ.get("MWA_STAGE_CARDS", "").split(";")):
        name, _, cards = item.partition("=")
        wanted[name.strip()] = tuple(int(x) for x in cards.split(",") if x.strip())
    wanted.update(_PLACED)
    visible = visible_cards()
    chosen = tuple(card for card in wanted.get(stage, (0,)) if card in visible)
    return chosen or (visible[:1] or (0,))


@contextlib.contextmanager
def placed(**stages: tuple[int, ...]):
    """These stages run on these cards for the duration, in every thread of the process."""
    _PLACED.update(stages)
    try:
        yield
    finally:
        for stage in stages:
            _PLACED.pop(stage, None)


def _lock_file(kind: str, card: int):
    return open(LOCK_DIR / f"mwa-gpu-{kind}-{card}.lock", "a")


def _try_flock(handle) -> bool:
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def _claim(cards: list[int]):
    """(card, held lock file) for the first of ``cards`` no other process is using, else None. A card this
    process cannot see needs no lock."""
    visible = visible_cards()
    for index in cards:
        if index not in visible:
            return index, None
        handle = _lock_file("card", index)
        if _try_flock(handle):
            return index, handle
        handle.close()
    return None


@contextlib.contextmanager
def _wanted(card: int):
    """Tell the other processes that this one is short of memory on ``card``."""
    with _lock_file("wanted", card) as handle:
        fcntl.flock(handle, fcntl.LOCK_SH)
        yield


def unload_if_wanted(card: int) -> None:
    """Unload our idle models on ``card`` while another process is short of memory there."""
    with _FREE:
        if card in _BUSY:
            return
        with _lock_file("wanted", card) as handle:
            if _try_flock(handle):  # closing the file unlocks it
                return
        _BUSY.add(card)
    try:
        release(card)
    finally:
        with _FREE:
            _BUSY.discard(card)
            _FREE.notify_all()


def _watch() -> None:
    while True:
        time.sleep(POLL_S)
        try:
            for index in list(_USED):
                unload_if_wanted(index)
        except Exception as exc:  # best effort: the waiting process still reports its shortage
            print(f"could not release idle models: {exc}", file=sys.stderr)


_WATCHER_PID = 0  # a forked child has none of its parent's threads


def _start_watching() -> None:
    global _WATCHER_PID
    if _WATCHER_PID != os.getpid():
        _WATCHER_PID = os.getpid()
        threading.Thread(target=_watch, name="gpu-memory-watch", daemon=True).start()


def make_room(owner: str, index: int, need_mib: int) -> None:
    """Unload our models on ``index`` if needed and wait for the memory before another program loads there,
    at most ``WAIT_S`` and without holding the card meanwhile."""
    deadline = time.monotonic() + WAIT_S
    while True:
        with card((index,)):
            if _make_room(owner, index, need_mib) or time.monotonic() >= deadline:
                return
        _await_memory(index, POLL_S)


def available_gib() -> float:
    """Memory new processes can use (MemAvailable); 0 when it cannot be read."""
    try:
        with open("/proc/meminfo") as stream:
            return next(int(line.split()[1]) for line in stream if line.startswith("MemAvailable:")) / 2**20
    except (OSError, StopIteration, ValueError):
        return 0.0


def batch_jobs() -> tuple[int, int]:
    """(exercises prepared, exercises fitting) side by side, bounded by cores and free memory."""
    cores, gib = os.cpu_count() or 4, available_gib()
    # An exercise measured 0.3 GiB fitting; its review renders in a headless browser. A preparation holds a video.
    # Preparations mostly wait on the card and the vision server, and their searches run in worker processes.
    return max(1, min(cores // 2, int(gib // 4))), max(1, min(cores // 2, int(gib // 3)))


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


def _make_room(owner: str, card: int, need_mib: int) -> bool:
    """Whether ``card`` has the memory, after unloading our other idle models there if it did not. Never waits."""
    need_mib = min(need_mib, _PROVEN.get((owner, card), need_mib))
    if _enough(card, need_mib):
        return True
    release(card, keep=owner)
    return _enough(card, need_mib)


def _await_memory(card: int, seconds: float) -> None:
    """Wait for another process to give memory back. The caller holds no card: that process may need this one
    before it can free anything."""
    with timed("memory_wait"), _wanted(card):
        time.sleep(seconds)


def is_out_of_memory(exc: BaseException) -> bool:
    text = f"{type(exc).__name__}: {exc}".lower()
    return "out of memory" in text or "outofmemory" in text or "out_of_memory" in text


def run_on_card(owner: str, job: Callable[[], Result], need_mib: int | Callable[[int], int]) -> Result:
    """``job`` alone on one of ``owner``'s cards with room made for it; after out of memory, unload everything
    there and retry. The job reads ``current_card()``. ``need_mib`` may depend on the card.

    Short of memory, the card is given up while waiting and chosen again, so two processes cannot each hold the
    card the other needs. After ``WAIT_S`` the job is attempted anyway."""
    need = need_mib if callable(need_mib) else lambda _: need_mib
    retries, deadline = list(RETRY_WAITS_S), time.monotonic() + WAIT_S
    while True:
        with card(stage_cards(owner), need, owner) as index:
            record(f"{owner}_card", index)
            hidden = index not in visible_cards()  # no card for this process: the job runs without its memory
            room = hidden or _make_room(owner, index, need(index))
            pause = POLL_S
            if room or time.monotonic() >= deadline:
                free = None if room else free_mib(index)
                try:
                    result = job()
                    if free is not None:  # the estimate was high: the next such job does not wait for it
                        _PROVEN[owner, index] = free
                    return result
                except Exception as exc:
                    if not is_out_of_memory(exc) or not retries:
                        raise
                    print(f"{owner} ran out of GPU memory; unloading and retrying", file=sys.stderr)
                # outside the handler: its traceback would keep the failed tensors alive
                release(index)
                pause = retries.pop(0)
                deadline = time.monotonic() + pause + WAIT_S
        _await_memory(index, pause)


_TIMES_LOCK = threading.Lock()


def carried(function: Callable) -> Callable:
    """``function`` for another thread, adding its times to this thread's stage record."""
    times = getattr(_LOCAL, "times", None)

    def run(*args):
        _LOCAL.times = times
        return function(*args)

    return run


def add_time(stage: str, seconds: float) -> None:
    times = getattr(_LOCAL, "times", None)
    if times is not None:
        with _TIMES_LOCK:
            times[stage] = round(times.get(stage, 0.0) + seconds, 3)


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
        add_time(stage, time.monotonic() - start)


def record(key: str, value) -> None:
    """Note a fact about this thread's stage record, such as which card a stage used."""
    times = getattr(_LOCAL, "times", None)
    if times is not None:
        times[key] = value


def _enough(card: int, need_mib: int) -> bool:
    free = free_mib(card)
    return free is None or free >= need_mib


def expect(items, stages: tuple[str, ...]) -> None:
    """Announce jobs to come, so a slower card can tell that the faster one will stay busy."""
    with _FREE:
        _EXPECTED.update((item, stage) for item in items for stage in stages)
        _FREE.notify_all()


@contextlib.contextmanager
def working_on(item: str):
    """This thread prepares ``item``; whatever it announced and never ran is dropped afterwards."""
    _LOCAL.item = item
    try:
        yield
    finally:
        _LOCAL.item = None
        with _FREE:
            _EXPECTED.difference_update({entry for entry in _EXPECTED if entry[0] == item})
            _FREE.notify_all()


def devices(forget: bool = False) -> dict[str, int]:
    """Cards the stages of this thread's record ran on; ``forget`` starts the next clip's account."""
    times = getattr(_LOCAL, "times", None) or {}
    return {name[:-len("_card")]: times.pop(name) if forget else times[name]
            for name in list(times) if name.endswith("_card")}


def _worth_it(stage: str | None, first: int) -> bool:
    """Whether a slower card finishes this job before the busy first card could: everything queued ahead of it
    there, plus the job itself, takes longer than the job does here."""
    if stage not in COST_S:
        return False
    running, started = _STARTED.get(first, (None, 0.0))
    ahead = max(0.0, COST_S[running][0] - (time.monotonic() - started)) if running in COST_S else 0.0
    others = list(_WAITING)
    others.remove(stage)
    item = getattr(_LOCAL, "item", None)
    others += [name for key, name in _EXPECTED if key != item]
    ahead += sum(COST_S[name][0] for name in others if name in COST_S)
    fast, slow = COST_S[stage]
    return ahead + fast > slow


def _choose(cards: tuple[int, ...], need: Callable[[int], int], stage: str | None):
    """``_claim`` of the card to run on now, or None to wait. Another card is taken only when it finishes the job
    sooner than waiting, or when another program holds the first one's memory and the other has room."""
    first = cards[0]
    own = None if first in _BUSY else _claim([first])
    short = own is not None and len(cards) > 1 and not _enough(first, need(first))
    if short:  # our idle models give way: taking turns on the first card beats running on a slower one
        release(first, keep=stage)
        short = not _enough(first, need(first))
    if own and not short:
        return own
    for other in cards[1:]:
        if other in _BUSY or not (_enough(other, need(other)) if short else _worth_it(stage, first)):
            continue
        if claimed := _claim([other]):
            if own and own[1] is not None:
                own[1].close()  # closing unlocks
            return claimed
    return own


@contextlib.contextmanager
def card(cards: tuple[int, ...] = (0,), need: Callable[[int], int] = lambda _: 0, stage: str | None = None):
    """Exclusive use, across processes, of one of ``cards`` (fastest first), chosen by ``_choose``. The wait is
    recorded as ``card_wait``."""
    with timed("card_wait"), _FREE:
        _EXPECTED.discard((getattr(_LOCAL, "item", None), stage))
        _WAITING.append(stage)
        _FREE.notify_all()
        try:
            while True:
                if claimed := _choose(cards, need, stage):
                    break
                # the running job's remaining time shrinks, and other processes finish, without a notification
                _FREE.wait(LOCK_POLL_S)
        finally:
            _WAITING.remove(stage)
        index, held = claimed
        if held is not None:
            _USED.add(index)
            _start_watching()
        _BUSY.add(index)
        _STARTED[index] = (stage, time.monotonic())
    previous, _LOCAL.card = current_card(), index
    try:
        yield index
    finally:
        _LOCAL.card = previous
        with _FREE:
            if held is not None:
                fcntl.flock(held, fcntl.LOCK_UN)  # explicit: a forked child may still hold the descriptor
                held.close()
            _BUSY.discard(index)
            _STARTED.pop(index, None)
            _FREE.notify_all()
