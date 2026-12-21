"""Resource admission: GPU stages are serialized across processes; CPU stages are bounded; identical
stage calls are claimed so a second process waits and then hits the cache. flock leases die with the
process, so there is no stale-lock recovery to maintain."""
from __future__ import annotations

import contextlib
import fcntl
import threading
import time
from pathlib import Path
from typing import Iterator

GPU, CPU = "gpu", "cpu"


class AdmissionTimeout(TimeoutError):
    pass


@contextlib.contextmanager
def _flock(path: Path, timeout_s: float, poll_s: float = 0.05) -> Iterator[float]:
    """Hold an exclusive flock on ``path``; yields seconds waited."""
    path.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    with open(path, "a+") as fh:
        while True:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() - t0 > timeout_s:
                    raise AdmissionTimeout(f"lock {path.name} not acquired in {timeout_s:.0f}s") from None
                time.sleep(poll_s)
        try:
            yield time.monotonic() - t0
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


class ResourceGate:
    def __init__(self, lock_dir: Path, cpu_slots: int = 2, gpu_wait_s: float = 3600.0):
        self.dir = Path(lock_dir)
        self._gpu_thread = threading.Lock()
        self._cpu = threading.BoundedSemaphore(max(1, cpu_slots))
        self._gpu_wait_s = gpu_wait_s

    @contextlib.contextmanager
    def admit(self, kind: str, claim_key: str) -> Iterator[float]:
        """Admit one stage call; yields seconds spent waiting for admission."""
        t0 = time.monotonic()
        with _flock(self.dir / "claims" / f"{claim_key[:40]}.lock", self._gpu_wait_s):
            if kind == GPU:
                if not self._gpu_thread.acquire(timeout=self._gpu_wait_s):
                    raise AdmissionTimeout("gpu thread gate")
                try:
                    with _flock(self.dir / "gpu.lock", self._gpu_wait_s):
                        yield time.monotonic() - t0
                finally:
                    self._gpu_thread.release()
            else:
                with self._cpu:
                    yield time.monotonic() - t0
