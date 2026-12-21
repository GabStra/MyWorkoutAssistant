from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest


def _wait_for_file(path: Path, timeout_seconds: float) -> bool:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if path.is_file():
            return True
        time.sleep(0.02)
    return path.is_file()


def test_motion_cpu_slots_are_capped_across_processes_and_released_if_owner_dies(tmp_path: Path):
    repo_root = Path(__file__).resolve().parents[1]
    lock_dir = tmp_path / "cpu-slots"
    holder_entered = tmp_path / "holder-entered"
    release_holder = tmp_path / "release-holder"
    waiter_entered = tmp_path / "waiter-entered"
    env = os.environ.copy()
    env["EXERCISE_MOTION_CPU_SLOT_LOCK_DIR"] = str(lock_dir)
    env["EXERCISE_MOTION_MACHINE_FIT_LANES"] = "1"
    holder_code = """
from pathlib import Path
import sys, time
from exercise_motion_pkg.motion_scheduler import cpu_resource_slot
entered, release = map(Path, sys.argv[1:3])
with cpu_resource_slot():
    entered.write_text('entered', encoding='utf-8')
    while not release.exists():
        time.sleep(0.02)
"""
    waiter_code = """
from pathlib import Path
import sys
from exercise_motion_pkg.motion_scheduler import cpu_resource_slot
with cpu_resource_slot():
    Path(sys.argv[1]).write_text('entered', encoding='utf-8')
"""

    holder = subprocess.Popen(
        [sys.executable, "-c", holder_code, str(holder_entered), str(release_holder)],
        cwd=repo_root,
        env=env,
    )
    waiter = None
    try:
        assert _wait_for_file(holder_entered, 10), "first process did not acquire the CPU lane"
        waiter = subprocess.Popen(
            [sys.executable, "-c", waiter_code, str(waiter_entered)],
            cwd=repo_root,
            env=env,
        )
        time.sleep(0.2)
        assert not waiter_entered.exists(), "separate process entered an already-held CPU lane"

        # Kernel-owned file locks release on process death; the waiting service
        # should then acquire the same lane without stale-file cleanup.
        holder.terminate()
        holder.wait(timeout=5)
        assert _wait_for_file(waiter_entered, 10), "waiter did not acquire the released CPU lane"
        assert waiter.wait(timeout=10) == 0
    finally:
        release_holder.touch()
        for process in (holder, waiter):
            if process is not None and process.poll() is None:
                process.terminate()
                process.wait(timeout=5)


def test_machinewide_cpu_slot_wait_fails_closed_after_bounded_timeout(tmp_path: Path, monkeypatch):
    from exercise_motion_pkg import motion_scheduler
    from exercise_motion_pkg.motion_scheduler import cpu_resource_slot

    monkeypatch.setenv("EXERCISE_MOTION_CPU_SLOT_LOCK_DIR", str(tmp_path / "cpu-slots"))
    monkeypatch.setenv("EXERCISE_MOTION_MACHINE_FIT_LANES", "1")
    monkeypatch.setattr(motion_scheduler, "MACHINE_CPU_SLOT_WAIT_TIMEOUT_SECONDS", 0.03)
    owner = motion_scheduler._try_acquire_machine_cpu_slot()
    assert owner is not None
    try:
        with pytest.raises(TimeoutError, match="machine-wide motion CPU lane"):
            with cpu_resource_slot():
                pytest.fail("CPU task proceeded without acquiring a machine-wide lane")
    finally:
        owner.__exit__(None, None, None)


def test_local_pool_waiter_does_not_reserve_machine_slot(tmp_path: Path, monkeypatch):
    from exercise_motion_pkg import motion_scheduler
    from exercise_motion_pkg import resource_budget
    from exercise_motion_pkg.motion_scheduler import MotionResourceScheduler

    monkeypatch.setenv("EXERCISE_MOTION_CPU_SLOT_LOCK_DIR", str(tmp_path / "cpu-slots"))
    monkeypatch.setenv("EXERCISE_MOTION_MACHINE_FIT_LANES", "1")
    monkeypatch.setattr(resource_budget, "cpu_fit_slot_limit", lambda: 1)
    scheduler = MotionResourceScheduler(name="test-machine-slot-local-wait")
    acquired = threading.Event()
    attempts = []
    attempts_lock = threading.Lock()
    real_try_acquire = motion_scheduler._try_acquire_machine_cpu_slot

    def record_global_attempt():
        with attempts_lock:
            attempts.append(True)
        return real_try_acquire()

    monkeypatch.setattr(motion_scheduler, "_try_acquire_machine_cpu_slot", record_global_attempt)
    with scheduler._cpu_condition:
        scheduler._cpu_in_use = 1
    executor = ThreadPoolExecutor(max_workers=1)
    try:
        future = executor.submit(lambda: _run_one_cpu_slot(scheduler, acquired))
        time.sleep(0.15)
        assert not attempts, "task tried to reserve a machine slot before local admission"
        with scheduler._cpu_condition:
            scheduler._cpu_in_use = 0
            scheduler._cpu_condition.notify_all()
        assert acquired.wait(timeout=3)
        future.result(timeout=3)
        assert len(attempts) == 1
    finally:
        with scheduler._cpu_condition:
            scheduler._cpu_in_use = 0
            scheduler._cpu_condition.notify_all()
        executor.shutdown(wait=True)
        scheduler.close()


def _run_one_cpu_slot(scheduler, acquired) -> None:
    with scheduler.cpu_slot():
        acquired.set()


def test_overlapping_waves_queue_before_timed_fit_and_release_on_failure(monkeypatch, tmp_path):
    from exercise_motion_pkg import fit_runtime

    monkeypatch.setenv("EXERCISE_MOTION_FIT_LANES", "1")
    monkeypatch.setenv("EXERCISE_MOTION_CPU_SLOT_LOCK_DIR", str(tmp_path))
    queued = threading.Event()
    entered = threading.Event()

    @fit_runtime.final_validation_lane()
    def second_fit():
        entered.set()
        with fit_runtime.cpu_fit_slot(timeout_seconds=0.1):
            return True

    def other_wave():
        queued.set()
        return second_fit()

    with ThreadPoolExecutor(max_workers=1) as executor:
        with pytest.raises(ValueError, match="first fit"):
            with fit_runtime.final_validation_lane(), fit_runtime.cpu_fit_slot(timeout_seconds=1):
                future = executor.submit(other_wave)
                assert queued.wait(2)
                assert not entered.wait(0.2)
                raise ValueError("first fit")
        assert future.result(timeout=2)


def test_model_review_yields_final_lane_until_next_materialization(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from exercise_motion_pkg import bake_and_rank as bake, fit_runtime, resource_budget
    from exercise_motion_pkg.motion_scheduler import candidate_deadline_scope

    monkeypatch.setenv("EXERCISE_MOTION_FIT_LANES", "1")
    workers = resource_budget.final_validation_worker_limit(2, overlap_review=True)
    assert workers == 2 and resource_budget.heavy_fit_slot_limit() == 1
    skeleton = tmp_path / "skeleton.json"
    skeleton.write_text('{"frames":[{}]}')
    item = SimpleNamespace(candidate_workspace=tmp_path, skeleton_path=skeleton, settings_options={})
    request = bake.BakeAndRankRequest(
        candidates_json=tmp_path / "candidates.json", workspace=tmp_path, body_model_root=None,
        final_output_validation=True, two_scale_source_validation=True,
    )
    monkeypatch.setattr(bake, "build_final_output_review_window_evidence", lambda *a, **k: ({}, {}))
    monkeypatch.setattr(bake, "final_output_validation_artifact_slug", lambda _: "fixture")
    monkeypatch.setattr(bake, "final_output_preview_contact_sheets", lambda *a, **k: [skeleton])
    entered, finish = threading.Event(), threading.Event()

    def sibling():
        with fit_runtime.final_validation_lane():
            entered.set()
            assert finish.wait(3)

    def review(*args, **kwargs):
        assert entered.wait(1)
        raise TimeoutError("required source review")

    monkeypatch.setattr(bake, "validate_final_output_with_caption_images", review)
    with ThreadPoolExecutor(max_workers=workers) as pool, fit_runtime.final_validation_lane():
        future = pool.submit(sibling)
        try:
            assert not entered.wait(0.05)
            result = bake.final_output_validation_metrics(
                item, None, request=request, deterministic_metrics={"passed": True}, caption_images=review)
            assert entered.is_set() and not result["passed"] and result["failureOwner"] == "source"
            with candidate_deadline_scope(time.perf_counter() + 0.05), pytest.raises(fit_runtime.FitSlotTimeout):
                bake.materialize_selection_candidate((item, None), request=request, materialized_quality_rescore_enabled=False)
        finally:
            finish.set()
        future.result(timeout=2)
        fit_runtime.ensure_final_validation_lane()


def test_guarded_reconstruction_can_overlap_only_one_final_fit(monkeypatch, tmp_path):
    from exercise_motion_pkg import fit_runtime, resource_budget

    monkeypatch.setenv("EXERCISE_MOTION_GUARDED_CPU", "1")
    monkeypatch.setenv("EXERCISE_MOTION_FIT_LANES", "2")
    monkeypatch.setenv("EXERCISE_MOTION_CPU_SLOT_LOCK_DIR", str(tmp_path))
    monkeypatch.delenv("EXERCISE_MOTION_MACHINE_FIT_LANES", raising=False)
    monkeypatch.setattr(resource_budget, "logical_core_count", lambda: 8)
    monkeypatch.setattr(resource_budget, "_pool_memory_capacity", lambda: 2)
    assert resource_budget.final_validation_worker_limit(10) == 1
    assert resource_budget.browser_worker_limit() == 1
    assert resource_budget.machinewide_cpu_fit_slot_limit() == 2

    def structural_refinement():
        with fit_runtime.cpu_fit_slot(timeout_seconds=0.25):
            return True

    def another_final():
        with fit_runtime.final_validation_lane():
            return True

    with ThreadPoolExecutor(max_workers=2) as executor:
        with fit_runtime.final_validation_lane(), fit_runtime.prioritize_fit_workspaces([tmp_path]):
            with fit_runtime.cpu_fit_slot(timeout_seconds=1):
                monkeypatch.setattr(fit_runtime, "MACHINE_CPU_SLOT_WAIT_TIMEOUT_SECONDS", 0.1)
                other = executor.submit(another_final)
                assert executor.submit(structural_refinement).result(timeout=2)
                with pytest.raises(fit_runtime.FitSlotTimeout):
                    other.result(timeout=2)
                monkeypatch.setattr(resource_budget, "_pool_memory_capacity", lambda: 1)
                with pytest.raises(fit_runtime.FitSlotTimeout):
                    executor.submit(structural_refinement).result(timeout=2)
        assert executor.submit(another_final).result(timeout=2)


def test_browser_wait_releases_fit_and_expires_only_queued_render(tmp_path, monkeypatch):
    from exercise_motion_pkg import browser_workers, fit_runtime, stage_cache
    from exercise_motion_pkg.motion_scheduler import candidate_deadline_scope

    monkeypatch.setenv("EXERCISE_MOTION_FIT_LANES", "1")
    monkeypatch.setenv("EXERCISE_MOTION_CPU_SLOT_LOCK_DIR", str(tmp_path))
    workers = browser_workers.BrowserWorkers(workers=1)
    monkeypatch.setattr(browser_workers, "_workers", workers)
    entered, finish = threading.Event(), threading.Event()

    def render():
        entered.set()
        assert finish.wait(3)

    def first():
        with fit_runtime.final_validation_lane():
            stage_cache.render_with_cpu_slot(render)

    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            job = pool.submit(first)
            try:
                assert entered.wait(2)
                with candidate_deadline_scope(time.perf_counter() + .1), fit_runtime.final_validation_lane():
                    with pytest.raises(TimeoutError):
                        stage_cache.render_with_cpu_slot(lambda: pytest.fail("expired render started"))
            finally:
                finish.set()
            job.result(timeout=2)
        assert workers.run(lambda: True)
    finally:
        workers.close()
