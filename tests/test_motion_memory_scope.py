"""Contain generation without requiring a systemd session in CI."""
from pathlib import Path

import pytest

from exercise_motion_pkg import resource_budget
from scripts import motion_memory_scope as scope


def test_low_memory_scope_preserves_arguments_and_leaves_host_headroom(monkeypatch):
    captured = []
    monkeypatch.setattr(Path, "read_text", lambda _: f"MemAvailable: {45 * 1024**2} kB")
    monkeypatch.setattr(scope.subprocess, "call", lambda args: captured.extend(args) or 0)
    monkeypatch.setattr(scope.os, "environ", {})
    command = ["pwsh", "-File", "path with spaces", "-OnlyExerciseName", "$literal"]
    scope.launch(command)
    assert captured[captured.index("--") + 1:] == command
    assert "--scope" in captured and "--user" in captured
    assert "--property=OOMPolicy=kill" in captured
    assert f"--property=MemoryMax={31 * scope.GIB}" in captured
    assert scope.os.environ["EXERCISE_MOTION_WORKER_MEMORY"] == "8g"
    assert scope.os.environ["EXERCISE_MOTION_BASALT_PEER_EXCLUSIVE"] == "1"
    assert resource_budget.cpu_fit_slot_limit() == 1  # no readable live memory budget
    monkeypatch.setattr(resource_budget, "_pool_memory_capacity", lambda: 2)
    monkeypatch.setattr(resource_budget, "logical_core_count", lambda: 4)
    assert resource_budget.cpu_fit_slot_limit() == 2
    monkeypatch.setattr(resource_budget, "_pool_memory_capacity", lambda: 10)
    assert resource_budget.cpu_fit_slot_limit() == 3
    assert resource_budget.heavy_fit_slot_limit() == resource_budget.browser_worker_limit() == 2
    monkeypatch.setattr(resource_budget, "_pool_memory_capacity", lambda: 9)
    assert resource_budget.heavy_fit_slot_limit() == 1
    monkeypatch.setattr(resource_budget, "logical_core_count", lambda: 1)
    assert resource_budget.cpu_fit_slot_limit() == 1
    monkeypatch.setattr(resource_budget, "logical_core_count", lambda: 4)
    monkeypatch.setenv("EXERCISE_MOTION_MACHINE_FIT_LANES", "1")
    assert resource_budget.machinewide_cpu_fit_slot_limit() == 1
    monkeypatch.setenv("EXERCISE_MOTION_FIT_LANES", "1")
    scope.launch(command)
    assert resource_budget.cpu_fit_slot_limit() == 1
    assert resource_budget.solver_pool_core_capacity() == 2
    assert not resource_budget.render_prefetch_enabled()
    with pytest.raises(SystemExit, match="Insufficient"):
        scope.scope_command(command, 14 * scope.GIB)


def test_solver_pool_rechecks_remaining_memory_after_model_load(tmp_path, monkeypatch):
    files = {"cgroup": "0::/app.slice/mwa-motion-123.scope\n",
             "memory.max": str(31 * scope.GIB), "memory.current": str(28 * scope.GIB)}
    read = Path.read_text
    monkeypatch.setattr(Path, "read_text", lambda p, *a, **k:
                        files[p.name] if p.name in files else read(p, *a, **k))
    monkeypatch.setenv("EXERCISE_MOTION_SOLVER_POOL_CORES", "8")
    lease = resource_budget.SolverPoolLease(8, tmp_path)
    assert lease.acquire() == 0
    files["memory.current"] = str(26 * scope.GIB)
    assert lease.acquire() == 3
    lease.release()
