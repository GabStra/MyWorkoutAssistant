"""Content identity and persistent checkpoints for candidate fits."""
import hashlib
import json
from pathlib import Path
import uuid

from exercise_motion_pkg.caching.stage_cache import stage_lock
from exercise_motion_pkg.contracts.source_paths import expanded_names


def budget_key(path: Path, namespace: str):
    try:
        motion_digest = hashlib.sha256(path.with_name('motion.cleaned.json').read_bytes()).hexdigest()
    except FileNotFoundError:
        motion_digest = None
    return str(path.resolve()), namespace, motion_digest


def load_checkpoint(path: Path, namespace: str) -> tuple[dict, dict]:
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}, {}
    if not isinstance(value, dict) or value.get('version') != 1 or value.get('namespace') != namespace:
        return {}, {}
    repairs = value.get('repairs')
    trajectories = value.get('trajectories')
    return (repairs if isinstance(repairs, dict) else {},
            trajectories if isinstance(trajectories, dict) else {})


def save_checkpoint(path: Path, namespace: str, repairs: dict, trajectories: dict) -> None:
    # Prefetch and finalization can finish the same candidate concurrently.
    with stage_lock(path):
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
        try:
            temporary.write_text(json.dumps({
                'version': 1, 'namespace': namespace,
                'repairs': repairs, 'trajectories': trajectories,
            }), encoding='utf-8')
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def fit_input_key(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


# Persisted fitter results depend on this local import closure. Keep local
# imports covered; bake_and_rank.py has its own scoped selected-bake digest.
def _fit_source_manifest(names):
    dependencies = expanded_names(names)
    initializers = {
        (parent / "__init__.py").as_posix()
        for name in dependencies for parent in Path(name).parents if parent.parts
    }
    return (*sorted(initializers), *dependencies)


FIT_CACHE_SOURCE_MODULES = _fit_source_manifest((
    'contracts/source_paths.py',
    'source_action_evidence.py',
    'boundary_evidence.py',
    'acceptance.py',
    'source_pose_association.py',
    'discovery_contract.py',
    'discovery_vision.py',
    'source_pose_metrics.py',
    'source_interval.py',
    'source_metrics.py',
    'candidate_validation.py',
    'fit_reference.py',
    'fit_identity.py',
    'fit_geometry.py',
    'fit_observations.py',
    'fit_projection.py',
    'fit_constraints.py',
    'support_masks.py',
    'surface_binding.py',
    'support_evidence.py',
    'contact_tracks.py',
    'contact_sampling.py',
    'contact_exposures.py',
    'support_contacts.py',
    'support_answers.py',
    'support_stationarity.py',
    'rig_coordinates.py',
    'rig_sampling.py',
    'anatomy_constraints.py',
    'shoe_geometry.py',
    'material_axes.py',
    'shoe_regions.py',
    'periodic_phase.py',
    'sequence_geometry.py',
    'motion_metrics.py',
    'sole_orientation.py',
    'periodic_contact_keys.py',
    'material_phase_keys.py',
    'mirror_policy.py',
    'body_frame.py',
    'leg_geometry.py',
    'youtube_sanitization.py',
    'coupled_solver_worker.py',
    'coupled_playback.py',
    'equipment_grasp_inference.py',
    'equipment_geometry.py',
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
    'fit_serialization.py',
    'fit_cache.py',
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
    'model_response.py',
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
))


def fit_cache_source_paths():
    """Return source files whose changes invalidate persisted fitter results."""
    return tuple(Path(__file__).parents[1] / name for name in FIT_CACHE_SOURCE_MODULES)


def fit_source_dependencies(paths):
    """Keep flat IDs stable and distinguish nested files from their adapters."""
    root = Path(__file__).parents[1]
    dependencies = {}
    for path in paths:
        name = path.relative_to(root).as_posix() if path.is_relative_to(root) else path.name
        if name in dependencies:
            raise ValueError(f"Duplicate fit source ID: {name}")
        dependencies[name] = path
    return dependencies


def fit_cache_source_namespace(source_paths=None):
    """Bind persisted fit reuse to the fitter and its motion constraint code."""
    paths = (
        fit_cache_source_paths()
        if source_paths is None
        else tuple(Path(path) for path in source_paths)
    )
    digest = hashlib.sha256()
    for source_id, path in fit_source_dependencies(paths).items():
        name = source_id.encode('utf-8')
        source = path.read_bytes()
        digest.update(len(name).to_bytes(4, 'big'))
        digest.update(name)
        digest.update(len(source).to_bytes(8, 'big'))
        digest.update(source)
    return digest.hexdigest()
