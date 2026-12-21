"""Process-safe ownership of one source work key."""
from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path
import socket
import time
import uuid
from typing import Iterator

from .process_lock import InterProcessFileLock


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5 or kernel32.GetLastError() == 5  # access denied: exists
        try:
            code = ctypes.c_ulong()
            return bool(kernel32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _claim_is_stale(claim: Path, stale_seconds: float) -> bool:
    try:
        owner = json.loads(claim.read_text(encoding="utf-8"))
        age = time.time() - claim.stat().st_mtime
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return True  # unreadable claim: recover rather than wedge the stage
    if age > stale_seconds:
        return True
    return owner.get("host") == socket.gethostname() and not _pid_alive(int(owner.get("pid", 0)))


@contextlib.contextmanager
def stage_claim(
    claims_dir: Path, key: str, *, stale_seconds: float = 7200.0, poll_seconds: float = 1.0,
) -> Iterator[None]:
    """Exclusive, process-safe ownership of one stage key.

    Waiters block (holding no GPU) until the owner releases; claims whose owner process is
    gone, or that exceed ``stale_seconds`` without release, are recovered. Callers must
    recheck their receipt after acquiring: the previous owner may have published it.
    """
    claim = Path(claims_dir) / f"{key}.claim"
    claim.parent.mkdir(parents=True, exist_ok=True)
    # Serialize only metadata transitions. An empty, partially written claim
    # must never be mistaken for an abandoned one by another contender.
    guard = InterProcessFileLock(
        claim.with_suffix(".claim.lock"), stage="source-claim", timeout_seconds=float("inf"),
        stale_after_seconds=stale_seconds, poll_interval_seconds=poll_seconds,
    )
    token = uuid.uuid4().hex
    while True:
        with guard:
            if _claim_is_stale(claim, stale_seconds):
                claim.unlink(missing_ok=True)
            try:
                handle = claim.open("x", encoding="utf-8")
            except FileExistsError:
                pass
            else:
                with handle:
                    json.dump({"pid": os.getpid(), "host": socket.gethostname(),
                               "startedAt": time.time(), "ownerToken": token}, handle)
                break
        time.sleep(poll_seconds)
    try:
        yield
    finally:
        with guard, contextlib.suppress(OSError, ValueError):
            if json.loads(claim.read_text(encoding="utf-8")).get("ownerToken") == token:
                claim.unlink()
