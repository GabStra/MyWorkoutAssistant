"""Contain Linux generation outside the desktop application's OOM domain."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import uuid

GIB = 1024**3
# Docker runs outside the user's cgroup. The combined worker used 6.1 GiB
# in the failing run; bound it separately and leave room for the desktop.
WORKER_GIB = 8
DESKTOP_GIB = 6


def scope_command(command: list[str], available: int) -> list[str]:
    limit = available - (DESKTOP_GIB + WORKER_GIB) * GIB
    if limit < GIB:
        raise SystemExit("Insufficient available RAM for motion generation and desktop reserves.")
    settings = [
        f"MemoryMax={limit}",
        "MemorySwapMax=0", "OOMPolicy=kill",
    ]
    return [
        "systemd-run", "--user", "--scope", "--quiet", "--collect",
        "--description=Exercise motion generation", "--expand-environment=no", f"--unit=mwa-motion-{os.getpid()}.scope",
        *(f"--property={setting}" for setting in settings), "--", *command,
    ]


def _stop_orphaned_workers(label: str) -> None:
    # Docker containers are siblings of the scope. Only touch this launch's workers.
    try:
        ids = subprocess.check_output(
            ["docker", "ps", "-q", "--filter", f"label={label}"], text=True, timeout=10,
        ).split()
        if ids:
            subprocess.run(["docker", "stop", *ids], check=True, timeout=45)
    except (OSError, subprocess.SubprocessError) as error:
        print(f"Could not confirm GPU worker cleanup for {label}: {error}", file=sys.stderr)


def launch(command: list[str]) -> int:
    available = next(int(line.split()[1]) * 1024 for line in
                     Path("/proc/meminfo").read_text().splitlines() if line.startswith("MemAvailable:"))
    args = scope_command(command, available)
    limit = available // GIB - DESKTOP_GIB - WORKER_GIB
    # Basalt, staged Python and FECO used about 30 GiB before solver fan-out.
    # Eight additional solver processes had ~600 MiB RSS each.
    if limit < 40:
        # The overlap profile can otherwise pin another copy of the peer's
        # experts in host RAM before the fit and source workers have started.
        os.environ["EXERCISE_MOTION_BASALT_PEER_EXCLUSIVE"] = "1"
        # Reserve a numerical lane for reconstruction. The second fit
        # requires live memory headroom after the models have loaded.
        os.environ["EXERCISE_MOTION_GUARDED_CPU"] = "1"
        os.environ.setdefault("EXERCISE_MOTION_FIT_LANES", "3")
        os.environ.setdefault("EXERCISE_MOTION_SOLVER_POOL_CORES", "2")
        os.environ.setdefault("EXERCISE_MOTION_RENDER_PREFETCH", "off")
    os.environ["EXERCISE_MOTION_WORKER_MEMORY"] = f"{WORKER_GIB}g"
    print(f"Motion scope {limit} GiB host limit, {WORKER_GIB} GiB worker limit, "
          f"{DESKTOP_GIB} GiB desktop reserve", file=sys.stderr, flush=True)
    label = f"mwa.motion.run={uuid.uuid4().hex}"
    os.environ["EXERCISE_MOTION_WORKER_LABEL"] = label
    code = subprocess.call(args)
    if code in (-9, 137):
        print("Motion process was killed. Check the scope memory limit before retrying.", file=sys.stderr)
        _stop_orphaned_workers(label)
    return 128 - code if code < 0 else code


if __name__ == "__main__":
    raise SystemExit(launch(sys.argv[1:]))
