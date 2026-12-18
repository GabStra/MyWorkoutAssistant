"""Run one motion stage in a process group tied to its Linux launcher."""
from __future__ import annotations

import ctypes
import os
import signal
import subprocess
import sys


def _parent_death_signal(expected_parent: int) -> None:
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(1, signal.SIGTERM, 0, 0, 0) != 0:  # PR_SET_PDEATHSIG
        raise OSError(ctypes.get_errno(), "prctl(PR_SET_PDEATHSIG) failed")
    if os.getppid() != expected_parent:
        os.kill(os.getpid(), signal.SIGTERM)


def main() -> int:
    if sys.platform != "linux" or len(sys.argv) < 2:
        raise SystemExit("Linux and a command are required")
    child = None

    def terminate(_signal, _frame):
        if child is not None and child.poll() is None:
            try:
                os.killpg(child.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        raise SystemExit(128 + signal.SIGTERM)

    signal.signal(signal.SIGTERM, terminate)
    signal.signal(signal.SIGINT, terminate)
    _parent_death_signal(os.getppid())
    owner = os.getpid()
    try:
        child = subprocess.Popen(sys.argv[1:], start_new_session=True,
                                 preexec_fn=lambda: _parent_death_signal(owner))
        return child.wait()
    finally:
        if child is not None and child.poll() is None:
            try:
                os.killpg(child.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                child.wait()


if __name__ == "__main__":
    raise SystemExit(main())
