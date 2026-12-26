"""One simulation's exact input and the code that ran it, saved with its output so it can be run again:
``python -m exercise_motion_v2.dynamics.replay simulation_input.pkl``."""
import hashlib
import json
import pickle
import subprocess
import sys
from importlib import metadata
from pathlib import Path

from .simulate import run_balance

PACKAGE = Path(__file__).resolve().parents[1]


def revision() -> dict:
    """The commit (``-dirty`` with local changes), a hash of the sources as they are on disk, and the solver versions."""
    try:
        commit = subprocess.run(["git", "-C", str(PACKAGE), "describe", "--always", "--dirty", "--abbrev=40"],
                                capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        commit = None
    sources = hashlib.sha256()
    for f in sorted(PACKAGE.rglob("*.py")):
        sources.update(str(f.relative_to(PACKAGE)).encode() + f.read_bytes())
    return dict(commit=commit, sources=sources.hexdigest(),
                **{name: metadata.version(name) for name in ("mujoco", "proxsuite", "numpy")})


def record(args: tuple, cycles: int) -> bytes:
    """Taken before the run, which writes into its scene."""
    return pickle.dumps(dict(args=args, cycles=cycles, revision=revision()))


def replay(saved: bytes) -> dict:
    """The ``run_balance`` result of a recorded input, with today's code."""
    row = pickle.loads(saved)
    return run_balance(*row["args"], cycles=row["cycles"])


if __name__ == "__main__":
    data = Path(sys.argv[1]).read_bytes()
    print(json.dumps(dict(recorded=pickle.loads(data)["revision"], now=revision(), metrics=replay(data)["metrics"]),
                     indent=2, default=repr))
