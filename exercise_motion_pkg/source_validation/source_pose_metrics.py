"""Source pose observations, phase signals and review model identity."""
from __future__ import annotations

import hashlib
import os
import threading
from exercise_motion_pkg.contracts.source_paths import FileStamp, file_stamp
from exercise_motion_pkg.infrastructure.caption_request import call_caption_images_json
from exercise_motion_pkg.contracts.reconstruction_metadata import loads_reconstruction_metadata
from exercise_motion_pkg.contracts.repetition_phase import complete_repetition, major_phase_sequence
from exercise_motion_pkg.target_motion import (
    observable_motion_spec_for_contract, observable_motion_spec_requires_return,
)
from exercise_motion_pkg.video_utils import read_basic_video_metadata
from exercise_motion_pkg.contracts.exercise_definition import exercise_motion_contract_for_prompt, slugify
from pathlib import Path
from typing import Any, Callable, Mapping


from exercise_motion_pkg.fitting.anatomy.phase_signals import (
    major_repetition_phase_sequence, phase_track_signal_evidence, robust_phase_track_values,
    trim_isolated_endpoint_phase_outliers,
)
from exercise_motion_pkg.fitting.anatomy.pose_reference import (
    file_sha256, load_verified_source_pose_reference, verified_source_video_for_pose_reference,
)
from exercise_motion_pkg.fitting.contacts.pose_support import (
    DETERMINISTIC_SUPPORT_MIN_SAMPLE_COUNT, KNEE_DEEP_FLEXION_DEGREES_MAX,
    KNEE_EXTENDED_DEGREES_MIN, SOURCE_POSE_CONTACT_GROUND_HEIGHT_RATIO_THRESHOLD,
    SOURCE_POSE_CONTACT_LOCAL_RANGE_RATIO_THRESHOLD, SOURCE_POSE_CONTACT_MIN_SAMPLE_COUNT,
    SOURCE_POSE_FOREFOOT_REACH_RATIO, SOURCE_POSE_SUPPORT_MAX_OBSERVATION_GAP_SECONDS,
    SOURCE_POSE_SUPPORT_STATIONARY_CHUNK_RANGE_RATIO_THRESHOLD,
    SOURCE_POSE_SUPPORT_STATIONARY_ENDPOINT_RATIO_THRESHOLD, STANCE_SHOULDER_WIDTH_RATIO_MIN,
    STANCE_SPLIT_RATIO_MIN, STANCE_WIDE_RATIO_MIN, TORSO_HINGED_DX_DY_RATIO_MIN,
    TORSO_HORIZONTAL_VERTICAL_FRACTION_MAX, _distal_ankle_motion_policy_applies,
    _returning_ankle_lift_samples, _source_pose_measurement_summary, _stationary_contract_supports,
    clamp_unit, contract_completion_mode, contract_requires_distinct_external_support_end_state,
    is_point3, parse_optional_float, source_pose_endpoint_features,
    source_pose_endpoint_sample_geometry, source_pose_endpoint_support_motion,
    source_pose_hand_height_label, source_pose_joint_angle_2d, source_pose_joint_median,
    source_pose_knee_state, source_pose_midpoint3, source_pose_stance_label,
    source_pose_standing_posture, source_pose_stationary_support_evidence,
    source_pose_temporal_foot_contacts, source_pose_temporal_forefoot_contacts,
    source_pose_torso_orientation,
)


_DETECTION_IDENTITY_NON_SEMANTIC_VLM_SETTINGS = frozenset({
    "llama_cpp_base_url", "llama_cpp_parallel", "llama_cpp_threads_http",
    "llama_cpp_request_timeout_seconds", "llama_cpp_server_startup_timeout_seconds",
    "llama_cpp_auto_start_server", "llama_cpp_shared_server", "llama_cpp_fit", "llama_cpp_fit_ctx",
    "llama_cpp_fit_target", "llama_cpp_mmap", "llama_cpp_mlock", "llama_cpp_cont_batching",
    "llama_cpp_ctx_size", "llama_cpp_cache_reuse",
})
_VLM_FILE_IDENTITY_CACHE_LIMIT = 32
_VLM_FILE_IDENTITY_CACHE: dict[tuple[str, FileStamp], dict[str, Any]] = {}
_VLM_FILE_IDENTITY_CACHE_LOCK = threading.Lock()


def vlm_model_file_identity(path: str | Path) -> dict[str, Any]:
    """Content identify one stable model-file version, hashing it once per process."""
    resolved = Path(path).expanduser().resolve()
    for _attempt in range(3):
        try:
            path_stat = resolved.stat()
        except OSError as exc:
            raise RuntimeError(f"Could not identify VLM model file: {resolved}") from exc
        token = file_stamp(path_stat)
        cache_key = (str(resolved), token)
        with _VLM_FILE_IDENTITY_CACHE_LOCK:
            cached = _VLM_FILE_IDENTITY_CACHE.get(cache_key)
            if cached is not None:
                try:
                    if file_stamp(resolved.stat()) == token:
                        return dict(cached)
                except OSError:
                    continue
                _VLM_FILE_IDENTITY_CACHE.pop(cache_key, None)

            digest = hashlib.sha256()
            try:
                with resolved.open("rb") as stream:
                    opened_token = file_stamp(os.fstat(stream.fileno()))
                    if opened_token != token:
                        continue
                    for block in iter(lambda: stream.read(4 * 1024 * 1024), b""):
                        digest.update(block)
                    if (
                        file_stamp(os.fstat(stream.fileno())) != token
                        or file_stamp(resolved.stat()) != token
                    ):
                        continue
            except OSError as exc:
                raise RuntimeError(f"Could not hash VLM model file: {resolved}") from exc

            identity = {
                "path": str(resolved),
                "device": token[0],
                "fileId": token[1],
                "sizeBytes": token[2],
                "mtimeNs": token[3],
                "sha256": digest.hexdigest(),
            }
            _VLM_FILE_IDENTITY_CACHE[cache_key] = identity
            if len(_VLM_FILE_IDENTITY_CACHE) > _VLM_FILE_IDENTITY_CACHE_LIMIT:
                _VLM_FILE_IDENTITY_CACHE.pop(next(iter(_VLM_FILE_IDENTITY_CACHE)))
            return dict(identity)
    raise RuntimeError(f"VLM model file changed while its identity was being computed: {resolved}")


def vlm_settings_with_file_identities(settings: Mapping[str, Any]) -> dict[str, Any]:
    """Replace configured VLM files with stable content identities for cache keys."""
    identity = dict(settings)
    from exercise_motion_pkg.infrastructure.caption_request import STRUCTURED_RESPONSE_PROMPT_POLICY_VERSION
    identity['structuredResponsePromptPolicyVersion'] = STRUCTURED_RESPONSE_PROMPT_POLICY_VERSION
    for name in ("llama_cpp_model", "llama_cpp_mmproj", "llama_cpp_server_command"):
        value = identity.get(name)
        if value and isinstance(value, (str, Path)) and Path(value).is_file():
            identity[name] = vlm_model_file_identity(value)
    return identity


def source_review_model_identity(settings: Any) -> dict[str, Any] | None:
    identity = ({key: value for key, value in vars(settings).items()
                 if key.startswith("llama_cpp_")} if settings is not None else {})
    if identity.get("llama_cpp_ngram_draft") is None:
        identity.pop("llama_cpp_ngram_draft", None)  # Keep existing ordinary receipts usable.
    else:
        identity["llama_cpp_ngram_draft"] = list(identity["llama_cpp_ngram_draft"])
    return vlm_settings_with_file_identities(identity)
