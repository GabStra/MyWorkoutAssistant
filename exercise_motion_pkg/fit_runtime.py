"""One candidate budget and resumable, content-addressed anatomy repairs."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import hashlib
import json
import threading
import uuid
from pathlib import Path
from time import monotonic
from typing import Any

from .resource_budget import cpu_fit_slot_limit, heavy_fit_slot_limit
from .motion_scheduler import MACHINE_CPU_SLOT_WAIT_TIMEOUT_SECONDS, cpu_resource_slot
from .stage_cache import stage_lock


_CURRENT = ContextVar('movement_fit_session', default=None)
_PROGRESSIVE_PASS = ContextVar('progressive_fit_pass', default=None)
_SPECULATIVE_FIT = ContextVar('speculative_fit', default=False)
_FIT_GUARD = threading.Condition(threading.Lock())
_FIT_IN_USE = 0
_FINALIZATIONS_IN_USE = 0
_FINAL_WAITERS = []
_FINALIZATION = threading.local()
_LOCAL_FIT = threading.Lock()
_FIT_HISTORY_BY_INPUT: dict[tuple, tuple[float, dict]] = {}
_PRIORITY_WORKSPACES: dict[str, int] = {}
_ACTIVE_SPECULATIVE_WORKSPACES: set[str] = set()
_ABANDONED_SPECULATIVE_WORKSPACES: set[str] = set()

# Threads inside prioritize_fit_workspaces must never block on the priority
# gate: two finalizations can otherwise deadlock (one holds the RECONSTRUCTION-exclusive
# section and waits for a fit slot, the other holds its priority context open
# and waits for the exclusive section). Priority reorders work; it must not
# gate correctness.
_PRIORITY_DEPTH = ContextVar('fit_priority_depth', default=0)

# A stale priority registration (a thread that died between enter and exit,
# or any future leak) must not wedge the pipeline permanently. Priority
# preemption only reorders work, so after this grace a blocked fit proceeds.
PRIORITY_BLOCK_GRACE_SECONDS = 120.0


class SpeculativePrefetchAbandoned(Exception):
    """Speculative prefetch yielded because final validation owns the workspace."""


class FitSlotTimeout(TimeoutError):
    """A fit could not acquire a CPU lane within its available budget."""

    def __init__(self, waited_seconds: float) -> None:
        self.waited_seconds = max(0.0, float(waited_seconds))
        super().__init__(
            "Timed out waiting for a CPU fit lane after "
            f"{self.waited_seconds:.1f}s"
        )


# Default covers multi-cycle observed fits for longer clips without unbounded waits.
DEFAULT_CANDIDATE_FIT_BUDGET_SECONDS = 360.
# Keep enough of the shared candidate deadline for one primary fit and the
# 120-second retained-interval validation fallback used by controlled motion.
FINALIZATION_FIT_RESERVE_SECONDS = 180.
SPECULATIVE_CANDIDATE_FIT_BUDGET_SECONDS = max(
    0.0, DEFAULT_CANDIDATE_FIT_BUDGET_SECONDS - FINALIZATION_FIT_RESERVE_SECONDS
)


@dataclass
class FitPass:
    stage: int
    next_stage: int | None = None
    reason: str | None = None


@contextmanager
def progressive_fit_pass(stage: int):
    """The staged coordinator owns retries. Browser workers inherit its context."""
    progress = FitPass(stage)
    token = _PROGRESSIVE_PASS.set(progress)
    try:
        yield progress
    finally:
        _PROGRESSIVE_PASS.reset(token)


def current_fit_pass():
    return None if _SPECULATIVE_FIT.get() else _PROGRESSIVE_PASS.get()


def defer_fit_until(stage: int, reason: str) -> bool:
    progress = current_fit_pass()
    if progress is None or progress.stage >= stage:
        return False
    if progress.next_stage is None or stage < progress.next_stage:
        progress.next_stage = stage
        progress.reason = reason
    return True


def _workspace_key(workspace) -> str | None:
    if workspace is None:
        return None
    return str(Path(workspace).expanduser().resolve())


@contextmanager
def speculative_fit_context():
    """Mark prefetch bake/fit so finalization priority can preempt it."""
    token = _SPECULATIVE_FIT.set(True)
    try:
        yield
    finally:
        _SPECULATIVE_FIT.reset(token)


@contextmanager
def speculative_workspace(workspace):
    """Track speculative prefetch for a workspace across browser-worker threads."""
    key = _workspace_key(workspace)
    if key is None:
        yield
        return
    with _FIT_GUARD:
        _ACTIVE_SPECULATIVE_WORKSPACES.add(key)
        _FIT_GUARD.notify_all()
    try:
        yield
    finally:
        with _FIT_GUARD:
            _ACTIVE_SPECULATIVE_WORKSPACES.discard(key)
            _ABANDONED_SPECULATIVE_WORKSPACES.discard(key)
            _FIT_GUARD.notify_all()


def active_speculative_workspace(workspace) -> bool:
    key = _workspace_key(workspace)
    if key is None:
        return False
    with _FIT_GUARD:
        return key in _ACTIVE_SPECULATIVE_WORKSPACES


def abandon_speculative_workspace(workspace) -> None:
    """Stop speculative prefetch/fit for a workspace entering final validation."""
    key = _workspace_key(workspace)
    if key is None:
        return
    with _FIT_GUARD:
        _ABANDONED_SPECULATIVE_WORKSPACES.add(key)
        _FIT_GUARD.notify_all()


def clear_speculative_workspace_state(workspace) -> None:
    """Remove request-local speculative state after its worker has stopped."""
    key = _workspace_key(workspace)
    if key is None:
        return
    with _FIT_GUARD:
        _ACTIVE_SPECULATIVE_WORKSPACES.discard(key)
        _ABANDONED_SPECULATIVE_WORKSPACES.discard(key)
        _FIT_GUARD.notify_all()


def speculative_prefetch_abandoned(workspace) -> bool:
    key = _workspace_key(workspace)
    if key is None:
        return False
    with _FIT_GUARD:
        return key in _ABANDONED_SPECULATIVE_WORKSPACES


def fit_should_yield_for_priority() -> bool:
    """Speculative fits yield whenever any final validation needs the CPU fit."""
    session = current_fit_session()
    workspace = _workspace_key(session.path.parent) if session is not None and session.path else None
    with _FIT_GUARD:
        speculative = bool(_SPECULATIVE_FIT.get())
        if not speculative:
            return False
        if workspace is not None and workspace in _ABANDONED_SPECULATIVE_WORKSPACES:
            return True
        if _PRIORITY_DEPTH.get() > 0:
            # This thread's own finalization owns the priority: yielding to it
            # would abort the fit that finalization is waiting for.
            return False
        return (bool(_PRIORITY_WORKSPACES) and workspace not in _PRIORITY_WORKSPACES) or (
            workspace is not None and workspace in _ABANDONED_SPECULATIVE_WORKSPACES
        )


@contextmanager
def prioritize_fit_workspaces(workspaces):
    """Prefer CPU fitting for candidates about to enter final validation."""
    keys = {_workspace_key(workspace) for workspace in workspaces}
    keys.discard(None)
    token = _PRIORITY_DEPTH.set(_PRIORITY_DEPTH.get() + 1)
    try:
        if not keys:
            yield
            return
        with _FIT_GUARD:
            for key in keys:
                _PRIORITY_WORKSPACES[key] = _PRIORITY_WORKSPACES.get(key, 0) + 1
            _FIT_GUARD.notify_all()
        try:
            yield
        finally:
            with _FIT_GUARD:
                for key in keys:
                    remaining = _PRIORITY_WORKSPACES[key] - 1
                    if remaining:
                        _PRIORITY_WORKSPACES[key] = remaining
                    else:
                        del _PRIORITY_WORKSPACES[key]
                _FIT_GUARD.notify_all()
    finally:
        _PRIORITY_DEPTH.reset(token)


def ensure_final_validation_lane():
    """Re-enter after review only if this staged finalizer needs more heavy work."""
    global _FINALIZATIONS_IN_USE
    if getattr(_FINALIZATION, "held", None) is not False:
        return
    from .motion_scheduler import check_run_cancelled, current_gpu_stage_deadline, timeout_with_candidate_deadline

    timeout = timeout_with_candidate_deadline(
        MACHINE_CPU_SLOT_WAIT_TIMEOUT_SECONDS, current_gpu_stage_deadline(),
        stage_name="final validation",
    )
    queued = monotonic()
    progress = current_fit_pass()
    ticket = (progress.stage if progress else 0, queued, threading.get_ident())
    with _FIT_GUARD:
        # Age resumed work into FIFO so a stream of new exercises cannot starve it.
        _FINAL_WAITERS.append(ticket)
        try:
            while True:
                check_run_cancelled()
                now = monotonic()
                if now - queued >= timeout:
                    raise FitSlotTimeout(now - queued)
                oldest = _FINAL_WAITERS[0]
                next_ticket = oldest if now - oldest[1] >= 30 else min(_FINAL_WAITERS)
                if next_ticket == ticket and _FINALIZATIONS_IN_USE < heavy_fit_slot_limit():
                    break
                _FIT_GUARD.wait(min(.25, timeout - (now - queued)))
            _FINALIZATIONS_IN_USE += 1
            _FINALIZATION.held = True
        finally:
            _FINAL_WAITERS.remove(ticket)
            _FIT_GUARD.notify_all()


def release_final_validation_lane():
    """The owner can finish a review without queuing behind the next fit."""
    global _FINALIZATIONS_IN_USE
    if getattr(_FINALIZATION, "held", False):
        with _FIT_GUARD:
            _FINALIZATIONS_IN_USE -= 1
            _FINALIZATION.held = False
            _FIT_GUARD.notify_all()


def render_with_cpu_slot(compute: Any, *, task_name: str | None = None) -> Any:
    """Bound browser CPU pressure while other workers can submit GPU reviews."""
    from .browser_workers import run_browser_work

    release_final_validation_lane()
    return run_browser_work(compute, task_name=task_name)


@contextmanager
def final_validation_lane():
    """Admit each staged finalizer before starting its exercise clock.

    A copied browser or solver context must not release its caller's permit.
    Numerical slots are acquired separately by the actual CPU operations.
    """
    if hasattr(_FINALIZATION, "held"):
        ensure_final_validation_lane()
        yield
        return
    _FINALIZATION.held = False
    try:
        ensure_final_validation_lane()
        yield
    finally:
        release_final_validation_lane()
        del _FINALIZATION.held


@contextmanager
def cpu_fit_slot(*, timeout_seconds=None):
    """Bound concurrent solvers and stop waiting when the candidate budget expires."""
    global _FIT_IN_USE
    from .motion_scheduler import check_run_cancelled
    queued = monotonic()
    session = current_fit_session()
    workspace = _workspace_key(session.path.parent) if session is not None and session.path else None
    wait_budget = timeout_seconds
    if wait_budget is None:
        wait_budget = (
            session.remaining()
            if session is not None
            else DEFAULT_CANDIDATE_FIT_BUDGET_SECONDS
        )
    deadline = queued + max(0.0, float(wait_budget))

    def fit_admission_locked():
        speculative = bool(_SPECULATIVE_FIT.get())
        own_priority = _PRIORITY_DEPTH.get() > 0
        priority = own_priority or (
            workspace is not None and workspace in _PRIORITY_WORKSPACES
        )
        abandoned = (
            speculative
            and workspace is not None
            and workspace in _ABANDONED_SPECULATIVE_WORKSPACES
        )
        priority_blocked = (
            not priority
            and (
                (speculative and bool(_PRIORITY_WORKSPACES))
                or (
                    not speculative
                    and _PRIORITY_WORKSPACES
                    and workspace is not None
                    and workspace not in _PRIORITY_WORKSPACES
                )
            )
        )
        return priority, abandoned, priority_blocked

    while True:
        with _FIT_GUARD:
            wait_started = monotonic()
            while True:
                check_run_cancelled()
                priority, abandoned, priority_blocked = fit_admission_locked()
                if abandoned:
                    raise SpeculativePrefetchAbandoned()
                if priority_blocked and monotonic() - wait_started > PRIORITY_BLOCK_GRACE_SECONDS:
                    # Priority preemption is an ordering optimization; a stale
                    # registration must never wedge the pipeline permanently.
                    print(
                        f"[fit-runtime] priority block exceeded "
                        f"{PRIORITY_BLOCK_GRACE_SECONDS:.0f}s; proceeding",
                        flush=True,
                    )
                    priority_blocked = False
                if _FIT_IN_USE < cpu_fit_slot_limit() and not priority_blocked:
                    break
                remaining = deadline - monotonic()
                if remaining <= 0.0:
                    waited = monotonic() - queued
                    if session is not None and session.started is not None:
                        session.started += waited
                    raise FitSlotTimeout(waited)
                _FIT_GUARD.wait(timeout=min(0.25, remaining))

        # Do not reserve a fit lane while waiting for shared CPU admission. A
        # final-validation request can then pass queued speculative fits.
        machine_slot = cpu_resource_slot(
            priority=priority,
            timeout_seconds=max(0.0, deadline - monotonic()),
        )
        try:
            machine_slot.__enter__()
        except TimeoutError as exc:
            waited = monotonic() - queued
            if session is not None and session.started is not None:
                session.started += waited
            raise FitSlotTimeout(waited) from exc
        try:
            with _FIT_GUARD:
                check_run_cancelled()
                priority, abandoned, priority_blocked = fit_admission_locked()
                if abandoned:
                    raise SpeculativePrefetchAbandoned()
                if _FIT_IN_USE >= cpu_fit_slot_limit() or priority_blocked:
                    continue
                _FIT_IN_USE += 1
            try:
                waited = monotonic() - queued
                if session is not None and session.started is not None:
                    session.started += waited
                yield waited
                return
            finally:
                with _FIT_GUARD:
                    _FIT_IN_USE = max(0, _FIT_IN_USE - 1)
                    _FIT_GUARD.notify_all()
        finally:
            machine_slot.__exit__(None, None, None)


class CandidateFitSession:
    def __init__(self, workspace=None, *, budget_seconds=DEFAULT_CANDIDATE_FIT_BUDGET_SECONDS):
        self.budget_seconds = budget_seconds
        self.started = None
        self.path = Path(workspace)/'anatomy_repair_checkpoint.json' if workspace else None
        self.repairs = {}
        self.trajectories = {}
        self.results = {}
        self.fit_calls = 0
        self.reused_fits = 0
        self.articulation_rejections = {}
        self.reused_frames = 0
        self.cache_namespace = fit_cache_source_namespace()
        self.budget_key = None
        if self.path:
            motion_path = self.path.parent / 'motion.cleaned.json'
            try:
                motion_digest = hashlib.sha256(motion_path.read_bytes()).hexdigest()
            except FileNotFoundError:
                motion_digest = None
            self.budget_key = (str(self.path.resolve()), self.cache_namespace, motion_digest)
        with _FIT_GUARD:
            if self.budget_key is not None:
                self.previously_spent, self.results = _FIT_HISTORY_BY_INPUT.setdefault(
                    self.budget_key, (0., {}))
            else:
                self.previously_spent = 0.
        if self.path:
            try:
                value = json.loads(self.path.read_text(encoding='utf-8'))
                if value.get('version') == 1 and value.get('namespace') == self.cache_namespace:
                    repairs = value.get('repairs', {})
                    if isinstance(repairs, dict):
                        self.repairs = repairs
                    trajectories = value.get('trajectories', {})
                    if isinstance(trajectories, dict):
                        self.trajectories = trajectories
            except (OSError, ValueError, AttributeError):
                pass

    def remaining(self):
        active_seconds = max(0., monotonic()-self.started) if self.started is not None else 0.
        return max(0., self.budget_seconds-self.previously_spent-active_seconds)

    def save(self):
        if self.path:
            # Prefetch can finish saving while finalization starts the same
            # candidate. Each writer owns its temporary file; serialize the
            # replacement so they cannot truncate or rename each other's work.
            with stage_lock(self.path):
                self.path.parent.mkdir(parents=True, exist_ok=True)
                temporary = self.path.with_name(self.path.name + '.' + uuid.uuid4().hex + '.tmp')
                try:
                    temporary.write_text(json.dumps({'version': 1, 'namespace': self.cache_namespace,
                                                    'repairs': self.repairs,
                                                    'trajectories': self.trajectories}), encoding='utf-8')
                    temporary.replace(self.path)
                finally:
                    temporary.unlink(missing_ok=True)


def _isolated_articulation(session, payload, options):
    from .bake_and_rank import constrain_baked_payload_to_source_articulation
    from .motion_scheduler import get_motion_resource_scheduler

    # The submitting browser thread keeps its machine permit until we return.
    scheduler = get_motion_resource_scheduler()
    token = _CURRENT.set(session)
    try:
        with scheduler.delegated_cpu_slot():
            result = constrain_baked_payload_to_source_articulation(payload, **options)
            return result, session
    finally:
        _CURRENT.reset(token)


def fit_browser_payload(payload, **options):
    """Run outside Chromium and isolate overlapping Python solvers."""
    ensure_final_validation_lane()
    import os
    from .bake_and_rank import constrain_baked_payload_to_source_articulation
    session = current_fit_session()
    if (os.environ.get("EXERCISE_MOTION_GUARDED_CPU") != "1" or session is None
            or not session.automatic_final_budget):
        return constrain_baked_payload_to_source_articulation(payload, **options)
    if _LOCAL_FIT.acquire(blocking=False):
        try:
            return constrain_baked_payload_to_source_articulation(payload, **options)
        finally:
            _LOCAL_FIT.release()

    import multiprocessing
    from concurrent.futures import ProcessPoolExecutor
    with cpu_resource_slot(), ProcessPoolExecutor(
            max_workers=1, mp_context=multiprocessing.get_context("spawn")) as worker:
        result, updated = worker.submit(_isolated_articulation, session, payload, options).result()
    # Preserve the shared result map used by retries in the parent process.
    session.results.update(updated.results)
    updated.results = session.results
    vars(session).update(vars(updated))
    return result


def current_fit_session():
    return _CURRENT.get()


def fund_dependent_cycle_fit(frames):
    """Fund one derived cycle after its full-clip parent, never per retry."""
    session = current_fit_session()
    if session is None or not getattr(session, 'automatic_final_budget', False):
        return
    from .controlled_motion import fit_time_budget, retained_interval_minimum_budget_seconds
    # Absolute cap, not remaining time + another allowance. Subsequent
    # variants and resumed sessions inherit all time spent on this input.
    required = fit_time_budget({'frames': frames})
    session.budget_seconds = max(session.budget_seconds, DEFAULT_CANDIDATE_FIT_BUDGET_SECONDS
                                 + required + retained_interval_minimum_budget_seconds())


def candidate_fit_budget_available(minimum_seconds):
    session = current_fit_session()
    return session is None or session.remaining() >= float(minimum_seconds)


def candidate_fit_timeout_seconds(timeout_seconds=None):
    """Bound a fit by both the candidate and caller's remaining budgets."""
    session = current_fit_session()
    available = session.remaining() if session is not None else None
    if timeout_seconds is not None:
        available = float(timeout_seconds) if available is None else min(available, float(timeout_seconds))
    return None if available is None else max(0., available)


def fit_input_key(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


# Persisted fitter results depend on this local import closure. Keep local
# imports covered; bake_and_rank.py has its own scoped selected-bake digest.
FIT_CACHE_SOURCE_MODULES = (
    'active_coupled_solve.py',
    'anatomical_repair.py',
    'articulation_trajectory.py',
    'body_support_observation.py',
    'sole_transition.py',
    'stationary_loop.py',
    'body_surface_contacts.py',
    'body_surface_evidence.py',
    'body_surface_geometry.py',
    'bilateral_evidence.py',
    'browser_workers.py',
    'cleanup.py',
    'contact_constraints.py',
    'contact_heel_pitch.py',
    'contact_heel_repair.py',
    'contact_interpolation.py',
    'contact_pinning.py',
    'contact_trajectory.py',
    'contract_authority.py',
    'controlled_motion.py',
    'coupled_support_objective.py',
    'coupled_feasibility.py',
    'coupled_support_state.py',
    'coupled_foot_clearance.py',
    'coupled_solver_execution.py',
    'coupled_trajectory_initialization.py',
    'cuda_clipping.py',
    'definition_ingestion.py',
    'definition_review.py',
    'demonstration_bundle.py',
    'equipment_constraints.py',
    'equipment_scene.py',
    'supported_bar.py',
    'bench_contact.py',
    'fit_context.py',
    'fit_runtime.py',
    'foot_contact_observation.py',
    'foot_kinematics.py',
    'foot_geometry.py',
    'ground.py',
    'ground_contact_plane.py',
    'heel_contacts.py',
    'hybrid_geometry_intent.py',
    'joint_plant_initialization.py',
    'kinematic_policy.py',
    'limb_bend_repair.py',
    'material_floor.py',
    'main_path_cleanup.py',
    'material_phase_playback.py',
    'inferred_foot_support.py',
    'native_contact_reach.py',
    'native_foot_observations.py',
    'native_foot_geometry.py',
    'loop_cycles.py',
    'loop_seam.py',
    'models.py',
    'motion_io.py',
    'reconstruction_compat.py',
    'motion_placement.py',
    'motion_scheduler.py',
    'native_material_frames.py',
    'feco_contact.py',
    'feco_review.py',
    'feco_inference.py',
    'native_marker_projection.py',
    'canonical_rig_projection.py',
    'physical_validation.py',
    'person_identity_review.py',
    'physics_bundle.py',
    'physics_sim.py',
    'pose_fidelity.py',
    'preview.py',
    'projected_trajectory_fit.py',
    'process_lock.py',
    'repetition_phase.py',
    'quarter_frame_playback.py',
    'raw_preview.py',
    'render_geometry.py',
    'resource_budget.py',
    'request_logging.py',
    'runtime_bootstrap.py',
    'rig_interpolation.py',
    'rig_playback.py',
    'rigid_material_constraints.py',
    'scene_placement.py',
    'sequence_stabilization.py',
    'smpl_joint_names.py',
    'source_pose_evidence.py',
    'shared_object_hypothesis.py',
    'source_coupled_coordinates.py',
    'source_coupled_inference.py',
    'source_grounded_support.py',
    'source_review_authority.py',
    'source_support_stage.py',
    'source_support_timeline.py',
    'source_support_tracking.py',
    'stage_cache.py',
    'structural_refinement.py',
    'support_alignment.py',
    'support_geometry.py',
    'support_joint_tracks.py',
    'supported_contact_rig.py',
    'temporal_contact_solver.py',
    'temporal_quality.py',
    'temporal_rotation_smoothing.py',
    'trajectory_restoration.py',
    'trim_selector.py',
    'whole_body_repair.py',
    'artifact_state.py',
    'camera_stability.py',
    'canonical_rig_initialization.py',
    'chain_depth_correction.py',
    'child_process.py',
    'chunking.py',
    'clef_systemone.py',
    'contact_sheet_crop.py',
    'contact_sheet_guidance.py',
    'contract_critic.py',
    'discovery_budget.py',
    'ffmpeg_utils.py',
    'gpu_lock.py',
    'gvhmr_runner.py',
    'kinematic_cut.py',
    'legacy_smpl_compat.py',
    'llama_defaults.py',
    'material_region_support.py',
    'paths.py',
    'pipeline.py',
    'pose_prefilter.py',
    'positional_range.py',
    'reconstruction_convert.py',
    'reconstruction_results.py',
    'reconstruction_retarget_source.py',
    'reconstruction_runner.py',
    'reconstruction_smpl_preview.py',
    'retarget_contract.py',
    'review_questions.py',
    'segment_detection.py',
    'shared_llama_server.py',
    'shoe_floor.py',
    'source_evidence.py',
    'source_frame_clock.py',
    'source_observability.py',
    'source_outcomes.py',
    'spinepose_reconstruction_correction.py',
    'storage.py',
    'target_motion.py',
    'unidepth_runner.py',
    'video_materialization_cache.py',
    'video_utils.py',
    'video_world_alignment.py',
    'vlm_errors.py',
    'youtube.py',
    'batched_least_squares.py',
    'coupled_gpu_probes.py',
    'coupled_gpu_sampling.py',
    'coupled_parallel_margins.py',
    'coupled_parallel_residual.py',
    'coupled_smooth_minimax.py',
    'coupled_symmetric_basis.py',
    'docker_health.py',
    'docker_nvidia_passthrough.py',
    'gvhmr_prepare.py',
    'parallel_probe_pool.py',
    'parallel_tail_jacobian.py',
    'regional_foot_contact.py',
    'runtime_preflight.py',
    'solver_result_cache.py',
    'source_dissolve.py',
    'source_work_receipts.py',
)


def fit_cache_source_paths():
    """Return source files whose changes invalidate persisted fitter results."""
    return tuple(Path(__file__).with_name(name) for name in FIT_CACHE_SOURCE_MODULES)


def fit_cache_source_namespace(source_paths=None):
    """Bind persisted fit reuse to the fitter and its motion constraint code."""
    paths = (
        fit_cache_source_paths()
        if source_paths is None
        else tuple(Path(path) for path in source_paths)
    )
    digest = hashlib.sha256()
    for path in paths:
        name = path.name.encode('utf-8')
        source = path.read_bytes()
        digest.update(len(name).to_bytes(4, 'big'))
        digest.update(name)
        digest.update(len(source).to_bytes(8, 'big'))
        digest.update(source)
    return digest.hexdigest()


@contextmanager
def candidate_fit_session(workspace=None, *, budget_seconds=None):
    existing = current_fit_session()
    if existing is not None:
        yield existing
        return
    automatic_final_budget = budget_seconds is None and not _SPECULATIVE_FIT.get()
    if budget_seconds is None:
        budget_seconds = (
            SPECULATIVE_CANDIDATE_FIT_BUDGET_SECONDS
            if _SPECULATIVE_FIT.get()
            else DEFAULT_CANDIDATE_FIT_BUDGET_SECONDS
        )
    session = CandidateFitSession(workspace, budget_seconds=budget_seconds)
    session.automatic_final_budget = automatic_final_budget
    # Spawned numerical workers receive the session, not the browser context.
    progress = current_fit_pass()
    session.fit_stage = progress.stage if automatic_final_budget and progress else None
    token = _CURRENT.set(session)
    try:
        yield session
    finally:
        try:
            session.save()
        finally:
            if session.budget_key is not None:
                with _FIT_GUARD:
                    active_seconds = max(0., monotonic()-session.started) if session.started is not None else 0.
                    # Finalization inherits the evidence that consumed its budget.
                    _FIT_HISTORY_BY_INPUT[session.budget_key] = (
                        session.previously_spent + active_seconds, session.results)
            _CURRENT.reset(token)
