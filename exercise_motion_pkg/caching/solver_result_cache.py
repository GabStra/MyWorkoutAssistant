"""Reuse a verified coupled-solve result when the identical request reappears.

The key covers the complete solver input and the numeric stack versions. Code is checked
separately: the producing worker records a hash of every package module it had loaded when
the solve finished, and a hit requires each of those files to be unchanged. An edit to a
module the solve never imported (validation, rendering, the main trajectory solve) therefore
keeps the entry valid, while any edit to code the solve ran is a miss. Only fully admitted
(feasible) results are stored, and only for a request whose time budget does not exceed the
stored run's budget, so a hit is never worse than what that budget could produce.
"""
from __future__ import annotations

import hashlib
import os
import pickle
import sys
import tempfile
from functools import lru_cache
from pathlib import Path

CACHE_ENV_VAR = "EXERCISE_MOTION_SOLVER_CACHE"
BUDGET_TOLERANCE_SECONDS = 2.0
MAXIMUM_ENTRIES = 64


PACKAGE_ROOT = Path(__file__).resolve().parents[1]


@lru_cache(maxsize=1)
def environment_fingerprint() -> str:
    import numpy
    import scipy

    return f"{sys.version_info[:3]}|{numpy.__version__}|{scipy.__version__}"


def loaded_module_hashes() -> dict:
    """Content hash of every package source file currently imported by this process."""
    from exercise_motion_pkg.contracts.source_paths import source_names

    hashes = {}
    for module in list(sys.modules.values()):
        path = getattr(module, "__file__", None)
        if not path:
            continue
        try:
            relative = Path(path).resolve().relative_to(PACKAGE_ROOT)
        except (ValueError, OSError):
            continue
        if relative.suffix == ".py":
            names = {relative.as_posix()}
            # A historical module alias shares the implementation's __file__.
            if relative.as_posix() in source_names(relative.name):
                names.add(relative.name)
            for name in names:
                if name not in hashes:
                    hashes[name] = hashlib.sha256((PACKAGE_ROOT / name).read_bytes()).hexdigest()
    return hashes


def dependencies_unchanged(recorded) -> bool:
    try:
        return bool(recorded) and all(
            hashlib.sha256((PACKAGE_ROOT / name).read_bytes()).hexdigest() == digest
            for name, digest in recorded.items())
    except OSError:
        return False


def request_key(*request) -> str:
    return hashlib.sha256(
        pickle.dumps(request, protocol=5) + environment_fingerprint().encode()).hexdigest()


def atomic_pickle(path, value):
    path = Path(path)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            pickle.dump(value, stream, protocol=pickle.HIGHEST_PROTOCOL)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


class SolverResultCache:
    def __init__(self, directory=None) -> None:
        self.directory = Path(directory) if directory else (
            Path(tempfile.gettempdir()) / "exercise-motion-solver-result-cache")

    @staticmethod
    def enabled() -> bool:
        return os.environ.get(CACHE_ENV_VAR, "on").strip().casefold() != "off"

    def lookup(self, key: str, budget_seconds: float):
        try:
            with (self.directory / f"{key}.pkl").open("rb") as stream:
                entry = pickle.load(stream)
        except (OSError, pickle.UnpicklingError, EOFError, ImportError, AttributeError):
            return None
        if budget_seconds > entry["budgetSeconds"] + BUDGET_TOLERANCE_SECONDS:
            return None
        if not dependencies_unchanged(entry.get("dependencies")):
            return None
        report = dict(entry["result"][2], solverCache=dict(hit=True, key=key))
        return entry["result"][0], entry["result"][1], report

    def store(self, key: str, budget_seconds: float, result) -> None:
        q, _, report = result
        if q is None or report.get("status") != "feasible" or not report.get("feasible"):
            return
        dependencies = report.get("solverModuleHashes")
        if not dependencies:
            return
        self.directory.mkdir(parents=True, exist_ok=True)
        atomic_pickle(self.directory / f"{key}.pkl",
                      dict(budgetSeconds=float(budget_seconds), dependencies=dependencies,
                           result=result))
        entries = sorted(self.directory.glob("*.pkl"), key=lambda p: p.stat().st_mtime)
        for stale in entries[:-MAXIMUM_ENTRIES]:
            stale.unlink(missing_ok=True)
